"""Wave 205: soundscape parity composition."""
from __future__ import annotations

import json
import math
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.audio.soundscapes.engine import render_tone
from nomorals.audio.soundscapes.generators import (
    GENERATORS,
    PRESETS,
    parse_soundscape_query,
    resolve_generator,
)
from nomorals.audio.soundscapes.render import render_soundscape
from nomorals.audio.soundscapes.store import SoundscapeStoreError, open_store
from nomorals.tools.soundscape import (
    SOUNDSCAPE_QUERY_ACTIONS,
    format_soundscape_query,
    register,
    soundscape_is_write,
    soundscape_query,
)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_home_bands_sliders_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = soundscape_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(SOUNDSCAPE_QUERY_ACTIONS) == 18
    assert out["has_more"]
    assert out["post_only"] == ["parse", "render", "save", "tune",
                                "calibrate", "tone", "delete"]
    page2 = soundscape_query("actions", context=ctx, limit=5,
                             offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    gens = soundscape_query("generators", context=ctx, query="rain")
    assert 1 <= gens["total"] < len(GENERATORS)
    rain = [r for r in gens["generators"] if r["id"] == "rain"][0]
    assert "thunder" in rain["sliders"]
    all_gens = soundscape_query("generators", context=ctx, limit=100)
    assert all_gens["total"] == len(GENERATORS) == 13
    presets = soundscape_query("presets", context=ctx, query="sleep")
    assert {r["name"] for r in presets["presets"]} == {
        "sleep", "deep sleep"}
    sliders = soundscape_query("sliders", context=ctx,
                               generator="rain", limit=3, offset=3)
    assert sliders["count"] == 3 and sliders["total"] == 7
    assert sliders["sliders"][0]["label"] == "wind"
    bands = soundscape_query("bands", context=ctx, limit=4)
    assert bands["count"] == 4 and bands["total"] == 10
    assert bands["bands"][0] == {"freq": 31.5, "label": "31.5 Hz"}
    home = soundscape_query("home", context=ctx)
    assert home["ok"] and home["home"] == str(tmp_path)
    assert home["store"].endswith("data/soundscapes.json")
    status = soundscape_query("status", context=ctx)
    assert status["ok"] and status["mixes"] == 0
    assert status["generators"] == 13
    assert status["presets"] == len(PRESETS)
    parsed = soundscape_query(
        "parse", context=ctx,
        query="rain sounds, more thunder, less birds")
    assert parsed["ok"] and parsed["parsed"]["generator"] == "rain"
    assert parsed["parsed"]["adjust"] == {"thunder": 3.0,
                                          "birds": -3.0}
    assert not (tmp_path / "data").exists()  # reads create nothing


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="generators", limit=True),
        dict(action="generators", limit=1.5),
        dict(action="generators", limit=0),
        dict(action="generators", offset=-1),
        dict(action="generators", offset="1"),
        dict(action="status", query=42),
        dict(action="status", sliders={"rain": 1}),
        dict(action="render"),
        dict(action="render", query="rain", duration_s=0),
        dict(action="render", query="rain", duration_s=-1),
        dict(action="render", query="rain", duration_s="abc"),
        dict(action="render", query="rain", duration_s=True),
        dict(action="render", query="rain",
             duration_s=float("nan")),
        dict(action="render", query="rain", timer_min=0),
        dict(action="render", query="rain", animate="yes"),
        dict(action="render", query="rain", sliders="thunder"),
        dict(action="render", query="rain",
             sliders={"thunder": "loud"}),
        dict(action="save", name="x"),
        dict(action="save", generator="rain"),
        dict(action="save", name="x", generator="hurricane"),
        dict(action="save", name="x", generator="rain",
             sliders={"bogus": 1}),
        dict(action="save", name=42, generator="rain"),
        dict(action="tune", name="rain", band="thunder"),
        dict(action="tune", name="rain", db=3),
        dict(action="tune", band="thunder", db=3),
        dict(action="calibrate", band=1000),
        dict(action="calibrate", band=123, db=3),
        dict(action="calibrate", band="loud", db=3),
        dict(action="calibrate", band=1000, db=float("inf")),
        dict(action="tone"),
        dict(action="tone", freq=0),
        dict(action="tone", freq=float("nan")),
        dict(action="tone", freq=99999),
        dict(action="mix"),
        dict(action="delete"),
        dict(action="sliders"),
        dict(action="sliders", generator="hurricane"),
    ]
    for kwargs in bad:
        out = soundscape_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    for kwargs in (dict(action="mix", name="nope"),
                   dict(action="delete", name="nope"),
                   dict(action="latest"),
                   dict(action="render", query="hurricane"),
                   dict(action="parse", query="hurricane"),
                   dict(action="tune", name="hurricane",
                        band="thunder", db=3)):
        out = soundscape_query(context=ctx, **kwargs)
        assert out["error_kind"] == "not_found", kwargs
        assert "hurricane" not in out["error"]  # input never echoed
    assert not (tmp_path / "data").exists()


