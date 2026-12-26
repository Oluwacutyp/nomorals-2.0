"""Wave 176: wiki parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.wiki import format_wiki_query, wiki_query
from nomorals.wiki import search_pages
from nomorals.wiki.index import duplicate_pages, related_pages
from nomorals.wiki.pages import Page
from nomorals.wiki.store import WikiStore


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path / "home")),
        memory=None)


def _seed(ctx, n=6):
    for i in range(n):
        out = wiki_query(
            "create", context=ctx, title=f"Page {i}",
            body=f"alpha topic {i} [[Page {(i + 1) % n}]] [[Ghost]]",
            category="Core" if i % 2 == 0 else "Ops",
            tags=["alpha", f"t{i}"], order=i)
        assert out["ok"], out


def test_catalogue_paged_nothing_created(tmp_path):
    ctx = _ctx(tmp_path)
    seen = []
    for offset in range(0, 44, 7):
        out = wiki_query("actions", context=ctx, limit=7, offset=offset)
        assert out["ok"] and out["total"] == 44
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 44
    assert "create" in out["post_only"] and "search" not in out["post_only"]
    assert not (tmp_path / "home").exists()  # catalogue creates nothing
    types = wiki_query("types", context=ctx, limit=3, offset=6)
    assert types["total"] == 7 and types["count"] == 1
    assert not (tmp_path / "home").exists()
    status = wiki_query("status", context=ctx)
    assert status["ok"] and status["counts"]["pages"] == 0
    assert "wiki status:" in format_wiki_query(status)
    assert "provenance:" in format_wiki_query(status)
    assert not wiki_query("nope", context=ctx)["ok"]
    assert not wiki_query("actions", context=ctx, limit=True)["ok"]
    assert not wiki_query("actions", context=ctx, offset=-1)["ok"]
    assert not (tmp_path / "home").exists()


def test_reads_paged_no_repeat_skip(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx)
    seen = []
    for offset in range(0, 6, 2):
        out = wiki_query("list", context=ctx, limit=2, offset=offset)
        assert out["ok"] and out["total"] == 6 and out["count"] == 2
        assert out["has_more"] is (offset < 4)
        seen += [p["slug"] for p in out["pages"]]
    assert len(seen) == len(set(seen)) == 6
    core = wiki_query("list", context=ctx, category="core")
    assert core["total"] == 3
    hits, seen_hits = [], []
    for offset in range(0, 6, 4):
        out = wiki_query("search", context=ctx, query="alpha",
                         limit=4, offset=offset)
        assert out["total"] == 6
        seen_hits += [r["slug"] for r in out["results"]]
    assert len(seen_hits) == len(set(seen_hits)) == 6
    assert wiki_query("search", context=ctx, query="alpha",
                      tag="t3")["total"] == 1
    read = wiki_query("read", context=ctx, slug="PAGE-0")
    assert read["ok"] and read["page"]["title"] == "Page 0"
    links = wiki_query("links", context=ctx, slug="page-0", limit=1)
    assert links["total"] == 2 and links["has_more"]
    assert links["links"][0]["slug"] == "page-1"
    backs = wiki_query("backlinks", context=ctx, slug="page-1")
    assert [r["slug"] for r in backs["backlinks"]] == ["page-0"]
    broken = wiki_query("broken", context=ctx, limit=2, offset=4)
    assert broken["total"] == 6 and broken["count"] == 2
    assert all(r["target"] == "Ghost" for r in broken["broken"])
    assert wiki_query("orphans", context=ctx)["total"] == 0
    nav = wiki_query("nav", context=ctx, slug="page-0")
    assert nav["ok"] and nav["next"]
    assert wiki_query("sitemap", context=ctx)["total"] == 6
    assert wiki_query("sidebar", context=ctx)["total"] == 6
    cats = wiki_query("categories", context=ctx)
    assert [r["category"] for r in cats["categories"]] == ["Core", "Ops"]
    canon = wiki_query("canonical", context=ctx)
    assert canon["total"] == 5 and canon["dangling_parents"] == []
    assert "wiki list:" in format_wiki_query(
        wiki_query("list", context=ctx, limit=2))


def test_write_lifecycle(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, 3)
    edited = wiki_query("edit", context=ctx, slug="page-0",
                        body="alpha rewritten [[Page 1]]", note="v2")
    assert edited["ok"] and edited["page"]["revisions"] == 1
    hist = wiki_query("history", context=ctx, slug="page-0")
    assert hist["total"] == 1 and hist["revisions"][0]["rev"] == 1
    reverted = wiki_query("revert", context=ctx, slug="page-0", rev=1)
    assert reverted["ok"] and "topic 0" in reverted["page"]["body"]
    bad_rev = wiki_query("revert", context=ctx, slug="page-0", rev=99)
    assert not bad_rev["ok"] and bad_rev["error_kind"] == "not_found"
    retitled = wiki_query("retitle", context=ctx, slug="page-0",
                          title="Renamed Zero")
    assert retitled["page"]["slug"] == "page-0"
    meta = wiki_query("metadata", context=ctx, slug="page-1",
                      type="Runbook", summary="s", tags="x,y", order=9)
    assert meta["ok"] and meta["page"]["type"] == "runbook"
    assert meta["page"]["tags"] == ["x", "y"]
    moved = wiki_query("move", context=ctx, slug="page-2",
                       new_slug="third-page")
    assert moved["ok"] and moved["slug"] == "third-page"
    assert wiki_query("read", context=ctx,
                      slug="page-2")["error_kind"] == "not_found"
    dup = wiki_query("move", context=ctx, slug="page-1",
                     new_slug="third-page")
    assert not dup["ok"] and dup["error_kind"] == "not_found"
    child = wiki_query("create", context=ctx, title="Child",
                       body="child body")
    assert child["ok"]
    reparented = wiki_query("reparent", context=ctx, slug="child",
                            parent="page-0")
    assert reparented["ok"] and reparented["page"]["parent"] == "page-0"
    templ = wiki_query("template", context=ctx, type="howto",
                       title="How To Wiki")
    assert templ["ok"] and templ["slug"] == "how-to-wiki"
    imported = wiki_query(
        "import", context=ctx,
        text="---\ntitle: Imported\ntype: Guide\ntags: a, b\n---\n"
             "imported body")
    assert imported["ok"] and imported["page"]["type"] == "guide"
    canon = wiki_query("canonical_new", context=ctx, slug="overview")
    assert canon["ok"] and canon["slug"] == "overview"
    again = wiki_query("canonical_new", context=ctx, slug="overview")
    assert not again["ok"] and again["error_kind"] == "not_found"
    board = wiki_query("board", context=ctx, slug="page-0")
    assert board["ok"] and board["board_id"]
    removed = wiki_query("remove", context=ctx, slug="child")
    assert removed["ok"] and removed["removed"] is True
    assert wiki_query("remove", context=ctx,
                      slug="child")["error_kind"] == "not_found"


def test_validation_before_store_touch(tmp_path):
    ctx = _ctx(tmp_path)
    store_file = tmp_path / "home" / "wiki" / "wiki.json"
    bad = [
        ("create", {"title": "X", "body": "y", "order": True}),
        ("create", {"title": "X", "body": "y", "order": "x"}),
        ("create", {"title": "!!!", "body": "y"}),
        ("create", {"title": "X", "body": "y", "type": "nope"}),
        ("create", {"title": "X", "body": "y",
                    "cover": "/etc/passwd.png"}),
        ("create", {"title": "X", "body": "y", "tags": [1]}),
        ("create", {"title": "", "body": "y"}),
        ("search", {"query": ""}),
        ("read", {"slug": ""}),
        ("revert", {"slug": "x", "rev": True}),
        ("revert", {"slug": "x", "rev": 0}),
        ("duplicates", {"threshold": float("nan")}),
        ("duplicates", {"threshold": 2}),
        ("stale", {"days": -1}),
        ("template", {"type": "nope", "title": "T"}),
        ("import", {"text": "no frontmatter body"}),
        ("move", {"slug": "x", "new_slug": "!!!"}),
        ("canonical_new", {"slug": "nope"}),
        ("metadata", {"slug": "x"}),
        ("restore", {"payload": {"pages": []}}),
        ("restore", {"payload": {"pages": {"x": {"slug": "x"}}}}),
        ("list", {"limit": 0}),
        ("list", {"bogus": 1}),
        ("list", {"slug": 5}),
    ]
    for action, kw in bad:
        out = wiki_query(action, context=ctx, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            (action, kw, out)
    assert not store_file.exists()  # validation touched nothing
    missing = wiki_query("read", context=ctx, slug="ghost")
    assert missing["error_kind"] == "not_found"
    mem = wiki_query("from_memory", context=ctx, query="alpha")
    assert not mem["ok"] and mem["error_kind"] == "unavailable"


def test_sibling_garbage_root_fixes(tmp_path):
    store = WikiStore(tmp_path / "w.json")
    page = store.create("Alpha", "alpha body", type="Guide",
                        tags="one,two", order=1)
    assert page.type == "guide" and page.tags == ["one", "two"]
    for kw in ({"order": "x"}, {"order": True}, {"tags": [1]},
               {"category": 5}):
        with pytest.raises(ValueError):
            store.create("Beta", "beta body", **kw)
    assert store.get("beta") is None  # garbage created nothing
    with pytest.raises(ValueError):
        store.update_metadata("alpha", summary="new", order="x")
    assert store.get("alpha").summary == ""  # no half-apply
    assert store.update_metadata("alpha", tags="xyz") is True
    assert store.get("alpha").tags == ["xyz"]  # never char-exploded
    store.update("alpha", "alpha v2")
    assert store.revert("alpha", True) is False  # bool is not rev 1
    assert store.get("alpha").body == "alpha v2"
    with pytest.raises(ValueError):
        store.audit("x")
    with pytest.raises(ValueError):
        store.audit(True)
    with pytest.raises(ValueError):
        search_pages(store, "alpha", limit="x")
    with pytest.raises(ValueError):
        related_pages(store, "alpha", limit=True)
    with pytest.raises(ValueError):
        duplicate_pages(store, threshold=float("nan"))
    imported = store.import_markdown(
        "---\ntitle: Imp\ntype: Guide\norder: xyz\n---\nimp body")
    assert imported.type == "guide" and imported.order is None
    poisoned = Page.from_dict({"slug": "Zed", "title": "Zed",
                               "tags": "abc", "order": "x",
                               "revisions": "no", "type": "Nope"})
    assert poisoned.slug == "zed" and poisoned.tags == ["abc"]
    assert poisoned.order is None and poisoned.revisions == []
    assert poisoned.type == "guide"
    store.restore({"pages": {"zed": {"slug": "zed", "title": "Zed",
                                     "body": "z", "tags": "abc",
                                     "order": "x"}}})
    assert [p.slug for p in store.list_pages()]  # sort never crashes
    with pytest.raises(ValueError):
        store.backup(tmp_path)  # a directory is not a backup file
    with pytest.raises(ValueError):
        store.restore({"pages": {}}, replace="yes")


def test_ops_export_backup_restore_confinement(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, 4)
    for action in ("health", "doctor", "integrity", "stats", "graph",
                   "learning"):
        out = wiki_query(action, context=ctx)
        assert out["ok"], (action, out)
    assert wiki_query("stale", context=ctx, days=0)["ok"]
    related = wiki_query("related", context=ctx, slug="page-0", limit=2)
    assert related["ok"] and related["total"] >= 2
    assert wiki_query("duplicates", context=ctx,
                      threshold=0.5)["ok"]
    audit, seen = None, []
    for offset in range(0, 4, 3):
        audit = wiki_query("audit", context=ctx, limit=3, offset=offset)
        seen += [(r["event"], r["slug"]) for r in audit["audit"]]
    assert audit["total"] == 4 and len(seen) == 4
    exported = wiki_query("export", context=ctx, limit=3, offset=3)
    assert exported["total"] == 4 and exported["count"] == 1
    assert exported["schema"] == "nomorals.wiki.export/v1"
    ws = tmp_path / "ws"
    ws.mkdir()
    backed = wiki_query("backup", context=ctx, path="wiki-backup.json",
                        confine_root=str(ws))
    assert backed["ok"] and Path(backed["backup"]).is_file()
    escape = wiki_query("backup", context=ctx, path="../escape.json",
                        confine_root=str(ws))
    assert not escape["ok"] and escape["error_kind"] == "refused"
    payload = json.loads(Path(backed["backup"]).read_text())
    restored = wiki_query("restore", context=ctx, payload=payload)
    assert restored["ok"] and restored["total"] == 4
    repaired = wiki_query("repair", context=ctx)
    assert repaired["ok"] and repaired["actions"]


def test_endpoint_get_reads_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _, payload = ep.h_devon_wiki(
        req("GET", {"action": "actions", "limit": "5", "offset": "5"}))
    assert status == 200
    data = json.loads(payload)
    assert data["count"] == 5 and data["total"] == 44
    for action in ("create", "edit", "remove", "backup", "restore"):
        with pytest.raises(HttpError) as exc:
            ep.h_devon_wiki(req("GET", {"action": action}))
        assert exc.value.status == 400
    status, _, payload = ep.h_devon_wiki(req("POST", body={
        "action": "create", "title": "Endpoint Page",
        "body": "endpoint alpha body", "tags": ["alpha"]}))
    assert status == 200
    assert json.loads(payload)["slug"] == "endpoint-page"
    status, _, payload = ep.h_devon_wiki(
        req("GET", {"action": "search", "query": "alpha"}))
    assert status == 200 and json.loads(payload)["total"] == 1
    with pytest.raises(HttpError) as exc:
        ep.h_devon_wiki(req("GET", {"action": "read", "slug": "ghost"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        ep.h_devon_wiki(req("POST", body={
            "action": "backup", "path": "/etc/wiki.json"}))
    assert exc.value.status == 403
    ws = tmp_path / "home" / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    status, _, payload = ep.h_devon_wiki(req("POST", body={
        "action": "backup", "path": "wiki.json"}))
    assert status == 200 and (ws / "wiki.json").is_file()
    with pytest.raises(HttpError) as exc:
        ep.h_devon_wiki(req("POST", body={"action": "list",
                                          "limit": True}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        ep.h_devon_wiki(req("GET", {"action": "from_memory",
                                    "query": "alpha"}))
    assert exc.value.status == 400  # write: POST-only
