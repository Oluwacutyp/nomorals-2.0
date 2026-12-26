"""Wave 223: life parity composition."""
from __future__ import annotations

import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.life.archive import LifeArchive
from nomorals.life.service import LifeService
from nomorals.tools.life_standalone import (
    LIFE_QUERY_ACTIONS, format_life_query, handle_life,
    life_is_write, life_query, register)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = life_query("actions", context=ctx, limit=4)
    assert out["ok"] and out["count"] == 4
    assert out["total"] == len(LIFE_QUERY_ACTIONS) == 9
    assert out["has_more"]
    names = []
    for offset in range(0, 9, 4):
        page = life_query("actions", context=ctx,
                          limit=4, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(LIFE_QUERY_ACTIONS)
    assert life_is_write("add") and life_is_write("record")
    assert not life_is_write("list")
    assert not life_is_write(42)
    status = life_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert status["append_only"] is True
    assert life_query("list", context=ctx)["total"] == 0
    assert life_query("kinds", context=ctx)["total"] == 0
    assert life_query("sources", context=ctx)["total"] == 0
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > legacy NOMORALS_HOME >
    # ~/.nomorals; a blank NM_HOME is no home, never the cwd.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("NM_HOME", str(from_env))
    monkeypatch.setenv("NOMORALS_HOME", str(legacy))
    assert life_query("home", context=ctx,
                      home=str(explicit))["home"] == str(explicit)
    assert life_query("home", context=ctx)["home"] == str(tmp_path)
    assert life_query("home")["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    assert life_query("home")["home"] == str(legacy)
    monkeypatch.setenv("NOMORALS_HOME", "  ")
    assert life_query("home")["home"] == os.path.expanduser(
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
        dict(action="status", text="secret"),
        dict(action="list", text="secret"),
        dict(action="add", text=["a", "b"]),
        dict(action="add", text=42),
        dict(action="add", text="x", kind=["k"]),
        dict(action="add", text="x", private="false"),
        dict(action="add", text="x", private=0),
        dict(action="add", text="x", date="13/11/2026-secret"),
        dict(action="add", text="x", date=0, ts=5),
        dict(action="add", text="x", ts=float("nan")),
        dict(action="add"),
        dict(action="search"),
        dict(action="search", query="  "),
        dict(action="show"),
        dict(action="show", event_id=42),
        dict(action="list", event_id="secret"),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = life_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
        assert "secret" not in out["reply"], kwargs
    assert list(tmp_path.iterdir()) == []
    # "false" is real event text; ts=0 is a real instant.
    out = life_query("add", context=ctx, text="false", ts=0,
                     private=False)
    assert out["ok"] and out["event"]["text"] == "false"
    assert out["event"]["ts"] == 0
    assert out["event"]["private"] is False


def test_add_list_search_show_paged_and_literal_wildcards(tmp_path):
    ctx = _ctx(tmp_path)
    ids = []
    for i in range(5):
        out = life_query(
            "add", context=ctx, text=f"event {i} 100%_sure",
            kind="note" if i % 2 else "milestone",
            source="journal", provenance=f"journal:{i}",
            ts=1000 + i)
        assert out["ok"]
        assert out["reply"].startswith("recorded: ")
        ids.append(out["event"]["id"])
    assert (tmp_path / "data" / "life.sqlite").is_file()
    assert str(tmp_path) not in json.dumps(
        life_query("status", context=ctx))
    # Paged, newest first, no repeat/skip.
    seen = []
    for offset in range(0, 5, 2):
        page = life_query("list", context=ctx, limit=2,
                          offset=offset)
        assert page["count"] == len(page["events"])
        seen += [e["id"] for e in page["events"]]
    assert seen == list(reversed(ids))
    assert life_query("list", context=ctx,
                      kind="note")["total"] == 2
    assert life_query("list", context=ctx,
                      source="journal")["total"] == 5
    assert life_query("list", context=ctx,
                      query="event 3")["total"] == 1
    kinds = life_query("kinds", context=ctx)
    assert {r["name"]: r["events"]
            for r in kinds["kinds"]} == {"milestone": 3, "note": 2}
    # % and _ are literal, never LIKE wildcards matching all.
    assert life_query("search", context=ctx,
                      query="%")["total"] == 5
    life_query("add", context=ctx, text="plain", ts=2000)
    assert life_query("search", context=ctx,
                      query="%")["total"] == 5
    assert life_query("search", context=ctx,
                      query="_sure")["total"] == 5
    # Unique prefix resolves; unknown is not_found.
    shown = life_query("show", context=ctx, event_id=ids[0][:8])
    assert shown["ok"] and shown["event"]["id"] == ids[0]
    missing = life_query("show", context=ctx, event_id="nope-nope")
    assert missing["error_kind"] == "not_found"
    status = life_query("status", context=ctx)
    assert status["total"] == 6
    assert format_life_query(status) == status["reply"]
    assert format_life_query({"ok": False, "error": "x"}) == "x"
    assert format_life_query(None) == "life: no result"


def test_corrupt_garbage_symlink_and_ambiguous(tmp_path):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store = data / "life.sqlite"
    store.write_bytes(b"not sqlite secret")
    status = life_query("status", context=ctx)
    assert status["ok"] and status["store_corrupt"] is True
    assert status["total"] is None
    assert "damaged" in status["reply"]
    assert "secret" not in json.dumps(status)
    listed = life_query("list", context=ctx)
    assert listed["ok"] is False
    assert listed["error_kind"] == "unavailable"
    # Reads never overwrite the damaged bytes.
    assert store.read_bytes() == b"not sqlite secret"
    out = life_query("add", context=ctx, text="Fresh start")
    assert out["ok"] and out["quarantined"].startswith(
        "life.sqlite.corrupt-")
    assert (data / out["quarantined"]).read_bytes() == \
        b"not sqlite secret"
    assert life_query("list", context=ctx)["total"] == 1
    # Garbage rows drop + count; valid rows survive uncoerced.
    conn = sqlite3.connect(store)
    rows = [
        ("good00000001", "journal", "note", "good", 10.0, "", 1, 10.0),
        ("good00000002", "journal", "note", "also good", 20.0, "", 0,
         20.0),
        ("badts0000001", "journal", "note", "bad ts", "soon", "", 1,
         10.0),
        ("badpriv00001", "journal", "note", "bad priv", 10.0, "",
         "false", 10.0),
        ("", "journal", "note", "no id", 10.0, "", 1, 10.0),
        ("badtext00001", "journal", "note", b"\x00\xff", 10.0, "", 1, 10.0),
    ]
    conn.executemany(
        "INSERT INTO life_events VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    status = life_query("status", context=ctx)
    assert status["total"] == 3  # fresh + 2 good
    assert status["dropped_rows"] == 4
    assert "dropped and counted" in status["reply"]
    # Ambiguous prefix refuses; it never picks one silently.
    amb = life_query("show", context=ctx, event_id="good0000000")
    assert amb["ok"] is False and amb["error_kind"] == "refused"
    # Symlinked store refuses, target untouched.
    target = tmp_path / "elsewhere.sqlite"
    target.write_bytes(b"target bytes")
    store.unlink()
    store.symlink_to(target)
    out = life_query("status", context=ctx)
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    out = life_query("add", context=ctx, text="nope")
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert target.read_bytes() == b"target bytes"


def test_organ_root_fixes_direct(tmp_path, monkeypatch):
    archive = LifeArchive(":memory:")
    with pytest.raises(ValueError):
        archive.record_event(42, "k", "t", owner=True)
    with pytest.raises(ValueError):
        archive.record_event("s", "k", ["t"], owner=True)
    with pytest.raises(ValueError):
        archive.record_event("s", "k", "t", private="false",
                             owner=True)
    with pytest.raises(ValueError):
        archive.record_event("s", "k", "t", ts=float("inf"),
                             owner=True)
    with pytest.raises(ValueError):
        archive.search("  ", owner=True)
    with pytest.raises(ValueError):
        archive.timeline(limit=True, owner=True)
    with pytest.raises(ValueError):
        archive.timeline(limit=-1, owner=True)
    # Blank kind/source on add fall back to configured defaults,
    # never crash the archive with an empty required field.
    svc = LifeService(LifeArchive(":memory:"))
    event = svc.add("hello", kind="  ", source=" ")
    assert event["kind"] == "event" and event["source"] == "chat"
    with pytest.raises(ValueError):
        svc.list(limit=-1)
    with pytest.raises(ValueError):
        svc.list(limit=1.5)
    # Invalid env cap never launders/widens.
    for raw in ("1.9", "inf", "-3", "false"):
        monkeypatch.setenv("NM_LIFE_MAX_RESULTS", raw)
        assert svc.status()["config"]["max_results"] == 0
    monkeypatch.setenv("NM_LIFE_MAX_RESULTS", "2")
    assert svc.status()["config"]["max_results"] == 2


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_life(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 9
    status, _, body = call("GET", {"action": "status"})
    assert json.loads(body)["total"] == 0
    assert list(tmp_path.iterdir()) == []
    status, _, body = call(
        "POST", {"action": "add", "text": "shipped it",
                 "kind": "milestone"})
    assert status == 200
    event_id = json.loads(body)["event"]["id"]
    status, _, body = call(
        "GET", {"action": "show", "event_id": event_id[:8]})
    assert json.loads(body)["event"]["id"] == event_id
    for command, src, want in (
            ("GET", {"action": "add", "text": "secret"}, 400),
            ("GET", {"action": "add"}, 400),
            ("GET", {"action": "list", "text": "secret"}, 400),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "list", "limit": "abc"}, 400),
            ("GET", {"action": "show",
                     "event_id": "nope-nope"}, 404),
            ("POST", {"action": "add", "text": ["x"]}, 400),
            ("POST", {"action": "add", "text": "x",
                      "private": "false"}, 400),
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
    _, fn = captured["life"]
    added = fn(action="add", kind="milestone",
               text="shipped the first Devon build", source="chat")
    assert added["ok"] and "recorded" in added["reply"]
    event_id = added["event"]["id"]
    found = fn(action="search", query="DEVON")
    assert found["count"] == 1 and found["total"] == 1
    assert found["buttons"][0]["command"] == \
        f"/life show {event_id}"
    assert fn(action="show", id=event_id[:6])["ok"]
    assert fn(action="status")["total"] == 1
    assert fn(action="delete")["ok"] is False
    bad = fn(action="add", text=["x"])
    assert bad["ok"] is False and bad["error_kind"] == "bad_input"
    bad = fn(action="status", bogus="secret")
    assert bad["ok"] is False and "secret" not in bad["error"]
    bad = fn(action="list", limit="false")
    assert bad["ok"] is False
    # ts=0 through the tool is honoured, not dropped to now.
    epoch = fn(action="add", text="epoch", ts=0)
    assert epoch["ok"] and epoch["event"]["ts"] == 0
    # CLI delegates, legacy JSON/exit kept, extra words refuse.
    from nomorals.cmdline.commands.life import _cmd_life

    def ns(action, rest, as_json=False):
        return SimpleNamespace(life_action=action, life_rest=rest,
                               json=as_json)

    assert _cmd_life(ns("status", []), _ctx(tmp_path)) == 0
    assert _cmd_life(ns("list", []), _ctx(tmp_path)) == 0
    assert "shipped the first Devon build" in capsys.readouterr().out
    assert _cmd_life(ns("add", ["note", "|", "cli", "event"]),
                     _ctx(tmp_path)) == 0
    assert _cmd_life(ns("search", ["cli"]), _ctx(tmp_path)) == 0
    assert _cmd_life(ns("list", ["0"]), _ctx(tmp_path)) == 2
    assert _cmd_life(ns("status", ["extra"]), _ctx(tmp_path)) == 2
    assert _cmd_life(ns("frobnicate", []), _ctx(tmp_path)) == 2
    # Chat plain words delegate; legacy shapes kept.
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path))
    assert "shipped the first Devon build" in host._control_life(
        "list")
    out = host._control_life("add milestone | chat event")
    assert out.startswith("recorded: ")
    chat_id = out.split(":")[1].strip().split()[0]
    assert "chat event" in host._control_life(f"show {chat_id}")
    assert "no events matching" in host._control_life(
        "search zebra")
    assert "no event matching" in host._control_life("show nope")
    assert "usage:" in host._control_life("add")
    assert "usage:" in host._control_life("frobnicate")
    assert "usage:" in host._control_life("list 0")
    assert "life events:" in host._control_life("status")
    # handle_life with an injected service still delegates.
    svc = LifeService(LifeArchive(":memory:"))
    assert handle_life(service=svc, action="add",
                       text="injected")["ok"]
    assert handle_life(service=svc, action="list")["count"] == 1
