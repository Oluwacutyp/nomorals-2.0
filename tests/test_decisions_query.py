"""Wave 224: decisions parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.decisions.journal import DecisionJournal
from nomorals.decisions.rfc import RfcError, RfcStore, handle_rfc
from nomorals.decisions.service import (
    DecisionService, handle_decisions_command)
from nomorals.tools.decisions_standalone import (
    DECISIONS_QUERY_ACTIONS, decisions_is_write, decisions_query,
    decisions_tool, format_decisions_query, register)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = decisions_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(DECISIONS_QUERY_ACTIONS) == 13
    assert out["has_more"]
    names = []
    for offset in range(0, 13, 5):
        page = decisions_query("actions", context=ctx,
                               limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(DECISIONS_QUERY_ACTIONS)
    assert decisions_is_write("add")
    assert decisions_is_write("resolve")
    assert decisions_is_write("rfc")
    assert not decisions_is_write("list")
    assert not decisions_is_write(42)
    status = decisions_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert status["open"] == 0 and status["calibration"] is None
    assert decisions_query("list", context=ctx)["total"] == 0
    assert decisions_query("tags", context=ctx)["total"] == 0
    assert decisions_query("calibration", context=ctx)["ok"]
    assert decisions_query("review", context=ctx)["ok"]
    # What-if read creates no graph file either.
    assert decisions_query(
        "whatif", context=ctx, decision="x",
        options=["a", "b"])["ok"]
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > legacy NOMORALS_HOME >
    # ~/.nomorals; a blank NM_HOME is no home, never the cwd.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("NM_HOME", str(from_env))
    monkeypatch.setenv("NOMORALS_HOME", str(legacy))
    assert decisions_query(
        "home", context=ctx, home=str(explicit))["home"] == \
        str(explicit)
    assert decisions_query("home", context=ctx)["home"] == \
        str(tmp_path)
    assert decisions_query("home")["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    assert decisions_query("home")["home"] == str(legacy)
    monkeypatch.setenv("NOMORALS_HOME", "  ")
    assert decisions_query("home")["home"] == os.path.expanduser(
        "~/.nomorals")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="delete"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query="secret"),
        dict(action="status", decision="secret"),
        dict(action="list", outcome="secret"),
        dict(action="list", state="secret"),
        dict(action="add", decision=["a", "b"]),
        dict(action="add", decision=42),
        dict(action="add", decision="x", options="a;b"),
        dict(action="add", decision="x", options=["a", 42]),
        dict(action="add", decision="x", tags="secret"),
        dict(action="add", decision="x", confidence="false"),
        dict(action="add", decision="x", confidence=True),
        dict(action="add", decision="x",
             confidence=float("nan")),
        dict(action="add", decision="x", confidence=101),
        dict(action="add", decision="x", confidence=-1),
        dict(action="add"),
        dict(action="search"),
        dict(action="search", query="  "),
        dict(action="show"),
        dict(action="show", decision_id=42),
        dict(action="resolve", decision_id="dc-x",
             success="false"),
        dict(action="resolve", decision_id="dc-x", success=0),
        dict(action="review", period="secret"),
        dict(action="whatif"),
        dict(action="whatif", decision_id="dc-x",
             decision="secret", options=["a"]),
        dict(action="rfc"),
        dict(action="rfc", text=42),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = decisions_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
        assert "secret" not in out["reply"], kwargs
    assert list(tmp_path.iterdir()) == []
    # "false" is real decision text; confidence 0 is real.
    out = decisions_query("add", context=ctx, decision="false",
                          confidence=0)
    assert out["ok"] and out["decision"]["decision"] == "false"
    assert out["decision"]["confidence"] == 0


def test_add_list_search_show_resolve_paged(tmp_path):
    ctx = _ctx(tmp_path)
    ids = []
    for i in range(5):
        out = decisions_query(
            "add", context=ctx, decision=f"decision {i} 100%_sure",
            chosen="go", prediction="it works",
            confidence=70, tags=["ship"] if i % 2 else ["plan"])
        assert out["ok"], out
        assert out["decision"]["confidence"] == 0.7
        ids.append(out["decision"]["id"])
    assert (tmp_path / "data" / "decisions.json").is_file()
    assert str(tmp_path) not in json.dumps(
        decisions_query("status", context=ctx))
    seen = []
    for offset in range(0, 5, 2):
        page = decisions_query("list", context=ctx, limit=2,
                               offset=offset)
        assert page["count"] == len(page["decisions"])
        seen += [d["id"] for d in page["decisions"]]
    assert seen == ids  # oldest first, no repeat/skip
    assert decisions_query(
        "list", context=ctx, tag="ship")["total"] == 2
    assert decisions_query(
        "search", context=ctx, query="DECISION 3")["total"] == 1
    assert decisions_query(
        "search", context=ctx, query="%_sure")["total"] == 5
    tags = decisions_query("tags", context=ctx)
    assert {r["name"]: r["decisions"]
            for r in tags["tags"]} == {"plan": 3, "ship": 2}
    shown = decisions_query("show", context=ctx,
                            decision_id=ids[0][:8])
    assert shown["ok"] and shown["decision"]["id"] == ids[0]
    missing = decisions_query("show", context=ctx,
                              decision_id="nope-nope")
    assert missing["error_kind"] == "not_found"
    resolved = decisions_query(
        "resolve", context=ctx, decision_id=ids[0],
        outcome="it landed", success=False)
    assert resolved["ok"]
    assert resolved["decision"]["status"] == "resolved"
    assert "0% accurate" in resolved["calibration"]
    assert decisions_query("list", context=ctx)["total"] == 4
    assert decisions_query(
        "list", context=ctx, state="all")["total"] == 5
    calibration = decisions_query("calibration", context=ctx,
                                  limit=2)
    assert calibration["count"] == 2
    assert calibration["total"] == 5
    assert calibration["has_more"]
    review = decisions_query("review", context=ctx, limit=2)
    assert review["open_count"] == 2
    assert review["open_total"] == 4
    assert review["resolved_total"] == 1
    status = decisions_query("status", context=ctx)
    assert status["total"] == 5 and status["open"] == 4
    assert format_decisions_query(status) == status["reply"]
    assert format_decisions_query(
        {"ok": False, "error": "x"}) == "x"
    assert format_decisions_query(None) == "decisions: no result"


def test_corrupt_garbage_symlink_and_ambiguous(tmp_path):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store = data / "decisions.json"
    store.write_bytes(b"not json secret")
    status = decisions_query("status", context=ctx)
    assert status["ok"] and status["store_corrupt"] is True
    assert status["total"] is None
    assert "damaged" in status["reply"]
    assert "secret" not in json.dumps(status)
    listed = decisions_query("list", context=ctx)
    assert listed["ok"] is False
    assert listed["error_kind"] == "unavailable"
    assert store.read_bytes() == b"not json secret"
    out = decisions_query("add", context=ctx,
                          decision="Fresh start")
    assert out["ok"] and out["quarantined"].startswith(
        "decisions.json.corrupt-")
    assert (data / out["quarantined"]).read_bytes() == \
        b"not json secret"
    assert decisions_query("list", context=ctx)["total"] == 1
    # Garbage/duplicate rows drop + count; valid rows survive
    # uncoerced (bare-string options, "false" success).
    rows = [
        {"id": "dc-good000001", "decision": "good",
         "status": "open", "created_at": 10.0},
        {"id": "dc-good000002", "decision": "also good",
         "status": "open", "created_at": 20.0},
        {"id": "dc-good000001", "decision": "duplicate",
         "status": "open", "created_at": 30.0},
        {"id": "dc-bad0000001", "decision": "bad options",
         "options": "abc", "created_at": 10.0},
        {"id": "dc-bad0000002", "decision": "bad success",
         "status": "resolved", "created_at": 10.0,
         "history": [{"ts": 1.0, "outcome": "x",
                      "success": "false"}]},
        {"id": "", "decision": "no id", "created_at": 10.0},
        {"id": "dc-bad0000003", "decision": "bad conf",
         "confidence": "false", "created_at": 10.0},
        "not an object",
    ]
    store.write_text(json.dumps({"decisions": rows}),
                     encoding="utf-8")
    status = decisions_query("status", context=ctx)
    assert status["total"] == 2
    assert status["dropped_rows"] == 6
    assert "dropped and counted" in status["reply"]
    amb = decisions_query("show", context=ctx,
                          decision_id="dc-good00000")
    assert amb["ok"] is False and amb["error_kind"] == "refused"
    assert "ambiguous" in amb["error"]
    # Corrupt RFC store: named, read refused, write quarantines.
    rfc_store = data / "rfcs.json"
    rfc_store.write_bytes(b"rfc secret bytes")
    status = decisions_query("status", context=ctx)
    assert status["rfc_store_corrupt"] is True
    assert "secret" not in json.dumps(status)
    out = decisions_query("rfc", context=ctx, text="list")
    assert out["ok"] is False
    assert out["error_kind"] == "unavailable"
    out = decisions_query(
        "rfc", context=ctx,
        text="open Adopt x | other | core")
    assert out["ok"], out
    assert out["rfc_quarantined"].startswith("rfcs.json.corrupt-")
    assert (data / out["rfc_quarantined"]).read_bytes() == \
        b"rfc secret bytes"
    # Symlinked store refuses, target untouched.
    target = tmp_path / "elsewhere.json"
    target.write_bytes(b"target bytes")
    store.unlink()
    store.symlink_to(target)
    out = decisions_query("status", context=ctx)
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    out = decisions_query("add", context=ctx, decision="nope")
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert target.read_bytes() == b"target bytes"


def test_organ_root_fixes_direct(tmp_path, monkeypatch):
    journal = DecisionJournal()
    with pytest.raises(ValueError):
        journal.record(decision=42)
    with pytest.raises(ValueError):
        journal.record(decision="x", options="abc")
    with pytest.raises(ValueError):
        journal.record(decision="x", tags="abc")
    with pytest.raises(ValueError):
        journal.record(decision="x", confidence="false")
    with pytest.raises(ValueError):
        journal.record(decision="x", confidence=True)
    with pytest.raises(ValueError):
        journal.record(decision="x", ts=float("inf"))
    entry = journal.record(decision="x", confidence=0, ts=0)
    assert entry.confidence == 0 and entry.created_at == 0
    with pytest.raises(ValueError):
        journal.resolve(entry.id, outcome="y", success="false")
    with pytest.raises(ValueError):
        journal.review("secret")
    # Failed save rolls back in memory and raises.
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a directory", encoding="utf-8")
    path = blocked / "decisions.json"
    broken = DecisionJournal(str(path))
    with pytest.raises(OSError):
        broken.record(decision="never lands")
    assert broken.decisions == {}
    # RFC organ: bare-string modules/maintainers never char-split.
    store = RfcStore()
    with pytest.raises(RfcError):
        store.open_rfc(title="t", kind="other", modules="core",
                       author="owner")
    with pytest.raises(RfcError):
        RfcStore(maintainers="owner")
    with pytest.raises(RfcError):
        handle_rfc(store, "list")
    assert handle_rfc(store, ["list"]).startswith("no open RFCs")
    # Invalid env cap never launders to unlimited.
    svc = DecisionService(home=tmp_path)
    monkeypatch.setenv("NM_DECISIONS_MAX_LIST", "false")
    assert "must be a whole number" in handle_decisions_command(
        "list", svc)
    monkeypatch.setenv("NM_DECISIONS_MAX_LIST", "2")
    for i in range(3):
        svc.record(decision=f"d{i}")
    out = handle_decisions_command("list", svc)
    assert "1 more" in out and "NM_DECISIONS_MAX_LIST" in out


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_decisions(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 13
    status, _, body = call("GET", {"action": "status"})
    assert json.loads(body)["total"] == 0
    assert list(tmp_path.iterdir()) == []
    status, _, body = call(
        "POST", {"action": "add", "decision": "shipped it",
                 "confidence": 0, "options": ["a", "b"],
                 "context": "ctx"})
    assert status == 200
    decision_id = json.loads(body)["decision"]["id"]
    status, _, body = call(
        "GET", {"action": "show",
                "decision_id": decision_id[:8]})
    assert json.loads(body)["decision"]["id"] == decision_id
    for command, src, want in (
            ("GET", {"action": "add", "decision": "secret"}, 400),
            ("GET", {"action": "add"}, 400),
            ("GET", {"action": "resolve",
                     "decision_id": decision_id}, 400),
            ("GET", {"action": "rfc", "text": "list"}, 400),
            ("GET", {"action": "list", "text": "secret"}, 400),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "list", "limit": "abc"}, 400),
            ("GET", {"action": "show",
                     "decision_id": "nope-nope"}, 404),
            ("POST", {"action": "add", "decision": ["x"]}, 400),
            ("POST", {"action": "add", "decision": "x",
                      "options": "a;b"}, 400),
            ("POST", {"action": "resolve",
                      "decision_id": decision_id,
                      "success": "false"}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)


def test_brain_cli_chat_legacy_delegate(tmp_path, capsys):
    captured = {}

    class FakeRegistry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _, fn = captured["decisions"]
    added = fn("add", {"decision": "Go or stay", "chosen": "Go",
                       "prediction": "It works", "confidence": 70,
                       "options": "Go; Stay", "tags": "ship,plan"})
    assert added["ok"] and added["reply"].startswith("recorded:")
    decision_id = added["decision"]["id"]
    assert added["decision"]["options"] == ["Go", "Stay"]
    assert fn("status")["open"] == 1
    assert fn("show", {"id": decision_id[:8]})["ok"]
    assert fn("search", {"query": "stay"})["total"] == 1
    resolved = fn("resolve", {"id": decision_id,
                              "outcome": "landed",
                              "success": "good"})
    assert resolved["ok"] and "100% accurate" in \
        resolved["calibration"]
    assert fn("delete")["ok"] is False
    bad = fn("add", {"decision": ["x"]})
    assert bad["ok"] is False and bad["error_kind"] == "bad_input"
    bad = fn("status", {"bogus": "secret"})
    assert bad["ok"] is False and "secret" not in bad["error"]
    bad = fn("resolve", {"id": decision_id, "success": "maybe"})
    assert bad["ok"] is False
    bad = decisions_tool("add", {"home": "", "decision": "x"})
    assert bad["ok"] is False
    # CLI delegates, legacy JSON/exit kept, extra words refuse.
    from nomorals.cmdline.commands.decisions import _cmd_decisions

    def ns(action, rest, as_json=False):
        return SimpleNamespace(decisions_action=action,
                               decisions_rest=rest, json=as_json)

    assert _cmd_decisions(ns("status", []), _ctx(tmp_path)) == 0
    assert _cmd_decisions(ns("list", [], as_json=True),
                          _ctx(tmp_path)) == 0
    assert '"open"' in capsys.readouterr().out
    assert _cmd_decisions(
        ns("add", ["Ship", "it", "|", "now", "|", "works", "|",
                   "80%"]), _ctx(tmp_path)) == 0
    assert "recorded:" in capsys.readouterr().out
    assert _cmd_decisions(ns("search", ["Ship"]),
                          _ctx(tmp_path)) == 0
    assert "Ship it" in capsys.readouterr().out
    assert _cmd_decisions(ns("status", ["extra"]),
                          _ctx(tmp_path)) == 2
    assert _cmd_decisions(ns("show", []), _ctx(tmp_path)) == 2
    assert _cmd_decisions(ns("frobnicate", []),
                          _ctx(tmp_path)) == 2
    assert _cmd_decisions(ns("show", ["nope-nope"]),
                          _ctx(tmp_path)) == 1
    # Chat plain words delegate; legacy framed shapes kept.
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path))
    out = host._control_decisions("list")
    assert "Ship it" in out
    out = host._control_decisions(
        "add Raise prices | raise | churn stays low | 70%")
    assert "𝗗𝗘𝗖𝗜𝗦𝗜𝗢𝗡𝗦" in out and "Raise prices" in out
    assert "no decision matching" in host._control_decisions(
        "show nope-nope")
    assert "Usage" in host._control_decisions("frobnicate")
    assert "open:" in host._control_decisions("status")
    assert "Ship it" in host._control_decisions("search Ship")
