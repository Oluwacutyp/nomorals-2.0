"""Gate tests for the Devon endpoint surface (capable* proof rows).

Fixture/stubbed upstreams only — no network. These pin the honesty
contracts the capable* run found broken: currency provenance fields,
weather units/timezone, and sibling handlers answering client errors
as 400 (not 502) and not-found as 404 (not 200).
"""

from __future__ import annotations

import json
import sys
import types
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError


def _service() -> DevonEndpoints:
    # Handlers under test need no jobs/executor; skip __init__ wiring.
    return object.__new__(DevonEndpoints)


def _request(query=None, body=None):
    return SimpleNamespace(query=query or {}, json=lambda: body or {})


def _payload(result):
    status, _ctype, raw = result
    return status, json.loads(raw)


def _stub_module(monkeypatch, name, **attrs):
    # Stub parent packages too so `from a.b import c` resolves here.
    parts = name.split(".")
    for i in range(1, len(parts)):
        parent = ".".join(parts[:i])
        if parent not in sys.modules:
            monkeypatch.setitem(sys.modules, parent,
                                types.ModuleType(parent))
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    # `from pkg import sub` reads the attribute off the real package
    # when it was already imported (registry measurement does), so
    # point that at the stub too; monkeypatch restores it after.
    if len(parts) > 1 and ".".join(parts[:-1]) in sys.modules:
        monkeypatch.setattr(sys.modules[".".join(parts[:-1])],
                            parts[-1], module, raising=False)
    return module


def test_currency_provenance_names_provider_and_date(monkeypatch):
    _stub_module(
        monkeypatch, "nomorals.integrations.naija_shopping",
        get_fx_rate_info=lambda base, quote: {
            "rate": 1400.0, "approximate": False, "source": "live",
            "rate_date": "25 Dec 2026"})
    status, data = _payload(_service().h_devon_currency(
        _request(body={"amount": 2, "from": "USD", "to": "NGN"})))
    assert status == 200
    assert data["converted"] == 2800.0
    assert data["source"] == "open.er-api"
    assert data["asof"] == "25 Dec 2026"
    assert data["approximate"] is False


def test_currency_fallback_labelled_approximate(monkeypatch):
    _stub_module(
        monkeypatch, "nomorals.integrations.naija_shopping",
        get_fx_rate_info=lambda base, quote: {
            "rate": 1550.0, "approximate": True, "source": "fallback",
            "rate_date": ""})
    _status, data = _payload(_service().h_devon_currency(
        _request(body={"amount": 1})))
    assert data["approximate"] is True
    assert "fallback" in data["source"]


def test_currency_no_rate_is_502_not_500(monkeypatch):
    def boom(base, quote):
        raise ValueError("No FX rate available")
    _stub_module(monkeypatch, "nomorals.integrations.naija_shopping",
                 get_fx_rate_info=boom)
    with pytest.raises(HttpError) as caught:
        _service().h_devon_currency(_request(body={"amount": 1}))
    assert caught.value.status == 502


def test_currency_bad_amount_named_400():
    for bad in ("lots", True, -5, float("inf")):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_currency(_request(body={"amount": bad}))
        assert caught.value.status == 400


def _stub_weather(monkeypatch, seen):
    loc = SimpleNamespace(name="Lagos", country="Nigeria",
                          latitude=6.45, longitude=3.39,
                          timezone="Africa/Lagos")

    def fetch_forecast(lat, lon, days=3, units="imperial"):
        seen.update(days=days, units=units)
        return {"timezone": "Africa/Lagos", "source": "open-meteo",
                "current": {"temp": 31.0}, "daily": []}
    _stub_module(monkeypatch, "nomorals.agents.weather",
                 geocode=lambda place: loc,
                 fetch_forecast=fetch_forecast)


def test_weather_defaults_metric_and_carries_timezone(monkeypatch):
    seen = {}
    _stub_weather(monkeypatch, seen)
    status, data = _payload(_service().h_devon_weather(
        _request(query={"place": "Lagos"})))
    assert status == 200
    assert seen == {"days": 3, "units": "metric"}
    assert data["units"] == "metric"
    assert data["place"]["timezone"] == "Africa/Lagos"


def test_weather_imperial_opt_in_and_bad_params_400(monkeypatch):
    seen = {}
    _stub_weather(monkeypatch, seen)
    _service().h_devon_weather(
        _request(query={"place": "Lagos", "units": "imperial", "days": "5"}))
    assert seen == {"days": 5, "units": "imperial"}
    for query in ({"place": "Lagos", "units": "kelvin"},
                  {"place": "Lagos", "days": "many"}):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_weather(_request(query=query))
        assert caught.value.status == 400


def test_wikipedia_lang_cannot_escape_host():
    with pytest.raises(HttpError) as caught:
        _service().h_devon_wikipedia(
            _request(query={"q": "Lagos", "lang": "evil.example/x"}))
    assert caught.value.status == 400


def test_lyrics_not_found_is_404_not_200(monkeypatch):
    _stub_module(monkeypatch, "nomorals.media.lyrics",
                 lyrics_query=lambda *a, **k: {
                     "ok": False, "error_kind": "not_found",
                     "error": "no lyrics found"})
    with pytest.raises(HttpError) as caught:
        _service().h_devon_lyrics(_request(query={"title": "Nope"}))
    assert caught.value.status == 404


