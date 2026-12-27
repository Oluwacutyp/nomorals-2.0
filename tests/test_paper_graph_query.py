"""Wave 197: paper-graph parity composition."""
from __future__ import annotations

import json
import urllib.parse
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.research.paper_graph import (
    PaperGraph,
    PaperGraphStore,
    PaperNode,
    SimilarityEdge,
    build_graph,
    coupling,
    format_graph_reply,
    graph_diagram,
    open_graph_store,
    reading_order,
    resolve_seed,
)
from nomorals.tools.paper_graph import (
    PAPER_GRAPH_QUERY_ACTIONS,
    format_paper_graph_query,
    paper_graph_is_write,
    paper_graph_query,
    register,
)

SEED = "https://openalex.org/W100"


def _work(wid, title, year, cites, refs):
    return {"id": wid, "title": title, "publication_year": year,
            "doi": f"https://doi.org/10.0000/{wid[-3:]}",
            "cited_by_count": cites, "abstract_inverted_index": {},
            "referenced_works": refs}


def _corpus():
    a1, a2 = "https://openalex.org/W201", "https://openalex.org/W202"
    f1 = "https://openalex.org/W301"
    x1 = "https://openalex.org/W401"
    c1 = "https://openalex.org/W501"
    return {
        SEED: _work(SEED, "Vitamin D and respiratory infections",
                    2020, 12, [a1, a2, f1]),
        a1: _work(a1, "Vitamin D supplementation trial", 2018, 40,
                  [f1, x1]),
        a2: _work(a2, "Daily vitamin D in adults", 2019, 25,
                  [f1, x1]),
        f1: _work(f1, "Foundations of vitamin D immunology",
                  2005, 300, []),
        c1: _work(c1, "A 2023 trial of vitamin D", 2023, 2,
                  [a1, a2, SEED]),
    }


class _Fetcher:
    def __init__(self):
        self.works = _corpus()
        self.calls = []

    def __call__(self, url, timeout=15):
        self.calls.append(url)
        query = urllib.parse.parse_qs(
            urllib.parse.urlparse(url).query)
        filt = (query.get("filter") or [""])[0]
        if filt.startswith("cites:"):
            return {"results": [
                w for w in self.works.values()
                if SEED in (w.get("referenced_works") or [])]}
        if filt.startswith("openalex:"):
            ids = [f"https://openalex.org/{piece}"
                   for piece in filt[len("openalex:"):].split("|")
                   if piece]
            return {"results": [self.works[i] for i in ids
                                if i in self.works]}
        if "semanticscholar" in url:
            if "lonely" in url.lower():
                return {"data": [{
                    "title": "Lonely paper with no OpenAlex record",
                    "authors": [{"name": "A U Thor"}, "garbage", 7],
                    "year": "2021", "externalIds": "garbage",
                    "url": 42, "abstract": None,
                    "citationCount": "many"}]}
            return {"data": []}
        if "search=" in url:
            if "vitamin" in url.lower():
                return {"results": [self.works[SEED]]}
            return {"results": []}
        return None


def _map(home):
    out = paper_graph_query(
        "map", query="vitamin D respiratory infections",
        home=home, fetch_json=_Fetcher())
    assert out["ok"], out
    return out


