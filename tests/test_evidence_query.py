"""Wave 192: evidence parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.research.extraction import (
    Cell,
    EvidenceReviewStore,
    EvidenceTable,
    Paper,
    PaperSet,
    _default_home,
    default_schema,
    export_ris,
    format_evidence_reply,
    retrieve_papers,
)
from nomorals.research.screening import InclusionCriteria, screen_papers
from nomorals.tools.evidence import (
    evidence_is_write,
    evidence_query,
    format_evidence_query,
    register,
)

QUESTION = "Does vitamin D supplementation reduce respiratory infections?"
ABSTRACT_A = (
    "We conducted a randomized controlled trial of 240 adults with "
    "vitamin D deficiency. Participants received daily vitamin D3 or "
    "placebo for 12 weeks. Vitamin D supplementation reduced "
    "respiratory infections by 22 percent compared with placebo. "
    "No serious adverse events were reported.")
ABSTRACT_B = (
    "In a prospective cohort study of 1150 adults followed for two "
    "years, we found no significant difference in respiratory "
    "infection rates between participants with sufficient vitamin D "
    "and those with deficiency. The findings do not support routine "
    "supplementation for infection prevention.")


def _inverted(text):
    index = {}
    for pos, word in enumerate(text.split()):
        index.setdefault(word, []).append(pos)
    return index


def _fake_fetchers():
    def fake_json(url, timeout=15):
        if "openalex" in url:
            return {"results": [{
                "doi": "https://doi.org/10.1000/VITD-RCT",
                "title": "Vitamin D supplementation and respiratory "
                         "infection: a randomized controlled trial",
                "publication_year": 2023, "cited_by_count": 42,
                "authorships": [{"author": {
                    "display_name": "A. Smith"}}],
                "abstract_inverted_index": _inverted(ABSTRACT_A)}]}
        return {"data": [{
            "title": "Vitamin D and respiratory infections: "
                     "a prospective cohort study",
            "year": 2022, "citationCount": 17,
            "externalIds": {"DOI": "10.1000/vitd-cohort"},
            "url": "https://www.semanticscholar.org/paper/x",
            "authors": [{"name": "C. Lee"}],
            "abstract": ABSTRACT_B}]}

    def fake_text(url, timeout=15):
        return """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Vitamin D and immunity: a review</title>
