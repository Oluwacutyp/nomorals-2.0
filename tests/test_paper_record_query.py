"""Wave 199: paper-record parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.research.paper_records import (
    CitationEdge,
    PaperRecord,
    PaperRecordStore,
    check_feeds,
    classify_citation_intent,
    ensure_tldr,
    fetch_influential_citations,
    fetch_paper_record,
    format_record_reply,
    local_tldr,
    open_record_store,
    search_records,
)
from nomorals.tools.paper_record import (
    PAPER_RECORD_QUERY_ACTIONS,
    format_paper_record_query,
    paper_record_is_write,
    paper_record_query,
    register,
)

# Synthetic fixture payloads in the live Semantic Scholar shape;
# no claim about any real paper is made here.
RECORD = {
    "paperId": "fixture001",
    "title": "Morning light and sleep onset in shift workers",
    "abstract": "Bright morning light shortened sleep onset by "
                "23 minutes in night-shift workers.",
    "venue": "Journal of Sleep Research",
    "year": 2024,
    "authors": [{"name": "Ada Lovelace"}, {"name": "Grace Hopper"}],
    "citationCount": 1842,
    "referenceCount": 41,
    "influentialCitationCount": 2,
    "externalIds": {"DOI": "10.1111/jsr.12345"},
    "url": "https://www.semanticscholar.org/paper/fixture001",
    "openAccessPdf": {"url": "https://example.org/jsr12345.pdf"},
    "fieldsOfStudy": ["Medicine"],
    "tldr": {"model": "tldr@v2.0.0",
             "text": "Morning light helps shift workers sleep."},
}
CITATIONS = {"data": [
    {"citingPaper": {"title": "Light therapy reviewed",
                     "authors": [{"name": "R. Review"}],
                     "year": 2025, "citationCount": 11},
     "contexts": ["Thermometry of sleep was introduced by "
                  "Lovelace et al."],
     "intents": ["background"], "isInfluential": True},
    {"citingPaper": {"title": "Using actigraphy at scale",
                     "authors": [{"name": "M. Osei"}],
                     "year": 2026, "citationCount": 4},
     "contexts": ["Using the method of Lovelace et al., we "
                  "measured onset."],
     "intents": [], "isInfluential": True},
    {"citingPaper": {"title": "A passing mention",
                     "authors": [{"name": "P. Pass"}],
                     "year": 2026, "citationCount": 300},
     "contexts": ["See Lovelace et al."],
     "intents": ["background"], "isInfluential": False},
]}
SEARCH = {"total": 3, "data": [
    {"paperId": "fixture001", "title": RECORD["title"],
     "year": 2024, "authors": [{"name": "Ada Lovelace"}]},
    {"paperId": "fixture002", "title": "Evening light and waking",
     "year": 2023, "authors": [{"name": "Grace Hopper"}]},
    {"paperId": "fixture003", "title": "Nap timing in pilots",
     "year": 2022, "authors": [{"name": "A. Quiet"}]},
]}


def _fetch(url, timeout=20):
    if "citations" in url:
        return CITATIONS
    if "paper/search" in url:
        return SEARCH
    if "paper/" in url:
        return RECORD
    return None


def _record(home):
    out = paper_record_query(
        "record", query="10.1111/jsr.12345", home=home,
        fetch_json=_fetch)
    assert out["ok"], out
    return out


def test_catalogue_status_intents_paged_reads_create_nothing(tmp_path):
    home = tmp_path / "home"
    pages = [paper_record_query(a, home=home, limit=5, offset=o)
             for a, o in (("status", 0), ("actions", 5),
                          ("home", 10))]
    assert pages[0]["total"] == 13 == len(PAPER_RECORD_QUERY_ACTIONS)
    names = [r["name"] for p in pages for r in p["catalogue"]]
    assert names == list(PAPER_RECORD_QUERY_ACTIONS)  # no repeat/skip
    assert pages[0]["has_more"] and not pages[2]["has_more"]
    assert pages[0]["post_only"] == [
        "record", "search", "watch", "unwatch", "check_feeds"]
    assert pages[0]["records"] == 0 and pages[0]["feeds"] == 0
    assert "full record" in pages[0]["reply"]
    assert "Provenance:" in pages[0]["reply"]
    assert not home.exists()  # reads create nothing

    intents = paper_record_query("intents", home=home, limit=3)
    assert intents["total"] == 4 and intents["has_more"]
    assert [r["name"] for r in intents["catalogue"]] == [
        "background", "methodology", "result"]
    rest = paper_record_query("intents", home=home, limit=3,
                              offset=3)
    assert [r["name"] for r in rest["catalogue"]] == ["other"]
    assert not rest["has_more"]
    filtered = paper_record_query("intents", home=home,
                                  query="method")
    assert filtered["total"] == 1

    empty = paper_record_query("list", home=home)
    assert empty["ok"] and empty["total"] == 0
    assert "None yet" in empty["reply"]
    feeds = paper_record_query("feeds", home=home)
    assert feeds["ok"] and feeds["total"] == 0
    checked = paper_record_query("check_feeds", home=home)
    assert checked["ok"] and checked["total_new"] == 0
    for action, kwargs in (("show", {"record_id": "nope"}),
                           ("influential", {"record_id": "nope"}),
                           ("unwatch", {"topic": "sleep"})):
        missing = paper_record_query(action, home=home, **kwargs)
        assert not missing["ok"], (action, missing)
        assert missing["error_kind"] == "not_found"
    assert not home.exists()


def test_validation_before_store_or_network(tmp_path):
    home = tmp_path / "home"
    calls = []

    def exploding(*args, **kwargs):
        calls.append(args)
        raise AssertionError("touched during validation")

    bad = [
        (("bogus",), {}),
        ((123,), {}),
        (("status",), {"limit": True}),
        (("status",), {"limit": "5"}),
        (("status",), {"limit": 2.5}),
        (("status",), {"offset": -1}),
        (("status",), {"query": 42}),
        (("status",), {"record_id": "fixture001"}),
        (("status",), {"topic": "sleep"}),
        (("show",), {"record_id": ["fixture001"]}),
        (("show",), {"record_id": "fixture001", "topic": "sleep"}),
        (("record",), {"fetch_json": exploding}),
        (("record",), {"query": "10.1/x", "topic": "sleep",
                       "fetch_json": exploding}),
        (("search",), {}),
        (("search",), {"query": 42, "fetch_json": exploding}),
        (("watch",), {}),
        (("watch",), {"topic": 42}),
        (("unwatch",), {"query": "sleep"}),
        (("list",), {"fetch_json": exploding}),
        (("feeds",), {"record_id": "fixture001"}),
        (("status",), {"home": 42}),
        (("record",), {"query": "x", "fetch_json": "nope"}),
    ]
    for args, kwargs in bad:
        kwargs.setdefault("home", home)
        out = paper_record_query(*args, **kwargs)
        assert not out["ok"], (args, kwargs, out)
        assert out["error_kind"] == "bad_input"
    assert calls == []
    assert not home.exists()  # validation touched nothing


def test_record_then_paged_rows_search_and_feeds(tmp_path):
    home = tmp_path / "home"
    first = _record(home)
    assert first["record_id"] == "fixture001" and first["stored"]
    assert first["record"]["tldr_source"] == "semantic-scholar"
    assert len(first["record"]["influential"]) == 2
    assert "1,842" in first["reply"]
    assert "Provenance:" in first["reply"]
    # Stored TLDR is reused on a re-fetch, never regenerated.
    again = _record(home)
    assert again["record"]["tldr"] == first["record"]["tldr"]

    def _all(action, key, **kwargs):
        rows, offset = [], 0
        while True:
            out = paper_record_query(
                action, home=home, limit=2, offset=offset, **kwargs)
            assert out["ok"], out
            rows.extend(out[key])
            if not out["has_more"]:
                assert out["total"] == len(rows)
                return rows, out
            offset += out["count"]

    # Two more stored records straight through the organ store.
    store = open_record_store(home)
    for pid, title in (("fixture002", "Evening light and waking"),
                       ("fixture003", "Nap timing in pilots")):
        store.save(PaperRecord(paper_id=pid, title=title,
                               year=2023))
    records, out = _all("list", "records")
    assert [r["paper_id"] for r in records] == [
        "fixture001", "fixture002", "fixture003"]
    assert "Paper records (3)" in out["reply"]
    filtered = paper_record_query("list", home=home, query="nap")
    assert filtered["total"] == 1

    shown = paper_record_query("show", record_id="fixture001",
                               home=home)
    assert shown["ok"] and shown["record"]["venue"]
    assert "open-access PDF" in shown["reply"]
    edges, out = _all("influential", "influential",
                      record_id="fixture001")
    assert [e["citing_title"] for e in edges] == [
        "Light therapy reviewed", "Using actigraphy at scale"]
    assert edges[1]["intents"] == ["methodology"]
    assert "Influential citations" in out["reply"]
    one = paper_record_query("influential", home=home,
                             record_id="fixture001",
                             query="actigraphy")
    assert one["total"] == 1

    searched, out = _all("search", "rows", query="sleep",
                         fetch_json=_fetch)
    assert [r["paper_id"] for r in searched] == [
        "fixture001", "fixture002", "fixture003"]
    assert "Papers for" in out["reply"]

    watched = paper_record_query("watch", topic="Sleep Science",
                                 home=home)
    assert watched["ok"] and watched["feeds"] == ["sleep science"]
    paper_record_query("watch", topic="nap timing", home=home)
    feeds, out = _all("feeds", "feeds")
    assert [f["topic"] for f in feeds] == [
        "nap timing", "sleep science"]
    assert "Watched topics (2)" in out["reply"]

    checked = paper_record_query("check_feeds", home=home,
                                 fetch_json=_fetch)
    assert checked["ok"] and checked["total_new"] == 6
    assert checked["total"] == 2
    assert "New papers" in checked["reply"]
    # Seen papers are reported exactly once.
    checked = paper_record_query("check_feeds", home=home,
                                 fetch_json=_fetch)
    assert checked["total_new"] == 0 and checked["total"] == 0
    status = paper_record_query("status", home=home)
    assert status["records"] == 3 and status["feeds"] == 2
    unwatched = paper_record_query("unwatch", topic="nap timing",
                                   home=home)
    assert unwatched["ok"] and unwatched["feeds"] == ["sleep science"]


def test_honest_miss_refused_unavailable_and_upstream(tmp_path):
    home = tmp_path / "home"
    miss = paper_record_query(
        "record", query="quasars made of cheese", home=home,
        fetch_json=lambda url, timeout=20: {"total": 0, "data": []})
    assert not miss["ok"] and miss["error_kind"] == "not_found"
    assert "no paper" in miss["error"]

    def dead(url, timeout=20):
        raise ConnectionError("source down")

    down = paper_record_query("record", query="10.1111/jsr.12345",
                              home=home, fetch_json=dead)
    assert not down["ok"] and down["error_kind"] == "upstream"
    assert "No record invented" in down["error"]
    down = paper_record_query("search", query="sleep", home=home,
                              fetch_json=lambda u, timeout=20: None)
    assert not down["ok"] and down["error_kind"] == "upstream"

    # A stored row with no title is refused, not shown invented.
    store_file = home / "data" / "paper_records.json"
    store_file.parent.mkdir(parents=True)
    store_file.write_text(json.dumps({
        "records": {"bare": {"paper_id": "bare"}},
        "feeds": {}}), encoding="utf-8")
    shown = paper_record_query("show", record_id="bare", home=home)
    assert not shown["ok"] and shown["error_kind"] == "refused"
    unknown = paper_record_query("show", record_id="nope", home=home)
    assert not unknown["ok"] and unknown["error_kind"] == "not_found"

    # The store path occupied by a directory is unavailable.
    store_file.unlink()
    store_file.mkdir()
    out = paper_record_query("status", home=home)
    assert not out["ok"] and out["error_kind"] == "unavailable"


def test_corrupt_store_quarantined_and_garbage_rows(tmp_path):
    home = tmp_path / "home"
    store_file = home / "data" / "paper_records.json"
    store_file.parent.mkdir(parents=True)
    store_file.write_text("{not json", encoding="utf-8")
    out = paper_record_query("status", home=home)
    assert out["ok"] and out["records"] == 0
    assert out["store_quarantined"]
    assert "quarantined" in out["note"]
    assert list(store_file.parent.glob(
        "paper_records.json.corrupt-*"))

    # Wrong shape quarantines too; garbage rows inside a valid
    # shape are skipped/cleaned, never a crash or a silent empty.
    store_file.write_text(json.dumps({"records": [1, 2]}),
                          encoding="utf-8")
    store = open_record_store(home)
    assert store.quarantined and store.list() == []
    store_file.write_text(json.dumps({
        "records": {
            "good": {"paper_id": "good", "title": "Real",
                     "year": "2024", "citation_count": True,
                     "authors": "Ada Lovelace",
                     "influential": "junk"},
            "badrow": "garbage",
        },
        "feeds": {
            "Sleep": {"last_checked": 42, "seen_ids": "fixture001"},
            "badfeed": "garbage",
        }}), encoding="utf-8")
    store = open_record_store(home)
    assert store.list() == [
        {"paper_id": "good", "title": "Real", "year": 2024,
         "citation_count": None}]
    assert store.get("badrow") is None
    assert store.get("good").authors == ["Ada Lovelace"]
    assert store.feeds() == ["badfeed", "sleep"]
    state = store.feed_state("sleep")
    assert state == {"last_checked": "",
                     "seen_ids": ["fixture001"]}
    edges = paper_record_query("influential", record_id="good",
                               home=home)
    assert edges["ok"] and edges["total"] == 0
    assert "nothing was invented" in edges["reply"]


def test_organ_garbage_root_fixes(tmp_path):
    record = PaperRecord.from_s2({
        "paperId": 42, "title": "Real", "authors": "Ada Lovelace",
        "year": "2024", "citationCount": True,
        "externalIds": "junk", "openAccessPdf": "junk",
        "fieldsOfStudy": "Medicine", "tldr": "junk",
        "abstract": 7, "venue": None})
    assert record.paper_id == "" and record.year == 2024
    assert record.authors == ["Ada Lovelace"]  # never char-split
    assert record.citation_count is None
    assert record.fields_of_study == ["Medicine"]
    assert record.open_access_pdf is None and record.tldr == ""
    with pytest.raises(ValueError):
        PaperRecord.from_s2("junk")
    with pytest.raises(ValueError):
        PaperRecord.from_s2({"title": 42})
    again = PaperRecord.from_dict(
        {"authors": "Ada Lovelace", "year": "2024",
         "external_ids": "junk", "influential": "junk",
         "fields_of_study": "Medicine",
         "citation_count": "12"})
    assert again.authors == ["Ada Lovelace"]
    assert again.citation_count == 12
    assert again.fields_of_study == ["Medicine"]
    assert PaperRecord.from_dict("junk").title == ""

    edge = CitationEdge.from_s2({
        "citingPaper": {"title": "Citer", "authors": "M. Osei",
                        "year": "2026", "citationCount": True},
        "contexts": "Using the method of Smith et al.",
        "intents": "background", "isInfluential": "yes"})
    assert edge.citing_authors == ["M. Osei"]
    assert edge.citing_year == 2026
    assert edge.citing_citations is None
    assert edge.intents == ["background"] and not edge.influential
    assert CitationEdge.from_dict(
        {"citing_authors": "M. Osei",
         "intents": "result"}).intents == ["result"]
    assert CitationEdge.from_dict("junk").citing_title == ""

    assert classify_citation_intent(
        "Using the method of Smith et al.") == "methodology"
    assert classify_citation_intent([42, None]) == "other"
    assert classify_citation_intent(None) == "other"
    assert local_tldr(42) == "" and local_tldr(None) == ""
    with pytest.raises(ValueError):
        ensure_tldr("junk")

    assert fetch_paper_record(42)[0] is None
    assert fetch_paper_record("10.1/x", fetch_json="nope")[0] is None
    assert "unavailable" in fetch_paper_record(
        "10.1/x", fetch_json=lambda u, timeout=20: 1 / 0)[1]
    rows, note = search_records("sleep", limit="junk",
                                fetch_json=lambda u, timeout=20: {
                                    "data": "junk"})
    assert rows == [] and "no papers" in note
    assert search_records(42)[0] == []
    assert fetch_influential_citations(42) == []
    assert fetch_influential_citations(
        "x", limit="junk", fetch_json="nope") == []

    store = PaperRecordStore(tmp_path / "records.json")
    assert store.get([1]) is None and store.get(42) is None
    assert store.watch(42) is False
    assert store.unwatch(42) is False
    assert store.feed_state(42) is None
    with pytest.raises(ValueError):
        store.save("junk")
    with pytest.raises(ValueError):
        store.save(PaperRecord(paper_id="", title="No id"))
    with pytest.raises(ValueError):
        PaperRecordStore(42)
    with pytest.raises(ValueError):
        check_feeds("junk")
    # A dead source leaves feed state untouched for the next tick.
    store.watch("sleep")
    assert check_feeds(
        store, fetch_json=lambda u, timeout=20: None) == []
    assert store.feed_state("sleep")["last_checked"] == ""

    assert "paper record failed" in format_record_reply("junk")
    assert "📄" in format_record_reply(
        {"ok": True, "record": {"title": "Real",
                                "authors": "Ada Lovelace",
                                "citation_count": True,
                                "fields_of_study": "Medicine",
                                "influential": "junk"}})


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    _record(tmp_path)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_paper_record(req(
        {"action": "influential", "record_id": "fixture001",
         "limit": "1", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 1
    assert payload["has_more"] and payload["total"] == 2
    status, _ctype, raw = svc.h_devon_paper_record(req(
        {"action": "show", "record_id": "fixture001"}))
    assert "Morning light" in json.loads(raw)["reply"]
    status, _ctype, raw = svc.h_devon_paper_record(req(
        body={"action": "watch", "topic": "sleep science"},
        command="POST"))
    assert json.loads(raw)["ok"]

    # POST record/search honesty without the network: the
    # organ's miss and dead source, via the injected fetcher
    # the query composes.
    import nomorals.tools.paper_record as pr_tool
    monkeypatch.setattr(
        pr_tool, "fetch_paper_record",
        lambda *a, **k: (None, "Semantic Scholar: no paper "
                               "for 'quasars cheese'."))
    monkeypatch.setattr(
        pr_tool, "search_records",
        lambda *a, **k: ([], "Semantic Scholar: unavailable — "
                             "no response. No results invented."))
    for query, body, command, code in (
            ({"action": "record", "query": "10.1/x"}, None,
             "GET", 400),
            ({"action": "search", "query": "sleep"}, None,
             "GET", 400),
            ({"action": "watch", "topic": "sleep"}, None,
             "GET", 400),
            ({"action": "unwatch", "topic": "sleep"}, None,
             "GET", 400),
            ({"action": "check_feeds"}, None, "GET", 400),
            ({"action": "list", "topic": "sleep"}, None, "GET", 400),
            ({"action": "show", "record_id": "nope"}, None,
             "GET", 404),
            (None, {"action": "record", "query": "quasars cheese"},
             "POST", 404),
            (None, {"action": "search", "query": "sleep"},
             "POST", 502),
            (None, {"action": "unwatch", "topic": "nope"},
             "POST", 404),
            (None, {"action": "list", "limit": True}, "POST", 400),
            (None, {"action": "list", "limit": 1.5}, "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_paper_record(
                req(query, body=body, command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/paper-record",
            "devon_paper_record") in ROUTES
    assert ("POST", "/v1/devon/paper-record",
            "devon_paper_record") in ROUTES
    assert "GET /v1/devon/paper-record" in ROUTE_DOCS
    assert "POST /v1/devon/paper-record" in ROUTE_DOCS
    assert paper_record_is_write("record")
    assert paper_record_is_write("check-feeds")
    assert not paper_record_is_write("influential")
    assert not paper_record_is_write("feeds")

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
    tool = tools["paper_record"]
    listed = tool(action="list")
    assert listed["ok"]
    assert listed["records"][0]["paper_id"] == "fixture001"
    shown = tool(action="show", record_id="fixture001")
    assert shown["ok"] and shown["record"]["title"]
    assert "Morning light" in shown["reply"]
    assert tool(action="feeds")["feeds"] == ["sleep science"]
    assert tool(action="watch", topic="naps")["watched"] == "naps"
    assert tool(action="unwatch", topic="naps")["unwatched"] == "naps"
    assert tool(action="unwatch", topic="naps")["error"] == \
        "no feed watched for 'naps'"
    assert tool(action="show", record_id="nope")["error"] == \
        "no stored record 'nope'"
    assert tool(action="watch")["ok"] is False
    assert tool(action="record", query="")["ok"] is False
    assert tool(action=123)["ok"] is False
    assert tool(action="list", query=42)["ok"] is False
    assert format_paper_record_query(
        {"ok": False, "error": "nope"}) == "Paper record: nope"
