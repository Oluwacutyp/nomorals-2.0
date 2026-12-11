"""Proxy picker tests: rows, freshness, check-on-demand, dead-auto-next."""
from __future__ import annotations

import time

import pytest

from nomorals.browser.proxy_picker import (
    PickerError,
    describe_rows,
    pick_for_launch,
    picker_rows,
)


def _view(pid, *, country="US", tier="free", status="healthy",
          latency=120.0, age_s=60.0, score=88.0, has_auth=False,
          quarantined=False):
    now = time.time()
    return {
        "id": pid, "host": pid.split("://")[1].split(":")[0],
        "port": 8080, "protocol": pid.split("://")[0],
        "country": country, "city": "", "tier": tier,
        "username": "u" if has_auth else "",
        "password": "***" if has_auth else "",
        "has_auth": has_auth, "tags": [],
        "health": {
            "status": status, "latency_ms": latency,
            "latency_ewma_ms": latency,
            "last_checked": now - age_s if age_s >= 0 else 0.0,
            "last_error": "", "consecutive_failures": 0,
            "checks": 5, "successes": 5, "score": score,
            "quarantined_until": now + 600 if quarantined else 0.0,
            "quarantine_reason": "",
        },
        "url": pid, "added_at": 0.0, "updated_at": 0.0,
    }


class FakePool:
    """Duck-typed pool: list/health_check/get_proxy/record_failure."""

    def __init__(self, views, *, dead=None):
        self._views = {v["id"]: v for v in views}
        self._dead = set(dead or [])
        self.demoted: list[str] = []
        self.checked: list[str] = []

    def list_proxies(self):
        return list(self._views.values())

    def health_check(self, proxy_id):
        self.checked.append(proxy_id)
        if proxy_id in self._dead:
            raise RuntimeError("proxy refused the connection")
        return {"id": proxy_id, "health": {"status": "healthy"}}

    def get_proxy(self, proxy_id):
        view = dict(self._views[proxy_id])
        view["url_with_auth"] = view["id"]
        view["proxy_url"] = view["id"]
        return view

    def record_failure(self, proxy_id, error=""):
        self.demoted.append(proxy_id)


def test_rows_sorted_country_freshness_score():
    pool = FakePool([
        _view("http://a:8080", country="DE", score=90.0, age_s=60),
        _view("http://b:8080", country="US", score=70.0, age_s=60),
        _view("http://c:8080", country="US", score=95.0, age_s=3600),
        _view("http://d:8080", country="US", score=80.0, age_s=30),
    ])
    rows = picker_rows(pool, country="US")
    assert [r["id"] for r in rows] == [
        "http://d:8080", "http://b:8080", "http://c:8080"]
    # Fresh first even when the stale one scores higher.
    assert rows[0]["id"] == "http://d:8080"
    assert rows[2]["stale"] is True


def test_rows_drop_unhealthy_and_quarantined():
    pool = FakePool([
        _view("http://good:8080"),
        _view("http://bad:8080", status="unhealthy"),
        _view("http://q:8080", quarantined=True),
        _view("http://new:8080", status="unknown", score=50.0),
    ])
    rows = picker_rows(pool)
    assert [r["id"] for r in rows] == ["http://good:8080"]
    rows = picker_rows(pool, include_unchecked=True)
    assert [r["id"] for r in rows] == [
        "http://good:8080", "http://new:8080"]


def test_rows_refuse_free_for_credentials():
    pool = FakePool([
        _view("http://free:8080", tier="free"),
        _view("http://paid:8080", tier="paid"),
    ])
    rows = picker_rows(pool, carries_credentials=True)
    assert [r["id"] for r in rows] == ["http://paid:8080"]
    rows = picker_rows(pool)
    assert len(rows) == 2


def test_rows_never_carry_passwords():
    pool = FakePool([_view("http://a:8080", has_auth=True)])
    rows = picker_rows(pool)
    assert rows[0]["password"] if "password" in rows[0] else True
    assert "password" not in rows[0]
    assert "***" not in str(rows[0])


def test_pick_checks_on_demand_and_auto_nexts():
    pool = FakePool([
        _view("http://dead-us:8080", country="US", score=99.0,
              age_s=10),
        _view("http://live-us:8080", country="US", score=80.0,
              age_s=20),
        _view("http://live-de:8080", country="DE", score=95.0,
              age_s=20),
    ], dead={"http://dead-us:8080"})
    picked = pick_for_launch(pool, country="US")
    assert picked["row"]["id"] == "http://live-us:8080"
    assert picked["details"]["url_with_auth"] == "http://live-us:8080"
    # Same country first: the DE proxy was never tried.
    assert pool.checked == [
        "http://dead-us:8080", "http://live-us:8080"]
    assert pool.demoted == ["http://dead-us:8080"]


def test_pick_empty_pool_is_honest():
    pool = FakePool([])
    with pytest.raises(PickerError, match="no healthy proxies"):
        pick_for_launch(pool)


def test_pick_all_dead_is_honest():
    pool = FakePool([_view("http://a:8080"), _view("http://b:8080")],
                    dead={"http://a:8080", "http://b:8080"})
    with pytest.raises(PickerError, match="every.*failed"):
        pick_for_launch(pool)


def test_describe_rows_is_password_free():
    rows = picker_rows(FakePool([
        _view("http://a:8080", country="US", has_auth=True)]))
    text = describe_rows(rows)
    assert "http://a:8080" in text
    assert "US" in text
    assert "***" not in text
    assert "direct" in text
