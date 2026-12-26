"""Wave 300: media_edit parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.media_edit.query import (
    format_media_edit_query, media_edit_is_write, media_edit_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = media_edit_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 10
    actions = media_edit_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Media Edit actions" in format_media_edit_query(actions)
    specialists = media_edit_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 10 and specialists["has_more"]
    caps = media_edit_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 10
    owner_caps = media_edit_query("caps", home=home, limit=2)
    assert owner_caps["total"] == 9
    assert owner_caps["caps_total"] == 9
    assert owner_caps["items"][0]["zero_means"] == "unlimited"
    assert media_edit_query("modules", home=home)["total"] >= 10
    assert "Media Edit:" in format_media_edit_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert media_edit_is_write("outcome_record")
    assert media_edit_is_write("proof")
    assert not media_edit_is_write("ops")
    assert not media_edit_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = media_edit_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    unscoped_compute = media_edit_query(
        "ops", home=home, ops=[{"op": "blur", "radius": 0}])
    assert not unscoped_compute["ok"]
    store = media_edit_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = media_edit_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_compute_hermetic_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    ops = media_edit_query(
        "ops", home=home,
        ops=[{"op": "blur", "radius": 0},
             {"op": "resize", "width": 100, "height": 50}],
        workers=0, **WHO)
    assert ops["ok"] and ops["ops"]["ops"] == 2
    assert ops["ops"]["op_names"] == ["blur", "resize"]
    assert ops["ops"]["zero_param_honoured"] is True
    intent = media_edit_query("intent", home=home,
                              text="rotate 90", **WHO)
    assert intent["ok"] and intent["intent"]["kind"] == "image"
    assert intent["intent"]["op_names"] == ["rotate"]
    backends = media_edit_query("backends", home=home, **WHO)
    assert backends["ok"] and "missing" in backends["backends"]
    dumped = json.dumps([ops, intent, backends])
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = media_edit_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 10
    assert media_edit_query("health", home=home,
                            **WHO)["health"]["ok"]
    assert media_edit_query("doctor", home=home, **WHO)["ok"]
    qa = media_edit_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = media_edit_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = media_edit_query("outcome_record", home=home, name="ops",
                            success=False, detail="boom",
                            latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = media_edit_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = media_edit_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = media_edit_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("ops", {"ops": "blur,resize"}),
        ("ops", {"ops": [{"op": "blur", "radius": "false"}]}),
        ("ops", {"ops": [{"op": "blur", "radius": True}]}),
        ("ops", {"ops": [{"op": "nope-secret"}]}),
        ("ops", {"ops": []}),
        ("ops", {"ops": ["blur"]}),
        ("intent", {"text": "rotate 90", "kind": "bogus-kind"}),
        ("intent", {"kind": "image"}),
        ("intent", {"text": "zzqqxxyy nonsense phrase"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = media_edit_query(action, **{"home": home, **WHO,
                                          **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
        assert "nope-secret" not in json.dumps(out)
    assert not media_edit_query(123, home=home)["ok"]
    assert not media_edit_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.media_edit.department import (
        media_edit_sizing, record_media_edit_outcome,
        run_media_edit_department)
    from nomorals.media_edit.images import (
        MediaEditError, validate_ops)
    with pytest.raises(ValueError):
        record_media_edit_outcome("ops", "false")
    with pytest.raises(ValueError):
        record_media_edit_outcome("ops", True, latency_ms=-1)
    with pytest.raises(ValueError):
        media_edit_sizing(123)
    assert run_media_edit_department(123)["ok"] is False
    with pytest.raises(MediaEditError):
        validate_ops([{"op": "blur", "radius": True}])
    with pytest.raises(MediaEditError):
        validate_ops([{"op": "resize", "width": "false",
                       "height": 10}])


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all", encoding="utf-8")
    store = media_edit_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = media_edit_query("outcome_record", home=str(home),
                             name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = media_edit_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                              monkeypatch,
                                              capsys):
    home = str(tmp_path / "home")
    plain = media_edit_query("command", home=home,
                             text="media_edit specialists images",
                             **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = media_edit_query("dispatch", home=home,
                                  text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.media_edit.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Media Edit actions" in capsys.readouterr().out
    assert _main(["intent", "--text", "rotate 90",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["intent"]["op_names"] == ["rotate"]
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.media_edit.department import (
        run_media_edit_department)
    tool_out = run_media_edit_department(
        "ops", ops=[{"op": "blur", "radius": 0}], home=home)
    assert tool_out["ok"]
    assert tool_out["ops"]["zero_param_honoured"] is True
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/media_edit",
            "devon_media_edit") in EP_ROUTES
    assert ("POST", "/v1/devon/media_edit",
            "devon_media_edit") in EP_ROUTES
    assert "GET /v1/devon/media_edit" in ROUTE_DOCS
    assert "POST /v1/devon/media_edit" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_media_edit(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_media_edit(req("GET", query={"action": "ops"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_media_edit(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_media_edit(
            req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_media_edit(req(
        "POST", body={"action": "ops",
                      "ops": [{"op": "blur", "radius": 0}], **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["ops"]["zero_param_honoured"] is True
    assert "tenant-secret" not in raw.decode()