def test_catalogue_status_depths_paged_reads_create_nothing(tmp_path):
    home = tmp_path / "home"
    pages = [paper_graph_query(a, home=home, limit=5, offset=o)
             for a, o in (("status", 0), ("actions", 5),
                          ("home", 10))]
    assert pages[0]["total"] == 15 == len(PAPER_GRAPH_QUERY_ACTIONS)
    names = [r["name"] for p in pages for r in p["catalogue"]]
    assert names == list(PAPER_GRAPH_QUERY_ACTIONS)  # no repeat/skip
    assert pages[0]["has_more"] and not pages[2]["has_more"]
    assert pages[0]["post_only"] == ["map"]
    assert pages[0]["reviews"] == 0 and pages[0]["graphs"] == 0
    assert "papers around <title or DOI>" in pages[0]["reply"]
    assert "Provenance:" in pages[0]["reply"]
    assert not home.exists()  # reads create nothing

    depths = paper_graph_query("depths", home=home, limit=1)
    assert depths["total"] == 2 and depths["has_more"]
    assert depths["catalogue"][0]["name"] == "quick"
    rest = paper_graph_query("depths", home=home, limit=1, offset=1)
    assert rest["catalogue"][0]["name"] == "deep"
    assert not rest["has_more"]
    empty = paper_graph_query("reviews", home=home)
    assert empty["ok"] and empty["total"] == 0
    assert "None yet" in empty["reply"]
    missing = paper_graph_query("latest", home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert not home.exists()


def test_validation_before_store_or_network(tmp_path):
    home = tmp_path / "home"
    calls = []

    def exploding(url, timeout=15):
        calls.append(url)
        raise AssertionError("network touched during validation")

    bad = [
        (("bogus",), {}),
        ((123,), {}),
        (("status",), {"limit": True}),
        (("status",), {"limit": "5"}),
        (("status",), {"offset": -1}),
        (("status",), {"query": 42}),
        (("status",), {"review_id": "pg1"}),
        (("status",), {"depth": "quick"}),
        (("reviews",), {"fetch_json": exploding}),
        (("map",), {"fetch_json": exploding}),
        (("map",), {"query": "vitamin", "depth": "vast",
                    "fetch_json": exploding}),
        (("map",), {"query": "vitamin", "depth": ["quick"],
                    "fetch_json": exploding}),
        (("map",), {"query": "vitamin", "review_id": "pg1",
                    "fetch_json": exploding}),
        (("nodes",), {}),
        (("review",), {"review_id": 42}),
        (("status",), {"home": 42}),
        (("map",), {"query": "vitamin", "fetch_json": "nope"}),
    ]
    for args, kwargs in bad:
        kwargs.setdefault("home", home)
        out = paper_graph_query(*args, **kwargs)
        assert not out["ok"], (args, kwargs, out)
        assert out["error_kind"] == "bad_input"
    assert calls == []
    assert not home.exists()  # validation touched nothing


def test_map_then_paged_graph_rows_no_repeat_or_skip(tmp_path):
    home = tmp_path / "home"
    mapped = _map(home)
    rid = mapped["review_id"]
    assert mapped["nodes"] == 5  # seed + 3 refs + 1 citer
    assert mapped["pool_size"] == 4
    assert "OpenAlex" in mapped["reply"]
    assert mapped["diagram"]["kind"] == "diagram"

    def _all(action, key, **kwargs):
        rows, offset = [], 0
        while True:
            out = paper_graph_query(
                action, review_id=rid, home=home, limit=2,
                offset=offset, **kwargs)
            assert out["ok"], out
            rows.extend(out[key])
            if not out["has_more"]:
                assert out["total"] == len(rows)
                return rows, out
            offset += out["count"]

    nodes, out = _all("nodes", "nodes")
    assert len(nodes) == 5
    assert len({n["paper_id"] for n in nodes}) == 5
    assert "Papers around" in out["reply"]
    edges, _ = _all("edges", "edges")
    assert edges and all(e["raw"] == e["co_citation"]
                         + e["coupling"] for e in edges)
    assert all(e["a_title"] and e["b_title"] for e in edges)
    clusters, _ = _all("clusters", "clusters")
    assert clusters and sum(c["size"] for c in clusters) == 5
    reading, _ = _all("reading", "reading")
    assert reading[0]["paper_id"] == SEED
    assert len({r["paper_id"] for r in reading}) == len(reading)
    prior, _ = _all("prior", "prior_works")
    assert prior[0]["paper_id"] == "https://openalex.org/W301"
    derivative, _ = _all("derivative", "derivative_works")
    assert [d["paper_id"] for d in derivative] == [
        "https://openalex.org/W501"]

    filtered = paper_graph_query(
        "nodes", review_id=rid, home=home, query="foundations")
    assert filtered["total"] == 1
    review = paper_graph_query("review", review_id=rid, home=home)
    assert review["ok"] and review["graph"]["seed_id"] == SEED
    latest = paper_graph_query("latest", home=home)
    assert latest["review_id"] == rid
    diagram = paper_graph_query("diagram", review_id=rid, home=home)
    assert diagram["diagram"]["nodes"]
    assert "scene organ" in diagram["reply"]
    reviews = paper_graph_query("reviews", home=home,
                                query="vitamin")
    assert reviews["total"] == 1 and reviews["reviews"][0]["ok"]
    status = paper_graph_query("status", home=home)
    assert status["graphs"] == 1 and status["misses"] == 0


def test_honest_miss_recorded_and_unknown_review(tmp_path):
    home = tmp_path / "home"
    miss = paper_graph_query(
        "map", query="quasars made of cheese", home=home,
        fetch_json=_Fetcher())
    assert not miss["ok"] and miss["error_kind"] == "not_found"
    assert miss["review_id"] and miss["sources"]
    # The miss is recorded, visible, and has no graph to page.
    review = paper_graph_query(
        "review", review_id=miss["review_id"], home=home)
    assert review["ok"] and review["graph"] is None
    assert "nothing was invented" in review["reply"]
    nodes = paper_graph_query(
        "nodes", review_id=miss["review_id"], home=home)
    assert not nodes["ok"] and nodes["error_kind"] == "refused"
    unknown = paper_graph_query(
        "review", review_id="pg-nope", home=home)
    assert not unknown["ok"]
    assert unknown["error_kind"] == "not_found"

    lonely = paper_graph_query(
        "map", query="lonely paper", home=home,
        fetch_json=_Fetcher())
    assert not lonely["ok"] and lonely["error_kind"] == "refused"
    assert "no OpenAlex record" in lonely["error"]
    status = paper_graph_query("status", home=home)
    assert status["misses"] == 2 and status["graphs"] == 0


def test_corrupt_store_quarantined_and_garbage_rows(tmp_path):
    home = tmp_path / "home"
    store_file = home / "data" / "paper_graphs.json"
    store_file.parent.mkdir(parents=True)
    store_file.write_text("{not json", encoding="utf-8")
    out = paper_graph_query("status", home=home)
    assert out["ok"] and out["reviews"] == 0
    assert out["store_quarantined"]
    assert "quarantined" in out["note"]
    assert list(store_file.parent.glob(
        "paper_graphs.json.corrupt-*"))

    # Wrong shape quarantines too; garbage rows inside a valid
    # shape are skipped/cleaned, never a crash or a silent empty.
    store_file.write_text(json.dumps({"graphs": [1, 2]}),
                          encoding="utf-8")
    store = open_graph_store(home)
    assert store.quarantined and store.list() == []
    store_file.write_text(json.dumps({"graphs": {
        "pg1": {"id": "pg1", "seed_title": 42,
                "created_at": "yesterday",
                "graph": {"nodes": [{"paper_id": "W1"}, "junk"]}},
        "pg2": "garbage",
        "pg3": {"id": "pg3", "seed_title": "Real",
                "created_at": 99, "graph": None,
                "error": "no paper"},
    }}), encoding="utf-8")
    listed = open_graph_store(home).list()
    assert [r["id"] for r in listed] == ["pg3", "pg1"]
    assert listed[1]["seed"] == "" and listed[1]["nodes"] == 1
    assert listed[0]["ok"] is False


def test_organ_garbage_root_fixes(tmp_path):
    node = PaperNode.from_dict(
        {"paper_id": 42, "title": None, "year": "2020",
         "citation_count": True, "doi": 7})
    assert node.paper_id == "" and node.title == ""
    assert node.year == 2020 and node.citation_count is None
    assert PaperNode.from_dict("junk").title == ""
    edge = SimilarityEdge.from_dict(
        {"a": "W1", "b": "W2", "co_citation": "3",
         "coupling": -2, "score": float("nan")})
    assert edge.raw == 3 and edge.score == 0.0
    graph = PaperGraph.from_dict({
        "seed_id": SEED, "seed_title": 9, "pool_size": "many",
        "nodes": [{"paper_id": SEED, "title": "Seed"}, "junk", 7],
        "edges": "junk", "prior_works": [{"paper_id": "W1"}, 3],
        "clusters": [{"id": "c1", "member_ids": SEED}],
        "reading": [{"paper_id": SEED, "reason": 5}]})
    assert graph.seed_title == "" and graph.pool_size == 0
    assert len(graph.nodes) == 1 and graph.edges == []
    assert graph.clusters[0].member_ids == [SEED]  # not char-split
    assert graph.reading[0].reason == ""
    # A bare-string reference list is one entry, never chars.
    assert coupling(SEED, {SEED, "W2"}) == 1
    assert coupling(None, "junk") == 0
    assert reading_order("junk") == []
    assert graph_diagram(None)["nodes"] == []
    assert format_graph_reply("junk") == "no answer"
    assert "Seed" in format_graph_reply(
        {"ok": True, "graph": graph.to_dict(),
         "sources": "OpenAlex: seed resolved"})

    with pytest.raises(ValueError):
        build_graph(tmp_path, 42)
    with pytest.raises(ValueError):
        build_graph(tmp_path, "vitamin", depth=["quick"])
    with pytest.raises(ValueError):
        build_graph(tmp_path, "vitamin", fetch_json="nope")
    paper, openalex_id, notes = resolve_seed(42, fetch_json="nope")
    assert paper is None and openalex_id == "" and notes

    store = PaperGraphStore(tmp_path / "graphs.json")
    with pytest.raises(ValueError):
        store.save({"seed": "no id"})
    with pytest.raises(ValueError):
        store.save("junk")
    assert store.get(42) is None
    with pytest.raises(ValueError):
        PaperGraphStore(42)

    # Upstream garbage: referenced_works as a bare string must not
    # fan out into per-character pool papers.
    fetcher = _Fetcher()
    fetcher.works[SEED] = dict(
        fetcher.works[SEED],
        referenced_works="https://openalex.org/W201")
    answer = build_graph(tmp_path / "h2",
                         "vitamin D respiratory infections",
                         fetch_json=fetcher)
    assert answer["ok"], answer
    assert answer["graph"]["pool_size"] <= 2


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    mapped = _map(tmp_path)
    rid = mapped["review_id"]
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_paper_graph(req(
        {"action": "nodes", "review_id": rid,
         "limit": "2", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 5
    assert payload["count"] == 2 and payload["has_more"]
    status, _ctype, raw = svc.h_devon_paper_graph(req(
        {"action": "status"}))
    assert json.loads(raw)["graphs"] == 1
    status, _ctype, raw = svc.h_devon_paper_graph(req(
        body={"action": "reviews", "query": "vitamin"},
        command="POST"))
    assert json.loads(raw)["total"] == 1

    # POST map honesty without the network: the organ's miss.
    import nomorals.tools.paper_graph as pg_tool
    monkeypatch.setattr(
        pg_tool, "build_graph",
        lambda *a, **k: {"ok": False, "review_id": "pg-miss",
                         "error": "no paper found for that seed",
                         "reply": "no paper found",
                         "sources": ["OpenAlex: no paper"]})
    for query, body, command, code in (
            ({"action": "map", "query": "vitamin"}, None, "GET", 400),
            ({"action": "status", "depth": "deep"}, None, "GET", 400),
            ({"action": "review", "review_id": "pg-nope"},
             None, "GET", 404),
            (None, {"action": "map", "query": "quasars cheese"},
             "POST", 404),
            (None, {"action": "map", "query": "vitamin",
                    "limit": True}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_paper_graph(
                req(query, body=body, command=command))
        assert exc.value.status == code

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/paper-graph",
            "devon_paper_graph") in ROUTES
    assert ("POST", "/v1/devon/paper-graph",
            "devon_paper_graph") in ROUTES
    assert "GET /v1/devon/paper-graph" in ROUTE_DOCS
    assert "POST /v1/devon/paper-graph" in ROUTE_DOCS
    assert paper_graph_is_write("map")
    assert not paper_graph_is_write("nodes")

    # brain tool: same query, historical shapes, garbage named
    tools = {}

    class _Registry:
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=str(tmp_path)))

        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = tools["paper_graph"]
    listed = tool(action="list")
    assert listed["ok"] and len(listed["reviews"]) >= 1
    shown = tool(action="show", review_id=rid)
    assert shown["ok"] and shown["graph"]["seed_id"] == SEED
    assert "Papers around" in shown["reply"]
    drawn = tool(action="graph", review_id=rid)
    assert drawn["ok"] and drawn["diagram"]["kind"] == "diagram"
    assert tool(action="show", review_id="pg-nope")["ok"] is False
    with pytest.raises(ValueError):
        tool(action="show")
    with pytest.raises(ValueError):
        tool(action="bogus")
    with pytest.raises(ValueError):
        tool(action="map", query="")
    assert tool(action=123)["ok"] is False
    assert format_paper_graph_query(
        {"ok": False, "error": "nope"}) == "Paper graph: nope"
