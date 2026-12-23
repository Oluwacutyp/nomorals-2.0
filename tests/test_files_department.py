"""Files department corporation: index lanes, search/dedupe/verify,
recovery, learning wiring, health, standalone proof."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.files import (
    FileStore,
    files_health,
    learning_stats,
    parallel_map,
    qa_self_check,
    resolve_workers,
    self_proof,
)
from nomorals.files.chat import file_action
from nomorals.files.department import metrics, record_outcome
from nomorals.files.store import INDEX_NAME


def _ctx(home: Path):
    settings = SimpleNamespace(
        home_path=home, workspace_dir=home / "workspace",
        resolve=lambda rel: home / rel)
    return SimpleNamespace(settings=settings)


@pytest.fixture()
def store(tmp_path):
    home = tmp_path / "home"
    downloads = home / "data" / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "a.txt").write_text("alpha")
    (downloads / "b.txt").write_text("alpha")  # duplicate of a
    (downloads / "c.pdf").write_bytes(b"%PDF-fake")
    ctx = _ctx(home)
    st = FileStore(ctx)
    for name in ("a.txt", "b.txt", "c.pdf"):
        st.shelve(f"downloads:{name}")
    return ctx, st


def test_parallel_index_search_dedupe_verify(store):
    _ctx_, st = store
    index = st.scan_index(workers=4)
    assert len(index["entries"]) == 3
    assert index["workers"] == 3  # capped by item count
    assert (st.root / INDEX_NAME).is_file()
    rescan = st.scan_index(workers=4)
    assert rescan["cache_hits"] == 3  # unchanged bytes reuse hashes
    found = st.search("a.txt")
    assert found["count"] == 1 and found["source"] == "index"
    assert st.search("", kind="document")["count"] >= 2
    dupes = st.duplicates()
    assert dupes["group_count"] == 1
    assert dupes["groups"][0]["count"] == 2
    verdict = st.verify()
    assert verdict["ok"] and verdict["checked"] == 3


def test_verify_names_missing_changed_extra(store):
    _ctx_, st = store
    st.scan_index()
    shelf = next(st.root.glob("files-*"))
    victim = next(shelf.iterdir())
    victim.write_text("tampered longer content")
    (st.root / "files-documents" / "extra.txt").write_text("new")
    verdict = st.verify()
    assert not verdict["ok"]
    assert verdict["changed"] or verdict["extra"]
    assert any("extra.txt" in p for p in verdict["extra"])


def test_corrupt_index_quarantined_and_rebuilt(store):
    _ctx_, st = store
    st.scan_index()
    (st.root / INDEX_NAME).write_text("{not json")
    loaded = st.load_index()
    assert loaded["recovery"] and loaded["entries"] == {}
    assert list(st.root.glob(f"{INDEX_NAME}.corrupt-*"))
    rebuilt = st.scan_index()
    assert len(rebuilt["entries"]) == 3


def test_legacy_index_migrated(store):
    _ctx_, st = store
    (st.root / INDEX_NAME).write_text(json.dumps(
        {"files": [{"path": "files-documents/a.txt", "sha256": "x"}]}))
    loaded = st.load_index()
    assert loaded["schema"] == "nomorals.files.index/v1"
    assert "files-documents/a.txt" in loaded["entries"]
    assert loaded["recovery"]


def test_file_action_new_verbs_and_learning(store, monkeypatch,
                                            tmp_path):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    ctx, st = store
    for verb in ("index", "dedupe", "verify", "health", "stats",
                 "kinds"):
        out = file_action(ctx, verb, store=st)
        assert out["ok"], (verb, out)
        assert out["action"] == verb and "latency_ms" in out
    out = file_action(ctx, "search", query="a.txt", store=st)
    assert out["ok"] and out["count"] == 1
    bad = file_action(ctx, "info", ref="downloads:nope.txt", store=st)
    assert not bad["ok"]
    unknown = file_action(ctx, "frobnicate", store=st)
    assert not unknown["ok"]
    denied = file_action(ctx, "send", ref="files:files-documents/a.txt",
                         platform="telegram", chat_id="1", store=st)
    assert not denied["ok"]
    stats = learning_stats()
    assert stats["local"]["calls"] >= 8
    assert stats["local"]["failures"] >= 2
    shared = stats["shared"]
    if shared.get("known", True) and shared.get("graded"):
        assert shared["graded"] >= 1


def test_owner_unlimited_workers_and_lane_order():
    assert resolve_workers(0, items=500) >= 500
    assert resolve_workers(2, items=500) == 2
    assert parallel_map(lambda n: n * 2, range(30), workers=6) == \
        [n * 2 for n in range(30)]
    captured = parallel_map(lambda n: 1 // n, [2, 0, 1], workers=3,
                            capture_errors=True)
    assert captured[0] == 0 and captured[1]["ok"] is False


def test_health_qa_and_record_outcome(store):
    _ctx_, st = store
    health = files_health(st)
    assert health["status"] in ("ok", "degraded-recovered")
    assert "store" in health["specialists"]
    assert qa_self_check()["ok"]
    outcome = record_outcome("test_probe", False, detail="errored: x")
    assert isinstance(outcome, dict)
    assert metrics()["failures"] >= 1


def test_standalone_proof():
    proof = self_proof(files=6, size_kib=64)
    assert proof["ok"] and proof["verify_ok"]
    assert proof["speed"]["hashes_equal"]
    assert proof["duplicate_groups"] >= 1
