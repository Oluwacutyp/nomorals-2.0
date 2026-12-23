"""Wave-14 archives: specialist bench + honest labels.

Covers the split into identify/safety/digest/bundle/pipeline/
index/learning specialists, magic-beats-extension identification,
member audit, manifest compare/verify, index cache honesty
(cached error stays failure), scan root honesty, batch ok
semantics, retry validation, QA true label, standalone proof.
"""

from __future__ import annotations

import importlib
import json
import zipfile
from pathlib import Path

import pytest

import nomorals.archives as archives
import nomorals.archives.bundle
import nomorals.archives.core
import nomorals.archives.department
import nomorals.archives.digest
import nomorals.archives.identify
import nomorals.archives.index
import nomorals.archives.learning
import nomorals.archives.pipeline
import nomorals.archives.safety
from nomorals.archives import department as dept


def test_specialists_are_real_modules():
    for name, spec in dept.SPECIALISTS.items():
        module = importlib.import_module(spec["module"])
        assert module is not None, name
    for sub in ("identify", "safety", "digest", "bundle", "core",
                "pipeline", "index", "learning", "department"):
        assert importlib.import_module(f"nomorals.archives.{sub}")


def test_magic_beats_extension(tmp_path):
    renamed = tmp_path / "actually.tar.gz"
    with zipfile.ZipFile(renamed, "w") as zf:
        zf.writestr("x.txt", "x")
    assert archives.detect_format(renamed) == "zip"
    assert archives.detect_file_magic(renamed) == "zip"
    plain = tmp_path / "notes.zip"
    plain.write_text("not an archive")
    # No magic: extension hint only (documented fallback).
    assert archives.detect_format(plain) == "zip"
    zstd = tmp_path / "blob.bin"
    zstd.write_bytes(b"\x28\xb5\x2f\xfd" + b"\x00" * 32)
    assert archives.detect_format(zstd) == "zstd"


def test_member_audit_and_within_root(tmp_path):
    audit = archives.audit_members(
        ["a.txt", "a.txt", "../escape", "/abs", "C:\\win", "ok/b.txt"])
    assert not audit["ok"] and audit["risk"] == "hostile"
    assert audit["duplicates"] == ["a.txt"]
    assert len(audit["unsafe"]) == 3
    clean = archives.audit_members(["a.txt", "b/c.txt"])
    assert clean["ok"] and clean["risk"] == "clean"
    assert archives.within_root(tmp_path, tmp_path / "a.txt")
    assert not archives.within_root(tmp_path, tmp_path.parent / "x")


def test_digest_manifest_compare_and_verify(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"alpha")
    (tmp_path / "b.txt").write_bytes(b"beta")
    manifest = archives.bundle_manifest(
        [{"name": "a.txt", "size": 5,
          "sha256": archives.sha256_file(tmp_path / "a.txt")},
         {"name": "b.txt", "size": 4,
          "sha256": archives.sha256_file(tmp_path / "b.txt")}],
        created_by="test")
    verdict = archives.verify_manifest_files(tmp_path, manifest)
    assert verdict["ok"] and verdict["checked"] == 2
    (tmp_path / "b.txt").write_bytes(b"tampered!")
    verdict = archives.verify_manifest_files(tmp_path, manifest)
    assert not verdict["ok"] and verdict["failed"][0]["name"] == "b.txt"
    hashed = archives.hash_files([tmp_path / "a.txt",
                                  tmp_path / "missing.txt"])
    assert hashed[0]["ok"] and not hashed[1]["ok"]
    with pytest.raises(Exception):
        archives.bundle_manifest([("a.txt", b"x")], created_by="t")
    with pytest.raises(Exception):
        archives.bundle_manifest(
            [{"name": "a.txt"}, {"name": "a.txt"}], created_by="t")


def test_index_cache_error_stays_failure(tmp_path):
    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"PK\x03\x04" + b"\x00" * 64)
    index = archives.ArchiveIndex(tmp_path / "index.json")
    first = index.refresh([corrupt, corrupt])  # deduped
    assert first["failed"] == 1 and len(first["results"]) == 1
    second = index.refresh([corrupt])
    assert second["cache_hits"] == 1
    assert second["failed"] == 1  # cached error never laundered
    assert second["results"][0]["ok"] is False
    index.save()
    reloaded = archives.ArchiveIndex(tmp_path / "index.json")
    assert reloaded.stats()["entries"] == 1
    limited = index.search(limit=0)
    assert limited["count"] == 0 and limited["total"] == 1
    with pytest.raises(ValueError):
        index.search(limit=-1)
    # Corrupt size in a hand-edited store never crashes health.
    data = json.loads((tmp_path / "index.json").read_text())
    for entry in data["entries"].values():
        entry["size"] = "not-a-number"
    (tmp_path / "index.json").write_text(json.dumps(data))
    assert archives.ArchiveIndex(
        tmp_path / "index.json").stats()["indexed_bytes"] == 0


def test_scan_root_honesty_and_by_format(tmp_path):
    missing = archives.scan_archives(tmp_path / "nope")
    assert missing["ok"] is False and missing["archives_found"] == 0
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("member.txt", "hi")
    (tmp_path / "plain.txt").write_text("hello")
    index = archives.ArchiveIndex()
    # Pre-existing index entry must not pollute by_format.
    index.entries["/elsewhere/old.tar"] = {"format": "tar", "size": 1}
    scan = archives.scan_archives(tmp_path, index=index)
    assert scan["ok"] and scan["archives_found"] == 1
    assert scan["by_format"] == {"zip": 1}


def test_pipeline_validation_and_retry():
    with pytest.raises(ValueError):
        dept.resolve_workers("many")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        dept.with_retry(lambda: 1, backoff_s=-1)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("transient")
        return "ok"

    assert dept.with_retry(flaky, attempts=3, backoff_s=0.001,
                           max_backoff_s=0.002) == "ok"
    assert dept.parallel_map(lambda n: n + 1, [1, 2], owner=True) == [2, 3]


def test_qa_and_proof_and_cli(capsys):
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"member-audit", "manifest-compare",
            "magic-beats-extension", "learning-wired"} <= names
    proof = dept.self_proof(archives=4, size_kib=64)
    assert proof["ok"] and all(proof["checks"].values())
    assert dept.main(["specialists"]) == 0
    assert "identify" in capsys.readouterr().out
    assert dept.main(["metrics"]) == 0
