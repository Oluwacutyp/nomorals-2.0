"""Wave 285: legacy parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.legacy.query import format_legacy_query
from nomorals.legacy.query import legacy_is_write, legacy_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
WILL = {"owner_name": "Owner Secret",
        "executor": {"name": "Exec Secret",
                     "contact": "@exec-secret",
                     "backup_name": "Backup Secret"},
        "beneficiaries": [{"name": "Ada Secret",
                           "relationship": "kin",
                           "share_note": "half"}],
        "digital_assets": [{"label": "vault-secret",
                            "kind": "account",
                            "location_hint": "hint-secret",
                            "instruction": "transfer-secret"}],
        "instructions": ["instruction-secret"],
        "witnesses": ["Witness Secret"],
        "created": "2026-01-02", "id": "will-secret-id",
        "sealed_blob": "blob-secret",
        "plaintext_hash": "hash-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def _seed_will(home):
    data = home / "data"
    data.mkdir(parents=True)
    (data / "legacy.json").write_text(json.dumps(
        {"will": WILL,
         "watch": {"enabled": True, "days": 30,
                   "last_checkin": "2026-01-01"}}),
        encoding="utf-8")


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = legacy_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 5
    actions = legacy_query("actions", home=home, limit=2)
    assert actions["total"] == 23 and len(actions["items"]) == 2
    assert "Legacy actions" in format_legacy_query(actions)
    specialists = legacy_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 5 and specialists["has_more"]
    caps = legacy_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 5
    assert "Legacy:" in format_legacy_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert legacy_is_write("outcome_record")
    assert legacy_is_write("proof")
    assert not legacy_is_write("will_summary")
    assert not legacy_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = legacy_query("will_summary", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = legacy_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    summary = legacy_query("will_summary", home=home, **WHO)
    assert summary["ok"] and summary["will"] == {"present": False}
    watch = legacy_query("watch_status", home=home, **WHO)
    assert watch["ok"] and watch["watch"]["armed"] is False
    metrics = legacy_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_will_summary_counts_only_never_content(tmp_path):
    home = tmp_path / "home"
    _seed_will(home)
    out = legacy_query("will_summary", home=str(home), **WHO)
    assert out["ok"] and out["will"]["present"] is True
    assert out["will"]["beneficiaries"] == 1
    assert out["will"]["digital_assets"] == 1
    assert out["will"]["has_sealed_content"] is True
    dumped = json.dumps(out)
    for secret in ("Owner Secret", "Exec Secret", "Ada Secret",
                   "vault-secret", "instruction-secret",
                   "blob-secret", "hash-secret", "will-secret-id",
                   "tenant-secret", "alice-secret", str(home)):
        assert secret not in dumped
    watch = legacy_query("watch_status", home=str(home),
                         today="2026-02-15", **WHO)
    assert watch["watch"]["silent_days"] == 45
    assert watch["watch"]["overdue"] is True


def test_will_validate_and_watch_check(tmp_path):
    home = str(tmp_path / "home")
    out = legacy_query("will_validate", home=home, will=WILL, **WHO)
    assert out["ok"] and out["will"]["witnesses"] == 1
    assert "blob-secret" not in json.dumps(out)
    plain = legacy_query("will_validate", home=home,
                         will={**WILL, "plaintext": "secret-body"},
                         **WHO)
    assert not plain["ok"] and plain["error_kind"] == "bad_input"
    assert "secret-body" not in json.dumps(plain)
    bad = legacy_query("will_validate", home=home,
                       will={"owner_name": "x"}, **WHO)
    assert not bad["ok"]
    watch = legacy_query(
        "watch_check", home=home,
        watch={"enabled": False, "days": 30,
               "last_checkin": "2026-01-01"},
        today="2026-03-01", **WHO)
    assert watch["ok"] and watch["watch"]["enabled"] is False
    assert watch["watch"]["overdue"] is False
    assert not os.path.exists(tmp_path / "home")


def test_sizing_and_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    sizing = legacy_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["capability_invariant"] is True
    dept = legacy_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 5
    health = legacy_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["status"] == "ok"
    doctor = legacy_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = legacy_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_outcome_record_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = legacy_query("outcome_record", home=home,
                        name="will_validate", success=False,
                        detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = legacy_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    store = legacy_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("will_validate", {}),
        ("will_validate", {"will": "a-will"}),
        ("watch_check", {"watch": "armed"}),
        ("watch_check", {"watch": {"enabled": "false"}}),
        ("watch_check", {"watch": {"days": 0}}),
        ("watch_check", {"watch": {"days": True}}),
        ("watch_check", {"days": 0}),
        ("watch_check", {"watch": {"last_checkin": "garbage"}}),
        ("watch_status", {"today": "false"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = legacy_query(action,
                           **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not legacy_query(123, home=home)["ok"]
    assert not legacy_query("nope", home=home)["ok"]
    assert not legacy_query("reveal", home=home, **WHO)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.legacy.control import watch_status
    from nomorals.legacy.department import record_outcome
    with pytest.raises(ValueError):
        record_outcome("validate", "false")
    with pytest.raises(ValueError):
        watch_status({"enabled": "false"})
    with pytest.raises(ValueError):
        watch_status({"days": 0})
    with pytest.raises(ValueError):
        watch_status({"last_checkin": "garbage"})
    assert watch_status({"enabled": False}) == []


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    data = home / "data"
    data.mkdir(parents=True)
    will_file = data / "legacy.json"
    will_file.write_text("not json at all\n", encoding="utf-8")
    store = legacy_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    assert store["store"]["will_state"] == "corrupt"
    summary = legacy_query("will_summary", home=str(home), **WHO)
    assert not summary["ok"]
    assert summary["error_kind"] == "unavailable"
    write = legacy_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert will_file.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = legacy_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path, monkeypatch,
                                               capsys):
    home = tmp_path / "home"
    _seed_will(home)
    plain = legacy_query("command", home=str(home),
                         text="legacy will-summary", **WHO)
    assert plain["ok"] and plain["action"] == "will_summary"
    dispatched = legacy_query("dispatch", home=str(home),
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.legacy.__main__ import main
    assert main(["status", "--home", str(home)]) == 0
    assert "Legacy:" in capsys.readouterr().out
    assert main(["will-summary", "--home", str(home)]) == 0
    out_text = capsys.readouterr().out
    assert "counts only" in out_text
    assert "Owner Secret" not in out_text
    assert main(["specialists", "--home", str(home),
                 "--limit", "2", "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "legacy"
    # Brain tool parity delegation, legacy command preserved.
    from nomorals.tools.legacy import register

    class _Registry:
        def __init__(self):
            self.fn = None
            self.context = SimpleNamespace(settings=SimpleNamespace(
                home_path=str(home)))

        def register(self, *a, **k):
            def deco(fn):
                self.fn = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool_out = registry.fn(action="will_summary")
    assert tool_out["ok"] and tool_out["will"]["present"] is True
    assert "Owner Secret" not in json.dumps(tool_out)
    legacy_tool = registry.fn("show")
    assert legacy_tool["ok"] and "Owner Secret" in legacy_tool["text"]
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", str(home))
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/legacy", "devon_legacy") in ROUTES
    assert "GET /v1/devon/legacy" in ROUTE_DOCS
    assert "POST /v1/devon/legacy" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_legacy(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_legacy(
            req("GET", query={"action": "will_summary"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_legacy(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_legacy(req("POST", body={
            "action": "will_summary"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_legacy(req(
        "POST", body={"action": "will_summary", **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["will"]["beneficiaries"] == 1
    assert "tenant-secret" not in raw.decode()
    assert "Owner Secret" not in raw.decode()
    assert "blob-secret" not in raw.decode()
