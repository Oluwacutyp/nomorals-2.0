"""Wave 230: profiles parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.profiles.query import (
    PROFILES_QUERY_ACTIONS, profiles_is_write, profiles_query)
from nomorals.storage.db import Database


def _ctx(tmp_path, db=None):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)), db=db)


def _db():
    db = Database(":memory:")
    db.migrate()
    return db


def test_catalogue_missing_store_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = profiles_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(PROFILES_QUERY_ACTIONS) == 23
    names = []
    for offset in range(0, 23, 5):
        page = profiles_query("actions", context=ctx, limit=5,
                              offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(PROFILES_QUERY_ACTIONS)
    for write in ("create", "update", "set", "delete", "switch",
                  "switch_many", "import"):
        assert profiles_is_write(write)
    assert not profiles_is_write("list")
    assert not profiles_is_write(42)
    status = profiles_query("status", context=ctx)
    assert status["ok"] and status["profiles_total"] == 2
    assert status["ready"] is False
    assert status["active_profile_id"] == "owner"
    listed = profiles_query("list", context=ctx, limit=1)
    assert listed["count"] == 1 and listed["total"] == 2
    assert listed["has_more"] is True
    page2 = profiles_query("list", context=ctx, limit=1, offset=1)
    assert page2["profiles"][0]["id"] == "devon"
    assert profiles_query("capabilities", context=ctx)[
        "capability_invariant"] is True
    assert profiles_query("health", context=ctx)["ok"]
    assert profiles_query("doctor", context=ctx)["ok"]
    missing = profiles_query("show", context=ctx, ref="noscope")
    assert missing["error_kind"] == "not_found"
    assert "noscope" not in missing["error"]
    # Reads created nothing — no data/, no family/, no db.
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert profiles_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert profiles_query("home")["home"] == str(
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
        ("list", {"kind": "bogus"}),
        ("list", {"name": "x"}),
        ("search", {"query": "  "}),
        ("create", {"name": "X", "fallback_chain": "alpha"}),
        ("create", {"name": "X", "fallback_chain": [42]}),
        ("create", {"name": 42}),
        ("create", {"name": "X", "kind": "owner"}),
        ("create", {"name": "X", "kind": "member"}),
        ("create", {"name": "X", "locale": "not a locale!"}),
        ("create", {"name": "X", "timezone": "Nowhere/Secret"}),
        ("update", {"ref": "owner"}),
        ("set", {"ref": "owner", "field": "bogus", "value": "x"}),
        ("set", {"ref": "owner", "field": "fallback_chain",
                 "value": "alpha"}),
        ("delete", {"ref": "owner"}),
        ("delete", {"ref": "owner", "confirm": "false"}),
        ("switch", {"ref": "devon"}),
        ("switch_many", {"switches": "chat:devon"}),
        ("switch_many", {"switches": [{"chat_key": "c"}]}),
        ("import", {"rows": "custom:x"}),
        ("import", {"rows": [{"id": "custom:x", "name": "X"}],
                    "replace": "false"}),
        ("status", {"actor": ""}),
        ("status", {"actor": "someone-else"}),
        ("status", {"actor": 42}),
        ("status", {"chat_key": "bad\nkey"}),
    ]
    for action, fields in bad:
        out = profiles_query(action, context=ctx, **fields)
        assert not out["ok"], (action, fields, out)
        assert "secret" not in out["error"].lower() or \
            action == "create", (action, out)
    assert profiles_query("status", context=ctx, home="  ")[
        "ok"] is False
    assert profiles_query("status", context=ctx, home=42)[
        "ok"] is False
    # Nothing was touched by any refused call.
    assert list(tmp_path.iterdir()) == []


def test_write_lifecycle_and_ambiguous_refs(tmp_path):
    ctx = _ctx(tmp_path, _db())
    created = profiles_query(
        "create", context=ctx, name="Night Owl", provider="Groq",
        fallback_chain=["alpha", "beta"], verbosity="terse",
        timezone="Europe/London", locale="en_GB")
    assert created["ok"]
    pid = created["profile"]["id"]
    assert pid == "custom:night_owl"
    assert created["profile"]["settings"]["provider"] == "groq"
    profiles_query("create", context=ctx, name="Night Hawk")
    ambiguous = profiles_query("show", context=ctx, ref="night")
    assert ambiguous["error_kind"] == "refused"
    assert ambiguous["ambiguous"] and ambiguous["matches"] == 2
    assert "night" not in ambiguous["error"]
    shown = profiles_query("show", context=ctx, ref="custom:night_o")
    assert shown["profile"]["id"] == pid
    updated = profiles_query(
        "update", context=ctx, ref=pid, provider="",
        fallback_chain=[])
    assert updated["profile"]["provider"] == ""
    assert updated["profile"]["settings"].get(
        "fallback_chain") is None
    set_out = profiles_query(
        "set", context=ctx, ref=pid, field="verbosity",
        value="verbose")
    assert set_out["profile"]["verbosity"] == "verbose"
    switched = profiles_query(
        "switch", context=ctx, ref=pid, chat_key="tg:1")
    assert switched["active_profile_id"] == pid
    active = profiles_query("active", context=ctx, chat_key="tg:1")
    assert active["profile"]["id"] == pid
    other = profiles_query("active", context=ctx, chat_key="tg:2")
    assert other["profile"]["id"] == "owner"
    found = profiles_query("search", context=ctx, query="hawk")
    assert found["total"] == 1
    exported = profiles_query("export", context=ctx)
    assert exported["total"] == 4
    assert exported["member_views_excluded"] == 0
    many = profiles_query(
        "switch_many", context=ctx, switches=[
            {"chat_key": "tg:3", "profile_id": "devon"},
            {"chat_key": "tg:4", "profile_id": "custom:nope"},
            {"chat_key": "tg:5", "profile_id": "night"}])
    assert many["ok"] and many["switch_ok"] is False
    assert many["total"] == 1 and many["errors_total"] == 2
    assert "tg:3" not in json.dumps(many)
    imported = profiles_query(
        "import", context=ctx, rows=[
            {"id": "custom:imported", "name": "Imported",
             "kind": "custom"},
            {"id": "owner", "name": "Clobber", "kind": "custom"},
            {"id": "custom:bad", "name": "Bad", "kind": "custom",
             "fallback_chain": "alpha"}])
    assert imported["added"] == ["custom:imported"]
    assert imported["errors_total"] == 2
    refused = profiles_query(
        "delete", context=ctx, ref="owner", confirm=True)
    assert refused["error_kind"] == "refused"
    deleted = profiles_query(
        "delete", context=ctx, ref=pid, confirm=True)
    assert deleted["deleted"] == pid
    assert profiles_query("show", context=ctx, ref=pid)[
        "error_kind"] == "not_found"


def test_member_views_and_corrupt_settings(tmp_path):
    family = tmp_path / "family"
    (family / "ada").mkdir(parents=True)
    (family / "members.json").write_text(json.dumps({
        "ada": {"display_name": "Ada", "status": "active",
                "locale": "en_NG", "created_ts": 1.0,
                "updated_ts": 2.0}}), encoding="utf-8")
    (family / "ada" / "profile.json").write_text(json.dumps({
        "person_id": "ada", "provider": "groq",
        "fallback_chain": ["alpha"], "updated_ts": 3.0}),
        encoding="utf-8")
    ctx = _ctx(tmp_path, _db())
    listed = profiles_query("list", context=ctx, kind="member")
    assert listed["total"] == 1
    assert listed["profiles"][0]["provider"] == "groq"
    updated = profiles_query(
        "update", context=ctx, ref="ada", verbosity="terse")
    assert updated["profile"]["verbosity"] == "terse"
    renamed = profiles_query(
        "update", context=ctx, ref="ada", name="Adaeze")
    assert renamed["error_kind"] == "refused"
    created = profiles_query(
        "create", context=ctx, name="Ada", kind="member",
        person_id="ada", timezone="Africa/Lagos")
    assert created["profile"]["timezone"] == "Africa/Lagos"
    assert created["profile"]["provider"] == "groq"  # merged
    # Corrupt member settings: named, never read as empty and
    # never clobbered by the next write.
    (family / "ada" / "profile.json").write_text(
        "{corrupt-secret", encoding="utf-8")
    out = profiles_query("list", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "secret" not in out["error"]
    out = profiles_query(
        "update", context=ctx, ref="ada", verbosity="verbose")
    assert not out["ok"]
    assert (family / "ada" / "profile.json").read_text(
        encoding="utf-8") == "{corrupt-secret"
    # Corrupt roster likewise.
    (family / "ada" / "profile.json").write_text(
        "{}", encoding="utf-8")
    (family / "members.json").write_text("{nope", encoding="utf-8")
    out = profiles_query("list", context=ctx)
    assert not out["ok"] and "roster is corrupt" in out["error"]


def test_corrupt_symlink_and_backup_recovery(tmp_path):
    ctx = _ctx(tmp_path)
    profiles_query("create", context=ctx, name="Focus")
    store = tmp_path / "data" / "profiles.json"
    backup = tmp_path / "data" / "profiles.json.bak"
    assert store.exists() and backup.exists()
    # Corrupt main, good mirror: recovered, named in status.
    store.write_text("{corrupt", encoding="utf-8")
    status = profiles_query("status", context=ctx)
    assert status["ok"] and status["recovered_from_backup"]
    assert profiles_query("show", context=ctx,
                          ref="custom:focus")["ok"]
    # Garbage row is corruption, not a silently smaller store.
    payload = json.loads(store.read_text(encoding="utf-8"))
    payload["profiles"]["custom:bad"] = {
        "id": "custom:bad", "name": "Bad", "kind": "custom",
        "fallback_chain": "alpha"}
    store.write_text(json.dumps(payload), encoding="utf-8")
    backup.write_text("{also corrupt", encoding="utf-8")
    out = profiles_query("list", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert out["quarantine"] == "profiles.json.corrupt"
    assert (tmp_path / "data" / "profiles.json.corrupt").exists()
    # Still named on the next load — never a silent empty store,
    # and writes refuse over the quarantined bytes.
    out = profiles_query("create", context=ctx, name="New")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    doctor = profiles_query("doctor", context=ctx)
    assert doctor["ok"] and doctor["status_text"] == "degraded"
    assert str(tmp_path) not in json.dumps(doctor)
    # Symlinked store refused, target untouched.
    other = tmp_path / "other"
    (other / "data").mkdir(parents=True)
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    (other / "data" / "profiles.json").symlink_to(target)
    out = profiles_query("list", context=_ctx(other))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"


def test_surfaces_delegate_legacy_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    db = _db()
    ctx = _ctx(tmp_path, db)
    # Brain tool.
    from nomorals.tools.profile_standalone import handle_profile

    assert handle_profile(ctx, action="status")[
        "active_profile_id"] == "owner"
    created = handle_profile(ctx, action="create", name="NightOwl",
                             provider="groq")
    assert created["ok"]
    assert created["profile"]["id"] == "custom:nightowl"
    assert "buttons" in created and "NightOwl" in created["reply"]
    switched = handle_profile(ctx, action="switch",
                              chat_key="telegram:9",
                              profile_id="custom:nightowl")
    assert switched["active_profile_id"] == "custom:nightowl"
    assert not handle_profile(ctx, action="switch",
                              chat_key="telegram:9",
                              profile_id="custom:nope")["ok"]
    assert not handle_profile(ctx, action="create", name="X",
                              actor="someone-else")["ok"]
    assert "owner-context" in handle_profile(
        ctx, action="create", name="X",
        actor="someone-else")["error"]
    assert not handle_profile(ctx, action="create", name="X",
                              actor="")["ok"]
    assert not handle_profile(ctx, action=42)["ok"]
    assert handle_profile(ctx, action="search",
                          query="night")["count"] == 1
    # Department/registry tool.
    from nomorals.profiles.tools import run_profiles_tool

    home = str(tmp_path)
    assert run_profiles_tool("list", home=home)["count"] >= 3
    assert run_profiles_tool(
        "update", home=home, profile_id="custom:nightowl",
        provider="alpha")["profile"]["provider"] == "alpha"
    assert run_profiles_tool("search", home=home,
                             query="alpha")["count"] == 1
    assert not run_profiles_tool("bogus-secret", home=home)["ok"]
    assert "bogus-secret" not in str(
        run_profiles_tool("bogus-secret", home=home))
    assert not run_profiles_tool(42, home=home)["ok"]
    assert not run_profiles_tool(
        "import", home=home, rows=[], replace="false")["ok"]
    # CLI.
    import argparse

    from nomorals.cmdline.commands.profile import _cmd_profile

    args = argparse.Namespace(profile_action="create",
                              profile_rest=["Cli", "Owl"],
                              chat="", json=False)
    assert _cmd_profile(args, ctx) == 0
    args = argparse.Namespace(profile_action="search",
                              profile_rest=["cli"], chat="",
                              json=True)
    assert _cmd_profile(args, ctx) == 0
    args = argparse.Namespace(
        profile_action="set",
        profile_rest=["custom:cli", "verbosity", "terse"],
        chat="", json=False)
    assert _cmd_profile(args, ctx) == 0
    args = argparse.Namespace(profile_action="bogus",
                              profile_rest=[], chat="", json=False)
    assert _cmd_profile(args, ctx) == 2
    # Chat board (Telegram + WhatsApp share this handler).
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = ctx
    assert "custom:nightowl" in host._control_profile("list")
    assert "NightOwl" in host._control_profile(
        "show", chat_key="telegram:9")
    assert "profiles:" in host._control_profile(
        "status", chat_key="telegram:9")
    assert "NightOwl" in host._control_profile("search night")
    assert "usage:" in host._control_profile("frobnicate")
    assert "no profile" in host._control_profile(
        "switch custom:nope", chat_key="telegram:9")
    out = host._control_profile("create ChatOwl provider=groq")
    assert "custom:chatowl" in out
    out = host._control_profile(
        "update custom:chatowl verbosity=verbose")
    assert "verbose" in out
    out = host._control_profile("actions")
    assert "switch_many" in out


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_profiles(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["profiles_total"] == 2
    assert payload["ready"] is False
    assert list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in body.decode()
    for command, src, want in (
            ("GET", {"action": "create", "name": "Secret"}, 400),
            ("GET", {"action": "switch", "ref": "devon",
                     "chat_key": "tg:secret"}, 400),
            ("GET", {"action": "active",
                     "chat_key": "tg:secret"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "ref": "noscope"}, 404),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "list", "limit": "false"}, 400),
            ("POST", {"action": "create", "name": "X",
                      "fallback_chain": "alpha"}, 400),
            ("POST", {"action": "delete", "ref": "owner",
                      "confirm": "false"}, 400),
            ("POST", {"action": "import", "rows": [],
                      "replace": "false"}, 400),
            ("POST", {"action": "switch_many",
                      "switches": "tg:devon"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value).lower()
    status, _ctype, body = call(
        "POST", {"action": "create", "name": "Night Owl",
                 "provider": "groq"})
    assert status == 200
    payload = json.loads(body)
    assert payload["profile"]["id"] == "custom:night_owl"
    assert "person_id" not in json.dumps(payload)
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "POST", {"action": "switch", "ref": "custom:night_owl",
                 "chat_key": "tg:1"})
    assert status == 200
    assert json.loads(body)["active_profile_id"] == \
        "custom:night_owl"
    assert "tg:1" not in body.decode()
    status, _ctype, body = call(
        "GET", {"action": "list", "limit": "1"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] == 3
