"""Wave 301: stream parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.stream.query import (
    format_stream_query, stream_is_write, stream_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = stream_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 8
    actions = stream_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Stream actions" in format_stream_query(actions)
    specialists = stream_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 8 and specialists["has_more"]
    caps = stream_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = stream_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 5
    assert owner_caps["caps_total"] == 5
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    assert stream_query("modules", home=home)["total"] >= 8
    assert "Stream:" in format_stream_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert stream_is_write("outcome_record")
    assert stream_is_write("proof")
    assert not stream_is_write("events")
    assert not stream_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = stream_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = stream_query(
        "events", home=home, events=[{"topic": "t", "n": 0}])
    assert not unscoped_compute["ok"]
    store = stream_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = stream_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_hermetic_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    events = stream_query(
        "events", home=home,
        events=[{"topic": "secret-topic", "n": 0},
                {"topic": "secret-topic", "n": 1},
                {"topic": "other", "n": 2}],
        workers=0, **WHO)
    assert events["ok"] and events["events"]["delivered"] == 3
    assert events["events"]["ordered"] is True
    assert events["events"]["topics"] == 2
    assert events["events"]["zero_value_honoured"] is True
    frame = stream_query("frame", home=home,
                         text="hello secret\nworld",
                         kind="timeline", **WHO)
    assert frame["ok"] and frame["frame"]["data_lines"] == 2
    assert frame["frame"]["bytes"] > 0
    profile = stream_query("profile", home=home, kind="termux",
                           **WHO)
    assert profile["ok"]
    assert profile["profile"]["profile_kind"] == "termux"
    assert profile["profile"]["capabilities"] >= 10
    dumped = json.dumps([events, frame, profile])
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert "secret-topic" not in dumped
    assert "hello secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = stream_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 8
    assert stream_query("health", home=home, **WHO)["health"]["ok"]
    assert stream_query("doctor", home=home, **WHO)["ok"]
    qa = stream_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = stream_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = stream_query("outcome_record", home=home, name="events",
                        success=False, detail="boom",
                        latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = stream_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = stream_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = stream_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("events", {"events": "a,b,c"}),
        ("events", {"events": [{"topic": "t", "n": "false"}]}),
        ("events", {"events": [{"topic": "t", "n": True}]}),
        ("events", {"events": [{"topic": 123, "n": 1}]}),
        ("events", {"events": []}),
        ("events", {"events": ["nope-secret"]}),
        ("profile", {"kind": "bogus-kind"}),
        ("sizing", {"kind": "bogus-kind"}),
        ("frame", {"kind": "bad kind", "text": "x"}),
        ("frame", {}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = stream_query(action, **{"home": home, **WHO,
                                      **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
        assert "nope-secret" not in json.dumps(out)
    assert not stream_query(123, home=home)["ok"]
    assert not stream_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.stream.department import (
        record_stream_outcome, run_stream_department,
        stream_sizing)
    with pytest.raises(ValueError):
        record_stream_outcome("events", "false")
    with pytest.raises(ValueError):
        record_stream_outcome("events", True, latency_ms=-1)
    with pytest.raises(ValueError):
        stream_sizing(123)
    assert run_stream_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all", encoding="utf-8")
    store = stream_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = stream_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = stream_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = stream_query("command", home=home,
                         text="stream specialists hub", **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = stream_query("dispatch", home=home,
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.stream.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Stream actions" in capsys.readouterr().out
    assert _main(["frame", "--text", "hello", "--home", home,
                  "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["frame"]["data_lines"] == 1
    assert _main(["doctor"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.stream.department import run_stream_department
    tool_out = run_stream_department(
        "events", events=[{"topic": "t", "n": 0}], home=home)
    assert tool_out["ok"]
    assert tool_out["events"]["zero_value_honoured"] is True
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/stream", "devon_stream") in EP_ROUTES
    assert ("POST", "/v1/devon/stream", "devon_stream") in EP_ROUTES
    assert "GET /v1/devon/stream" in ROUTE_DOCS
    assert "POST /v1/devon/stream" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_stream(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_stream(req("GET", query={"action": "events"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_stream(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_stream(
            req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_stream(req(
        "POST", body={"action": "events",
                      "events": [{"topic": "t", "n": 0}], **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["events"]["zero_value_honoured"] is True
    assert "tenant-secret" not in raw.decode()
