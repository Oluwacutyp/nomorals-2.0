"""Wave 220: publicface parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.publicface.publish import (
    PublicPage, PublicPageStore, list_public, publish,
    scan_private_data)
from nomorals.publicface.serve import (
    resolve_public_page, serve_public_page)
from nomorals.tools.publicface import (
    PUBLICFACE_QUERY_ACTIONS, format_publicface_query,
    publicface_is_write, publicface_query, register,
    run_publicface)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _draft(ctx, title="JAMB Physics 101", pack="jamb-tutor",
           text="Forces and motion.", **kw):
    out = publicface_query("draft", context=ctx, pack=pack,
                           title=title, text=text, **kw)
    assert out["ok"], out
    return out["page"]


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(
        "nomorals.tools.publicface.api_server_state",
        lambda context, slugs=None: {
            "reachable": False, "candidate_count": 1,
            "start_hint": "nm serve"})
    out = publicface_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(PUBLICFACE_QUERY_ACTIONS) == 13
    assert out["has_more"]
    names = []
    for offset in range(0, 13, 5):
        page = publicface_query("actions", context=ctx,
                                limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(PUBLICFACE_QUERY_ACTIONS)
    assert publicface_is_write("draft")
    assert publicface_is_write("scan")
    assert not publicface_is_write("pages")
    assert not publicface_is_write(42)
    status = publicface_query("status", context=ctx)
    assert status["ok"] and status["total"] == 0
    assert "pages: 0" in status["reply"]
    assert "NOT reachable" in status["reply"]
    packs = publicface_query("packs", context=ctx, limit=2)
    assert packs["total"] == 3 and packs["has_more"]
    assert packs["packs"][0]["pack"] == "jamb-tutor"
    pages = publicface_query("list", context=ctx)
    assert pages["ok"] and pages["total"] == 0
    assert "no pages yet" in pages["reply"]
    public = publicface_query("public", context=ctx)
    assert public["total"] == 0
    missing = publicface_query("page", context=ctx, target="nope")
    assert missing["error_kind"] == "not_found"
    assert str(tmp_path) not in missing["error"]
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > ~/.nomorals; a blank
    # NM_HOME is no home at all, never a relative folder.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(from_env))
    out = publicface_query("home", context=ctx, home=str(explicit))
    assert out["home"] == str(explicit)
    out = publicface_query("home", context=ctx)
    assert out["home"] == str(tmp_path)
    out = publicface_query("home")
    assert out["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    out = publicface_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", text="secret content"),
        dict(action="status", approve=True),
        dict(action="pages", target="zelda"),
        dict(action="pages", page_status="live"),
        dict(action="draft"),
        dict(action="draft", pack="p", title="T"),
        dict(action="draft", pack=42, title="T", text="C"),
        dict(action="draft", pack="p", title="T", text="C",
             slug="../secret"),
        dict(action="draft", pack="p", title="T", text="C",
             slug="Has Space"),
        dict(action="page"),
        dict(action="page", target=""),
        dict(action="approve", target="x", approve="false"),
        dict(action="approve", target="x", approve=0),
        dict(action="approve", target="x", approve=1),
        dict(action="scan"),
        dict(action="scan", text=42),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = publicface_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
    # Approval missing is a refusal, before the store is read.
    out = publicface_query("approve", context=ctx, target="x")
    assert out["error_kind"] == "refused"
    assert "not published" in out["reply"]
    out = publicface_query("publish", context=ctx, target="x",
                           approve=False)
    assert out["error_kind"] == "refused"
    assert list(tmp_path.iterdir()) == []


def test_draft_approve_public_unpublish_remove_flow(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(
        "nomorals.tools.publicface._probe_public_page",
        lambda context, slug: (False, ""))
    page = _draft(ctx)
    assert page["status"] == "draft"
    assert page["slug"] == "jamb-physics-101"
    assert (tmp_path / "data" / "publicface.json").is_file()
    assert str(tmp_path) not in json.dumps(page)
    _draft(ctx, title="Yoruba Songs", pack="yoruba-singing",
           text="Songs of home.")
    pages = publicface_query("pages", context=ctx, limit=1)
    assert pages["total"] == 2 and pages["count"] == 1
    assert pages["has_more"]
    rest = publicface_query("pages", context=ctx, limit=1,
                            offset=1)
    assert rest["pages"][0]["id"] != pages["pages"][0]["id"]
    filtered = publicface_query(
        "pages", context=ctx, pack="yoruba-singing")
    assert [r["title"] for r in filtered["pages"]] == [
        "Yoruba Songs"]
    drafts = publicface_query(
        "pages", context=ctx, page_status="draft")
    assert drafts["total"] == 2
    packs = publicface_query("packs", context=ctx)
    assert {r["pack"]: r["pages"] for r in packs["packs"]}[
        "jamb-tutor"] == 1
    one = publicface_query("show", context=ctx,
                           target=page["id"][:6])
    assert one["ok"] and one["page"]["content"] == (
        "Forces and motion.")
    # Scan is a report; content itself is never echoed back.
    scan = publicface_query(
        "scan", context=ctx, text="token = 'secret-thing'")
    assert scan["ok"] and scan["clean"] is False
    assert "token" in scan["violations"]
    assert "secret-thing" not in json.dumps(scan)
    clean = publicface_query("scan", context=ctx,
                             text="Forces and motion.")
    assert clean["clean"] is True
    # Approve publishes; the reply is honest that the server is
    # down, and no endpoint is echoed.
    approved = publicface_query(
        "approve", context=ctx, target=page["id"], approve=True)
    assert approved["ok"] and approved["published"]
    assert approved["url_path"] == "/p/jamb-physics-101"
    assert "NOT reachable" in approved["reply"]
    assert "127.0.0.1" not in approved["reply"]
    public = publicface_query("public", context=ctx)
    assert public["total"] == 1
    assert public["public"][0]["url_path"] == (
        "/p/jamb-physics-101")
    # A leaking page stays a draft, with the markers named.
    leak = _draft(ctx, title="Leak", text="token = 'abc12345'")
    refused = publicface_query(
        "approve", context=ctx, target=leak["id"], approve=True)
    assert refused["ok"] is False
    assert refused["error_kind"] == "refused"
    assert "left as draft" in refused["reply"]
    assert refused["page"]["status"] == "draft"
    # A second public page under the same slug would mint a
    # lying link — refused.
    twin = _draft(ctx)
    clash = publicface_query(
        "approve", context=ctx, target=twin["id"], approve=True)
    assert clash["error_kind"] == "refused"
    assert "already uses that slug" in clash["error"]
    # Remove refuses while public; unpublish, then remove.
    blocked = publicface_query("remove", context=ctx,
                               target=page["id"])
    assert blocked["error_kind"] == "refused"
    assert "cannot remove" in blocked["reply"]
    back = publicface_query("unpublish", context=ctx,
                            target=page["id"])
    assert back["ok"] and "back to draft" in back["reply"]
    removed = publicface_query("remove", context=ctx,
                               target=page["id"])
    assert removed["ok"] and removed["removed"]
    gone = publicface_query("page", context=ctx,
                            target=page["id"])
    assert gone["error_kind"] == "not_found"
    # Ambiguous prefix is bad_input, never a silent first match.
    store = PublicPageStore(
        str(tmp_path / "data" / "publicface.json"))
    for pid in ("abc111", "abc222"):
        store.add(PublicPage(title=pid, content="c", pack="p",
                             id=pid))
    ambiguous = publicface_query("page", context=ctx, target="abc")
    assert ambiguous["error_kind"] == "bad_input"
    assert format_publicface_query(ambiguous) == (
        ambiguous["reply"])


def test_corrupt_store_quarantine_symlink_and_rollback(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store_file = data / "publicface.json"
    store_file.write_text("{not json", encoding="utf-8")
    pages = publicface_query("pages", context=ctx)
    assert pages["ok"] and pages["total"] == 0
    assert pages["store_corrupt"] is True
    # The damaged bytes are quarantined by name on save, never
    # silently emptied/overwritten.
    page = _draft(ctx)
    assert (data / "publicface.json.corrupt").read_text(
        encoding="utf-8") == "{not json"
    fresh = PublicPageStore(str(store_file))
    assert fresh.get(page["id"]) is not None
    assert fresh.corrupt is False
    # Partly-bad rows: good rows load, damage is counted, a
    # missing page in damaged rows is refused, not "not found".
    good = PublicPage(title="Good", content="kept", pack="p")
    store_file.write_text(json.dumps({"pages": [
        good.to_dict(), good.to_dict(),
        {"title": "Bad", "content": "x", "pack": "p",
         "status": "live"},
        {"content": "no title", "pack": "p"}]}), encoding="utf-8")
    pages = publicface_query("pages", context=ctx)
    assert pages["total"] == 1 and pages["bad_rows"] == 3
    missing = publicface_query("page", context=ctx, target="nope")
    assert missing["error_kind"] == "refused"
    _draft(ctx, title="After Damage")
    assert (data / "publicface.json.corrupt-1").is_file()
    # A symlinked store is refused and its target untouched.
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"pages": []}', encoding="utf-8")
    store_file.unlink()
    store_file.symlink_to(elsewhere)
    refused = publicface_query("pages", context=ctx)
    assert refused["error_kind"] == "refused"
    assert "symlink" in refused["error"]
    assert elsewhere.read_text(encoding="utf-8") == '{"pages": []}'
    store_file.unlink()
    # A failed save rolls the change back and reports
    # unavailable, never a partial success.
    store = PublicPageStore(str(store_file))

    def boom(self):
        raise OSError("disk full")

    monkeypatch.setattr(PublicPageStore, "_save", boom)
    with pytest.raises(OSError):
        store.add(PublicPage(title="T", content="C", pack="p"))
    assert store.pages == {}
    out = publicface_query(
        "draft", context=ctx, pack="p", title="T", text="C")
    assert out["error_kind"] == "unavailable"
    assert not store_file.exists()


def test_organ_garbage_types_and_gate_strictness(tmp_path):
    for kwargs in (
            dict(title=42, content="C", pack="p"),
            dict(title="T", content="C", pack="p",
                 slug="../etc"),
            dict(title="T", content="C", pack="p",
                 slug="Has Space"),
            dict(title="T", content="C", pack="p",
                 status="public"),
            dict(title="T", content="C", pack="p",
                 owner_approved="false"),
            dict(title="T", content="C", pack="p", id="a/b"),
            dict(title="T", content="C", pack="p",
                 created="2026-01-01")):
        with pytest.raises(ValueError):
            PublicPage(**kwargs)
    page = PublicPage(title="T", content="Clean.", pack="p")
    for approval in ("false", 0, 1, None):
        with pytest.raises(ValueError):
            publish(page, owner_approved=approval)
        assert page.status == "draft"
    with pytest.raises(TypeError):
        scan_private_data(42)
    with pytest.raises(TypeError):
        list_public("abc")
    with pytest.raises(ValueError) as caught:
        PublicPage.from_dict({
            "title": "T", "content": "secret-content", "pack": "p",
            "owner_approved": "false"})
    assert "secret-content" not in str(caught.value)
    # A public-but-unapproved page (mutated past the gate) never
    # serves and never lists as public.
    store = PublicPageStore(str(tmp_path / "publicface.json"))
    store.add(page)
    page.status = "public"
    assert resolve_public_page(store, page.slug) is None
    assert serve_public_page(store, page.slug)[0] == "missing"
    assert serve_public_page(store, 42)[0] == "missing"
    assert list_public([page]) == []
    # The shows composer no longer launders "false" into approval.
    from nomorals.shows.composer import (
        Show, compose_episode, publish_episode)

    episode = compose_episode(
        Show(id="show-1", title="Morning", schedule="daily",
             voices=["Devon"], bed_track="bed.mp3",
             rss_url="https://example.invalid/feed.xml"),
        [{"kind": "script", "text": "Hello listeners."}])
    with pytest.raises(ValueError):
        publish_episode(episode, owner_approved="false")


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setattr(
        "nomorals.tools.publicface._probe_public_page",
        lambda context, slug: (False, ""))
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_publicface(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 13
    status, _, body = call(
        "POST", {"action": "draft", "pack": "jamb-tutor",
                 "title": "JAMB Physics 101",
                 "text": "Forces and motion."})
    assert status == 200
    page_id = json.loads(body)["page"]["id"]
    status, _, body = call("GET", {"action": "pages"})
    assert json.loads(body)["total"] == 1
    status, _, body = call(
        "POST", {"action": "approve", "target": page_id,
                 "approve": True})
    assert status == 200
    assert json.loads(body)["published"] is True
    for command, src, want in (
            ("GET", {"action": "draft", "pack": "p"}, 400),
            ("GET", {"action": "status",
                     "text": "secret content"}, 400),
            ("GET", {"action": "scan", "text": "x"}, 400),
            ("GET", {"action": "page", "target": "nope"}, 404),
            ("GET", {"action": "pages", "limit": "0"}, 400),
            ("GET", {"action": "pages", "limit": "abc"}, 400),
            ("POST", {"action": "approve", "target": page_id,
                      "approve": "false"}, 400),
            ("POST", {"action": "approve", "target": page_id}, 403),
            ("POST", {"action": "remove", "target": page_id}, 403),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)


def test_brain_cli_chat_legacy_delegate(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "nomorals.tools.publicface._probe_public_page",
        lambda context, slug: (True, "api server"))
    captured = {}

    class FakeRegistry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _, fn = captured["publicface"]
    drafted = fn(action="draft", target="jamb-tutor",
                 title="JAMB Physics 101",
                 text="Forces and motion.")
    assert drafted.startswith("draft recorded: ")
    page_id = drafted.split(":")[1].strip()
    assert "JAMB Physics 101" in fn(action="list")
    assert "not published" in fn(action="publish", target=page_id)
    assert "approve must be a boolean" in fn(
        action="publish", target=page_id, approve="false")
    published = fn(action="publish", target=page_id, approve=True)
    assert "live at /p/jamb-physics-101" in published
    assert "127.0.0.1" not in published
    assert "public: 1" in fn(action="status") or (
        "/p/jamb-physics-101" in fn(action="status"))
    assert "unknown publicface action" in fn(action="frobnicate")
    assert run_publicface(
        _ctx(tmp_path), action="scan",
        target="hello world") == "no private-data markers found."
    # CLI delegates to the same query, legacy JSON shape kept.
    from nomorals.cmdline.commands.publicface import (
        _cmd_publicface)
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["publicface", "list"])
    assert _cmd_publicface(args, _ctx(tmp_path)) == 0
    args = _parser().parse_args(
        ["publicface", "show", "nope"])
    assert _cmd_publicface(args, _ctx(tmp_path)) == 2
    args = _parser().parse_args(
        ["publicface", "list", "--limit", "1", "--json"])
    assert _cmd_publicface(args, _ctx(tmp_path)) == 0
    garbage = SimpleNamespace(
        publicface_action="approve", publicface_target=page_id,
        title="", text="", approve="false", json=False,
        publicface_limit=None, publicface_offset=None)
    assert _cmd_publicface(garbage, _ctx(tmp_path)) == 2
    # Chat plain words delegate too; the approve verb is the
    # owner's approval, and an empty id resolves nothing.
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)))
    out = host._control_publicface(
        "draft oral-corpus | A Tale | Once upon a time.")
    assert out.startswith("draft recorded: "), out
    tale_id = out.split(":")[1].strip()
    assert "A Tale" in host._control_publicface("list")
    assert "needs a page id" in host._control_publicface("show")
    approved = host._control_publicface(f"approve {tale_id}")
    assert "published: A Tale" in approved
    assert "usage:" in host._control_publicface("frobnicate")
    assert "packs" in host._control_publicface("packs")
