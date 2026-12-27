"""Wave 151: watchtower parity composition."""
import time
from types import SimpleNamespace

from nomorals.sources.watchtower import ProbeSample, WatchtowerStore
from nomorals.tools.watchtower import (
    WATCHTOWER_QUERY_ACTIONS,
    format_watchtower_query,
    service_watch,
    watchtower_query,
)


def _store(tmp_path):
    return WatchtowerStore(str(tmp_path))


def _seed(store, name, oks, fails):
    now = time.time()
    for i in range(oks):
        store.record_sample(name, ProbeSample(
            at=now + i, ok=True, latency_ms=100.0, status=200))
    for i in range(fails):
        store.record_sample(name, ProbeSample(
            at=now + oks + i, ok=False, error="http 503",
            status=503))


def test_home_catalogue_paged_no_repeat():
    a = watchtower_query("home", limit=4)
    b = watchtower_query("home", limit=4, offset=4)
    assert a["ok"] and a["has_more"] and a["total"] == 11
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert "check" in a["writes"] and "down" in a["states"]
    assert "tcp" in a["kinds"] and a["min_samples"] == 30
    assert "verdict" in WATCHTOWER_QUERY_ACTIONS
    assert "single-host" in format_watchtower_query(a)


def test_validation_before_any_store_touch():
    class Boom:
        def list_targets(self):
            raise AssertionError("touched")

    for kwargs in ({"action": "nope"},
                   {"action": "list", "state": "bogus"},
                   {"action": "list", "kind": "udp"},
                   {"action": "list", "limit": True},
                   {"action": "watch", "name": "x"},
                   {"action": "watch", "name": "x",
                    "url": "example.com"},
                   {"action": "watch", "name": "x", "kind": "tcp",
                    "url": "https://example.com"},
                   {"action": "verdict"},
                   {"action": "check", "name": "x",
                    "signals": "major outage"},
                   {"action": "incidents", "active_only": "yes"}):
        out = watchtower_query(store=Boom(), **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            kwargs


def test_watch_list_paged_filter_duplicate(tmp_path):
    store = _store(tmp_path)
    one = watchtower_query(
        "watch", name="Binance", url="https://binance.example",
        critical=True, store=store)
    assert one["ok"] and one["state"] == "unknown"
    assert "0/30" in one["reason"]
    watchtower_query("watch", name="mail", url="mail.example:993",
                     kind="tcp", store=store)
    dup = watchtower_query(
        "watch", name="Binance", url="https://binance.example",
        store=store)
    assert not dup["ok"] and dup["error_kind"] == "refused"
    page1 = watchtower_query("list", limit=1, store=store)
    page2 = watchtower_query("list", limit=1, offset=1,
                             store=store)
    assert page1["total"] == 2 and page1["has_more"]
    assert page1["targets"][0]["name"] != \
        page2["targets"][0]["name"]
    crit = watchtower_query("list", critical_only=True,
                            store=store)
    assert crit["matched"] == 1
    assert crit["targets"][0]["name"] == "Binance"
    tcp = watchtower_query("list", kind="tcp", store=store)
    assert tcp["matched"] == 1
    assert "Binance: unknown" in format_watchtower_query(page1)


def test_verdict_unknown_honest_samples_paged(tmp_path):
    store = _store(tmp_path)
    watchtower_query("watch", name="api",
                     url="https://api.example", store=store)
    _seed(store, "api", oks=3, fails=1)
    verdict = watchtower_query("verdict", name="api", store=store)
    assert verdict["ok"] and verdict["state"] == "unknown"
    assert "4/30" in verdict["reason"]
    assert verdict["incident"] is None
    page = watchtower_query("samples", name="api", limit=2,
                            store=store)
    assert page["total"] == 4 and page["has_more"]
    assert page["samples"][0]["ok"] is False  # newest first
    rest = watchtower_query("samples", name="api", limit=2,
                            offset=2, store=store)
    assert rest["samples"][-1]["ok"] is True
    missing = watchtower_query("verdict", name="ghost",
                               store=store)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    incidents = watchtower_query("incidents", store=store)
    assert incidents["ok"] and incidents["total"] == 0


def test_check_fake_fetcher_records_sample(tmp_path):
    store = _store(tmp_path)
    watchtower_query("watch", name="site",
                     url="https://site.example", store=store)
    out = watchtower_query(
        "check", name="site", store=store,
        fetcher=lambda url, timeout: (200, b"ok", 42.0))
    assert out["ok"] and out["state"] == "unknown"
    assert out["samples"] == 1 and out["incident"] is None
    assert "site: unknown" in format_watchtower_query(out)
    missing = watchtower_query("check", name="ghost", store=store)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_down_verdict_check_opens_incident(tmp_path):
    store = _store(tmp_path)
    watchtower_query("watch", name="exchange",
                     url="https://ex.example", critical=True,
                     store=store)
    _seed(store, "exchange", oks=40, fails=10)
    verdict = watchtower_query("verdict", name="exchange",
                               store=store)
    assert verdict["ok"] and verdict["state"] == "down"
    out = watchtower_query(
        "check", name="exchange", store=store,
        fetcher=lambda url, timeout: (503, b"down", 10.0))
    assert out["ok"] and out["state"] == "down"
    assert out["incident"] is not None
    active = watchtower_query("incidents", active_only=True,
                              store=store)
    assert active["total"] == 1
    assert active["incidents"][0]["target"] == "exchange"
    down = watchtower_query("list", state="down", store=store)
    assert down["matched"] == 1
    assert down["by_state"]["down"] == 1


def test_status_health_unwatch_shared_store(tmp_path):
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home=str(tmp_path)))
    watchtower_query("watch", name="shared",
                     url="https://shared.example", context=ctx)
    # Same organ the brain tool drives — it sees the target.
    listed = service_watch(action="list", context=ctx)
    assert listed["ok"]
    assert [t["name"] for t in listed["targets"]] == ["shared"]
    status = watchtower_query("status", context=ctx)
    assert status["ok"] and status["total"] == 1
    assert status["health"]["targets"] == 1
    assert status["by_state"]["unknown"] == 1
    one = watchtower_query("status", name="shared", context=ctx)
    assert one["ok"] and one["state"] == "unknown"
    health = watchtower_query("health", context=ctx)
    assert health["ok"] and health["health"]["samples"] == 0
    assert "Watchtower:" in format_watchtower_query(health)
    gone = watchtower_query("unwatch", name="shared", context=ctx)
    assert gone["ok"] and gone["removed"]
    again = watchtower_query("unwatch", name="shared", context=ctx)
    assert not again["ok"] and again["error_kind"] == "not_found"