<id>http://arxiv.org/abs/2401.00001v1</id>
<author><name>D. Ray</name></author>
<summary>This review surveys the evidence linking vitamin D status
to immune function.</summary>
<published>2024-01-02T00:00:00Z</published></entry>
</feed>"""

    return fake_json, fake_text


def _ask(home):
    fake_json, fake_text = _fake_fetchers()
    out = evidence_query("ask", question=QUESTION, home=home,
                         fetch_json=fake_json, fetch_text=fake_text)
    assert out["ok"], out
    return out


def test_catalogue_sources_columns_criteria_paged_nothing_written(
        tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 16, 5):
        out = evidence_query("actions", limit=5, offset=offset,
                             home=home)
        assert out["ok"] and out["total"] == 16
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 16
    assert out["post_only"] == ["table", "ris", "ask"]
    assert evidence_is_write("csv")  # alias resolves
    assert not evidence_is_write("list")
    assert out["sources"] == ["OpenAlex", "Semantic Scholar",
                              "arXiv"]
    assert out["columns"] == ["claim", "method", "result",
                              "stance"]
    sources = []
    for offset in range(0, 3, 2):
        out = evidence_query("sources", limit=2, offset=offset,
                             home=home)
        assert out["ok"] and out["total"] == 3
        sources += [r["name"] for r in out["sources"]]
    assert sources == ["openalex", "semantic_scholar", "arxiv"]
    columns = evidence_query("schema", query="stance", home=home)
    assert [r["name"] for r in columns["columns"]] == ["stance"]
    assert columns["columns"][0]["value_type"] == "yes_no"
    criteria = evidence_query("criteria", home=home)
    assert criteria["total"] == 6
    by_field = {r["field"]: r["value"]
                for r in criteria["criteria"]}
    assert by_field["require_abstract"] is True
    assert by_field["min_year"] is None
    status = evidence_query("status", home=home)
    assert status["default_max_papers"] == 10
    assert "OpenAlex" in status["source"]
    assert "Provenance:" in format_evidence_query(status)
    assert "Sources (3):" in format_evidence_query(
        evidence_query("sources", home=home))
    assert not (tmp_path / "home").exists()  # reads touch nothing
    bad = evidence_query("explode", home=home)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert format_evidence_query(bad).startswith("Evidence: ")


def test_ask_and_review_scoped_reads_exact(tmp_path):
    home = str(tmp_path / "home")
    out = _ask(home)
    assert out["papers_screened"] == 3
    assert out["papers_included"] == 3
    assert out["total"] == 3 and out["count"] == 3
    assert "22 percent" in out["reply"]
    assert "disagree" in out["reply"].lower()
    rid = out["review_id"]
    # DOI case normalised; OpenAlex authorships parsed
    papers = evidence_query("papers", review_id=rid, home=home)
    by_doi = {r["doi"]: r for r in papers["papers"]}
    assert by_doi["10.1000/vitd-rct"]["authors"] == ["A. Smith"]
    # paged cells/decisions/reviews never repeat or skip
    cells = []
    for offset in range(0, 12, 5):
        page = evidence_query("cells", review_id=rid, limit=5,
                              offset=offset, home=home)
        assert page["ok"] and page["total"] == 12
        cells += [(r["paper_id"], r["column"])
                  for r in page["cells"]]
    assert len(cells) == len(set(cells)) == 12
    assert page["has_more"] is False
    decisions = evidence_query("decisions", review_id=rid,
                               home=home)
    assert decisions["total"] == 3
    assert decisions["counts"] == {"include": 3}
    reviews = evidence_query("list", query="vitamin", home=home)
    assert reviews["total"] == 1
    assert reviews["reviews"][0]["id"] == rid
    review = evidence_query("show", review_id=rid, home=home)
    assert review["ok"] and review["id"] == rid
    assert "22 percent" in review["reply"]
    latest = evidence_query("latest", home=home)
    assert latest["review_id"] == rid
    synthesis = evidence_query("synthesis", review_id=rid,
                               home=home)
    assert synthesis["synthesis_source"] == "stored"
    assert "disagree" in synthesis["synthesis"]["summary"]
    table = evidence_query("table", review_id=rid, home=home)
    assert table["cells"] == 12 and table["papers"] == 3
    assert Path(table["csv_path"]).is_file()
    # a recorded csv_path whose file vanished is re-exported,
    # never reported as if it still existed
    Path(table["csv_path"]).unlink()
    again = evidence_query("table", review_id=rid, home=home)
    assert Path(again["csv_path"]).is_file()
    ris = evidence_query("ris", review_id=rid, home=home)
    assert ris["papers"] == 3
    assert "TY  - JOUR" in Path(ris["ris_path"]).read_text(
        encoding="utf-8")
    assert "Papers (3):" in format_evidence_query(papers)
    assert "Provenance:" in format_evidence_query(out)


def test_validation_before_store_or_network_touch(tmp_path):
    home = str(tmp_path / "home")

    class SpyStore:
        load_error = ""
        path = "spy"

        def __init__(self):
            self.calls = []

        def list(self):
            self.calls.append("list")
            return []

        def get(self, review_id):
            self.calls.append("get")
            return None

        def latest(self):
            self.calls.append("latest")
            return None

        def save(self, review):
            self.calls.append("save")

    spy = SpyStore()
    fetched = []

    def fake_json(url, timeout=15):
        fetched.append(url)
        return {"results": [], "data": []}

    bad = [
        ("sources", {"limit": True}),
        ("sources", {"limit": 2.5}),
        ("sources", {"limit": "3"}),
        ("sources", {"offset": -1}),
        ("ask", {}),                              # missing question
        ("ask", {"question": "  "}),
        ("ask", {"question": QUESTION, "max_papers": -1}),
        ("ask", {"question": QUESTION, "max_papers": True}),
        ("ask", {"question": QUESTION, "max_papers": 1.5}),
        ("review", {}),                           # missing review_id
        ("papers", {"review_id": 3}),
        ("status", {"question": QUESTION}),       # irrelevant field
        ("reviews", {"review_id": "x"}),
        ("review", {"review_id": "x", "query": "y"}),
        ("reviews", {"max_papers": 5}),
        ("ask", {"question": QUESTION, "review_id": "x"}),
        (3, {}),
    ]
    for action, kw in bad:
        out = evidence_query(action, home=home, store=spy,
                             fetch_json=fake_json, **kw)
        assert not out["ok"], (action, kw, out)
        assert out["error_kind"] == "bad_input"
    assert spy.calls == []       # validation before store touch
    assert fetched == []         # ...and before any network
    assert not (tmp_path / "home").exists()


def test_honest_errors_no_papers_down_corrupt(tmp_path):
    home = str(tmp_path / "home")
    missing = evidence_query("review", review_id="ghost", home=home)
    assert missing["error_kind"] == "not_found"
    latest = evidence_query("latest", home=home)
    assert latest["error_kind"] == "not_found"
    # sources answered, no papers: honest not_found, recorded
    out = evidence_query(
        "ask", question="xqzvk blorp frobnication", home=home,
        fetch_json=lambda url, timeout=15: {"results": [],
                                            "data": []},
        fetch_text=lambda url, timeout=15: "<feed/>")
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "no papers" in out["error"].lower()
    assert out["papers_included"] == 0 and out["review_id"]
    assert "no papers" in format_evidence_query(out).lower()
    # every source down: unavailable, never invented
    out = evidence_query(
        "ask", question="xqzvk blorp", home=home,
        fetch_json=lambda url, timeout=15: None,
        fetch_text=lambda url, timeout=15: None)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert all("unavailable" in note for note in out["sources"])
    # corrupt store: named unavailable, bytes never overwritten
    store_path = tmp_path / "home" / "data" / "evidence_reviews.json"
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.write_text("{not json", encoding="utf-8")
    out = evidence_query("reviews", home=home)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "corrupt" in out["error"]
    fake_json, fake_text = _fake_fetchers()
    out = evidence_query("ask", question=QUESTION, home=home,
                         fetch_json=fake_json, fetch_text=fake_text)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert store_path.read_text(encoding="utf-8") == "{not json"


def test_organ_garbage_types_and_payload_root_fixes():
    # a bare-string authors field is one author, never char-split
    paper = Paper(title="T", authors="Smith", year="2023",
                  citations=0)
    assert paper.authors == ["Smith"]
    assert paper.year == 2023 and paper.citations == 0
    with pytest.raises(TypeError):
        Paper(title=123)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Cell(paper_id="p", column="claim", value="v",
             quote=123)  # type: ignore[arg-type]
    # criteria garbage is named; stored criteria sanitize
    with pytest.raises(TypeError):
        InclusionCriteria(min_year="2020")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        InclusionCriteria(require_abstract="yes")  # type: ignore[arg-type]
    criteria = InclusionCriteria.from_dict(
        {"min_year": "2020", "keywords_include": "vitamin",
         "require_abstract": "yes"})
    assert criteria.min_year == 2020
    assert criteria.keywords_include == ["vitamin"]
    assert criteria.require_abstract is True
    # a string keyword is one keyword, not one-letter exclusions
    screened = screen_papers(
        [Paper(title="Cat behaviour",
               abstract="Cats sleep all day long here.")],
        InclusionCriteria(keywords_exclude="dog"))
    assert screened[0].decision == "include"
    with pytest.raises(TypeError):
        screen_papers("papers", InclusionCriteria())  # type: ignore[arg-type]
    # one junk upstream item degrades itself, never the source;
    # a bare source name is one source, never char-split
    papers, notes = retrieve_papers(
        "vitamin D", sources="openalex",
        fetch_json=lambda url, timeout=15: {"results": [
            "junk", {"title": 123},
            {"title": "Real paper", "publication_year": "2021",
             "doi": "https://doi.org/10.1000/ABC",
             "cited_by_count": "many",
             "abstract_inverted_index": {"word": [True, 0],
                                         "here": [1]}}]})
    assert len(papers) == 1
    assert papers[0].doi == "10.1000/abc"
    assert papers[0].year == 2021
    assert papers[0].citations is None
    assert papers[0].abstract == "word here"
    assert "1 paper" in notes[0]
    papers, notes = retrieve_papers(
        "vitamin D", sources=("arxiv",),
        fetch_text=lambda url, timeout=15: 123)
    assert papers == [] and "unavailable" in notes[0]
    with pytest.raises(TypeError):
        retrieve_papers("q", limit=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        retrieve_papers("  ")


def test_organ_store_export_and_format_root_fixes(tmp_path,
                                                  monkeypatch):
    # corrupt store refuses save and keeps the owner's bytes
    path = tmp_path / "reviews.json"
    path.write_text("{broken", encoding="utf-8")
    store = EvidenceReviewStore(str(path))
    assert store.load_error
    with pytest.raises(RuntimeError):
        store.save({"id": "r1", "question": "q"})
    assert path.read_text(encoding="utf-8") == "{broken"
    # junk stored rows degrade themselves, never the listing
    path.write_text(json.dumps({"reviews": {
        "junk": "nope",
        "r2": {"id": "r2", "question": "q",
               "created_at": "soon", "papers_included": "many"}}}),
        encoding="utf-8")
    store = EvidenceReviewStore(str(path))
    assert store.list() == [{"id": "r2", "question": "q",
                             "created_at": 0.0,
                             "papers_included": 0}]
    with pytest.raises(ValueError):
        store.save({"question": "no id"})
    # a stored cell with no quote is dropped and counted
    table = EvidenceTable.from_dict({
        "paper_set": {"id": "s", "query": "q", "papers": []},
        "schema": default_schema("q").to_dict(),
        "cells": [{"paper_id": "p", "column": "claim",
                   "value": "v", "quote": ""}, "junk"],
        "dropped_unverified": 3})
    assert table.cells == []
    assert table.dropped_unverified == 5
    # garbage synthesis renders, 0 citations is named
    paper = Paper(title="T title here now", year=2020,
                  source="arXiv", citations=0,
                  abstract="Alpha beta gamma delta epsilon zeta.")
    reply = format_evidence_reply({
        "ok": True, "question": "q", "papers_included": 1,
        "papers_screened": 1,
        "table": EvidenceTable(
            PaperSet(id="s", query="q", papers=[paper]),
            default_schema("q"), []).to_dict(),
        "synthesis": {"summary": "s",
                      "disagreements": [{"values": []}, "junk"],
                      "unanswered": ["claim", 3]},
        "sources": "not-a-list", "csv_path": 123})
    assert "0 citations" in reply
    assert "Still unanswered: claim." in reply
    # RIS fields cannot forge extra fields with newlines
    ris_path = export_ris(
        [Paper(title="Line one\nTY  - FAKE",
               authors=["A\nB"], abstract="x\ny")],
        tmp_path / "out.ris")
    text = Path(ris_path).read_text(encoding="utf-8")
    assert text.count("TY  - ") == 1
    assert "TI  - Line one TY - FAKE" in text
    with pytest.raises(ValueError):
        export_ris([], "  ")
    # a blank home is no home named, never a "  " directory
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    assert _default_home("  ") == tmp_path / "nmhome"
    with pytest.raises(TypeError):
        _default_home(123)  # type: ignore[arg-type]


def test_endpoint_reads_writes_and_brain_parity(tmp_path,
                                                monkeypatch):
    home = tmp_path / "home"
    out = _ask(str(home))
    rid = out["review_id"]
    monkeypatch.setenv("NM_HOME", str(home))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_evidence(req(
        {"action": "papers", "review_id": rid, "limit": "2",
         "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 1
    assert payload["total"] == 3
    status, _ctype, raw = svc.h_devon_evidence(req(
        {"action": "sources", "limit": "2"}))
    assert json.loads(raw)["total"] == 3
    status, _ctype, raw = svc.h_devon_evidence(req(
        body={"action": "ris", "review_id": rid},
        command="POST"))
    assert status == 200 and json.loads(raw)["papers"] == 3
    with pytest.raises(HttpError) as exc:  # question POST-only
        svc.h_devon_evidence(req(
            {"action": "ask", "question": QUESTION}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # table is a write
        svc.h_devon_evidence(req(
            {"action": "table", "review_id": rid}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_evidence(req(
            body={"action": "sources", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # missing question
        svc.h_devon_evidence(req(body={"action": "ask"},
                                 command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # unknown review
        svc.h_devon_evidence(req(
            {"action": "review", "review_id": "ghost"}))
    assert exc.value.status == 404
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/evidence", "devon_evidence") in ROUTES
    assert ("POST", "/v1/devon/evidence",
            "devon_evidence") in ROUTES
    assert "GET /v1/devon/evidence" in ROUTE_DOCS
    assert "POST /v1/devon/evidence" in ROUTE_DOCS

    # brain tool parity: same organ, legacy shapes preserved
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home_path=str(home)))
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    tool = registered["evidence"]
    listed = tool(action="list")
    assert listed["ok"] and len(listed["reviews"]) == 1
    shown = tool(action="show", review_id=rid)
    assert shown["ok"] and shown["id"] == rid
    assert "22 percent" in shown["reply"]
    table = tool(action="table", review_id=rid)
    assert table == {"ok": True, "review_id": rid,
                     "csv_path": table["csv_path"], "cells": 12,
                     "papers": 3}
    ghost = tool(action="show", review_id="ghost")
    assert ghost["ok"] is False and "ghost" in ghost["error"]
    with pytest.raises(ValueError):  # unknown action still raises
        tool(action="explode")
    with pytest.raises(ValueError):  # missing question raises
        tool(action="ask")
    with pytest.raises(ValueError):  # garbage limit not coerced
        tool(action="ask", question=QUESTION, limit="many")
    # ask through the brain with an injected retrieval leg;
    # limit=0 is unlimited, not clamped to 1
    seen = {}

    def fake_retrieve(query, limit=10, fetch_json=None,
                      fetch_text=None, sources=None):
        seen["limit"] = limit
        return [Paper(title="Vitamin D trial results here",
                      year=2023, doi="10.1000/x", source="OpenAlex",
                      abstract=ABSTRACT_A, citations=1)], \
            ["OpenAlex: 1 paper(s)"]

    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers",
        fake_retrieve)
    answer = tool(question=QUESTION, limit=0)
    assert answer["ok"] and seen["limit"] == 0
    assert "22 percent" in answer["reply"]
