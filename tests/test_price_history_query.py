"""Wave 186: price-history parity composition."""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.commerce import price_history as ph
from nomorals.commerce.price_history import (
    PriceHistoryStore,
    PricePoint,
    PriceWatch,
    _resolve_home,
    format_minor,
    format_watches,
    parse_price_request,
    trend_stats,
)
from nomorals.tools.price_history import (
    _chart_path,
    build_fetcher,
    format_price_history_query,
    price_history_is_write,
    price_history_query,
    price_watch,
)

NOW = 1795000000.0
DAY = 86400


def _fetcher(price_minor, series="amazon", currency="USD",
             in_stock=True):
    calls = []

    def fetch(product_ref, marketplace):
        calls.append((product_ref, marketplace))
        return [{"series": series, "price_minor": price_minor,
                 "currency": currency, "in_stock": in_stock}]

    fetch.calls = calls
    return fetch


def test_catalogue_status_marketplaces_paged_reads_create_nothing(
        tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 13, 5):
        out = price_history_query("actions", limit=5, offset=offset,
                                  home=home)
        assert out["ok"] and out["total"] == 13
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 13
    assert out["post_only"] == ["parse", "watch", "unwatch",
                                "check", "check_all", "chart"]
    assert price_history_is_write("track")
    assert price_history_is_write("check-all")
    assert price_history_is_write("graph")
    assert not price_history_is_write("history")
    status = price_history_query("status", home=home)
    assert status["store_present"] is False
    assert status["active_watches"] == 0
    assert "built only on watch/check" in status["fetcher"]
    assert price_history_query("list", home=home)["total"] == 0
    missing = price_history_query(
        "history", product_ref="iPhone 15", home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    markets = []
    for offset in range(0, 10, 4):
        page = price_history_query("marketplaces", limit=4,
                                   offset=offset, home=home)
        assert page["ok"] and page["total"] == 10
        markets += [r["slug"] for r in page["marketplaces"]]
    assert len(markets) == len(set(markets)) == 10
    assert "amazon" in markets and "jumia" in markets
    parsed = price_history_query(
        "parse", text="watch the iPhone 15 on Amazon under $900",
        home=home)
    assert parsed["ok"] and parsed["parsed"]["kind"] == "watch"
    assert parsed["parsed"]["target_minor"] == 90000
    assert not (tmp_path / "home").exists()  # reads touch nothing
    assert "Provenance:" in format_price_history_query(status)
    bad = price_history_query("dance", home=home)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("watch", {"product_ref": "iPhone", "limit": True}),
        ("watch", {"product_ref": "iPhone", "offset": -1}),
        ("watch", {"product_ref": 42}),
        ("watch", {"product_ref": "  "}),
        ("watch", {"product_ref": "x" * 1001}),
        ("watch", {"product_ref": "iPhone",
                   "marketplace": "not-a-market"}),
        ("watch", {"product_ref": "iPhone", "marketplace": 42}),
        ("watch", {"product_ref": "iPhone", "series": "jumia"}),
        ("watch", {"product_ref": "iPhone", "marketplace": "jumia",
                   "series": "tp_new"}),
        ("watch", {"product_ref": "iPhone", "target_minor": True}),
        ("watch", {"product_ref": "iPhone", "target_minor": -1}),
        ("watch", {"product_ref": "iPhone", "target_minor": 12.5}),
        ("watch", {"product_ref": "iPhone",
                   "target_text": "whenever"}),
        ("watch", {"product_ref": "iPhone", "target_minor": 100,
                   "target_text": "under $50"}),
        ("watch", {"product_ref": "iPhone", "currency": "NGN",
                   "target_text": "under $50"}),
        ("watch", {"product_ref": "iPhone", "currency": "US"}),
        ("watch", {"product_ref": "iPhone",
                   "threshold_pct": math.nan}),
        ("watch", {"product_ref": "iPhone", "threshold_pct": -1}),
        ("watch", {"product_ref": "iPhone", "threshold_pct": 101}),
        ("watch", {"product_ref": "iPhone",
                   "cooldown_hours": math.inf}),
        ("watch", {"product_ref": "iPhone", "check_now": "false"}),
        ("list", {"query": 42}),
        ("list", {"include_inactive": "false"}),
        ("history", {"product_ref": "iPhone", "days": True}),
        ("history", {"product_ref": "iPhone", "days": -1}),
        ("check_all", {"workers": "2"}),
        ("check_all", {"workers": 0}),
        ("parse", {"text": 42}),
        ("parse", {"text": ""}),
        ("status", {"fetcher": "live"}),
        ("status", {"now": math.nan}),
        ("status", {"now": True}),
        (42, {}),
    ]
    for action, kw in cases:
        out = price_history_query(action, home=home, **kw)
        assert not out["ok"], (action, kw)
        assert out["error_kind"] == "bad_input", (action, kw)
    bad_home = price_history_query("status", home=42)
    assert not bad_home["ok"]
    assert bad_home["error_kind"] == "bad_input"
    # Brain surface: garbage is refused, never coerced into a watch.
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=home, home=None))
    refused = price_watch(action="watch", product_ref=42,
                          context=context)
    assert not refused["ok"]
    assert refused["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()


def test_watch_check_history_chart_flow_paged(tmp_path):
    home = str(tmp_path / "home")
    watched = price_history_query(
        "watch", product_ref="iPhone 15",
        target_text="under $900", home=home, now=NOW)
    assert watched["ok"] and "Watching" in watched["reply"]
    watch_id = watched["watch_id"]
    again = price_history_query(
        "watch", product_ref="iphone 15", target_minor=90000,
        home=home, now=NOW)
    assert not again["ok"] and again["error_kind"] == "refused"
    assert again["watch_id"] == watch_id
    for name in ("Galaxy S24", "Galaxy S24 Ultra", "Pixel 9",
                 "Elden Ring"):
        out = price_history_query("watch", product_ref=name,
                                  home=home, now=NOW)
        assert out["ok"], out
    listed_ids = []
    for offset in range(0, 5, 2):
        page = price_history_query("list", limit=2, offset=offset,
                                   home=home)
        assert page["ok"] and page["total"] == 5
        listed_ids += [w["id"] for w in page["watches"]]
    assert len(listed_ids) == len(set(listed_ids)) == 5
    ambiguous = price_history_query(
        "show", product_ref="Galaxy", home=home)
    assert not ambiguous["ok"]
    assert ambiguous["error_kind"] == "refused"
    assert ambiguous["total"] == 2
    exact = price_history_query(
        "show", product_ref="Galaxy S24", home=home)
    assert exact["ok"] and exact["watch"]["product_ref"] \
        == "Galaxy S24"
    for i, price in enumerate((100000, 95000, 80000)):
        out = price_history_query(
            "check", watch_id=watch_id, home=home,
            fetcher=_fetcher(price), now=NOW + i * DAY)
        assert out["ok"], out
    assert "dropped" in out["alert"]
    assert "target was" in out["alert"]
    points = []
    for offset in range(0, 3, 2):
        page = price_history_query(
            "history", watch_id=watch_id, days=0, limit=2,
            offset=offset, home=home, now=NOW + 3 * DAY)
        assert page["ok"] and page["total"] == 3
        points += [pt["price_minor"] for pt in page["points"]]
    assert points == [100000, 95000, 80000]
    assert page["stats"]["low"] == 80000
    assert page["started_at"]
    chart = price_history_query(
        "chart", watch_id=watch_id, days=0, home=home,
        now=NOW + 3 * DAY)
    assert chart["ok"] and Path(chart["chart"]).is_file()
    assert chart["chart"].startswith(home)
    assert chart["chart_meta"]["n_points"] == 3
    missing = price_history_query(
        "unwatch", product_ref="Arrival", home=home)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    gone = price_history_query("unwatch", watch_id=watch_id,
                               home=home)
    assert gone["ok"] and gone["removed"] is True
    twice = price_history_query("unwatch", watch_id=watch_id,
                                home=home)
    assert not twice["ok"] and twice["error_kind"] == "not_found"
    inactive = price_history_query(
        "list", include_inactive=True, query="iphone", home=home)
    assert inactive["total"] == 1
    assert inactive["watches"][0]["active"] is False


def test_check_outcomes_unavailable_upstream_and_check_all(tmp_path):
    home = str(tmp_path / "home")
    for name in ("iPhone 15", "Pixel 9"):
        assert price_history_query(
            "watch", product_ref=name, home=home, now=NOW)["ok"]
    no_source = price_history_query(
        "check", product_ref="iPhone 15", home=home, fetcher=None,
        now=NOW)
    assert not no_source["ok"]
    assert no_source["error_kind"] == "unavailable"
    nothing = price_history_query(
        "check", product_ref="iPhone 15", home=home,
        fetcher=lambda ref, mkt: [], now=NOW)
    assert not nothing["ok"]
    assert nothing["error_kind"] == "upstream"
    garbage = price_history_query(
        "check", product_ref="iPhone 15", home=home,
        fetcher=lambda ref, mkt: "junk", now=NOW)
    assert not garbage["ok"]
    assert garbage["error_kind"] == "upstream"
    assert "garbage" in garbage["error"]
    other_series = price_history_query(
        "check", product_ref="iPhone 15", home=home,
        fetcher=_fetcher(50000, series="tp_used"), now=NOW)
    assert other_series["ok"]
    assert "was not observed" in other_series["check"]["fetch_error"]
    assert other_series["check"]["points"] == 1

    def partial(ref, mkt):
        if "Pixel" in ref:
            return [{"series": "amazon", "price_minor": 70000,
                     "currency": "USD", "in_stock": True}]
        return []

    all_out = price_history_query(
        "check_all", home=home, fetcher=partial, now=NOW + DAY)
    assert all_out["ok"] and all_out["checked"] == 2
    assert all_out["total"] == 2
    none_out = price_history_query(
        "check_all", home=home, fetcher=lambda ref, mkt: [],
        now=NOW + 2 * DAY)
    assert not none_out["ok"]
    assert none_out["error_kind"] == "upstream"
    assert none_out["total"] == 2
    unwired = price_history_query(
        "check_all", home=home, fetcher=None, now=NOW)
    assert not unwired["ok"]
    assert unwired["error_kind"] == "unavailable"
    # Watch + immediate check: the watch stands, the drop alerts.
    fresh = price_history_query(
        "watch", product_ref="Elden Ring", check_now=True,
        fetcher=_fetcher(6000), home=home, now=NOW)
    assert fresh["ok"] and fresh["check"]["points"] == 1
    assert "$60.00" in fresh["reply"]


def test_corrupt_store_rows_and_points_sanitized(tmp_path):
    home = tmp_path / "home"
    watched = price_history_query(
        "watch", product_ref="iPhone 15", home=str(home), now=NOW)
    assert watched["ok"]
    db = home / "commerce" / "price_history.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO price_watches (id, product_ref, marketplace,"
        " series, target_minor, threshold_pct, currency, last_minor,"
        " last_currency, alerted_minor, last_in_stock, active,"
        " created_at, last_checked, cooldown_h) VALUES"
        " ('bad', NULL, 42, NULL, 'x', 'y', 42, 'z', 42, 'q',"
        " 'false', 1, 'soon', 'later', 'never')")
    conn.executemany(
        "INSERT INTO price_points (watch_id, ts, series,"
        " price_minor, currency, in_stock) VALUES (?, ?, ?, ?, ?, ?)",
        [(watched["watch_id"], NOW, "amazon", 100000, "USD", 1),
         (watched["watch_id"], "soon", "amazon", 90000, "USD", 1),
         (watched["watch_id"], NOW + DAY, "amazon", "garbage",
          "USD", "false"),
         (watched["watch_id"], NOW + 2 * DAY, "", 80000,
          "USD", 1)])
    conn.commit()
    conn.close()
    listed = price_history_query("list", home=str(home))
    assert listed["ok"] and listed["total"] == 2
    bad = [w for w in listed["watches"] if w["id"] == "bad"][0]
    assert bad["product_ref"] == "" and bad["target_minor"] == 0
    assert bad["threshold_pct"] == 10.0
    assert bad["last_in_stock"] is None
    history = price_history_query(
        "history", watch_id=watched["watch_id"], days=0,
        home=str(home), now=NOW + 3 * DAY)
    assert history["ok"] and history["total"] == 1
    assert history["points"][0]["price_minor"] == 100000
    empty = price_history_query(
        "watch", product_ref="No Points Yet", home=str(home),
        now=NOW)
    chart = price_history_query(
        "chart", watch_id=empty["watch_id"], home=str(home))
    assert not chart["ok"] and chart["error_kind"] == "not_found"


