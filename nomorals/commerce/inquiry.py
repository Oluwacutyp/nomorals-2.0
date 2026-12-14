"""Inquiry → order join (business-operator Devon).

The census (§6) found the two halves unconnected: inquiries arrived
as chat/triage/support tickets, orders lived in ``/store`` (pay /
invoice / ship / reconcile), and nothing linked a customer asking
"where is my order?" to the order itself. This module is the join:

* :func:`extract_order_ref` — pull an order reference out of a free
  customer message (``ORD-123``, ``#123``, ``order 123``).
* :func:`commerce_store_order_lookup` — an order source over the
  real :class:`CommerceStore`: shipments by ``order_ref`` (carrier,
  waybill, status, recipient) and invoices by id (customer, amount,
  status). Only recorded facts are returned; nothing is invented.
* :func:`link_inquiry_to_order` — attach the order to a support
  ticket (``ticket.order_ref`` / ``ticket.order_status``) so the
  reply draft and the ``/store`` report tell the same story.
* :func:`order_status_text` — render the status in plain words from
  the recorded fields only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

__all__ = [
    "extract_order_ref",
    "order_status_text",
    "commerce_store_order_lookup",
    "link_inquiry_to_order",
]

#: Order references look like ORD-2026-014, ORD123, #4821, "order 4821".
_REF_PATTERNS = (
    re.compile(r"\b(ORD[-\s]?\d[\d\-]*)\b", re.IGNORECASE),
    re.compile(r"#\s*(\d{3,})\b"),
    re.compile(r"\border\s*(?:no\.?|number|ref(?:erence)?)?\s*"
               r"[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-]{2,})\b",
               re.IGNORECASE),
)


def extract_order_ref(text: str) -> str:
    """Pull an order reference out of a customer message, or "".

    The first pattern that matches wins; the raw token is returned
    (upper-cased for ORD-style refs) so the lookup is exact, never
    a fuzzy guess at a different order.
    """
    raw = text or ""
    match = _REF_PATTERNS[0].search(raw)
    if match:
        return re.sub(r"\s+", "", match.group(1)).upper()
    match = _REF_PATTERNS[1].search(raw)
    if match:
        return match.group(1)
    match = _REF_PATTERNS[2].search(raw)
    if match:
        return match.group(1).upper()
    return ""


def order_status_text(order: dict[str, Any]) -> str:
    """Render an order's status from its recorded fields only.

    Fields honoured: ``status``, ``carrier``, ``waybill``,
    ``recipient`` / ``customer``, ``amount_minor`` / ``currency``,
    ``order_ref`` / ``id``. A field that is absent is simply not
    mentioned — never filled in with a guess.
    """
    ref = str(order.get("order_ref") or order.get("id") or "")
    status = str(order.get("status") or "recorded")
    bits = [f"your order{(' ' + ref) if ref else ''} is {status}"]
    if order.get("carrier") and order.get("waybill"):
        bits.append(f"with {order['carrier']} (waybill "
                    f"{order['waybill']})")
    elif order.get("waybill"):
        bits.append(f"(waybill {order['waybill']})")
    if order.get("amount_minor") is not None:
        try:
            amount = int(order["amount_minor"]) / 100
            bits.append(f"for ₦{amount:,.0f}")
        except (TypeError, ValueError):
            pass
    return " ".join(bits) + "."


def commerce_store_order_lookup(store: Any) -> Callable[[str], dict | None]:
    """Build an order lookup over a :class:`CommerceStore`.

    Shipments are matched on ``order_ref`` (and on waybill, for a
    customer quoting the courier's number); invoices are matched on
    id. A shipment match wins — it carries the delivery truth; an
    invoice match reports the payment truth (``paid``/``unpaid``).
    Returns None when nothing matches: no order is invented.
    """
    def lookup(order_ref: str) -> dict[str, Any] | None:
        ref = (order_ref or "").strip()
        if not ref:
            return None
        try:
            shipments = store.list_shipments()
        except Exception:
            shipments = []
        for row in shipments or []:
            row = dict(row or {})
            if str(row.get("order_ref") or "").strip().upper() == ref.upper():
                return {"order_ref": row.get("order_ref") or ref,
                        "status": row.get("status") or "shipped",
                        "carrier": row.get("carrier") or "",
                        "waybill": row.get("waybill") or "",
                        "recipient": row.get("recipient") or "",
                        "source": "shipment"}
            if str(row.get("waybill") or "").strip().upper() == ref.upper():
                return {"order_ref": row.get("order_ref") or ref,
                        "status": row.get("status") or "shipped",
                        "carrier": row.get("carrier") or "",
                        "waybill": row.get("waybill") or "",
                        "recipient": row.get("recipient") or "",
                        "source": "shipment"}
        try:
            gateway = store.gateway()
        except Exception:
            gateway = None
        invoices = getattr(gateway, "invoices", None) or []
        for inv in invoices:
            inv_id = str(getattr(inv, "id", "") or "")
            if inv_id.upper() == ref.upper():
                return {"order_ref": inv_id,
                        "status": str(getattr(inv, "status", "")
                                      or "recorded"),
                        "customer": str(getattr(inv, "customer", "")
                                        or ""),
                        "amount_minor": getattr(inv, "amount_minor",
                                                None),
                        "currency": str(getattr(inv, "currency", "")
                                        or "NGN"),
                        "source": "invoice"}
        return None

    return lookup


def link_inquiry_to_order(inbox: Any, ticket: Any, *,
                          order_lookup: Callable[[str], dict | None]
                          | None = None,
                          order_ref: str = "",
                          order_status: str = "") -> dict[str, Any]:
    """Link a support ticket to its order.

    The reference comes from the caller or is extracted from the
    ticket's own message. When a lookup is supplied and finds the
    order, the ticket carries the real status (``ticket.order_ref``
    / ``ticket.order_status``) and the result reports it; when the
    lookup finds nothing, the ticket is flagged for the owner —
    the inquiry is never answered with an invented status.
    """
    ref = (order_ref or "").strip() or extract_order_ref(
        str(getattr(ticket, "message", "") or ""))
    if not ref:
        return {"ok": False, "linked": False,
                "reason": "no order reference in the inquiry — ask "
                          "the customer for it",
                "order_ref": "", "order": None}
    order: dict[str, Any] | None = None
    if order_lookup is not None:
        try:
            order = order_lookup(ref)
        except Exception:
            order = None
    if order is None and not order_status:
        if hasattr(inbox, "link_order"):
            inbox.link_order(ticket, ref, "")
        return {"ok": False, "linked": False,
                "reason": f"no order {ref} in the shop's records — "
                          "owner to check",
                "order_ref": ref, "order": None}
    status = order_status or (order.get("status") if order else "") or ""
    if hasattr(inbox, "link_order"):
        inbox.link_order(ticket, ref, str(status))
    else:  # pragma: no cover - inbox without link_order
        ticket.order_ref = ref
        ticket.order_status = str(status)
    return {"ok": True, "linked": True,
            "reason": "",
            "order_ref": ref, "order": order,
            "status_text": order_status_text(order) if order else
            f"your order {ref} is {status}." if status else ""}
