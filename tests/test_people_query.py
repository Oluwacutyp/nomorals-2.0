"""Wave 232: people parity composition."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.people.query import (
    PEOPLE_QUERY_ACTIONS, people_is_write, people_query)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_missing_store_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = people_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(PEOPLE_QUERY_ACTIONS) == 31
    names = []
    for offset in range(0, 31, 5):
        page = people_query("actions", context=ctx, limit=5,
                            offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(PEOPLE_QUERY_ACTIONS)
    for write in ("add", "note", "link", "gift", "obligation",
                  "obligation_status", "merge", "import",
                  "export"):
        assert people_is_write(write)
    assert not people_is_write("list")
    assert not people_is_write(42)
    status = people_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert status["ready"] is False
    assert people_query("list", context=ctx)["total"] == 0
    assert people_query("capabilities", context=ctx)["ok"]
    assert people_query("config", context=ctx)["config"][
        "reconnect_days"] == 30.0
    assert people_query("health", context=ctx)["ok"]
    assert people_query("doctor", context=ctx)["ok"]
    assert people_query("distribution", context=ctx)[
        "distribution"]["total"] == 0
    missing = people_query("show", context=ctx, ref="noscope")
    assert missing["error_kind"] == "not_found"
    assert "noscope" not in missing["error"]
    # Reads created nothing — no data/, no store, no WAL.
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert people_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert people_query("home")["home"] == str(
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
        ("list", {"text": "x"}),
        ("search", {"query": "  "}),
        ("add", {"name": "!!!"}),
        ("add", {"name": 42}),
        ("add", {}),
        ("note", {"ref": "ada", "text": "  "}),
        ("note", {"text": "hi"}),
        ("link", {"ref": "ada"}),
        ("gift", {"ref": "ada", "direction": "sideways-secret"}),
        ("gift", {"ref": "ada", "direction": "given",
                  "value_minor": -1}),
        ("gift", {"ref": "ada", "direction": "given",
                  "value_minor": True}),
        ("obligation", {"ref": "ada"}),
        ("obligation_status", {"obligation_id": 0,
                               "status": "done"}),
        ("obligation_status", {"obligation_id": 1}),
        ("merge", {"keep_id": "a", "merge_id": "b"}),
        ("merge", {"keep_id": "a", "merge_id": "b",
                   "confirm": "false"}),
        ("merge", {"keep_id": "a", "merge_id": "a",
                   "confirm": True}),
        ("import", {"rows": "ada"}),
        ("import", {"rows": [{"person_id": "ada",
                              "notes": "bare-secret"}]}),
        ("import", {"rows": [{"notes": []}]}),
        ("neighbours", {"ref": "ada", "depth": -1}),
        ("neighbours", {"ref": "ada", "depth": True}),
        ("reconnect", {"days": "false"}),
        ("reconnect", {"min_closeness": -0.5}),
        ("status", {"actor": ""}),
        ("status", {"actor": "someone-else"}),
        ("status", {"actor": 42}),
    ]
    for action, fields in bad:
        out = people_query(action, context=ctx, **fields)
        assert not out["ok"], (action, fields, out)
        assert "secret" not in out["error"].lower(), (action, out)
    assert people_query("status", context=ctx, home="  ")[
        "ok"] is False
    assert people_query("status", context=ctx, home=42)[
        "ok"] is False
    assert list(tmp_path.iterdir()) == []


def test_write_lifecycle_and_ambiguous_refs(tmp_path):
    ctx = _ctx(tmp_path)
    ada = people_query("add", context=ctx, name="Ada Lovelace")
    assert ada["ok"]
    assert ada["person"]["person_id"] == "ada_lovelace"
    people_query("add", context=ctx, name="Adaeze Obi")
    people_query("add", context=ctx, name="Grace Hopper")
    # Same display name, distinct person: -2, never merged.
    twin = people_query("add", context=ctx, name="Ada Lovelace",
                        person_id="ada_lovelace-2")
    assert twin["person"]["person_id"] == "ada_lovelace-2"
    ambiguous = people_query("show", context=ctx,
                             ref="Ada Lovelace")
    assert ambiguous["error_kind"] == "refused"
    assert ambiguous["ambiguous"] and ambiguous["matches"] == 2
    assert "Ada Lovelace" not in ambiguous["error"]
    ambiguous = people_query("show", context=ctx, ref="ada")
    assert ambiguous["ambiguous"] and ambiguous["matches"] >= 2
    noted = people_query("note", context=ctx, ref="ada_lovelace",
                         text="likes analytical engines")
    assert noted["ok"] and noted["note_id"] >= 1
    shown = people_query("show", context=ctx, ref="ada_lovelace")
    assert shown["person"]["notes"] == [
        "likes analytical engines"]
    assert shown["person"]["notes_total"] == 1
    linked = people_query(
        "link", context=ctx, ref="ada_lovelace",
        other_ref="Grace Hopper", kind="friend")
    assert linked["ok"] and linked["link_id"] >= 1
    graph = people_query("graph", context=ctx)
    assert graph["nodes"] == 4 and graph["total"] == 1
    neighbours = people_query(
        "neighbours", context=ctx, ref="ada_lovelace", depth=1)
    assert neighbours["total"] == 1
    path = people_query(
        "path", context=ctx, ref="ada_lovelace",
        other_ref="grace_hopper")
    assert path["path"] == ["ada_lovelace", "grace_hopper"]
    no_path = people_query(
        "path", context=ctx, ref="ada_lovelace",
        other_ref="adaeze_obi")
    assert no_path["error_kind"] == "not_found"
    gift = people_query(
        "gift", context=ctx, ref="grace_hopper",
        description="compiler book", direction="given",
        value_minor=0, currency="USD")
    assert gift["ok"]
    obligation = people_query(
        "obligation", context=ctx, ref="grace_hopper",
        what="return the book", deadline="2030-01-01")
    assert obligation["ok"]
    done = people_query(
        "obligation_status", context=ctx,
        obligation_id=obligation["obligation_id"],
        status="done")
    assert done["obligation"]["status"] == "done"
    missing_obligation = people_query(
        "obligation_status", context=ctx, obligation_id=9999,
        status="done")
    assert missing_obligation["error_kind"] == "not_found"
    listed = people_query("list", context=ctx, limit=2)
    assert listed["count"] == 2 and listed["total"] == 4
    assert listed["has_more"] is True
    found = people_query("search", context=ctx, query="engines")
    assert found["total"] == 1
    closeness = people_query("closeness", context=ctx)
    assert closeness["total"] == 4
    one = people_query("closeness", context=ctx,
                       ref="ada_lovelace")
    assert one["person"]["person_id"] == "ada_lovelace"
    duplicates = people_query("duplicates", context=ctx)
    assert duplicates["total"] >= 1
    exported = people_query("export", context=ctx)
    assert exported["total"] == 4
    merged = people_query(
        "merge", context=ctx, keep_id="ada_lovelace",
        merge_id="ada_lovelace-2", confirm=True)
    assert merged["ok"] and merged["merged_id"] == \
        "ada_lovelace-2"
    imported = people_query(
        "import", context=ctx, rows=[
            {"person_id": "new_person",
             "display_name": "New Person",
             "notes": ["imported note"]},
            {"person_id": "ada_lovelace",
             "display_name": "Ada Lovelace", "notes": []}])
    assert imported["ok"] and imported["inserted"] == 1
    assert people_query("status", context=ctx)["total"] == 5


def test_corrupt_symlink_and_garbage_rows(tmp_path):
    ctx = _ctx(tmp_path)
    people_query("add", context=ctx, name="Ada Lovelace")
    store = tmp_path / "data" / "people.sqlite"
    assert store.exists()
    # Garbage row inside a sound file is corruption, quarantined
    # by name, never a silently smaller spine.
    conn = sqlite3.connect(str(store))
    conn.execute(
        "UPDATE persons SET closeness = 'bogus-secret' "
        "WHERE person_id = 'ada_lovelace'")
    conn.commit()
    conn.close()
    out = people_query("list", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "secret" not in out["error"]
    assert out["quarantine"] == "people.sqlite.corrupt"
    assert (tmp_path / "data" / "people.sqlite.corrupt").exists()
    out = people_query("add", context=ctx, name="New Person")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    doctor = people_query("doctor", context=ctx)
    assert doctor["ok"] and doctor["status_text"] == "degraded"
    assert str(tmp_path) not in json.dumps(doctor)
    # Corrupt file bytes likewise.
    other = tmp_path / "other"
    (other / "data").mkdir(parents=True)
    (other / "data" / "people.sqlite").write_bytes(
        b"not a database-secret")
    out = people_query("list", context=_ctx(other))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert (other / "data" / "people.sqlite.corrupt").exists()
    # Symlinked store refused, target untouched.
    third = tmp_path / "third"
    (third / "data").mkdir(parents=True)
    target = tmp_path / "target.sqlite"
    target.write_bytes(b"{}")
    (third / "data" / "people.sqlite").symlink_to(target)
    out = people_query("list", context=_ctx(third))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert target.read_bytes() == b"{}"


def test_surfaces_delegate_legacy_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ctx = _ctx(tmp_path)
    # Brain tool.
    from nomorals.tools.people_standalone import handle_people

    added = handle_people(ctx, action="add", name="Ada Lovelace")
    assert added["ok"]
    assert added["person"]["person_id"] == "ada_lovelace"
    noted = handle_people(ctx, action="note", name="Ada Lovelace",
                          text="likes engines")
    assert noted["ok"] and noted["note_id"] >= 1
    shown = handle_people(ctx, action="show", name="Ada")
    assert shown["ok"]
    assert "likes engines" in shown["reply"]
    assert handle_people(ctx, action="list")["count"] == 1
    assert handle_people(
        ctx, action="search", query="engines")["count"] == 1
    ranking = handle_people(ctx, action="closeness")
    assert ranking["ok"] and len(ranking["ranking"]) == 1
    status = handle_people(ctx, action="status")
    assert status["total"] == 1
    missing = handle_people(ctx, action="show", name="Nobody")
    assert not missing["ok"]
    assert "no one matching" in missing["error"]
    assert not handle_people(ctx, action="frobnicate")["ok"]
    assert not handle_people(ctx, action=42)["ok"]
    assert not handle_people(ctx, action="list",
                             limit="false")["ok"]
    assert not handle_people(ctx, action="list",
                             actor="someone-else")["ok"]
    # Department tool.
    from nomorals.people.tools import run_people_tool

    home = str(tmp_path)
    assert run_people_tool("list", home=home)["count"] == 1
    assert run_people_tool("status", home=home)["total"] == 1
    assert run_people_tool(
        "distribution", home=home)["total"] == 1
    assert run_people_tool("doctor", home=home)["ok"]
    assert not run_people_tool("bogus-secret", home=home)["ok"]
    assert "bogus-secret" not in str(
        run_people_tool("bogus-secret", home=home))
    assert not run_people_tool(42, home=home)["ok"]
    assert run_people_tool(
        "add", home=home, name="Grace Hopper")["ok"]
    assert run_people_tool("export", home=home)["count"] == 2
    # CLI.
    import argparse

    from nomorals.cmdline.commands.people import _cmd_people

    args = argparse.Namespace(people_action="add",
                              people_rest=["Edsger", "Dijkstra"],
                              json=False)
    assert _cmd_people(args, ctx) == 0
    args = argparse.Namespace(people_action="search",
                              people_rest=["edsger"], json=True)
    assert _cmd_people(args, ctx) == 0
    args = argparse.Namespace(people_action="actions",
                              people_rest=[], json=False)
    assert _cmd_people(args, ctx) == 0
    args = argparse.Namespace(people_action="bogus",
                              people_rest=[], json=False)
    assert _cmd_people(args, ctx) == 2
    # Chat board (Telegram + WhatsApp share this handler).
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = ctx
    assert "Ada Lovelace" in host._control_people("list")
    assert "ada_lovelace" in host._control_people(
        "show Ada Lovelace")
    assert "likes engines" in host._control_people(
        "show Ada Lovelace")
    assert host._control_people("status").startswith("people:")
    assert "export" in host._control_people("actions")
    assert "Grace" in host._control_people("search grace")
    out = host._control_people("add Katherine Johnson")
    assert out.startswith("added Katherine Johnson")
    out = host._control_people("note Katherine orbital mechanics")
    assert out.startswith("noted on Katherine Johnson")
    assert "no one matching" in host._control_people(
        "show Nobody")
    assert "usage:" in host._control_people("frobnicate")


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_people(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["total"] == 0
    assert payload["ready"] is False
    assert list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in body.decode()
    for command, src, want in (
            ("GET", {"action": "add", "name": "Secret"}, 400),
            ("GET", {"action": "export"}, 400),
            ("GET", {"action": "list", "text": "secret"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "ref": "noscope"}, 404),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "list", "limit": "false"}, 400),
            ("GET", {"action": "neighbours", "ref": "ada",
                     "depth": "false"}, 400),
            ("POST", {"action": "merge", "keep_id": "a",
                      "merge_id": "b", "confirm": "false"}, 400),
            ("POST", {"action": "import", "rows": "ada"}, 400),
            ("POST", {"action": "gift", "ref": "ada",
                      "direction": "sideways-secret"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value).lower()
    status, _ctype, body = call(
        "POST", {"action": "add", "name": "Ada Lovelace"})
    assert status == 200
    payload = json.loads(body)
    assert payload["person"]["person_id"] == "ada_lovelace"
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "POST", {"action": "note", "ref": "ada_lovelace",
                 "text": "private-note-secret"})
    assert status == 200
    # GET list/show never carry note content.
    status, _ctype, body = call(
        "GET", {"action": "list", "limit": "1"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] == 1
    assert "private-note-secret" not in body.decode()
    assert "notes" not in payload["people"][0]
    status, _ctype, body = call(
        "GET", {"action": "show", "ref": "ada_lovelace"})
    assert "private-note-secret" not in body.decode()
    # POST show carries the full record.
    status, _ctype, body = call(
        "POST", {"action": "show", "ref": "ada_lovelace"})
    assert "private-note-secret" in body.decode()


def test_service_sibling_root_fixes(tmp_path, monkeypatch):
    from nomorals.people.service import (
        PeopleService, default_db_path, people_config)
    from nomorals.people.store import PersonStore

    monkeypatch.setenv("NM_HOME", "  ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ctx = SimpleNamespace(settings=SimpleNamespace(home_path="  "))
    path = default_db_path(ctx)
    assert str(path).endswith(".nomorals/data/people.sqlite")
    monkeypatch.setenv("NM_PEOPLE_RECONNECT_DAYS", "nan")
    assert people_config()["reconnect_days"] == 30.0
    store = PersonStore(":memory:")
    svc = PeopleService(store)
    with pytest.raises(ValueError):
        svc.list(limit=-1)
    with pytest.raises(ValueError):
        svc.add(42)
    with pytest.raises(ValueError):
        svc.note("ada", "  ")
    with pytest.raises(ValueError):
        store.top_contacts(limit=0)
    with pytest.raises(ValueError):
        store.top_contacts(limit=-1)
    with pytest.raises(ValueError):
        store.import_rows("ada")
    with pytest.raises(ValueError):
        store.import_record({"person_id": "ada",
                             "notes": "bare string"})
    person = svc.add("Ada Lovelace")
    with pytest.raises(ValueError):
        store.record_inbound(person["person_id"], warm="false")
    with pytest.raises(ValueError):
        store.record_outbound(person["person_id"],
                              owner_initiated="false")
    with pytest.raises(ValueError) as caught:
        store.add_gift(person["person_id"], "book",
                       "sideways-secret")
    assert "secret" not in str(caught.value)
    with pytest.raises(PermissionError):
        target = tmp_path / "target.sqlite"
        target.write_bytes(b"{}")
        link = tmp_path / "people.sqlite"
        link.symlink_to(target)
        PersonStore(link)
    assert Path(target).read_bytes() == b"{}"
