"""Wave-5 museum department: corporation contract.

Package surface preserved, specialists/health/QA, parallel census
(order, error isolation, failure ledger), one-snapshot batches,
durable index (search equivalence, staleness, migration, corrupt
quarantine), companions recovery, true-labelled learning on
success AND failure, standalone proof.
"""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path

import pytest

import nomorals.museum as museum_pkg
import nomorals.museum.__main__ as museum_main
import nomorals.museum_failures as museum_failures
from nomorals.museum import (
    SPECIALISTS,
    Museum,
    MuseumIndex,
    dedupe_cards,
    hash_cards,
    learning_stats,
    metrics,
    museum_card,
    museum_health,
    parallel_map,
    qa_self_check,
    resolve_workers,
    self_proof,
    unzip_many,
    zip_many,
)
from nomorals.museum import core as museum_core
from nomorals.museum import department as dept


def _museum(tmp_path: Path, files: int = 4, **kw) -> Museum:
    downloads = tmp_path / "downloads"
    downloads.mkdir(exist_ok=True)
    for i in range(files):
        (downloads / f"song-{i}.mp3").write_bytes(b"fake" * 32)
    (downloads / "notes.txt").write_text("hello museum")
    return Museum(downloads_root=downloads,
                  museum_root=tmp_path / "museum", **kw)


def test_package_surface_preserved():
    assert museum_pkg.Museum is museum_core.Museum
    assert museum_pkg.museum_card is museum_core.museum_card
    assert museum_pkg.downloads_exhibitor is \
        museum_core.downloads_exhibitor
    assert museum_main.main is dept.main
    for name in ("apkforge_exhibitor", "library_exhibitor",
                 "vault_exhibitor", "render_hall", "render_shelf_page",
                 "render_card_detail"):
        assert name in museum_pkg.__all__


def test_specialists_health_qa(tmp_path):
    assert {"census", "exhibitors", "search", "pack-unpack",
            "companions", "failure-ledger", "index", "pipeline",
            "corporation"} <= set(SPECIALISTS)
    health = museum_health(_museum(tmp_path))
    assert health["department"] == "museum"
    assert "downloads" in health["exhibitors"]
    assert "failure_ledger" in health
    qa = qa_self_check()
    assert qa["ok"], qa["checks"]


def test_lanes_order_error_isolation_owner(monkeypatch):
    assert parallel_map(lambda n: n * n, range(40), workers=8) == \
        [n * n for n in range(40)]
    captured = parallel_map(lambda n: 1 // n, [2, 0, 1], workers=3,
                            capture_errors=True)
    assert captured[0] == 0 and captured[1]["ok"] is False
    assert resolve_workers(0, items=500) >= 500
    monkeypatch.setenv("NM_MUSEUM_WORKERS", "6")
    assert resolve_workers() == 6


def test_parallel_census_order_and_error_isolation(tmp_path):
    def slow(n: int):
        def exhibit():
            time.sleep(0.05)
            return [museum_card(id=f"slow:{n}", title=f"slow {n}",
                                kind="slow", shelf="slow",
                                path=str(tmp_path), sendable=False)]
        return exhibit

    def build(workers: int) -> Museum:
        museum = _museum(tmp_path, workers=workers)
        for n in range(6):
            museum.register_exhibitor(f"slow-{n}", slow(n))
        museum.register_exhibitor(
            "boom", lambda: (_ for _ in ()).throw(
                RuntimeError("shelf exploded")))
        return museum

    before = museum_failures.failure_count()
    serial = build(1).census()
    parallel = build(8).census()
    assert [c["id"] for c in parallel["artifacts"]] == \
        [c["id"] for c in serial["artifacts"]]
    assert parallel["errors"]["boom"].startswith("shelf exploded")
    assert parallel["count"] >= 6
    # The dead shelf landed in the failure ledger, never silent.
    assert museum_failures.failure_count() > before
    assert any(f.site == "museum.census.boom"
               for f in museum_failures.recent_failures(10))


def test_one_snapshot_serves_batch(tmp_path):
    museum = _museum(tmp_path)
    calls = {"n": 0}
    real = museum._exhibitors["downloads"]

    def counting():
        calls["n"] += 1
        return real()

    museum.register_exhibitor("downloads", counting)
    census = museum.census()
    assert calls["n"] == 1
    card = museum.find(census["artifacts"][0]["id"], census=census)
    assert card is not None
    assert museum.search("song", census=census)["count"] >= 1
    zipped = zip_many(museum, [census["artifacts"][0]["id"]])
    assert zipped["failed"] == 0
    # zip_many paid for exactly one more census, not one per card.
    assert calls["n"] == 2


def test_index_search_equivalence_and_staleness(tmp_path):
    museum = _museum(tmp_path)
    index = MuseumIndex(tmp_path / "museum" / "index.json")
    refreshed = index.refresh(museum)
    assert refreshed["cards"] >= 5
    for query in ("song", "notes", "song-1", ""):
        assert index.search(query)["count"] == \
            museum.search(query)["count"], query
    assert index.search(kind="audio-music")["count"] == 4
    assert index.search(shelf="downloads-files")["count"] >= 1
    today = time.strftime("%Y-%m-%d")
    assert index.search(date=today)["count"] >= 5
    assert index.search("song", ttl_s=3600)["stale"] is False
    assert index.search("song", ttl_s=-1)["stale"] is True
    assert index.find("downloads-audio:song-1.mp3") is not None
    index.save()
    reloaded = MuseumIndex(tmp_path / "museum" / "index.json")
    assert reloaded.stats()["cards"] == refreshed["cards"]
    assert reloaded.search("song")["count"] == 4


