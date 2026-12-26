"""Wave 183: codecard parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.imggen.codecard import (CodeCardError,
                                           render_code_image)
from nomorals.tools.codecard import (codecard_is_write,
                                     codecard_query,
                                     format_codecard_query)

PY = "def greet(name):\n    return f'Hello, {name}!'\n"


def test_catalogue_themes_presets_paged_nothing_written(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 8, 3):
        out = codecard_query("actions", limit=3, offset=offset,
                             home=home)
        assert out["ok"] and out["total"] == 8
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 8
    assert out["post_only"] == ["render"]
    assert codecard_is_write("screenshot")
    assert not codecard_is_write("plan")
    themes = []
    for offset in range(0, 8, 3):
        out = codecard_query("themes", limit=3, offset=offset,
                             home=home)
        assert out["ok"] and out["total"] == 8
        themes += [r["name"] for r in out["themes"]]
    assert len(themes) == len(set(themes)) == 8
    assert themes[0] == "dracula"
    presets = codecard_query("presets", home=home)
    assert presets["total"] == 4
    assert presets["presets"][0]["name"] == "carbon"
    assert presets["presets"][1]["gradient"] == ["#2b2d5c",
                                                 "#14152a"]
    status = codecard_query("status", home=home)
    assert status["pygments"] is True
    assert status["default_theme"] == "dracula"
    assert not (tmp_path / "home").exists()  # reads touch nothing
    assert "Provenance:" in format_codecard_query(status)
    assert not codecard_query("explode", home=home)["ok"]


def test_languages_paged_and_filtered(tmp_path):
    home = str(tmp_path / "home")
    out = codecard_query("languages", query="python", home=home)
    assert out["ok"] and out["total"] >= 1
    names = [r["name"] for r in out["languages"]]
    assert "Python" in names
    first = codecard_query("languages", limit=5, offset=0,
                           home=home)
    second = codecard_query("languages", limit=5, offset=5,
                            home=home)
    assert first["total"] == second["total"] > 100
    assert not ({r["name"] for r in first["languages"]}
                & {r["name"] for r in second["languages"]})
    assert "Languages (" in format_codecard_query(first)
    assert not (tmp_path / "home").exists()


def test_plan_resolves_effective_look_writes_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = codecard_query("plan", code=PY, language="py",
                         theme="Dracula", preset="RAY",
                         font_size=20, home=home)
    assert out["ok"] and out["language"] == "Python"
    assert out["lines"] == 2
    assert out["effective"]["theme"] == "dracula"
    assert out["effective"]["font_size"] == 15
    assert any("fixes font_size" in n for n in out["notes"])
    assert not (tmp_path / "home").exists()
    unknown = codecard_query("plan", code=PY, language="nope-lang",
                             theme="nope-theme", home=home)
    assert unknown["ok"]  # organ fallback, named not silent
    assert unknown["effective"]["theme"] == "dracula"
    assert any("unknown theme" in n for n in unknown["notes"])
    assert any("no lexer" in n for n in unknown["notes"])
    assert "nothing written" in format_codecard_query(out)


def test_render_roundtrip_png_and_document(tmp_path):
    home = str(tmp_path / "home")
    out = codecard_query("render", code=PY, language="python",
                         title="greet.py", home=home)
    assert out["ok"] and out["theme"] == "dracula"
    png = Path(out["paths"][0])
    assert png.is_file() and Path(out["document"]).is_file()
    assert Image.open(png).format == "PNG"
    assert out["render_hash"]
    again = codecard_query("render", code=PY, language="python",
                           title="greet.py", home=home)
    assert again["render_hash"] == out["render_hash"]
    text = format_codecard_query(out)
    assert "Code card rendered" in text and "Provenance:" in text
    # file source inside the workspace, named out
    src = tmp_path / "home" / "workspace" / "snippet.py"
    src.write_text(PY, encoding="utf-8")
    named = codecard_query("render", file="snippet.py",
                           language="python", out="card.png",
                           home=home)
    assert named["ok"]
    assert Path(named["paths"][0]).name == "card.png"


def test_validation_before_touch_and_escapes_refused(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        ("render", {"code": PY, "file": "x.py"}),
        ("render", {"code": "  "}),
        ("render", {"code": PY, "preset": "nope"}),
        ("render", {"code": PY, "font_size": True}),
        ("render", {"code": PY, "font_size": 15.5}),
        ("render", {"code": PY, "font_size": 9}),
        ("render", {"code": PY, "chrome": "false"}),
        ("render", {"code": PY, "out": "card.jpg"}),
        ("themes", {"limit": True}),
        ("themes", {"offset": -1}),
    ]
    for action, kw in bad:
        out = codecard_query(action, home=home, **kw)
        assert not out["ok"], (action, kw, out)
        assert out["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()
    missing = codecard_query("render", file="ghost.py", home=home)
    assert missing["error_kind"] == "not_found"
    outside = tmp_path / "outside.py"
    outside.write_text(PY, encoding="utf-8")
    escape = codecard_query("render", file=str(outside), home=home)
    assert escape["error_kind"] == "refused"
    escape_out = codecard_query(
        "render", code=PY, out=str(tmp_path / "evil.png"),
        home=home)
    assert escape_out["error_kind"] == "refused"
    assert not (tmp_path / "evil.png").exists()


def test_organ_type_and_case_root_fixes():
    # garbage types are named CodeCardErrors, never crashes or
    # silently-truthy strings
    for kw in ({"font_size": "15"}, {"font_size": 15.5},
               {"font_size": True}, {"chrome": "false"},
               {"theme": 3}, {"title": 3}, {"preset": 3}):
        with pytest.raises(CodeCardError):
            render_code_image(PY, **kw)
    with pytest.raises(CodeCardError):
        render_code_image(3)  # type: ignore[arg-type]
    # case-insensitive theme/preset render the named look
    card = render_code_image(PY, language="python",
                             theme="Nord", preset="Carbon")
    assert card.theme == "nord" and card.preset == "carbon"
    ray = render_code_image(PY, language="python", preset="RAY",
                            theme="DRACULA")
    assert ray.preset == "ray"
    assert not any("fixes theme" in n for n in ray.notes)


def test_endpoint_reads_post_only_and_brain_parity(tmp_path,
                                                   monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("NM_HOME", str(home))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_codecard(
        req({"action": "themes", "limit": "2", "offset": "2"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 2
    assert out["total"] == 8
    with pytest.raises(HttpError) as exc:  # render POST-only
        svc.h_devon_codecard(req({"action": "render",
                                  "code": PY}))
    assert exc.value.status == 400
    status, _ctype, raw = svc.h_devon_codecard(req(
        body={"action": "render", "code": PY,
              "language": "python", "chrome": "false"},
        command="POST"))
    out = json.loads(raw)
    assert status == 200 and Path(out["paths"][0]).is_file()
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_codecard(req(
            body={"action": "themes", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # workspace escape
        svc.h_devon_codecard(req(
            body={"action": "render", "code": PY,
                  "out": str(tmp_path / "evil.png")},
            command="POST"))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # missing file
        svc.h_devon_codecard(req({"action": "plan",
                                  "file": "ghost.py"}))
    assert exc.value.status == 404
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/codecard", "devon_codecard") in ROUTES
    assert ("POST", "/v1/devon/codecard",
            "devon_codecard") in ROUTES
    assert "GET /v1/devon/codecard" in ROUTE_DOCS
    assert "POST /v1/devon/codecard" in ROUTE_DOCS
    # brain tool parity: same organ, same workspace
    from nomorals.tools.codecard import register
    ctx = SimpleNamespace(
        workspace=str(home / "workspace"),
        settings=SimpleNamespace(
            home=str(home),
            workspace_dir=str(home / "workspace")))
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    tool = registered["code_card"]
    assert tool(action="themes")["default"] == "dracula"
    assert tool(action="status")["pygments"] is True
    assert not tool(action="render", code=PY,
                    chrome="false")["ok"]
    rendered = tool(action="render", code=PY, language="python")
    assert rendered["ok"] and Path(rendered["paths"][0]).is_file()
    assert format_codecard_query(
        {"ok": False, "error": "no card"}) == "Codecard: no card"
