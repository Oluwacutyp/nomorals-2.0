"""Wave-4 commerce builder organ: catalog -> cart -> checkout plan
-> receipt, plus a storefront builder plan. NO real money.

Devon already owns a commerce department (catalog sync, storefront
cover briefs, payments, dunning, cart recovery) and a builders
department, but no single plain-word surface that composes them into
the buyer/operator chain: browse a catalog, price a cart, plan a
checkout, and mint a verifiable receipt. This organ is that chain,
built plan-first and honest about its boundary:

* ``catalog`` validates + normalizes caller-supplied products (the
  same dict shape as ``nomorals.commerce.catalog``), then searches /
  filters / sorts / pages them. It invents no products: an empty
  catalog is reported empty, never seeded.
* ``cart`` prices cart lines against that catalog in integer minor
  units only. Stock, currency and quantity violations are named
  blockers, not silent corrections. Discount/tax are basis points
  with half-up rounding, named in the result.
* ``checkout_plan`` turns a priced cart into an ordered checkout
  plan: steps, required fields (names only — values are never
  echoed), payment rungs named as plans, and every blocker that
  must clear first. ``real_money`` and ``charge_attempted`` are
  always ``False``; this organ cannot charge anyone.
* ``receipt`` mints a deterministic, hash-chained receipt from a
  checkout plan (same plan -> same receipt id, no timestamps), and
  ``verify_receipt`` recomputes the chain so tampering fails loudly.
* ``builder`` composes the existing catalog feed export + storefront
  cover briefs into a storefront build plan: pages, sections, feed,
  cover briefs, launch checklist. Nothing is deployed or published
  and no image is claimed generated.

All computation is local and deterministic. Caller JSON is capped
and strictly typed (bools are not ints, floats are not money).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = ["commerce_builder", "price_cart", "register"]

_ACTIONS = ("status", "catalog", "product", "cart", "checkout_plan",
            "receipt", "verify_receipt", "builder")
_MAX_PRODUCTS = 500
_MAX_LINES = 100
_MAX_QTY = 10_000
_MAX_PRICE_MINOR = 10**12
_MAX_JSON = 262_144
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_PRODUCT_FIELDS = {"id", "name", "price_minor", "currency",
                   "description", "category", "stock", "tags",
                   "image_spec", "brand_voice"}
#: Payment rungs a checkout plan may name. Plans only — naming a rung
#: never implies a provider is configured or a charge can run.
_PAYMENT_RUNGS = ("card", "bank_transfer", "cash_on_delivery",
                  "wallet")
_REQUIRED_FIELDS = ("buyer_name", "buyer_contact", "delivery_address")


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_json(raw: Any, what: str) -> Any:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (list, dict)):
        return raw
    if not isinstance(raw, str):
        raise ValueError(f"{what} must be JSON text or a value")
    if len(raw) > _MAX_JSON:
        raise ValueError(f"{what} too large (cap {_MAX_JSON} chars)")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} is not valid JSON: {exc.msg}") \
            from None


def _validate_product(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"product[{index}] must be an object")
    unknown = sorted(set(raw) - _PRODUCT_FIELDS)
    if unknown:
        raise ValueError(
            f"product[{index}] unknown fields: {', '.join(unknown)}")
    pid = raw.get("id")
    if not isinstance(pid, str) or not _ID_RE.match(pid):
        raise ValueError(f"product[{index}] id must match "
                         "[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() \
            or len(name) > 200:
        raise ValueError(f"product {pid} name must be 1-200 chars")
    price = raw.get("price_minor")
    if not _is_int(price) or not 0 <= price <= _MAX_PRICE_MINOR:
        raise ValueError(f"product {pid} price_minor must be an "
                         "integer minor-unit amount (no floats, "
                         "no bools)")
    currency = raw.get("currency", "NGN")
    if not isinstance(currency, str) \
            or not _CURRENCY_RE.match(currency):
        raise ValueError(f"product {pid} currency must be a "
                         "3-letter uppercase code")
    stock = raw.get("stock", 0)
    if not _is_int(stock) or not 0 <= stock <= _MAX_QTY * 100:
        raise ValueError(f"product {pid} stock must be a "
                         "non-negative integer")
    tags = raw.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 32 or any(
            not isinstance(t, str) or len(t) > 64 for t in tags):
        raise ValueError(f"product {pid} tags must be <=32 short "
                         "strings")
    out: dict[str, Any] = {
        "id": pid, "name": name.strip(), "price_minor": price,
        "currency": currency, "stock": stock,
        "tags": sorted(set(tags)),
    }
    for field in ("description", "category", "image_spec",
                  "brand_voice"):
        value = raw.get(field, "")
        if not isinstance(value, str) or len(value) > 2000:
            raise ValueError(f"product {pid} {field} must be a "
                             "string <=2000 chars")
        out[field] = value
    out["in_stock"] = stock > 0
    return out


def _validate_catalog(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("catalog must be a JSON list of products")
    if len(raw) > _MAX_PRODUCTS:
        raise ValueError(f"catalog too large (cap {_MAX_PRODUCTS})")
    products = [_validate_product(p, i) for i, p in enumerate(raw)]
    seen: set[str] = set()
    for p in products:
        if p["id"] in seen:
            raise ValueError(f"duplicate product id {p['id']!r}")
        seen.add(p["id"])
    return products


def _bps_amount(amount_minor: int, bps: int) -> int:
    """Basis-points share of an amount, half-up, integer minor."""
    return (amount_minor * bps + 5000) // 10000


def price_cart(products: list[dict[str, Any]], raw_cart: Any, *,
               discount_bps: int = 0, tax_bps: int = 0,
               shipping_minor: int = 0) -> dict[str, Any]:
    """Price cart lines against a validated catalog. Pure, local.

    Returns priced lines + totals, or named blockers. A cart with
    blockers still prices what it can, but ``checkout_ready`` is
    False and no total is dressed up as payable.
    """
    for label, value, cap in (("discount_bps", discount_bps, 10000),
                              ("tax_bps", tax_bps, 10000),
                              ("shipping_minor", shipping_minor,
                               _MAX_PRICE_MINOR)):
        if not _is_int(value) or not 0 <= value <= cap:
            raise ValueError(f"{label} must be an integer "
                             f"0..{cap}")
    if raw_cart is None:
        raw_cart = []
    if not isinstance(raw_cart, list):
        raise ValueError("cart must be a JSON list of lines")
    if len(raw_cart) > _MAX_LINES:
        raise ValueError(f"cart too large (cap {_MAX_LINES} lines)")
    by_id = {p["id"]: p for p in products}
    lines: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []
    currencies: set[str] = set()
    seen: set[str] = set()
    subtotal = 0
    for i, raw in enumerate(raw_cart):
        if not isinstance(raw, dict) \
                or set(raw) - {"product_id", "qty"}:
            raise ValueError(f"cart[{i}] must be "
                             "{product_id, qty} only")
        pid, qty = raw.get("product_id"), raw.get("qty")
        if not isinstance(pid, str) or not _is_int(qty) \
                or not 1 <= qty <= _MAX_QTY:
            raise ValueError(f"cart[{i}] needs product_id and "
                             f"integer qty 1..{_MAX_QTY}")
        if pid in seen:
            blockers.append({"kind": "duplicate_line",
                             "product_id": pid})
            continue
        seen.add(pid)
        product = by_id.get(pid)
        if product is None:
            blockers.append({"kind": "unknown_product",
                             "product_id": pid})
            continue
        currencies.add(product["currency"])
        if qty > product["stock"]:
            blockers.append({"kind": "insufficient_stock",
                             "product_id": pid, "qty": qty,
                             "stock": product["stock"]})
        line_total = product["price_minor"] * qty
        subtotal += line_total
        lines.append({
            "product_id": pid, "name": product["name"], "qty": qty,
            "unit_price_minor": product["price_minor"],
            "currency": product["currency"],
            "line_total_minor": line_total,
        })
    if len(currencies) > 1:
        blockers.append({"kind": "mixed_currency",
                         "currencies": sorted(currencies)})
    if not lines and not blockers:
        blockers.append({"kind": "empty_cart"})
    discount = _bps_amount(subtotal, discount_bps)
    taxable = subtotal - discount
    tax = _bps_amount(taxable, tax_bps)
    total = taxable + tax + shipping_minor
    return {
        "lines": lines,
        "currency": sorted(currencies)[0]
        if len(currencies) == 1 else None,
        "subtotal_minor": subtotal,
        "discount_bps": discount_bps, "discount_minor": discount,
        "tax_bps": tax_bps, "tax_minor": tax,
        "shipping_minor": shipping_minor,
        "total_minor": total,
        "rounding": "half-up on discount/tax basis points; "
                    "integer minor units throughout",
        "blockers": blockers,
        "checkout_ready": not blockers,
    }


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _checkout_plan(priced: dict[str, Any], *, shop_name: str,
                   payment_rungs: list[str],
                   provided_fields: list[str]) -> dict[str, Any]:
    blockers = list(priced["blockers"])
    missing = [f for f in _REQUIRED_FIELDS
               if f not in provided_fields]
    if missing:
        blockers.append({"kind": "missing_fields",
                         "fields": missing})
    plan_core = {
        "shop_name": shop_name,
        "currency": priced["currency"],
        "lines": priced["lines"],
        "subtotal_minor": priced["subtotal_minor"],
        "discount_minor": priced["discount_minor"],
        "tax_minor": priced["tax_minor"],
        "shipping_minor": priced["shipping_minor"],
        "total_minor": priced["total_minor"],
        "payment_rungs": payment_rungs,
        "required_fields": list(_REQUIRED_FIELDS),
    }
    return {
        **plan_core,
        "plan_id": _sha(plan_core),
        "steps": [
            "confirm cart lines, stock and total with buyer",
            "collect required fields (names in required_fields)",
            "reserve stock in the commerce department store",
            "hand off to a configured payment rung — outside "
            "this organ, only with explicit operator approval",
            "mint receipt from this plan and verify its chain",
        ],
        "blockers": blockers,
        "checkout_ready": not blockers,
        "real_money": False,
        "charge_attempted": False,
        "claim": "checkout PLAN only: no charge, no reservation, "
                 "no order placed; payment rungs are named, "
                 "not proven configured",
    }


def _receipt(plan: dict[str, Any]) -> dict[str, Any]:
    if not plan.get("checkout_ready"):
        return _err("refused",
                    "receipt refused: checkout plan is not ready "
                    f"(blockers: {plan.get('blockers')})")
    core = {k: plan[k] for k in (
        "plan_id", "shop_name", "currency", "lines",
        "subtotal_minor", "discount_minor", "tax_minor",
        "shipping_minor", "total_minor", "payment_rungs")}
    chain = _sha({"genesis": "commerce-builder-receipt-v1",
                  "plan_id": plan["plan_id"]})
    for line in plan["lines"]:
        chain = _sha({"prev": chain, "line": line})
    receipt = {**core, "chain": chain,
               "real_money": False, "charge_attempted": False,
               "claim": "plan receipt: proves the priced plan, "
                        "not a payment; no money moved"}
    receipt["receipt_id"] = _sha(receipt)
    return {"ok": True, "action": "receipt", "receipt": receipt}


def _verify_receipt(receipt: Any) -> dict[str, Any]:
    if not isinstance(receipt, dict):
        return _err("bad_input", "receipt must be an object")
    claimed = receipt.get("receipt_id")
    body = {k: v for k, v in receipt.items() if k != "receipt_id"}
    findings: list[str] = []
    if not isinstance(claimed, str) or _sha(body) != claimed:
        findings.append("receipt_id does not recompute (tampered "
                        "or foreign receipt)")
    lines = receipt.get("lines")
    if isinstance(lines, list) and receipt.get("plan_id"):
        chain = _sha({"genesis": "commerce-builder-receipt-v1",
                      "plan_id": receipt["plan_id"]})
        for line in lines:
            chain = _sha({"prev": chain, "line": line})
        if chain != receipt.get("chain"):
            findings.append("line chain does not recompute")
        subtotal = sum(
            line.get("line_total_minor", 0) for line in lines
            if isinstance(line, dict)
            and _is_int(line.get("line_total_minor")))
        if subtotal != receipt.get("subtotal_minor"):
            findings.append("subtotal does not match lines")
    else:
        findings.append("receipt lines/plan_id missing")
    if receipt.get("real_money") is not False \
            or receipt.get("charge_attempted") is not False:
        findings.append("receipt claims real money — this organ "
                        "never moves money")
    return {"ok": True, "action": "verify_receipt",
            "valid": not findings, "findings": findings}


def _builder_plan(products: list[dict[str, Any]], *,
                  shop_name: str) -> dict[str, Any]:
    from ..commerce.catalog import Catalog
    from ..commerce.storefront import Product, cover_brief

    catalog = Catalog([{k: p[k] for k in (
        "id", "name", "price_minor", "currency", "description",
        "category", "stock", "tags")} for p in products])
    categories = sorted({p["category"] for p in products
                         if p["category"]})
    briefs = [cover_brief(Product(
        id=p["id"], name=p["name"],
        price_minor=p["price_minor"], currency=p["currency"],
        description=p["description"], tags=p["tags"],
        category=p["category"], image_spec=p["image_spec"],
        stock=p["stock"], brand_voice=p["brand_voice"]))
        for p in products[:50]]
    return {
        "ok": True, "action": "builder", "shop_name": shop_name,
        "product_count": len(products),
        "categories": categories,
        "pages": ["home", "catalog", "product", "cart",
                  "checkout", "receipt"]
        + [f"category:{c}" for c in categories],
        "sections": ["hero", "featured products", "category grid",
                     "trust + delivery notes", "footer"],
        "feed_json": catalog.feed_export("json"),
        "cover_briefs": briefs,
        "cover_briefs_truncated": len(products) > 50,
        "launch_checklist": [
            "confirm catalog prices/stock against the real store",
            "generate covers from briefs (none claimed here)",
            "configure a payment rung outside this organ",
            "dry-run cart -> checkout_plan -> receipt -> verify",
            "operator approves publish; nothing auto-deploys",
        ],
        "deployed": False, "published": False,
        "claim": "builder PLAN only: feed + briefs composed from "
                 "the existing commerce department; no site "
                 "deployed, no image generated",
    }


def commerce_builder(action: str = "status", query: str = "",
                     catalog_json: Any = "", cart_json: Any = "",
                     product_id: str = "", category: str = "",
                     shop_name: str = "Devon shop",
                     payment_rungs: str = "",
                     provided_fields: str = "",
                     receipt_json: Any = "",
                     discount_bps: int = 0, tax_bps: int = 0,
                     shipping_minor: int = 0,
                     limit: int = 20, offset: int = 0
                     ) -> dict[str, Any]:
    act = str(action or "status").strip().lower()
    if act not in _ACTIONS:
        return _err("bad_input",
                    f"unknown action {act!r}; try status")
    if not _is_int(limit) or not _is_int(offset):
        return _err("bad_input", "limit/offset must be integers")
    limit = max(1, min(100, limit))
    offset = max(0, offset)
    shop = str(shop_name or "Devon shop").strip()[:120] \
        or "Devon shop"
    try:
        products = _validate_catalog(
            _parse_json(catalog_json, "catalog_json"))
        cart = _parse_json(cart_json, "cart_json")
        if act == "status":
            return {"ok": True, "action": "status",
                    "actions": list(_ACTIONS),
                    "real_money": False, "charge_attempted": False,
                    "claim": "catalog/cart/checkout-plan/receipt/"
                             "builder plans, local + deterministic; "
                             "no charge, order, reservation, "
                             "deploy or publish ever happens here"}
        if act == "catalog":
            q = str(query or "").strip().lower()
            rows = [p for p in products
                    if (not q or q in p["name"].lower()
                        or q in p["description"].lower()
                        or any(q in t.lower() for t in p["tags"]))
                    and (not category
                         or p["category"] == category)]
            rows.sort(key=lambda p: (p["category"], p["name"],
                                     p["id"]))
            return {"ok": True, "action": "catalog",
                    "total": len(rows),
                    "products": rows[offset:offset + limit],
                    "limit": limit, "offset": offset,
                    "claim": "caller-supplied catalog, validated; "
                             "nothing seeded or invented"}
        if act == "product":
            for p in products:
                if p["id"] == product_id:
                    return {"ok": True, "action": "product",
                            "product": p}
            return _err("not_found",
                        f"no product {product_id!r} in catalog")
        if act == "builder":
            return _builder_plan(products, shop_name=shop)
        if act == "verify_receipt":
            return _verify_receipt(
                _parse_json(receipt_json, "receipt_json"))
        priced = price_cart(products, cart,
                            discount_bps=discount_bps,
                            tax_bps=tax_bps,
                            shipping_minor=shipping_minor)
        if act == "cart":
            return {"ok": True, "action": "cart", **priced,
                    "real_money": False}
        rungs = [r.strip() for r in
                 str(payment_rungs or "").split(",") if r.strip()] \
            or ["bank_transfer"]
        bad = [r for r in rungs if r not in _PAYMENT_RUNGS]
        if bad:
            return _err("bad_input",
                        f"unknown payment rungs {bad}; allowed "
                        f"{list(_PAYMENT_RUNGS)}")
        provided = [f.strip() for f in
                    str(provided_fields or "").split(",")
                    if f.strip()]
        plan = _checkout_plan(priced, shop_name=shop,
                              payment_rungs=rungs,
                              provided_fields=provided)
        if act == "checkout_plan":
            return {"ok": True, "action": "checkout_plan", **plan}
        return _receipt(plan)
    except ValueError as exc:
        return _err("bad_input", str(exc))


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "commerce_builder",
        description=(
            "Wave-4 commerce + builder. Plain words: 'show the "
            "catalog', 'price this cart', 'checkout plan for this "
            "cart', 'receipt for this checkout plan', 'verify this "
            "receipt', 'build a storefront plan for my shop'. "
            "Catalog/cart/checkout/receipt/builder are local "
            "deterministic plans in integer minor units — NO real "
            "money, no charge, order, reservation, deploy or "
            "publish ever happens here."),
        capability=Capability.DB_READ,
        action_capabilities={
            "catalog": Capability.DB_READ,
            "product": Capability.DB_READ,
            "cart": Capability.DB_READ,
            "checkout_plan": Capability.DB_READ,
            "receipt": Capability.DB_READ,
            "verify_receipt": Capability.DB_READ,
            "builder": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["commerce.catalog", "commerce.cart",
                       "commerce.receipt", "text.query"],
            "outputs": ["commerce.catalog", "commerce.cart",
                        "commerce.checkout_plan",
                        "commerce.receipt",
                        "commerce.storefront_plan"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|catalog|product|cart|"
                      "checkout_plan|receipt|verify_receipt|builder",
            "query": "str — catalog search text",
            "catalog_json": "str — JSON list of products "
                            "{id,name,price_minor,currency,stock,"
                            "category,tags,description}",
            "cart_json": "str — JSON list of {product_id,qty}",
            "product_id": "str — product action id",
            "category": "str — catalog category filter",
            "shop_name": "str — shop display name",
            "payment_rungs": "str — comma list card|"
                             "bank_transfer|cash_on_delivery|wallet",
            "provided_fields": "str — comma list of checkout "
                               "field NAMES already provided",
            "receipt_json": "str — receipt JSON to verify",
            "discount_bps": "int — discount basis points 0..10000",
            "tax_bps": "int — tax basis points 0..10000",
            "shipping_minor": "int — shipping, minor units",
            "limit": "int — catalog page size (cap 100)",
            "offset": "int — catalog page offset",
        },
        examples=["price this cart", "checkout plan for my shop",
                  "build a storefront plan", "verify this receipt"],
    )
    def commerce_builder_tool(action: str = "status",
                              query: str = "",
                              catalog_json: str = "",
                              cart_json: str = "",
                              product_id: str = "",
                              category: str = "",
                              shop_name: str = "Devon shop",
                              payment_rungs: str = "",
                              provided_fields: str = "",
                              receipt_json: str = "",
                              discount_bps: int = 0,
                              tax_bps: int = 0,
                              shipping_minor: int = 0,
                              limit: int = 20,
                              offset: int = 0) -> dict[str, Any]:
        return commerce_builder(
            action=action, query=query, catalog_json=catalog_json,
            cart_json=cart_json, product_id=product_id,
            category=category, shop_name=shop_name,
            payment_rungs=payment_rungs,
            provided_fields=provided_fields,
            receipt_json=receipt_json, discount_bps=discount_bps,
            tax_bps=tax_bps, shipping_minor=shipping_minor,
            limit=limit, offset=offset)
