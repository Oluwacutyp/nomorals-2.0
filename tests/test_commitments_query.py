"""Wave 225: commitments parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.commitments.ledger import CommitmentLedger
from nomorals.commitments.service import CommitmentService, handle_commitments_command
from nomorals.tools.commitments_standalone import (
    COMMITMENTS_QUERY_ACTIONS,
    commitments_is_write,
    commitments_query,
    commitments_tool,
    format_commitments_query,
    register,
)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = commitments_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(COMMITMENTS_QUERY_ACTIONS) == 21
    assert out["has_more"]
    names = []
    for offset in range(0, 21, 5):
        page = commitments_query("actions", context=ctx,
                                 limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(COMMITMENTS_QUERY_ACTIONS)
    for write in ("add", "kept", "broken", "cancel", "extract",
                  "supersede", "correct", "note"):
        assert commitments_is_write(write)
    assert not commitments_is_write("list")
    assert not commitments_is_write(42)
    status = commitments_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert status["open"] == 0
    assert status["reliability_rate"] is None
    assert commitments_query("list", context=ctx)["total"] == 0
    assert commitments_query("overdue", context=ctx)["ok"]
    assert commitments_query("due", context=ctx)["ok"]
    assert commitments_query("remind", context=ctx)["ok"]
    assert commitments_query("reliability", context=ctx)["ok"]
    assert commitments_query("verify", context=ctx)["ok_verify"]
    assert commitments_query("audit", context=ctx)["total"] == 0
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > legacy NOMORALS_HOME >
    # ~/.nomorals; a blank NM_HOME is no home, never the cwd.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("NM_HOME", str(from_env))
    monkeypatch.setenv("NOMORALS_HOME", str(legacy))
    assert commitments_query(
        "home", context=ctx, home=str(explicit))["home"] == \
        str(explicit)
    assert commitments_query("home", context=ctx)["home"] == \
        str(tmp_path)
    assert commitments_query("home")["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    assert commitments_query("home")["home"] == str(legacy)
    monkeypatch.setenv("NOMORALS_HOME", "  ")
    assert commitments_query("home")["home"] == os.path.expanduser(
        "~/.nomorals")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="delete"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="list", query=42),
        dict(action="list", what="x"),
        dict(action="status", promisee="Ada"),
        dict(action="list", state="pending"),
        dict(action="search"),
        dict(action="show"),
        dict(action="add"),
        dict(action="add", what="x", deadline=True),
        dict(action="add", what="x", deadline=float("nan")),
        dict(action="add", what="x", deadline="by wheneverish"),
        dict(action="remind", hours="false"),
        dict(action="remind", hours=-1),
        dict(action="list", hours=1),
        dict(action="correct", commitment_id="cm-x"),
        dict(action="extract", text="  "),
        dict(action="note", commitment_id="cm-x"),
        dict(action="home", home="  "),
    ]
    for kwargs in bad:
        out = commitments_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
    assert list(tmp_path.iterdir()) == []


def test_add_list_search_show_mark_paged(tmp_path):
    ctx = _ctx(tmp_path)
    first = commitments_query(
        "add", context=ctx, what="call Ada back",
        promisee="Ada", deadline=0)  # 0 is a real instant
    assert first["ok"] and first["commitment"]["deadline"] == 0.0
    assert first["commitment"]["overdue"]
    cid = first["commitment"]["id"]
    commitments_query("add", context=ctx, what="send the deck",
                      promisee="Chidi", deadline="by Friday")
    commitments_query("add", context=ctx, what="pay rent")
    page1 = commitments_query("list", context=ctx, limit=2)
    page2 = commitments_query("list", context=ctx, limit=2,
                              offset=2)
    assert page1["count"] == 2 and page1["total"] == 3
    assert page1["has_more"] and page2["count"] == 1
    ids = [r["id"] for r in page1["commitments"]
           + page2["commitments"]]
    assert len(set(ids)) == 3
    found = commitments_query("search", context=ctx, query="deck")
    assert found["total"] == 1
    assert commitments_query(
        "list", context=ctx, promisee="Ada")["total"] == 1
    shown = commitments_query("show", context=ctx,
                              commitment_id=cid[:11])
    assert shown["ok"] and shown["commitment"]["id"] == cid
    missing = commitments_query("show", context=ctx,
                                commitment_id="cm-nope")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert "cm-nope" not in missing["error"]
    overdue = commitments_query("overdue", context=ctx)
    assert overdue["total"] == 1
    kept = commitments_query("kept", context=ctx,
                             commitment_id=cid, evidence="called")
    assert kept["ok"]
    assert kept["commitment"]["status"] == "kept"
    again = commitments_query("broken", context=ctx,
                              commitment_id=cid)
    assert not again["ok"] and again["error_kind"] == "refused"
    rel = commitments_query("reliability", context=ctx)
    assert rel["reliability"]["kept"] == 1
    assert rel["reliability"]["rate"] == 1.0
    audit = commitments_query("audit", context=ctx,
                              commitment_id=cid)
    assert [e["kind"] for e in audit["entries"]] == [
        "kept", "created"]


def test_extract_supersede_correct_note(tmp_path):
    ctx = _ctx(tmp_path)
    hedged = commitments_query(
        "extract", context=ctx,
        text="I might send the deck by Tuesday")
    assert hedged["ok"] and hedged["count"] == 0
    added = commitments_query(
        "extract", context=ctx, promisee="Chidi",
        text="I will send the deck by Tuesday")
    assert added["count"] == 1
    cid = added["added"][0]["id"]
    # Re-feeding the same promise never duplicates it.
    again = commitments_query(
        "extract", context=ctx, promisee="Chidi",
        text="I will send the deck by Tuesday")
    assert again["count"] == 0
    moved = commitments_query(
        "supersede", context=ctx, commitment_id=cid,
        what="send the deck and the notes", deadline="by Friday")
    assert moved["ok"] and moved["superseded_id"] == cid
    old = commitments_query("show", context=ctx, commitment_id=cid)
    assert old["commitment"]["status"] == "superseded"
    fixed = commitments_query(
        "correct", context=ctx,
        commitment_id=moved["commitment"]["id"],
        promisee="Ada")
    assert fixed["commitment"]["promisee"] == "Ada"
    noted = commitments_query(
        "note", context=ctx,
        commitment_id=moved["commitment"]["id"],
        text="Ada confirmed")
    assert noted["ok"] and noted["entry"]["kind"] == "note"
    assert commitments_query("verify", context=ctx)["ok_verify"]


def test_corrupt_symlink_garbage_rows(tmp_path):
    ctx = _ctx(tmp_path)
    store = tmp_path / "data" / "commitments.json"
    store.parent.mkdir(parents=True)
    store.write_text("{not json", encoding="utf-8")
    status = commitments_query("status", context=ctx)
    assert status["ok"] and status["total"] is None
    assert status["store_corrupt"]
    read = commitments_query("list", context=ctx)
    assert not read["ok"] and read["error_kind"] == "unavailable"
    added = commitments_query("add", context=ctx, what="call Ada")
    assert added["ok"] and added["quarantined"]
    assert (store.parent / added["quarantined"]).exists()
    assert commitments_query("list", context=ctx)["total"] == 1
    # Garbage + duplicate rows dropped and counted, never invented.
    rows = json.loads(store.read_text(encoding="utf-8"))["entries"]
    rows += [{"seq": "x"}, rows[0],
             {"seq": 99, "kind": "created",
              "commitment_id": "cm-bad",
              "payload": {"what": 42, "deadline": "false"}}]
    store.write_text(json.dumps({"entries": rows}),
                     encoding="utf-8")
    status = commitments_query("status", context=ctx)
    assert status["total"] == 1 and status["dropped_rows"] >= 3
    # Symlinked store refused.
    target = tmp_path / "elsewhere.json"
    target.write_text('{"entries": []}', encoding="utf-8")
    store.unlink()
    store.symlink_to(target)
    refused = commitments_query("list", context=ctx)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert str(tmp_path) not in refused["error"]


def test_surfaces_delegate_legacy_shapes(tmp_path):
    svc = CommitmentService(home=str(tmp_path))
    assert "Nothing open" in handle_commitments_command("", svc) \
        or "nothing open" in handle_commitments_command("", svc)
    text = handle_commitments_command(
        "add call Ada back by Friday", svc)
    assert "Recorded" in text
    assert "call Ada back" in handle_commitments_command(
        "list", svc)
    assert "call Ada" in handle_commitments_command(
        "search Ada", svc)
    assert "must be a number" in handle_commitments_command(
        "remind soon", svc)
    assert "whole number" in handle_commitments_command(
        "audit many", svc)
    assert handle_commitments_command(42, svc).startswith("usage")
    tool = commitments_tool("status", {"home": str(tmp_path)})
    assert tool["ok"] and tool["open"] == 1
    added = commitments_tool(
        "add", {"home": str(tmp_path), "what": "pay rent",
                "deadline": 0})
    assert added["commitment"]["deadline"] == 0.0
    with pytest.raises(ValueError):
        commitments_tool("add", {"home": str(tmp_path),
                                 "what": "x", "bogus": 1})
    with pytest.raises(ValueError):
        commitments_tool("remind", {"home": str(tmp_path),
                                    "arm": "false"})
    remind = commitments_tool(
        "remind", {"home": str(tmp_path), "hours": 0})
    assert remind["count"] == 2  # hours 0 = every open item
    assert format_commitments_query({"ok": False,
                                     "error": "x"}) == "x"
    assert register is not None
    # Ambiguous prefix refused, never guessed.
    ledger = CommitmentLedger()
    ledger._append("created", "cm-aaaa111111", "",
                   payload={"what": "one"})
    ledger._append("created", "cm-aaaa222222", "",
                   payload={"what": "two"})
    svc2 = CommitmentService(ledger=ledger)
    out = commitments_query("show", service=svc2,
                            commitment_id="cm-aaaa")
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "ambiguous" in out["error"]


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = ep.h_devon_commitments(
        req("GET", {"action": "status"}))
    assert status == 200
    assert json.loads(payload)["total"] == 0
    with pytest.raises(HttpError) as exc:
        ep.h_devon_commitments(req("GET", {"action": "add",
                                           "what": "x"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        ep.h_devon_commitments(req("GET", {"action": "list",
                                           "bogus": "1"}))
    with pytest.raises(HttpError):
        ep.h_devon_commitments(req("GET", {"action": "remind",
                                           "hours": "false"}))
    status, _ctype, payload = ep.h_devon_commitments(req(
        "POST", body={"action": "add", "what": "call Ada",
                      "deadline": 0}))
    assert status == 200
    assert json.loads(payload)["commitment"]["what"] == "call Ada"
    status, _ctype, payload = ep.h_devon_commitments(
        req("GET", {"action": "list", "limit": "1"}))
    assert json.loads(payload)["total"] == 1
