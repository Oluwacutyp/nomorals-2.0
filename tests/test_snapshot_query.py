"""Wave 153: snapshot parity composition."""
from nomorals.browser.snapshot import SnapshotStore
from nomorals.tools.snapshot import (
    SNAPSHOT_QUERY_ACTIONS, format_snapshot_query, snapshot_query)


def _fetcher(url):
    if "wayback" in url or "archive.org" in url:
        if "available" in url:
            return b'{"archived_snapshots":{"closest":' \
                   b'{"url":"https://web.archive.org/x"}}}'
        return b"<html><body>archived words</body></html>"
    return (b"<html><head><title>T</title></head>"
            b"<body>alpha line\nbeta line</body></html>")


def _seeded(tmp_path, n=3):
    store = SnapshotStore(str(tmp_path))
    ids = []
    for i in range(n):
        out = snapshot_query(
            "capture", url=f"https://example.com/{i}",
            store=store, fetcher=_fetcher, renderer=None)
        assert out["ok"], out
        ids.append(out["snapshot"]["id"])
    return store, ids


def test_home_catalogue_paged_no_store_touch(tmp_path):
    home = snapshot_query("home", home=str(tmp_path), limit=4)
    home2 = snapshot_query("home", home=str(tmp_path), limit=4,
                           offset=4)
    assert home["ok"] and home["has_more"]
    assert home["total"] == len(SNAPSHOT_QUERY_ACTIONS) == 13
    assert not {r["name"] for r in home["catalogue"]} & \
        {r["name"] for r in home2["catalogue"]}
    assert "capture" in home["post_only"]
    assert not (tmp_path / "snapshots").exists()
    sources = snapshot_query("sources", limit=2)
    assert sources["total"] == 3 and sources["has_more"]
    assert "never sole evidence" in sources["catalogue"][1]["note"]


def test_validation_before_store_or_network(tmp_path):
    def boom(url):  # pragma: no cover - must never run
        raise AssertionError("network touched")
    for kwargs in ({"action": "nope"},
                   {"action": "list", "limit": True},
                   {"action": "list", "offset": -1},
                   {"action": "capture", "url": "ftp://x"},
                   {"action": "seed", "url": "https://x",
                    "source": "devon-browser"},
                   {"action": "show"},
                   {"action": "retention"},
                   {"action": "retention", "days": -1},
                   {"action": "prune", "days": True},
                   {"action": "list", "kind": "bogus"},
                   {"action": "list", "source": "bogus"},
                   {"action": "prune", "dry_run": "yes"}):
        out = snapshot_query(home=str(tmp_path), fetcher=boom,
                             **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs
    assert not (tmp_path / "snapshots").exists()


def test_capture_list_show_paged(tmp_path):
    store, ids = _seeded(tmp_path)
    page1 = snapshot_query("list", store=store, limit=2)
    page2 = snapshot_query("list", store=store, limit=2, offset=2)
    seen = [r["id"] for r in page1["snapshots"]
            + page2["snapshots"]]
    assert page1["total"] == 3 and page1["has_more"]
    assert len(seen) == len(set(seen)) == 3
    row = page1["snapshots"][0]
    assert row["kind"] == "capture"
    assert row["source"] == "devon-browser"
    assert len(row["content_hash"]) == 64
    status = snapshot_query("status", store=store, limit=1)
    assert status["held"] == 3 and status["bytes"] > 0
    amb = snapshot_query("show", ref=ids[0][:8], store=store)
    assert not amb["ok"] and amb["error_kind"] == "bad_input"
    shown = snapshot_query("show", ref=ids[0], store=store)
    assert shown["ok"] and shown["snapshot"]["id"] == ids[0]
    by_url = snapshot_query("show", ref="https://example.com/1",
                            store=store)
    assert by_url["ok"] and by_url["snapshot"]["url"].endswith("/1")


def test_cite_paged_and_not_found(tmp_path):
    store, ids = _seeded(tmp_path, n=1)
    cite = snapshot_query("cite", ref=ids[0], store=store, limit=1)
    assert cite["ok"] and "as captured on" in cite["cite"]
    assert cite["total"] >= 1 and cite["count"] == 1
    ghost = snapshot_query("show", ref="ghost", store=store)
    assert not ghost["ok"] and ghost["error_kind"] == "not_found"
    ghost2 = snapshot_query("verify", ref="ghost", store=store)
    assert ghost2["error_kind"] == "not_found"


def test_verify_prefix_and_integrity(tmp_path):
    store, ids = _seeded(tmp_path, n=1)
    ok = snapshot_query("verify", ref=ids[0][:12], store=store)
    assert ok["ok"] and ok["id"] == ids[0]
    snap = store.get(ids[0])
    from pathlib import Path
    Path(snap.dom_path).write_text("tampered", encoding="utf-8")
    bad = snapshot_query("verify", ref=ids[0], store=store)
    assert not bad["ok"] and bad["error_kind"] == "integrity"


def test_seed_reference_and_upstream(tmp_path):
    store = SnapshotStore(str(tmp_path))
    out = snapshot_query("seed", url="https://example.com/old",
                         source="wayback", store=store,
                         fetcher=_fetcher)
    assert out["ok"] and out["snapshot"]["kind"] == "reference"
    assert "never sole evidence" in out["receipt"]
    refs = snapshot_query("list", kind="reference", store=store)
    assert refs["total"] == 1
    caps = snapshot_query("list", kind="capture", store=store)
    assert caps["total"] == 0

    def dead(url):
        raise OSError("down")
    failed = snapshot_query("capture", url="https://example.com/x",
                            store=store, fetcher=dead, renderer=None)
    assert not failed["ok"] and failed["error_kind"] == "upstream"


def test_retention_prune_dry_and_format(tmp_path):
    store, ids = _seeded(tmp_path, n=2)
    kept = snapshot_query("prune", days=0, store=store)
    assert kept["ok"] and kept["removed_count"] == 0
    preview = snapshot_query("prune", days=0, dry_run=True,
                             store=store)
    assert preview["ok"] and preview["would_remove"] == []
    ret = snapshot_query("retention", days=30, store=store)
    assert ret["ok"] and ret["retention_days"] == 30
    assert SnapshotStore(str(tmp_path)).retention_days == 30
    home = format_snapshot_query(snapshot_query("home", limit=3))
    assert "Snapshots —" in home and "status:" in home
    listed = format_snapshot_query(
        snapshot_query("list", store=store))
    assert "2 held" in listed and "example.com" in listed
    err = format_snapshot_query(
        snapshot_query("show", ref="ghost", store=store))
    assert err.startswith("Snapshots:")
