"""Shopify connector: sell the catalog on the owner's Shopify shop.

Shopify Admin REST API (``2024-01``), ``https://{shop}/admin/api``.
Auth is a custom-app Admin API access token (``shpat_…``) with
``read_products`` / ``write_products`` / ``read_orders`` scopes,
created in the shop admin (Settings → Apps → Develop apps). The shop
domain is the vault username, the token is the vault password — the
token never appears in chat, logs, or argv.

**Live status is honest, not assumed.** ``connect()`` verifies the
token against ``GET /shop.json`` before vaulting it; every publish
confirms itself with a follow-up read. Until a real shop has been
connected on the owner's box, nothing here claims to be live —
:mod:`nomorals.commerce.marketplaces` marks those results
``unverified_live``. Tests inject a fake HTTP client; production uses
the real ``HttpClient``.

Docs: https://shopify.dev/docs/api/admin-rest
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from ..core.logging_setup import get_logger
from .auth import prompt_secret
from .base import (
    AuthMethod,
    Connector,
    ConnectorError,
    ConnectorStatus,
    ConnectResult,
)
from .registry import register_connector

__all__ = ["ShopifyConnector", "ShopifyError", "SHOPIFY_API_VERSION"]

_log = get_logger(__name__)

SHOPIFY_API_VERSION = "2024-01"
DOCS_URL = "https://shopify.dev/docs/api/admin-rest"
KEY_ENV = "SHOPIFY_ADMIN_TOKEN"
SHOP_ENV = "SHOPIFY_SHOP_DOMAIN"


class ShopifyError(ConnectorError):
    """A Shopify operation could not be completed for real."""

    def __init__(self, message: str, *, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


@register_connector
class ShopifyConnector(Connector):
    """Shopify selling on the owner's shop (Admin REST API)."""

    id = "shopify"
    name = "Shopify"
    description = (
        "Shopify selling: list/create products and list orders on the "
        "owner's shop via the Admin REST API (custom-app access token). "
        "Needs SHOPIFY_SHOP_DOMAIN + SHOPIFY_ADMIN_TOKEN."
    )
    auth_methods = (AuthMethod.API_KEY,)
    CATEGORY = "commerce"
    PROVISIONABLE: tuple[str, ...] = ("product",)

    # ── credentials ────────────────────────────────────────────────

    def _require_creds(self) -> tuple[str, str]:
        """(shop_domain, access_token) or a ShopifyError naming the fix."""
        cred = self._load_credential()
        if cred is None:
            raise ShopifyError(
                "Shopify is not connected — run "
                "`nm connectors connect --name shopify` "
                "(needs the shop domain + an Admin API access token from "
                "Shopify admin → Settings → Apps → Develop apps)"
            )
        shop = str(cred.username or "").strip()
        token = str(cred.password or "").strip()
        if not shop or not token:
            raise ShopifyError(
                "Shopify credential is incomplete (missing shop domain "
                "or access token) — reconnect with "
                "`nm connectors connect --name shopify`"
            )
        return shop, token

    @staticmethod
    def _normalise_shop(shop: str) -> str:
        shop = (shop or "").strip().lower()
        shop = shop.removeprefix("https://").removeprefix("http://")
        shop = shop.rstrip("/")
        if not shop:
            raise ShopifyError("shop domain is empty")
        if "." not in shop:
            shop = f"{shop}.myshopify.com"
        return shop

    # ── REST ─────────────────────────────────────────────────────────

    def _api(self, method: str, path: str, *,
             shop: str | None = None, token: str | None = None,
             payload: dict[str, Any] | None = None,
             params: dict[str, Any] | None = None) -> Any:
        """One Shopify Admin API call. Raises ShopifyError on any failure."""
        if shop is None or token is None:
            shop, token = self._require_creds()
        url = (f"https://{shop}/admin/api/{SHOPIFY_API_VERSION}{path}")
        headers = {"X-Shopify-Access-Token": token}
        try:
            if method == "GET":
                resp = self.http.get(url, headers=headers, params=params)
            elif method == "POST":
                resp = self.http.post_json(url, payload or {},
                                           headers=headers)
            elif method == "PUT":
                body = json.dumps(payload or {}).encode("utf-8")
                resp = self.http.request(
                    "PUT", url, data=body,
                    headers={**headers, "Content-Type": "application/json"})
            else:
                raise ShopifyError(f"unsupported method {method}")
        except ShopifyError:
            raise
        except Exception as exc:  # noqa: BLE001 - network layer is opaque
            raise ShopifyError(f"shopify request failed: {exc}") from exc
        if resp.status == 429:
            raise ShopifyError(
                "Shopify rate limit exceeded (429) — slow down",
                status_code=429)
        if resp.status in (401, 403):
            raise ShopifyError(
                "Shopify rejected the access token "
                f"({resp.status}) — check the token's scopes "
                "(read_products, write_products, read_orders) and reconnect",
                status_code=resp.status)
        if not resp.ok:
            try:
                detail = str((resp.json() or {}).get("errors", ""))
            except Exception:  # noqa: BLE001 - fall back to raw text
                detail = resp.text[:200]
            raise ShopifyError(
                f"shopify {method} {path} failed ({resp.status}): {detail}",
                status_code=resp.status)
        return resp.json()

    # ── lifecycle ────────────────────────────────────────────────────

    def connect(self, *, shop_domain: str | None = None,
                access_token: str | None = None) -> ConnectResult:
        """Validate a shop domain + Admin API token and vault them."""
        existing = self._load_credential()
        if existing is not None:
            raise ConnectorError(
                "shopify is already connected — one shop per service. "
                "Disconnect first to switch shops."
            )
        shop = (shop_domain or "").strip() \
            or os.environ.get(SHOP_ENV, "").strip()
        if not shop:
            shop = prompt_secret(
                "Shopify shop domain (e.g. myshop.myshopify.com)",
                env_var=SHOP_ENV)
        shop = self._normalise_shop(shop)
        token = (access_token or "").strip() \
            or os.environ.get(KEY_ENV, "").strip()
        if not token:
            token = prompt_secret(
                "Shopify Admin API access token (shpat_… from Shopify "
                "admin → Settings → Apps → Develop apps)",
                env_var=KEY_ENV)
        if not token:
            raise ShopifyError("empty access token: nothing to connect with")
        if not (token.startswith("shpat_") or token.startswith("shppa_")):
            raise ShopifyError(
                "that doesn't look like a Shopify Admin API access token "
                "(expected shpat_… — a custom-app token, not a password)")
        shop_data = self._api("GET", "/shop.json", shop=shop, token=token)
        shop_info = (shop_data or {}).get("shop", {}) or {}
        label = str(shop_info.get("name") or shop_info.get("domain") or shop)
        self._store_credential(
            shop, token,
            credential_type="api_key",
            scopes=["read_products", "write_products", "read_orders"],
            metadata={"shop_domain": shop,
                      "shop_id": shop_info.get("id", "")},
        )
        _log.info("shopify connected (%s)", label)
        return ConnectResult(
            ok=True, account=label,
            scopes=["read_products", "write_products", "read_orders"],
            message=(f"Shopify connected: {label} "
                     f"(Admin API {SHOPIFY_API_VERSION}). "
                     f"Docs: {DOCS_URL}"),
        )

    def disconnect(self) -> None:
        self._clear_credential()

    def status(self) -> ConnectorStatus:
        cred = self._load_credential()
        if cred is None:
            return ConnectorStatus(
                connected=False,
                detail="not connected — run `nm connectors connect "
                       "--name shopify` (SHOPIFY_SHOP_DOMAIN + "
                       "SHOPIFY_ADMIN_TOKEN)",
            )
        try:
            shop_data = self._api("GET", "/shop.json")
            shop_info = (shop_data or {}).get("shop", {}) or {}
        except ShopifyError as exc:
            return ConnectorStatus(
                connected=False,
                account=str(cred.username or ""),
                last_checked=time.time(),
                detail=f"token rejected ({exc}): reconnect in the "
                       "Shopify admin",
            )
        return ConnectorStatus(
            connected=True,
            account=str(shop_info.get("domain") or cred.username or ""),
            scopes=["read_products", "write_products", "read_orders"],
            last_checked=time.time(),
            detail=f"shop: {shop_info.get('name') or ''} "
                   f"({shop_info.get('plan_name', '') or 'plan unknown'})",
        )

    def test_connection(self) -> bool:
        try:
            return self.status().connected
        except Exception:  # noqa: BLE001 - offline / bad token → not linked
            return False

    def connect_instructions(self) -> str:
        return (
            "Shopify: in the shop admin go to Settings → Apps and "
            "integrations → Develop apps → Create an app, grant "
            "read_products, write_products and read_orders, install it, "
            "and copy the Admin API access token (shpat_…). Then run "
            "`nm connectors connect --name shopify` with the shop domain "
            f"(e.g. myshop.myshopify.com) and the token. Docs: {DOCS_URL}"
        )

    def capabilities(self) -> dict[str, Any]:
        caps = super().capabilities()
        caps["selling"] = {
            "create_product": True, "list_products": True,
            "list_orders": True,
        }
        caps["verified_live"] = False
        return caps

    # ── selling ──────────────────────────────────────────────────────

    @staticmethod
    def product_payload(product: dict[str, Any]) -> dict[str, Any]:
        """Catalog product dict → Shopify product payload (pure)."""
        name = str(product.get("name") or "").strip()
        if not name:
            raise ShopifyError("product needs a name")
        price_minor = int(product.get("price_minor") or 0)
        if price_minor < 0:
            raise ShopifyError("price_minor must be non-negative")
        variant: dict[str, Any] = {
            "price": f"{price_minor / 100:.2f}",
            "inventory_quantity": int(product.get("stock") or 0),
            "sku": str(product.get("id") or ""),
        }
        body: dict[str, Any] = {
            "title": name,
            "body_html": str(product.get("description") or ""),
            "vendor": str(product.get("brand") or product.get("category")
                          or ""),
            "product_type": str(product.get("category") or ""),
            "tags": ", ".join(str(t) for t in (product.get("tags") or [])),
            "status": "active",
            "variants": [variant],
        }
        return {"product": {k: v for k, v in body.items() if v not in ("", [])}}

    def create_product(self, product: dict[str, Any]) -> dict[str, Any]:
        """Create a product on the shop. Returns the remote product."""
        payload = self.product_payload(product)
        created = self._api("POST", "/products.json", payload=payload)
        remote = (created or {}).get("product", {}) or {}
        if not remote.get("id"):
            raise ShopifyError(
                "Shopify did not return a product id for the created "
                "product — the create may have failed silently")
        return remote

    def get_product(self, product_id: str) -> dict[str, Any]:
        """One remote product by id."""
        if not str(product_id or "").strip():
            raise ShopifyError("get_product needs a product id")
        data = self._api("GET", f"/products/{product_id}.json")
        return (data or {}).get("product", {}) or {}

    def list_products(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Remote products, newest first."""
        data = self._api("GET", "/products.json",
                         params={"limit": max(1, min(250, int(limit or 20)))})
        products = (data or {}).get("products", []) or []
        return [dict(p) for p in products]

    def list_orders(self, *, limit: int = 20,
                    status: str = "any") -> list[dict[str, Any]]:
        """Remote orders (``status``: any|open|closed|cancelled)."""
        data = self._api("GET", "/orders.json",
                         params={"limit": max(1, min(250, int(limit or 20))),
                                 "status": status or "any"})
        orders = (data or {}).get("orders", []) or []
        return [dict(o) for o in orders]
