"""Repeat-customer care: loyalty without spam.

There was no repeat-buyer concept anywhere in the commerce package —
no loyalty, no VIP, no returning-customer record. This module builds
one from the sales + payment records that already exist:

* **Identify** repeat buyers (2+ purchases) with full history.
* **Care actions** — thank-you notes for a returning buyer, restock
  alerts for something *they* bought that is back in stock, win-back
  notes for lapsed buyers. Every action is a **draft**: Devon never
  messages a customer directly; the owner approves (or the draft
  queue sends) it.
* **Caps, safe by default** — customer messaging is the one place an
  "unlimited" default would be harmful (spam burns the shop's
  reputation and gets numbers blocked). Defaults are deliberately
  small — 2 care messages per customer per 30 days, 30 days minimum
  between win-backs — and the owner raises them with
  ``NM_COMMERCE_LOYALTY_*`` knobs in :mod:`nomorals.commerce.limits`.
  Every sent care message is logged so the caps are enforced on
  recorded sends, not on good intentions.

Stdlib only.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from . import limits

__all__ = [
    "CareDraft",
    "LoyaltyConfig",
    "buyer_history",
    "repeat_buyers",
    "lapsed_buyers",
    "thank_you_draft",
    "restock_alert_draft",
    "win_back_draft",
    "LoyaltyCare",
]


@dataclass
class CareDraft:
    """A customer-care message, drafted — never sent by this module."""
    kind: str  # thank_you | restock | win_back
    customer: str
    text: str
    product_id: str = ""
    product_name: str = ""
    reason: str = ""


@dataclass
class LoyaltyConfig:
    """Owner-configurable care policy (env-overridable via limits)."""
    min_orders_repeat: int = 2
    lapsed_days: int = 60
    thank_you_window_days: int = 7
    max_messages_per_customer_30d: int = 2
    win_back_min_gap_days: int = 30
    restock_min_gap_days: int = 14

    @classmethod
    def from_env(cls) -> LoyaltyConfig:
        return cls(
            lapsed_days=limits.loyalty_lapsed_days(),
            thank_you_window_days=limits.loyalty_thank_you_window_days(),
            max_messages_per_customer_30d=(
                limits.loyalty_max_messages_per_customer_30d()),
            win_back_min_gap_days=limits.loyalty_win_back_min_gap_days(),
            restock_min_gap_days=limits.loyalty_restock_min_gap_days(),
        )


def _purchases(sales: Any, payments: Any) -> dict[str, list[dict[str, Any]]]:
    """All purchases grouped by normalised customer name.

    Sales carry product detail; payments carry money without a product.
    Both count as a purchase (a payment with no linked sale is one
    purchase of 'unknown product'), so a buyer who only ever paid —
    never had a sale row — still shows up.
    """
    by_customer: dict[str, list[dict[str, Any]]] = {}
    for row in sales or []:
        data = row.to_dict() if hasattr(row, "to_dict") else dict(row)
        name = str(data.get("customer") or "").strip()
        if not name:
            continue
        by_customer.setdefault(name.lower(), []).append({
            "customer": name,
            "product_id": str(data.get("product_id") or ""),
            "product_name": str(data.get("product_name") or ""),
            "qty": int(data.get("qty") or 0),
            "amount_minor": int(data.get("amount_minor") or 0),
            "channel": str(data.get("channel") or ""),
            "ts": float(data.get("ts") or 0),
            "order_ref": str(data.get("order_ref") or ""),
            "kind": "sale",
        })
    for row in payments or []:
        data = row.to_dict() if hasattr(row, "to_dict") else dict(row)
        if str(data.get("status") or "") not in ("succeeded", ""):
            continue
        name = str(data.get("customer") or "").strip()
        if not name:
            continue
        # A payment already covered by a sale row (same reference) is
        # not a second purchase: skip when an order_ref matches.
        ref = str(data.get("reference") or "")
        existing_refs = {str(p.get("order_ref") or "")
                         for p in by_customer.get(name.lower(), [])}
        if ref and ref in existing_refs:
            continue
        by_customer.setdefault(name.lower(), []).append({
            "customer": name,
            "product_id": "",
            "product_name": "",
            "qty": 0,
            "amount_minor": int(data.get("amount_minor") or 0),
            "channel": str(data.get("channel") or ""),
            "ts": float(data.get("created_at") or 0),
            "kind": "payment",
        })
    return by_customer


def buyer_history(sales: Any, payments: Any,
                  customer: str) -> dict[str, Any] | None:
    """One customer's full purchase history, or None if unknown."""
    name = (customer or "").strip().lower()
    if not name:
        return None
    purchases = sorted(_purchases(sales, payments).get(name, []),
                       key=lambda p: p["ts"])
    if not purchases:
        return None
    products: dict[str, int] = {}
    for p in purchases:
        if p["product_id"]:
            products[p["product_name"] or p["product_id"]] = \
                products.get(p["product_name"] or p["product_id"], 0) \
                + max(1, p["qty"])
    return {
        "customer": purchases[-1]["customer"],
        "orders": len(purchases),
        "total_spent_minor": sum(p["amount_minor"] for p in purchases),
        "first_purchase_ts": purchases[0]["ts"],
        "last_purchase_ts": purchases[-1]["ts"],
        "products": dict(sorted(products.items(), key=lambda kv: -kv[1])),
        "purchases": purchases,
    }


