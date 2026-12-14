"""Product-level sales records: the raw material for what-sold analytics.

The commerce organs recorded money (ledger rows, payments) but never
*which product* sold, in what quantity, through which channel, or after
which post. Without that, "what sold this week and why" is unanswerable.
This module is the missing ledger: one :class:`Sale` per product line
sold, recorded by the owner (or by a checkout webhook) and read back by
:mod:`nomorals.commerce.analytics`.

A sale is deliberately small and honest: it records what the owner
says sold. It never invents a sale from a payment — a payment with no
product link stays a payment, and the analytics say so plainly.

Stdlib only.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "Sale",
    "new_sale",
    "sales_in_period",
    "sales_for_product",
    "sales_for_customer",
]


@dataclass
class Sale:
    """One product line sold.

    ``post_id`` links the sale to the social post that drove it (the
    ``social_posts`` id, when the owner knows it); ``marketplace`` names
    the channel a marketplace sale came through (``jumia`` / ``jiji`` /
    ``konga`` / ``shopify`` / ``own_store``); ``order_ref`` ties the sale
    to a payment reference / invoice / shipment when one exists.
    """
    id: str
    product_id: str
    product_name: str = ""
    qty: int = 1
    amount_minor: int = 0
    currency: str = "NGN"
    channel: str = "online"
    customer: str = ""
    post_id: str = ""
    marketplace: str = ""
    order_ref: str = ""
    ts: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "product_id": self.product_id,
            "product_name": self.product_name, "qty": int(self.qty),
            "amount_minor": int(self.amount_minor),
            "currency": self.currency, "channel": self.channel,
            "customer": self.customer, "post_id": self.post_id,
            "marketplace": self.marketplace, "order_ref": self.order_ref,
            "ts": float(self.ts),
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> Sale:
        return cls(
            id=str(row.get("id") or ""),
            product_id=str(row.get("product_id") or ""),
            product_name=str(row.get("product_name") or ""),
            qty=int(row.get("qty") or 0),
            amount_minor=int(row.get("amount_minor") or 0),
            currency=str(row.get("currency") or "NGN"),
            channel=str(row.get("channel") or "online"),
            customer=str(row.get("customer") or ""),
            post_id=str(row.get("post_id") or ""),
            marketplace=str(row.get("marketplace") or ""),
            order_ref=str(row.get("order_ref") or ""),
            ts=float(row.get("ts") or 0.0),
        )


def new_sale(product_id: str, *, qty: int = 1, amount_minor: int = 0,
             product_name: str = "", currency: str = "NGN",
             channel: str = "online", customer: str = "",
             post_id: str = "", marketplace: str = "",
             order_ref: str = "", ts: float | None = None) -> Sale:
    """Build + validate one sale. Raises ValueError on bad input."""
    pid = str(product_id or "").strip()
    if not pid:
        raise ValueError("sale needs a product_id")
    if int(qty) <= 0:
        raise ValueError("sale qty must be positive")
    if int(amount_minor) < 0:
        raise ValueError("sale amount_minor must be non-negative")
    return Sale(
        id=f"sale-{uuid.uuid4().hex[:12]}",
        product_id=pid,
        product_name=str(product_name or ""),
        qty=int(qty),
        amount_minor=int(amount_minor),
        currency=(currency or "NGN").upper(),
        channel=(channel or "online").strip().lower(),
        customer=str(customer or "").strip(),
        post_id=str(post_id or "").strip(),
        marketplace=str(marketplace or "").strip().lower(),
        order_ref=str(order_ref or "").strip(),
        ts=float(ts if ts is not None else time.time()),
    )


def sales_in_period(sales: list[Any], *, since: float = 0.0,
                    until: float = float("inf")) -> list[Sale]:
    """Sales whose ``ts`` falls in ``[since, until)``. Accepts dicts or Sales."""
    out: list[Sale] = []
    for row in sales or []:
        sale = row if isinstance(row, Sale) else Sale.from_dict(row)
        if since <= sale.ts < until:
            out.append(sale)
    return sorted(out, key=lambda s: s.ts)


def sales_for_product(sales: list[Any], product_id: str) -> list[Sale]:
    """All sales of one product, oldest first."""
    pid = str(product_id or "")
    return [s for s in sales_in_period(sales)
            if str(s.product_id) == pid]


def sales_for_customer(sales: list[Any], customer: str) -> list[Sale]:
    """All sales to one customer (case-insensitive match), oldest first."""
    name = (customer or "").strip().lower()
    if not name:
        return []
    return [s for s in sales_in_period(sales)
            if str(s.customer or "").strip().lower() == name]
