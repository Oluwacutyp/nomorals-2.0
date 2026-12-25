"""Wave 159: wordcraft parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.wordcraft import (
    format_wordcraft_query, wordcraft_query)

FIXTURES = Path(__file__).parent / "fixtures" / "wordcraft"


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path, name="simple.docx"):
    home = _home(tmp_path)
    (tmp_path / "workspace" / name).write_bytes(
        (FIXTURES / name).read_bytes())
    return home


def test_catalogues_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in (0, 5, 10, 15):
        out = wordcraft_query("actions", home=home, limit=5,
                              offset=offset)
        assert out["ok"] and out["total"] == 19
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 19
    assert "create" in out["post_only"]
    kinds = wordcraft_query("kinds", home=home, limit=2, offset=2)
    assert kinds["total"] == 3 and kinds["count"] == 1
    assert not kinds["has_more"]
    status = wordcraft_query("status", home=home)
    assert status["ok"] and "docx" in status["provenance"]
    assert "Wordcraft" in format_wordcraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "inspect"},
        {"action": "create"},
        {"action": "create", "output": "x.txt"},
        {"action": "replace", "source": "a.docx",
         "output": "b.docx"},
        {"action": "add", "source": "a.docx", "output": "b.docx"},
        {"action": "add", "source": "a.docx", "output": "b.docx",
         "text": "hi", "kind": "banner"},
        {"action": "add", "source": "a.docx", "output": "b.docx",
         "text": "hi", "kind": "heading", "level": 9},
        {"action": "table", "source": "a.docx", "output": "b.docx",
         "rows": [["1", "2"]]},
        {"action": "metadata", "source": "a.docx",
         "output": "b.docx"},
        {"action": "style", "source": "a.docx", "output": "b.docx"},
        {"action": "style", "source": "a.docx", "output": "b.docx",
         "color": "red", "bold": True},
        {"action": "inspect", "source": "../escape.docx"},
        {"action": "create", "output": "../escape.docx"},
        {"action": "inspect", "source": 3},
        {"action": "replace", "source": "a.docx",
         "output": "b.docx", "text": "x", "first_only": "yes"},
        {"action": "table", "source": "a.docx", "output": "b.docx",
         "headers": [1]},
    )
    for kw in cases:
        out = wordcraft_query(home=home, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert list((tmp_path / "workspace").iterdir()) == []


def test_reads_paged_over_real_fixture(tmp_path):
    home = _seed(tmp_path, "styled.docx")
    out = wordcraft_query("inspect", home=home, source="styled.docx")
    assert out["ok"] and out["paragraphs"] == 7
    assert out["core_properties"]["title"] == "Styled Fixture"
    assert "Styled Fixture" in format_wordcraft_query(out)
    seen = []
    for offset in (0, 3, 6):
        page = wordcraft_query("paragraphs", home=home,
                               source="styled.docx", limit=3,
                               offset=offset)
        assert page["total"] == 7
        seen += [r["index"] for r in page["paragraphs"]]
    assert seen == list(range(7))
    outline = wordcraft_query("outline", home=home,
                              source="styled.docx", limit=1)
    assert outline["total"] == 2 and outline["has_more"]
    assert outline["outline"][0]["text"] == "Chapter One"
    text = wordcraft_query("text", home=home, source="styled.docx",
                           limit=2, offset=2)
    assert text["count"] == 2 and text["total"] > 2
    styles = wordcraft_query("styles", home=home,
                             source="styled.docx", limit=3)
    assert styles["count"] == 3 and styles["has_more"]
    parts = wordcraft_query("parts", home=home,
                            source="styled.docx", limit=50)
    assert any(r["part"] == "word/document.xml"
               for r in parts["parts"])
    missing = wordcraft_query("inspect", home=home,
                              source="nope.docx")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_tables_and_broken_docx_honesty(tmp_path):
    home = _seed(tmp_path, "table.docx")
    out = wordcraft_query("tables", home=home, source="table.docx",
                          limit=1)
    assert out["ok"] and out["total"] == 2 and out["has_more"]
    assert out["tables"][0]["rows"][1] == ["Ada", "92"]
    assert "Ada | 92" in format_wordcraft_query(out)
    (tmp_path / "workspace" / "broken.docx").write_bytes(
        (FIXTURES / "broken.docx").read_bytes())
    bad = wordcraft_query("inspect", home=home, source="broken.docx")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert "not a readable .docx" in bad["error"]


def test_create_add_replace_style_table_metadata(tmp_path):
    home = _home(tmp_path)
    out = wordcraft_query("create", home=home, output="doc.docx")
    assert out["ok"] and out["paragraphs"] == 0
    # No literal "None" title from the old create path.
    inspected = wordcraft_query("inspect", home=home,
                                source="doc.docx")
    assert inspected["core_properties"].get("title") in ("", None)
    out = wordcraft_query("add", home=home, source="doc.docx",
                          output="doc2.docx", kind="heading",
                          text="Chapter One", level=1)
    assert out["ok"] and out["index"] == 0
    out = wordcraft_query("add", home=home, source="doc2.docx",
                          output="doc3.docx",
                          text="Ada wrote this. Ada again.")
    assert out["ok"] and out["paragraphs"] == 2
    out = wordcraft_query("replace", home=home, source="doc3.docx",
                          output="doc4.docx", text="Ada",
                          new_text="Grace", first_only=True)
    assert out["ok"] and out["replacements"] == 1
    text = wordcraft_query("text", home=home, source="doc4.docx")
    assert "Grace wrote this. Ada again." in [
        r["text"] for r in text["lines"]]
    out = wordcraft_query("style", home=home, source="doc4.docx",
                          output="doc5.docx", para=1, run=0,
                          bold=True, color="C00000", size=28)
    assert out["ok"]
    paras = wordcraft_query("paragraphs", home=home,
                            source="doc5.docx")
    run = paras["paragraphs"][1]["runs"][0]
    assert run["bold"] and run["color"] == "C00000"
    out = wordcraft_query("table", home=home, source="doc5.docx",
                          output="doc6.docx",
                          headers=["Name", "Score"],
                          rows=[["Ada", "92"]])
    assert out["ok"] and out["tables"] == 1
    out = wordcraft_query("metadata", home=home, source="doc6.docx",
                          output="doc7.docx", title="Report",
                          author="Ada")
    assert out["ok"] and out["fields"]["title"] == "Report"
    inspected = wordcraft_query("inspect", home=home,
                                source="doc7.docx")
    assert inspected["core_properties"]["title"] == "Report"
    # Source untouched by every write above.
    assert wordcraft_query("inspect", home=home,
                           source="doc.docx")["paragraphs"] == 0


def test_parity_attribution_paged():
    out = wordcraft_query("parity", limit=3, offset=3)
    assert out["ok"] and out["failed"] == 0 and out["total"] == 10
    assert out["count"] == 3 and out["has_more"]
    assert "parity" in format_wordcraft_query(out)
    out = wordcraft_query("attribution", limit=5)
    assert out["ok"] and out["failed"] == 0
    assert out["total"] == out["checked"] + out["skipped"]


def _request(method, query=None, body=None):
    return SimpleNamespace(
        handler=SimpleNamespace(command=method),
        query=query or {}, json=lambda: body or {})


def test_endpoint_get_reads_post_only_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    (tmp_path / "workspace").mkdir()
    svc = object.__new__(DevonEndpoints)
    status, _ctype, raw = svc.h_devon_wordcraft(
        _request("GET", query={"action": "actions", "limit": "5",
                               "offset": "5"}))
    data = json.loads(raw)
    assert status == 200 and data["count"] == 5
    assert data["total"] == 19
    with pytest.raises(HttpError) as caught:
        svc.h_devon_wordcraft(_request(
            "GET", query={"action": "create", "output": "x.docx"}))
    assert caught.value.status == 400
    status, _ctype, raw = svc.h_devon_wordcraft(_request(
        "POST", body={"action": "create", "output": "x.docx",
                      "title": "Hi"}))
    assert status == 200 and json.loads(raw)["ok"]
    status, _ctype, raw = svc.h_devon_wordcraft(_request(
        "GET", query={"action": "inspect", "source": "x.docx"}))
    assert json.loads(raw)["core_properties"]["title"] == "Hi"
    with pytest.raises(HttpError) as caught:
        svc.h_devon_wordcraft(_request(
            "GET", query={"action": "inspect",
                          "source": "nope.docx"}))
    assert caught.value.status == 404
    with pytest.raises(HttpError) as caught:
        svc.h_devon_wordcraft(_request(
            "POST", body={"action": "create",
                          "output": "../escape.docx"}))
    assert caught.value.status == 400
