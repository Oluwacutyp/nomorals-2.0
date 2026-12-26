import base64
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.themes.query import format_themes_query, themes_is_write, themes_query

GROUP = {"tenant_id": "tenant-secret", "chat_id": "120363@g.us",
         "chat_kind": "group", "actor_id": "actor-secret",
         "actor_role": "admin", "sender_role": "admin",
         "edit_info": "admins_only"}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = themes_query("status", root=root)
    assert out["ok"] and out["stats"]["chats"] == 0
    assert out["stats"]["transport"] == "fake"
    assert not os.path.exists(tmp_path / "home")
    page = themes_query("presets", root=root, limit=2, offset=1)
    assert page["total"] >= 9 and len(page["items"]) == 2
    assert "Themes presets" in format_themes_query(page)
    assert themes_query("routes", root=root)["total"] >= 5
    assert themes_query("parity", root=root)["total"] >= 7
    assert themes_query("provenance", root=root)["total"] >= 5
    assert themes_query("preset", root=root, name="emerald")["ok"]
    missing = themes_query("preset", root=root, name="secret-preset")
    assert missing["error_kind"] == "not_found"
    assert "secret-preset" not in str(missing)
    assert themes_is_write("set-preset") and themes_is_write("undo")
    assert not themes_is_write("presets")
    assert not os.path.exists(tmp_path / "home")


def test_scoped_reads_absent_and_preview_parse_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    check = themes_query("check", root=root, **GROUP)
    assert check["ok"] and check["recorded_theme"] is None
    assert "tenant-secret" not in str(check)
    assert "actor-secret" not in str(check)
    assert themes_query("history", root=root, **GROUP)["total"] == 0
    assert themes_query("attempts", root=root, **GROUP)["total"] == 0
    cur = themes_query("current", root=root, **GROUP)
    assert cur["error_kind"] == "not_found"
    pre = themes_query("preview", root=root, name="emerald", doodle=False)
    assert pre["ok"] and pre["wire_bytes"] > 0
    parsed = themes_query("parse", root=root, text="/theme #112233 nodoodle")
    assert parsed["ok"] and parsed["intent"]["action"] == "set_solid"
    assert parsed["intent"]["params"]["doodle"] is False
    flight = themes_query("preflight", root=root, **GROUP)
    assert flight["ok"] and flight["preflight"]["verdict"] == "ok"
    assert not os.path.exists(tmp_path / "home")


def test_write_lifecycle_tenant_scoped_and_undo(tmp_path):
    root = str(tmp_path)
    out = themes_query("set_preset", root=root, name="emerald", **GROUP)
    assert out["ok"], out
    assert out["verification_state"] == "sent-unverified"
    assert out["transport"] == "fake"
    assert "tenant-secret" not in str(out) and "actor-secret" not in str(out)
    check = themes_query("check", root=root, **GROUP)
    assert "Emerald" in check["recorded_theme"]
    assert check["last_attempt"]["outcome"] == "sent"
    other = themes_query("check", root=root,
                         **{**GROUP, "tenant_id": "other-tenant"})
    assert other["recorded_theme"] is None  # tenant isolation
    solid = themes_query("set_solid", root=root, light="#112233",
                         dark="#000000", doodle=False, **GROUP)
    assert solid["ok"] and "solid background" in solid["describe"]
    stock = themes_query("set_wallpaper_stock", root=root,
                         stock_id="stock-1", dim=0, **GROUP)
    assert stock["ok"] and "dim 0%" in stock["describe"]  # falsy zero kept
    dimmed = themes_query("set_wallpaper_dim", root=root, dim=0.5, **GROUP)
    assert dimmed["ok"]
    hist = themes_query("history", root=root, limit=2, **GROUP)
    assert hist["total"] == 4 and len(hist["items"]) == 2 and hist["has_more"]
    assert "actor-secret" not in str(hist)
    undo = themes_query("undo", root=root, **GROUP)
    assert undo["ok"] and "stock wallpaper" in undo["describe"]
    clear = themes_query("clear", root=root, **GROUP)
    assert clear["ok"] and "cleared" in clear["describe"]
    assert themes_query("status", root=root)["stats"]["chats"] == 1


def test_authority_and_discard_refusals_record_attempts(tmp_path):
    root = str(tmp_path)
    member = themes_query("set_preset", root=root, name="emerald",
                          **{**GROUP, "actor_role": "member"})
    assert member["error_kind"] == "refused"
    assert "actor-secret" not in str(member)
    discard = themes_query(
        "set_preset", root=root, name="emerald",
        **{**GROUP, "sender_role": "member"})
    assert discard["error_kind"] == "refused" and discard["remedies"]
    forced = themes_query(
        "set_preset", root=root, name="emerald", allow_discard_risk=True,
        **{**GROUP, "sender_role": "member"})
    assert forced["ok"]
    assert forced["verification_state"].endswith("discarded-risk")
    # Forced diagnostic send is not recorded as the current theme.
    assert themes_query("current", root=root, **GROUP)["error_kind"] == "not_found"
    attempts = themes_query("attempts", root=root, **GROUP)
    assert attempts["total"] == 3
    unknown = themes_query("set_preset", root=root, name="emerald",
                           **{**GROUP, "chat_kind": "unknown",
                              "chat_id": "mystery"})
    assert unknown["error_kind"] == "refused"  # fail closed
    cloud = themes_query("set_preset", root=root, name="emerald",
                         route="whatsapp_cloud_api", **GROUP)
    assert cloud["error_kind"] == "refused"


