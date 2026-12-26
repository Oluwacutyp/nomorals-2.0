"""Wave 196: union-catalogue parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.books.union_catalog import (
    LAWFUL_SOURCES,
    Candidate,
    Holding,
    MergeRecord,
    UnionCatalog,
    UnionCatalogStore,
    WorkRecord,
    default_store_path,
    parse_catalog_request,
    register_source,
    search_archiveorg,
    search_gutenberg,
    search_openlibrary,
)
from nomorals.tools.union_catalog import (
    UNION_CATALOG_QUERY_ACTIONS,
    format_union_catalog_query,
    register,
    union_catalog_is_write,
    union_catalog_query,
)


def _fetcher(url, timeout=None):
    if "openlibrary" in url:
        return {"docs": [{
            "title": "Pride and Prejudice", "key": "/works/OL1W",
            "author_name": "Jane Austen",
            "isbn": ["9780141439518"]}]}
    if "archive" in url:
        return {"response": {"docs": [{
            "identifier": "pride1",
            "title": "Pride and Prejudice",
            "creator": ["Jane Austen"]}]}}
    return {"results": [{
        "title": "Pride and Prejudice", "id": 1342,
        "authors": [{"name": "Austen, Jane"}],
        "formats": {"application/epub+zip": "x"}}]}


def _seed(home, count=5):
    catalog = UnionCatalog(str(home))
    for i in range(count):
        catalog.ingest([Candidate(
            title=f"Book Number {i}", authors=[f"Author {i}"],
            identifiers={"isbn": f"978000000000{i}"},
            source_id="openlibrary",
            source_ref=f"https://openlibrary.org/works/OL{i}W",
            format="ebook")], "openlibrary", health="live")
    return catalog


def test_catalogue_status_sources_paged_reads_create_nothing(tmp_path):
    home = tmp_path / "home"
    pages = [union_catalog_query(a, home=home, limit=5, offset=o)
             for a, o in (("status", 0), ("actions", 5),
                          ("home", 10))]
    assert pages[0]["total"] == 13 == len(UNION_CATALOG_QUERY_ACTIONS)
    names = [r["name"] for p in pages for r in p["catalogue"]]
    assert names == list(UNION_CATALOG_QUERY_ACTIONS)  # no repeat/skip
    assert pages[0]["has_more"] and not pages[2]["has_more"]
    assert set(pages[0]["post_only"]) == {
        "find", "refresh", "export", "unmerge", "add_source"}
    assert pages[0]["works"] == 0
    assert "find me <title>, any format" in pages[0]["reply"]
    assert "Provenance:" in pages[0]["reply"]
    assert not home.exists()  # reads create nothing

    first = union_catalog_query("sources", home=home, limit=2)
    rest = union_catalog_query("sources", home=home, limit=2, offset=2)
    ids = [r["id"] for r in first["sources"] + rest["sources"]]
    assert ids == sorted(LAWFUL_SOURCES)
    assert first["total"] == len(LAWFUL_SOURCES)
    filtered = union_catalog_query("sources", home=home, query="open")
    assert [r["id"] for r in filtered["sources"]] == ["openlibrary"]
    assert filtered["sources"][0]["live_leg"] is True
    assert union_catalog_query("works", home=home)["total"] == 0
    assert not home.exists()


def test_validation_before_store_or_network(tmp_path):
    home = tmp_path / "home"
    calls = []

    def fetcher(url, timeout=None):
        calls.append(url)
        return {}

    bad = (
        {"action": "explode"},
        {"action": 123},
        {"action": "status", "limit": True},
        {"action": "status", "limit": 0},
        {"action": "status", "offset": -1},
        {"action": "status", "offset": 1.5},
        {"action": "status", "query": 123},
        {"action": "status", "path": "/tmp/x.jsonl"},
        {"action": "status", "live": False},
        {"action": "works", "work_id": "work:x"},
        {"action": "find"},
        {"action": "find", "query": "  "},
        {"action": "find", "query": "dune", "live": "maybe"},
        {"action": "find", "query": "dune", "live": 1},
        {"action": "find", "query": "dune", "fetcher": "nope"},
        {"action": "work"},
        {"action": "holdings", "work_id": 123},
        {"action": "unmerge", "work_id": "work:x"},
        {"action": "add_source", "legal_basis": "open"},
        {"action": "status", "home": 123},
    )
    for kwargs in bad:
        kwargs.setdefault("home", home)
        if kwargs.get("action") == "find" and "fetcher" not in kwargs:
            kwargs["fetcher"] = fetcher
        out = union_catalog_query(**kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    assert calls == []  # validation precedes any live leg
    assert not home.exists()  # ... and any store touch

    refused = union_catalog_query(
        "add_source", source_id="shady", home=home)
    assert refused["error_kind"] == "refused"
    assert "legal basis" in refused["error"]
    assert not home.exists()


def test_find_merges_pages_and_honest_empty(tmp_path):
    home = tmp_path / "home"
    out = union_catalog_query(
        "find", query="pride prejudice", home=home, fetcher=_fetcher)
    assert out["ok"] and out["count"] == 1 and out["total"] == 1
    assert out["total_is_floor"] is False
    work = out["works"][0]
    assert work["canonical_id"] == "work:isbn:9780141439518"
    assert {h["source_id"] for h in work["holdings"]} == {
        "openlibrary", "archiveorg", "gutenberg"}
    # author_name as a bare string is one author, not char-split
    assert "Jane Austen" in work["authors"]
    assert "held by 3 source(s), 3 live" in out["reply"]

    # live="false" never fans out (it is truthy in Python)
    def boom(url, timeout=None):
        raise AssertionError("network touched")

    offline = union_catalog_query(
        "find", query="pride", live="false", home=home, fetcher=boom)
    assert offline["ok"] and offline["live"] is False
    assert offline["count"] == 1

    empty = union_catalog_query(
        "find", query="zzzqqq nonexistent", live=False, home=home)
    assert empty["ok"] and empty["count"] == 0
    assert "couldn't find" in empty["reply"]
    assert "Nothing invented" in empty["reply"]

    # works paging over seeded records: no repeat/skip, exact total
    home2 = tmp_path / "home2"
    _seed(home2, 5)
    seen = []
    for offset in (0, 2, 4):
        page = union_catalog_query(
            "works", home=home2, limit=2, offset=offset)
        assert page["total"] == 5
        seen += [w["canonical_id"] for w in page["works"]]
    assert len(seen) == len(set(seen)) == 5
    filtered = union_catalog_query(
        "works", home=home2, query="number 3")
    assert filtered["total"] == 1
    # find probe-row paging names the floor
    probe = union_catalog_query(
        "find", query="book number", live=False, home=home2,
        limit=2)
    assert probe["count"] == 2 and probe["has_more"]
    assert probe["total_is_floor"] is True and probe["total"] == 3


def test_work_holdings_merges_unmerge_export(tmp_path):
    home = tmp_path / "home"
    catalog = UnionCatalog(str(home))
    catalog.ingest([Candidate(
        title="Pride and Prejudice", authors=["Jane Austen"],
        identifiers={"isbn": "9780141439518",
                     "openlibrary": "/works/OL1W"},
        source_id="openlibrary", source_ref="https://x/OL1W",
        format="ebook")], "openlibrary", health="live")
    catalog.ingest([Candidate(
        title="Pride and Prejudice", authors=["Austen, Jane"],
        identifiers={"gutenberg": "1342"},
        source_id="gutenberg", source_ref="https://x/1342",
        format="EPUB")], "gutenberg", health="dead")
    canonical = "work:isbn:9780141439518"

    shown = union_catalog_query("show", work_id=canonical, home=home)
    assert shown["ok"] and shown["action"] == "work"
    assert "unavailable right now" in shown["reply"]  # dead, listed
    holdings = union_catalog_query(
        "holdings", work_id=canonical, home=home, limit=1)
    assert holdings["total"] == 2 and holdings["has_more"]
    rest = union_catalog_query(
        "holdings", work_id=canonical, home=home, limit=1, offset=1)
    assert (holdings["holdings"][0]["source_id"]
            != rest["holdings"][0]["source_id"])
    merges = union_catalog_query("merges", home=home)
    assert merges["total"] == 1
    merged_id = merges["merges"][0]["merged_id"]

    missing = union_catalog_query(
        "work", work_id="work:nope", home=home)
    assert missing["error_kind"] == "not_found"
    no_merge = union_catalog_query(
        "unmerge", work_id=canonical, merged_id="work:nope",
        home=home)
    assert no_merge["error_kind"] == "not_found"

    undone = union_catalog_query(
        "unmerge", work_id=canonical, merged_id=merged_id, home=home)
    assert undone["ok"] and "stands alone" in undone["reply"]
    assert union_catalog_query("works", home=home)["total"] == 2

    exported = union_catalog_query("export", home=home)
    assert exported["ok"] and exported["works"] == 2
    lines = [json.loads(line) for line in
             (home / "data" / "union_catalog.jsonl")
             .read_text().splitlines() if line]
    assert len(lines) == 2
    escape = union_catalog_query(
        "export", home=home, path=str(tmp_path / "outside.jsonl"))
    assert escape["error_kind"] == "refused"
    assert not (tmp_path / "outside.jsonl").exists()


def test_refresh_add_source_and_corrupt_store(tmp_path):
    home = tmp_path / "home"
    refreshed = union_catalog_query(
        "refresh", home=home, fetcher=_fetcher)
    assert refreshed["ok"] and refreshed["total"] == 3
    assert {r["status"] for r in refreshed["sources"]} == {"live"}
    sources = union_catalog_query("sources", home=home)
    health = {r["id"]: r["health"] for r in sources["sources"]}
    assert health["openlibrary"] == "live"
    assert health["owner"] == "unknown"

    try:
        added = union_catalog_query(
            "add_source", source_id="wave196test", label="Test",
            licence="public domain", legal_basis="open collection",
            home=home)
        assert added["ok"] and added["row"]["label"] == "Test"
        duplicate = union_catalog_query(
            "add_source", source_id="owner", label="Hijack",
            legal_basis="open collection", home=home)
        assert duplicate["error_kind"] == "refused"
        assert LAWFUL_SOURCES["owner"]["label"] == "Your library"
    finally:
        LAWFUL_SOURCES.pop("wave196test", None)

    # corrupt store shapes quarantine + reseed, named, never crash
    home2 = tmp_path / "home2"
    store = home2 / "data" / "union_catalog.json"
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps(
        {"works": {"a": "nope"}, "merges": {},
         "source_health": {"x": "nope"}}))
    out = union_catalog_query("status", home=home2)
    assert out["ok"] and out["works"] == 0
    assert out["store_quarantined"] is True
    assert list(store.parent.glob("union_catalog.json.corrupt-*"))


def test_organ_garbage_root_fixes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    assert default_store_path() == str(
        tmp_path / "nmhome" / "data" / "union_catalog.json")
    with pytest.raises(ValueError):
        default_store_path(123)
    for kwargs in ({"source_id": 123, "label": "x", "licence": "y",
                    "legal_basis": "z"},
                   {"source_id": "bad id!", "label": "x",
                    "licence": "y", "legal_basis": "z"},
                   {"source_id": "owner", "label": "x",
                    "licence": "y", "legal_basis": "z"}):
        with pytest.raises(ValueError):
            register_source(**kwargs)
    assert parse_catalog_request(123) is None
    assert Holding.from_dict(
        {"authors_as_listed": "Jane"}).authors_as_listed == ["Jane"]
    with pytest.raises(ValueError):
        Holding.from_dict({"fetched_at": "abc"})
    with pytest.raises(ValueError):
        WorkRecord.from_dict({"holdings": "x"})
    assert WorkRecord.from_dict(
        {"authors": "Jane"}).authors == ["Jane"]
    with pytest.raises(ValueError):
        MergeRecord.from_dict({"snapshot": [1]})

    # upstream garbage rows are skipped, never crash the leg
    found, status, _ = search_openlibrary(
        "x", fetcher=lambda u, timeout=None: {"docs": [
            "nope", {"title": "T", "key": "/works/1",
                     "author_name": "Jane"}]})
    assert status == "live" and found[0].authors == ["Jane"]
    found, _, _ = search_archiveorg(
        "x", fetcher=lambda u, timeout=None: {"response": {"docs": [
            {"identifier": "i1", "title": "T",
             "creator": ["A", "B"]}]}})
    assert found[0].authors == ["A, B"]
    found, _, _ = search_gutenberg(
        "x", fetcher=lambda u, timeout=None: {"results": [
            {"title": "T", "id": True, "authors": []},
            {"title": "U", "id": 2, "authors": ["Jane"],
             "formats": []}]})
    assert [c.title for c in found] == ["U"]
    assert found[0].authors == ["Jane"]
    for leg in (search_openlibrary, search_archiveorg,
                search_gutenberg):
        with pytest.raises(ValueError):
            leg(123)
        with pytest.raises(ValueError):
            leg("x", limit=True)
        with pytest.raises(ValueError):
            leg("x", limit=-1)

    catalog = UnionCatalog(str(tmp_path / "home"))
    with pytest.raises(ValueError):
        catalog.find(123)
    with pytest.raises(ValueError):
        catalog.find("x", live="false")
    with pytest.raises(ValueError):
        catalog.list_works(limit="5")
    with pytest.raises(ValueError):
        catalog.ingest("nope", "owner")
    with pytest.raises(ValueError):
        catalog.ingest([Candidate(title=123)], "owner")
    with pytest.raises(ValueError):
        catalog.ingest([], "owner", health="bogus")
    with pytest.raises(ValueError):
        catalog.export_aac(123)
    assert catalog.get(123) is None
    assert catalog.unmerge(123, None) is False
    store = UnionCatalogStore(tmp_path / "c.json")
    store._health["x"] = {"status": "dead", "fail_count": "abc"}
    store.record_health("x", "dead", error="down")
    assert store.health("x")["fail_count"] == 1


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    _seed(tmp_path, 3)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_union_catalog(req(
        {"action": "works", "limit": "2", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 3
    assert payload["count"] == 2 and payload["has_more"]
    status, _ctype, raw = svc.h_devon_union_catalog(req(
        {"action": "status"}))
    assert json.loads(raw)["works"] == 3
    status, _ctype, raw = svc.h_devon_union_catalog(req(
        body={"action": "find", "query": "book number 1",
              "live": False}, command="POST"))
    assert json.loads(raw)["count"] >= 1

    for query, body, command, code in (
            ({"action": "find", "query": "dune"}, None, "GET", 400),
            ({"action": "export"}, None, "GET", 400),
            ({"action": "status", "path": "/tmp/x"}, None, "GET", 400),
            ({"action": "work", "work_id": "work:nope"},
             None, "GET", 404),
            (None, {"action": "add_source", "source_id": "owner",
                    "legal_basis": "open"}, "POST", 403),
            (None, {"action": "export", "path": "/etc/x.jsonl"},
             "POST", 403),
            (None, {"action": "find", "query": "dune",
                    "limit": True}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_union_catalog(
                req(query, body=body, command=command))
        assert exc.value.status == code

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/union-catalog",
            "devon_union_catalog") in ROUTES
    assert ("POST", "/v1/devon/union-catalog",
            "devon_union_catalog") in ROUTES
    assert "GET /v1/devon/union-catalog" in ROUTE_DOCS
    assert "POST /v1/devon/union-catalog" in ROUTE_DOCS
    assert union_catalog_is_write("find")
    assert not union_catalog_is_write("works")

    # brain tool: same query, historical shapes, garbage named
    tools = {}

    class _Registry:
        context = SimpleNamespace(
            settings=SimpleNamespace(home=str(tmp_path)))

        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = tools["union_catalog"]
    found = tool(action="find", query="book number 2", live="false")
    assert found["ok"] and len(found["works"]) >= 1
    assert "Book Number" in found["reply"]
    canonical = found["works"][0]["canonical_id"]
    assert tool(action="show", id=canonical)["ok"]
    assert len(tool(action="list")["works"]) == 3
    assert tool(action="status")["works"] == 3
    assert tool(action="bogus")["ok"] is False
    assert tool(action="find", query="x", limit="many")["ok"] is False
    assert tool(action=123)["ok"] is False
    assert format_union_catalog_query(
        {"ok": False, "error": "nope"}) == "Union catalogue: nope"
