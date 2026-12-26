import json
import os
from types import SimpleNamespace

import pytest

from nomorals.exporter.query import (exporter_is_write, exporter_query,
                                     format_exporter_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
DIALOGS = [
    {"title": "Friend", "entries": [
        [False, "hey, call me at 08034567890"],
        [True, "sure, talk tonight"],
        [False, "great, bring the notes"],
        [True, "will do, see you then"]]},
    {"title": "partner: secret chat", "entries": [
        [False, "private words"], [True, "private reply"]]},
]


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = exporter_query("status", root=root)
    assert out["ok"] and out["stats"]["exports"] == 0
    assert out["stats"]["formats"] == ["chatml", "alpaca", "sharegpt",
                                       "plain"]
    assert "capability identical" in out["stats"]["profile"]
    actions = exporter_query("actions", root=root, limit=2)
    assert actions["total"] == 20 and len(actions["items"]) == 2
    assert "Exporter actions" in format_exporter_query(actions)
    specialists = exporter_query("specialists", root=root, limit=3)
    assert specialists["total"] >= 10
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    exclusions = exporter_query("exclusions", root=root)
    assert exclusions["total"] >= 5
    assert "owner" in exclusions["owner_override"]
    assert not os.path.exists(tmp_path / "home")
    assert exporter_is_write("preview") and exporter_is_write("write")
    assert not exporter_is_write("history")
    assert not exporter_is_write(123)


def test_preview_scrubs_excludes_and_persists_nothing(tmp_path):
    root = str(tmp_path)
    out = exporter_query("preview", root=root, dialogs=DIALOGS,
                         workers=0, **WHO)  # workers=0 unlimited, kept
    assert out["ok"] and out["stats"]["dialogs"] == 2
    assert out["stats"]["excluded"] == 1
    assert out["stats"]["examples"] == 1
    blob = json.dumps(out)
    assert "08034567890" not in blob  # PII scrubbed
    assert "private words" not in blob  # hard exclusion held
    assert "tenant-secret" not in blob
    assert not os.path.exists(tmp_path / "exporter")
    override = exporter_query(
        "preview", root=root, dialogs=DIALOGS,
        owner_override_exclusions=True, **WHO)
    assert override["ok"] and override["stats"]["excluded"] == 0
    assert override["stats"]["examples"] == 2


def test_convert_validate_write_verify_history(tmp_path):
    root = str(tmp_path)
    converted = exporter_query("convert", root=root, dialogs=DIALOGS,
                               format="alpaca", **WHO)
    assert converted["ok"] and converted["total"] == 1
    assert "instruction" in converted["items"][0]
    verdict = exporter_query("validate", root=root, dialogs=DIALOGS,
                             **WHO)
    assert verdict["ok"] and verdict["valid"] is True
    written = exporter_query("write", root=root, dialogs=DIALOGS,
                             name="voice-1", format="chatml", **WHO)
    assert written["ok"] and written["rows"] == 1
    assert written["sha256"]
    target = tmp_path / "exporter" / "exports" / "voice-1.jsonl"
    assert target.exists()
    assert "08034567890" not in target.read_text(encoding="utf-8")
    verified = exporter_query("verify", root=root, name="voice-1", **WHO)
    assert verified["ok"] and verified["verified"] is True
    history = exporter_query("history", root=root, **WHO)
    assert history["total"] == 1
    assert history["items"][0]["name"] == "voice-1"
    assert "tenant-secret" not in json.dumps(history)
    missing = exporter_query("verify", root=root, name="nope", **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    status = exporter_query("status", root=root)
    assert status["stats"]["exports"] == 1


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path)
    cases = [
        ("preview", {"dialogs": "bare-string", **WHO},
         "dialogs must be a list"),
        ("preview", {"dialogs": [{"title": "x", "entries": "bare"}],
                     **WHO}, "entries must be a list"),
        ("preview", {"dialogs": [{"title": "x", "entries":
                                  [["false", "hi"]]}], **WHO},
         "is_owner must be a boolean"),
        ("preview", {"dialogs": DIALOGS,
                     "owner_override_exclusions": "false", **WHO},
         "must be a boolean"),
        ("preview", {"dialogs": DIALOGS, "workers": True, **WHO},
         "workers must be an integer"),
        ("convert", {"dialogs": DIALOGS, "format": "bogus", **WHO},
         "format must be"),
        ("write", {"dialogs": DIALOGS, "name": "../escape", **WHO},
         "name is not a valid export name"),
        ("history", {"limit": 0, **WHO}, "limit must be at least 1"),
        ("history", {}, "needs tenant_id and owner_id"),
        ("status", {"bogus": 1}, "unknown field"),
        ("status", {"root": "   "}, "root must not be blank"),
    ]
    for action, fields, needle in cases:
        out = exporter_query(action, **{"root": root, **fields})
        assert not out["ok"] and needle in out["error"], (action, out)
    assert not os.path.exists(tmp_path / "exporter")


def test_corrupt_and_symlink_ledger_never_emptied(tmp_path):
    root = tmp_path / "home"
    exporter_query("write", root=str(root), dialogs=DIALOGS,
                   name="voice-1", **WHO)
    ledger = root / "exporter" / "export-ledger.json"
    ledger.write_text("{damaged", encoding="utf-8")
    out = exporter_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "refusing to empty" in out["error"]
    assert ledger.read_text(encoding="utf-8") == "{damaged"
    assert not list((root / "exporter").glob("*.corrupt-*"))
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "exporter").symlink_to(root / "exporter")
    out = exporter_query("status", root=str(link_home))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    assert str(tmp_path) not in out["error"]


def test_scoped_reads_and_resume_plan(tmp_path):
    root = str(tmp_path)
    for action in ("ledger", "history", "metrics", "learning",
                   "health"):
        out = exporter_query(action, root=root, **WHO)
        assert out["ok"], (action, out)
    assert not os.path.exists(tmp_path / "exporter")
    plan = exporter_query("resume_plan", root=root,
                          dialog_keys=["101", "202"], **WHO)
    assert plan["ok"] and plan["harvest"] == ["101", "202"]
    assert plan["skip"] == []
    bare = exporter_query("resume_plan", root=root,
                          dialog_keys="101", **WHO)
    assert not bare["ok"] and "list of strings" in bare["error"]


def test_blank_nm_home_never_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NM_HOME", "   ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    out = exporter_query("history", **WHO)
    assert out["ok"] and out["total"] == 0
    assert not os.path.exists(tmp_path / ".nomorals")


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/exporter", "devon_exporter") in ROUTES
    assert ("POST", "/v1/devon/exporter", "devon_exporter") in ROUTES
    assert "GET /v1/devon/exporter" in ROUTE_DOCS
    assert "POST /v1/devon/exporter" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_exporter(req("GET", {"action": "status"}))
    assert status == 200 and json.loads(raw)["stats"]["exports"] == 0
    assert not os.path.exists(tmp_path / "exporter")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_exporter(req("GET", {"action": "preview"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_exporter(req("GET", {"action": "history",
                                         "tenant_id": "t1"}))
    with pytest.raises(HttpError):
        svc.h_devon_exporter(req("POST", body={
            "action": "preview", "dialogs": DIALOGS,
            "owner_override_exclusions": "false", **WHO}))
    status, _ct, raw = svc.h_devon_exporter(req("POST", body={
        "action": "preview", "dialogs": DIALOGS, **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    assert "08034567890" not in raw.decode()
    from nomorals.exporter.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["history", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--owner", "alice-secret"]) == 0
    assert main(["health"]) == 0  # legacy proof verb preserved
