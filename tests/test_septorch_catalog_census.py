"""Septorch V4 catalog census: collisions reconciled, not lost."""
import json

import pytest

from nomorals.arena.septorch_floor import (
    catalog_census as floor_census, catalog_rows)
from nomorals.tools.septorch import (
    CATALOG_COUNTS, bulk_quotes, catalog_census, quote, septorch)


def _fetch(url):
    if "binance" in url:
        return json.dumps({"lastPrice": "30",
                           "closeTime": 1700000000000})
    if "yahoo" in url:
        return json.dumps({"chart": {"result": [{"meta": {
            "regularMarketPrice": 100,
            "regularMarketTime": 1700000000,
            "currency": "USD"}}]}})
    if "ngxgroup" in url:
        return json.dumps([{"Symbol": "NEM", "ClosePrice": 10,
                            "TradeDate": "2026-12-27"}])
    if "frankfurter" in url:
        return json.dumps([{"date": "2026-12-27",
                            "base": "USD", "quote": "NGN",
                            "rate": 1400.0}])
    raise OSError("down")


def test_catalog_census_reconciles_declared_and_reachable():
    census = catalog_census()
    assert census["complete"] and census["problems"] == []
    assert census["declared_markets"] == {
        "crypto": 150, "forex": 90, "stock": 160, "ngx": 64}
    assert census["reachable_markets"] == \
        census["declared_markets"]
    assert census["markets"] == 464
    assert census["total"] == CATALOG_COUNTS["total"] == 659
    assert census["collisions"] == [
        {"symbol": "DASH",
         "canonical_ids": ["crypto:DASH", "stock:DASH"]},
        {"symbol": "NEM",
         "canonical_ids": ["stock:NEM", "ngx:NEM"]}]


def test_bare_colliding_symbol_ambiguous_qualified_reachable():
    for bare in ("DASH", "NEM"):
        out = quote(bare, fetcher=_fetch)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input"
        assert "ambiguous symbol" in out["error"]
    assert quote("crypto:DASH", fetcher=_fetch)["kind"] == \
        "crypto"
    assert quote("stock:DASH", fetcher=_fetch)["kind"] == \
        "stock"
    assert quote("stock:NEM", fetcher=_fetch)["kind"] == "stock"
    assert quote("ngx:NEM", fetcher=_fetch)["kind"] == "ngx"
    bulk = bulk_quotes("DASH,crypto:DASH,ngx:NEM",
                       fetcher=_fetch)
    assert [r["ok"] for r in bulk["quotes"]] == \
        [False, True, True]
    assert bulk["silent_drops"] == 0


def test_catalog_rows_canonical_ids_and_strict_garbage():
    out = septorch("catalog", query="dash", limit=50)
    assert out["ok"] and out["total"] == 2
    assert {r["canonical_id"] for r in out["rows"]} == \
        {"crypto:DASH", "stock:DASH"}
    assert out["catalog_census"]["complete"]
    for kw in ({"page": "bad"}, {"page": 0}, {"limit": 51},
               {"kind": "no-such-kind"}, {"query": "x" * 65}):
        bad = septorch("catalog", **kw)
        assert not bad["ok"], kw
        assert bad["error_kind"] in ("bad_input", "refused")


def test_legacy_bare_holding_and_position_keep_prior_kind(tmp_path):
    store = str(tmp_path / "s.json")
    septorch("join", player="Ada", store_path=store,
             fetcher=_fetch)
    state = json.loads((tmp_path / "s.json").read_text())
    player = next(iter(state["players"].values()))
    player["holdings"] = {"DASH": {"units": 2.0}}
    player["positions"] = [{
        "id": "legacy1", "symbol": "NEM", "direction": "long",
        "leverage": 1.0, "margin_ngn": 1000.0, "entry": 10.0,
        "unit": "NGN", "liquidation": 1.0,
        "provider": "ngx-official-rest",
        "as_of": "2026-12-27",
        "opened_at": "2026-12-27T00:00:00Z"}]
    (tmp_path / "s.json").write_text(json.dumps(state))
    sold = septorch("sell", player="Ada", symbol="stock:DASH",
                    qty=1, store_path=store, fetcher=_fetch)
    assert sold["ok"], sold
    assert sold["holdings"] == {"stock:DASH": {"units": 1.0}}
    closed = septorch("close", player="Ada", item="legacy1",
                      store_path=store, fetcher=_fetch)
    assert closed["ok"], closed


def test_floor_catalog_census_and_strict_rows():
    census = floor_census()
    assert census["complete"] and census["problems"] == []
    assert census["total"] == 292
    assert census["unique_canonical_ids"] == 292
    assert census["commands"] == census["help_entries"] == 300
    assert {"symbol": "warehouse",
            "canonical_ids": ["shop:warehouse",
                              "structure:warehouse"]} in \
        census["duplicate_symbols"]
    rows, total = catalog_rows("warehouse")
    assert total == 2
    assert {r["id"] for r in rows} == \
        {"shop:warehouse", "structure:warehouse"}
    for args in (("x", "bad", 20), ("x", 0, 20),
                 ("x", 1, 51), (None, 1, 20)):
        with pytest.raises(ValueError, match="bad_input"):
            catalog_rows(*args)


def test_floor_catalog_secret_query_refused_not_echoed():
    with pytest.raises(ValueError, match="bad_input") as exc:
        catalog_rows("api_key=do-not-echo")
    assert "do-not-echo" not in str(exc.value)
