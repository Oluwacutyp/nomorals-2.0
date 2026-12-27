"""Wave 206: photo-editor parity composition."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.photo_editor.document import PhotoDocument, PhotoEditorError
from nomorals.media.photo_editor.store import PhotoStore
from nomorals.tools.photo_editor import (
    PHOTO_EDITOR_QUERY_ACTIONS,
    format_photo_editor_query,
    parse_photo_request,
    photo_editor_is_write,
    photo_editor_query,
    register,
)
from tests.photo_testkit import FIXTURES

PSD = FIXTURES / "rgb8-baseline-layer-copy.psd"


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _open(ctx, tmp_path, name="photo.psd"):
    src = tmp_path / name
    shutil.copyfile(PSD, src)
    out = photo_editor_query("open", context=ctx, path=str(src))
    assert out["ok"], out
    return out


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = photo_editor_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(PHOTO_EDITOR_QUERY_ACTIONS) == 19
    assert out["has_more"]
    assert out["post_only"] == [
        "open", "edit", "layer", "undo", "redo", "save",
        "render", "page", "delete"]
    page2 = photo_editor_query("actions", context=ctx, limit=5,
                               offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    ops = photo_editor_query("ops", context=ctx, limit=2,
                             offset=2)
    assert ops["total"] == 4 and ops["count"] == 2
    assert [r["name"] for r in ops["ops"]] == ["develop", "layer"]
    home = photo_editor_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["store"].endswith("data/photo_editor")
    status = photo_editor_query("status", context=ctx)
    assert status["documents"] == 0 and status["damaged"] == 0
    docs = photo_editor_query("documents", context=ctx)
    assert docs["total"] == 0 and "no photos open" in docs["reply"]
    latest = photo_editor_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    assert not (tmp_path / "data").exists()  # reads create nothing


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="documents", limit=True),
        dict(action="documents", limit=1.5),
        dict(action="documents", limit=0),
        dict(action="documents", offset=-1),
        dict(action="documents", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path="/tmp/x.psd"),
        dict(action="status", params={"brightness": 1}),
        dict(action="open"),
        dict(action="open", path=42),
        dict(action="edit", doc_id="x"),
        dict(action="edit", doc_id="x", op="blur"),
        dict(action="edit", doc_id="x", op="crop"),
        dict(action="edit", doc_id="x", op="crop",
             params={"box": "1234"}),  # bare string char-split
        dict(action="edit", doc_id="x", op="crop",
             params={"box": [0, 0, 10.5, 10]}),
        dict(action="edit", doc_id="x", op="crop",
             params={"box": [0, 0, True, 10]}),
        dict(action="edit", doc_id="x", op="enhance",
             params="brightness"),
        dict(action="edit", doc_id="x", op="enhance",
             params={"brightness": float("nan")}),
        dict(action="edit", doc_id="x", op="enhance",
             params={"brightness": b"loud"}),
        dict(action="edit", doc_id="x", op="enhance", layer=-1),
        dict(action="edit", doc_id="x", op="enhance", layer=True),
        dict(action="layer", doc_id="x"),
        dict(action="layer", doc_id="x", layer=0),
        dict(action="layer", doc_id="x", layer=0,
             visible="yes"),
        dict(action="layer", doc_id="x", layer=0, opacity=256),
        dict(action="layer", doc_id="x", layer=0, opacity=1.5),
        dict(action="layer", doc_id="x", layer=0, opacity=True),
        dict(action="render", doc_id="x"),
        dict(action="page", doc_id="x"),
        dict(action="delete"),
        dict(action="document"),
        dict(action="document", doc_id="../../etc"),
    ]
    for kwargs in bad:
        out = photo_editor_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    for kwargs in (dict(action="document", doc_id="nope-secret"),
                   dict(action="open", path="/nope/missing.psd"),
                   dict(action="delete", doc_id="nope"),
                   dict(action="undo", doc_id="nope")):
        out = photo_editor_query(context=ctx, **kwargs)
        assert out["error_kind"] == "not_found", kwargs
        assert "nope-secret" not in out["error"]  # never echoed
        assert "missing.psd" not in out["error"]
    assert not (tmp_path / "data").exists()


def test_open_edit_layer_undo_redo_render_save_delete_flow(tmp_path):
    ctx = _ctx(tmp_path)
    opened = _open(ctx, tmp_path)
    ident = opened["id"]
    assert opened["size"] == [96, 96] and opened["layers"] == 2
    assert opened["written"]
    docs = photo_editor_query("documents", context=ctx, limit=1)
    assert docs["total"] == 1 and docs["documents"][0]["id"] == ident
    layers = photo_editor_query("layers", context=ctx,
                                doc_id=ident, limit=1, offset=1)
    assert layers["total"] == 2 and layers["count"] == 1
    assert layers["layer_list"][0]["index"] == 1
    info = photo_editor_query("info", context=ctx, doc_id=ident)
    assert len(info["features"]) == 2
    cropped = photo_editor_query(
        "edit", context=ctx, doc_id=ident, op="crop",
        params={"box": [16, 16, 80, 80]})
    assert cropped["ok"] and cropped["size"] == [64, 64]
    assert cropped["can_undo"]
    history = photo_editor_query("history", context=ctx,
                                 doc_id=ident)
    assert history["total"] == 1
    assert history["history"][0]["op"] == "crop"
    # Undo survives reload via the store checkpoint (it used to
    # crash on the empty in-memory snapshot stack).
    undone = photo_editor_query("undo", context=ctx, doc_id=ident)
    assert undone["ok"] and undone["size"] == [96, 96]
    assert undone["undone"]["op"] == "crop"
    redone = photo_editor_query("redo", context=ctx, doc_id=ident)
    assert redone["ok"] and redone["size"] == [64, 64]
    # "false" is False and opacity 0 is a real value.
    layered = photo_editor_query(
        "layer", context=ctx, doc_id=ident, layer=0,
        visible="false", opacity=0)
    assert layered["ok"]
    row = layered["layer_list"][0]
    assert row["visible"] is False and row["opacity"] == 0
    shown = photo_editor_query("document", context=ctx,
                               doc_id=ident[:8])
    assert shown["ok"] and shown["can_undo"]
    latest = photo_editor_query("latest", context=ctx)
    assert latest["latest"]["id"] == ident
    png = tmp_path / "out.png"
    rendered = photo_editor_query(
        "render", context=ctx, doc_id=ident, out=str(png))
    assert rendered["ok"] and png.read_bytes()[:8] == (
        b"\x89PNG\r\n\x1a\n")
    page = tmp_path / "page.html"
    paged = photo_editor_query(
        "page", context=ctx, doc_id=ident, out=str(page))
    assert paged["ok"] and "<html" in page.read_text().lower()
    saved_path = tmp_path / "saved.psd"
    saved = photo_editor_query(
        "save", context=ctx, doc_id=ident, path=str(saved_path))
    assert saved["ok"] and saved_path.exists()
    assert PhotoDocument.open_psd(saved_path).width == 64
    deleted = photo_editor_query("delete", context=ctx,
                                 doc_id=ident)
    assert deleted["ok"] and deleted["deleted"]
    assert photo_editor_query(
        "documents", context=ctx)["total"] == 0
    assert photo_editor_query(
        "document", context=ctx,
        doc_id=ident)["error_kind"] == "not_found"


def test_corrupt_store_named_preserved_and_symlink_refused(tmp_path):
    ctx = _ctx(tmp_path)
    opened = _open(ctx, tmp_path)
    ident = opened["id"]
    folder = tmp_path / "data" / "photo_editor" / ident
    meta = folder / "meta.json"
    meta.write_text("{not json", encoding="utf-8")
    docs = photo_editor_query("documents", context=ctx)
    assert docs["total"] == 1
    assert docs["documents"][0]["damaged"]
    assert "damaged" in docs["documents"][0]["error"]
    assert "damaged" in docs["reply"]
    shown = photo_editor_query("document", context=ctx,
                               doc_id=ident)
    assert shown["error_kind"] == "unavailable"
    assert meta.read_text() == "{not json"  # bytes preserved
    # Garbage-typed meta is named, never laundered/char-split.
    meta.write_text(json.dumps(
        {"title": 42, "history": "crop", "notes": "hi"}),
        encoding="utf-8")
    assert photo_editor_query(
        "document", context=ctx,
        doc_id=ident)["error_kind"] == "unavailable"
    # Saving over corrupt meta quarantines the owner bytes aside.
    store = PhotoStore(home=str(tmp_path))
    doc = PhotoDocument.open_psd(folder / "doc.psd")
    store.save(doc, doc_id=ident)
    assert store.last_quarantine
    assert Path(store.last_quarantine).exists()
    assert json.loads(meta.read_text())["id"] == ident
    # A symlinked document folder is refused, never followed.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "doc.psd").write_bytes(b"keep me")
    link = tmp_path / "data" / "photo_editor" / "linkdoc"
    link.symlink_to(outside, target_is_directory=True)
    docs = photo_editor_query("documents", context=ctx)
    damaged = [r for r in docs["documents"] if r["damaged"]]
    assert damaged and damaged[0]["id"] == "linkdoc"
    deleted = photo_editor_query("delete", context=ctx,
                                 doc_id="linkdoc")
    assert deleted["error_kind"] == "not_found"
    assert (outside / "doc.psd").read_bytes() == b"keep me"
    # A damaged PSD is refused by name.
    bad = tmp_path / "bad.psd"
    bad.write_bytes(b"not a psd at all")
    out = photo_editor_query("open", context=ctx, path=str(bad))
    assert out["error_kind"] == "refused"
    assert "bad.psd" not in out["error"]


def test_organ_garbage_types_and_reloaded_undo_root_fixed(tmp_path):
    doc = PhotoDocument.open_psd(PSD)
    with pytest.raises(PhotoEditorError):
        doc.apply_edit("crop", box="1234")
    with pytest.raises(PhotoEditorError):
        doc.apply_edit("enhance", layer=-1, brightness=1.2)
    with pytest.raises(PhotoEditorError):
        doc.apply_edit("enhance", layer=True, brightness=1.2)
    with pytest.raises(PhotoEditorError):
        doc.apply_edit("enhance", brightness=float("inf"))
    with pytest.raises(PhotoEditorError):
        doc.set_layer_state(0, visible="yes")
    with pytest.raises(PhotoEditorError):
        doc.set_layer_state(True, visible=False)
    doc.set_layer_state(0, visible="false", opacity=0)
    assert doc.layers[0].visible is False
    assert doc.layers[0].opacity == 0
    # Reloaded history with no snapshot: named refusal, journal
    # intact — not a crash that pops the entry first.
    reloaded = PhotoDocument.open_psd(PSD)
    reloaded.history = [{"op": "crop", "params": {}}]
    with pytest.raises(PhotoEditorError):
        reloaded.undo()
    assert reloaded.history == [{"op": "crop", "params": {}}]
    # Store id traversal and garbage parse inputs.
    store = PhotoStore(home=str(tmp_path), create=False)
    with pytest.raises(PhotoEditorError):
        store.load("../../etc/passwd")
    with pytest.raises(PhotoEditorError):
        store.save(doc, doc_id="../escape")
    assert store.list_docs() == []
    assert not (tmp_path / "data").exists()
    assert parse_photo_request(42, []) is None
    assert parse_photo_request("open photo x.psd", "known") is None
    assert parse_photo_request(
        "open this photo /tmp/x.psd", []) == ("open", "/tmp/x.psd")


def test_home_seam_explicit_context_nm_home(tmp_path, monkeypatch):
    env_home = tmp_path / "env-home"
    monkeypatch.setenv("NM_HOME", str(env_home))
    out = photo_editor_query("home")
    assert out["home"] == str(env_home)
    ctx = _ctx(tmp_path / "ctx-home")
    out = photo_editor_query("home", context=ctx)
    assert out["home"] == str(tmp_path / "ctx-home")
    out = photo_editor_query(
        "home", context=ctx, home=str(tmp_path / "explicit"))
    assert out["home"] == str(tmp_path / "explicit")
    # Legacy settings.home still works; ~ expands.
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/photo-home-check"))
    out = photo_editor_query("home", context=legacy)
    assert out["home"] == os.path.expanduser("~/photo-home-check")
    assert not (tmp_path / "data").exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    src = tmp_path / "photo.psd"
    shutil.copyfile(PSD, src)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_photo_editor(req(
        body={"action": "open", "path": str(src)},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"] and payload["written"]
    ident = payload["id"]
    status, _ctype, raw = svc.h_devon_photo_editor(req(
        {"action": "layers", "doc_id": ident, "limit": "1",
         "offset": "1"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 1
    assert payload["total"] == 2
    status, _ctype, raw = svc.h_devon_photo_editor(req(
        body={"action": "edit", "doc_id": ident, "op": "crop",
              "params": {"box": [0, 0, 48, 48]}},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["size"] == [48, 48]
    for query, body, command, code in (
            ({"action": "open", "path": str(src)}, None, "GET", 400),
            ({"action": "delete", "doc_id": ident}, None, "GET", 400),
            ({"action": "documents", "params": "{}"}, None,
             "GET", 400),
            (None, {"action": "document", "doc_id": "nope"},
             "POST", 404),
            (None, {"action": "documents", "limit": True},
             "POST", 400),
            (None, {"action": "documents", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "layer", "doc_id": ident,
                    "layer": 99, "visible": False}, "POST", 404)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_photo_editor(req(query, body=body,
                                         command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/photo-editor",
            "devon_photo_editor") in ROUTES
    assert ("POST", "/v1/devon/photo-editor",
            "devon_photo_editor") in ROUTES
    assert "GET /v1/devon/photo-editor" in ROUTE_DOCS
    assert "POST /v1/devon/photo-editor" in ROUTE_DOCS
    assert photo_editor_is_write("edit")
    assert photo_editor_is_write("delete")
    assert not photo_editor_is_write("layers")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path / "brain")

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    opened = tools["photo_editor"](action="open", path=str(src))
    assert opened["ok"] and opened["layers"] == 2
    assert "reply" not in opened  # legacy shape preserved
    listing = tools["photo_editor"](action="list")
    assert listing["ok"] and listing["count"] == 1
    assert listing["documents"][0]["id"] == opened["id"]
    edited = tools["photo_editor"](
        action="edit", doc_id=opened["id"], op="crop",
        params={"box": [0, 0, 32, 32]})
    assert edited["size"] == [32, 32] and edited["edit"] == "crop"
    undone = tools["photo_editor"](action="undo",
                                   doc_id=opened["id"])
    assert undone["size"] == [96, 96]
    assert undone["undone"]["op"] == "crop"
    with pytest.raises(ValueError):
        tools["photo_editor"](action="frobnicate")
    assert format_photo_editor_query(
        {"ok": False, "error": "nope"}) == "photo editor: nope"
