"""Wave 158: regex_lab parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.regex_lab import (
    format_regex_lab_query, regex_lab_query)


def test_catalogues_paged_no_store(tmp_path):
    seen = []
    for offset in (0, 5, 10, 15):
        out = regex_lab_query("actions", home=str(tmp_path),
                              limit=5, offset=offset)
        assert out["ok"] and out["total"] == 17
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 17
    assert "match" in out["post_only"] and "session" in out["post_only"]
    flavours = regex_lab_query("flavours", limit=3, offset=3)
    assert flavours["total"] == 7 and flavours["count"] == 3
    assert flavours["has_more"]
    by_name = {r["flavour"]: r for r in regex_lab_query(
        "flavours", limit=7)["flavours"]}
    assert by_name["python"]["verifiable_here"]
    assert not by_name["javascript"]["verifiable_here"]
    assert "no engine run" in by_name["rust"]["engine"]
    langs = regex_lab_query("languages", limit=50)
    assert langs["total"] == 8
    assert not any(r["executable_here"] for r in langs["languages"])
    assert not (tmp_path / "data").exists()
    assert "Regex lab" in format_regex_lab_query(out)


def test_status_and_sessions_no_store_named_not_created(tmp_path):
    out = regex_lab_query("status", home=str(tmp_path))
    assert out["ok"] and out["store"] == "unavailable"
    assert out["sessions"] == [] and out["total"] == 0
    assert "python re" in out["engines"]["python"]
    for action, kw in (("sessions", {}),
                       ("show", {"session_id": "rx-nope"}),
                       ("link", {"session_id": "rx-nope"})):
        out = regex_lab_query(action, home=str(tmp_path), **kw)
        assert not out["ok"] and out["error_kind"] == "unavailable", kw
    assert not (tmp_path / "data").exists()


def test_validation_before_touch(tmp_path):
    cases = (
        {"action": "nope"},
        {"action": "match", "pattern": "x", "text": "x",
         "flavour": "perl"},
        {"action": "code", "pattern": "x", "lang": "cobol"},
        {"action": "session", "pattern": "x", "code_lang": "cobol"},
        {"action": "match", "pattern": "x", "text": "x",
         "flags": "z"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "trace", "pattern": "x", "text": "x",
         "budget": 0},
        {"action": "match", "pattern": 3, "text": "x"},
        {"action": "match", "pattern": "x", "texts": [1]},
        {"action": "test", "pattern": "x",
         "tests": [{"text": "x", "should_match": "yes"}]},
        {"action": "verify", "code": "print(1)", "expected": [1]},
        {"action": "match", "pattern": "x", "text": "x",
         "run_fn": "node"},
        {"action": "explain"},
        {"action": "match", "pattern": "x"},
        {"action": "substitute", "pattern": "x", "text": "x"},
        {"action": "test", "pattern": "x"},
        {"action": "trace", "pattern": "x"},
        {"action": "generate"},
        {"action": "session"},
        {"action": "show"},
        {"action": "link"},
        {"action": "verify", "code": "print(1)"},
        {"action": "session", "pattern": "x", "replacement": "y"},
    )
    for kw in cases:
        out = regex_lab_query(home=str(tmp_path), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not (tmp_path / "data").exists()


def test_explain_match_substitute_test_trace_code(tmp_path):
    out = regex_lab_query("explain", pattern=r"^\d+$", limit=2)
    assert out["ok"] and out["total"] > 2 and out["has_more"]
    assert "_ast" not in out and "parser" in out["provenance"]
    assert "means" in format_regex_lab_query(out)
    bad = regex_lab_query("explain", pattern="(")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    # an explicitly empty pattern is a real pattern, not missing input
    empty = regex_lab_query("match", pattern="", text="ab")
    assert empty["ok"] and empty["total_matches"] >= 2
    matched = regex_lab_query(
        "match", pattern=r"(?P<word>\w+)@",
        texts=["a@b", "none", "c@d"], limit=2, offset=2)
    assert matched["ok"] and matched["total"] == 3
    assert matched["count"] == 1 and not matched["has_more"]
    assert matched["total_matches"] == 2
    assert "python re" in matched["provenance"]
    sub = regex_lab_query("substitute", pattern=r"\d+",
                          replacement="#", text="a1 b22")
    assert sub["ok"] and sub["result"] == "a# b#" and sub["count"] == 2
    tested = regex_lab_query(
        "test", pattern=r"^\d+$",
        tests=[{"text": "42", "should_match": True},
               {"text": "4a", "should_match": True}])
    assert tested["ok"] and tested["passed"] == 1
    assert tested["failed"] == 1 and tested["total"] == 2
    assert "FAIL" in format_regex_lab_query(tested)
    traced = regex_lab_query("trace", pattern=r"(a+)+$",
                             text="a" * 18 + "b", budget=200,
                             limit=5)
    assert traced["ok"] and traced["blow_up"]
    assert traced["count"] == 5 and traced["has_more"]
    assert "BLOW-UP" in format_regex_lab_query(traced)
    code = regex_lab_query("code", pattern=r"\d+", lang="rust",
                           texts=["a1"])
    assert code["ok"] and "Regex" in code["code"]
    assert "not executed" in code["provenance"]


def test_foreign_engine_and_verify_honesty():
    out = regex_lab_query("match", pattern=r"\d+", text="a1",
                          flavour="javascript")
    assert out["ok"] and not out["verifiable"] and out["results"] == []
    assert "no engine run" in out["provenance"]
    rows = [{"text": "a1", "matches": [
        {"start": 1, "end": 2, "match": "1", "groups": []}]}]

    def runner(code, lang):
        if "RegExp" in code or lang == "javascript":
            return {"stdout": json.dumps({"results": rows}),
                    "stderr": "", "exit_code": 0}
        return {"stdout": json.dumps({"results": rows}),
                "stderr": "", "exit_code": 0}

    out = regex_lab_query("match", pattern=r"\d+", text="a1",
                          flavour="javascript", run_fn=runner)
    assert out["ok"] and out["verifiable"]
    assert out["total_matches"] == 1
    assert "code runner" in out["provenance"]
    verified = regex_lab_query(
        "verify", code="print('x')", lang="python",
        pattern=r"\d+", text="a1", run_fn=runner)
    assert verified["ok"] and verified["verified"]
    unverified = regex_lab_query(
        "verify", code="print('x')", lang="python", expected=rows)
    assert unverified["ok"] and not unverified["verified"]
    assert "no code runner" in unverified["reason"]
    # a garbage runner dict must not crash the never-raises organ
    garbage = regex_lab_query(
        "verify", code="x", lang="python", expected=rows,
        run_fn=lambda c, l: {"stdout": 123, "stderr": None,
                             "exit_code": "x"})
    assert garbage["ok"] and not garbage["verified"]
    dead = regex_lab_query(
        "match", pattern=r"\d+", text="a1", flavour="go",
        run_fn=lambda c, l: {"stdout": 42})
    assert dead["ok"] and not dead["verifiable"]


def test_generate_session_sessions_show_link(tmp_path):
    out = regex_lab_query("generate", description="email address")
    assert out["ok"] and out["proved"] and out["template"] == "email"
    out = regex_lab_query("generate", description="quantum flux")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = regex_lab_query(
        "generate", description="three digits",
        positives=["123"], negatives=["12a"],
        llm_fn=lambda prompt: "```\n\\d{3}\n```")
    assert out["ok"] and out["proved"] and not out["template"]
    session = regex_lab_query(
        "session", home=str(tmp_path), pattern=r"\d+",
        texts=["a1 b22"], replacement="#", trace_text="a1",
        code_lang="python",
        tests=[{"text": "42", "should_match": True}])
    assert session["ok"] and session["session_ok"]
    assert session["link"].startswith("regex:")
    assert session["code_verification"]["verified"] is False
    sid = session["session_id"]
    listed = regex_lab_query("sessions", home=str(tmp_path))
    assert listed["ok"] and listed["total"] == 1
    assert listed["sessions"][0]["session_id"] == sid
    shown = regex_lab_query("show", home=str(tmp_path),
                            session_id=sid[:6])
    assert shown["ok"] and shown["session_id"] == sid
    missing = regex_lab_query("show", home=str(tmp_path),
                              session_id="rx-zzzzzzzz")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    encoded = regex_lab_query("link", home=str(tmp_path),
                              session_id=sid)
    assert encoded["ok"] and encoded["link"] == session["link"]
    decoded = regex_lab_query("link", link=encoded["link"])
    assert decoded["ok"]
    assert decoded["decoded"]["pattern"] == r"\d+"
    via_link = regex_lab_query("show", session_id=encoded["link"])
    assert via_link["ok"] and via_link["pattern"] == r"\d+"
    bad_link = regex_lab_query("link", link="regex:!!!")
    assert not bad_link["ok"]
    assert bad_link["error_kind"] == "bad_input"
    status = regex_lab_query("status", home=str(tmp_path))
    assert status["store"] == "ready" and status["total"] == 1


def _request(method, query=None, body=None):
    return SimpleNamespace(
        handler=SimpleNamespace(command=method),
        query=query or {}, json=lambda: body or {})


def test_endpoint_get_reads_post_only_data(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)
    status, _ctype, raw = svc.h_devon_regex_lab(_request(
        "GET", query={"action": "flavours", "limit": "3"}))
    data = json.loads(raw)
    assert status == 200 and data["total"] == 7
    assert data["count"] == 3
    with pytest.raises(HttpError) as caught:
        svc.h_devon_regex_lab(_request(
            "GET", query={"action": "match", "pattern": "x",
                          "text": "x"}))
    assert caught.value.status == 400
    assert "POST-only" in str(caught.value)
    with pytest.raises(HttpError) as caught:
        svc.h_devon_regex_lab(_request(
            "GET", query={"action": "sessions"}))
    assert caught.value.status == 503
    status, _ctype, raw = svc.h_devon_regex_lab(_request(
        "POST", body={"action": "match", "pattern": r"\d+",
                      "text": "a12"}))
    data = json.loads(raw)
    assert status == 200 and data["total_matches"] == 1
    with pytest.raises(HttpError) as caught:
        svc.h_devon_regex_lab(_request(
            "POST", body={"action": "match", "pattern": "x",
                          "text": "x", "flavour": "perl"}))
    assert caught.value.status == 400
    with pytest.raises(HttpError) as caught:
        svc.h_devon_regex_lab(_request(
            "POST", body={"action": "actions", "limit": True}))
    assert caught.value.status == 400
    status, _ctype, raw = svc.h_devon_regex_lab(_request(
        "POST", body={"action": "session", "pattern": r"\d+",
                      "texts": ["a1"]}))
    assert status == 200 and json.loads(raw)["session_ok"]
    with pytest.raises(HttpError) as caught:
        svc.h_devon_regex_lab(_request(
            "GET", query={"action": "show",
                          "session_id": "rx-zzzzzzzz"}))
    assert caught.value.status == 404
