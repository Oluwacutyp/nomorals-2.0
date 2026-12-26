import base64
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.stickers.query import (format_stickers_query,
                                     stickers_is_write, stickers_query)

ALICE = {"actor_id": "alice-secret@s.whatsapp.net"}
GROUP = {"principal_kind": "group", "principal_id": "120363-secret@g.us",
         "actor_id": "alice-secret@s.whatsapp.net"}
WEBP = b"RIFF" + (20).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 16
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def b64(data):
    return base64.b64encode(data).decode()


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = stickers_query("status", root=root)
    assert out["ok"] and out["stats"]["stickers"] == 0
    assert out["stats"]["transport"] == "fake"
    page = stickers_query("formats", root=root, limit=2, offset=1)
    assert page["total"] == 7 and len(page["items"]) == 2
    assert "Stickers formats" in format_stickers_query(page)
    assert stickers_query("actions", root=root)["total"] >= 15
    assert stickers_query("help", root=root)["ok"]
    assert stickers_is_write("save") and stickers_is_write("delsticker")
    assert not stickers_is_write("list")
    assert not os.path.exists(tmp_path / "home")


def test_scoped_reads_absent_and_parse_sniff_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    assert stickers_query("list", root=root, **GROUP)["total"] == 0
    assert stickers_query("packs", root=root, **GROUP)["total"] == 0
    assert stickers_query("usage", root=root, **GROUP)["usage"]["items"] == 0
    assert stickers_query("audit", root=root, **GROUP)["total"] == 0
    assert stickers_query("sequences", root=root, **GROUP)["total"] == 0
    missing = stickers_query("show", root=root, ref="secret-ref", **GROUP)
    assert missing["error_kind"] == "not_found"
    assert "secret-ref" not in str(missing)
    assert "120363-secret" not in str(missing)
    parsed = stickers_query("parse", root=root,
                            text="/setsticker cat #cute pack:animals")
    assert parsed["ok"] and parsed["intent"]["action"] == "save_sticker"
    sniffed = stickers_query("sniff", root=root, data_b64=b64(WEBP))
    assert sniffed["ok"] and sniffed["meta"]["format"] == "webp"
    gone = stickers_query("delete", root=root, ref="cat", **GROUP)
    assert gone["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_save_list_search_tenant_isolation_and_delete(tmp_path):
    root = str(tmp_path)
    saved = stickers_query("save", root=root, name="cat", pack="animals",
                           tags=["cute"], data_b64=b64(WEBP), **GROUP)
    assert saved["ok"] and not saved["deduped"], saved
    assert "alice-secret" not in str(saved)
    assert "120363-secret" not in str(saved)
    again = stickers_query("save", root=root, name="cat2", pack="animals",
                           data_b64=b64(WEBP), **GROUP)
    assert again["deduped"] and again["sticker"]["id"] == saved["sticker"]["id"]
    stickers_query("save", root=root, name="dog", pack="animals",
                   data_b64=b64(PNG), **GROUP)
    listing = stickers_query("list", root=root, limit=1, **GROUP)
    assert listing["total"] == 2 and listing["has_more"]
    assert "sha256" not in str(listing) and "saved_by" not in str(listing)
    found = stickers_query("search", root=root, query="cute", **GROUP)
    assert found["total"] == 1 and found["items"][0]["name"] == "cat"
    packs = stickers_query("packs", root=root, **GROUP)
    assert packs["items"][0]["items"] == 2
    # Tenant isolation: alice's own collection and another group are empty.
    assert stickers_query("list", root=root, **ALICE)["total"] == 0
    other = stickers_query("list", root=root, **{
        **GROUP, "principal_id": "999@g.us"})
    assert other["total"] == 0
    shown = stickers_query("show", root=root, ref="cat", **GROUP)
    assert shown["sticker"]["format"] == "webp"
    audit = stickers_query("audit", root=root, event="sticker_saved", **GROUP)
    assert audit["total"] == 2 and "alice-secret" not in str(audit)
    # Member cannot delete another member's save; admin can.
    bob = {**GROUP, "actor_id": "bob@s.whatsapp.net"}
    assert stickers_query("delete", root=root, ref="cat",
                          **bob)["error_kind"] == "refused"
    admin = {**bob, "actor_role": "admin"}
    assert stickers_query("delete", root=root, ref="cat", **admin)["ok"]
    assert stickers_query("list", root=root, **GROUP)["total"] == 1
    assert stickers_query("status", root=root)["stats"]["stickers"] == 1


def test_ambiguous_ref_named_and_wildcard_literal(tmp_path):
    root = str(tmp_path)
    stickers_query("save", root=root, name="twin", pack="a",
                   data_b64=b64(WEBP), **ALICE)
    stickers_query("save", root=root, name="twin", pack="b",
                   data_b64=b64(PNG), **ALICE)
    amb = stickers_query("show", root=root, ref="twin", **ALICE)
    assert amb["error_kind"] == "bad_input" and "ambiguous" in amb["error"]
    assert stickers_query("delete", root=root, ref="twin",
                          **ALICE)["error_kind"] == "bad_input"
    wild = stickers_query("show", root=root, ref="%", **ALICE)
    assert wild["error_kind"] == "not_found"  # LIKE wildcard is literal
    listing = stickers_query("list", root=root, **ALICE)
    one = stickers_query("show", root=root,
                         ref=listing["items"][0]["id"], **ALICE)
    assert one["ok"]  # exact id always resolves


def test_react_emoji_command_and_cancel(tmp_path):
    root = str(tmp_path)
    stickers_query("save", root=root, name="cat", data_b64=b64(WEBP), **GROUP)
    target = {"remoteJid": "120363-secret@g.us", "id": "MSG1",
              "participant": "bob@s.whatsapp.net", "fromMe": False}
    out = stickers_query("react", root=root, name="cat", count=3,
                         target_key=target, idempotency_key="k1", **GROUP)
    assert out["ok"] and out["sent"] == 3 and out["transport"] == "fake"
    assert out["verification"] == "sent-unverified"
    replay = stickers_query("react", root=root, name="cat", count=3,
                            target_key=target, idempotency_key="k1", **GROUP)
    assert replay["sequence_id"] == out["sequence_id"]  # exactly-once replay
    seqs = stickers_query("sequences", root=root, **GROUP)
    assert seqs["total"] == 1 and "120363-secret" not in str(seqs)
    emoji = stickers_query("emoji_react", root=root, emojis=["🔥"],
                           target="120363-secret@g.us#MSG2", **GROUP)
    assert emoji["ok"] and emoji["sent"] == 1
    cmd = stickers_query("command", root=root, text="/liststickers",
                         **GROUP)
    assert cmd["ok"] and cmd["intent"] == "list_stickers"
    assert "cat" in cmd["reply"]
    capped = stickers_query("react", root=root, count=31,
                            target_key=target, **GROUP)
    assert capped["error_kind"] == "refused"
    missing = stickers_query("cancel_sequence", root=root,
                             sequence_id="seq-secret", **GROUP)
    assert missing["error_kind"] == "not_found"
    assert "seq-secret" not in str(missing)


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "list", **GROUP, "animated": "false"},
        {"action": "list", **GROUP, "is_system_owner": "false"},
        {"action": "save", **GROUP, "data_b64": b64(WEBP), "tags": "cute"},
        {"action": "emoji_react", **GROUP, "emojis": "🔥",
         "target": "120363@g.us#M1"},
        {"action": "react", **GROUP, "count": "false",
         "target": "120363@g.us#M1"},
        {"action": "react", **GROUP, "count": 0,
         "target": "120363@g.us#M1"},
        {"action": "react", **GROUP,
         "target_key": {"remoteJid": "120363@g.us", "id": "M1",
                        "fromMe": "false"}},
        {"action": "save", **GROUP, "data_b64": "!!!"},
        {"action": "save", **GROUP, "data_b64": b64(b"")},
        {"action": "save", **GROUP, "pack": "../secret",
         "data_b64": b64(WEBP)},
        {"action": "list", "principal_kind": "group",
         "actor_id": "alice@s.whatsapp.net"},  # group needs principal
        {"action": "list"},  # unscoped
        {"action": "list", **GROUP, "actor_role": "false"},
        {"action": "status", "limit": "false"},
        {"action": "status", "bogus": 1},
        {"action": "nope"},
        {"action": "search", **GROUP},
        {"action": "command", **GROUP, "text": "/setsticker cat"},
    )
    for kw in cases:
        out = stickers_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] in (
            "bad_input", "refused"), kw
    assert not os.path.exists(tmp_path / "home")
    assert stickers_query("status", root="   ")["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_sibling_strictness(tmp_path):
    d = tmp_path / "stickers"; d.mkdir(); f = d / "stickers.db"
    f.write_bytes(b"not sqlite at all.....")
    out = stickers_query("status", root=str(tmp_path))
    assert out["error_kind"] == "unavailable"
    assert "quarantined by name" in out["error"]
    assert f.read_bytes().startswith(b"not sqlite")
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"
    link.symlink_to(real)
    assert stickers_query("status", root=str(link))["error_kind"] == "refused"
    from nomorals.stickers.commands import parse_command
    from nomorals.stickers.identity import normalize_jid, resolve_sender
    from nomorals.stickers.models import (Actor, Principal, PrincipalKind,
                                          Role, SourceAnnotation,
                                          StickerConfig, StickerError)
    from nomorals.stickers.sequence import cycling_plan
    from nomorals.stickers.store import normalize_tags
    assert not parse_command(123).ok
    assert normalize_jid(123) is None
    resolved = resolve_sender(
        {"remoteJid": "5511999@s.whatsapp.net", "fromMe": "false",
         "id": "M1"}, self_ids=("5511999@s.whatsapp.net",))
    assert resolved.from_me is True  # author is self, flag not laundered
    other = resolve_sender(
        {"remoteJid": "120363@g.us", "fromMe": "false",
         "participant": "5521888@s.whatsapp.net", "id": "M1"},
        self_ids=("5511999@s.whatsapp.net",))
    assert other.from_me is False  # 'false' never truthy
    with pytest.raises(StickerError):
        Actor("u1", is_system_owner="false")
    with pytest.raises(StickerError):
        Actor("u1", role="admin")
    with pytest.raises(StickerError):
        Principal(PrincipalKind.USER, "../secret")
    with pytest.raises(ValueError):
        StickerConfig(max_sequence="false")
    with pytest.raises(StickerError):
        SourceAnnotation.from_dict({"from_me": "false"})
    with pytest.raises(StickerError):
        normalize_tags("cute")  # bare string never char-split
    with pytest.raises(StickerError):
        cycling_plan("ab", 3)
    with pytest.raises(StickerError):
        cycling_plan(["a"], True)
    assert Role.ADMIN.value == "admin"


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/stickers", "devon_stickers") in ROUTES
    assert ("POST", "/v1/devon/sticker", "devon_sticker") in ROUTES
    assert "GET /v1/devon/stickers" in ROUTE_DOCS
    assert "POST /v1/devon/stickers" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_stickers(req("GET", {"action": "formats"}))
    assert status == 200 and json.loads(raw)["total"] == 7
    assert "reply" not in json.loads(raw)
    assert not os.path.exists(tmp_path / "stickers")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_stickers(req("GET", {"action": "save"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_stickers(req("GET", {"action": "list",
                                         "actor_id": "alice@s.whatsapp.net"}))
    with pytest.raises(HttpError):
        svc.h_devon_stickers(req("POST", body={"action": "list",
                                               "limit": "false", **GROUP}))
    status, _ct, raw = svc.h_devon_stickers(req("POST", body={
        "action": "save", "name": "cat", "data_b64": b64(WEBP), **GROUP}))
    assert status == 200
    assert "alice-secret" not in raw.decode()
    assert "120363-secret" not in raw.decode()
    from nomorals.stickers.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["list", "--root", str(tmp_path), "--principal-kind",
                 "group", "--principal", "120363-secret@g.us",
                 "--actor", "alice-secret@s.whatsapp.net"]) == 0
