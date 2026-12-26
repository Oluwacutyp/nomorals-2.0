"""Wave 231: identity parity composition."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.identity.query import (
    IDENTITY_QUERY_ACTIONS, identity_is_write, identity_query)

DAY = 86400


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _date(days: float) -> str:
    return time.strftime(
        "%Y-%m-%d", time.localtime(time.time() + days * DAY))


def test_catalogue_missing_store_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = identity_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(IDENTITY_QUERY_ACTIONS) == 23
    names = []
    for offset in range(0, 23, 5):
        page = identity_query("actions", context=ctx, limit=5,
                              offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(IDENTITY_QUERY_ACTIONS)
    for write in ("add", "add_many", "update", "delete",
                  "remind"):
        assert identity_is_write(write)
    assert not identity_is_write("list")
    assert not identity_is_write(42)
    status = identity_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert status["ready"] is False
    assert identity_query("list", context=ctx)["total"] == 0
    assert identity_query("capabilities", context=ctx)["ok"]
    assert identity_query("config", context=ctx)["config"][
        "reminder_lead_days"] == 90.0
    assert identity_query("health", context=ctx)["ok"]
    assert identity_query("doctor", context=ctx)["ok"]
    missing = identity_query("show", context=ctx, ref="noscope")
    assert missing["error_kind"] == "not_found"
    assert "noscope" not in missing["error"]
    # Reads created nothing — no data/, no store, no reminders.
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert identity_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert identity_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        (42, {}),
        ("bogus-secret", {}),
        ("list", {"limit": 0}),
        ("list", {"limit": True}),
        ("list", {"limit": "2"}),
        ("list", {"offset": -1}),
        ("list", {"doc_type": "bogus-secret"}),
        ("list", {"state": "bogus"}),
        ("list", {"notes": "x"}),
        ("search", {"query": "  "}),
        ("add", {"doc_type": "passport", "expiry": "2030-01-01",
                 "number_ref": "A12345678-secret"}),
        ("add", {"doc_type": "passport", "expiry": "2030-01-01",
                 "number_ref": 42}),
        ("add", {"doc_type": "passport", "expiry": "not-a-date",
                 "number_ref": "vault:x"}),
        ("add", {"doc_type": "passport", "expiry": 0,
                 "number_ref": "vault:x"}),
        ("add", {"doc_type": "passport", "expiry": True,
                 "number_ref": "vault:x"}),
        ("add", {"expiry": "2030-01-01", "number_ref": "vault:x"}),
        ("add", {"doc_type": "passport", "number_ref": "vault:x"}),
        ("add", {"doc_type": "passport", "expiry": "2030-01-01"}),
        ("add", {"doc_type": "passport", "expiry": "2030-01-01",
                 "number_ref": "vault:x", "owner_id": "  "}),
        ("add_many", {"rows": "passport"}),
        ("add_many", {"rows": [{"doc_type": "passport",
                                "expiry": "2030-01-01",
                                "number_ref": "raw-secret"}]}),
        ("update", {"ref": "abc"}),
        ("update", {"ref": "abc", "number_ref": "raw-secret"}),
        ("delete", {"ref": "abc"}),
        ("delete", {"ref": "abc", "confirm": "false"}),
        ("remind", {"mark_sent": "false"}),
        ("expiring", {"days": "false"}),
        ("expiring", {"days": -1}),
        ("expiring", {"days": True}),
        ("status", {"actor": ""}),
        ("status", {"actor": "someone-else"}),
        ("status", {"actor": 42}),
    ]
    for action, fields in bad:
        out = identity_query(action, context=ctx, **fields)
        assert not out["ok"], (action, fields, out)
        assert "secret" not in out["error"].lower(), (action, out)
    assert identity_query("status", context=ctx, home="  ")[
        "ok"] is False
    assert identity_query("status", context=ctx, home=42)[
        "ok"] is False
    # Nothing was touched by any refused call.
    assert list(tmp_path.iterdir()) == []


def test_write_lifecycle_and_ambiguous_refs(tmp_path):
    ctx = _ctx(tmp_path)
    soon = identity_query(
        "add", context=ctx, doc_type="passport",
        expiry=_date(10), number_ref="vault:passport-main",
        country="Nigeria", notes="renew at Ikoyi")
    assert soon["ok"]
    pid = soon["document"]["id"]
    assert soon["document"]["state"] == "expiring_soon"
    identity_query(
        "add", context=ctx, doc_type="visa", expiry=_date(-5),
        number_ref="vault:visa-1")
    identity_query(
        "add", context=ctx, doc_type="licence", expiry=_date(400),
        number_ref="vault:licence-1")
    listed = identity_query("list", context=ctx, limit=2)
    assert listed["count"] == 2 and listed["total"] == 3
    assert listed["has_more"] is True
    assert [d["doc_type"] for d in listed["documents"]] == [
        "visa", "passport"]  # soonest expiry first
    page2 = identity_query("list", context=ctx, limit=2, offset=2)
    assert page2["documents"][0]["doc_type"] == "licence"
    assert identity_query("overdue", context=ctx)["total"] == 1
    assert identity_query(
        "expiring", context=ctx, days=90)["total"] == 2
    assert identity_query(
        "expiring", context=ctx, days=0)["total"] == 1
    found = identity_query("search", context=ctx, query="ikoyi")
    assert found["total"] == 1
    shown = identity_query("show", context=ctx, ref=pid[:6])
    assert shown["document"]["id"] == pid
    renew = identity_query("renew", context=ctx, ref=pid)
    assert renew["checklist"][0]["order"] == 1
    assert renew["total"] == len(renew["checklist"])
    updated = identity_query(
        "update", context=ctx, ref=pid, expiry=_date(500),
        notes="")
    assert updated["document"]["state"] == "ok"
    assert updated["document"]["notes"] == ""
    many = identity_query(
        "add_many", context=ctx, rows=[
            {"doc_type": "permit", "expiry": _date(30),
             "number_ref": "vault:permit-1"},
            {"doc_type": "other", "expiry": _date(30),
             "number_ref": "vault:other-1", "country": "GH"}])
    assert many["ok"] and many["add_ok"] and many["total"] == 2
    remind = identity_query("remind", context=ctx, days=90)
    assert remind["ok"] and remind["due_count"] == 3
    assert remind["overdue_count"] == 1
    marked = identity_query(
        "remind", context=ctx, days=90, mark_sent=True)
    assert marked["due_count"] == 3
    again = identity_query("remind", context=ctx, days=90)
    assert again["due_count"] == 0
    assert again["suppressed_count"] == 3
    deleted = identity_query(
        "delete", context=ctx, ref=pid, confirm=True)
    assert deleted["deleted"] == pid
    assert identity_query("show", context=ctx, ref=pid)[
        "error_kind"] == "not_found"
    # Ambiguous prefix: seed two ids sharing a prefix directly.
    store = tmp_path / "data" / "identity_documents.sqlite"
    conn = sqlite3.connect(str(store))
    for doc_id in ("ambig0000001", "ambig0000002"):
        conn.execute(
            "INSERT INTO identity_documents VALUES "
            "(?, 'owner', 'other', '', ?, ?, 0, '')",
            (doc_id, f"vault:{doc_id}", time.time() + 90 * DAY))
    conn.commit()
    conn.close()
    ambiguous = identity_query("show", context=ctx, ref="ambig0")
    assert ambiguous["error_kind"] == "refused"
    assert ambiguous["ambiguous"] and ambiguous["matches"] == 2
    assert "ambig0" not in ambiguous["error"]


def test_corrupt_symlink_and_reminder_state(tmp_path):
    ctx = _ctx(tmp_path)
    identity_query(
        "add", context=ctx, doc_type="passport",
        expiry=_date(10), number_ref="vault:p1")
    store = tmp_path / "data" / "identity_documents.sqlite"
    assert store.exists()
    # Garbage row inside a sound file is corruption, quarantined
    # by name, never a silently smaller store.
    conn = sqlite3.connect(str(store))
    conn.execute(
        "INSERT INTO identity_documents VALUES "
        "('badrow000001', 'owner', 'bogus', '', 'vault:x', ?, 0, '')",
        (time.time() + DAY,))
    conn.commit()
    conn.close()
    out = identity_query("list", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert out["quarantine"] == \
        "identity_documents.sqlite.corrupt"
    assert (tmp_path / "data"
            / "identity_documents.sqlite.corrupt").exists()
    # Still named on the next load; writes refuse over it.
    out = identity_query(
        "add", context=ctx, doc_type="visa", expiry=_date(30),
        number_ref="vault:v1")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    doctor = identity_query("doctor", context=ctx)
    assert doctor["ok"] and doctor["status_text"] == "degraded"
    assert str(tmp_path) not in json.dumps(doctor)
    # Corrupt file bytes likewise.
    other = tmp_path / "other"
    (other / "data").mkdir(parents=True)
    (other / "data" / "identity_documents.sqlite").write_bytes(
        b"not a database-secret")
    out = identity_query("list", context=_ctx(other))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "secret" not in out["error"]
    assert (other / "data"
            / "identity_documents.sqlite.corrupt").exists()
    # Symlinked store refused, target untouched.
    third = tmp_path / "third"
    (third / "data").mkdir(parents=True)
    target = tmp_path / "target.sqlite"
    target.write_bytes(b"{}")
    (third / "data" / "identity_documents.sqlite").symlink_to(
        target)
    out = identity_query("list", context=_ctx(third))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert target.read_bytes() == b"{}"
    # Corrupt reminder state: quarantined, never emptied into a
    # re-reminder spam.
    fourth = tmp_path / "fourth"
    ctx4 = _ctx(fourth)
    identity_query(
        "add", context=ctx4, doc_type="passport",
        expiry=_date(10), number_ref="vault:p1")
    state = (fourth / "data"
             / "identity_documents.sqlite.reminders.json")
    state.write_text("{corrupt-secret", encoding="utf-8")
    out = identity_query("remind", context=ctx4)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "secret" not in out["error"]
    assert Path(state).exists() is False
    assert (fourth / "data" / (
        "identity_documents.sqlite.reminders.json.corrupt")
    ).exists()



def test_surfaces_delegate_legacy_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ctx = _ctx(tmp_path)
    # Brain tool.
    from nomorals.tools.identity_standalone import handle_iddocs

    added = handle_iddocs(
        ctx, action="add", doc_type="passport",
        expiry=_date(30), number_ref="vault:passport-main",
        country="NG")
    assert added["ok"]
    assert added["document"]["doc_type"] == "passport"
    assert "`/iddocs renew " in added["reply"]
    assert added["buttons"][0]["command"].startswith(
        "/iddocs renew ")
    assert handle_iddocs(ctx, action="list")["count"] == 1
    status = handle_iddocs(ctx, action="status")
    assert status["total"] == 1
    assert "identity documents" in status["reply"]
    assert not handle_iddocs(ctx, action="frobnicate")["ok"]
    assert not handle_iddocs(ctx, action=42)["ok"]
    assert not handle_iddocs(
        ctx, action="add", doc_type="passport",
        expiry=_date(30), number_ref="A12345678")["ok"]
    assert not handle_iddocs(
        ctx, action="list", limit="false")["ok"]
    assert not handle_iddocs(
        ctx, action="expiring", days="false")["ok"]
    assert not handle_iddocs(
        ctx, action="list", actor="someone-else")["ok"]
    assert handle_iddocs(
        ctx, action="search", query="passport")["count"] == 1
    remind = handle_iddocs(ctx, action="remind")
    assert remind["ok"] and remind["due_count"] == 1
    assert remind["notified"] is False
    # CLI.
    import argparse

    from nomorals.cmdline.commands.iddocs import _cmd_iddocs

    args = argparse.Namespace(
        iddocs_action="add",
        iddocs_rest=["visa", _date(60), "vault:visa-1", "GH"],
        json=False)
    assert _cmd_iddocs(args, ctx) == 0
    args = argparse.Namespace(iddocs_action="search",
                              iddocs_rest=["visa"], json=True)
    assert _cmd_iddocs(args, ctx) == 0
    args = argparse.Namespace(iddocs_action="actions",
                              iddocs_rest=[], json=False)
    assert _cmd_iddocs(args, ctx) == 0
    args = argparse.Namespace(iddocs_action="bogus",
                              iddocs_rest=[], json=False)
    assert _cmd_iddocs(args, ctx) == 2
    # Chat board (Telegram + WhatsApp share this handler).
    from nomorals.identity.chat import control_iddocs

    assert "passport" in control_iddocs("list", context=ctx)
    assert "vault:passport-main" in control_iddocs(
        "list", context=ctx)
    assert "expiring" in control_iddocs(
        "expiring 4000", context=ctx)
    assert control_iddocs("status", context=ctx).startswith(
        "identity documents:")
    assert "add_many" in control_iddocs("actions", context=ctx)
    assert "passport" in control_iddocs(
        "search passport", context=ctx)
    out = control_iddocs(
        f"add licence {_date(20)} vault:licence-1 Nigeria",
        context=ctx)
    assert out.startswith("tracked")
    out = control_iddocs(
        "add passport 2030-01-01 A01234567", context=ctx)
    assert "couldn't track" in out and "vault" in out
    assert "A01234567" not in out
    listing = control_iddocs("list", context=ctx)
    doc_line = next(line for line in listing.splitlines()
                    if "licence" in line)
    doc_id = doc_line.strip().split(":", 1)[0]
    assert "renewal" in control_iddocs(
        f"renew {doc_id}", context=ctx)
    assert "licence" in control_iddocs(
        f"update {doc_id} expiry={_date(300)}", context=ctx)
    assert control_iddocs(
        f"delete {doc_id}", context=ctx).startswith("deleted")
    assert "no identity document matches" in control_iddocs(
        "renew noscope", context=ctx)


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_identity(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["total"] == 0
    assert payload["ready"] is False
    assert list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in body.decode()
    for command, src, want in (
            ("GET", {"action": "add", "doc_type": "passport",
                     "expiry": "2030-01-01",
                     "number_ref": "vault:secret"}, 400),
            ("GET", {"action": "list",
                     "number_ref": "vault:secret"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "ref": "noscope"}, 404),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "list", "limit": "false"}, 400),
            ("GET", {"action": "expiring", "days": "false"}, 400),
            ("POST", {"action": "add", "doc_type": "passport",
                      "expiry": "2030-01-01",
                      "number_ref": "A12345678-secret"}, 400),
            ("POST", {"action": "delete", "ref": "abc",
                      "confirm": "false"}, 400),
            ("POST", {"action": "add_many",
                      "rows": "passport"}, 400),
            ("POST", {"action": "remind",
                      "mark_sent": "false"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value).lower()
    status, _ctype, body = call(
        "POST", {"action": "add", "doc_type": "passport",
                 "expiry": _date(30),
                 "number_ref": "vault:passport-main",
                 "country": "NG", "owner_id": "owner-secret-id"})
    assert status == 200
    payload = json.loads(body)
    assert payload["document"]["doc_type"] == "passport"
    assert "owner_id" not in json.dumps(payload)
    assert "owner-secret-id" not in body.decode()
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "GET", {"action": "list", "limit": "1"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] == 1
    status, _ctype, body = call(
        "GET", {"action": "expiring", "days": "90"})
    assert json.loads(body)["total"] == 1


def test_service_sibling_root_fixes(tmp_path, monkeypatch):
    from nomorals.identity.documents import (
        IdentityDocument, IdentityTracker, validate_number_ref)
    from nomorals.identity.service import (
        IdentityService, default_db_path, identity_config)

    with pytest.raises(ValueError):
        validate_number_ref(42)
    with pytest.raises(ValueError) as caught:
        IdentityDocument(owner_id="owner", doc_type="bogus-secret",
                         number_ref="vault:x", expiry_ts=1.0)
    assert "secret" not in str(caught.value)
    with pytest.raises(ValueError):
        IdentityDocument.from_dict({
            "id": "x", "owner_id": "owner", "doc_type": "passport",
            "number_ref": "vault:x", "expiry_ts": "soon"})
    # Blank home never resolves to cwd.
    monkeypatch.setenv("NM_HOME", "  ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ctx = SimpleNamespace(settings=SimpleNamespace(home_path="  "))
    path = default_db_path(ctx)
    assert str(path).endswith(
        ".nomorals/data/identity_documents.sqlite")
    # Garbage env knobs never launder.
    monkeypatch.setenv("NM_IDENTITY_REMINDER_LEAD_DAYS", "nan")
    monkeypatch.setenv("NM_IDENTITY_REMINDER_ENABLED", "banana")
    cfg = identity_config()
    assert cfg["reminder_lead_days"] == 90.0
    assert cfg["reminder_enabled"] is True
    svc = IdentityService(IdentityTracker(":memory:"))
    with pytest.raises(ValueError):
        svc.add("passport", "not-a-date-secret", "vault:x")
    with pytest.raises(ValueError):
        svc.add("", _date(30), "vault:x")
    with pytest.raises(ValueError):
        svc.list(limit=-1)
    with pytest.raises(ValueError):
        svc.expiring(days="false")
    with pytest.raises(ValueError):
        svc.expiry_reminder_payload(mark_sent="false")
