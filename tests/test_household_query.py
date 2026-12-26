"""Wave 226: household parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.family.registry import family_registry
from nomorals.household.service import (
    HouseholdService, handle_household_command)
from nomorals.tools.household_standalone import (
    HOUSEHOLD_QUERY_ACTIONS, household_is_write, household_query,
    household_tool, register)


@pytest.fixture()
def root(tmp_path):
    reg = family_registry(tmp_path / "family")
    for pid, name, role in [("owner1", "Owner", "owner"),
                            ("ada", "Adaeze", "adult"),
                            ("kid", "Kid", "teen")]:
        reg.call("family_person_add", actor_id="owner1",
                 actor_role="owner", person_id=pid,
                 display_name=name, role=role)
    return tmp_path / "family"


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_missing_household_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = household_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(HOUSEHOLD_QUERY_ACTIONS) == 14
    names = []
    for offset in range(0, 14, 5):
        page = household_query("actions", context=ctx, limit=5,
                               offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(HOUSEHOLD_QUERY_ACTIONS)
    for write in ("add", "done", "reopen", "cancel"):
        assert household_is_write(write)
    assert not household_is_write("status")
    assert not household_is_write(42)
    status = household_query("status", context=ctx)
    assert status["ok"] and status["ready"] is False
    assert "root" not in status["status"]
    read = household_query("commitments", context=ctx)
    assert not read["ok"] and read["error_kind"] == "unavailable"
    write = household_query("add", context=ctx, kind="asset",
                            name="Car")
    assert not write["ok"]
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert household_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert household_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="delete"),
        dict(action="actions", limit=0),
        dict(action="actions", limit=True),
        dict(action="status", what="x"),
        dict(action="add", kind="spaceship", name="x"),
        dict(action="add", kind="asset"),
        dict(action="add", kind="calendar", title="x"),
        dict(action="add", kind="asset", name="x", due=1),
        dict(action="add", kind="commitment", what="x",
             due="wheneverish"),
        dict(action="add", kind="commitment", what="x",
             due=float("nan")),
        dict(action="search"),
        dict(action="visible"),
        dict(action="done"),
        dict(action="home", home=" "),
        dict(action="status", root=""),
    ]
    for kwargs in bad:
        out = household_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
    assert list(tmp_path.iterdir()) == []


def test_add_list_search_done_paged(tmp_path, root):
    ctx = _ctx(tmp_path)
    first = household_query(
        "add", context=ctx, kind="commitment", what="Pay rent",
        owner_person="ada", due=0)  # 0 is a real instant
    assert first["ok"] and first["added"]["due"] == 0.0
    cid = first["added"]["id"]
    household_query("add", context=ctx, kind="calendar",
                    title="Dentist", when=0, person_id="kid")
    household_query("add", context=ctx, kind="asset",
                    name="Family car", owner_person="owner1")
    household_query("add", context=ctx, kind="commitment",
                    what="Buy milk")
    page1 = household_query("commitments", context=ctx, limit=1)
    page2 = household_query("commitments", context=ctx, limit=1,
                            offset=1)
    assert page1["total"] == 2 and page1["has_more"]
    assert page2["count"] == 1
    assert page1["rows"][0]["id"] != page2["rows"][0]["id"]
    found = household_query("search", context=ctx, query="dentist")
    assert found["total"] == 1
    assert found["rows"][0]["kind"] == "calendar"
    status = household_query("status", context=ctx)
    assert status["ready"] and status["members"] == 3
    assert status["commitments_open"] == 2
    done = household_query("done", context=ctx,
                           commitment_id=cid[:8])
    assert done["ok"] and done["commitment"]["status"] == "done"
    missing = household_query("done", context=ctx,
                              commitment_id="nope-nope")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert "nope-nope" not in missing["error"]
    audit = household_query("audit", context=ctx, limit=2)
    assert audit["count"] == 2 and audit["has_more"]
    members = household_query("members", context=ctx, limit=2)
    assert members["total"] == 3 and members["has_more"]


def test_owner_context_and_visibility(tmp_path, root):
    ctx = _ctx(tmp_path)
    refused = household_query("status", context=ctx, actor="kid")
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert "kid" not in refused["error"]
    svc = HouseholdService.at_root(root)
    try:
        svc.household.registry.call(
            "family_item_put", actor_id="ada", actor_role="adult",
            person_id="ada", item_id="priv1", kind="note",
            title="Diary", body="secret", visibility="private")
        # Owner audit view sees it; teen preview does not.
        owner_view = household_query("visible", context=ctx,
                                     person_id="ada")
        assert [i["id"] for i in owner_view["items"]] == ["priv1"]
        teen_view = household_query(
            "visible", service=svc, person_id="ada",
            preview_actor="kid")
        assert teen_view["items"] == []
        teen_audit = household_query(
            "audit", service=svc, preview_actor="kid")
        assert not teen_audit["ok"]
        assert teen_audit["error_kind"] == "refused"
    finally:
        svc.close()


def test_symlink_and_damaged_store(tmp_path, root):
    ctx = _ctx(tmp_path)
    db = root / "household_shared.db"
    # Materialise the shared store, then damage it.
    assert household_query("add", context=ctx, kind="asset",
                           name="Car")["ok"]
    assert db.exists()
    db.write_bytes(b"not a database at all")
    out = household_query("commitments", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert str(tmp_path) not in out["error"]
    db.unlink()
    target = tmp_path / "elsewhere.db"
    target.write_bytes(b"x")
    db.symlink_to(target)
    refused = household_query("status", context=ctx)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"


def test_surfaces_delegate_legacy_shapes(tmp_path, root):
    svc = HouseholdService.at_root(root)
    try:
        out = handle_household_command(
            "add commitment Buy milk | ada | 2030-01-02", svc)
        assert "Buy milk" in out
        assert "Buy milk" in handle_household_command(
            "commitments", svc)
        assert "Buy milk" in handle_household_command(
            "search milk", svc)
        assert "whole number" in handle_household_command(
            "audit many", svc)
        assert "refused" in handle_household_command(
            "as kid audit", svc)
        assert handle_household_command(42, svc)
    finally:
        svc.close()
    added = household_tool(
        "add", {"root": str(root), "kind": "commitment",
                "what": "Tool task", "due": 0})
    assert added["added"]["due"] == 0.0
    assert household_tool("list", {"root": str(root)})["total"] >= 1
    assert household_tool("status", {"root": str(root)})["ready"]
    with pytest.raises(PermissionError):
        household_tool("status", {"root": str(root),
                                  "actor": "kid"})
    with pytest.raises(ValueError):
        household_tool("status", {"root": str(root), "bogus": 1})
    assert register is not None


def test_endpoint_get_post_only(tmp_path, root, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_HOUSEHOLD_ROOT", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_household(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    assert json.loads(body)["ready"] is True
    for command, src, want in (
            ("GET", {"action": "add", "kind": "asset",
                     "name": "secret"}, 400),
            ("GET", {"action": "done",
                     "commitment_id": "x"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "status", "actor": "kid"}, 403),
            ("GET", {"action": "done",
                     "commitment_id": "nope"}, 400),
            ("POST", {"action": "add", "kind": "asset",
                      "name": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)
    status, _ctype, body = call(
        "POST", {"action": "add", "kind": "asset",
                 "name": "Family car"})
    assert status == 200
    assert json.loads(body)["added"]["name"] == "Family car"
    status, _ctype, body = call(
        "GET", {"action": "assets", "limit": "1"})
    assert json.loads(body)["total"] == 1
    assert os.environ["NM_HOME"] == str(tmp_path)
