"""Wave 227: museum parity composition."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.museum import Museum
from nomorals.museum.query import (
    MUSEUM_QUERY_ACTIONS, museum_is_write, museum_query)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _seed(tmp_path):
    downloads = tmp_path / "data" / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "golden-hour.wav").write_bytes(b"RIFFgolden")
    (downloads / "golden-notes.txt").write_text("notes")
    (downloads / "silver.wav").write_bytes(b"RIFFsilver")
    return downloads


def test_catalogue_missing_museum_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = museum_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(MUSEUM_QUERY_ACTIONS) == 15
    names = []
    for offset in range(0, 15, 5):
        page = museum_query("actions", context=ctx, limit=5,
                            offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(MUSEUM_QUERY_ACTIONS)
    for write in ("zip", "unzip", "attach", "detach"):
        assert museum_is_write(write)
    assert not museum_is_write("census")
    assert not museum_is_write(42)
    status = museum_query("status", context=ctx)
    assert status["ok"] and status["cards"] == 0
    assert museum_query("census", context=ctx)["total"] == 0
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    monkeypatch.delenv("NM_MUSEUM_ROOT", raising=False)
    assert museum_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert museum_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_museum_touched(tmp_path):
    class Exploding:
        museum_root = tmp_path / "museum"

        def census(self):
            raise AssertionError("museum touched")

    bad = [
        dict(action=42), dict(action="delete"),
        dict(action="actions", limit=0),
        dict(action="actions", limit=True),
        dict(action="actions", limit="false"),
        dict(action="census", offset=-1),
        dict(action="status", ref="x"),
        dict(action="search"),
        dict(action="search", query=["golden"]),
        dict(action="search", query="x", date="2026-13-40"),
        dict(action="search", query="x", date="yesterday"),
        dict(action="show"),
        dict(action="show", ref=42),
        dict(action="attach", slug="book"),
        dict(action="zip", ref="x", note="nope"),
        dict(action="census", home="  "),
        dict(action="census", root=42),
    ]
    for kwargs in bad:
        out = museum_query(museum=Exploding(), **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
    # Organ garbage types refuse by name too.
    with pytest.raises(ValueError):
        Museum(workers="false")
    with pytest.raises(ValueError):
        Museum(museum_root="  ")
    mus = Museum(museum_root=tmp_path / "museum")
    with pytest.raises(ValueError):
        mus.find(["x"])
    with pytest.raises(ValueError):
        mus.search(query=["golden"])
    from nomorals.museum.department import zip_many
    with pytest.raises(ValueError):
        zip_many(mus, "one-ref-not-a-list")


def test_write_read_search_paged(tmp_path):
    _seed(tmp_path)
    ctx = _ctx(tmp_path)
    census = museum_query("census", context=ctx, limit=2)
    assert census["ok"] and census["count"] == 2
    assert census["total"] == 3 and census["has_more"]
    page2 = museum_query("census", context=ctx, limit=2, offset=2)
    ids = [c["id"] for c in census["artifacts"] + page2["artifacts"]]
    assert len(set(ids)) == 3
    shelves = museum_query("shelves", context=ctx)
    assert shelves["by_shelf"]
    found = museum_query("search", context=ctx, query="golden")
    assert found["total"] == 2
    shown = museum_query("show", context=ctx,
                         ref=found["artifacts"][0]["id"])
    assert shown["ok"] and shown["card"]["id"]
    # Ambiguous prefix is named, never folded into not-found.
    prefix = os.path.commonprefix(ids)
    if prefix and not any(i == prefix for i in ids):
        amb = museum_query("show", context=ctx, ref=prefix)
        assert not amb["ok"] and amb["error_kind"] == "refused"
        assert amb["ambiguous"] and amb["matches"] >= 2
    missing = museum_query("show", context=ctx, ref="nope:missing")
    assert missing["error_kind"] == "not_found"
    assert "nope:missing" not in missing["error"]
    unknown = museum_query("shelf", context=ctx, shelf="nope")
    assert unknown["error_kind"] == "not_found"
    assert unknown["unknown_shelf"]
    # Real writes: zip one card, unzip it, attach/detach a companion.
    wav = next(c for c in census["artifacts"] + page2["artifacts"]
               if c["title"].endswith(".wav"))
    zipped = museum_query("zip", context=ctx, ref=wav["id"])
    assert zipped["ok"] and zipped["files"] == 1
    assert os.path.isfile(zipped["zip"])
    unzipped = museum_query(
        "unzip", context=ctx,
        ref=f"museum-zip:zips:{os.path.basename(zipped['zip'])}")
    assert unzipped["ok"] and unzipped["files"] == 1
    attached = museum_query("attach", context=ctx, slug="my-book",
                            ref=wav["id"], note="theme")
    assert attached["ok"] and attached["attached"]
    comps = museum_query("companions", context=ctx, slug="my-book")
    assert comps["total"] == 1
    assert comps["companions"][0]["note"] == "theme"
    cited = museum_query("cite", context=ctx, slug="my-book")
    assert cited["cited_count"] == 1 and cited["missing"] == []
    detached = museum_query("detach", context=ctx, slug="my-book",
                            ref=wav["id"])
    assert detached["ok"]
    assert museum_query("companions", context=ctx,
                        slug="my-book")["total"] == 0
    health = museum_query("health", context=ctx)
    assert health["ok"] and "roots" not in health["health"]


def test_symlink_and_corrupt_store_named(tmp_path):
    _seed(tmp_path)
    ctx = _ctx(tmp_path)
    store = tmp_path / "museum"
    store.mkdir()
    (store / "companions.json").write_text("{not json")
    comps = museum_query("companions", context=ctx, slug="book")
    assert comps["ok"] and comps["total"] == 0
    assert comps["degraded"] and comps["companions_recovery"]
    assert list(store.glob("companions.json.corrupt-*"))
    # Wrong-shape store quarantines too, never crashes/empties silently.
    (store / "companions.json").write_text('{"companions": "x"}')
    comps = museum_query("companions", context=ctx, slug="book")
    assert comps["degraded"]
    # Symlinked store refused for reads and writes alike.
    outside = tmp_path / "outside"
    outside.mkdir()
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "museum").symlink_to(outside, target_is_directory=True)
    refused = museum_query("census", context=_ctx(link_home))
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert str(outside) not in refused["error"]
    refused = museum_query("zip", context=_ctx(link_home), ref="x")
    assert refused["error_kind"] == "refused"
    assert list(outside.iterdir()) == []


def test_save_failure_rolls_back(tmp_path, monkeypatch):
    _seed(tmp_path)
    mus = Museum(downloads_root=tmp_path / "data" / "downloads",
                 museum_root=tmp_path / "museum")
    card = mus.census()["artifacts"][0]
    monkeypatch.setattr(
        Museum, "_save_companions",
        lambda self: (_ for _ in ()).throw(
            OSError("disk full at /secret/path")))
    out = museum_query("attach", museum=mus, slug="book",
                       ref=card["id"], note="n")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "/secret/path" not in out["error"]
    assert mus._companions == []


def test_surfaces_delegate_legacy_shapes(tmp_path, capsys):
    _seed(tmp_path)
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home_path=str(tmp_path), home=str(tmp_path),
        workspace_dir=str(tmp_path / "workspace"),
        resolve=lambda rel: tmp_path / rel),
        db=None)
    from nomorals.cmdline.commands.museum import _cmd_museum

    def cli(action=None, rest=None, as_json=False):
        args = SimpleNamespace(museum_action=action,
                               museum_rest=rest or [], json=as_json)
        rc = _cmd_museum(args, ctx)
        captured = capsys.readouterr()
        return rc, captured.out, captured.err

    rc, out, _ = cli()
    assert rc == 0 and "golden-hour" in out
    rc, out, _ = cli("status")
    assert rc == 0 and "Museum" in out
    rc, out, _ = cli("nope")
    assert rc == 0 and "no shelf 'nope' in the museum" in out
    rc, _out, err = cli("find", ["nope"])
    assert rc == 2 and "no single card matches 'nope'" in err
    rc, out, _ = cli("search", ["golden"], as_json=True)
    assert rc == 0 and json.loads(out)["count"] == 2
    rc, out, _ = cli("send", ["x"])
    assert rc == 0 and "send needs a live chat" in out
    rc, out, _ = cli("actions")
    assert rc == 0 and "zip" in out


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    _seed(tmp_path)
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_MUSEUM_ROOT", raising=False)
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_museum(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["cards"] == 3
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "GET", {"action": "census", "limit": "2"})
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 3
    assert all("path" not in c for c in payload["artifacts"])
    assert str(tmp_path) not in body.decode()
    ref = payload["artifacts"][0]["id"]
    for command, src, want in (
            ("GET", {"action": "zip", "ref": ref}, 400),
            ("GET", {"action": "attach", "slug": "b",
                     "ref": ref, "note": "secret"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "ref": "nope:missing"}, 404),
            ("GET", {"action": "shelf", "shelf": "nope"}, 404),
            ("POST", {"action": "zip", "ref": 42}, 400),
            ("POST", {"action": "census", "limit": 0}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)
    status, _ctype, body = call(
        "POST", {"action": "zip", "ref": ref})
    assert status == 200
    payload = json.loads(body)
    assert payload["files"] == 1
    assert "/" not in payload["zip"]
    assert str(tmp_path) not in body.decode()