def test_save_mix_tune_calibrate_render_latest_delete_flow(tmp_path):
    ctx = _ctx(tmp_path)
    saved = soundscape_query(
        "save", context=ctx, name="Stormy", generator="rain",
        sliders={"thunder": 6}, animate="false", duration_s=30)
    assert saved["ok"] and saved["written"]
    assert saved["mix"]["sliders"]["thunder"] == 6.0
    assert saved["mix"]["animate"] is False  # "false" is not truthy
    mixes = soundscape_query("mixes", context=ctx)
    assert mixes["total"] == 1
    assert mixes["mixes"][0]["name"] == "Stormy"
    shown = soundscape_query("mix", context=ctx, name="stormy")
    assert shown["ok"] and shown["mix"]["generator"] == "rain"
    tuned = soundscape_query("tune", context=ctx, name="Stormy",
                             band="thunder", db=3)
    assert tuned["ok"] and tuned["db"] == 9.0
    bad_tune = soundscape_query("tune", context=ctx, name="Stormy",
                                band="1000 Hz", db=3)
    assert bad_tune["error_kind"] == "bad_input"  # not a rain slider
    cal = soundscape_query("calibrate", context=ctx, band=1000, db=6)
    assert cal["ok"] and cal["band"] == 1000.0
    hearing = soundscape_query("hearing", context=ctx, limit=100)
    row = [r for r in hearing["hearing"] if r["freq"] == 1000.0][0]
    assert row["gain_db"] == 6.0 and row["calibrated"]
    # A saved mix renders with explicit overrides applied.
    rendered = soundscape_query("render", context=ctx, query="Stormy",
                                duration_s=0.2)
    assert rendered["ok"] and rendered["generator"] == "rain"
    assert rendered["duration_s"] == 0.2
    assert rendered["sliders"]["thunder"] == 9.0
    assert rendered["hearing_applied"]
    assert os.path.exists(rendered["path"])
    assert len(rendered["render_hash"]) == 64
    latest = soundscape_query("latest", context=ctx)
    assert latest["ok"]
    assert latest["latest"]["generator"] == "rain"
    tone = soundscape_query("tone", context=ctx, freq=1000)
    assert tone["ok"] and os.path.exists(tone["path"])
    deleted = soundscape_query("delete", context=ctx, name="Stormy")
    assert deleted["ok"] and deleted["deleted"]
    assert soundscape_query("mixes", context=ctx)["total"] == 0
    assert soundscape_query(
        "mix", context=ctx, name="Stormy")["error_kind"] == "not_found"


def test_preset_exact_and_natural_words_render(tmp_path):
    ctx = _ctx(tmp_path)
    # An exact preset renders the preset (pink, animated, its
    # sliders), not the bare generator — duration overridden here
    # only to keep the test fast.
    out = soundscape_query("render", context=ctx, query="sleep",
                           duration_s=0.2)
    assert out["ok"] and out["generator"] == "pink"
    assert out["animate"] is True
    assert out["sliders"]["16000 Hz"] == -12.0
    natural = soundscape_query(
        "render", context=ctx,
        query="rain sounds, more thunder", duration_s=0.2,
        animate="false")
    assert natural["ok"] and natural["generator"] == "rain"
    assert natural["animate"] is False
    assert natural["sliders"]["thunder"] == 0.0  # -3 default + 3
    tuned = soundscape_query("tune", context=ctx, name="sleep",
                             band="1000 Hz", db=3, duration_s=0.2)
    assert tuned["ok"] and tuned["generator"] == "pink"
    assert tuned["sliders"]["1000 Hz"] == 3.0


