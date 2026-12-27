import json
import os
from types import SimpleNamespace

import pytest

from nomorals.toolbirth.query import (format_toolbirth_query,
                                      toolbirth_is_write, toolbirth_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
SPEC = {
    "name": "receipt_reader", "version": "1.0.0",
    "description": "Reads scanned receipts into ledger rows",
    "tenant_scope": "per-tenant, owner principal",
    "tap_walk": "toolbirth status -> needs -> receipt shown",
    "inputs": ["image_bytes"], "outputs": ["ledger_rows"],
    "cost": {"estimate": 0, "unit": "local"},
    "latency": {"budget_ms": 0},
    "idempotency": True,
    "surfaces": ["telegram", "whatsapp", "cli", "endpoint"],
}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = toolbirth_query("status", root=root)
    assert out["ok"] and out["stats"]["needs"] == 0
    assert out["stats"]["chain_ok"] is True
    assert out["stats"]["graph_dimensions"] == [
        "inputs", "outputs", "cost", "latency", "idempotency",
        "surfaces"]
    assert "capability identical" in out["stats"]["profile"]
    assert "owner" in out["stats"]["owner_lane"]
    actions = toolbirth_query("actions", root=root, limit=2)
    assert actions["total"] == 14 and len(actions["items"]) == 2
    assert actions["has_more"] is True
    assert "Toolbirth actions" in format_toolbirth_query(actions)
    help_out = toolbirth_query("help", root=root)
    assert "learn to" in help_out["reply"]
    assert not os.path.exists(tmp_path / "home")
    assert toolbirth_is_write("record_need")
    assert toolbirth_is_write("command")
    assert not toolbirth_is_write("needs")
    assert not toolbirth_is_write(123)


def test_need_dedupe_ranking_and_tenant_isolation(tmp_path):
    root = str(tmp_path)
    first = toolbirth_query(
        "record_need", root=root, capability="Read scanned receipts",
        source="capability_miss", lane="background", priority=0,
        evidence=["plan step found no tool"], **WHO)
    assert first["ok"] and first["created"] is True
    assert first["need"]["priority"] == 0  # falsy zero kept
    again = toolbirth_query(
        "record_need", root=root, capability="read  scanned receipts",
        evidence=["second miss", "plan step found no tool"], **WHO)
    assert again["ok"] and again["created"] is False
    assert again["need"]["seen_count"] == 2
    assert again["need"]["evidence"] == ["plan step found no tool",
                                         "second miss"]
    owner = toolbirth_query(
        "command", root=root, text="learn to summarize voice notes",
        **WHO)
    assert owner["ok"] and owner["need"]["lane"] == "owner"
    needs = toolbirth_query("needs", root=root, **WHO)
    assert needs["total"] == 2
    assert needs["items"][0]["capability"] == "summarize voice notes"
    assert needs["items"][0]["rank"] == 1
    assert "tenant-secret" not in json.dumps(needs)
    assert "alice-secret" not in json.dumps(needs)
    other = toolbirth_query("needs", root=root, tenant_id="other",
                            owner_id="bob")
    assert other["ok"] and other["total"] == 0
    leaked = toolbirth_query("need", root=root,
                             need_id=first["need"]["need_id"],
                             tenant_id="other", owner_id="bob")
    assert not leaked["ok"] and leaked["error_kind"] == "not_found"
    resolved = toolbirth_query(
        "resolve_need", root=root, need_id=first["need"]["need_id"],
        resolution="born as receipt_reader 1.0.0", **WHO)
    assert resolved["ok"] and resolved["need"]["status"] == "resolved"
    open_only = toolbirth_query("needs", root=root,
                                status_filter="open", **WHO)
    assert open_only["total"] == 1


def test_spec_gate_zero_unknowns_tap_walk_and_rug_pull(tmp_path):
    root = str(tmp_path)
    unknown = dict(SPEC, latency="unknown")
    out = toolbirth_query("submit_spec", root=root, spec=unknown, **WHO)
    assert not out["ok"] and "latency is unknown" in out["error"]
    no_walk = {k: v for k, v in SPEC.items() if k != "tap_walk"}
    out = toolbirth_query("submit_spec", root=root, spec=no_walk, **WHO)
    assert not out["ok"] and "tap_walk is required" in out["error"]
    bare = dict(SPEC, surfaces="telegram")
    out = toolbirth_query("submit_spec", root=root, spec=bare, **WHO)
    assert not out["ok"] and "surfaces must be a list" in out["error"]
    falsey = dict(SPEC, idempotency="false")
    out = toolbirth_query("submit_spec", root=root, spec=falsey, **WHO)
    assert not out["ok"] and "idempotency must be a boolean" in out["error"]
    assert not os.path.exists(tmp_path / "toolbirth")  # refused pre-store
    ok = toolbirth_query("submit_spec", root=root, spec=SPEC, **WHO)
    assert ok["ok"] and ok["created"] is True and ok["unknowns"] == 0
    dup = toolbirth_query("submit_spec", root=root, spec=SPEC, **WHO)
    assert dup["ok"] and dup["created"] is False
    changed = dict(SPEC, description="different bytes entirely")
    out = toolbirth_query("submit_spec", root=root, spec=changed, **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "rug-pull" in out["error"]
    specs = toolbirth_query("specs", root=root, **WHO)
    assert specs["total"] == 1 and specs["items"][0]["name"] == "receipt_reader"


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path)
    cases = [
        ("record_need", {"capability": 123, **WHO}, "capability must be a string"),
        ("record_need", {"capability": "x", "evidence": "bare", **WHO},
         "evidence must be a list"),
        ("record_need", {"capability": "x", "priority": "false", **WHO},
         "priority must be a finite number"),
        ("record_need", {"capability": "x", "priority": True, **WHO},
         "priority must be a finite number"),
        ("record_need", {"capability": "x", "lane": "secret-lane", **WHO},
         "lane must be"),
        ("needs", {"limit": True, **WHO}, "limit must be an integer"),
        ("needs", {"limit": 0, **WHO}, "limit must be at least 1"),
        ("needs", {"offset": -1, **WHO}, "offset must be at least 0"),
        ("needs", {}, "needs tenant_id and owner_id"),
        ("record_receipt", {"stage": "deployed", "subject": "x",
                            "details": {"api_key": "shh"}, **WHO},
         "details must not carry api_key"),
        ("record_receipt", {"stage": "nope", "subject": "x", **WHO},
         "stage is not a toolbirth stage"),
        ("status", {"bogus": 1}, "unknown field"),
        ("status", {"root": "   "}, "root must not be blank"),
    ]
    for action, fields, needle in cases:
        fields = {"root": root, **fields}
        out = toolbirth_query(action, **fields)
        assert not out["ok"] and needle in out["error"], (action, out)
        assert "secret" not in out["error"] or "secret-lane" not in out["error"]
    assert not os.path.exists(tmp_path / "toolbirth")


def test_corrupt_and_symlink_ledger_never_emptied(tmp_path):
    root = tmp_path / "home"
    toolbirth_query("record_need", root=str(root), capability="x tool",
                    **WHO)
    ledger = root / "toolbirth" / "ledger.json"
    ledger.write_text("{damaged", encoding="utf-8")
    out = toolbirth_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "refusing to empty" in out["error"]
    assert ledger.read_text(encoding="utf-8") == "{damaged"
    out = toolbirth_query("record_need", root=str(root),
                          capability="y tool", **WHO)
    assert not out["ok"] and ledger.read_text(encoding="utf-8") == "{damaged"
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "toolbirth").symlink_to(root / "toolbirth")
    out = toolbirth_query("status", root=str(link_home))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    assert str(tmp_path) not in out["error"]  # no path echo


