"""Wave 130: speedtest_query composition over the throughput organ."""
import time

from nomorals.tools import speedtest
from nomorals.tools.speedtest import (
    SpeedHistoryStore,
    SpeedResult,
    format_speedtest_query,
    speedtest_query,
)


def _result(down, target="cloudflare", ago=0.0):
    return SpeedResult(
        target=target, down_mbps=down, up_mbps=10.0,
        latency_idle_ms=12.0, latency_loaded_ms=30.0,
        bytes_moved=1_000_000, duration_s=1.0, vantage="testhost",
        recorded_at=time.time() - ago)


def test_status_no_network():
    out = speedtest_query("status")
    assert out["ok"] and "run" in out["actions"]
    assert "cloudflare" in out["seeds"]
    assert "Speedtest ready" in format_speedtest_query(out)


def test_validation_before_organ():
    assert speedtest_query("bogus")["error_kind"] == "bad_input"
    assert speedtest_query("seeds", limit=True)["ok"] is False
    assert speedtest_query("seeds", offset=-1)["ok"] is False
    assert speedtest_query("run", down_only="yes")["ok"] is False
    assert speedtest_query("run", budget_mb=float("nan"))["ok"] is False
    assert speedtest_query("baseline", home="/tmp/x")["ok"] is False
    assert speedtest_query("history")["error_kind"] == "unavailable"


def test_seeds_paged():
    page = speedtest_query("seeds", limit=2, offset=0)
    assert page["ok"] and page["count"] == 2
    assert page["total"] == 4 and page["has_more"] is True
    page2 = speedtest_query("seeds", limit=2, offset=2)
    names = [s["name"] for s in page["seeds"] + page2["seeds"]]
    assert len(names) == len(set(names)) == 4
    assert page["seeds"][0]["upload"] is True
    assert "speedtest seeds (4)" in format_speedtest_query(
        speedtest_query("seeds"))


def test_history_paged_latest(tmp_path):
    home = str(tmp_path)
    store = SpeedHistoryStore(home)
    for down in (50.0, 60.0, 70.0):
        store.append(_result(down))
    page = speedtest_query("history", home=home, limit=2)
    assert page["ok"] and page["total"] == 3
    assert page["history"][0]["down_mbps"] == 70.0
    assert page["has_more"] is True
    page2 = speedtest_query("history", home=home, limit=2, offset=2)
    assert page2["history"][0]["down_mbps"] == 50.0
    latest = speedtest_query("latest", home=home)
    assert latest["ok"] and latest["down_mbps"] == 70.0
    assert latest["baseline_mbps"] == 60.0
    assert "speed history (3)" in format_speedtest_query(
        speedtest_query("history", home=home))


def test_latest_not_found(tmp_path):
    out = speedtest_query("latest", home=str(tmp_path))
    assert out["error_kind"] == "not_found"
    assert "no speed test" in format_speedtest_query(out)


def test_baseline_degraded_and_thin(tmp_path):
    home = str(tmp_path)
    store = SpeedHistoryStore(home)
    for down in (100.0, 100.0, 100.0):
        store.append(_result(down, ago=86400.0))
    store.append(_result(40.0))
    out = speedtest_query("baseline", home=home, target="cloudflare")
    assert out["ok"] and out["baseline_mbps"] == 100.0
    assert out["samples"] == 4 and out["degraded"] is True
    assert "degraded" in format_speedtest_query(out)
    thin = speedtest_query("baseline", home=home, target="hetzner")
    assert thin["ok"] and thin["baseline_mbps"] is None
    assert "no baseline" in format_speedtest_query(thin)


def test_run_delegates_and_names_failure(tmp_path, monkeypatch):
    home = str(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(speedtest, "run_speed_test",
                  lambda **kw: _result(88.0))
        out = speedtest_query("run", home=home, target="cloudflare")
    assert out["ok"] and out["down_mbps"] == 88.0
    assert out["journaled"] is True
    assert "88.0 Mbps down" in format_speedtest_query(out)
    bad = speedtest_query("run", home=home, target="nope-seed")
    assert bad["ok"] is False
    assert bad["error_kind"] == "bad_input"
    assert "unknown target" in bad["error"]
