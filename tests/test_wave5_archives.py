"""Wave-5 archives department: corporation contract.

Package surface preserved, specialists/health/QA, parallel batch
lanes (order, error isolation, owner override), durable index
(cache, invalidation, search, migration, corrupt quarantine),
parallel bundle verify/extract, true-labelled learning on success
AND failure, standalone proof.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import nomorals.archives as archives_pkg
import nomorals.archives.__main__ as archives_main
from nomorals.archives import (
    SPECIALISTS,
    ArchiveIndex,
    Archivist,
    archives_health,
    create_bundle,
    create_many,
    extract_bundle,
    extract_many,
    info_many,
    learning_stats,
    metrics,
    parallel_map,
    qa_self_check,
    resolve_workers,
    scan_archives,
    self_proof,
    sha256_many,
    verify_bundle,
    verify_many,
)
from nomorals.archives import core as archives_core
from nomorals.archives import department as dept
from nomorals.core.errors import ToolError


def _ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)),
        extras={}, router=None)


def test_package_surface_preserved():
    assert archives_pkg.Archivist is archives_core.Archivist
    assert archives_pkg.create_bundle is archives_core.create_bundle
    assert archives_pkg.verify_bundle is archives_core.verify_bundle
    assert archives_pkg._BundleArchive is archives_core._BundleArchive
    assert archives_main.main is dept.main
    for name in ("detect_format", "register", "open_bundle",
                 "extract_bundle", "read_bundle_members",
                 "sha256_file", "bundle_manifest"):
        assert name in archives_pkg.__all__


def test_specialists_health_qa():
    assert {"identify", "engines", "extract-safety", "bundle-seam",
            "index", "pipeline", "corporation"} <= set(SPECIALISTS)
    health = archives_health()
    assert health["department"] == "archives"
    assert health["status"] == "ok"
    assert "zip" in health["formats"]["stdlib"]
    qa = qa_self_check()
    assert qa["ok"], qa["checks"]


def test_lanes_order_error_isolation_owner(monkeypatch):
    assert parallel_map(lambda n: n * n, range(40), workers=8) == \
        [n * n for n in range(40)]
    captured = parallel_map(lambda n: 1 // n, [2, 0, 1], workers=3,
                            capture_errors=True)
    assert captured[0] == 0 and captured[1]["ok"] is False
    assert resolve_workers(0, items=500) >= 500  # owner unlimited
    monkeypatch.setenv("NM_ARCHIVES_WORKERS", "7")
    assert resolve_workers() == 7
    monkeypatch.setenv("NM_ARCHIVES_WORKERS", "0")
    assert resolve_workers(items=64) >= 64


def test_batch_pipeline(tmp_path):
    ctx = _ctx(tmp_path)
    for i in range(6):
        (tmp_path / f"f{i}.txt").write_text(f"payload {i}\n" * 50)
    created = create_many(ctx, [
        {"paths": [f"f{i}.txt"], "dest": f"a{i}.zip", "fmt": "zip"}
        for i in range(6)])
    assert created["failed"] == 0 and created["ok_count"] == 6
    names = [f"a{i}.zip" for i in range(6)]
    infos = info_many(ctx, names)
    assert [r["format"] for r in infos["results"]] == ["zip"] * 6
    hashed = sha256_many([tmp_path / n for n in names])
    assert hashed["failed"] == 0
    assert len({r["sha256"] for r in hashed["results"]}) == 6
    extracted = extract_many(ctx, [(n, f"out{i}")
                                   for i, n in enumerate(names)])
    assert extracted["failed"] == 0
    assert (tmp_path / "out3" / "f3.txt").is_file()
    # One bad job never sinks the batch.
    mixed = extract_many(ctx, [("a0.zip", "ok-out"),
                               ("missing.zip", "bad-out")])
    assert mixed["ok_count"] == 1 and mixed["failed"] == 1


def test_index_cache_invalidation_search(tmp_path):
    bundle = tmp_path / "b.tar.gz"
    create_bundle(bundle, [("docs/readme.txt", b"hello"),
                           ("src/main.py", b"print(1)")],
                  created_by="test", kind="qa")
    index = ArchiveIndex(tmp_path / "index.json")
    first = index.refresh([bundle])
    assert first["cache_hits"] == 0 and first["failed"] == 0
    second = index.refresh([bundle])
    assert second["cache_hits"] == 1  # stat-only re-scan
    assert index.search(member="readme")["count"] == 1
    assert index.search("main.py")["count"] == 1
    assert index.search(format="tar.gz")["count"] == 1
    assert index.search(format="zip")["count"] == 0
    index.save()
    reloaded = ArchiveIndex(tmp_path / "index.json")
    assert reloaded.stats()["entries"] == 1
    assert reloaded.refresh([bundle])["cache_hits"] == 1
    # Changed bytes always re-inspect (never a stale description).
    create_bundle(bundle, [("other.txt", b"changed!")],
                  created_by="test", kind="qa")
    third = reloaded.refresh([bundle])
    assert third["cache_hits"] == 0
    assert reloaded.search(member="other.txt")["count"] == 1
    assert reloaded.search(member="readme")["count"] == 0
    # Duplicates + prune.
    twin = tmp_path / "twin.tar.gz"
    twin.write_bytes(bundle.read_bytes())
    reloaded.refresh([twin])
    assert reloaded.duplicates()["count"] == 1
    twin.unlink()
    assert reloaded.prune()["pruned"] == 1


def test_index_migration_and_corrupt_quarantine(tmp_path):
    store = tmp_path / "index.json"
    store.write_text(json.dumps({"/x/a.zip": {
        "path": "/x/a.zip", "format": "zip", "members": ["a.txt"],
        "mtime_ns": 1, "size": 2}}), encoding="utf-8")
    migrated = ArchiveIndex(store)
    assert migrated.stats()["entries"] == 1
    assert any("migrated" in note for note in migrated.recovery)
    store.write_text("{not json", encoding="utf-8")
    recovered = ArchiveIndex(store)
    assert recovered.stats()["entries"] == 0
    assert any(p.name.startswith("index.json.corrupt-")
               for p in tmp_path.iterdir())
    assert archives_health(recovered)["status"] == "degraded-recovered"


def test_scan_finds_renamed_archive(tmp_path):
    (tmp_path / "src.txt").write_text("data")
    with zipfile.ZipFile(tmp_path / "disguised.bin", "w") as zf:
        zf.write(tmp_path / "src.txt", "src.txt")
    (tmp_path / "plain.txt").write_text("not an archive")
    scan = scan_archives(tmp_path)
    assert scan["archives_found"] == 1
    assert scan["by_format"] == {"zip": 1}


def test_bundle_parallel_verify_and_extract(tmp_path):
    members = [(f"m{i:02d}.txt", (f"member {i}\n" * 200).encode())
               for i in range(24)]
    bundle = tmp_path / "big.zip"
    create_bundle(bundle, members, created_by="test", kind="qa",
                  container="zip")
    verdict = verify_bundle(bundle, workers=8)
    assert verdict["ok"] and verdict["checked"] == 24
    out = extract_bundle(bundle, tmp_path / "out", workers=8)
    assert out["extracted"] == 25  # 24 members + manifest
    assert (tmp_path / "out" / "m07.txt").read_text().startswith(
        "member 7")
    # Tampered member is named by the parallel verifier.
    with zipfile.ZipFile(bundle, "a") as zf:
        zf.writestr("m03.txt", b"tampered")
    bad = verify_bundle(bundle, workers=8)
    assert not bad["ok"]
    assert any("m03.txt" in p for p in bad["problems"])
    many = verify_many([bundle, bundle])
    assert many["failed"] == 2  # mismatch is failure, never success


def test_extract_bundle_refuses_unsafe(tmp_path):
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../escape.txt", b"nope")
    with pytest.raises(ToolError, match="unsafe"):
        extract_bundle(evil, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


def test_learning_success_and_failure_true_labels(tmp_path):
    ctx = _ctx(tmp_path)
    (tmp_path / "good.txt").write_text("hello")
    Archivist(ctx).create(["good.txt"], "good.zip")
    (tmp_path / "corrupt.zip").write_bytes(b"PK\x03\x04" + b"\x00" * 64)
    note = Archivist(ctx).info("corrupt.zip")
    assert note.get("note")  # honest unreadable, not a fake success
    actions = metrics()["actions"]
    assert actions["create"]["success"] >= 1
    assert actions["info"]["failure"] >= 1
    stats = learning_stats()
    assert stats["department"] == "archives"
    assert isinstance(stats["shared"], dict)
    assert isinstance(stats["evolution_targets"], list)


def test_retry_backoff():
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("transient")
        return "landed"

    assert dept.with_retry(flaky, attempts=3, backoff_s=0.001) == "landed"
    with pytest.raises(OSError):
        dept.with_retry(lambda: (_ for _ in ()).throw(OSError("x")),
                        attempts=2, backoff_s=0.001)


def test_standalone_proof_and_cli(capsys):
    proof = self_proof(archives=6, size_kib=256)
    assert proof["ok"] and proof["qa"]["ok"]
    assert proof["speed"]["hashes_equal"]
    assert proof["speed"]["cache_hits"] == 6
    assert dept.main(["health"]) == 0
    assert '"department": "archives"' in capsys.readouterr().out
    assert dept.main(["doctor"]) == 0


def test_nested_depth_semantics(tmp_path):
    import io
    ctx = _ctx(tmp_path)
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("hello.txt", "hi")
    with zipfile.ZipFile(tmp_path / "outer.zip", "w") as zf:
        zf.writestr("inner.zip", inner.getvalue())
    a = Archivist(ctx)
    off = a.extract("outer.zip", dest="off", max_depth=0)
    assert off["extracted"] == 1  # nesting off: inner stays closed
    assert any(not r.get("opened", True) for r in off["nested"])
    unlimited = a.extract("outer.zip", dest="unlimited", max_depth=-1)
    assert "hello.txt" in " ".join(unlimited["files"])
