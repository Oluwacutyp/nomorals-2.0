"""Wave 234: family parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.family.query import (
    FAMILY_QUERY_ACTIONS, family_is_write, family_query)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _household(tmp_path):
    ctx = _ctx(tmp_path)
    assert family_query("add", context=ctx, person_id="ada",
                        name="Ada Owner", role="owner")["ok"]
    assert family_query("add", context=ctx, person_id="bola",
                        name="Bola Adult", role="adult")["ok"]
    assert family_query("add", context=ctx, person_id="chidi",
                        name="Chidi Child", role="child")["ok"]
    return ctx


def test_catalogue_missing_root_creates_nothing(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = family_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(FAMILY_QUERY_ACTIONS) == 31
    names = []
    for offset in range(0, 31, 5):
        page = family_query("actions", context=ctx, limit=5,
                            offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(FAMILY_QUERY_ACTIONS)
    for write in ("add", "revoke", "role", "item_add",
                  "item_share", "item_delete", "check",
                  "safety_set", "export"):
        assert family_is_write(write)
    assert not family_is_write("list")
    assert not family_is_write(42)
    status = family_query("status", context=ctx)
    assert status["ok"] and status["ready"] is False
    assert status["total"] == 0
    assert family_query("list", context=ctx)["total"] == 0
    assert family_query("policy", context=ctx)["ok"]
    assert family_query("locales", context=ctx)["ok"]
    assert family_query("board", context=ctx)["total"] == 0
    missing = family_query("show", context=ctx, person_id="noscope")
    assert missing["error_kind"] == "not_found"
    assert "noscope" not in missing["error"]
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert family_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert family_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_root_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        (42, {}), ("bogus-secret", {}),
        ("list", {"limit": 0}), ("list", {"limit": True}),
        ("list", {"offset": -1}), ("list", {"text": "x"}),
        ("list", {"include_revoked": "false"}),
        ("add", {"person_id": "../escape", "name": "X"}),
        ("add", {"person_id": "members.json", "name": "X"}),
        ("add", {"person_id": "ada"}),
        ("add", {"person_id": "ada", "name": "Ada",
                 "role": "superuser-secret"}),
        ("revoke", {"person_id": "ada"}),
        ("revoke", {"person_id": "ada", "confirm": "false"}),
        ("item_add", {"person_id": "ada", "kind": "note"}),
        ("item_add", {"person_id": "ada", "kind": "note",
                      "title": "t", "visibility": "public-secret"}),
        ("check", {"text": "hi", "role": "bogus"}),
        ("safety_set", {"enabled": "false"}),
        ("safety_set", {"extra_terms": "bare-string"}),
        ("safety_set", {"child_mode": "strict-secret"}),
        ("export", {"scope": "everywhere-secret"}),
        ("search", {}),
        ("status", {"actor": "mallory"}),
        ("status", {"home": "  "}),
    ]
    for action, kw in bad:
        out = family_query(action, context=ctx, **kw)
        assert not out["ok"], (action, kw)
        assert "secret" not in out["error"]
        assert "mallory" not in out["error"]
    assert list(tmp_path.iterdir()) == []


def test_household_roundtrip_privacy_and_board(tmp_path):
    ctx = _household(tmp_path)
    listed = family_query("list", context=ctx, limit=2)
    assert listed["count"] == 2 and listed["total"] == 3
    assert listed["has_more"] is True
    shown = family_query("show", context=ctx, person_id="bola")
    assert shown["member"]["display_name"] == "Bola Adult"
    priv = family_query("item_add", context=ctx, person_id="bola",
                        kind="note", title="private-title",
                        body="private-body-secret")
    assert priv["ok"]
    shared = family_query("item_add", context=ctx,
                          person_id="bola", kind="note",
                          title="shared-title",
                          visibility="shared")
    assert shared["ok"]
    board = family_query("board", context=ctx)
    titles = [i["title"] for i in board["items"]]
    assert titles == ["shared-title"]
    # Peer actor cannot see bola's private item.
    peer_items = family_query("items", context=ctx,
                              person_id="bola", actor_id="chidi")
    assert [i["title"] for i in peer_items["items"]] == [
        "shared-title"]
    owner_items = family_query("items", context=ctx,
                               person_id="bola")
    assert len(owner_items["items"]) == 2
    audit = family_query("audit", context=ctx, limit=2)
    assert audit["ok"] and audit["total"] >= 3
    denied = family_query("audit", context=ctx, actor_id="bola")
    assert denied["error_kind"] == "refused"
    digests = family_query("digests", context=ctx)
    assert digests["ok"] and digests["total"] == 3


def test_safety_owner_config_only(tmp_path):
    ctx = _household(tmp_path)
    cfg = family_query("safety", context=ctx)
    assert cfg["ok"] and "source" in cfg["safety"]
    # Owner disables entirely: child check passes unchanged.
    off = family_query("safety_set", context=ctx, enabled=False)
    assert off["ok"] and off["safety"]["enabled"] is False
    checked = family_query("check", context=ctx, role="child",
                           text="anything at all")
    assert checked["ok"] and checked["check"]["allowed"] is True
    # Non-owner cannot change it.
    denied = family_query("safety_set", context=ctx,
                          actor_id="bola", enabled=True)
    assert denied["error_kind"] == "refused"
    on = family_query("safety_set", context=ctx, enabled=True,
                      child_mode="off", teen_mode="off")
    assert on["ok"]


def test_role_revoke_last_owner_and_export(tmp_path):
    ctx = _household(tmp_path)
    changed = family_query("role", context=ctx, person_id="bola",
                           role="teen")
    assert changed["member"]["role"] == "teen"
    last = family_query("revoke", context=ctx, person_id="ada",
                        confirm=True)
    assert not last["ok"]  # last owner protected
    revoked = family_query("revoke", context=ctx,
                           person_id="bola", confirm=True,
                           reason="moved out")
    assert revoked["ok"]
    assert revoked["member"]["status"] == "revoked"
    gone = family_query("items", context=ctx, person_id="bola",
                        actor_id="bola")
    assert gone["error_kind"] == "refused"
    exported = family_query("export", context=ctx, scope="group")
    assert exported["ok"] and "export" in exported


def test_corrupt_and_symlink_root(tmp_path):
    ctx = _ctx(tmp_path)
    root = tmp_path / "family"
    root.mkdir()
    (root / "members.json").write_text("{not json")
    out = family_query("status", context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert (root / "members.json").read_text() == "{not json"
    assert family_query("policy", context=ctx)["ok"]
    link = tmp_path / "linkroot"
    link.symlink_to(root, target_is_directory=True)
    out = family_query("status", root=str(link))
    assert out["error_kind"] == "refused"


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    monkeypatch.delenv("NM_FAMILY_ROOT", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_family(request)

    status, _c, body = call("GET", {"action": "status"})
    assert status == 200
    assert json.loads(body)["ready"] is False
    assert str(tmp_path) not in body.decode()
    assert list(tmp_path.iterdir()) == []
    for command, src, want in (
            ("GET", {"action": "add", "person_id": "ada",
                     "name": "Secret"}, 400),
            ("GET", {"action": "export"}, 400),
            ("GET", {"action": "check", "text": "secret",
                     "role": "child"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "person_id": "noscope"}, 404),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("POST", {"action": "revoke", "person_id": "ada",
                      "confirm": "false"}, 400),
            ("POST", {"action": "safety_set",
                      "extra_terms": "bare"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value).lower()
    status, _c, body = call(
        "POST", {"action": "add", "person_id": "ada",
                 "name": "Ada Owner", "role": "owner"})
    assert status == 200
    assert str(tmp_path) not in body.decode()
    status, _c, body = call("GET", {"action": "list",
                                    "limit": "1"})
    assert json.loads(body)["total"] == 1


def test_cli_and_chat_delegate(tmp_path):
    from nomorals.cmdline.commands.family import run_family_cli
    root = str(tmp_path / "family")
    code, payload = run_family_cli(["actions"], root=root)
    assert code == 0 and "family actions" in payload["text"]
    code, payload = run_family_cli(["doctor"], root=root)
    assert code == 0
    assert not (tmp_path / "family").exists()