def test_index_migration_and_corrupt_quarantine(tmp_path):
    store = tmp_path / "index.json"
    store.write_text(json.dumps([museum_card(
        id="x:1", title="legacy", kind="k", shelf="s", path="/nope",
        sendable=False)]), encoding="utf-8")
    migrated = MuseumIndex(store)
    assert migrated.stats()["cards"] == 1
    assert any("migrated" in note for note in migrated.recovery)
    store.write_text("{not json", encoding="utf-8")
    recovered = MuseumIndex(store)
    assert recovered.stats()["cards"] == 0
    assert any(p.name.startswith("index.json.corrupt-")
               for p in tmp_path.iterdir())


def test_zip_unzip_many_and_dedupe(tmp_path):
    museum = _museum(tmp_path)
    census = museum.census()
    refs = [c["id"] for c in census["artifacts"] if c["sendable"]][:3]
    zipped = zip_many(museum, refs)
    assert zipped["failed"] == 0 and zipped["ok_count"] == 3
    zip_refs = [f"museum-zip:zips:{Path(r['zip']).name}"
                for r in zipped["results"]]
    unzipped = unzip_many(museum, zip_refs)
    assert unzipped["failed"] == 0
    # Duplicate bytes group; exhibit-only cards refuse hashing.
    downloads = tmp_path / "downloads"
    (downloads / "dupe.mp3").write_bytes(b"fake" * 32)
    cards = museum.census()["artifacts"]
    dupes = dedupe_cards(cards)
    assert dupes["count"] >= 1
    exhibit_only = museum_card(id="x:digest", title="d", kind="digest",
                               shelf="s", path=str(downloads),
                               sendable=False)
    hashed = hash_cards([exhibit_only])
    assert hashed["failed"] == 1


def test_unzip_unsafe_members_skipped(tmp_path):
    museum = _museum(tmp_path)
    store = tmp_path / "museum"
    (store / "zips").mkdir(parents=True)
    with zipfile.ZipFile(store / "zips" / "evil.zip", "w") as zf:
        zf.writestr("good.txt", b"good")
        zf.writestr("../escape.txt", b"nope")
        for i in range(20):
            zf.writestr(f"dir/f{i:02d}.txt", b"x" * 100)
    out = museum.unzip_card("museum-zip:zips:evil.zip")
    assert out["skipped"] == ["../escape.txt"]
    assert out["files"] == 21
    assert not (tmp_path / "escape.txt").exists()
    assert (Path(out["destination"]) / "dir" / "f07.txt").is_file()


def test_companions_corrupt_recovery_and_missing_cite(tmp_path):
    museum = _museum(tmp_path)
    store = tmp_path / "museum"
    store.mkdir(exist_ok=True)
    (store / "companions.json").write_text("{corrupt", encoding="utf-8")
    museum2 = _museum(tmp_path)
    assert museum2._load_companions() == []
    assert any(p.name.startswith("companions.json.corrupt-")
               for p in store.iterdir())
    census = museum2.census()
    ref = census["artifacts"][0]["id"]
    museum2.attach_companion("book-one", ref, note="theme")
    cited = museum2.cite("book-one")
    assert cited["count"] == 1 and cited["missing"] == []
    Path(census["artifacts"][0]["path"]).unlink()
    cited = museum2.cite("book-one")
    assert cited["count"] == 0 and len(cited["missing"]) == 1


def test_downloads_parallel_hashing(tmp_path):
    museum = _museum(tmp_path, files=40)
    census = museum.census()
    songs = [c for c in census["artifacts"]
             if c["kind"] == "audio-music"]
    assert len(songs) == 40
    assert all(c["hash"] for c in songs)


def test_learning_success_and_failure_true_labels(tmp_path):
    museum = _museum(tmp_path)
    museum.register_exhibitor(
        "qa-boom", lambda: (_ for _ in ()).throw(RuntimeError("dead")))
    census = museum.census()
    assert "qa-boom" in census["errors"]
    museum.search("song")
    actions = metrics()["actions"]
    assert actions["census"]["failure"] >= 1  # dead shelf = failure
    assert actions["search"]["success"] >= 1
    stats = learning_stats()
    assert stats["department"] == "museum"
    assert isinstance(stats["shared"], dict)
    assert isinstance(stats["evolution_targets"], list)


def test_standalone_proof_and_cli(capsys):
    proof = self_proof(files=6, slow_shelves=4, slow_s=0.05)
    assert proof["ok"] and proof["qa"]["ok"]
    assert proof["speed"]["parallel_census_s"] < \
        proof["speed"]["serial_census_s"]
    assert dept.main(["health"]) == 0
    assert '"department": "museum"' in capsys.readouterr().out
    assert dept.main(["doctor"]) == 0
