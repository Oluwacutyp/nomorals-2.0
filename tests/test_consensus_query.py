"""Wave 201: consensus parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.research.consensus import (
    ConsensusStore,
    StanceVerdict,
    answer_consensus,
    build_meter,
    format_consensus_reply,
    is_binary_question,
    paper_weight,
    what_would_change_it,
)
from nomorals.research.extraction import Paper
from nomorals.tools.consensus import (
    CONSENSUS_QUERY_ACTIONS,
    consensus_is_write,
    consensus_query,
    format_consensus_query,
    register,
)

QUESTION = "Does vitamin D supplementation reduce respiratory infections?"


def _papers():
    return [
        Paper(title="Vitamin D and respiratory infection: a "
                    "randomized controlled trial",
              authors=["A. Smith"], year=2023, doi="10.1000/vitd-rct",
              source="OpenAlex", citations=42,
              abstract="We conducted a randomized controlled trial. "
                       "Vitamin D supplementation reduced "
                       "respiratory infections by 22 percent."),
        Paper(title="Vitamin D and respiratory infections: a "
                    "meta-analysis",
              authors=["G. Meta"], year=2024, doi="10.1000/vitd-meta",
              source="OpenAlex", citations=120,
              abstract="A meta-analysis found vitamin D "
                       "supplementation significantly reduced "
                       "respiratory infections by 18 percent."),
        Paper(title="Vitamin D in a winter cohort",
              authors=["H. Cohort"], year=2021,
              doi="10.1000/vitd-cohort-yes",
              source="Semantic Scholar", citations=8,
              abstract="In a cohort study, vitamin D "
                       "supplementation improved respiratory "
                       "outcomes and reduced infection episodes."),
        Paper(title="Vitamin D and respiratory infections: a "
                    "prospective cohort study",
              authors=["C. Lee"], year=2022, doi="10.1000/vitd-cohort",
              source="Semantic Scholar", citations=17,
              abstract="In a prospective cohort study, we found no "
                       "significant difference in respiratory "
                       "infection rates. The findings do not "
                       "support routine supplementation."),
    ]


def _fake_retrieve(papers):
    def fake(query, limit=10, fetch_json=None, fetch_text=None,
             sources=None):
        return list(papers), [f"OpenAlex: {len(papers)} paper(s)"]
    return fake


def _seeded(tmp_path, monkeypatch):
    store = ConsensusStore(str(tmp_path / "data" / "consensus.json"))
    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers",
        _fake_retrieve(_papers()))
    ans = answer_consensus(str(tmp_path), QUESTION, store=store,
                           now=2026)
    assert ans["ok"] and ans["meter"]["leading"] == "yes"
    return store, ans


class Exploding:
    path = "/nowhere/consensus.json"

    def __getattr__(self, name):
        raise AssertionError(f"store touched: {name}")


def test_catalogue_home_stances_depths_paged_touch_nothing(tmp_path):
    store = Exploding()
    out = consensus_query("actions", store=store, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(CONSENSUS_QUERY_ACTIONS) == 13
    assert out["has_more"] and out["post_only"] == ["ask"]
    page2 = consensus_query("actions", store=store, limit=5,
                            offset=5)
    names = [r["name"] for r in out["catalogue"] + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    stances = consensus_query("stances", store=store, limit=2,
                              offset=2)
    assert [r["name"] for r in stances["stances"]] == [
        "possibly", "mixed"]
    depths = consensus_query("depths", store=store)
    assert {r["name"]: r["papers"] for r in depths["depths"]} == {
        "quick": 10, "deep": 25}
    home = consensus_query("home", store=store, home=str(tmp_path))
    assert home["ok"]
    assert home["store_path"].endswith("data/consensus.json")
    assert "OpenAlex" in home["reply"]
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_or_source(tmp_path):
    store = Exploding()
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="list", limit=True),
        dict(action="list", limit=1.5),
        dict(action="list", limit=0),
        dict(action="list", offset=-1),
        dict(action="list", offset="1"),
        dict(action="ask"),
        dict(action="ask", question=42),
        dict(action="ask", question="Does x work?", depth="pro"),
        dict(action="ask", question="Does x work?", depth=42),
        dict(action="show"),
        dict(action="meter", review_id=42),
        dict(action="verdicts", review_id="cs1", stance="maybe"),
        dict(action="status", question="Does x work?"),
        dict(action="list", review_id="cs1"),
        dict(action="show", review_id="cs1", depth="deep"),
        dict(action="papers", review_id="cs1", stance="yes"),
        dict(action="list", home=42),
    ]
    for kwargs in bad:
        out = consensus_query(store=store, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    assert list(tmp_path.iterdir()) == []


def test_status_list_show_meter_paged_no_repeat_skip(
        tmp_path, monkeypatch):
    store, ans = _seeded(tmp_path, monkeypatch)
    rid = ans["review_id"]
    status = consensus_query("status", store=store)
    assert status["ok"] and status["reviews"] == 1
    assert status["latest_id"] == rid
    listed = consensus_query("list", store=store, query="vitamin")
    assert listed["total"] == 1
    assert listed["reviews"][0]["strength"] == "moderate"
    first = consensus_query("verdicts", store=store, review_id=rid,
                            limit=3)
    second = consensus_query("verdicts", store=store, review_id=rid,
                             limit=3, offset=3)
    assert (first["count"], first["total"], first["has_more"]) == \
        (3, 4, True)
    ids = [v["paper_id"] for v in first["verdicts"] + second["verdicts"]]
    assert len(ids) == len(set(ids)) == 4
    assert all(v["paper_title"] for v in first["verdicts"])
    no = consensus_query("verdicts", store=store, review_id=rid,
                         stance="no")
    assert no["total"] == 1
    assert "no significant difference" in no["verdicts"][0][
        "finding_quote"]
    dissent = consensus_query("dissent", store=store, review_id=rid)
    assert dissent["total"] == 1
    assert dissent["verdicts"][0]["stance"] == "no"
    papers = consensus_query("papers", store=store, review_id=rid,
                             query="meta-analysis")
    assert papers["total"] == 1
    meter = consensus_query("meter", store=store, review_id=rid,
                            limit=2, offset=2)
    assert meter["total"] == 4 and meter["count"] == 2
    assert meter["meter"]["leading"] == "yes"
    assert "MODERATE" in meter["reply"]
    shown = consensus_query("show", store=store, review_id=rid)
    assert shown["ok"] and "Consensus on" in shown["reply"]
    latest = consensus_query("latest", store=store)
    assert latest["review_id"] == rid


def test_ask_composes_organ_exactly(tmp_path, monkeypatch):
    store = ConsensusStore(str(tmp_path / "data" / "consensus.json"))
    seen = {}

    def fake(query, limit=10, fetch_json=None, fetch_text=None,
             sources=None):
        seen["limit"] = limit
        return _papers(), ["OpenAlex: 4 paper(s)"]

    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers", fake)
    out = consensus_query("ask", store=store, home=str(tmp_path),
                          question=QUESTION, depth="deep",
                          limit=2, now=2026)
    assert out["ok"] and seen["limit"] == 25
    assert out["meter"]["counts"] == {"yes": 3, "no": 1,
                                      "possibly": 0, "mixed": 0}
    assert out["count"] == 2 and out["total"] == 4
    assert out["has_more"] and len(out["papers"]) == 4
    assert "MODERATE" in out["reply"]
    saved = store.get(out["review_id"])
    assert saved["meter"]["leading"] == "yes"
    # A non-binary question gets prose, and its meter read is
    # refused honestly rather than fabricated.
    prose = consensus_query(
        "ask", store=store, home=str(tmp_path),
        question="What does the evidence say about vitamin D?",
        now=2026)
    assert prose["ok"] and prose["meter"] is None
    meter = consensus_query("meter", store=store,
                            review_id=prose["review_id"])
    assert meter["ok"] is False
    assert meter["error_kind"] == "refused"


def test_honest_not_found_unavailable_upstream(tmp_path, monkeypatch):
    store = ConsensusStore(str(tmp_path / "data" / "consensus.json"))
    for kwargs in (dict(action="show", review_id="nope"),
                   dict(action="latest")):
        out = consensus_query(store=store, **kwargs)
        assert out["ok"] is False
        assert out["error_kind"] == "not_found", kwargs
    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers",
        _fake_retrieve([]))
    miss = consensus_query("ask", store=store, home=str(tmp_path),
                           question="Does xqzvk blorp frobnication?")
    assert miss["ok"] is False
    assert miss["error_kind"] == "not_found"
    assert "no papers" in miss["error"].lower()
    assert miss["review_id"]  # the miss is recorded, visible

    def boom(query, limit=10, fetch_json=None, fetch_text=None,
             sources=None):
        raise RuntimeError("source exploded")

    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers", boom)
    up = consensus_query("ask", store=store, home=str(tmp_path),
                         question=QUESTION)
    assert up["ok"] is False and up["error_kind"] == "upstream"
    # Unwritable store is unavailable, not a raw OSError.
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not a dir")
    stuck = ConsensusStore(str(blocker / "consensus.json"))
    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers",
        _fake_retrieve(_papers()))
    out = consensus_query("ask", store=stuck, home=str(tmp_path),
                          question=QUESTION)
    assert out["ok"] is False
    assert out["error_kind"] == "unavailable"


def test_organ_garbage_and_corrupt_store_root_fixes(tmp_path):
    assert is_binary_question(42) is False
    assert is_binary_question(None) is False
    verdict = StanceVerdict.from_dict(
        {"paper_id": 42, "stance": " YES ", "finding_quote": None,
         "citations_count": True, "year": 0, "weight": math.nan})
    assert verdict.stance == "yes" and verdict.paper_id == ""
    assert verdict.citations_count is None and verdict.year is None
    assert verdict.weight == 1.0
    assert StanceVerdict.from_dict("junk").stance == ""
    zero = StanceVerdict(paper_id="p", stance="no",
                         finding_quote="q", citations_count=0)
    assert zero.citations_count == 0  # falsy zero is a real count
    meter = build_meter("yesyes", unclassified=True)
    assert meter["n"] == 0 and meter["unclassified"] == 0
    meter = build_meter([verdict, zero,
                         StanceVerdict(paper_id="x", stance="bogus",
                                       finding_quote="q")])
    assert meter["n"] == 2  # invalid stance never inflates n
    assert "more papers" in what_would_change_it(
        {"strength": "too thin", "n": "junk", "weights": "junk"})
    assert what_would_change_it(None)
    future = Paper(title="Future notes", year=2999, citations=0,
                   abstract="Vitamin D was given.")
    assert paper_weight(future, 42, now="junk") == 1.0
    assert "no answer" == format_consensus_reply("junk")
    assert "Consensus" in format_consensus_reply({
        "ok": True, "question": QUESTION,
        "meter": {"strength": "split", "n": "junk",
                  "counts": {"yes": "junk"}, "weights": "junk",
                  "shares": {"yes": math.inf},
                  "dissent": "no"},
        "papers": "alloy", "verdicts": [{"stance": "yes"}],
        "synthesis": "junk", "sources": "OpenAlex"})
    # Corrupt/garbage review rows: dropped, never crash or echo.
    path = tmp_path / "data" / "consensus.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"reviews": {
        "keep": {"id": "keep", "question": QUESTION,
                 "created_at": "junk", "meter": "junk",
                 "verdicts": "yes", "papers": [42, {"id": "p1",
                 "title": "T", "api_key": "sekret-value"}],
                 "api_key": "sekret-value"},
        "junk": "not-a-review", "": {"id": ""}}}))
    store = ConsensusStore(str(path))
    assert [r["id"] for r in store.list()] == ["keep"]
    shown = consensus_query("show", store=store, review_id="keep")
    assert shown["ok"] and shown["verdicts_total"] == 0
    assert "sekret-value" not in json.dumps(shown)
    assert store.get(42) is None
    with pytest.raises(ValueError):
        store.save({"question": "no id"})
    with pytest.raises(TypeError):
        ConsensusStore(42)
    path.write_text("{not json")
    assert ConsensusStore(str(path)).list() == []


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setattr(
        "nomorals.research.extraction.retrieve_papers",
        _fake_retrieve(_papers()))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_consensus(req(
        body={"action": "ask", "question": QUESTION},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    rid = payload["review_id"]
    status, _ctype, raw = svc.h_devon_consensus(req(
        {"action": "verdicts", "review_id": rid, "limit": "2",
         "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 4 and not payload["has_more"]
    for query, body, command, code in (
            ({"action": "ask", "question": QUESTION}, None,
             "GET", 400),
            ({"action": "list", "question": QUESTION}, None,
             "GET", 400),
            ({"action": "list", "depth": "deep"}, None, "GET", 400),
            (None, {"action": "show", "review_id": "nope"},
             "POST", 404),
            (None, {"action": "list", "limit": True}, "POST", 400),
            (None, {"action": "list", "limit": 1.5}, "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "ask", "question": QUESTION,
                    "depth": "pro"}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_consensus(req(query, body=body,
                                      command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/consensus",
            "devon_consensus") in ROUTES
    assert ("POST", "/v1/devon/consensus",
            "devon_consensus") in ROUTES
    assert "GET /v1/devon/consensus" in ROUTE_DOCS
    assert "POST /v1/devon/consensus" in ROUTE_DOCS
    assert consensus_is_write("ask")
    assert not consensus_is_write("verdicts")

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
    tool = tools["consensus"]
    listed = tool(action="list")
    assert listed["ok"] and len(listed["reviews"]) == 1
    shown = tool(action="show", review_id=rid)
    assert shown["ok"] and shown["id"] == rid
    assert "Consensus on" in shown["reply"]
    asked = tool(action="ask", question=QUESTION)
    assert asked["ok"] and asked["meter"]["leading"] == "yes"
    missing = tool(action="show", review_id="nope")
    assert missing["ok"] is False
    with pytest.raises(ValueError):
        tool(action="frobnicate")
    with pytest.raises(ValueError):
        tool(action="ask", question="")
    assert format_consensus_query(
        {"ok": False, "error": "nope"}) == "Consensus: nope"
