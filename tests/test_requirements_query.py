"""Wave 218: requirements parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.documents.requirements import (
    RequirementAnalysis, analyze_document, open_requirements_store,
    verify_spans, write_report)
from nomorals.tools.requirements import (
    REQUIREMENTS_QUERY_ACTIONS, format_requirements_query,
    register, requirements_is_write, requirements_query)

SPEC = (
    "REQ-1: The system shall authenticate users with multi-factor "
    "authentication.\n"
    "The system shall respond appropriately to invalid input.\n"
    "REQ-3: The system shall retain all user data indefinitely.\n"
    "REQ-4: The system shall delete all user data after 30 days.\n"
    "REQ-5: The system shall send a confirmation email after a "
    "user registers, as defined in REQ-1.\n")


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _brain(prompt):
    return json.dumps({
        "reclassify": "not-a-list",
        "contradictions": [
            {"a": "REQ-3", "b": "REQ-4",
             "reason": "retain indefinitely vs delete after 30 days",
             "confidence": 0}],
        "missed": "REQ-9: bare string never char-splits"})


def test_catalogue_status_reads_paged_create_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = requirements_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(REQUIREMENTS_QUERY_ACTIONS) == 18
    assert out["has_more"]
    assert out["post_only"] == ["analyze", "corpus", "report"]
    names = []
    for offset in (0, 5, 10, 15):
        page = requirements_query("actions", context=ctx, limit=5,
                                  offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(REQUIREMENTS_QUERY_ACTIONS)
    home = requirements_query("home", context=ctx)
    assert home["home"] == str(tmp_path) and home["home_exists"]
    status = requirements_query("status", context=ctx)
    assert status["ok"] and status["analyses"] == 0
    assert status["brain_rung"] == "skipped: no brain available"
    kinds = requirements_query("kinds", context=ctx, limit=2)
    assert kinds["total"] == 4 and kinds["has_more"]
    flags = requirements_query("flags", context=ctx,
                               query="appropriately")
    assert [r["flag"] for r in flags["flags"]] == ["ambiguous"]
    links = requirements_query("link_kinds", context=ctx)
    assert [r["kind"] for r in links["link_kinds"]] == [
        "similar", "depends", "contradicts"]
    assert links["link_kinds"][2]["judgment"] is True
    analyses = requirements_query("list", context=ctx)
    assert analyses["ok"] and analyses["total"] == 0
    missing = requirements_query("analysis", context=ctx,
                                 analysis_id="nope")
    assert missing["error_kind"] == "not_found"
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", text="spec-secret"),
        dict(action="analyses", analysis_id="x"),
        dict(action="analysis"),
        dict(action="requirement", analysis_id="x"),
        dict(action="requirements", analysis_id="x",
             kind="teleport"),
        dict(action="requirements", analysis_id="x",
             flag="teleport"),
        dict(action="analyze"),
        dict(action="analyze", text=""),
        dict(action="analyze", text="   "),
        dict(action="analyze", text=42),
        dict(action="analyze", text=SPEC, path="/tmp/x"),
        dict(action="analyze", path=""),
        dict(action="analyze", text=SPEC, use_lsa="false"),
        dict(action="analyze", text=SPEC, use_lsa=0),
        dict(action="corpus", paths="a.txt,b.txt"),
        dict(action="corpus", paths=[]),
        dict(action="corpus", paths=["ok.txt", 42]),
        dict(action="clusters", analysis_id="x", min_score="0"),
        dict(action="clusters", analysis_id="x",
             min_score=float("nan")),
        dict(action="clusters", analysis_id="x",
             min_score=float("inf")),
        dict(action="clusters", analysis_id="x", min_score=1.5),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = requirements_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in json.dumps(out), kwargs
    assert list(tmp_path.iterdir()) == []
    assert requirements_is_write("analyze")
    assert requirements_is_write("report")
    assert not requirements_is_write("graph")
    assert format_requirements_query(None) == \
        "requirements: no result"


def test_analyze_graph_report_flow_paged(tmp_path):
    ctx = _ctx(tmp_path)
    out = requirements_query("analyze", context=ctx, text=SPEC,
                             llm_fn=_brain, limit=2)
    assert out["ok"] and out["total"] == 5 and out["count"] == 2
    assert out["has_more"] and out["summary"]["stored"] is True
    assert out["summary"]["brain_applied"]["contradictions"] == 1
    aid = out["analysis_id"]
    ids = []
    for offset in (0, 2, 4):
        page = requirements_query(
            "requirements", context=ctx, analysis_id=aid,
            limit=2, offset=offset)
        ids += [r["id"] for r in page["requirements"]]
    assert ids == ["REQ-1", "REQ-2", "REQ-3", "REQ-4", "REQ-5"]
    flagged = requirements_query("flagged", context=ctx,
                                 analysis_id=aid)
    assert [r["id"] for r in flagged["flagged"]] == ["REQ-2"]
    one = requirements_query("requirement", context=ctx,
                             analysis_id=aid,
                             requirement_id="REQ-5")
    assert one["ok"]
    depends = [ln for ln in one["requirement"]["links"]
               if ln["kind"] == "depends"]
    # Citation + verb heuristic = one depends link, not two.
    assert len(depends) == 1 and depends[0]["score"] == 0.95
    contra = requirements_query("contradictions", context=ctx,
                                analysis_id=aid)
    assert contra["total"] == 1
    # Confidence 0 is real, never widened to the 0.8 default.
    assert contra["contradictions"][0]["score"] == 0.0
    assert contra["contradictions"][0]["judgment"] is True
    graph = requirements_query("graph", context=ctx,
                               analysis_id=aid)
    assert graph["graph"]["requirements"] == 5
    clusters = requirements_query("clusters", context=ctx,
                                  analysis_id=aid, min_score=0)
    assert clusters["ok"] and clusters["min_score"] == 0.0
    orphans = requirements_query("orphans", context=ctx,
                                 analysis_id=aid)
    assert orphans["ok"]
    report = requirements_query("report", context=ctx,
                                analysis_id=aid)
    assert report["ok"] and report["report_file"].endswith(".md")
    assert str(tmp_path) not in json.dumps(report)
    assert "REQ-2" in report["report"]


def test_corpus_partial_failure_stores_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    spec_a = tmp_path / "a.txt"
    spec_a.write_text(SPEC, encoding="utf-8")
    missing = tmp_path / "missing-secret.txt"
    out = requirements_query(
        "corpus", context=ctx,
        paths=[str(spec_a), str(missing)])
    assert out["ok"] is False
    assert out["error_kind"] == "not_found"
    assert "missing-secret" not in json.dumps(out)
    assert requirements_query("analyses", context=ctx)["total"] == 0
    link = tmp_path / "link.txt"
    link.symlink_to(spec_a)
    out = requirements_query("analyze", context=ctx, path=str(link))
    assert out["error_kind"] == "refused"
    assert str(tmp_path) not in json.dumps(out)
    ok = requirements_query("corpus", context=ctx,
                            paths=[str(spec_a)])
    assert ok["ok"] and ok["total"] == 5
    assert ok["doc_ref"] == "corpus"


def test_corrupt_store_quarantine_and_strict_rows(tmp_path):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store_file = data / "requirements.json"
    store_file.write_bytes(b"{corrupt-secret-bytes")
    status = requirements_query("status", context=ctx)
    assert status["ok"] and status["store_corrupt"] is True
    assert "corrupt-secret" not in json.dumps(status)
    out = requirements_query("analyze", context=ctx, text=SPEC)
    assert out["ok"]
    quarantined = list(data.glob("requirements.json.corrupt-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == b"{corrupt-secret-bytes"
    # Strict rows: garbage kinds / "false" booleans / bare strings
    # refuse instead of laundering into plausible rows.
    row = analyze_document(text=SPEC).to_dict()
    for mutate in (
            lambda r: r["requirements"][0].update(kind="teleport"),
            lambda r: r.update(ok="false"),
            lambda r: r.update(requirements="REQ-1"),
            lambda r: r["requirements"][0].update(
                quality_flags="ambiguous"),
            lambda r: r.update(created_at=float("nan"))):
        bad = json.loads(json.dumps(row))
        mutate(bad)
        with pytest.raises(ValueError):
            RequirementAnalysis.from_dict(bad)
    # Explicit created_at 0 survives a round trip.
    row["created_at"] = 0.0
    assert RequirementAnalysis.from_dict(row).created_at == 0.0
    # Corrupt row reads refused, not absent.
    store = open_requirements_store(str(tmp_path))
    store._data["analyses"]["bad-row"] = {"ok": "false"}
    store_file.write_text(json.dumps(store._data),
                          encoding="utf-8")
    damaged = requirements_query("analysis", context=ctx,
                                 analysis_id="bad-row")
    assert damaged["error_kind"] == "refused"
    # Report traversal + symlink refusal; span problems echo no text.
    analysis = analyze_document(text=SPEC)
    analysis.analysis_id = "../escape"
    with pytest.raises(ValueError):
        write_report(analysis, str(tmp_path))
    assert not (tmp_path / "escape.md").exists()
    from nomorals.documents.model import Document, Section
    doc = Document(id="d", format="text", title="t",
                   sections=[Section(level=1, heading="",
                                     text=SPEC)])
    good = analyze_document(document=doc)
    good.requirements[0].span.start += 1
    problems = verify_spans(good, doc)
    assert problems and "authenticate" not in problems[0]


def test_home_seam_explicit_context_env(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit"
    from_context = tmp_path / "context"
    from_env = tmp_path / "env"
    ctx = _ctx(from_context)
    monkeypatch.setenv("NM_HOME", str(from_env))
    out = requirements_query("home", context=ctx,
                             home=str(explicit))
    assert out["home"] == str(explicit)
    out = requirements_query("home", context=ctx)
    assert out["home"] == str(from_context)
    out = requirements_query("home")
    assert out["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    out = requirements_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")
    # The organ store honours NM_HOME too (it ignored it before).
    monkeypatch.setenv("NM_HOME", str(from_env))
    store = open_requirements_store()
    assert store.path.startswith(str(from_env))


def test_endpoint_and_brain_tool_legacy(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_requirements(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 18
    status, _, body = call(
        "POST", {"action": "analyze", "text": SPEC})
    assert status == 200
    payload = json.loads(body)
    aid = payload["analysis_id"]
    assert payload["total"] == 5
    status, _, body = call(
        "GET", {"action": "graph", "analysis_id": aid})
    assert json.loads(body)["graph"]["requirements"] == 5
    for command, src, want in (
            ("GET", {"action": "analyze", "text": SPEC}, 400),
            ("GET", {"action": "status", "text": SPEC}, 400),
            ("GET", {"action": "report", "analysis_id": aid}, 400),
            ("GET", {"action": "analysis",
                     "analysis_id": "nope"}, 404),
            ("POST", {"action": "analyze", "text": SPEC,
                      "use_lsa": "false"}, 400),
            ("POST", {"action": "corpus",
                      "paths": "a.txt,b.txt"}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)

    captured = {}

    class FakeRegistry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    kwargs, fn = captured["analyze_requirements"]
    made = fn(text=SPEC)
    assert made["ok"] is True
    assert len(made["requirements"]) == 5 and made["reply"]
    listed = fn(action="list")
    assert len(listed["analyses"]) == 2
    shown = fn(action="show", analysis_id=made["analysis_id"])
    assert shown["ok"] is True
    assert len(shown["requirements"]) == 5
    report = fn(action="report", analysis_id=made["analysis_id"])
    assert report["ok"] is True
    assert report["report_path"].endswith(".md")
    assert fn()["ok"] is False
    # Unknown actions refuse; they no longer fall through to analyze.
    assert fn(action="teleport", text=SPEC)["ok"] is False
    assert fn(action="list")["analyses"].__len__() == 2
