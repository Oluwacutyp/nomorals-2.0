"""Wave 198: paper-reader parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.research.paper_reader import (
    Explanation,
    PaperExplanation,
    PaperReadingStore,
    PaperText,
    acquire_paper,
    ask_paper,
    detect_hard_parts,
    explain_paper,
    explain_span,
    format_citation,
    format_reading_reply,
    open_reading_store,
    paraphrase_span,
    read_paper,
    structure_text,
)
from nomorals.research.paper_records import PaperRecord
from nomorals.tools.paper_reader import (
    PAPER_READER_QUERY_ACTIONS,
    format_paper_reader_query,
    paper_reader_is_write,
    paper_reader_query,
    register,
)

# Synthetic fixture paper (invented study, as in the organ tests):
# no claim about any real paper is made here.
FIXTURE_TEXT = """Morning light and sleep onset in shift workers

Abstract
We ask whether bright morning light shortens sleep onset in night-shift
workers. Forty-two shift workers were assigned to a bright-light group
or a dim-light control group for two weeks. The bright-light group fell
asleep 23 minutes faster on average than the control group (p = 0.02).

Methods
We recruited 42 night-shift nurses from two hospitals. Participants
were assigned at random to bright light (10,000 lux for 30 minutes
each morning) or dim light (under 100 lux). Sleep onset was measured
with wrist actigraphy every night for 14 nights.

Results
The bright-light group fell asleep 23 minutes faster on average than
the control group (p = 0.02). We found that sleep onset improved by
18 percent in the bright-light group. The effect was largest in the
first week, when onset fell by 31 minutes. No adverse effects were
reported in either group during the trial period at all.

The onset time follows a simple relation:

$$ T = T_0 + k \\log(L / L_0) $$

where T is sleep onset time in minutes, T_0 is the baseline onset,
L is morning light exposure in lux, and k is a fitted constant.

Table 1: Sleep onset by light group

| Group | n | Mean onset (min) | SD |
|-------|---|------------------|----|
| Bright light | 21 | 34 | 8 |
| Dim light | 21 | 57 | 11 |