def test_organ_root_fixes(tmp_path, monkeypatch):
    assert parse_price_request(42) is None
    assert ph._obs_minor({"price_minor": True}) == 0
    assert ph._obs_minor({"price_minor": "500"}) == 0
    assert ph._obs_minor({"price": math.inf}) == 0
    assert ph._obs_minor({"price": True}) == 0
    assert format_minor(True, "USD") == "$0.00"
    assert format_minor(5000, 42) == "50.00"
    stats = trend_stats([
        PricePoint(NOW + DAY, "amazon", 80000),
        PricePoint(NOW, "amazon", 100000),
        PricePoint(NOW, "amazon", True),
        "junk"])
    assert stats["n"] == 2 and stats["latest"] == 80000
    assert "No active" in format_watches("junk")
    store = PriceHistoryStore(str(tmp_path / "x.db"),
                              now=lambda: NOW)
    for bad_watch in (
            lambda: store.watch(42, "amazon"),
            lambda: store.watch("a", "amazon", target_minor=True),
            lambda: store.watch("a", "amazon",
                                target_minor=math.nan),
            lambda: store.watch("a", "amazon",
                                threshold_pct=math.nan),
            lambda: store.watch("a", "amazon", threshold_pct=-5),
            lambda: store.watch("a", "amazon", currency=42),
            lambda: store.watch("a", "amazon", currency="US"),
            lambda: store.list_watches(active_only="false"),
            lambda: store.history("x", days="7"),
            lambda: store.history("x", days=True),
            lambda: store.check_all(lambda r, m: [], workers="2")):
        with pytest.raises(ValueError):
            bad_watch()
    assert store.find_by_product(42) == []
    assert store.get(42) is None
    watch = store.watch("iPhone 15", "amazon")
    assert store.unwatch(watch.id) is True
    assert store.unwatch(watch.id) is False
    assert store.unwatch("nope") is False
    watch2 = store.watch("Pixel 9", "amazon")
    result = store.check(watch2, lambda ref, mkt: [
        42,
        {"series": 42, "price_minor": 100},
        {"series": "amazon", "price_minor": True},
        {"series": "amazon", "price": math.inf},
        {"series": "amazon", "price_minor": 70000,
         "currency": "USD", "in_stock": "false"},
        {"series": "amazon", "price_minor": 71000,
         "currency": "USD", "in_stock": True},
        {"series": "amazon", "price_minor": 70000,
         "currency": "USD", "in_stock": True},
    ])
    assert result["ok"] and result["points"] == 1
    assert result["skipped_observations"] == 6
    assert store.get(watch2.id).last_minor == 70000
    assert store.check(None, lambda ref, mkt: [])["ok"] is False
    assert store.check(watch2, "junk")["ok"] is False
    # Bare DB filename and NM_HOME seam.
    monkeypatch.chdir(tmp_path)
    bare = PriceHistoryStore("bare.db")
    assert bare.list_watches() == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    assert _resolve_home(None, None) == str(tmp_path / "nm-home")
    assert _resolve_home(42, None) == str(tmp_path / "nm-home")
    assert _chart_path(None, "pwatch_abcdef", "iPhone 15") \
        .startswith(str(tmp_path / "nm-home"))
    # Live fetcher garbage is no observation, never a price.
    class Hunter:
        def _detect_vendor_from_url(self, ref):
            return 42

        async def get_price_detail(self, ref, vendor):
            return {"price": math.inf, "in_stock": "false"}

    fetch = build_fetcher(engine=SimpleNamespace(
        scan_category=lambda ref, sites: None), hunter=Hunter())
    assert fetch("https://www.amazon.com/dp/X", "amazon") == []
    assert fetch(42, "amazon") == []
    assert fetch("iPhone", "not-a-market") == []

    class Engine:
        async def scan_category(self, ref, sites):
            return [SimpleNamespace(site="jumia",
                                    price_ngn=math.nan,
                                    in_stock="false"),
                    SimpleNamespace(site="jumia", price_ngn=5000,
                                    in_stock=True)]

    fetch = build_fetcher(engine=Engine())
    assert fetch("iPhone", "jumia") == [{
        "series": "jumia", "price_minor": 500000,
        "currency": "NGN", "in_stock": True}]
    with pytest.raises(ValueError):
        build_fetcher(engine=object())


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_price_history(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["store_present"] is False
    assert not (tmp_path / "home").exists()
    for action in ("watch", "check", "chart", "parse"):
        with pytest.raises(HttpError) as exc:
            endpoints.h_devon_price_history(
                request("GET", {"action": action,
                                "product_ref": "iPhone 15",
                                "text": "watch iPhone"}))
        assert exc.value.status == 400
        assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError):
        endpoints.h_devon_price_history(
            request("POST", body={"action": "watch",
                                  "product_ref": "iPhone 15",
                                  "limit": True}))
    with pytest.raises(HttpError):
        endpoints.h_devon_price_history(
            request("POST", body={"action": "watch",
                                  "product_ref": "iPhone 15",
                                  "threshold_pct": "nan"}))
    with pytest.raises(HttpError):
        endpoints.h_devon_price_history(
            request("POST", body={"action": "watch",
                                  "product_ref": "iPhone 15",
                                  "check_now": "yes"}))
    status, _ctype, payload = endpoints.h_devon_price_history(
        request("POST", body={"action": "watch",
                              "product_ref": "iPhone 15",
                              "target_text": "under $900",
                              "check_now": False}))
    assert status == 200 and json.loads(payload)["ok"]
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_price_history(
            request("POST", body={"action": "watch",
                                  "product_ref": "iPhone 15",
                                  "target_text": "under $900"}))
    assert exc.value.status == 403  # exact duplicate: refused
    status, _ctype, payload = endpoints.h_devon_price_history(
        request("GET", {"action": "list", "limit": "1"}))
    out = json.loads(payload)
    assert status == 200 and out["total"] == 1
    status, _ctype, payload = endpoints.h_devon_price_history(
        request("POST", body={
            "action": "parse",
            "text": "price history of iPhone 15 on Amazon"}))
    assert status == 200
    assert json.loads(payload)["parsed"]["kind"] == "history"
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_price_history(
            request("POST", body={"action": "unwatch",
                                  "product_ref": "Arrival"}))
    assert exc.value.status == 404
    assert isinstance(PriceWatch, type)  # organ import pin
