"""System-profile department corporation: probe lanes, non-blocking
reads, single-flight, backoff recovery, cached snapshot, parallel
app sources, learning, health, standalone proof."""

from __future__ import annotations

import threading
import time

from nomorals.system_profile import (
    LiveSystemProfile,
    SystemProfile,
    cached_profile_info,
    cached_system_profile,
    invalidate_cached_profile,
    learning_stats,
    probe_lanes,
    qa_self_check,
    resolve_workers,
    self_proof,
    system_profile_health,
)
from nomorals.system_profile.apps import AppInventory
from nomorals.system_profile.detect import (
    detect_os_release,
    invalidate_static_cache,
    static_cache_info,
)


def _profile(kind="pc"):
    return SystemProfile(detected_kind=kind, tuning_kind=kind,
                         configured_kind=None, detail="test",
                         cloud="", line=f"{kind} test")


def test_probe_lanes_parallel_and_isolated():
    def slow():
        time.sleep(0.2)
        return {"available": True}

    started = time.perf_counter()
    results, timings = probe_lanes(
        {f"p{i}": slow for i in range(6)}, workers=6)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.6  # serial would be 1.2s
    assert all(r["available"] for r in results.values())
    assert set(timings) == set(results)


def test_probe_timeout_and_failure_become_gaps():
    results, _ = probe_lanes({
        "slow": lambda: time.sleep(0.5),
        "boom": lambda: (_ for _ in ()).throw(RuntimeError("dead")),
        "fine": lambda: {"available": True},
    }, workers=3, timeout_s=0.05)
    assert "timed out" in results["slow"]["gap"]
    assert "dead" in results["boom"]["gap"]
    assert results["fine"]["available"]


def test_snapshot_never_blocks_behind_refresh():
    state = {"kind": "pc", "delay": 0.0}

    def detect():
        if state["delay"]:
            time.sleep(state["delay"])
        return _profile(state["kind"])

    live = LiveSystemProfile(refresh_interval_s=0, detect_fn=detect)
    assert live.snapshot().detected_kind == "pc"
    state.update(kind="vps", delay=0.5)
    thread = threading.Thread(target=live.refresh, daemon=True)
    thread.start()
    time.sleep(0.05)
    started = time.perf_counter()
    during = live.snapshot()
    assert time.perf_counter() - started < 0.2
    assert during.detected_kind == "pc"  # last good while refreshing
    thread.join(timeout=5)
    assert live.snapshot().detected_kind == "vps"
    assert live.status()["refresh_count"] >= 1


def test_refresh_single_flight_coalesces():
    calls = {"n": 0}

    def detect():
        calls["n"] += 1
        time.sleep(0.2)
        return _profile()

    live = LiveSystemProfile(refresh_interval_s=0, detect_fn=detect)
    live.snapshot()
    calls["n"] = 0
    threads = [threading.Thread(target=live.refresh, daemon=True)
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert calls["n"] == 1  # one scan, shared result


def test_failed_refresh_keeps_last_good_and_recovers():
    state = {"fail": False}

    def detect():
        if state["fail"]:
            raise RuntimeError("detector exploded")
        return _profile()

    live = LiveSystemProfile(refresh_interval_s=0, detect_fn=detect)
    live.snapshot()
    state["fail"] = True
    assert live.refresh() == {}
    assert live.snapshot().detected_kind == "pc"
    assert "exploded" in (live.last_error or "")
    assert live.status()["consecutive_failures"] == 1
    state["fail"] = False
    live.refresh()
    assert live.last_error is None
    assert live.status()["consecutive_failures"] == 0


def test_cached_profile_stale_while_revalidate(monkeypatch):
    import nomorals.system_profile.profile as profile_mod

    invalidate_cached_profile()
    calls = {"n": 0}

    def fake_detect(**kwargs):
        calls["n"] += 1
        return _profile()

    monkeypatch.setattr(profile_mod, "detect_system_profile",
                        fake_detect)
    first = cached_system_profile()
    assert calls["n"] == 1
    again = cached_system_profile()  # fresh cache, no re-detect
    assert again is first and calls["n"] == 1
    info = cached_profile_info()
    assert info["cached"] and info["detected_kind"] == "pc"
    invalidate_cached_profile()
    assert not cached_profile_info()["cached"]


def test_static_identity_cached_and_invalidatable():
    invalidate_static_cache()
    first = detect_os_release()
    assert static_cache_info()["entries"]
    second = detect_os_release()
    assert first == second
    invalidate_static_cache()
    assert static_cache_info()["entries"] == []


def test_app_inventory_parallel_sources_and_stale(tmp_path):
    desktop = tmp_path / "applications"
    desktop.mkdir()
    for i in range(5):
        (desktop / f"app{i}.desktop").write_text(
            "[Desktop Entry]\nType=Application\n"
            f"Name=App {i}\nExec=/usr/bin/app{i}\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "mytool"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    inventory = AppInventory(platform="linux", ttl_seconds=900,
                             desktop_dirs=[desktop],
                             path_dirs=[str(bindir)])
    result = inventory.scan()
    names = {app.name for app in result.apps}
    assert {"App 0", "App 4", "mytool"} <= names
    assert result.sources["desktop"]["count"] == 5
    assert result.sources["path"]["count"] == 1
    rows, info = inventory.list_apps(query="app 1", stale_ok=True)
    assert [r.name for r in rows] == ["App 1"]
    assert inventory.stats()["scan_count"] >= 1
    assert inventory.refresh_async() in (True, False)


def test_health_qa_learning_and_proof():
    assert resolve_workers(0, items=500) >= 500
    health = system_profile_health()
    assert health["status"] in ("ok", "degraded-recovered")
    assert "apps" in health["specialists"]
    assert qa_self_check()["ok"]
    stats = learning_stats()
    assert stats["local"]["calls"] >= 1
    proof = self_proof()
    assert proof["ok"]
    assert proof["speed"]["speedup"] > 2
    assert proof["nonblocking_read_s"] < 0.2