def test_corrupt_store_preserved_and_symlink_refused(tmp_path):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store_file = data / "soundscapes.json"
    store_file.write_text("{not json", encoding="utf-8")
    # Catalogue reads touch nothing and still answer.
    assert soundscape_query("generators", context=ctx)["ok"]
    # Validation still runs before the corrupt store is touched.
    bad = soundscape_query("render", context=ctx, query="rain",
                           duration_s=0)
    assert bad["error_kind"] == "bad_input"
    for kwargs in (dict(action="status"), dict(action="mixes"),
                   dict(action="save", name="x", generator="rain"),
                   dict(action="render", query="rain",
                        duration_s=0.2)):
        out = soundscape_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "unavailable", kwargs
    # The corrupt file is byte-for-byte preserved, never emptied.
    assert store_file.read_text(encoding="utf-8") == "{not json"
    with pytest.raises(SoundscapeStoreError):
        open_store(tmp_path)
    # Wrong-typed store content refuses the same way.
    store_file.write_text(json.dumps({"mixes": []}),
                          encoding="utf-8")
    out = soundscape_query("mixes", context=ctx)
    assert out["error_kind"] == "unavailable"
    assert json.loads(store_file.read_text()) == {"mixes": []}
    # A damaged mix (sliders no longer match) is refused by name.
    store_file.write_text(json.dumps({"mixes": {"old": {
        "name": "Old", "generator": "rain", "sliders": [0.0],
        "animate": False, "duration_s": 60.0}},
        "hearing": {}, "last_render": None}), encoding="utf-8")
    shown = soundscape_query("mix", context=ctx, name="Old")
    assert shown["error_kind"] == "refused"
    listing = soundscape_query("mixes", context=ctx)
    assert listing["mixes"][0]["damaged"]
    # A symlinked store is refused, never written through.
    store_file.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}", encoding="utf-8")
    store_file.symlink_to(target)
    out = soundscape_query("save", context=ctx, name="x",
                           generator="rain")
    assert out["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"


def test_organ_garbage_types_root_fixed(tmp_path):
    home = str(tmp_path)
    store = open_store(home)
    with pytest.raises(ValueError):
        store.save_mix("x", "rain", "123")  # no char-split sliders
    with pytest.raises(ValueError):
        store.save_mix("x", "rain", (0.0,) * 7, animate="false")
    with pytest.raises(ValueError):
        store.save_mix("x", "rain", (0.0,) * 7, duration_s=0)
    with pytest.raises(ValueError):
        store.save_mix(42, "rain", (0.0,) * 7)
    with pytest.raises(ValueError):
        store.set_hearing_band(1000.0, float("nan"))
    with pytest.raises(ValueError):
        resolve_generator(42)
    with pytest.raises(ValueError):
        parse_soundscape_query(42)
    with pytest.raises(ValueError):
        render_soundscape(home, "rain", duration_s=float("nan"))
    with pytest.raises(ValueError):
        render_soundscape(home, "rain", duration_s=0.2,
                          animate="false")
    with pytest.raises(ValueError):
        render_soundscape(home, 42, duration_s=0.2)
    # Unknown slider/adjust labels refuse instead of silently
    # doing nothing while reporting success.
    out = render_soundscape(home, "rain", duration_s=0.2,
                            adjust={"bogus": 3.0})
    assert out["ok"] is False and "bogus" not in out["error"]
    out = render_soundscape(home, "rain", duration_s=0.2,
                            sliders={"1000 Hz": 3.0})
    assert out["ok"] is False
    with pytest.raises(ValueError):
        render_tone(float("nan"))
    with pytest.raises(ValueError):
        render_tone("1000")
    # NM_HOME is honoured and ~ is expanded by the query surface.
    out = soundscape_query("home", home="~/soundscape-home-check")
    assert out["home"] == os.path.expanduser(
        "~/soundscape-home-check")
    assert "~" not in out["home"]


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_soundscape(req(
        body={"action": "save", "name": "Stormy",
              "generator": "rain", "sliders": {"thunder": 6}},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"] and payload["written"]
    assert (tmp_path / "data" / "soundscapes.json").exists()
    status, _ctype, raw = svc.h_devon_soundscape(req(
        {"action": "generators", "limit": "2", "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    status, _ctype, raw = svc.h_devon_soundscape(req(
        body={"action": "render", "query": "Stormy",
              "duration_s": 0.2}, command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["generator"] == "rain"
    for query, body, command, code in (
            ({"action": "render", "query": "rain"}, None, "GET", 400),
            ({"action": "save", "name": "x", "generator": "rain"},
             None, "GET", 400),
            ({"action": "delete", "name": "Stormy"}, None, "GET", 400),
            ({"action": "generators", "sliders": "{}"}, None,
             "GET", 400),
            (None, {"action": "mix", "name": "nope"}, "POST", 404),
            (None, {"action": "render", "query": "hurricane"},
             "POST", 404),
            (None, {"action": "generators", "limit": True},
             "POST", 400),
            (None, {"action": "generators", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "calibrate", "band": 123, "db": 3},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_soundscape(req(query, body=body,
                                       command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/soundscape",
            "devon_soundscape") in ROUTES
    assert ("POST", "/v1/devon/soundscape",
            "devon_soundscape") in ROUTES
    assert "GET /v1/devon/soundscape" in ROUTE_DOCS
    assert "POST /v1/devon/soundscape" in ROUTE_DOCS
    assert soundscape_is_write("render")
    assert soundscape_is_write("delete")
    assert not soundscape_is_write("generators")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path / "brain")

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    listing = tools["soundscape"](action="list")
    assert listing["ok"]
    assert {g["id"] for g in listing["generators"]} == set(GENERATORS)
    assert listing["presets"] == sorted(PRESETS)
    saved = tools["soundscape"](action="save", name="Focus Rain",
                                generator="rain",
                                sliders={"thunder": 3})
    assert saved["ok"] and saved["generator"] == "rain"
    mixes = tools["soundscape"](action="mixes")
    assert mixes["mixes"] == ["Focus Rain"]
    rendered = tools["soundscape"](action="render",
                                  query="Focus Rain",
                                  duration_s=0.2)
    assert rendered["ok"] and rendered["generator"] == "rain"
    assert rendered["sliders"]["thunder"] == 3.0
    unknown = tools["soundscape"](action="render", query="hurricane")
    assert unknown["ok"] is False
    with pytest.raises(ValueError):
        tools["soundscape"](action="save", name="x")
    with pytest.raises(ValueError):
        tools["soundscape"](action="frobnicate", query="rain")
    assert format_soundscape_query(
        {"ok": False, "error": "nope"}) == "Soundscape: nope"
    assert math.isfinite(rendered["rms"])
