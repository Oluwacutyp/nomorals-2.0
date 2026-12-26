"""Wave 178: commerce parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.commerce.commands import handle_store_commerce
from nomorals.tools.commerce import (commerce_is_write, commerce_query,
                                     format_commerce_query)


def _ctx(tmp_path):
    home = tmp_path / "home"
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(home)), memory=None), home


def test_catalogue_paged_nothing_created(tmp_path):
    ctx, home = _ctx(tmp_path)
    seen = []
    for offset in range(0, 35, 7):
        out = commerce_query("actions", context=ctx, limit=7,
                             offset=offset)
        assert out["ok"] and out["total"] == 35
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 35
    assert "provision" in out["post_only"]
    assert commerce_is_write("pay", "charge")
    assert not commerce_is_write("pay", "quote")
    assert commerce_is_write("sell", "")
    assert not commerce_is_write("products", "list")
    prov = commerce_query("providers", context=ctx, limit=2, offset=4)
    assert prov["total"] == 5 and prov["count"] == 1
    assert "commerce status:" in format_commerce_query(
        commerce_query("status", context=ctx, limit=3))
    assert "provenance:" in format_commerce_query(
        commerce_query("status", context=ctx))
    assert not commerce_query("nope", context=ctx)["ok"]
    assert not commerce_query("actions", context=ctx, limit=True)["ok"]
    assert not commerce_query("actions", context=ctx, offset=-1)["ok"]
    assert not home.exists()


def test_products_sale_stock_roundtrip(tmp_path):
    ctx, _home = _ctx(tmp_path)
    add = commerce_query("products", context=ctx, sub="add",
                         product_id="p1", name="Widget",
                         price_minor=1000, stock=5)
    assert add["ok"] and "product added" in add["reply"]
    lst = commerce_query("products", context=ctx)
    assert lst["ok"] and "Widget" in lst["reply"]
    sale = commerce_query("sale", context=ctx, sub="record",
                          product_id="p1", qty=2, amount_minor=2000,
                          customer="Ada")
    assert sale["ok"], sale
    stock = commerce_query("stock", context=ctx)
    assert stock["ok"] and "3" in stock["reply"]
    assert commerce_query("what_sold", context=ctx, days=7)["ok"]
    assert commerce_query("digest", context=ctx, days=1)["ok"]


def test_validation_before_touch(tmp_path):
    ctx, home = _ctx(tmp_path)
    bad = [
        ("products", {"sub": "bogus"}),
        ("products", {"sub": "add", "product_id": "p1"}),
        ("products", {"sub": "add", "product_id": "p1", "name": "x|y",
                      "price_minor": 1}),
        ("products", {"sub": "add", "product_id": "p1", "name": "W",
                      "price_minor": True}),
        ("products", {"sub": "add", "product_id": "p1", "name": "W",
                      "price_minor": 1, "stock": -3}),
        ("pay", {"sub": "quote", "provider": "bogus",
                 "amount_minor": 100}),
        ("pay", {"sub": "quote", "provider": "paystack",
                 "amount_minor": 0}),
        ("ship", {"sub": "quote", "carrier": "gig",
                  "weight_kg": math.nan}),
        ("ship", {"sub": "quote", "carrier": "gig", "weight_kg": 1,
                  "distance_km": -5}),
        ("report", {"month": "2026-13"}),
        ("sell", {"marketplace": "bogus", "product_id": "p1"}),
        ("loyalty", {"sub": "draft", "kind": "bogus"}),
        ("sale", {"sub": "list", "days": -5}),
        ("cart_webhook", {"event": "nope"}),
        ("provision", {"business": "B", "engine": "bogus"}),
    ]
    for act, kw in bad:
        out = commerce_query(act, context=ctx, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            (act, kw, out)
    assert not home.exists()


def test_organ_garbage_root_fixes(tmp_path):
    home = str(tmp_path / "h")
    assert "non-negative" in handle_store_commerce(
        "products add p1 W 100 | NGN | c | -3", home=home)
    assert "weight_kg must be positive" in handle_store_commerce(
        "ship quote gig nan", home=home)
    assert "weight_kg must be positive" in handle_store_commerce(
        "ship quote gig inf", home=home)
    assert "distance_km" in handle_store_commerce(
        "ship quote gig 1 | -5", home=home)
    assert "distance_km" in handle_store_commerce(
        "ship eta gig | nan", home=home)
    assert "days must be positive" in handle_store_commerce(
        "sale list -5", home=home)
    assert "days must be positive" in handle_store_commerce(
        "digest abc", home=home)


def test_reads_quote_tax_ticket(tmp_path):
    ctx, _home = _ctx(tmp_path)
    q = commerce_query("pay", context=ctx, sub="quote",
                       provider="paystack", amount_minor=10000)
    assert q["ok"] and "Paystack" in q["reply"]
    tax = commerce_query("tax", context=ctx, amount_minor=10000,
                         jurisdiction="NG")
    assert tax["ok"] and "VAT" in tax["reply"]
    ship = commerce_query("ship", context=ctx, sub="quote",
                          carrier="gig", weight_kg=2)
    assert ship["ok"] and "estimated" in ship["reply"]
    inv = commerce_query("invoice", context=ctx, sub="create",
                         customer="Ada", amount_minor=5000)
    assert inv["ok"] and "invoice created" in inv["reply"]
    assert commerce_query("invoice", context=ctx)["ok"]
    assert commerce_query("recovery_stats", context=ctx)["ok"]
    assert commerce_query("stores", context=ctx)["total"] == 0
    missing = commerce_query("store", context=ctx, store_id="nope")
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    gone = commerce_query("products", context=ctx, sub="remove",
                          product_id="ghost")
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_secrets_never_echoed(tmp_path):
    ctx, _home = _ctx(tmp_path)
    out = commerce_query("provision", context=ctx, business="B",
                         engine="woocommerce",
                         site_url="https://example.invalid",
                         admin_password="s3cret-value")
    assert "s3cret-value" not in json.dumps(out)


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, payload = ep.h_devon_commerce(
        req("GET", {"action": "providers", "limit": "2",
                    "offset": "4"}))
    assert status == 200
    assert json.loads(payload)["count"] == 1
    with pytest.raises(HttpError) as exc:
        ep.h_devon_commerce(req("GET", {"action": "pay",
                                        "sub": "charge",
                                        "provider": "paystack",
                                        "amount_minor": "100"}))
    assert exc.value.status == 400
    status, _ct, payload = ep.h_devon_commerce(req("POST", body={
        "action": "products", "sub": "add", "product_id": "p1",
        "name": "Widget", "price_minor": 1000}))
    assert status == 200
    assert "product added" in json.loads(payload)["reply"]
    with pytest.raises(HttpError) as exc:
        ep.h_devon_commerce(req("GET", {"action": "store",
                                        "store_id": "nope"}))
    assert exc.value.status == 404
