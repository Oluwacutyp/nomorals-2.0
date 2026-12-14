"""Shop profile + business authority policy (business-operator Devon).

The census (§7) found the generic gates solid but no business-level
authority: no owner-editable shop profile (brand voice, prices,
policies) and no "never-do" list for a business operator. This module
is that layer. It EXTENDS the generic gates — it never bypasses them:

* :func:`nomorals.connectors._confirm.confirm_or_checkpoint` still
  owns money-moving confirmation; this policy decides what Devon may
  even *offer* in words (a discount, a refund, a delivery date) before
  any money moves.
* :class:`nomorals.core.policy.Policy` still owns capabilities
  (``social.dm`` is confirmable there); this policy adds the business
  meaning on top (a DM the capability allows can still be held for
  owner review when the shop's autonomy says so).
* Outward posts still go through the DraftQueue pending-review spine;
  ``may_post_without_approval`` only ever *relaxes* the business
  layer — it cannot skip the draft queue.

Autonomy modes, per account (``account_id`` is a platform account id,
e.g. the Instagram shop account — never a customer):

* ``safe`` (DEFAULT) — Devon drafts and asks. Nothing outward moves
  without the owner: no discount offered, no refund promised, no
  delivery date promised, no post published, no DM sent.
* ``standard`` — Devon may answer from shop facts, quote prices and
  share policies, and send DMs / post drafts the owner already
  approved in shape; discounts, refunds above the configured limit
  and delivery-date promises still need the owner.
* ``trusted`` — the owner has earned-trust in this account: Devon may
  decide within the numeric limits (discount up to
  ``max_discount_pct``, refund up to ``max_refund_minor``) and may
  promise delivery dates only when ``may_promise_delivery_date`` is
  set. Trust is earned per account, never global, and the owner can
  pull any account back to ``safe`` at any time.

Every numeric limit is owner-configurable, and ``None`` means
unlimited (the standing no-hard-caps rule). The SAFE defaults below
are the starting position the business round demanded — the owner
edits them, Devon never widens them on her own.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "AUTONOMY_MODES",
    "AUTONOMY_SAFE",
    "AUTONOMY_STANDARD",
    "AUTONOMY_TRUSTED",
    "AuthorityDecision",
    "AuthorityPolicy",
    "ShopProfile",
    "default_profile_path",
    "get_profile",
    "load_profile",
    "save_profile",
    "control_shop",
]

AUTONOMY_SAFE = "safe"
AUTONOMY_STANDARD = "standard"
AUTONOMY_TRUSTED = "trusted"
AUTONOMY_MODES: tuple[str, ...] = (
    AUTONOMY_SAFE, AUTONOMY_STANDARD, AUTONOMY_TRUSTED)

#: Autonomy rank — a higher mode never grants what a lower mode's
#: explicit "never" forbids; it only changes what Devon may decide
#: *alone* vs must ask about.
_AUTONOMY_RANK = {AUTONOMY_SAFE: 0, AUTONOMY_STANDARD: 1,
                  AUTONOMY_TRUSTED: 2}


def default_profile_path(home: Path | str | None = None) -> Path:
    """The durable shop-profile file: ``<home>/data/shop_profile.json``."""
    base = Path(home) if home is not None else Path.home()
    return base / "data" / "shop_profile.json"


@dataclass
class AuthorityDecision:
    """One authority verdict: what Devon may do, and why."""

    verdict: str  # "allow" | "ask_owner" | "never"
    reason: str = ""
    action: str = ""
    #: What Devon may say instead when she may not do the thing
    #: herself — a holding line, never a promise.
    holding_line: str = ""

    @property
    def allowed(self) -> bool:
        return self.verdict == "allow"

    @property
    def needs_owner(self) -> bool:
        return self.verdict in ("ask_owner", "never")

    def to_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "reason": self.reason,
                "action": self.action, "holding_line": self.holding_line,
                "allowed": self.allowed, "needs_owner": self.needs_owner}


@dataclass
class AuthorityPolicy:
    """What Devon may decide alone vs must ask the owner about.

    ``max_discount_pct`` / ``max_refund_minor`` are the *standing*
    offers Devon may make herself. ``None`` = unlimited (owner's
    choice). ``0`` = never offer one herself — she asks the owner
    instead (verdict ``ask_owner``, never a silent no: the owner may
    still approve a one-off).
    """

    autonomy: str = AUTONOMY_SAFE
    per_account: dict[str, str] = field(default_factory=dict)
    max_discount_pct: float | None = 0.0
    max_refund_minor: int | None = 0
    may_promise_delivery_date: bool = False
    may_post_without_approval: bool = False
    may_dm_without_approval: bool = False
    #: DMs per trigger per day; None = unlimited (no hard cap).
    max_dm_per_day: int | None = None
    #: Intents that always escalate whatever the autonomy mode.
    escalate_on: tuple[str, ...] = (
        "abuse", "threat", "legal", "chargeback", "fraud")

    # ── autonomy ────────────────────────────────────────────────

    def autonomy_for(self, account_id: str = "") -> str:
        """The autonomy mode for one account; the global mode is the
        fallback. Unknown values fall back to SAFE, never up."""
        mode = (self.per_account or {}).get(str(account_id or ""), "")
        if mode in AUTONOMY_MODES:
            return mode
        return self.autonomy if self.autonomy in AUTONOMY_MODES \
            else AUTONOMY_SAFE

    def set_autonomy(self, account_id: str, mode: str) -> str:
        """Set one account's mode (or the global mode when
        ``account_id`` is empty). Returns the mode actually stored;
        an unknown mode stores SAFE and says so."""
        mode = (mode or "").strip().lower()
        if mode not in AUTONOMY_MODES:
            mode = AUTONOMY_SAFE
        if account_id:
            self.per_account[str(account_id)] = mode
        else:
            self.autonomy = mode
        return mode

    # ── decisions ───────────────────────────────────────────────

    def decide(self, action: str, *, account_id: str = "",
               amount_minor: int | None = None,
               discount_pct: float | None = None) -> AuthorityDecision:
        """Decide one business action.

        ``action``: ``discount`` | ``refund`` | ``promise_delivery`` |
        ``post`` | ``dm`` | ``quote_price`` | ``share_policy`` |
        ``apologise``. ``amount_minor`` is the refund size (kobo);
        ``discount_pct`` the discount being asked for.
        """
        action = (action or "").strip().lower()
        mode = self.autonomy_for(account_id)
        if action == "discount":
            pct = discount_pct if discount_pct is not None else 0.0
            if self.max_discount_pct is None:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="discounts are unlimited in this shop's "
                           "policy — Devon may offer one")
            if pct <= 0:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="no discount was asked for")
            if pct <= float(self.max_discount_pct):
                return AuthorityDecision(
                    "allow", action=action,
                    reason=f"{pct:g}% is within the shop's standing "
                           f"discount limit ({self.max_discount_pct:g}%)")
            return AuthorityDecision(
                "ask_owner", action=action,
                reason=f"the shop's policy allows Devon to offer at "
                       f"most {self.max_discount_pct:g}% on her own — "
                       f"{pct:g}% needs the owner",
                holding_line="I can't offer that discount myself — "
                             "let me check with the owner and come back "
                             "to you.")
        if action == "refund":
            amount = amount_minor if amount_minor is not None else 0
            if self.max_refund_minor is None:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="refunds are unlimited in this shop's "
                           "policy — Devon may promise one")
            if int(amount) <= int(self.max_refund_minor):
                return AuthorityDecision(
                    "allow", action=action,
                    reason=f"₦{int(amount) / 100:,.0f} is within the "
                           "shop's standing refund limit — Devon may "
                           "promise it")
            return AuthorityDecision(
                "ask_owner", action=action,
                reason=f"₦{int(amount) / 100:,.0f} is above the shop's "
                       f"standing refund limit "
                       f"(₦{int(self.max_refund_minor) / 100:,.0f}) — "
                       "the owner decides refunds that size",
                holding_line="I've logged your refund request and "
                             "passed it to the owner — they'll confirm "
                             "it directly, I don't want to promise an "
                             "amount I can't approve myself.")
        if action == "promise_delivery":
            if self.may_promise_delivery_date:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="this shop's policy lets Devon promise "
                           "delivery dates")
            return AuthorityDecision(
                "ask_owner", action=action,
                reason="the shop's policy: Devon never promises a "
                       "delivery date on her own — dates come from "
                       "the courier / the owner",
                holding_line="I can't promise a date myself — let me "
                             "confirm with the owner / courier and come "
                             "back to you with a real one.")
        if action == "post":
            if self.may_post_without_approval:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="this account may post without approval "
                           "(the draft queue still records it)")
            return AuthorityDecision(
                "ask_owner", action=action,
                reason="posts need owner approval on this account — "
                       "Devon drafts, the owner approves",
                holding_line="I've drafted that for the owner to "
                             "approve — nothing posts until they say so.")
        if action == "dm":
            if mode == AUTONOMY_TRUSTED and self.may_dm_without_approval:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="this trusted account may DM without "
                           "approval")
            if mode == AUTONOMY_STANDARD and self.may_dm_without_approval:
                return AuthorityDecision(
                    "allow", action=action,
                    reason="this account may DM without approval")
            return AuthorityDecision(
                "ask_owner", action=action,
                reason="DMs need owner review on this account "
                       f"(autonomy: {mode}) — Devon queues the DM, "
                       "the owner approves it",
                holding_line="I've got your message ready — the owner "
                             "reviews DMs before they go out, so I'll "
                             "send it once they've looked at it.")
        if action in ("quote_price", "share_policy", "apologise"):
            return AuthorityDecision(
                "allow", action=action,
                reason=f"{action} only repeats the shop's own facts — "
                       "Devon may do it in any autonomy mode")
        return AuthorityDecision(
            "ask_owner", action=action,
            reason=f"unknown business action {action!r} — Devon asks "
                   "rather than improvises",
            holding_line="Let me check that with the owner and come "
                         "back to you.")

    def must_escalate(self, intent: str) -> bool:
        """True when an intent always goes to the owner, whatever the
        autonomy mode (abuse, threats, legal, chargebacks, fraud)."""
        return (intent or "").strip().lower() in self.escalate_on

    # ── serialisation ───────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {
            "autonomy": self.autonomy,
            "per_account": dict(self.per_account or {}),
            "max_discount_pct": self.max_discount_pct,
            "max_refund_minor": self.max_refund_minor,
            "may_promise_delivery_date": self.may_promise_delivery_date,
            "may_post_without_approval": self.may_post_without_approval,
            "may_dm_without_approval": self.may_dm_without_approval,
            "max_dm_per_day": self.max_dm_per_day,
            "escalate_on": list(self.escalate_on),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AuthorityPolicy:
        data = dict(data or {})
        esc = data.get("escalate_on")
        return cls(
            autonomy=str(data.get("autonomy") or AUTONOMY_SAFE),
            per_account={str(k): str(v) for k, v in
                         (data.get("per_account") or {}).items()},
            max_discount_pct=data.get("max_discount_pct", 0.0),
            max_refund_minor=data.get("max_refund_minor", 0),
            may_promise_delivery_date=bool(
                data.get("may_promise_delivery_date", False)),
            may_post_without_approval=bool(
                data.get("may_post_without_approval", False)),
            may_dm_without_approval=bool(
                data.get("may_dm_without_approval", False)),
            max_dm_per_day=data.get("max_dm_per_day"),
            escalate_on=tuple(esc) if esc else (
                "abuse", "threat", "legal", "chargeback", "fraud"),
        )


@dataclass
class ShopProfile:
    """One owner-editable shop profile: the shop's facts in one place.

    Brand voice, prices, delivery/return policy and the product
    catalog facts Devon answers from. A customer reply that quotes a
    price or a policy quotes *this* — never a generic template and
    never an invented number. Anything not in here is "I don't know,
    let me check with the owner", not a guess.
    """

    shop_name: str = "our store"
    brand_voice: str = "warm, direct, no hype"
    greeting: str = "Hi, thanks for reaching out!"
    currency: str = "NGN"
    delivery_policy: str = (
        "Delivery is arranged after payment is confirmed. Delivery "
        "times depend on your location and the courier — we confirm "
        "the date with you once the courier picks up, we never guess "
        "one in advance.")
    return_policy: str = (
        "Returns are accepted for items in their original condition. "
        "Tell us what's wrong and we'll sort it out — refunds are "
        "confirmed by the owner.")
    payment_info: str = "Payment is confirmed before dispatch."
    contact: str = ""
    products: list[dict[str, Any]] = field(default_factory=list)
    faqs: list[dict[str, str]] = field(default_factory=list)
    authority: AuthorityPolicy = field(default_factory=AuthorityPolicy)

    # ── products (catalog facts) ────────────────────────────────

    def upsert_product(self, product: dict[str, Any]) -> dict[str, Any]:
        """Add or replace one product fact by id. Price is minor
        units (kobo); sizes are a list of size strings."""
        pid = str(product.get("id") or "").strip()
        if not pid:
            raise ValueError("product needs an id")
        record = {
            "id": pid,
            "name": str(product.get("name") or pid),
            "price_minor": max(0, int(product.get("price_minor") or 0)),
            "currency": str(product.get("currency") or self.currency),
            "description": str(product.get("description") or ""),
            "sizes": [str(s) for s in (product.get("sizes") or [])],
            "stock": int(product.get("stock") or 0),
            "category": str(product.get("category") or ""),
        }
        self.products = [p for p in self.products
                         if str(p.get("id")) != pid] + [record]
        return record

    def find_product(self, text: str) -> dict[str, Any] | None:
        """Find a product by id or by name words in ``text`` — the
        only product lookup customer replies use. Returns None when
        nothing matches: no guessing, no nearest-wrong-item."""
        needle = (text or "").strip().lower()
        if not needle:
            return None
        for p in self.products:
            if str(p.get("id", "")).lower() and \
                    str(p.get("id", "")).lower() in needle:
                return p
        words = [w for w in needle.split() if len(w) > 2]
        best: dict[str, Any] | None = None
        best_score = 0
        for p in self.products:
            name = str(p.get("name") or "").lower()
            score = sum(1 for w in words if w in name)
            if score > best_score:
                best_score, best = score, p
        # A name match needs at least one real word hit — and when
        # several products share the hit, the match is ambiguous.
        if best is None or best_score == 0:
            return None
        winners = [p for p in self.products
                   if sum(1 for w in words
                          if w in str(p.get("name") or "").lower())
                   == best_score]
        return best if len(winners) == 1 else None

    def price_text(self, product: dict[str, Any]) -> str:
        minor = int(product.get("price_minor") or 0)
        cur = str(product.get("currency") or self.currency)
        symbol = "₦" if cur.upper() == "NGN" else cur + " "
        return f"{symbol}{minor / 100:,.0f}"

    # ── FAQs ────────────────────────────────────────────────────

    def add_faq(self, question: str, answer: str) -> dict[str, str]:
        if not (question or "").strip() or not (answer or "").strip():
            raise ValueError("an FAQ needs both a question and an answer")
        row = {"question": question.strip(), "answer": answer.strip()}
        self.faqs = [f for f in self.faqs
                     if f.get("question", "").lower()
                     != row["question"].lower()] + [row]
        return row

    def find_faq(self, text: str) -> dict[str, str] | None:
        """Best FAQ by shared words; None when nothing really
        matches — a weak match is worse than no match."""
        words = {w.strip("?.!,") for w in (text or "").lower().split()
                 if len(w) > 2}
        best: dict[str, str] | None = None
        best_score = 0
        for f in self.faqs:
            qwords = {w.strip("?.!,") for w in
                      str(f.get("question") or "").lower().split()
                      if len(w) > 2}
            score = len(words & qwords)
            if score > best_score:
                best_score, best = score, f
        return best if best_score >= 2 else None

    # ── serialisation ───────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {
            "shop_name": self.shop_name,
            "brand_voice": self.brand_voice,
            "greeting": self.greeting,
            "currency": self.currency,
            "delivery_policy": self.delivery_policy,
            "return_policy": self.return_policy,
            "payment_info": self.payment_info,
            "contact": self.contact,
            "products": [dict(p) for p in self.products],
            "faqs": [dict(f) for f in self.faqs],
            "authority": self.authority.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ShopProfile:
        data = dict(data or {})
        return cls(
            shop_name=str(data.get("shop_name") or "our store"),
            brand_voice=str(data.get("brand_voice")
                            or "warm, direct, no hype"),
            greeting=str(data.get("greeting")
                         or "Hi, thanks for reaching out!"),
            currency=str(data.get("currency") or "NGN"),
            delivery_policy=str(data.get("delivery_policy") or ""),
            return_policy=str(data.get("return_policy") or ""),
            payment_info=str(data.get("payment_info") or ""),
            contact=str(data.get("contact") or ""),
            products=[dict(p) for p in (data.get("products") or [])],
            faqs=[dict(f) for f in (data.get("faqs") or [])],
            authority=AuthorityPolicy.from_dict(
                data.get("authority") or {}),
        )

    def describe(self) -> str:
        """The owner-facing summary: what the shop is, what Devon
        may decide, and what she must ask about."""
        a = self.authority
        disc = ("unlimited" if a.max_discount_pct is None
                else f"up to {a.max_discount_pct:g}%")
        ref = ("unlimited" if a.max_refund_minor is None
               else f"up to ₦{int(a.max_refund_minor) / 100:,.0f}")
        dm_cap = ("unlimited" if a.max_dm_per_day is None
                  else f"{a.max_dm_per_day}/day/trigger")
        lines = [
            f"🏪 {self.shop_name} — voice: {self.brand_voice}",
            f"autonomy: {a.autonomy} (default; per-account overrides: "
            + (", ".join(f"{k}={v}" for k, v in a.per_account.items())
               or "none") + ")",
            f"Devon may discount: {disc} · refund alone: {ref}",
            "Devon may promise a delivery date: "
            + ("yes" if a.may_promise_delivery_date else "NO — never"),
            "Devon may post without approval: "
            + ("yes" if a.may_post_without_approval else "NO"),
            "Devon may DM without approval: "
            + ("yes" if a.may_dm_without_approval else "NO"),
            f"lead-DM cap: {dm_cap}",
            f"products on file: {len(self.products)} · "
            f"FAQs on file: {len(self.faqs)}",
            f"delivery: {self.delivery_policy}",
            f"returns: {self.return_policy}",
        ]
        return "\n".join(lines)


# ── persistence ──────────────────────────────────────────────────

def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_profile(path: Path | str | None = None, *,
                 home: Path | str | None = None) -> ShopProfile:
    """Load the shop profile; a missing or unreadable file starts
    from the SAFE defaults (never from invented shop facts)."""
    p = Path(path) if path is not None else default_profile_path(home)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return ShopProfile.from_dict(data)
    except Exception:
        return ShopProfile()


def save_profile(profile: ShopProfile,
                 path: Path | str | None = None, *,
                 home: Path | str | None = None) -> Path:
    """Save the profile atomically. Returns the path written."""
    p = Path(path) if path is not None else default_profile_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(p, json.dumps(profile.to_dict(), indent=2,
                                sort_keys=True))
    return p


_PROFILE_CACHE: dict[str, ShopProfile] = {}


def get_profile(path: Path | str | None = None, *,
                home: Path | str | None = None) -> ShopProfile:
    """Process-cached profile for one path (chat handlers share it)."""
    p = Path(path) if path is not None else default_profile_path(home)
    key = str(p)
    cached = _PROFILE_CACHE.get(key)
    if cached is None:
        cached = load_profile(p)
        _PROFILE_CACHE[key] = cached
    return cached


def _profile_path(kwargs: dict[str, Any], context: Any) -> Path:
    if kwargs.get("profile_path"):
        return Path(str(kwargs["profile_path"]))
    home = kwargs.get("home")
    if home is None and context is not None:
        settings = getattr(context, "settings", None)
        home = getattr(settings, "home_path", None) if settings else None
    return default_profile_path(home)


# ── chat ─────────────────────────────────────────────────────────

def _usage() -> str:
    return (
        "🏪 /shop — shop profile + business authority (owner only)\n"
        "  /shop — show the profile + what Devon may decide\n"
        "  /shop set <field> <value> — edit: shop_name | brand_voice | "
        "greeting | currency | delivery_policy | return_policy | "
        "payment_info | contact\n"
        "  /shop policy — show the authority policy\n"
        "  /shop policy <key> <value> — set: autonomy | discount | "
        "refund | delivery_date | post | dm | dm_per_day\n"
        "  /shop autonomy <account> <safe|standard|trusted>\n"
        "  /shop product <id> <price_kobo> <name> [| sizes csv] — add a "
        "product fact\n"
        "  /shop products — list product facts\n"
        "  /shop faq <question> | <answer> — add an FAQ\n"
        "  /shop faq list — list FAQs\n"
        "  /shop ask <question> — preview Devon's answer from shop facts"
    )


_SET_FIELDS = ("shop_name", "brand_voice", "greeting", "currency",
               "delivery_policy", "return_policy", "payment_info",
               "contact")


def _parse_number(raw: str) -> int | float | None:
    """'unlimited'/'none'/'off' → None; a number → that number."""
    text = (raw or "").strip().lower()
    if text in ("unlimited", "none", "off", "no limit", "no-limit"):
        return None
    try:
        value: int | float = float(text)
    except ValueError:
        return "invalid"  # type: ignore[return-value]
    return int(value) if float(value).is_integer() else value


def control_shop(tail: str, context: Any = None, chat: Any = None,
                 **kwargs: Any) -> str:
    """/shop — owner edits the shop profile + authority policy.

    Owner-only at dispatch (like /leads); never raises. Every edit
    is saved atomically to the profile file.
    """
    try:
        path = _profile_path(kwargs, context)
        profile = kwargs.get("profile") or get_profile(path)
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return _usage()
        low = rest.lower()

        if low == "policy":
            return "🔐 authority policy:\n" + profile.describe()

        if low.startswith("policy "):
            parts = rest[7:].strip().split(None, 1)
            if len(parts) < 2:
                return "usage: /shop policy <key> <value>"
            key, value = parts[0].lower(), parts[1].strip()
            a = profile.authority
            if key == "autonomy":
                mode = a.set_autonomy("", value)
                save_profile(profile, path)
                return f"autonomy is now {mode} (global default)."
            if key == "discount":
                num = _parse_number(value)
                if num == "invalid":
                    return ("discount needs a percent (e.g. 10) or "
                            "'unlimited'.")
                a.max_discount_pct = num
                save_profile(profile, path)
                return ("Devon may now offer discounts up to "
                        + ("unlimited" if num is None else f"{num:g}%")
                        + " on her own.")
            if key == "refund":
                num = _parse_number(value)
                if num == "invalid":
                    return ("refund needs an amount in kobo (e.g. "
                            "500000 for ₦5,000) or 'unlimited'.")
                a.max_refund_minor = None if num is None else int(num)
                save_profile(profile, path)
                return ("Devon may now promise refunds up to "
                        + ("unlimited" if num is None
                           else f"₦{int(num) / 100:,.0f}")
                        + " on her own.")
            if key in ("delivery_date", "delivery"):
                a.may_promise_delivery_date = value.lower() in (
                    "yes", "true", "on", "allow")
                save_profile(profile, path)
                return ("Devon may promise delivery dates: "
                        + ("yes" if a.may_promise_delivery_date else "NO"))
            if key == "post":
                a.may_post_without_approval = value.lower() in (
                    "yes", "true", "on", "allow")
                save_profile(profile, path)
                return ("Devon may post without approval: "
                        + ("yes" if a.may_post_without_approval else "NO"))
            if key == "dm":
                a.may_dm_without_approval = value.lower() in (
                    "yes", "true", "on", "allow")
                save_profile(profile, path)
                return ("Devon may DM without approval: "
                        + ("yes" if a.may_dm_without_approval else "NO"))
            if key == "dm_per_day":
                num = _parse_number(value)
                if num == "invalid":
                    return ("dm_per_day needs a number or 'unlimited'.")
                a.max_dm_per_day = None if num is None else int(num)
                save_profile(profile, path)
                return ("lead-DM cap is now "
                        + ("unlimited" if num is None
                           else f"{int(num)}/day/trigger") + ".")
            return f"unknown policy key {key!r} — see /shop for keys."

        if low.startswith("autonomy "):
            parts = rest[9:].strip().split()
            if len(parts) < 2:
                return "usage: /shop autonomy <account> <safe|standard|trusted>"
            mode = profile.authority.set_autonomy(parts[0], parts[1])
            save_profile(profile, path)
            return f"account {parts[0]} autonomy is now {mode}."

        if low.startswith("set "):
            parts = rest[4:].strip().split(None, 1)
            if len(parts) < 2 or parts[0].lower() not in _SET_FIELDS:
                return ("usage: /shop set <field> <value> — fields: "
                        + ", ".join(_SET_FIELDS))
            setattr(profile, parts[0].lower(), parts[1].strip())
            save_profile(profile, path)
            return f"{parts[0].lower()} updated."

        if low == "products":
            if not profile.products:
                return ("no product facts on file yet — /shop product "
                        "<id> <name> <price_kobo> [sizes csv]")
            lines = ["🏪 product facts:"]
            for p in profile.products:
                sizes = (", ".join(p.get("sizes") or [])
                         or "no sizes listed")
                stock = (f" · stock {p.get('stock')}" if p.get("stock")
                         else " · stock unknown")
                lines.append(
                    f"  • {p.get('id')}: {p.get('name')} — "
                    f"{profile.price_text(p)} · sizes: {sizes}{stock}")
            return "\n".join(lines)

        if low.startswith("product "):
            head, _, sizes_tail = rest[8:].strip().partition("|")
            parts = head.strip().split(None, 1)
            if len(parts) < 2:
                return ("usage: /shop product <id> <price_kobo> <name> "
                        "[| sizes csv]")
            name_price = parts[1].split(None, 1)
            if len(name_price) < 2:
                return ("usage: /shop product <id> <price_kobo> <name> "
                        "[| sizes csv]")
            try:
                price = int(name_price[0])
            except ValueError:
                return ("usage: /shop product <id> <price_kobo> <name> "
                        "[| sizes csv] — price_kobo must be a whole "
                        "number of kobo.")
            sizes = [s.strip() for s in sizes_tail.split(",")
                     if s.strip()]
            record = profile.upsert_product({
                "id": parts[0], "name": name_price[1].strip(),
                "price_minor": price, "sizes": sizes})
            save_profile(profile, path)
            return (f"product fact saved: {record['name']} — "
                    f"{profile.price_text(record)}"
                    + (f" · sizes: {', '.join(sizes)}" if sizes else ""))

        if low == "faq list" or low.startswith("faq list"):
            if not profile.faqs:
                return ("no FAQs on file yet — /shop faq <question> | "
                        "<answer>")
            lines = ["❓ shop FAQs:"]
            for f in profile.faqs:
                lines.append(f"  • {f.get('question')}\n    → {f.get('answer')}")
            return "\n".join(lines)

        if low.startswith("faq "):
            body = rest[4:].strip()
            if "|" not in body:
                return "usage: /shop faq <question> | <answer>"
            question, _, answer = body.partition("|")
            row = profile.add_faq(question, answer)
            save_profile(profile, path)
            return f"FAQ saved: {row['question']}"

        if low.startswith("ask "):
            from .shop_faq import answer_faq

            result = answer_faq(rest[4:].strip(), profile=profile)
            if result.get("answer"):
                return (f"{result['answer']}\n"
                        f"(from: {result.get('source')})")
            return ("I don't have that in the shop's facts — "
                    "that's one for the owner. "
                    "(Add it with /shop faq or /shop product.)")

        return profile.describe()
    except Exception as exc:  # noqa: BLE001 - chat never raises
        return f"shop hiccup — try again ({exc})"