def test_wallpaper_image_and_command_delegation(tmp_path):
    root = str(tmp_path)
    dm = {"tenant_id": "t1", "chat_id": "alice@s.whatsapp.net",
          "chat_kind": "dm", "actor_id": "alice@s.whatsapp.net",
          "participants": ["alice@s.whatsapp.net", "bob@s.whatsapp.net"]}
    img = base64.b64encode(b"fake-image-bytes").decode()
    out = themes_query("set_wallpaper_image", root=root, image_b64=img,
                       dim=0, **dm)
    assert out["ok"], out
    assert "media" not in str(out).lower() or "media_key" not in str(out)
    cmd = themes_query("command", root=root, text="/theme pink", **dm)
    assert cmd["ok"] and cmd["intent"] == "set_preset"
    bad = themes_query("command", root=root, text="/theme secret-preset", **dm)
    assert not bad["ok"] and "secret-preset" not in str(bad)
    bubble = themes_query("set_bubble_color", root=root, color="#1F7A5C", **dm)
    assert bubble["ok"] and "bubble" in bubble["reply"]


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "set_preset", "name": "emerald", "doodle": "false", **GROUP},
        {"action": "set_preset", "name": "emerald",
         "is_system_owner": "false", **GROUP},
        {"action": "set_preset", "name": "emerald",
         "allow_discard_risk": "false", **GROUP},
        {"action": "set_wallpaper_dim", "dim": "false", **GROUP},
        {"action": "set_wallpaper_dim", "dim": True, **GROUP},
        {"action": "set_wallpaper_dim", "dim": 30, **GROUP},
        {"action": "check", **GROUP, "participants": "bare-string"},
        {"action": "check", **GROUP, "edit_info": "false"},
        {"action": "set_solid", "light": 0, **GROUP},
        {"action": "set_solid", "light": True, **GROUP},
        {"action": "set_preset", "name": "../secret", **GROUP},
        {"action": "set_wallpaper_stock", "stock_id": "../secret", **GROUP},
        {"action": "set_wallpaper_image", "image_b64": "!!!", **GROUP},
        {"action": "status", "limit": "false"},
        {"action": "status", "bogus": 1},
        {"action": "nope"},
        {"action": "set_preset", "name": "emerald"},  # unscoped write
        {"action": "check"},  # unscoped read
    )
    for kw in cases:
        out = themes_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not os.path.exists(tmp_path / "home")
    blank = themes_query("status", root="   ")
    assert blank["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_sibling_strictness(tmp_path):
    d = tmp_path / "themes"; d.mkdir(); f = d / "themes.db"
    f.write_bytes(b"not sqlite at all.....")
    out = themes_query("status", root=str(tmp_path))
    assert out["error_kind"] == "unavailable"
    assert "quarantined by name" in out["error"]
    assert f.read_bytes().startswith(b"not sqlite")
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"
    link.symlink_to(real)
    assert themes_query("status", root=str(link))["error_kind"] == "refused"
    from nomorals.themes.commands import parse_command
    from nomorals.themes.models import Actor, ChatKind, ChatRef, ThemeError
    from nomorals.themes.preflight import SenderContext
    assert not parse_command(123).ok
    with pytest.raises(ThemeError):
        Actor("u1", is_system_owner="false")
    with pytest.raises(ThemeError):
        ChatRef("t", "c", ChatKind.DM, participants="bare")
    with pytest.raises(ThemeError):
        SenderContext(role="false")
    meta = SenderContext.from_group_metadata(
        {"restrict": "false", "participants": "bare"}, "sender-1")
    assert meta.edit_info.value == "unknown"  # 'false' never laundered
    assert meta.role is None


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError, ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/themes", "devon_themes") in ROUTES
    assert "GET /v1/devon/themes" in ROUTE_DOCS
    assert "POST /v1/devon/themes" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_themes(req("GET", {"action": "presets"}))
    assert status == 200 and json.loads(raw)["total"] >= 9
    assert "reply" not in json.loads(raw)
    assert not os.path.exists(tmp_path / "themes")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_themes(req("GET", {"action": "set_preset"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_themes(req("GET", {"action": "check",
                                       "chat_id": "120363@g.us"}))
    with pytest.raises(HttpError):
        svc.h_devon_themes(req("POST", body={"action": "presets",
                                             "limit": "false"}))
    status, _ct, raw = svc.h_devon_themes(req("POST", body={
        "action": "set_preset", "name": "emerald", **GROUP}))
    assert status == 200
    body = json.loads(raw)
    assert body["verification_state"] == "sent-unverified"
    assert "tenant-secret" not in raw.decode()
    # python -m CLI delegates to the same query.
    from nomorals.themes.__main__ import main
    assert main(["presets", "--root", str(tmp_path), "--limit", "2"]) == 0
    assert main(["check", "--root", str(tmp_path), "--tenant", "tenant-secret",
                 "--chat", "120363@g.us", "--chat-kind", "group"]) == 0
