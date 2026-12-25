"""Wave 168: gridcraft parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.gridcraft import (
    format_gridcraft_query, gridcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = gridcraft_query("create", home=home, output="book.xlsx",
                          title="Budget")
    assert out["ok"], out
    for ref, text in (("A1", "5"), ("A2", "7"), ("B1", "rent")):
        out = gridcraft_query("set", home=home, source="book.xlsx",
                              output="book.xlsx", sheet="Sheet1",
                              ref=ref, text=text)
        assert out["ok"], out
    out = gridcraft_query("formula", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Sheet1",
                          ref="A3", text="=SUM(A1:A2)")
    assert out["ok"] and out["cells"][0]["value"] == 12, out
    return home


def test_catalogue_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 23, 5):
        out = gridcraft_query("actions", home=home, limit=5,
                              offset=offset)
        assert out["ok"] and out["total"] == 23
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 23
    assert "insert_rows" in out["post_only"]
    status = gridcraft_query("status", home=home)
    assert "spreadsheet" in status["provenance"]
    assert "Gridcraft" in format_gridcraft_query(status)
    assert list((tmp_path / "workspace").iterdir()) == []


def test_validation_before_touch(tmp_path):
    home = _home(tmp_path)
    cases = (
        {"action": "nope"},
        {"action": "actions", "limit": True},
        {"action": "actions", "offset": -1},
        {"action": "inspect"},
        {"action": "inspect", "source": "book.xls"},
        {"action": "create"},
        {"action": "create", "output": "book.csv"},
        {"action": "set", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "ref": "1A"},
        {"action": "set", "source": "book.xlsx",
         "output": "out.xlsx", "ref": "A1"},
        {"action": "formula", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "ref": "A1"},
        {"action": "style", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "ref": "A1"},
        {"action": "style", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "ref": "A1",
         "color": "red"},
        {"action": "add", "source": "book.xlsx",
         "output": "out.xlsx"},
        {"action": "rename", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1"},
        {"action": "insert_rows", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "at": 0},
        {"action": "insert_cols", "source": "book.xlsx",
         "output": "out.xlsx", "sheet": "Sheet1", "count": 0},
        {"action": "metadata", "source": "book.xlsx",
         "output": "out.xlsx"},
        {"action": "cells", "source": "../escape.xlsx"},
    )
    for kw in cases:
        out = gridcraft_query(home=home, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] == "bad_input", kw
    assert list((tmp_path / "workspace").iterdir()) == []


def test_reads_paged_and_honest_missing(tmp_path):
    home = _seed(tmp_path)
    insp = gridcraft_query("inspect", home=home, source="book.xlsx")
    assert insp["ok"] and insp["sheets"][0]["cells"] == 4
    assert insp["properties"]["title"] == "Budget"
    seen = []
    for offset in (0, 2):
        out = gridcraft_query("cells", home=home,
                              source="book.xlsx", limit=2,
                              offset=offset)
        assert out["ok"] and out["total"] == 4
        seen += [(r["sheet"], r["ref"]) for r in out["cells"]]
    assert len(seen) == len(set(seen)) == 4
    forms = gridcraft_query("formulas", home=home,
                            source="book.xlsx")
    assert forms["total"] == 1
    assert forms["cells"][0]["formula"] == "SUM(A1:A2)"
    assert forms["cells"][0]["display"] == 12
    vals = gridcraft_query("values", home=home, source="book.xlsx")
    assert [r["values"] for r in vals["rows"]] == [
        [5, "rent"], [7, None], [12, None]]
    assert "Sheet1 row 3: 12" in format_gridcraft_query(vals)
    rec = gridcraft_query("recalc", home=home, source="book.xlsx")
    assert rec["ok"] and rec["cells"][0]["value"] == 12
    missing = gridcraft_query("inspect", home=home,
                              source="ghost.xlsx")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    nosheet = gridcraft_query("cells", home=home,
                              source="book.xlsx", sheet="Nope")
    assert nosheet["error_kind"] == "not_found"
    assert "Sheet1" in nosheet["error"]


def test_structural_writes_shift_and_retarget(tmp_path):
    home = _seed(tmp_path)
    out = gridcraft_query("insert_rows", home=home,
                          source="book.xlsx", output="book.xlsx",
                          sheet="Sheet1", at=1)
    assert out["ok"] and out["cells"][0]["cell"] == "Sheet1!A4"
    forms = gridcraft_query("formulas", home=home,
                            source="book.xlsx")
    assert forms["cells"][0]["formula"] == "SUM(A2:A3)"
    out = gridcraft_query("insert_cols", home=home,
                          source="book.xlsx", output="book.xlsx",
                          sheet="Sheet1", at=1)
    assert out["ok"]
    forms = gridcraft_query("formulas", home=home,
                            source="book.xlsx")
    assert forms["cells"][0]["ref"] == "B4"
    assert forms["cells"][0]["formula"] == "SUM(B2:B3)"
    out = gridcraft_query("add", home=home, source="book.xlsx",
                          output="book.xlsx", name="Notes")
    assert out["ok"] and out["sheets"] == ["Sheet1", "Notes"]
    out = gridcraft_query("rename", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Sheet1",
                          name="Data")
    assert out["ok"] and out["sheets"] == ["Data", "Notes"]
    out = gridcraft_query("remove", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Notes")
    assert out["ok"] and out["sheets"] == ["Data"]
    # Last sheet removal is refused by the organ, named not faked.
    out = gridcraft_query("remove", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Data")
    assert not out["ok"] and out["error_kind"] == "bad_input"


def test_style_metadata_and_bad_formula(tmp_path):
    home = _seed(tmp_path)
    out = gridcraft_query("style", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Sheet1",
                          ref="A1", bold=True, color="FF0000",
                          number_format="#,##0")
    assert out["ok"], out
    cells = gridcraft_query("cells", home=home, source="book.xlsx",
                            sheet="Sheet1")
    a1 = [r for r in cells["cells"] if r["ref"] == "A1"][0]
    assert a1["style"]["bold"] is True
    out = gridcraft_query("metadata", home=home,
                          source="book.xlsx", output="book.xlsx",
                          author="Stephanie")
    assert out["ok"]
    insp = gridcraft_query("inspect", home=home, source="book.xlsx")
    assert insp["properties"].get("creator") == "Stephanie" or \
        insp["properties"].get("author") == "Stephanie"
    bad = gridcraft_query("formula", home=home, source="book.xlsx",
                          output="book.xlsx", sheet="Sheet1",
                          ref="C1", text="=SUM(")
    assert not bad["ok"]
    cells = gridcraft_query("cells", home=home, source="book.xlsx")
    assert all(r["ref"] != "C1" for r in cells["cells"])


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    par = gridcraft_query("parity", home=home, limit=2)
    assert par["ok"] and par["count"] == 2 and par["has_more"]
    assert par["failed"] == []
    att = gridcraft_query("attribution", home=home, limit=2)
    assert att["ok"] and att["count"] == 2 and "checked" in att
    assert "parity" in format_gridcraft_query(par)


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_gridcraft(
        req("GET", {"action": "cells", "source": "book.xlsx",
                    "limit": "2"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 4 and data["count"] == 2
    with pytest.raises(HttpError) as exc:
        ep.h_devon_gridcraft(req("GET", {"action": "create",
                                         "output": "x.xlsx"}))
    assert exc.value.status == 400
    status, _, payload = ep.h_devon_gridcraft(
        req("POST", body={"action": "set", "source": "book.xlsx",
                          "output": "book.xlsx", "sheet": "Sheet1",
                          "ref": "A1", "text": "10"}))
    assert status == 200 and json.loads(payload)["ok"]
    rec = gridcraft_query("recalc", home=home, source="book.xlsx")
    assert rec["cells"][0]["value"] == 17
    with pytest.raises(HttpError) as exc:
        ep.h_devon_gridcraft(
            req("GET", {"action": "inspect",
                        "source": "missing.xlsx"}))
    assert exc.value.status == 404
