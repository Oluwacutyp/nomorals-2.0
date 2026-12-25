"""Wave 160: deckcraft parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.deckcraft import (
    deckcraft_query, format_deckcraft_query)


def _home(tmp_path):
    (tmp_path / "workspace").mkdir()
    return str(tmp_path)


def _seed(tmp_path):
    home = _home(tmp_path)
    out = deckcraft_query("create", home=home, output="deck.pptx",
                          title="Launch", author="Devon")
    assert out["ok"], out
    out = deckcraft_query(
        "add", home=home, source="deck.pptx", output="deck2.pptx",
        kind="slide", layout="content", text="Hello Deck")
    assert out["ok"], out
    return home


def test_catalogues_paged_no_file_touched(tmp_path):
    home = _home(tmp_path)
    seen = []
    for offset in range(0, 26, 5):
        out = deckcraft_query("actions", home=home, limit=5,
                              offset=offset)
        assert out["ok"] and out["total"] == 26
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 26
    assert "render" in out["post_only"]
    kinds = deckcraft_query("kinds", home=home, limit=1, offset=1)
    assert kinds["total"] == 2 and kinds["kinds"][0]["kind"] == "textbox"
    layouts = deckcraft_query("layouts", home=home)
    assert layouts["total"] == 2
    status = deckcraft_query("status", home=home)
    assert "pptx" in status["provenance"]
    assert "Deckcraft" in format_deckcraft_query(status)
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
        {"action": "render", "source": "a.pptx", "output": "b.pptx"},
        {"action": "replace", "source": "a.pptx", "output": "b.pptx"},
        {"action": "add", "source": "a.pptx", "output": "b.pptx",
         "kind": "banner"},
        {"action": "add", "source": "a.pptx", "output": "b.pptx",
         "layout": "fancy"},
        {"action": "table", "source": "a.pptx", "output": "b.pptx",
         "rows": [["1", "2"]]},
        {"action": "image", "source": "a.pptx", "output": "b.pptx"},
        {"action": "metadata", "source": "a.pptx", "output": "b.pptx"},
        {"action": "style", "source": "a.pptx", "output": "b.pptx"},
        {"action": "style", "source": "a.pptx", "output": "b.pptx",
         "color": "red", "bold": True},
        {"action": "inspect", "source": "../escape.pptx"},
        {"action": "create", "output": "../escape.pptx"},
        {"action": "inspect", "source": 3},
        {"action": "replace", "source": "a.pptx", "output": "b.pptx",
         "text": "x", "first_only": "yes"},
        {"action": "table", "source": "a.pptx", "output": "b.pptx",
         "headers": [1]},
        {"action": "render", "source": "a.pptx", "output": "b.png",
         "width": 0},
    )
    for kw in cases:
        out = deckcraft_query(home=home, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert list((tmp_path / "workspace").iterdir()) == []


def test_create_inspect_paged_reads(tmp_path):
    home = _seed(tmp_path)
    out = deckcraft_query("inspect", home=home, source="deck2.pptx")
    assert out["ok"] and out["slides"] == 2 and out["shapes"] >= 1
    assert "slide(s)" in format_deckcraft_query(out)
    slides = deckcraft_query("slides", home=home,
                             source="deck2.pptx", limit=1, offset=1)
    assert slides["total"] == 2 and slides["count"] == 1
    assert not slides["has_more"]
    text = deckcraft_query("text", home=home, source="deck2.pptx")
    assert any("Hello Deck" in r["text"] for r in text["lines"])
    shapes = deckcraft_query("shapes", home=home,
                             source="deck2.pptx", limit=1)
    assert shapes["count"] == 1
    parts = deckcraft_query("parts", home=home, source="deck2.pptx",
                            limit=3, offset=3)
    assert parts["count"] == 3 and parts["has_more"]
    missing = deckcraft_query("inspect", home=home, source="no.pptx")
    assert not missing["ok"] and missing["error_kind"] == "not_found"


def test_writes_replace_table_notes_metadata(tmp_path):
    home = _seed(tmp_path)
    out = deckcraft_query(
        "replace", home=home, source="deck2.pptx",
        output="deck3.pptx", text="Hello Deck", new_text="Hola")
    assert out["ok"] and out["replacements"] == 1
    out = deckcraft_query(
        "table", home=home, source="deck3.pptx",
        output="deck4.pptx", slide=1, headers=["A", "B"],
        rows=[["1", "2"]])
    assert out["ok"] and out["columns"] == 2
    tables = deckcraft_query("tables", home=home, source="deck4.pptx")
    assert tables["tables"][0]["rows"] == [["A", "B"], ["1", "2"]]
    out = deckcraft_query(
        "set_notes", home=home, source="deck4.pptx",
        output="deck5.pptx", slide=1, text="say this")
    assert out["ok"]
    notes = deckcraft_query("notes", home=home, source="deck5.pptx")
    assert notes["notes"][1]["notes"] == "say this"
    out = deckcraft_query(
        "metadata", home=home, source="deck5.pptx",
        output="deck6.pptx", title="New Title")
    assert out["ok"] and out["fields"] == {"title": "New Title"}
    # Source untouched by writes naming a different output.
    text = deckcraft_query("text", home=home, source="deck2.pptx")
    assert any("Hello Deck" in r["text"] for r in text["lines"])


def test_render_reorder_remove_and_bad_slide(tmp_path):
    home = _seed(tmp_path)
    out = deckcraft_query(
        "render", home=home, source="deck2.pptx",
        output="slide.png", slide=1, width=320)
    assert out["ok"] and out["width"] == 320 and out["height"] == 180
    assert (tmp_path / "workspace" / "slide.png").read_bytes()[:4] \
        == b"\x89PNG"
    bad = deckcraft_query(
        "render", home=home, source="deck2.pptx",
        output="x.png", slide=99)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    out = deckcraft_query(
        "reorder", home=home, source="deck2.pptx",
        output="deck3.pptx", slide=1, to=0)
    assert out["ok"]
    bad = deckcraft_query(
        "remove", home=home, source="deck2.pptx",
        output="deck4.pptx", slide=99)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    out = deckcraft_query(
        "remove", home=home, source="deck3.pptx",
        output="deck5.pptx", slide=0)
    assert out["ok"] and out["slides"] == 1


def test_parity_attribution_paged(tmp_path):
    home = _home(tmp_path)
    out = deckcraft_query("parity", home=home, limit=2)
    assert out["ok"] and out["count"] == min(2, out["total"])
    assert "parity" in format_deckcraft_query(out)
    out = deckcraft_query("attribution", home=home, limit=2)
    assert out["ok"] and "attribution" in format_deckcraft_query(out)


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    home = _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", home)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {},
            json=lambda: body or {})

    status, _, payload = ep.h_devon_deckcraft(req(
        "GET", {"action": "slides", "source": "deck2.pptx",
                "limit": "1", "offset": "1"}))
    assert status == 200
    data = json.loads(payload)
    assert data["total"] == 2 and data["count"] == 1
    with pytest.raises(HttpError) as exc:
        ep.h_devon_deckcraft(req("GET", {"action": "create",
                                         "output": "x.pptx"}))
    assert exc.value.status == 400
    status, _, payload = ep.h_devon_deckcraft(req(
        "POST", body={"action": "create", "output": "made.pptx",
                      "title": "Made"}))
    assert status == 200 and json.loads(payload)["ok"]
    with pytest.raises(HttpError) as exc:
        ep.h_devon_deckcraft(req(
            "GET", {"action": "inspect", "source": "missing.pptx"}))
    assert exc.value.status == 404
