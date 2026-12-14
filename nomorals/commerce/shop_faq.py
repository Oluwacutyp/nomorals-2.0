"""Shop FAQ + inquiry-to-order join (business-operator Devon).

The census (§2/§6) found support templates generic (none shop /
price / size / stock specific), no product FAQ, and the inquiry half
and the order half unconnected: order status existed only as a ticket
template + ``/store report``. This module joins them:

* :func:`answer_faq` — answers product / size / price / delivery /
  return questions from REAL shop data (the profile's product facts
  and FAQs, plus a :class:`Catalog` when one is supplied). When the
  facts do not cover the question it says so and escalates — it
  never answers from a generic template.
* :func:`answer_inquiry` — one entry point for a customer inquiry:
  FAQ answer first, then order-status lookup when the message
  carries an order reference, then escalation.
"""

from __future__ import annotations

from typing import Any

from .inquiry import extract_order_ref, order_status_text
from .shop_profile import ShopProfile

__all__ = [
    "answer_faq",
    "answer_inquiry",
]

_PRICE_WORDS = ("price", "how much", "cost", "amount", "naira", "₦")
_SIZE_WORDS = ("size", "sizes", "fit", "measurement")
_STOCK_WORDS = ("in stock", "stock", "available", "sold out",
                "do you have")
_DELIVERY_WORDS = ("deliver", "delivery", "shipping", "ship to",
                   "how long", "when will")
_RETURN_WORDS = ("return", "exchange", "refund", "send it back")


def _has(text: str, words: tuple[str, ...]) -> bool:
    low = (text or "").lower()
    return any(w in low for w in words)


def answer_faq(question: str, *, profile: ShopProfile | None = None,
               catalog: Any = None, order_lookup: Any = None,
               customer_name: str = "") -> dict[str, Any]:
    """Answer a shop question from real shop data.

    Returns ``{"answer", "source", "escalate", "intent"}``.
    ``answer`` is None when the shop's facts do not cover it — the
    caller escalates instead of inventing an answer. ``source`` names
    the fact the answer came from (product id, FAQ question, or
    policy field) so the owner can audit every claim.
    """
    profile = profile or ShopProfile()
    name = (customer_name or "").strip().split()[0] \
        if (customer_name or "").strip() else "there"
    text = (question or "").strip()
    if not text:
        return {"answer": None, "source": "", "escalate": True,
                "intent": "general",
                "reason": "empty question"}

    # 1. Order status — a reference in the message beats the FAQ.
    ref = extract_order_ref(text)
    if ref and order_lookup is not None:
        order = order_lookup(ref)
        if order:
            return {"answer": order_status_text(order),
                    "source": f"order {ref}", "escalate": False,
                    "intent": "order_status"}
        return {"answer": None, "source": "", "escalate": True,
                "intent": "order_status",
                "reason": f"no order {ref} in the shop's records"}

    # 2. The owner's own FAQs.
    faq = profile.find_faq(text)
    if faq is not None:
        return {"answer": f"Hi {name}, {faq['answer']}",
                "source": f"FAQ: {faq['question']}",
                "escalate": False, "intent": "faq"}

    # 3. Product facts (profile first, then the catalog).
    if _has(text, _PRICE_WORDS + _SIZE_WORDS + _STOCK_WORDS):
        product = profile.find_product(text)
        source = "shop profile"
        if product is None and catalog is not None:
            from ..social.customer_reply import _catalog_find

            product = _catalog_find(catalog, text)
            source = "catalog"
        if product is not None:
            if _has(text, _PRICE_WORDS):
                return {
                    "answer": (f"Hi {name}, the {product['name']} is "
                               f"{profile.price_text(product)}."
                               + (f" {product['description']}"
                                  if product.get("description") else "")),
                    "source": f"product {product['id']} ({source})",
                    "escalate": False, "intent": "price"}
            if _has(text, _SIZE_WORDS):
                sizes = product.get("sizes") or []
                if sizes:
                    return {
                        "answer": (f"Hi {name}, the {product['name']} "
                                   f"comes in sizes "
                                   f"{', '.join(str(s) for s in sizes)}."),
                        "source": f"product {product['id']} ({source})",
                        "escalate": False, "intent": "size"}
                return {"answer": None, "source": "", "escalate": True,
                        "intent": "size",
                        "reason": f"no sizes on file for "
                                  f"{product['name']}"}
            stock = int(product.get("stock") or 0)
            return {
                "answer": (f"Hi {name}, the {product['name']} is "
                           + (f"in stock ({stock} available)."
                              if stock > 0 else "out of stock right now.")),
                "source": f"product {product['id']} ({source})",
                "escalate": False, "intent": "stock"}
        return {"answer": None, "source": "", "escalate": True,
                "intent": "price" if _has(text, _PRICE_WORDS) else
                          "size" if _has(text, _SIZE_WORDS) else "stock",
                "reason": "no matching product in the shop's facts"}

    # 4. Policies — the profile's own words, quoted, not paraphrased
    # into a promise.
    if _has(text, _DELIVERY_WORDS):
        return {"answer": f"Hi {name}, {profile.delivery_policy}",
                "source": "delivery_policy", "escalate": False,
                "intent": "delivery_info"}
    if _has(text, _RETURN_WORDS):
        return {"answer": f"Hi {name}, {profile.return_policy}",
                "source": "return_policy", "escalate": False,
                "intent": "return"}

    return {"answer": None, "source": "", "escalate": True,
            "intent": "general",
            "reason": "not covered by the shop's FAQs, products or "
                      "policies"}


def answer_inquiry(message: str, *, profile: ShopProfile | None = None,
                   catalog: Any = None, order_lookup: Any = None,
                   customer_name: str = "") -> dict[str, Any]:
    """One entry point for a customer inquiry: FAQ answer, then
    order-status lookup, then escalation. The spine reply layer
    (:mod:`nomorals.social.customer_reply`) owns tone and boundary
    handling for pushes; this owns *facts*."""
    from ..social.customer_reply import draft_customer_reply

    profile = profile or ShopProfile()
    faq_result = answer_faq(
        message, profile=profile, catalog=catalog,
        order_lookup=order_lookup, customer_name=customer_name)
    if faq_result.get("answer"):
        return {**faq_result, "via": "faq"}
    verdict = draft_customer_reply(
        message, profile=profile, customer_name=customer_name,
        order_lookup=order_lookup)
    return {"answer": verdict.text, "source": "spine",
            "escalate": verdict.escalate, "intent": verdict.intent,
            "escalation_reason": verdict.escalation_reason,
            "via": "spine"}
