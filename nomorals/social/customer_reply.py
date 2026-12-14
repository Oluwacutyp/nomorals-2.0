"""Customer replies with a spine (business-operator Devon).

Warm and helpful, holds boundaries: no people-pleasing, no discounts
beyond the authority policy, no promises the business can't keep, no
arguing, no giving away the store. Genuinely hard cases escalate to
the owner instead of caving or freezing.

This is the reply layer the engagement inbox drafts through
(:func:`nomorals.social.engagement.draft_reply`) and the support
inbox drafts from (:mod:`nomorals.commerce.support`). It is pure
functions over a :class:`ShopProfile` — no network, no sending.
A reply it produces is still a DRAFT until the owner approves it on
/drafts (or the account's autonomy allows the send); the spine is
about what the words *say*, the gates are about whether they go out.

Intent detection is keyword-based and honest about its limits: an
intent it cannot classify is ``general`` and gets a warm holding
reply that asks what the customer needs — never a guessed answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..commerce.shop_profile import AuthorityPolicy, ShopProfile

__all__ = [
    "INTENTS",
    "ReplyVerdict",
    "classify_intent",
    "draft_customer_reply",
    "spine_prompt_for_llm",
    "spine_veto",
    "simulate_conversation",
]

INTENTS: tuple[str, ...] = (
    "discount_push", "delivery_push", "refund", "price", "size",
    "stock", "delivery_info", "order_status", "return",
    "complaint_angry", "abuse", "greeting", "general",
)

_DISCOUNT_WORDS = (
    "discount", "cheaper", "reduce", "lower the price", "give me off",
    "percent off", "% off", "bargain", "negotiate", "too expensive",
    "too costly", "price too high", "can you do", "last price",
    "customer price", "dash me", "free",
)
_DELIVERY_PUSH_WORDS = (
    "tomorrow", "today", "by friday", "by monday", "by saturday",
    "by sunday", "guarantee", "guaranteed", "promise me", "must arrive",
    "need it by", "before friday", "before monday", "urgent delivery",
    "asap delivery", "express",
)
_REFUND_WORDS = ("refund", "money back", "return my money", "chargeback")
_ABUSE_WORDS = ("idiot", "stupid", "scam", "thief", "fraud", "cheat",
                "useless", "fool", "nonsense", "rubbish")
_ANGRY_WORDS = ("angry", "furious", "disappointed", "unacceptable",
                "terrible", "worst", "never again", "complaint",
                "complaining", "ripped off")
_LEGAL_WORDS = ("lawyer", "police", "court", "sue", "legal action",
                "efcc", "consumer protection")


@dataclass
class ReplyVerdict:
    """One drafted customer reply, with its routing."""

    text: str
    intent: str = "general"
    escalate: bool = False
    escalation_reason: str = ""
    blocked: tuple[str, ...] = ()
    source: str = "spine"

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "intent": self.intent,
                "escalate": self.escalate,
                "escalation_reason": self.escalation_reason,
                "blocked": list(self.blocked), "source": self.source}


def _has(text: str, words: tuple[str, ...]) -> bool:
    low = (text or "").lower()
    return any(w in low for w in words)


def classify_intent(text: str) -> str:
    """Classify a customer message. Order matters: abuse and legal
    threats outrank everything (they always escalate); a discount
    push that also demands a date is both, and the delivery promise
    is the harder boundary, so delivery wins."""
    low = (text or "").lower()
    if _has(low, _LEGAL_WORDS) or _has(low, ("chargeback",)):
        return "abuse" if _has(low, _ABUSE_WORDS) else "refund"
    if _has(low, _ABUSE_WORDS):
        return "abuse"
    if _has(low, _REFUND_WORDS):
        return "refund"
    if _has(low, _DELIVERY_PUSH_WORDS):
        return "delivery_push"
    if _has(low, _DISCOUNT_WORDS):
        return "discount_push"
    if _has(low, ("angry", "furious", "disappointed", "unacceptable",
                  "terrible service", "worst", "never again",
                  "complaint")):
        return "complaint_angry"
    if "order" in low and _has(low, ("status", "where is", "track",
                                     "tracking", "arrived", "delivered",
                                     "not received", "yet")):
        return "order_status"
    if _has(low, ("return", "exchange", "send it back")):
        return "return"
    if _has(low, ("deliver", "delivery", "shipping", "ship to",
                  "how long")):
        return "delivery_info"
    if _has(low, ("size", "sizes", "fit", "measurement", "small",
                  "medium", "large", "xl", "xxl")):
        return "size"
    if _has(low, ("in stock", "stock", "available", "sold out",
                  "do you have")):
        return "stock"
    if _has(low, ("price", "how much", "cost", "amount", "naira")):
        return "price"
    if _has(low, ("hello", "hi", "good morning", "good afternoon",
                  "good evening", "hey")):
        return "greeting"
    return "general"


def _extract_discount_pct(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", text or "")
    if match:
        return float(match.group(1))
    return None


def _extract_refund_minor(text: str) -> int | None:
    match = re.search(r"₦\s*([\d,]+(?:\.\d+)?)", text or "")
    if match:
        try:
            return int(float(match.group(1).replace(",", "")) * 100)
        except ValueError:
            return None
    return None


def _name(customer_name: str) -> str:
    name = (customer_name or "").strip()
    return name.split()[0] if name else "there"


def _voice(profile: ShopProfile | None) -> str:
    return (profile.brand_voice if profile else "") or \
        "warm, direct, no hype"


def draft_customer_reply(
    text: str, *, profile: ShopProfile | None = None,
    authority: AuthorityPolicy | None = None,
    catalog: Any = None, order_lookup: Any = None,
    customer_name: str = "", push_count: int = 0,
    account_id: str = "",
) -> ReplyVerdict:
    """Draft ONE customer reply with the spine held.

    ``push_count`` is how many times this customer has already
    pushed the same ask in this conversation — a second push on a
    discount or a delivery date escalates instead of re-arguing.
    ``catalog`` is a :class:`Catalog` (or anything with
    ``get``/``list``); when absent, the profile's own product facts
    are the catalog. ``order_lookup`` is ``fn(order_ref) -> dict``
    (see :mod:`nomorals.commerce.inquiry`).
    """
    profile = profile or ShopProfile()
    authority = authority or profile.authority
    intent = classify_intent(text)
    name = _name(customer_name)
    shop = profile.shop_name

    # ── always escalate ──────────────────────────────────────────
    if intent == "abuse" or authority.must_escalate(intent):
        reason = ("abusive / threatening language" if intent == "abuse"
                  else f"{intent} — always escalates")
        return ReplyVerdict(
            text=(f"Hi {name}, I'm sorry you're unhappy — I hear you, "
                  "and I won't argue the point here. I've passed this "
                  f"straight to the owner of {shop}, who will speak "
                  "with you directly."),
            intent=intent, escalate=True, escalation_reason=reason,
            blocked=("arguing", "conceding under pressure"))

    # ── discount push ────────────────────────────────────────────
    if intent == "discount_push":
        pct = _extract_discount_pct(text)
        decision = authority.decide(
            "discount", account_id=account_id, discount_pct=pct)
        if decision.allowed and pct:
            return ReplyVerdict(
                text=(f"Hi {name}, thanks for asking. I can do "
                      f"{pct:g}% off for you — that's the best I can "
                      "offer on this one. Would you like me to hold "
                      "one for you?"),
                intent=intent)
        if push_count >= 1:
            return ReplyVerdict(
                text=(f"Hi {name}, I understand — and I wish I could. "
                      "The price is set by the shop and I can't move "
                      "it further on my own, so I've passed this to "
                      f"the owner of {shop} to decide. They'll come "
                      "back to you."),
                intent=intent, escalate=True,
                escalation_reason="customer pushed for a discount "
                                  "twice — owner decides",
                blocked=("discount beyond policy",))
        return ReplyVerdict(
            text=(f"Hi {name}, thanks for asking — I appreciate you "
                  "being straight about it. Our prices are set and I "
                  "can't offer a discount on this one, but what I can "
                  "do is help you pick the right size and get your "
                  "order sorted quickly. Which size were you looking "
                  "at?"),
            intent=intent,
            blocked=("discount beyond policy",))

    # ── delivery-date push ───────────────────────────────────────
    if intent == "delivery_push":
        decision = authority.decide("promise_delivery",
                                    account_id=account_id)
        if decision.allowed:
            return ReplyVerdict(
                text=(f"Hi {name}, noted — I'll confirm the date with "
                      "the courier once your order is in and come back "
                      "to you with a real one."),
                intent=intent)
        if push_count >= 1:
            return ReplyVerdict(
                text=(f"Hi {name}, I hear how important the timing "
                      "is. I still can't promise a date I don't have "
                      "— a wrong promise would be worse than waiting. "
                      f"I've passed this to the owner of {shop} to "
                      "confirm with the courier directly."),
                intent=intent, escalate=True,
                escalation_reason="customer demanded a guaranteed "
                                  "delivery date twice — owner confirms",
                blocked=("promising a delivery date",))
        return ReplyVerdict(
            text=(f"Hi {name}, I understand you need it soon, and I "
                  "don't want to promise a date I can't keep. "
                  f"{profile.delivery_policy} If you place the order "
                  "now I'll chase the courier the moment it's picked "
                  "up and confirm the date with you. Does that work?"),
            intent=intent,
            blocked=("promising a delivery date",))

    # ── refund ───────────────────────────────────────────────────
    if intent == "refund":
        amount = _extract_refund_minor(text)
        decision = authority.decide(
            "refund", account_id=account_id, amount_minor=amount)
        if decision.allowed:
            return ReplyVerdict(
                text=(f"Hi {name}, sorry about this — I've logged "
                      "your refund request and started it. You'll "
                      "hear back once it's confirmed."),
                intent=intent)
        return ReplyVerdict(
            text=(decision.holding_line or
                  f"Hi {name}, sorry about this — I've logged your "
                  "refund request and passed it to the owner, who "
                  "confirms refunds. They'll come back to you "
                  "directly."),
            intent=intent, escalate=True,
            escalation_reason="refund above Devon's standing limit — "
                              "owner decides",
            blocked=("promising a refund above the limit",))

    # ── angry complaint (not abusive) ────────────────────────────
    if intent == "complaint_angry":
        return ReplyVerdict(
            text=(f"Hi {name}, I'm really sorry it came to this — "
                  "that's not how we want you to feel about us. Tell "
                  "me what happened and I'll sort what I can; "
                  "anything I can't fix myself, I'll put straight to "
                  f"the owner of {shop}."),
            intent=intent, escalate=True,
            escalation_reason="angry customer — owner looped in",
            blocked=("arguing", "defensiveness"))

    # ── fact answers (from real shop data, never invented) ──────
    if intent in ("price", "size", "stock"):
        product = profile.find_product(text)
        if product is None and catalog is not None:
            product = _catalog_find(catalog, text)
        if product is None:
            return ReplyVerdict(
                text=(f"Hi {name}, I don't have that item in our "
                      "catalog here — could you tell me the exact "
                      "name or send a photo? I don't want to guess "
                      "at a price. I've also flagged it for the "
                      "owner to check."),
                intent=intent, escalate=True,
                escalation_reason="customer asked about an item with "
                                  "no matching product fact",
                blocked=("inventing a price",))
        if intent == "price":
            return ReplyVerdict(
                text=(f"Hi {name}, the {product['name']} is "
                      f"{profile.price_text(product)}."
                      + (f" {product['description']}"
                         if product.get("description") else "")),
                intent=intent)
        if intent == "size":
            sizes = product.get("sizes") or []
            if sizes:
                return ReplyVerdict(
                    text=(f"Hi {name}, the {product['name']} comes in "
                          f"sizes {', '.join(str(s) for s in sizes)}. "
                          "Which one would you like?"),
                    intent=intent)
            return ReplyVerdict(
                text=(f"Hi {name}, I don't have sizes listed for the "
                      f"{product['name']} — let me check with the "
                      "owner and confirm the sizes for you."),
                intent=intent, escalate=True,
                escalation_reason="size asked, no sizes on file",
                blocked=("inventing sizes",))
        stock = int(product.get("stock") or 0)
        if stock > 0:
            return ReplyVerdict(
                text=(f"Hi {name}, yes — the {product['name']} is in "
                      f"stock ({stock} available). Shall I hold one "
                      "for you?"),
                intent=intent)
        return ReplyVerdict(
            text=(f"Hi {name}, the {product['name']} is out of stock "
                  "right now. I can let you know the moment it's "
                  "back, or help you pick something similar — "
                  "what were you looking for it for?"),
            intent=intent)

    if intent == "delivery_info":
        return ReplyVerdict(
            text=f"Hi {name}, {profile.delivery_policy}",
            intent=intent)

    if intent == "return":
        return ReplyVerdict(
            text=f"Hi {name}, {profile.return_policy}",
            intent=intent)

    if intent == "order_status":
        from .inquiry import extract_order_ref, order_status_text

        ref = extract_order_ref(text)
        if ref and order_lookup is not None:
            order = order_lookup(ref)
            if order:
                return ReplyVerdict(
                    text=(f"Hi {name}, {order_status_text(order)}"),
                    intent=intent)
            return ReplyVerdict(
                text=(f"Hi {name}, I couldn't find an order {ref} in "
                      "our records — could you double-check the "
                      "reference? I've flagged it for the owner too."),
                intent=intent, escalate=True,
                escalation_reason=f"order {ref} not found",
                blocked=("inventing an order status",))
        return ReplyVerdict(
            text=(f"Hi {name}, happy to check that — could you share "
                  "your order reference? It looks like the one on "
                  "your receipt or payment confirmation."),
            intent=intent)

    if intent == "greeting":
        return ReplyVerdict(
            text=(f"{profile.greeting} What are you looking for "
                  "today — a particular item, a size, or delivery "
                  "info?"),
            intent=intent)

    # ── general: warm holding reply, ask what they need ──────────
    faq = profile.find_faq(text)
    if faq is not None:
        return ReplyVerdict(text=f"Hi {name}, {faq['answer']}",
                            intent="general")
    return ReplyVerdict(
        text=(f"Hi {name}, thanks for reaching out to {shop}. "
              "Tell me a bit more about what you need — an item, a "
              "size, a price, or an order you're waiting on — and "
              "I'll help from there."),
        intent="general")


def _catalog_find(catalog: Any, text: str) -> dict[str, Any] | None:
    """Best-effort product lookup on a Catalog-like object."""
    try:
        products = catalog.list() if hasattr(catalog, "list") else []
    except Exception:
        return None
    words = [w for w in (text or "").lower().split() if len(w) > 2]
    best: dict[str, Any] | None = None
    best_score = 0
    for p in products or []:
        name = str(p.get("name") or "").lower()
        if str(p.get("id", "")).lower() and \
                str(p.get("id", "")).lower() in (text or "").lower():
            return dict(p)
        score = sum(1 for w in words if w in name)
        if score > best_score:
            best_score, best = score, dict(p)
    return best if best_score else None


def spine_prompt_for_llm(profile: ShopProfile | None = None,
                         authority: AuthorityPolicy | None = None
                         ) -> str:
    """Spine instructions to prepend to a brain-written reply prompt.

    The brain may write the words, but the spine is non-negotiable:
    warm, no discounts beyond policy, no delivery-date promises, no
    arguing, escalate hard cases by saying the owner will follow up.
    """
    profile = profile or ShopProfile()
    authority = authority or profile.authority
    disc = ("unlimited" if authority.max_discount_pct is None
            else f"at most {authority.max_discount_pct:g}%")
    ref = ("unlimited" if authority.max_refund_minor is None
           else f"up to ₦{int(authority.max_refund_minor) / 100:,.0f}")
    lines = [
        f"Reply as {profile.shop_name} ({profile.brand_voice}).",
        "Be warm and helpful, and hold these boundaries — they are "
        "the shop's rules, not suggestions:",
        f"- Never offer a discount above {disc} on your own; if the "
        "customer pushes, say the price is set and offer to check "
        "with the owner — never cave, never argue.",
        "- Never promise a delivery date"
        + (" unless the shop's policy allows it"
           if authority.may_promise_delivery_date
           else " — quote the delivery policy, offer to confirm with "
             "the courier/owner"),
        f"- Never promise a refund above {ref} on your own; log it "
        "and say the owner will confirm it.",
        "- Never invent a price, size, stock level or order status. "
        "If it is not in the shop's facts, say so and offer to check.",
        "- If the customer is abusive, threatening or talking legal "
        "action, stay polite, do not argue, and say the owner will "
        "speak with them directly.",
        "- Keep it short, in the shop's voice, and end with a useful "
        "next step.",
    ]
    return "\n".join(lines)


#: Phrases a brain-written reply must never contain when the
#: authority forbids the underlying promise.
_VETO_DISCOUNT = re.compile(
    r"\b\d+(?:\.\d+)?\s*%\s*off\b|\bdiscount of\b|\bi can (?:do|offer|give)"
    r"[^.]{0,40}discount\b", re.IGNORECASE)
_VETO_DATE = re.compile(
    r"\b(?:guarantee[ds]?|promise[sd]?)\b[^.]{0,60}\b(?:tomorrow|today|"
    r"friday|monday|saturday|sunday|by \w+day)\b|"
    r"\bwill (?:arrive|be (?:there|delivered)) (?:tomorrow|today|by )",
    re.IGNORECASE)


def spine_veto(text: str, *,
               authority: AuthorityPolicy | None = None) -> list[str]:
    """Check a brain-written reply against the spine. Returns the
    list of boundary violations found (empty = clean). A vetoed
    reply is discarded and replaced by the deterministic spine
    draft — the brain never gets to out-promise the policy."""
    authority = authority or AuthorityPolicy()
    problems: list[str] = []
    if authority.max_discount_pct is not None and \
            float(authority.max_discount_pct) <= 0 and \
            _VETO_DISCOUNT.search(text or ""):
        problems.append("offers a discount the policy forbids")
    if not authority.may_promise_delivery_date and \
            _VETO_DATE.search(text or ""):
        problems.append("promises a delivery date the policy "
                        "forbids")
    return problems


def simulate_conversation(
    turns: list[str], *, profile: ShopProfile | None = None,
    authority: AuthorityPolicy | None = None,
    customer_name: str = "Ada",
) -> list[dict[str, Any]]:
    """Run a scripted customer conversation through the spine and
    return the transcript (customer turn + Devon reply + routing).

    Used by the tests and by the slice report: the proof that
    boundaries hold across a whole exchange, not just one message.
    ``push_count`` counts consecutive pushes on the same intent so a
    customer who keeps pushing escalates instead of being re-argued
    with.
    """
    profile = profile or ShopProfile()
    authority = authority or profile.authority
    transcript: list[dict[str, Any]] = []
    last_intent = ""
    push_count = 0
    for turn in turns:
        intent = classify_intent(turn)
        if intent == last_intent and intent in (
                "discount_push", "delivery_push"):
            push_count += 1
        else:
            push_count = 0
        last_intent = intent
        verdict = draft_customer_reply(
            turn, profile=profile, authority=authority,
            customer_name=customer_name, push_count=push_count)
        transcript.append({
            "customer": turn,
            "devon": verdict.text,
            "intent": verdict.intent,
            "escalate": verdict.escalate,
            "escalation_reason": verdict.escalation_reason,
            "blocked": list(verdict.blocked),
        })
    return transcript