def repeat_buyers(sales: Any, payments: Any, *,
                  min_orders: int = 2) -> list[dict[str, Any]]:
    """Every customer with >= ``min_orders`` purchases, most loyal first."""
    out = []
    for name in _purchases(sales, payments):
        history = buyer_history(sales, payments, name)
        if history is not None and history["orders"] >= max(2, int(min_orders)):
            out.append(history)
    out.sort(key=lambda h: (-h["orders"], -h["total_spent_minor"]))
    return out


def lapsed_buyers(sales: Any, payments: Any, *,
                  lapsed_days: int = 60,
                  now: float | None = None) -> list[dict[str, Any]]:
    """Repeat buyers whose last purchase is older than ``lapsed_days``."""
    now = float(now if now is not None else time.time())
    cutoff = now - float(lapsed_days) * 86400
    return [h for h in repeat_buyers(sales, payments)
            if h["last_purchase_ts"] < cutoff]


def thank_you_draft(customer: str, last_product: str = "") -> CareDraft:
    product = f" — the {last_product}" if last_product else ""
    return CareDraft(
        kind="thank_you",
        customer=customer,
        product_name=last_product,
        text=(f"Hi {customer}! Thank you for shopping with us again"
              f"{product} — it means a lot. "
              "Let us know if you need anything else. 💛"),
        reason="returning buyer — thank them while the purchase is fresh",
    )


def restock_alert_draft(customer: str, product_name: str) -> CareDraft:
    return CareDraft(
        kind="restock",
        customer=customer,
        product_name=product_name,
        text=(f"Hi {customer}! Good news — {product_name} is back in "
              "stock. You bought it before, so we thought you'd want "
              "to know first. Let us know if you'd like one set aside. 💛"),
        reason=f"{product_name} is back in stock and they bought it before",
    )


def win_back_draft(customer: str, last_product: str = "",
                   days_lapsed: int = 0) -> CareDraft:
    product = f" — last time it was the {last_product}" if last_product else ""
    when = (f" It's been {days_lapsed} days since your last order"
            if days_lapsed > 0 else "")
    return CareDraft(
        kind="win_back",
        customer=customer,
        product_name=last_product,
        text=(f"Hi {customer}! We've missed you{when}{product}. "
              "New arrivals are in — reply if you'd like a look. 💛"),
        reason=f"repeat buyer lapsed {days_lapsed} days",
    )


