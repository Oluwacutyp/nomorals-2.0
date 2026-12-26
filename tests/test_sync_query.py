import json
import os
from types import SimpleNamespace

from nomorals.sync.query import format_sync_query, sync_is_write, sync_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = sync_query("status", root=root)
    assert out["ok"] and out["stats"]["keys"] == 0
    assert "capability identical" in out["stats"]["profile"]
    actions = sync_query("actions", root=root, limit=2)
    assert actions["total"] == 35 and len(actions["items"]) == 2
    assert "Sync actions" in format_sync_query(actions)
    specialists = sync_query("specialists", root=root, limit=3)
    assert specialists["total"] == 10
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    caps = sync_query("capabilities", root=root)
    assert caps["total"] == 10 and caps["specialists"] == 10
    listed = sync_query("list", root=root, **WHO)
    assert listed["ok"] and listed["total"] == 0
    assert not os.path.exists(tmp_path / "home")
    assert sync_is_write("put") and sync_is_write("push")
    assert not sync_is_write("list")
    assert not sync_is_write(123)


def test_put_list_show_delete_tombstone(tmp_path):
    root = str(tmp_path)
    put = sync_query("put", root=root, key="theme",
                     value={"mode": "dark"}, **WHO)
    assert put["ok"] and put["record"]["value"] == {"mode": "dark"}
    assert "tenant-secret" not in json.dumps(put)
    assert "alice-secret" not in json.dumps(put)
    listed = sync_query("list", root=root, **WHO)
    assert listed["total"] == 1
    assert "dark" not in json.dumps(listed)  # values scoped to show
    shown = sync_query("show", root=root, key="theme", **WHO)
    assert shown["record"]["value"]["mode"] == "dark"
    missing = sync_query("show", root=root, key="nope", **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    deleted = sync_query("delete", root=root, key="theme", **WHO)
    assert deleted["ok"] and deleted["deleted"] is True
    status = sync_query("status", root=root)
    assert status["stats"]["keys"] == 0
    assert status["stats"]["tombstones"] == 1
    again = sync_query("delete", root=root, key="theme", **WHO)
    assert not again["ok"] and again["error_kind"] == "not_found"


def test_put_many_atomic_and_namespaces(tmp_path):
    root = str(tmp_path)
    bad = sync_query("put_many", root=root,
                     records={"a": {"v": 1}, "b": "bare"}, **WHO)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert sync_query("list", root=root, **WHO)["total"] == 0
    made = sync_query("put_many", root=root,
                      records={"a": {"v": 1}, "b": {"v": 2}}, **WHO)
    assert made["ok"] and made["total"] == 2
    created = sync_query("ns_create", root=root, name="prefs",
                         kind="map", **WHO)
    assert created["ok"] and created["created"] is True
    sync_query("ns_put", root=root, name="prefs", key="lang",
               value="en", **WHO)
    listed = sync_query("namespaces", root=root, **WHO)
    assert listed["total"] == 1
    assert "value" not in json.dumps(listed["items"])
    got = sync_query("namespace", root=root, name="prefs", **WHO)
    assert got["value"] == {"lang": "en"}
    sync_query("ns_create", root=root, name="count", kind="counter",
               **WHO)
    bumped = sync_query("ns_incr", root=root, name="count",
                        amount=3, **WHO)
    assert bumped["ok"] and bumped["total"] == 3
    conflicts = sync_query("conflicts", root=root, **WHO)
    assert conflicts["ok"] and conflicts["count"] == 0
    gone = sync_query("namespace", root=root, name="nope", **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_peer_run_preview_digest_history(tmp_path):
    root = str(tmp_path / "home")
    peer_db = str(tmp_path / "peer.db")
    sync_query("put", root=root, key="theme",
               value={"mode": "dark"}, **WHO)
    unconfigured = sync_query("run", root=root, **WHO)
    assert not unconfigured["ok"]
    assert unconfigured["error_kind"] == "unavailable"
    assert "NM_HUB_URL" in unconfigured["error"]
    preview_missing = sync_query("preview", root=root,
                                 peer_db=peer_db, **WHO)
    assert not preview_missing["ok"]
    assert not os.path.exists(peer_db)  # read creates no peer store
    ran = sync_query("run", root=root, peer_db=peer_db, **WHO)
    assert ran["ok"] and ran["result"]["pushed"] >= 1
    assert peer_db not in json.dumps(ran)
    digest = sync_query("digest", root=root, peer_db=peer_db, **WHO)
    assert digest["ok"] and digest["converged"] is True
    preview = sync_query("preview", root=root, peer_db=peer_db,
                         **WHO)
    assert preview["ok"]
    assert preview["preview"]["push_total"] == 0
    history = sync_query("history", root=root,
                         peer_db=peer_db, **WHO)
    assert history["total"] >= 1
    assert "peer" not in json.dumps(history["items"][0])
    peer = sync_query("peer", root=root, peer_db=peer_db, **WHO)
    assert peer["ok"] and peer["peer"]["kind"]


def test_validation_before_store_touch(tmp_path):
    root = str(tmp_path / "home")
    for fields in (
            {"key": "x", "value": "bare-string"},
            {"key": "x", "value": {"v": 1}, "hub": "false"},
            {"key": "x", "value": {"v": 1}, "workers": -1},
            {"key": "x", "value": {"v": 1}, "limit": "2"},
            {"key": 123, "value": {"v": 1}},
            {"key": "x", "value": {"v": 1}, "bogus": 1}):
        out = sync_query("put", root=root, **WHO, **fields)
        assert not out["ok"], fields
        assert out["error_kind"] == "bad_input"
    for fields in ({"amount": "2"}, {"amount": True},
                   {"amount": 1.5}):
        out = sync_query("ns_incr", root=root, name="count",
                         **WHO, **fields)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    unscoped = sync_query("list", root=root)
    assert not unscoped["ok"]
    assert unscoped["error_kind"] == "bad_input"
    assert not os.path.exists(tmp_path / "home")


def test_command_plain_words(tmp_path):
    root = str(tmp_path)
    sync_query("put", root=root, key="theme",
               value={"mode": "dark"}, **WHO)
    listed = sync_query("command", root=root, text="sync list",
                        **WHO)
    assert listed["ok"] and listed["total"] == 1
    shown = sync_query("command", root=root, text="/sync get theme",
                       **WHO)
    assert shown["ok"] and shown["record"]["key"] == "theme"
    status = sync_query("command", root=root, text="sync status")
    assert status["ok"] and status["stats"]["keys"] == 1
    junk = sync_query("command", root=root,
                      text="frobnicate everything", **WHO)
    assert not junk["ok"] and junk["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    db = home / "nomorals.db"
    db.write_bytes(b"not a database at all")
    out = sync_query("list", root=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert db.read_bytes() == b"not a database at all"
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    out = sync_query("list", root=str(link), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert str(link) not in json.dumps(out)


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = service.h_devon_sync(
        request("GET", query={"action": "specialists",
                              "limit": "2"}))
    assert status == 200
    data = json.loads(raw)
    assert data["total"] == 10 and "items" not in data
    assert "reply" not in data
    for query in ({"action": "list"},
                  {"action": "put"},
                  {"action": "status", "tenant_id": "t"},
                  {"action": "status", "limit": "false"}):
        try:
            service.h_devon_sync(request("GET", query=query))
        except HttpError as exc:
            assert exc.status == 400
        else:  # pragma: no cover
            raise AssertionError(query)
    status, _ctype, raw = service.h_devon_sync(request(
        "POST", body={"action": "put", "key": "theme",
                      "value": {"mode": "dark"}, **WHO}))
    assert status == 200
    data = json.loads(raw)
    assert data["record"]["value"] == {"mode": "dark"}
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
