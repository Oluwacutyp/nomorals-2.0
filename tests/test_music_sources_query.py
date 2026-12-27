"""Wave 302: music_sources parity query."""
import json
import os

import pytest

from nomorals.music_sources.query import (
    format_music_sources_query, music_sources_is_write,
    music_sources_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = music_sources_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 8
    actions = music_sources_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Music sources actions" in \
        format_music_sources_query(actions)
    specialists = music_sources_query("specialists", home=home,
                                      limit=2)
    assert specialists["total"] >= 8 and specialists["has_more"]
    caps = music_sources_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = music_sources_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 3
    assert owner_caps["caps_total"] == 3
    assert owner_caps["items"][0]["zero_means"] == \
        "sized to the work"
    assert music_sources_query("modules", home=home)["total"] >= 8
    assert "Music sources:" in format_music_sources_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert music_sources_is_write("outcome_record")
    assert music_sources_is_write("proof")
    assert not music_sources_is_write("registry")
    assert not music_sources_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = music_sources_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = music_sources_query(
        "mix", home=home, tracks=[{"duration_s": 0}])
    assert not unscoped_compute["ok"]
    store = music_sources_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = music_sources_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_hermetic_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    registry = music_sources_query("registry", home=home, **WHO)
    assert registry["ok"] and registry["registry"]["rows"] >= 10
    assert registry["registry"]["caller_supplied"] is False
    assert registry["registry"]["matched"] == \
        registry["registry"]["rows"]
    caller = music_sources_query(
        "registry", home=home, contains="open",
        sources=[
            {"id": "secret-src", "source_class": "open",
             "licence": "cc", "volatility": "indie",
             "bulk": True, "health_check_hours": 0},
            {"id": "other-src", "source_class": "secret-class",
             "licence": "", "api": True}],
        workers=0, **WHO)
    assert caller["ok"]
    assert caller["registry"]["caller_supplied"] is True
    assert caller["registry"]["matched"] == 1
    assert caller["registry"]["classes"] == {"open": 1,
                                              "other": 1}
    assert caller["registry"]["zero_health_hours_honoured"]
    mix = music_sources_query(
        "mix", home=home, target_minutes=0,
        tracks=[{"title": "secret track", "duration_s": 0,
                 "energy": 0},
                {"title": "two", "duration_s": 180,
                 "energy": 0.9, "bpm": 120},
                {"title": "three", "duration_s": 240,
                 "energy": 0.4}],
        **WHO)
    assert mix["ok"] and mix["mix"]["tracks_in"] == 3
    assert mix["mix"]["zero_duration_honoured"] is True
    assert mix["mix"]["target_minutes"] == 0
    assert mix["mix"]["duration_in_s"] == 420
    radio = music_sources_query(
        "radio", home=home, contains="lagos",
        stations=[
            {"name": "Secret FM", "city": "Lagos",
             "country": "Nigeria", "genres": ["afrobeats"],
             "votes": 0, "health": "up"},
            {"name": "Far FM", "city": "Accra",
             "country": "Ghana", "genres": ["highlife"],
             "votes": 5, "health": "secret-health"}],
        **WHO)
    assert radio["ok"] and radio["radio"]["matched"] == 1
    assert radio["radio"]["zero_votes_honoured"] is True
    assert radio["radio"]["by_health"] == {"up": 1}
    profile = music_sources_query("sizing", home=home,
                                  kind="termux", **WHO)
    assert profile["ok"]
    assert profile["sizing"]["profile_kind"] == "termux"
    assert profile["sizing"]["capabilities"] >= 10
    dumped = json.dumps([registry, caller, mix, radio, profile])
    for secret in ("tenant-secret", "alice-secret", "secret-src",
                   "secret-class", "secret track", "Secret FM",
                   "secret-health", str(tmp_path / "home")):
        assert secret not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = music_sources_query("department", home=home, limit=2,
                               **WHO)
    assert dept["ok"] and dept["total"] >= 8
    assert music_sources_query(
        "health", home=home, **WHO)["health"]["ok"]
    assert music_sources_query("doctor", home=home, **WHO)["ok"]
    qa = music_sources_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    assert qa["items"][0]["check"]
    sizing = music_sources_query("sizing", home=home, workers=0,
                                 **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = music_sources_query("outcome_record", home=home,
                               name="registry", success=False,
                               detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = music_sources_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = music_sources_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = music_sources_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("registry", {"sources": "a,b,c"}),
        ("registry", {"sources": [{"bulk": "false"}]}),
        ("registry", {"sources": [{"health_check_hours": "false"}]}),
        ("registry", {"sources": [{"health_check_hours": True}]}),
        ("registry", {"sources": [{"formats": "mp3"}]}),
        ("registry", {"sources": []}),
        ("registry", {"sources": ["nope-secret"]}),
        ("mix", {"tracks": "a,b"}),
        ("mix", {"tracks": [{"duration_s": "false"}]}),
        ("mix", {"tracks": [{"duration_s": -1}]}),
        ("mix", {"tracks": [{"energy": True}]}),
        ("mix", {"tracks": [{"tags": "focus"}]}),
        ("mix", {}),
        ("mix", {"tracks": [{"duration_s": 10}],
                 "target_minutes": "false"}),
        ("radio", {"stations": [{"genres": "jazz"}]}),
        ("radio", {"stations": [{"votes": "false"}]}),
        ("radio", {"stations": [{"votes": True}]}),
        ("radio", {"stations": [{"votes": 1.5}]}),
        ("radio", {"stations": [{"lat": 999}]}),
        ("profile", {"kind": "bogus-kind"}),
        ("sizing", {"kind": "bogus-kind"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = music_sources_query(action, **{"home": home, **WHO,
                                             **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
        assert "nope-secret" not in json.dumps(out)
    assert not music_sources_query(123, home=home)["ok"]
    assert not music_sources_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.music_sources.department import (
        music_sources_sizing, record_music_sources_outcome,
        run_music_sources_department)
    with pytest.raises(ValueError):
        record_music_sources_outcome("registry", "false")
    with pytest.raises(ValueError):
        record_music_sources_outcome("registry", True,
                                     latency_ms=-1)
    with pytest.raises(ValueError):
        music_sources_sizing(123)
    assert run_music_sources_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all", encoding="utf-8")
    store = music_sources_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = music_sources_query("outcome_record", home=str(home),
                                name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = music_sources_query("store", home=str(link_home),
                                  **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_and_tool(tmp_path, capsys, monkeypatch):
    home = str(tmp_path / "home")
    plain = music_sources_query(
        "command", home=home,
        text="music_sources specialists registry", **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    plain_radio = music_sources_query(
        "command", home=home, text="music sources radio lagos",
        stations=[{"city": "Lagos", "votes": 0}], **WHO)
    assert plain_radio["ok"] and plain_radio["action"] == "radio"
    assert plain_radio["radio"]["matched"] == 1
    dispatched = music_sources_query("dispatch", home=home,
                                     text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.music_sources.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Music sources actions" in capsys.readouterr().out
    assert _main(["registry", "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["registry"]["rows"] >= 10
    assert _main(["mix", "--home", home, "--json-out",
                  "--tracks", '[{"duration_s": 0}]',
                  "--target-minutes", "0"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mix"]["zero_duration_honoured"] is True
    assert _main(["doctor"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    assert _main(["census"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True and "registry" in legacy
    from nomorals.music_sources.department import (
        run_music_sources_department)
    tool_out = run_music_sources_department(
        "radio", stations=[{"city": "Lagos", "votes": 0}],
        home=home)
    assert tool_out["ok"]
    assert tool_out["radio"]["zero_votes_honoured"] is True
    legacy_tool = run_music_sources_department("census")
    assert legacy_tool["ok"] and "result" in legacy_tool
    with pytest.raises(ValueError):
        run_music_sources_department("nope")

    monkeypatch.setenv("NM_HOME", home)
    from types import SimpleNamespace
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/music_sources",
            "devon_music_sources") in EP_ROUTES
    assert ("POST", "/v1/devon/music_sources",
            "devon_music_sources") in EP_ROUTES
    assert "GET /v1/devon/music_sources" in ROUTE_DOCS
    assert "POST /v1/devon/music_sources" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_music_sources(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_music_sources(
            req("GET", query={"action": "radio"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_music_sources(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_music_sources(
            req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_music_sources(req(
        "POST", body={"action": "radio",
                      "stations": [{"city": "Lagos", "votes": 0}],
                      **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["radio"]["zero_votes_honoured"] is True
    assert "tenant-secret" not in raw.decode()