def test_jobs_bad_limit_named_400():
    service = _service()
    service.jobs = SimpleNamespace(list=lambda kind, limit: [])
    with pytest.raises(HttpError) as caught:
        service.h_jobs_list(_request(query={"limit": "many"}))
    assert caught.value.status == 400


def test_utilities_extra_declares_qr_and_tts():
    # edge-tts/qrcode were declared only inside the heavy voice/chat
    # extras; the endpoint utilities need their own lean extra so a
    # fresh box provisions QR + TTS without telethon/whisper.
    import tomllib
    from pathlib import Path
    data = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    extras = data["project"]["optional-dependencies"]
    utilities = " ".join(extras["utilities"])
    for dep in ("qrcode[pil]", "edge-tts", "pytesseract", "pyzbar"):
        assert dep in utilities
    assert "utilities" in " ".join(extras["all"])


def test_wikipedia_real_editions_accepted(monkeypatch):
    import nomorals.api.devon_endpoints as endpoints
    seen = []

    def fake_get(url):
        seen.append(url)
        return {"query": {"search": []}}
    monkeypatch.setattr(endpoints, "_http_get_json", fake_get)
    for lang in ("simple", "zh-min-nan", "es-419", "be-tarask"):
        status, _data = _payload(_service().h_devon_wikipedia(
            _request(query={"q": "Lagos", "lang": lang})))
        assert status == 200
        assert seen[-1].startswith(f"https://{lang}.wikipedia.org/")
    for lang in ("en.evil", "-en", "en-", "e", "en--x"):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_wikipedia(
                _request(query={"q": "Lagos", "lang": lang}))
        assert caught.value.status == 400


def test_currency_insane_rate_and_unknown_provenance_502(monkeypatch):
    for info in ({"rate": -1.0, "source": "live"},
                 {"rate": float("nan"), "source": "live"},
                 {"rate": float("inf"), "source": "live"},
                 {"rate": True, "source": "live"},
                 {"rate": 1.0, "source": "somewhere-else"},
                 {"rate": 1.0}):
        _stub_module(monkeypatch, "nomorals.integrations.naija_shopping",
                     get_fx_rate_info=lambda b, q, i=info: i)
        with pytest.raises(HttpError) as caught:
            _service().h_devon_currency(_request(body={"amount": 1}))
        assert caught.value.status == 502


def test_currency_approximate_not_bool_coerced_and_code_validated(monkeypatch):
    _stub_module(monkeypatch, "nomorals.integrations.naija_shopping",
                 get_fx_rate_info=lambda b, q: {
                     "rate": 1.0, "source": "live",
                     "approximate": "false", "rate_date": "25 Dec 2026"})
    _status, data = _payload(_service().h_devon_currency(
        _request(body={"amount": 1})))
    assert data["approximate"] is False
    for body in ({"from": "US"}, {"to": "NGN1"}, {"from": "u$d"}):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_currency(_request(body=body))
        assert caught.value.status == 400


def test_weather_days_range_and_empty_forecast(monkeypatch):
    seen = {}
    _stub_weather(monkeypatch, seen)
    for days in ("0", "-1", "8", "999"):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_weather(
                _request(query={"place": "Lagos", "days": days}))
        assert caught.value.status == 400
    loc = SimpleNamespace(name="Lagos", country="Nigeria",
                          latitude=6.45, longitude=3.39, timezone="")
    _stub_module(monkeypatch, "nomorals.agents.weather",
                 geocode=lambda place: loc,
                 fetch_forecast=lambda *a, **k: {})
    with pytest.raises(HttpError) as caught:
        _service().h_devon_weather(_request(query={"place": "Lagos"}))
    assert caught.value.status == 502


def test_lyrics_dict_not_found_is_404(monkeypatch):
    _stub_module(monkeypatch, "nomorals.media.lyrics",
                 lyrics_query=lambda *a, **k: {
                     "ok": False, "error_kind": "not_found",
                     "error": "no lyrics found"})
    with pytest.raises(HttpError) as caught:
        _service().h_devon_lyrics(_request(query={"title": "Nope"}))
    assert caught.value.status == 404


def test_jobs_limit_bounds_named_400():
    service = _service()
    service.jobs = SimpleNamespace(list=lambda kind, limit: [])
    for limit in ("0", "-5", "501", "999999"):
        with pytest.raises(HttpError) as caught:
            service.h_jobs_list(_request(query={"limit": limit}))
        assert caught.value.status == 400


def _world_request(method="GET", query=None, body=None):
    return SimpleNamespace(
        handler=SimpleNamespace(command=method),
        query=query or {}, json=lambda: body or {})


def test_world_render_get_scene_refused_post_only():
    with pytest.raises(HttpError) as caught:
        _service().h_devon_world_render(_world_request(
            query={"action": "render", "scene": "{}"}))
    assert caught.value.status == 400
    assert "POST-only" in caught.value.message


def test_world_render_float_and_bool_integers_refuse():
    for body in ({"action": "render", "preset": "rain",
                  "steps": 1.9},
                 {"action": "render", "preset": "rain",
                  "seed": True},
                 {"action": "render", "preset": "rain",
                  "bogus": 1}):
        with pytest.raises(HttpError) as caught:
            _service().h_devon_world_render(
                _world_request(method="POST", body=body))
        assert caught.value.status == 400


def test_world_render_get_preset_renders():
    status, _ctype, raw = _service().h_devon_world_render(
        _world_request(query={"action": "render",
                              "preset": "skyline", "seed": "3",
                              "steps": "0", "format": "ascii"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["receipt"]["proof"] == \
        "local-deterministic-simulation"
