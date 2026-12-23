"""Wave-14 execbox artifacts: compile cache + department wiring."""

from __future__ import annotations

import time

import pytest

from nomorals.execbox import department as dept
from nomorals.execbox.evidence import cache as cache_mod
from nomorals.execbox.evidence.cache import ArtifactCache, cache_key


def test_key_identity_and_hit_miss(tmp_path):
    key = cache_key("int main(){}", language="c", compiler="cc")
    assert key != cache_key("int main(){return 1;}", language="c",
                            compiler="cc")
    assert key != cache_key("int main(){}", language="cpp",
                            compiler="cc")
    cache = ArtifactCache(tmp_path / "cache")
    assert cache.get(key) is None
    artifact = tmp_path / "a.out"
    artifact.write_bytes(b"binary")
    builds = []

    def builder():
        builds.append(1)
        return artifact

    path, hit = cache.get_or_build(key, builder, language="c")
    assert not hit and path.read_bytes() == b"binary"
    path2, hit2 = cache.get_or_build(key, builder, language="c")
    assert hit2 and path2 == path and builds == [1]  # no rebuild
    stats = cache.stats()
    assert stats["hits"] == 1 and stats["entries"] == 1
    # Durable index: a fresh cache object still hits.
    assert ArtifactCache(tmp_path / "cache").get(key) == path
    assert cache_mod.CACHE_SCHEMA == 1


def test_lru_capacity_ttl_and_invalidate(tmp_path):
    cache = ArtifactCache(tmp_path / "cache", max_bytes=100)
    keys = []
    for n in range(3):
        artifact = tmp_path / f"a{n}.out"
        artifact.write_bytes(b"x" * 60)
        key = cache_key(f"code{n}", language="c")
        keys.append(key)
        cache.put(key, artifact, language="c")
        time.sleep(0.01)
    stats = cache.stats()
    assert stats["bytes"] <= 100 and stats["evictions"] >= 1
    assert cache.get(keys[0]) is None  # LRU evicted first
    assert cache.invalidate(keys[-1])
    assert not cache.invalidate("missing")
    ttl_cache = ArtifactCache(tmp_path / "ttl", ttl_s=0.05)
    artifact = tmp_path / "t.out"
    artifact.write_bytes(b"y")
    key = cache_key("ttl", language="c")
    ttl_cache.put(key, artifact)
    assert ttl_cache.get(key) is not None
    time.sleep(0.06)
    assert ttl_cache.get(key) is None  # expired, honest miss


def test_builder_failure_caches_nothing_and_corrupt_index(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    key = cache_key("bad", language="c")
    with pytest.raises(RuntimeError):
        cache.get_or_build(
            key, lambda: (_ for _ in ()).throw(RuntimeError("cc")))
    assert cache.get(key) is None
    artifact = tmp_path / "a.out"
    artifact.write_bytes(b"z")
    cache.put(key, artifact)
    (tmp_path / "cache" / "index.json").write_text(
        "{corrupt", encoding="utf-8")
    rebuilt = ArtifactCache(tmp_path / "cache")
    assert rebuilt.stats()["entries"] == 0
    assert any("quarantined" in item for item in rebuilt.recovery)


def test_department_wiring_health_qa():
    for name in ("run_journal", "test_reports", "artifact_cache"):
        assert dept.SPECIALISTS[name]["module"].startswith(
            "nomorals.execbox.evidence.")
    health = dept.execbox_health()
    assert health["evidence"]["specialists"] == [
        "run_journal", "test_reports", "artifact_cache"]
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"evidence-pytest-report", "evidence-journal-aggregate",
            "evidence-cache-hit"} <= names