Discussion
Our results show that bright morning light shortens sleep onset in
shift workers. The 23-minute gain matters because even small gains
compound across a working week for working nurses everywhere.
"""


def _record(paper_id="fixture001", title=None):
    return PaperRecord(
        paper_id=paper_id,
        title=title or "Morning light and sleep onset in "
                       "shift workers",
        authors=["Ada Lovelace", "Grace Hopper"],
        venue="Journal of Sleep Research",
        year=2024,
        doi="10.1111/jsr.12345",
        url="https://doi.org/10.1111/jsr.12345",
        abstract="We ask whether bright morning light shortens "
                 "sleep onset in night-shift workers.",
        open_access_pdf="https://example.org/papers/jsr12345.pdf",
    )


def _read(home, paper_id="fixture001", title=None):
    out = paper_reader_query(
        "read", query="10.1111/jsr.12345", home=home,
        fetch_record=lambda q: (_record(paper_id, title),
                                "Semantic Scholar: full record"),
        fetch_text=lambda url: FIXTURE_TEXT)
    assert out["ok"], out
    return out


def test_catalogue_status_styles_paged_reads_create_nothing(tmp_path):
    home = tmp_path / "home"
    pages = [paper_reader_query(a, home=home, limit=5, offset=o)
             for a, o in (("status", 0), ("actions", 5),
                          ("home", 10))]
    assert pages[0]["total"] == 14 == len(PAPER_READER_QUERY_ACTIONS)
    names = [r["name"] for p in pages for r in p["catalogue"]]
    assert names == list(PAPER_READER_QUERY_ACTIONS)  # no repeat/skip
    assert pages[0]["has_more"] and not pages[2]["has_more"]
    assert pages[0]["post_only"] == [
        "explain", "ask", "paraphrase", "explain_span", "read"]
    assert pages[0]["readings"] == 0 and pages[0]["questions"] == 0
    assert "quoted verbatim" in pages[0]["reply"]
    assert "Provenance:" in pages[0]["reply"]
    assert not home.exists()  # reads create nothing

    styles = paper_reader_query("styles", home=home, limit=3)
    assert styles["total"] == 4 and styles["has_more"]
    assert [r["name"] for r in styles["catalogue"]] == [
        "apa", "mla", "chicago"]
    rest = paper_reader_query("styles", home=home, limit=3, offset=3)
    assert [r["name"] for r in rest["catalogue"]] == ["bibtex"]
    assert not rest["has_more"]
    assert "BibTeX" in rest["reply"]
    filtered = paper_reader_query("styles", home=home, query="apa")
    assert filtered["total"] == 1

    empty = paper_reader_query("list", home=home)
    assert empty["ok"] and empty["total"] == 0
    assert "None yet" in empty["reply"]
    asked = paper_reader_query("questions", home=home)
    assert asked["ok"] and asked["total"] == 0
    for action, kwargs in (("show", {"reading_id": "nope"}),
                           ("cite", {"reading_id": "nope"}),
                           ("findings", {"reading_id": "nope"}),
                           ("questions", {"reading_id": "nope"})):
        missing = paper_reader_query(action, home=home, **kwargs)
        assert not missing["ok"], (action, missing)
        assert missing["error_kind"] == "not_found"
    assert not home.exists()


def test_validation_before_store_network_or_file(tmp_path):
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
        (("status",), {"reading_id": "fixture001"}),
        (("status",), {"style": "apa"}),
        (("cite",), {"reading_id": "fixture001",
                     "style": "vancouver"}),
        (("cite",), {"reading_id": "fixture001", "style": 42}),
        (("cite",), {"reading_id": "fixture001",
                     "question": "why?"}),
        (("show",), {"reading_id": ["fixture001"]}),
        (("show",), {"reading_id": "fixture001", "text": "span"}),
        (("read",), {"fetch_record": exploding}),
        (("read",), {"query": "/nonexistent/paper.pdf",
                     "style": "apa", "fetch_record": exploding}),
        (("explain",), {}),
        (("explain",), {"reading_id": "fixture001",
                        "query": "10.1111/jsr.12345",
                        "fetch_record": exploding}),
        (("ask",), {"reading_id": "fixture001"}),
        (("ask",), {"reading_id": "fixture001", "question": 42}),
        (("paraphrase",), {"text": "   "}),
        (("paraphrase",), {"text": 42}),
        (("explain_span",), {"reading_id": "fixture001"}),
        (("list",), {"fetch_record": exploding}),
        (("cite",), {"reading_id": "fixture001",
                     "llm_fn": exploding}),
        (("status",), {"home": 42}),
        (("read",), {"query": "x", "fetch_text": "nope"}),
    ]
    for args, kwargs in bad:
        kwargs.setdefault("home", home)
        out = paper_reader_query(*args, **kwargs)
        assert not out["ok"], (args, kwargs, out)
        assert out["error_kind"] == "bad_input"
    assert calls == []
    assert not home.exists()  # validation touched nothing


def test_read_then_paged_rows_and_content_actions(tmp_path):
    home = tmp_path / "home"
    first = _read(home)
    rid = first["reading_id"]
    assert rid == "fixture001" and first["stored"]
    assert "23 minutes" in first["reply"]
    assert "Provenance:" in first["reply"]
    _read(home, "fixture002", "Evening light and waking")
    _read(home, "fixture003", "Nap timing in pilots")

    def _all(action, key, **kwargs):
        rows, offset = [], 0
        while True:
            out = paper_reader_query(
                action, home=home, limit=2, offset=offset, **kwargs)
            assert out["ok"], out
            rows.extend(out[key])
            if not out["has_more"]:
                assert out["total"] == len(rows)
                return rows, out
            offset += out["count"]

    readings, out = _all("list", "readings")
    assert [r["reading_id"] for r in readings] == [
        "fixture001", "fixture002", "fixture003"]
    assert "Paper readings (3)" in out["reply"]
    filtered = paper_reader_query("list", home=home, query="nap")
    assert filtered["total"] == 1

    findings, out = _all("findings", "findings", reading_id=rid)
    assert len(findings) >= 3
    assert all(f["quote"] in FIXTURE_TEXT for f in findings)
    assert "quoted verbatim" in out["reply"]
    shown = paper_reader_query("show", reading_id=rid, home=home)
    assert shown["ok"] and shown["reading"]["paper"]["title"]
    explained = paper_reader_query(
        "explain", reading_id=rid, home=home)
    assert explained["explanation"]["findings"]
    assert "Key findings" in explained["reply"]

    for style in ("apa", "MLA", "Chicago", "bibtex"):
        cited = paper_reader_query(
            "cite", reading_id=rid, style=style, home=home)
        assert cited["ok"], cited
        assert "Lovelace" in cited["citation"]
        assert cited["style"] == style.lower()
    assert "Citation (apa)" in paper_reader_query(
        "cite", reading_id=rid, home=home)["reply"]

    asked = paper_reader_query(
        "ask", reading_id=rid, home=home,
        question="How many participants were studied?")
    assert asked["ok"] and "42" in asked["answer"]
    assert asked["quotes"]
    paper_reader_query(
        "ask", reading_id=rid, home=home,
        question="What did the bright-light group do?")
    questions, out = _all("questions", "questions", reading_id=rid)
    assert len(questions) == 2
    assert questions[0]["question"].startswith("How many")
    status = paper_reader_query("status", home=home)
    assert status["readings"] == 3 and status["questions"] == 2

    span = paper_reader_query(
        "explain_span", reading_id=rid, text="equation 1", home=home)
    assert span["ok"] and "sleep onset" in \
        span["explanation"]["plain_text"]
    table = paper_reader_query(
        "explain_span", reading_id=rid, text="Table 1", home=home)
    assert table["ok"] and "34" in table["explanation"]["plain_text"]
    simple = paper_reader_query(
        "paraphrase", home=home,
        text="The researchers utilized 42 nurses in order to "
             "demonstrate the effect.")
    assert simple["ok"] and "42" in simple["paraphrase"]
    assert "utilized" not in simple["paraphrase"]


def test_honest_miss_refused_and_upstream(tmp_path):
    home = tmp_path / "home"
    miss = paper_reader_query(
        "read", query="quasars made of cheese", home=home,
        fetch_record=lambda q: (None, "Semantic Scholar: no paper "
                                      "for 'quasars made of cheese'."))
    assert not miss["ok"] and miss["error_kind"] == "not_found"

    def dead(query):
        raise ConnectionError("source down")

    down = paper_reader_query(
        "read", query="10.1111/jsr.12345", home=home,
        fetch_record=dead)
    assert not down["ok"] and down["error_kind"] == "upstream"
    assert "no record invented" in down["error"]

    bare = _record()
    bare.abstract = ""
    bare.open_access_pdf = None
    refused = paper_reader_query(
        "read", query="10.1111/jsr.12345", home=home,
        fetch_record=lambda q: (bare, "Semantic Scholar: record"))
    assert not refused["ok"] and refused["error_kind"] == "refused"

    # Pasted text reads offline and stores, no source called.
    pasted = paper_reader_query(
        "explain", query=FIXTURE_TEXT, home=home,
        fetch_record=dead)
    assert pasted["ok"] and pasted["stored"], pasted
    rid = pasted["reading_id"]

    uncovered = paper_reader_query(
        "ask", reading_id=rid, home=home,
        question="What is the capital of France?")
    assert not uncovered["ok"]
    assert uncovered["error_kind"] == "refused"
    assert uncovered["quotes"] == []
    no_span = paper_reader_query(
        "explain_span", reading_id=rid, text="equation 9",
        home=home)
    assert not no_span["ok"] and no_span["error_kind"] == "not_found"
    unknown = paper_reader_query(
        "show", reading_id="nope", home=home)
    assert not unknown["ok"] and unknown["error_kind"] == "not_found"

    # A stored row with no citable record is refused, not cited
    # from invented fields.
    store_file = home / "data" / "paper_readings.json"
    data = json.loads(store_file.read_text(encoding="utf-8"))
    data["readings"]["bare"] = {"paper": {}, "explanation": {}}
    store_file.write_text(json.dumps(data), encoding="utf-8")
    cited = paper_reader_query(
        "cite", reading_id="bare", home=home)
    assert not cited["ok"] and cited["error_kind"] == "refused"


def test_corrupt_store_quarantined_and_garbage_rows(tmp_path):
    home = tmp_path / "home"
    store_file = home / "data" / "paper_readings.json"
    store_file.parent.mkdir(parents=True)
    store_file.write_text("{not json", encoding="utf-8")
    out = paper_reader_query("status", home=home)
    assert out["ok"] and out["readings"] == 0
    assert out["store_quarantined"]
    assert "quarantined" in out["note"]
    assert list(store_file.parent.glob(
        "paper_readings.json.corrupt-*"))

    # Wrong shape quarantines too; garbage rows inside a valid
    # shape are skipped/cleaned, never a crash or a silent empty.
    store_file.write_text(json.dumps({"readings": [1, 2]}),
                          encoding="utf-8")
    store = open_reading_store(home)
    assert store.quarantined and store.list() == []
    store_file.write_text(json.dumps({
        "readings": {
            "good": {"paper": {"paper_id": "good", "title": "Real",
                               "year": "2024"},
                     "explanation": {"findings": "junk"}},
            "badpaper": {"paper": "junk", "explanation": {}},
            "badrow": "garbage",
        },
        "questions": [
            {"reading_id": "good", "question": "why?",
             "answer": 42, "at": None},
            "garbage",
            {"reading_id": 7, "question": "who?"},
        ]}), encoding="utf-8")
    store = open_reading_store(home)
    assert store.list() == [
        {"reading_id": "good", "title": "Real", "year": 2024}]
    assert store.get("badpaper") is None
    assert store.get("badrow") is None
    questions = store.questions()
    assert [q["question"] for q in questions] == ["why?", "who?"]
    assert questions[0]["answer"] == "" and questions[0]["at"] == ""
    findings = paper_reader_query(
        "findings", reading_id="good", home=home)
    assert findings["ok"] and findings["total"] == 0
    assert "nothing was invented" in findings["reply"]


def test_organ_garbage_root_fixes(tmp_path):
    paper = PaperText.from_dict(
        {"paper_id": 42, "title": None, "authors": "Ada Lovelace",
         "year": "2024", "text": 7})
    assert paper.paper_id == "" and paper.title == ""
    assert paper.authors == ["Ada Lovelace"]  # never char-split
    assert paper.year == 2024 and paper.text == ""
    assert PaperText.from_dict("junk").authors == []
    explanation = PaperExplanation.from_dict(
        {"findings": "junk", "hard_parts": [{"span_ref": "table 1",
                                             "grounded_quotes":
                                             "one quote"}]})
    assert explanation.findings == []
    assert explanation.hard_parts[0].grounded_quotes == ["one quote"]
    assert Explanation.from_dict(None).kind == "text"
    assert structure_text(42) == []
    assert detect_hard_parts(None) == []

    fixture = PaperText(paper_id="x", title="T", text=FIXTURE_TEXT)
    assert paraphrase_span(42)["ok"] is False
    assert paraphrase_span("")["error"] == "nothing to paraphrase"
    assert ask_paper(fixture, 42)["ok"] is False
    assert ask_paper(fixture, "  ")["error"] == "ask needs a question"
    assert ask_paper("junk", "why?")["ok"] is False
    assert explain_span(fixture, 42)["ok"] is False
    assert explain_span(fixture, "")["ok"] is False
    assert explain_span("junk", "equation 1")["ok"] is False
    with pytest.raises(ValueError):
        format_citation(_record(), 42)
    with pytest.raises(ValueError):
        format_citation(None, "apa")
    assert "Lovelace" in format_citation(
        SimpleNamespace(title="T", authors="Ada Lovelace",
                        year="2024", venue="", doi="", url=""),
        "APA")
    assert acquire_paper(42)[0] is None
    assert acquire_paper("x", fetch_record="nope")[0] is None
    with pytest.raises(ValueError):
        explain_paper("junk")
    assert read_paper("x", home=42)["ok"] is False
    assert "paper read failed" in format_reading_reply("junk")
    assert "📄" in format_reading_reply(
        {"ok": True, "paper": "junk",
         "explanation": {"findings": ["junk"],
                         "hard_parts": "junk"}})
    # A model returning garbage falls back to the extractive rung.
    simple = paraphrase_span(
        "The researchers utilized 42 nurses.",
        llm_fn=lambda prompt: 42)
    assert simple["ok"] and "42" in simple["paraphrase"]

    record = PaperRecord.from_dict(
        {"authors": "Ada Lovelace", "year": "2024",
         "external_ids": "junk", "influential": "junk",
         "fields_of_study": "Medicine"})
    assert record.authors == ["Ada Lovelace"]
    assert record.year == 2024 and record.external_ids == {}
    assert PaperRecord.from_dict("junk").title == ""

    store = PaperReadingStore(tmp_path / "readings.json")
    assert store.get([1]) is None
    assert store.get(42) is None
    with pytest.raises(ValueError):
        store.save("junk", PaperExplanation("x", "T", "o"))
    with pytest.raises(ValueError):
        store.save(fixture, "junk")
    with pytest.raises(ValueError):
        store.log_question("x", 42, "a")
    with pytest.raises(ValueError):
        PaperReadingStore(42)


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    rid = _read(tmp_path)["reading_id"]
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_paper_reader(req(
        {"action": "findings", "reading_id": rid,
         "limit": "2", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["has_more"]
    status, _ctype, raw = svc.h_devon_paper_reader(req(
        {"action": "cite", "reading_id": rid, "style": "bibtex"}))
    assert "@article" in json.loads(raw)["citation"]
    status, _ctype, raw = svc.h_devon_paper_reader(req(
        body={"action": "ask", "reading_id": rid,
              "question": "How many participants were studied?"},
        command="POST"))
    assert "42" in json.loads(raw)["answer"]
    status, _ctype, raw = svc.h_devon_paper_reader(req(
        body={"action": "paraphrase",
              "text": "They utilized 42 nurses."},
        command="POST"))
    assert json.loads(raw)["ok"]

    # POST read honesty without the network: the organ's miss.
    import nomorals.tools.paper_reader as pr_tool
    monkeypatch.setattr(
        pr_tool, "read_paper",
        lambda *a, **k: {"ok": False,
                         "error": "Semantic Scholar: no paper "
                                  "for 'quasars cheese'."})
    for query, body, command, code in (
            ({"action": "read", "query": "10.1/x"}, None, "GET", 400),
            ({"action": "explain", "reading_id": rid},
             None, "GET", 400),
            ({"action": "ask", "reading_id": rid,
              "question": "why?"}, None, "GET", 400),
            ({"action": "paraphrase", "text": "span"},
             None, "GET", 400),
            ({"action": "explain_span", "reading_id": rid,
              "text": "equation 1"}, None, "GET", 400),
            ({"action": "list", "text": "span"}, None, "GET", 400),
            ({"action": "show", "reading_id": "nope"},
             None, "GET", 404),
            (None, {"action": "read", "query": "quasars cheese"},
             "POST", 404),
            (None, {"action": "ask", "reading_id": rid,
                    "question": "What is the capital of France?"},
             "POST", 403),
            (None, {"action": "list", "limit": True}, "POST", 400),
            (None, {"action": "list", "limit": 1.5}, "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_paper_reader(
                req(query, body=body, command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/paper-reader",
            "devon_paper_reader") in ROUTES
    assert ("POST", "/v1/devon/paper-reader",
            "devon_paper_reader") in ROUTES
    assert "GET /v1/devon/paper-reader" in ROUTE_DOCS
    assert "POST /v1/devon/paper-reader" in ROUTE_DOCS
    assert paper_reader_is_write("read")
    assert paper_reader_is_write("explain")
    assert not paper_reader_is_write("cite")
    assert not paper_reader_is_write("findings")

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
    tool = tools["paper_reader"]
    listed = tool(action="list")
    assert listed["ok"] and listed["readings"][0]["reading_id"] == rid
    shown = tool(action="show", reading_id=rid)
    assert shown["ok"] and shown["paper"]["paper_id"] == rid
    assert "Key findings" in shown["reply"]
    explained = tool(action="explain", query=rid)
    assert explained["ok"] and explained["reading_id"] == rid
    cited = tool(action="cite", reading_id=rid, style="APA")
    assert cited["ok"] and "Lovelace" in cited["citation"]
    assert tool(action="cite", reading_id=rid,
                style="vancouver")["ok"] is False
    asked = tool(action="ask", reading_id=rid,
                 question="How many participants were studied?")
    assert asked["ok"] and "42" in asked["answer"]
    span = tool(action="explain_span", reading_id=rid,
                query="equation 1")
    assert span["ok"] and isinstance(span["explanation"], Explanation)
    simple = tool(action="paraphrase",
                  text="They utilized 42 nurses.")
    assert simple["ok"] and simple["source"].startswith("They")
    assert tool(action="show", reading_id="nope")["error"] == \
        "no stored reading 'nope'"
    assert tool(action="ask", reading_id="nope",
                question="why?")["ok"] is False
    assert tool(action="read", query="")["ok"] is False
    assert tool(action=123)["ok"] is False
    assert tool(action="list", query=42)["ok"] is False
    with pytest.raises(ValueError):
        tool(action="bogus")
    assert format_paper_reader_query(
        {"ok": False, "error": "nope"}) == "Paper reader: nope"