class LoyaltyCare:
    """Cap-enforced care-action planner over a care log.

    ``care_log`` rows are dicts ``{id, customer, kind, ts, product_id}``
    (persisted by :class:`CommerceStore` as ``care_log``). The planner
    only ever *proposes* drafts; ``record_sent`` is called by the
    owner-approved send path, and the caps count recorded sends.
    """

    def __init__(self, care_log: list[dict[str, Any]] | None = None,
                 config: LoyaltyConfig | None = None) -> None:
        self.care_log = [dict(r) for r in (care_log or [])]
        self.config = config or LoyaltyConfig.from_env()

    # ── caps ───────────────────────────────────────────────────────

    def _sent_to(self, customer: str, *, since: float = 0.0,
                 kind: str = "") -> list[dict[str, Any]]:
        name = (customer or "").strip().lower()
        return [r for r in self.care_log
                if str(r.get("customer") or "").strip().lower() == name
                and float(r.get("ts") or 0) >= since
                and (not kind or str(r.get("kind")) == kind)]

    def can_send(self, customer: str, kind: str, *,
                 now: float | None = None) -> tuple[bool, str]:
        """Cap check for one more care message to ``customer``.

        Returns ``(allowed, reason)``. The monthly cap counts every
        kind together; win-back and restock also have their own minimum
        gaps. A cap of 0 (``NM_COMMERCE_LOYALTY_MAX_MSGS_30D=0``) means
        unlimited — the owner opted into that explicitly.
        """
        now = float(now if now is not None else time.time())
        cfg = self.config
        cap = cfg.max_messages_per_customer_30d
        if cap is None or int(cap) <= 0:
            return True, "no cap (owner set unlimited)"
        recent = self._sent_to(customer, since=now - 30 * 86400)
        if len(recent) >= int(cap):
            return False, (
                f"cap reached: {len(recent)} care message(s) to "
                f"{customer} in the last 30 days "
                f"(max {cap}; raise NM_COMMERCE_LOYALTY_MAX_MSGS_30D)")
        gap_days = {"win_back": cfg.win_back_min_gap_days,
                    "restock": cfg.restock_min_gap_days}.get(kind, 0)
        if gap_days:
            same = self._sent_to(customer, kind=kind)
            if same:
                last = max(float(r.get("ts") or 0) for r in same)
                if now - last < gap_days * 86400:
                    return False, (
                        f"last {kind} to {customer} was "
                        f"{(now - last) / 86400:.0f} day(s) ago "
                        f"(min gap {gap_days}d)")
        return True, "within caps"

    def record_sent(self, draft: CareDraft, *,
                    now: float | None = None) -> dict[str, Any]:
        """Log a sent care message (owner-approved send only)."""
        import uuid as _uuid

        row = {
            "id": f"care-{_uuid.uuid4().hex[:12]}",
            "customer": draft.customer,
            "kind": draft.kind,
            "product_id": draft.product_id,
            "ts": float(now if now is not None else time.time()),
        }
        self.care_log.append(row)
        return dict(row)

    # ── planning ───────────────────────────────────────────────────

    def due_care(self, sales: Any, payments: Any, *,
                 catalog: Any = None, now: float | None = None,
                 restocked: set[str] | None = None,
                 store_name: str = "") -> list[CareDraft]:
        """Drafts due right now, cap-filtered.

        * thank-you: a repeat buyer's latest purchase within the
          thank-you window, not thanked yet for it;
        * restock: a product a repeat buyer bought is genuinely back
          in stock — ``restocked`` (product ids the counted-stock
          ledger saw go 0 → positive) is the only trigger, so nobody
          is ever told a thing is "back" that never went away;
        * win-back: a repeat buyer lapsed past ``lapsed_days``.
        A buyer gets at most one draft per run (win-back wins over
        thank-you, thank-you over restock) so nobody is ever double-
        messaged in one pass.
        """
        now = float(now if now is not None else time.time())
        cfg = self.config
        drafts: list[CareDraft] = []
        seen: set[str] = set()
        buyers = repeat_buyers(sales, payments)
        restocked_ids = {str(x) for x in (restocked or set())}
        for history in buyers:
            name = history["customer"]
            key = name.lower()
            if key in seen:
                continue
            last_product = next(iter(history["products"]), "")
            last_product_id = ""
            for p in reversed(history["purchases"]):
                if p["product_id"]:
                    last_product_id = p["product_id"]
                    break
            days_since = (now - history["last_purchase_ts"]) / 86400
            candidate: CareDraft | None = None
            if days_since >= cfg.lapsed_days:
                candidate = win_back_draft(
                    name, last_product, days_lapsed=int(days_since))
                candidate.product_id = last_product_id
            elif days_since <= cfg.thank_you_window_days:
                candidate = thank_you_draft(name, last_product)
                candidate.product_id = last_product_id
            else:
                for p in history["purchases"]:
                    pid = p["product_id"]
                    if pid and pid in restocked_ids:
                        candidate = restock_alert_draft(
                            name, p["product_name"] or pid)
                        candidate.product_id = pid
                        break
            if candidate is None:
                continue
            allowed, _reason = self.can_send(name, candidate.kind, now=now)
            if not allowed:
                continue
            drafts.append(candidate)
            seen.add(key)
        return drafts
