"""Marketplace selling: Jumia (seller API), Jiji/Konga (no seller API),
Shopify (Admin REST API).

Honesty contract — nothing here fakes a marketplace:

* **Jumia** has a real seller API in-repo
  (:class:`nomorals.connectors.jumia.JumiaConnector`): products go out
  as a feed via ``submit_feed("create", ...)`` and the result is
  confirmed with ``feed_status``. Without Jumia seller credentials on
  the owner's box it refuses with ``needs_credentials`` — never a
  pretend listing.
* **Jiji / Konga** have **no seller API** (their connectors are
  read/search-only, and Jiji sits behind Cloudflare). The browser rung
  (:mod:`nomorals.browser.fallback`, capabilities ``jiji_publish`` /
  ``konga_publish``) drives the ad / seller-centre form from the pack
  in a real Chromium tab using the owner's already-logged-in session;
  on success the listing is marked ``published`` with the live URL.
  When the browser path cannot run (no session, login wall, or
  manual-only mode) Devon falls back to preparing the complete listing
  and opening a human checkpoint with exact publish steps for the
  owner, recording the listing as ``draft_ready`` until the owner marks
  it ``published`` with the live URL. A listing is never reported as
  live without that URL.
* **Shopify** has no in-repo connector until now — see
  :mod:`nomorals.connectors.shopify`. Products are created through the
  real Admin REST API with the shop's access token; without the token
  it refuses. A publish is only ``confirmed_on_remote`` after a
  follow-up read finds the product on the shop. Until a real shop has
  been connected on the owner's box, every Shopify result is marked
  ``unverified_live``.

Listings are recorded in the commerce store's ``listings`` section so
the owner can see what is drafted, published, or waiting on them.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

__all__ = [
    "MARKETPLACES",
    "listing_pack",
    "publish_to_jumia",
    "publish_to_shopify",
    "prepare_listing",
    "mark_listing_published",
    "publish_product",
    "try_browser_publish",
]

MARKETPLACES: tuple[str, ...] = ("jumia", "jiji", "konga", "shopify")

#: What each marketplace can honestly do from here.
_MARKETPLACE_NOTES: dict[str, str] = {
    "jumia": ("Seller API feed — Devon submits the product feed and "
              "confirms it with feed_status. Needs Jumia seller "
              "credentials on the owner's box."),
    "jiji": ("No seller API — Devon prepares the complete listing and "
             "the owner publishes it in their browser (Jiji is behind "
             "Cloudflare; no automation)."),
    "konga": ("No seller API — Devon prepares the complete listing and "
              "the owner publishes it in their browser."),
    "shopify": ("Admin REST API — Devon creates the product on the "
                "owner's shop. Needs the shop domain + Admin API access "
                "token on the owner's box."),
}


def _money_major(amount_minor: int) -> str:
    return f"{int(amount_minor) / 100:.2f}"


def listing_pack(product: dict[str, Any], marketplace: str) -> dict[str, Any]:
    """Build the complete listing for ``marketplace`` from a catalog product.

    Pure function — no network, no credentials. The pack is everything
    a human (or an API) needs to publish: title, price, description,
    category, tags, stock, and ready-to-paste text. ``marketplace`` must
    be one of :data:`MARKETPLACES`.
    """
    marketplace = (marketplace or "").strip().lower()
    if marketplace not in MARKETPLACES:
        raise ValueError(
            f"unknown marketplace {marketplace!r}; "
            f"choose from {', '.join(MARKETPLACES)}")
    name = str(product.get("name") or "").strip() or "Untitled product"
    price_minor = int(product.get("price_minor") or 0)
    currency = str(product.get("currency") or "NGN").upper()
    description = str(product.get("description") or "").strip()
    category = str(product.get("category") or "").strip()
    tags = [str(t) for t in (product.get("tags") or [])]
    stock = int(product.get("stock") or 0)
    if not description:
        description = name
    if tags:
        description = description + "\n\nTags: " + ", ".join(tags)
    pack: dict[str, Any] = {
        "marketplace": marketplace,
        "product_id": str(product.get("id") or ""),
        "title": name,
        "price_minor": price_minor,
        "price_text": f"{currency} {price_minor / 100:,.2f}",
        "currency": currency,
        "description": description,
        "category": category,
        "tags": tags,
        "stock": stock,
        "note": _MARKETPLACE_NOTES[marketplace],
    }
    if marketplace == "jiji":
        pack["paste_text"] = (
            f"{name}\nPrice: {pack['price_text']}\n\n{description}\n\n"
            f"Category: {category or '—'}\nStock: {stock}")
        pack["publish_steps"] = [
            "Open jiji.ng in your browser and sign in.",
            "Go to 'Post ad', pick the category, paste the title, "
            "price and description above.",
            "Add the product photos, publish, then copy the ad URL.",
            "Tell Devon: /store sell published <listing_id> <ad_url>",
        ]
    elif marketplace == "konga":
        pack["paste_text"] = (
            f"{name}\nPrice: {pack['price_text']}\n\n{description}\n\n"
            f"Category: {category or '—'}")
        pack["publish_steps"] = [
            "Open konga.com seller centre in your browser and sign in.",
            "Create a new product with the title, price and description "
            "above.",
            "Add the product photos, publish, then copy the product URL.",
            "Tell Devon: /store sell published <listing_id> <product_url>",
        ]
    return pack


def _jumia_feed_payload(products: list[dict[str, Any]]) -> dict[str, Any]:
    """Catalog products → Jumia feed payload.

    Field names follow the Jumia GPM feed shape the connector
    documents (``submit_feed``); the seller's own feed template is
    the authority on first live use — until a real feed round-trips,
    results stay ``unverified_live``.
    """
    items = []
    for p in products:
        items.append({
            "seller_sku": str(p.get("id") or ""),
            "product_name": str(p.get("name") or ""),
            "brand": str(p.get("brand") or p.get("category") or "Generic"),
            "price": int(p.get("price_minor") or 0) // 100,
            "quantity": int(p.get("stock") or 0),
            "description": str(p.get("description") or ""),
            "primary_category": str(p.get("category") or ""),
            "tags": list(p.get("tags") or []),
        })
    return {"products": items}


def publish_to_jumia(connector: Any,
                     products: list[dict[str, Any]]) -> dict[str, Any]:
    """Submit catalog products to Jumia via the seller-API feed.

    ``connector`` is a :class:`JumiaConnector` (or a fake with
    ``submit_feed``/``feed_status`` in tests). Returns the feed id and
    its processing status; ``confirmed`` is True only when
    ``feed_status`` says the feed processed. Raises the connector's
    own error (e.g. missing credentials) instead of faking success.
    """
    if connector is None:
        return {"ok": False, "marketplace": "jumia",
                "status": "needs_credentials",
                "message": ("Jumia is not connected — connect the Jumia "
                            "seller account first (Vendor Center "
                            "credentials).")}
    products = [dict(p) for p in products or []]
    if not products:
        return {"ok": False, "marketplace": "jumia",
                "status": "failed", "message": "no products to publish"}
    payload = _jumia_feed_payload(products)
    result = connector.submit_feed("create", payload)
    feed_id = str((result or {}).get("feed_id")
                  or (result or {}).get("id") or "")
    status: dict[str, Any] = {"ok": True, "marketplace": "jumia",
                              "status": "submitted",
                              "feed_id": feed_id,
                              "products": len(products),
                              "unverified_live": True,
                              "message": (f"submitted {len(products)} "
                                          f"product(s) to Jumia")}
    if feed_id:
        try:
            feed = connector.feed_status(feed_id) or {}
            state = str(feed.get("status") or feed.get("state") or "")
            status["feed_status"] = state
            if state.lower() in ("success", "completed", "processed",
                                 "done"):
                status["status"] = "published"
                status["confirmed"] = True
                status["unverified_live"] = False
        except Exception:  # noqa: BLE001 — feed check is best-effort
            status["feed_status"] = "unknown"
    return status


def publish_to_shopify(connector: Any,
                       product: dict[str, Any]) -> dict[str, Any]:
    """Create one catalog product on the owner's Shopify shop.

    ``connector`` is a :class:`ShopifyConnector` (or a fake with
    ``create_product``/``get_product`` in tests). ``confirmed_on_remote``
    is True only when a follow-up read finds the product on the shop.
    """
    if connector is None:
        return {"ok": False, "marketplace": "shopify",
                "status": "needs_credentials",
                "message": ("Shopify is not connected — connect the shop "
                            "first (shop domain + Admin API access token).")}
    created = connector.create_product(dict(product or {})) or {}
    remote_id = str(created.get("id") or "")
    status: dict[str, Any] = {"ok": True, "marketplace": "shopify",
                              "status": "created",
                              "remote_id": remote_id,
                              "unverified_live": True,
                              "confirmed_on_remote": False,
                              "message": (f"created "
                                          f"'{product.get('name')}' on "
                                          f"Shopify")}
    if remote_id:
        try:
            found = connector.get_product(remote_id) or {}
            if str(found.get("id") or "") == remote_id:
                status["confirmed_on_remote"] = True
                status["status"] = "published"
                status["unverified_live"] = False
        except Exception:  # noqa: BLE001 — confirm read is best-effort
            pass
    return status


def prepare_listing(store: Any, product: dict[str, Any],
                    marketplace: str, *,
                    now: float | None = None) -> dict[str, Any]:
    """Record a marketplace listing as ``draft_ready`` with its pack.

    For Jiji/Konga this *is* the publish step Devon can honestly do:
    the pack is complete and the owner publishes it in their browser.
    For Jumia/Shopify it is the pre-flight record before the API call
    (callers update the row to ``published`` afterwards).
    """
    pack = listing_pack(product, marketplace)
    row = {
        "id": f"listing-{uuid.uuid4().hex[:12]}",
        "product_id": pack["product_id"],
        "marketplace": marketplace,
        "status": "draft_ready",
        "title": pack["title"],
        "price_minor": pack["price_minor"],
        "url": "",
        "ts": float(now if now is not None else time.time()),
        "pack": pack,
    }
    store.record_listing(row)
    return dict(row)


def mark_listing_published(store: Any, listing_id: str, url: str, *,
                           now: float | None = None) -> dict[str, Any] | None:
    """Owner confirms a listing went live: record the live URL.

    Returns the updated row, or None when the listing id is unknown.
    A listing only ever becomes ``published`` through this call — never
    from a draft step.
    """
    url = (url or "").strip()
    if not url:
        raise ValueError("mark_listing_published needs the live URL")
    listings = store.list_listings()
    for row in listings:
        if str(row.get("id")) == str(listing_id):
            row["status"] = "published"
            row["url"] = url
            row["published_ts"] = float(
                now if now is not None else time.time())
            store.record_listing(row)
            return dict(row)
    return None


def try_browser_publish(
    marketplace: str,
    pack: dict[str, Any],
    *,
    driver: Any = None,
    driver_factory: Any = None,
    manual_only: bool | None = None,
) -> dict[str, Any] | None:
    """One browser-rung publish attempt for a Jiji/Konga pack.

    Returns the browser result ``{ok, url, receipt, ...}`` on success,
    ``{ok: False, error, receipt}`` when the attempt ran and failed, or
    ``None`` when no attempt was made at all — manual-only mode, or no
    logged-in session to work with (``browser_session_ready``). The
    caller keeps the honest ``draft_ready`` behaviour in the None case
    and marks the listing published from the result in the success case.
    Never raises: a browser failure is data for the caller, not an
    exception into it.
    """
    from ..browser.fallback import (
        browser_session_ready,
        publish_listing_via_browser,
    )
    from ..browser.fallback import (
        manual_only as _browser_manual_only,
    )

    target = (marketplace or "").strip().lower()
    if target not in ("jiji", "konga"):
        return None
    if _browser_manual_only(target, manual_only):
        return None
    if not browser_session_ready(target, driver=driver,
                                 driver_factory=driver_factory):
        return None
    try:
        result, receipt = publish_listing_via_browser(
            target, pack, driver=driver, driver_factory=driver_factory)
    except Exception as exc:  # noqa: BLE001 - a browser failure is data
        failed_receipt = getattr(exc, "receipt", None)
        if hasattr(failed_receipt, "to_dict"):
            failed_receipt = failed_receipt.to_dict()
        return {
            "ok": False,
            "marketplace": target,
            "error": str(exc),
            "receipt": failed_receipt,
        }
    out = dict(result or {})
    out["receipt"] = receipt
    return out


def publish_product(product: dict[str, Any],
                    marketplaces: list[str] | None = None, *,
                    jumia: Any = None, shopify: Any = None,
                    store: Any = None,
                    driver: Any = None,
                    driver_factory: Any = None,
                    manual_only: bool | None = None) -> list[dict[str, Any]]:
    """Publish one product to each named marketplace.

    ``jumia``/``shopify`` are live connectors (or None → the result
    says ``needs_credentials``). Jiji/Konga first attempt the browser
    rung with the prepared pack (needs the owner's logged-in session;
    see :func:`try_browser_publish`) — on success the listing is
    marked ``published`` with the live URL, on failure (or with no
    session / manual-only mode) the result is the honest
    ``draft_ready`` pack and the owner publishes it in their browser.
    ``driver`` / ``driver_factory`` inject the browser driver (the
    test seam); ``manual_only`` forces the owner checkpoint path.
    """
    targets = [m.strip().lower()
               for m in (marketplaces or ["jumia"])]
    results: list[dict[str, Any]] = []
    for target in targets:
        if target not in MARKETPLACES:
            results.append({"ok": False, "marketplace": target,
                            "status": "failed",
                            "message": f"unknown marketplace {target!r}"})
            continue
        if target == "jumia":
            results.append(publish_to_jumia(jumia, [product]))
        elif target == "shopify":
            results.append(publish_to_shopify(shopify, product))
        else:
            pack = listing_pack(product, target)
            browser = try_browser_publish(
                target, pack, driver=driver,
                driver_factory=driver_factory, manual_only=manual_only)
            if browser is not None and browser.get("ok") and browser.get("url"):
                url = str(browser["url"])
                listing_id = ""
                if store is not None:
                    row = prepare_listing(store, product, target)
                    listing_id = row["id"]
                    mark_listing_published(store, listing_id, url)
                results.append({
                    "ok": True, "marketplace": target,
                    "status": "published",
                    "listing_id": listing_id,
                    "url": url,
                    "pack": pack,
                    "receipt": browser.get("receipt"),
                    "message": (f"{target} published in the browser: {url}"),
                })
            else:
                if store is not None:
                    row = prepare_listing(store, product, target)
                    listing_id = row["id"]
                    message = (f"{target} has no seller API — listing "
                               f"prepared (id {row['id']}); publish it "
                               f"in your browser, then /store sell "
                               f"published {row['id']} <url>")
                    results.append({
                        "ok": True, "marketplace": target,
                        "status": "draft_ready",
                        "listing_id": listing_id,
                        "pack": pack,
                        "receipt": (browser or {}).get("receipt"),
                        "message": message + (
                            f" (browser attempt failed: "
                            f"{browser.get('error', '')})"
                            if browser is not None else ""),
                    })
                else:
                    results.append({
                        "ok": True, "marketplace": target,
                        "status": "draft_ready",
                        "pack": pack,
                        "receipt": (browser or {}).get("receipt"),
                        "message": (f"{target} has no seller API — listing "
                                    "prepared; publish it in your browser."
                                    + (f" (browser attempt failed: "
                                       f"{browser.get('error', '')})"
                                       if browser is not None else "")),
                    })
    return results
