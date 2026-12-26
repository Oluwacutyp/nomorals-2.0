"""Wave 259: sources parity query."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

from nomorals.sources.learning import _ProbeResult
from nomorals.sources.query import (
    format_sources_query, sources_is_write, sources_query)
from nomorals.sources.watchtower import _resolve_home

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def _ctx(**kw):
    return SimpleNamespace(**kw)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = sources_query("status", root=root)
    assert out["ok"] and out["stats"]["software_records"] == 31
    assert out["stats"]["learning_entries"] == 24
    assert out["stats"]["watch_targets"] == 0
    assert out["stats"]["stores_present"] == {
        "software": False, "learning": False, "watchtower": False}
    assert "workers=0 unlimited" in out["stats"]["profile"]
    actions = sources_query("actions", root=root, limit=2)
    assert actions["total"] == 33 and len(actions["items"]) == 2
    assert "Sources actions" in format_sources_query(actions)
    specialists = sources_query("specialists", root=root, limit=3)
    assert specialists["total"] == 5 and specialists["has_more"]
    caps = sources_query("capabilities", root=root)
    assert caps["specialists"] == 5
    assert not os.path.exists(tmp_path / "home")
    assert sources_is_write("refresh_all")
    assert sources_is_write("watch-add")
    assert not sources_is_write("watchlist")
    assert not sources_is_write(123)


def test_software_reads_scoped_paged_no_create(tmp_path):
    root = str(tmp_path / "home")
    unscoped = sources_query("software", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    page = sources_query("software", root=root, limit=5, offset=5,
                         **WHO)
    assert page["ok"] and len(page["items"]) == 5
    assert page["total"] == 31 and page["has_more"]
    free = sources_query("software", root=root, license_tier="free",
                         open_source=True, limit=50, **WHO)
    assert free["ok"] and free["total"] >= 1
    assert all(r["open_source"] for r in free["items"])
    alts = sources_query("alternatives", root=root, name="Photoshop",
                         limit=2, **WHO)
    assert alts["ok"] and alts["total"] >= 3 and alts["has_more"]
    assert alts["items"][0]["is_devon"]
    record = sources_query("record", root=root, slug="gimp", **WHO)
    assert record["ok"] and record["record"]["name"] == "GIMP"
    missing = sources_query("record", root=root, name="nope-app",
                            **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert "tenant-secret" not in json.dumps(page)
    assert not os.path.exists(tmp_path / "home")


def test_watch_lifecycle_with_injected_fetcher(tmp_path):
    root = str(tmp_path)
    ctx = _ctx(watch_fetcher=lambda url, timeout: (200, b"ok", 5.0))
    added = sources_query("watch_add", root=root, name="svc",
                          url="https://svc.example", critical=True,
                          **WHO)
    assert added["ok"], added
    dupe = sources_query("watch_add", root=root, name="svc",
                         url="https://svc.example", **WHO)
    assert not dupe["ok"] and dupe["error_kind"] == "refused"
    checked = sources_query("watch_check", root=root, name="svc",
                            context=ctx, **WHO)
    assert checked["ok"] and checked["check"]["state"] == "unknown"
    listed = sources_query("watchlist", root=root, **WHO)
    assert listed["total"] == 1
    assert listed["items"][0]["samples"] == 1
    verdict = sources_query("verdict", root=root, name="svc", **WHO)
    assert verdict["ok"]
    assert verdict["verdict"]["state"] == "unknown"
    assert "insufficient baseline" in verdict["verdict"]["reason"]
    samples = sources_query("samples", root=root, name="svc", **WHO)
    assert samples["total"] == 1 and samples["items"][0]["ok"]
    incidents = sources_query("incidents", root=root, **WHO)
    assert incidents["ok"] and incidents["total"] == 0
    removed = sources_query("watch_remove", root=root, name="svc",
                            **WHO)
    assert removed["ok"]
    gone = sources_query("watch_remove", root=root, name="svc",
                         **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_learning_reads_add_remove_and_learn(tmp_path):
    root = str(tmp_path)
    entries = sources_query("learning_entries", root=root,
                            subject="economics", **WHO)
    assert entries["ok"] and entries["total"] >= 2
    subjects = sources_query("subjects", root=root, limit=3, **WHO)
    assert subjects["ok"] and subjects["total"] >= 3
    directories = sources_query("directories", root=root, **WHO)
    assert directories["ok"] and directories["total"] == 5
    added = sources_query(
        "learning_add", root=root, subject="astronomy",
        title="Stars 101", provider="Owner Picks",
        url="https://example.org/stars", format="course",
        level="beginner", **WHO)
    assert added["ok"], added
    slug = added["entry"]["slug"]
    body = b" ".join(
        f'<a href="https://example.org/{i}">economics</a>'.encode()
        for i in range(5))
    ctx = _ctx(learning_fetcher=lambda url: _ProbeResult(200, body, {}))
    learned = sources_query("learn", root=root, subject="economics",
                            context=ctx, limit=3, **WHO)
    assert learned["ok"] and learned["bands"]["unchecked"] >= 1
    removed = sources_query("learning_remove", root=root, slug=slug,
                            **WHO)
    assert removed["ok"]
    gone = sources_query("learning_remove", root=root, slug=slug,
                         **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_software_upsert_edge_falsy_zero_kept(tmp_path):
    root = str(tmp_path)
    made = sources_query(
        "software_upsert", root=root, name="Owner App",
        license_tier="Free", open_source=False, likes=0,
        categories=["tools"], platforms=["Linux"], **WHO)
    assert made["ok"], made
    assert made["record"]["likes"] == 0
    assert made["record"]["open_source"] is False
    edge = sources_query("software_edge", root=root,
                         from_slug="adobe-photoshop",
                         to_slug="owner-app", note="owner pick", **WHO)
    assert edge["ok"] and edge["added"]
    again = sources_query("software_edge", root=root,
                          from_slug="adobe-photoshop",
                          to_slug="owner-app", **WHO)
    assert again["ok"] and not again["added"]
    bad_edge = sources_query("software_edge", root=root,
                             from_slug="gimp", to_slug="missing-app",
                             **WHO)
    assert not bad_edge["ok"]
    assert bad_edge["error_kind"] == "not_found"


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path / "home")
    cases = [
        {"action": 1},
        {"action": "nope"},
        {"action": "software", "limit": 0, **WHO},
        {"action": "software", "limit": "false", **WHO},
        {"action": "software", "limit": False, **WHO},
        {"action": "software", "offset": -1, **WHO},
        {"action": "refresh_all", "workers": -1, **WHO},
        {"action": "software_upsert", "name": "X",
         "categories": "tools", **WHO},
        {"action": "verdict", "name": "svc",
         "signals": "major outage", **WHO},
        {"action": "software_upsert", "name": "X", "since_year": 0,
         **WHO},
        {"action": "software_upsert", "name": "X", "likes": -1,
         **WHO},
        {"action": "watch_add", "name": "svc",
         "url": "https://svc.example", "kind": "smoke-signal",
         **WHO},
        {"action": "watch_add", "name": "svc", "url": "svc.example",
         **WHO},
        {"action": "learning_add", "subject": "s", "title": "t",
         "provider": "p", "url": "https://example.org",
         "format": "scroll", **WHO},
        {"action": "watchlist", "state": "sideways", **WHO},
        {"action": "software", "bogus_field": 1, **WHO},
        {"action": "watchlist", "tenant_id": "bad tenant",
         "owner_id": "alice"},
        {"action": "command", "text": "sources frobnicate", **WHO},
    ]
    for case in cases:
        out = sources_query(root=root, **case)
        assert not out["ok"], case
        assert out["error_kind"] == "bad_input", case
    assert not os.path.exists(tmp_path / "home")


def test_corrupt_symlink_emptied_refused_never_touched(tmp_path):
    root = tmp_path / "home"
    (root / "data").mkdir(parents=True)
    store = root / "data" / "watchtower.json"
    store.write_text("{not json", encoding="utf-8")
    out = sources_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "watchtower" in out["error"]
    assert store.read_text(encoding="utf-8") == "{not json"
    assert not list(root.rglob("*.corrupt-*"))
    store.unlink()
    catalog = root / "software_catalog.json"
    catalog.write_text(json.dumps({"records": {}, "edges": []}),
                       encoding="utf-8")
    emptied = sources_query("software", root=str(root), **WHO)
    assert not emptied["ok"]
    assert emptied["error_kind"] == "unavailable"
    assert json.loads(catalog.read_text())["records"] == {}
    catalog.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}", encoding="utf-8")
    catalog.symlink_to(target)
    linked = sources_query("status", root=str(root))
    assert not linked["ok"] and linked["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"


def test_refresh_tick_health_metrics_qa_sanitized(tmp_path):
    root = str(tmp_path)
    body = b" ".join(
        f'<a href="https://example.org/{i}">x</a>'.encode()
        for i in range(5))
    ctx = _ctx(
        watch_fetcher=lambda url, timeout: (200, b"ok", 5.0),
        learning_fetcher=lambda url: _ProbeResult(200, body, {}),
        software_fetcher=lambda url: "")
    sources_query("watch_add", root=root, name="svc",
                  url="https://svc.example", **WHO)
    tick = sources_query("watch_tick", root=root, context=ctx,
                         workers=0, **WHO)
    assert tick["ok"] and tick["tick"]["checked"] == 1
    refreshed = sources_query("refresh_all", root=root, context=ctx,
                              workers=0, owner=True, **WHO)
    assert refreshed["ok"], refreshed
    learning = sources_query("learning_refresh", root=root,
                             context=ctx, **WHO)
    assert learning["ok"]
    software = sources_query("software_refresh", root=root,
                             name="Photoshop", context=ctx, **WHO)
    assert software["ok"] and software["total"] >= 1
    for action in ("health", "metrics", "learning", "qa"):
        out = sources_query(action, root=root, **WHO)
        assert out["ok"], (action, out)
        dumped = json.dumps(out)
        assert str(tmp_path) not in dumped
        assert "tenant-secret" not in dumped
        assert "alice-secret" not in dumped


def test_command_main_and_nm_home_seam(tmp_path, monkeypatch,
                                       capsys):
    root = str(tmp_path / "home")
    plain = sources_query("command", root=root,
                          text="alternatives Photoshop", limit=2,
                          **WHO)
    assert plain["ok"] and plain["action"] == "alternatives"
    watch = sources_query("command", root=root,
                          text="sources watch list", **WHO)
    assert watch["ok"] and watch["total"] == 0
    assert not os.path.exists(tmp_path / "home")
    from nomorals.sources.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Sources:" in capsys.readouterr().out
    assert main(["watchlist", "--root", root]) == 0
    assert not os.path.exists(tmp_path / "home")
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    assert _resolve_home(None, None) == tmp_path / "nm-home"
    assert _resolve_home("", None) == tmp_path / "nm-home"
    monkeypatch.setenv("NM_HOME", "   ")
    assert _resolve_home(None, None) == Path("~/.nomorals").expanduser()
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    out = sources_query("status")
    assert out["ok"]
    assert not os.path.exists(tmp_path / "nm-home")
