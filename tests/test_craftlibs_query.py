"""Wave 173: craftlibs parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.craftlibs import (
    craftlibs_action, craftlibs_query, format_craftlibs_query)


def test_catalogue_paged_nothing_touched():
    seen = []
    for offset in range(0, 27, 5):
        out = craftlibs_query("actions", limit=5, offset=offset)
        assert out["ok"] and out["total"] == 27
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 27
    assert "ai_bind" in out["post_only"]
    assert "noise" in out["post_only"]
    assert "languages" not in out["post_only"]
    mods = craftlibs_query("modules", limit=3, offset=6)
    assert mods["total"] == 7 and mods["count"] == 1
    assert not mods["has_more"]
    fns = craftlibs_query("noise_functions", limit=20)
    assert fns["total"] == 9
    assert "point_fbm" in format_craftlibs_query(fns)
    status = craftlibs_query("status")
    assert status["ok"] and "codec" in status["modules"]
    assert "craftlibs:" in format_craftlibs_query(status)
    assert not craftlibs_query("nope")["ok"]
    assert not craftlibs_query("actions", limit=True)["ok"]
    assert not craftlibs_query("actions", offset=-1)["ok"]


def test_noise_validated_and_real():
    out = craftlibs_query("noise", function="point_perlin",
                          args=[[0.5, 0.5, 0.5], 7])
    assert out["ok"] and isinstance(out["value"], float)
    grid = craftlibs_query("noise", function="grid_perlin",
                           args=[4, 3, 2.0, 7])
    assert grid["ok"] and len(grid["value"]) == 3
    assert len(grid["value"][0]) == 4
    fbm = craftlibs_query("noise", function="point_fbm",
                          args=[[0.5, 0.5, 0.5], 3, 7,
                                "point_perlin"])
    assert fbm["ok"]
    for bad in (
            {"function": "grid_hash2", "args": [1, 2, 3, 4]},
            {"function": "point_perlin", "args": [0.5, 0.5]},
            {"function": "point_perlin",
             "args": [[True, 0, 0], 7]},
            {"function": "point_perlin",
             "args": [[0, 0, 0], True]},
            {"function": "point_fbm",
             "args": [[0, 0, 0], 0, 7, "point_perlin"]},
            {"function": "point_fbm",
             "args": [[0, 0, 0], 3, 7, "grid_perlin"]},
            {"function": "grid_perlin", "args": [0, 3, 2.0, 7]},
            {"function": "grid_perlin",
             "args": [4, 3, math.inf, 7]},
            {"function": "grid_fbm", "args": [4, 3, 2.0, 7]}):
        out = craftlibs_query("noise", **bad)
        assert not out["ok"] and out["error_kind"] == "bad_input", bad
    # Brain tool: undocumented internals no longer reachable,
    # arg-shape TypeErrors become named ValueErrors.
    with pytest.raises(ValueError):
        craftlibs_action("noise", function="grid_hash2",
                         args=[1, 2, 3, 4])
    with pytest.raises(ValueError):
        craftlibs_action("noise", function="point_perlin",
                         args=[0.5, 0.5])


def test_codec_and_pdf():
    out = craftlibs_query("codec", document={"title": "x", "n": 1})
    assert out["ok"] and out["round_trip"] and out["bytes"] > 0
    assert not craftlibs_query("codec", document=[1, 2])["ok"]
    with pytest.raises(ValueError):
        craftlibs_action("codec", document=[1, 2])
    ok = craftlibs_query("pdf_url",
                         safe_url="https://example.com/a")
    assert ok["ok"] and ok["safe"] is True
    bad = craftlibs_query("pdf_url", safe_url="javascript:alert(1)")
    assert bad["ok"] and bad["safe"] is False
    assert not craftlibs_query("pdf_url")["ok"]
    pdf = craftlibs_query("pdf_write", write="hello craftlibs",
                          title="Wave")
    assert pdf["ok"] and pdf["pages"] == 1
    assert pdf["title"] == "Wave"
    assert not craftlibs_query("pdf_write")["ok"]


def test_i18n_surface():
    out = craftlibs_query("i18n_format", value=1234.5,
                          locale="de", decimals=2)
    assert out["ok"] and out["formatted"]
    assert not craftlibs_query("i18n_format", value=math.nan)["ok"]
    assert not craftlibs_query("i18n_format", value=1.0,
                               decimals=-1)["ok"]
    with pytest.raises(ValueError):
        craftlibs_action("i18n", format=1.5, decimals=-3)
    parsed = craftlibs_query("i18n_parse", text="1.234,5",
                             locale="de")
    assert parsed["ok"] and parsed["value"] == pytest.approx(1234.5)
    size = craftlibs_query("file_size", file_size=2048,
                           style="iec")
    assert size["ok"] and size["size"]
    assert not craftlibs_query("file_size", file_size=-5)["ok"]
    assert not craftlibs_query("file_size", file_size=5,
                               style="nope")["ok"]
    with pytest.raises(ValueError):
        craftlibs_action("i18n", file_size=-5)
    tr = craftlibs_query("translate", key="Hello", locale="en")
    assert tr["ok"] and tr["text"]
    assert not craftlibs_query("translate")["ok"]
    pl = craftlibs_query("plural", source="cat", count=2)
    assert pl["ok"] and pl["text"]
    assert not craftlibs_query("plural", source="cat",
                               count=True)["ok"]
    assert not craftlibs_query("plural", source="cat",
                               count=-1)["ok"]
    with pytest.raises(ValueError):
        craftlibs_action("i18n", op="plural", source="cat",
                         count=True)
    langs = craftlibs_query("languages", limit=5, offset=5)
    assert langs["ok"] and langs["total"] >= 40
    assert langs["count"] == 5 and langs["has_more"]
    assert langs["languages"][0]["name"]


def test_ai_surface_and_root_fixes():
    models = craftlibs_query("ai_models", limit=1)
    assert models["ok"] and models["total"] == 2
    assert models["models"][0]["capability"] == "motion.suggest"
    assert "local-motion" in format_craftlibs_query(models)
    # Brain tool models used to crash on m.spec.
    assert craftlibs_action("ai", kind="models")["models"]
    sug = craftlibs_query("ai_suggest", prompt="bounce",
                          kind="motion")
    assert sug["ok"] and sug["suggestion"]
    ease = craftlibs_query("ai_suggest", prompt="slide",
                           kind="easing")
    assert ease["ok"]
    assert not craftlibs_query("ai_suggest", prompt="x",
                               kind="garbage")["ok"]
    assert not craftlibs_query("ai_suggest", kind="motion")["ok"]
    with pytest.raises(ValueError):
        craftlibs_action("ai", kind="garbage", suggest="bounce")
    conf = craftlibs_query("ai_conformance")
    assert conf["ok"] and conf["lifecycle"]
    http = craftlibs_query("ai_http",
                           base="https://api.example.com/v1")
    assert http["ok"] and http["base"].endswith("/v1")
    assert not craftlibs_query("ai_http", base="ftp://x")["ok"]
    assert not craftlibs_query("ai_status")["ok"]
    assert not craftlibs_query("ai_bind", role="r")["ok"]
    assert not craftlibs_query("ai_consent", role="r",
                               term="forever")["ok"]


def test_parity_attribution_paged():
    par = craftlibs_query("parity", limit=5, offset=15)
    assert par["ok"] and par["passed"] == par["total"] == 18
    assert par["count"] == 3 and not par["has_more"]
    assert all(c["result"] == "passed" for c in par["cases"])
    att = craftlibs_query("attribution", limit=5)
    assert att["ok"] and att["count"] == 5 and att["has_more"]
    assert att["total"] >= 30
    assert all(e["result"] in ("failed", "skipped")
               for e in att["entries"])
    assert "attribution:" in format_craftlibs_query(att)
    chk = craftlibs_query("i18n_check", limit=5)
    assert chk["ok"] and chk["files"] > 0
    assert chk["issues"] >= 0


def test_endpoint_get_reads_post_only():
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_craftlibs(
        req("GET", {"action": "languages", "limit": "5",
                    "offset": "5"}))
    assert status == 200
    data = json.loads(payload)
    assert data["count"] == 5 and data["total"] >= 40
    status, _, payload = ep.h_devon_craftlibs(
        req("GET", {"action": "i18n_format", "value": "1234.5",
                    "locale": "de"}))
    assert status == 200 and json.loads(payload)["formatted"]
    for action in ("noise", "codec", "pdf_write", "ai_suggest",
                   "ai_bind", "ai_consent"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_craftlibs(req("GET", {"action": action}))
        assert exc.value.status == 400
    status, _, payload = ep.h_devon_craftlibs(
        req("POST", body={"action": "noise",
                          "function": "point_perlin",
                          "args": [[0.5, 0.5, 0.5], 7]}))
    assert status == 200 and json.loads(payload)["ok"]
    status, _, payload = ep.h_devon_craftlibs(
        req("POST", body={"action": "codec",
                          "document": {"title": "x"}}))
    assert status == 200 and json.loads(payload)["round_trip"]
    with pytest.raises(HttpError) as exc:
        ep.h_devon_craftlibs(
            req("POST", body={"action": "noise",
                              "function": "grid_hash2",
                              "args": [1, 2, 3, 4]}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_craftlibs(
            req("GET", {"action": "file_size",
                        "file_size": "-5"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_craftlibs(
            req("POST", body={"action": "codec",
                              "document": [1, 2]}))
    assert exc.value.status == 400
