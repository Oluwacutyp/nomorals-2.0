"""Wave 181: share parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.storage.share import (ShareRecord, ShareStore,
                                   list_shares, mint_share,
                                   parse_share_expiry, revoke_share,
                                   serve_share)
from nomorals.tools.share import (format_share_query, share_is_write,
                                  share_query)


def _file(root: Path, name: str = "notes.txt",
          data: bytes = b"hello share") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_catalogue_and_expiries_paged_nothing_touched(tmp_path):
    seen = []
    for offset in range(0, 8, 3):
        out = share_query("actions", limit=3, offset=offset)
        assert out["ok"] and out["total"] == 8
        assert out["live"] is None  # no home: named, not invented
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 8
    assert out["post_only"] == ["mint", "revoke"]
    assert share_is_write("mint") and share_is_write("create")
    assert share_is_write("revoke") and not share_is_write("list")
    specs = []
    for offset in range(0, 9, 4):
        out = share_query("expiries", limit=4, offset=offset,
                          home=str(tmp_path / "never-created"))
        assert out["ok"] and out["total"] == 9
        specs += [r["spec"] for r in out["expiries"]]
    assert specs == ["90s", "30m", "6h", "2d", "1w", "14d",
                     "friday", "YYYY-MM-DD", "never"]
    assert not (tmp_path / "never-created").exists()
    assert "Share expiries:" in format_share_query(
        share_query("expiries"))
    assert "Provenance:" in format_share_query(share_query("status"))
    assert not share_query("nope")["ok"]


def test_mint_list_show_revoke_roundtrip_paged(tmp_path):
    home = str(tmp_path)
    minted = []
    for name in ("a.txt", "b.txt", "c.txt"):
        src = _file(tmp_path, name, name.encode())
        out = share_query("mint", file=str(src), downloads=2,
                          expire="2d", home=home)
        assert out["ok"] and out["link"].startswith("/share/")
        assert out["downloads_left"] == 2
        assert "anyone holding this link" in out["note"]
        minted.append(out)
    ids = []
    for offset in (0, 2):
        out = share_query("list", limit=2, offset=offset, home=home)
        assert out["ok"] and out["total"] == 3
        ids += [r["share_id"] for r in out["shares"]]
    assert len(ids) == len(set(ids)) == 3  # no repeat, no skip
    assert set(ids) == {m["share_id"] for m in minted}
    out = share_query("show", share_id=minted[0]["share_id"],
                      home=home)
    assert out["ok"] and out["share"]["filename"] == "a.txt"
    assert minted[0]["share_id"] in format_share_query(out)
    # the minted link really serves through the organ, budget spent
    token = minted[0]["link"][len("/share/"):]
    status, payload = serve_share(ShareStore(home), token)
    assert status == "ok" and payload["bytes"] == b"a.txt"
    assert payload["downloads_left"] == 1
    # blob: source mints over bytes already in the house store
    store = ShareStore(home)
    info = store.blob_store().put_bytes(b"blob bytes",
                                        mime="text/plain")
    store.close()
    out = share_query("mint", file=f"blob:{info.sha256}",
                      filename="dir/name.txt", expire="never",
                      home=home)
    assert out["ok"] and out["filename"] == "name.txt"
    assert out["expires_at"] is None
    out = share_query("revoke", share_id=minted[1]["share_id"],
                      home=home)
    assert out["ok"] and out["revoked"]
    assert "dead now" in format_share_query(out)
    out = share_query("revoke", share_id=minted[1]["share_id"],
                      home=home)
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = share_query("status", home=home)
    assert out["ok"] and out["live"] == 3 and out["journal"] >= 5
    # the token never lands in the journal
    journal = json.dumps(ShareStore(home).journal_entries())
    assert token not in journal


def test_validation_before_store_touch(tmp_path):
    home = tmp_path / "untouched"
    src = _file(tmp_path, "real.txt")
    bad = [
        ("explode", {}, "bad_input"),
        ("list", {"limit": True}, "bad_input"),
        ("list", {"offset": -1}, "bad_input"),
        ("list", {"limit": 0}, "bad_input"),
        ("mint", {"file": str(src), "downloads": True},
         "bad_input"),
        ("mint", {"file": str(src), "downloads": 0}, "bad_input"),
        ("mint", {"file": str(src), "downloads": -2}, "bad_input"),
        ("mint", {"file": str(src), "downloads": 1.5},
         "bad_input"),
        ("mint", {"file": str(src), "expire": "soon"}, "bad_input"),
        ("mint", {"file": str(src), "expire": "0s"}, "bad_input"),
        ("mint", {"file": str(src), "expire": "2020-01-01"},
         "bad_input"),
        ("mint", {"file": str(src), "expire": 5}, "bad_input"),
        ("mint", {}, "bad_input"),
        ("mint", {"file": 3}, "bad_input"),
        ("mint", {"file": "blob:xyz"}, "bad_input"),
        ("mint", {"file": str(tmp_path / "ghost.txt")},
         "not_found"),
        ("show", {}, "bad_input"),
        ("revoke", {"share_id": "  "}, "bad_input"),
        ("revoke", {"share_id": 7}, "bad_input"),
    ]
    for act, kw, kind in bad:
        out = share_query(act, home=str(home), **kw)
        assert not out["ok"] and out["error_kind"] == kind, \
            (act, kw, out)
    assert not home.exists()  # the store was never touched


def test_workspace_confinement_and_honest_kinds(tmp_path):
    home = tmp_path / "home"
    inside = _file(home / "workspace", "deck.txt", b"deck")
    outside = _file(tmp_path, "outside.txt", b"out")
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(home), workspace_dir=str(home / "workspace")))
    out = share_query("mint", file="deck.txt", context=ctx)
    assert out["ok"] and out["filename"] == "deck.txt"
    for escape in (str(outside), "../outside.txt"):
        out = share_query("mint", file=escape, context=ctx)
        assert not out["ok"] and out["error_kind"] == "refused"
    link = home / "workspace" / "sneaky.txt"
    link.symlink_to(outside)
    out = share_query("mint", file="sneaky.txt", context=ctx)
    assert not out["ok"] and out["error_kind"] == "refused"
    # well-formed but unknown blob / share: not_found, never faked
    out = share_query("mint", file="blob:" + "0" * 64, context=ctx)
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = share_query("show", share_id="ghost", context=ctx)
    assert not out["ok"] and out["error_kind"] == "not_found"
    # no home at all: reads that need the store are unavailable
    out = share_query("list")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = share_query("mint", file=str(inside))
    assert not out["ok"] and out["error_kind"] == "unavailable"


def test_organ_garbage_root_fixes(tmp_path):
    for value in (5, True, "0s", "0.0d", "-1d", "9" * 400 + "w"):
        with pytest.raises(ValueError):
            parse_share_expiry(value, now=1_000_000.0)
    with pytest.raises(ValueError):  # ISO date already past
        parse_share_expiry("2020-01-01", now=2_000_000_000.0)
    assert parse_share_expiry("1.5h", now=0.0) == 5400.0
    store = ShareStore(str(tmp_path))
    src = _file(tmp_path, "f.txt", b"hi")
    for kw in ({"downloads": True}, {"downloads": -1},
               {"never": "false"}, {"filename": 3},
               {"expires_in_s": float("inf")}):
        out = mint_share(store, str(src), **kw)
        assert not out["ok"], kw
    assert not mint_share(store, 123)["ok"]  # type: ignore[arg-type]
    assert not mint_share(store, "")["ok"]
    assert not mint_share(store, "blob:xyz")["ok"]
    assert store.shares == {}
    # stored-row garbage is corrupt, never coerced into a budget
    row = {"share_id": "x", "file_ref": "blob:" + "a" * 64,
           "filename": "f", "mime": "text/plain", "size": 1,
           "token": "a" * 48, "downloads_left": 1,
           "downloads_used": 0, "created_at": 1.0,
           "expires_at": None}
    for patch in ({"downloads_left": True}, {"downloads_used": -5},
                  {"size": 1.5}, {"expires_at": True},
                  {"created_at": "1"}):
        with pytest.raises(ValueError):
            ShareRecord.from_dict({**row, **patch})
    # deterministic list order on tied created_at (stable paging)
    mint_share(store, str(src), now=1_000_000.0)
    mint_share(store, str(src), now=1_000_000.0)
    listed = list_shares(store, now=1_000_001.0)
    assert [r["share_id"] for r in listed] == sorted(
        r["share_id"] for r in listed)
    # revoking kills the record outright, dead or alive
    dead = mint_share(store, str(src), expires_in_s=1,
                      now=1_000_000.0)
    assert revoke_share(store, dead["share_id"])
    assert store.get(dead["share_id"]) is None
    assert not revoke_share(store, dead["share_id"])
    assert not revoke_share(store, 7)  # type: ignore[arg-type]
    assert serve_share(store, 7)[0] == "gone"  # type: ignore[arg-type]
    # a mint that cannot be recorded rolls its blob ref back
    store2 = ShareStore(str(tmp_path / "rollback"))
    src2 = _file(tmp_path, "g.txt", b"rollback me")

    def _boom():
        raise OSError("disk full")

    store2._save = _boom  # type: ignore[method-assign]
    out = mint_share(store2, str(src2))
    assert not out["ok"] and "could not record" in out["error"]
    assert store2.blob_store().describe()["blobs"] == 0


def test_endpoint_reads_and_post_only(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _file(home / "workspace", "deck.txt", b"deck")
    _file(tmp_path, "outside.txt", b"out")
    monkeypatch.setenv("NM_HOME", str(home))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_share(
        req({"action": "expiries", "limit": "2"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 2 and out["total"] == 9
    for act in ("mint", "revoke"):
        with pytest.raises(HttpError) as exc:  # POST-only
            svc.h_devon_share(req({"action": act,
                                   "file": "deck.txt",
                                   "share_id": "x"}))
        assert exc.value.status == 400
    status, _ctype, raw = svc.h_devon_share(req(
        body={"action": "mint", "file": "deck.txt", "downloads": 2,
              "expire": "2d"}, command="POST"))
    out = json.loads(raw)
    assert status == 200 and out["link"].startswith("/share/")
    share_id = out["share_id"]
    status, _ctype, raw = svc.h_devon_share(
        req({"action": "list", "limit": "1", "offset": "0"}))
    out = json.loads(raw)
    assert status == 200 and out["total"] == 1
    assert out["shares"][0]["share_id"] == share_id
    with pytest.raises(HttpError) as exc:  # workspace escape
        svc.h_devon_share(req(
            body={"action": "mint",
                  "file": str(tmp_path / "outside.txt")},
            command="POST"))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # bool downloads
        svc.h_devon_share(req(
            body={"action": "mint", "file": "deck.txt",
                  "downloads": True}, command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # missing file
        svc.h_devon_share(req(
            body={"action": "mint", "file": "ghost.txt"},
            command="POST"))
    assert exc.value.status == 404
    status, _ctype, raw = svc.h_devon_share(req(
        body={"action": "revoke", "share_id": share_id},
        command="POST"))
    assert status == 200 and json.loads(raw)["revoked"]
    with pytest.raises(HttpError) as exc:  # gone now
        svc.h_devon_share(req({"action": "show",
                               "share_id": share_id}))
    assert exc.value.status == 404
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/share", "devon_share") in ROUTES
    assert ("POST", "/v1/devon/share", "devon_share") in ROUTES
    assert "GET /v1/devon/share" in ROUTE_DOCS
    assert "POST /v1/devon/share" in ROUTE_DOCS


def test_brain_tool_parity_and_format(tmp_path):
    from nomorals.tools.share import register

    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(tmp_path),
        api=SimpleNamespace(host="127.0.0.1", port=8731)))
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    tool = registered["share_file"]
    # brain tool is not workspace-confined: absolute path anywhere
    src = _file(tmp_path, "anywhere.txt", b"anywhere")
    out = tool(action="mint", file=str(src), downloads=1,
               expire="2d")
    assert out["ok"]
    assert out["link"].startswith("http://127.0.0.1:8731/share/")
    listed = share_query("list", home=str(tmp_path), context=ctx)
    assert listed["ok"] and listed["total"] == 1
    assert listed["shares"][0]["share_id"] == out["share_id"]
    assert listed["shares"][0]["link"] == out["link"]
    text = format_share_query(listed)
    assert "anywhere.txt" in text and "Provenance:" in text
    assert format_share_query(
        {"ok": False, "error": "no live share x"}) == \
        "Share: no live share x"
    with pytest.raises(ValueError):
        tool(action="mint", file=3)
    with pytest.raises(ValueError):
        tool(action="mint", file=str(src), expire="0s")