def test_receipt_chain_verifies_and_tamper_fails_by_name(tmp_path):
    root = str(tmp_path)
    toolbirth_query("record_need", root=root, capability="x tool", **WHO)
    toolbirth_query("submit_spec", root=root, spec=SPEC, **WHO)
    toolbirth_query("record_receipt", root=root, stage="sandbox_proof",
                    subject="receipt_reader@1.0.0",
                    details={"tests": "passed", "label": "simulation"},
                    **WHO)
    receipts = toolbirth_query("receipts", root=root, **WHO)
    assert receipts["total"] == 3
    assert [r["stage"] for r in receipts["items"]] == [
        "need_recorded", "spec_accepted", "sandbox_proof"]
    verify = toolbirth_query("verify", root=root, **WHO)
    assert verify["ok"] and verify["chain_ok"] is True
    ledger = tmp_path / "toolbirth" / "ledger.json"
    data = json.loads(ledger.read_text(encoding="utf-8"))
    data["receipts"][1]["details"]["unknowns"] = 99
    ledger.write_text(json.dumps(data), encoding="utf-8")
    verify = toolbirth_query("verify", root=root, **WHO)
    assert not verify["ok"] and "receipt 2" in verify["error"]
    assert "tampered" in verify["error"]


def test_blank_nm_home_never_cwd_and_scoped_reads_create_nothing(
        tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NM_HOME", "   ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    out = toolbirth_query("needs", **WHO)
    assert out["ok"] and out["total"] == 0
    assert not os.path.exists(tmp_path / ".nomorals")
    assert not os.path.exists(os.path.join(os.getcwd(), "toolbirth")) \
        or os.path.basename(os.getcwd()) == "nomorals-2.0"
    out = toolbirth_query("record_need", capability="x tool", **WHO)
    assert out["ok"]
    assert os.path.exists(tmp_path / ".nomorals" / "toolbirth"
                          / "ledger.json")


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/toolbirth", "devon_toolbirth") in ROUTES
    assert ("POST", "/v1/devon/toolbirth", "devon_toolbirth") in ROUTES
    assert "GET /v1/devon/toolbirth" in ROUTE_DOCS
    assert "POST /v1/devon/toolbirth" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_toolbirth(req("GET", {"action": "status"}))
    assert status == 200 and json.loads(raw)["stats"]["needs"] == 0
    assert not os.path.exists(tmp_path / "toolbirth")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_toolbirth(req("GET", {"action": "record_need"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_toolbirth(req("GET", {"action": "needs",
                                          "tenant_id": "t1"}))
    with pytest.raises(HttpError):
        svc.h_devon_toolbirth(req("POST", body={
            "action": "record_need", "capability": "x",
            "priority": "false", **WHO}))
    status, _ct, raw = svc.h_devon_toolbirth(req("POST", body={
        "action": "command", "text": "learn to read receipts", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    assert "alice-secret" not in raw.decode()
    from nomorals.toolbirth.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["needs", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--owner", "alice-secret"]) == 0
    assert main(["verify", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--owner", "alice-secret"]) == 0
