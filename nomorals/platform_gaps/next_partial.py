"""Wave-36 next-ten partial department (builder B).

The next ten ``partial`` parity rows after wave 35's top ten, wired
code-side over the shared fake-able transport seam -- and kept
**honestly partial**: every row here still has a named leg code
alone cannot close (a bridge verb unprobed, native insights the
bridges do not expose, a real-money/Stars spend, a business
account's rights, a gateway leg, bot-account provisioning).  The
catalog rows therefore stay ``partial``; nothing here promotes,
relabels an equivalent as native, or claims live proof.

    wa.channel_stats        follower + post-view counts the bridges
                            return, with the native-insights fields
                            they cannot return named as absent
    wa.block_report         block/unblock and report as *separate*
                            named acts (report shape unprobed)
    tg.stars_payments       Stars subscription invoice / cancel /
                            refund / transaction history
    tg.payments_fiat        fiat provider-token invoice + shipping
                            and pre-checkout answers + receipt parse
    tg.business_connection  connection/rights read, reply-as-business
                            gated on the can_reply right, read/delete
    tg.premium_gift         giftPremiumSubscription behind an
                            explicit owner-spend guard + ledger
    dc.stickers_emoji       guild emoji/sticker inventory, sticker
                            send, custom-emoji markup build/parse
    dc.forward              native forward reference (type 1) +
                            message_snapshots intake; copy-forward
                            stays a labelled equivalent
    dc.presence_status      gateway presence (op 3) payload incl.
                            custom status; presence-update parse
    dc.history_search       guild message search (indexing-aware) +
                            channel history paging beside it

Money law: no spend leaves this module without an explicit
``confirm_spend=True`` from the caller, provider tokens enter only
as ``secret://`` references (the live leg resolves them; the fake
transport redacts token-shaped keys besides), and every spend is
ledgered in ``snapshot()``.  Validation refuses malformed shapes
before any transport traffic; a response without an id is
``proven=False``, never invented success.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = [
    "NEXT_FEATURES", "NEXT_WIRING", "NextWiring", "NextServices",
    "build_next_services", "WhatsAppNextService",
    "TelegramNextService", "DiscordNextService",
    "parse_channel_stats", "parse_star_transaction",
    "parse_successful_payment", "parse_business_connection",
    "parse_custom_emoji_markup", "custom_emoji_markup",
    "parse_sticker_items", "parse_forward_snapshot",
    "presence_payload", "parse_presence_update",
    "parse_search_results", "FakeTransport",
]

#: feature_id -> (why it stays partial, live proof still owed).
NEXT_FEATURES: dict[str, tuple[str, str]] = {
    "wa.channel_stats": (
        "bridges expose follower/post-view counts, not native "
        "channel insights (reach, demographics, growth)",
        "channel_info/channel_posts counts on both bridges"),
    "wa.block_report": (
        "block verb is real on both bridges; the report-spam "
        "bridge shape is unprobed",
        "report-contact shape proof on both bridges"),
    "tg.stars_payments": (
        "subscription/refund/history are code-complete; a real "
        "Stars charge + refund has never run",
        "live Stars subscription, cancel and refund proof"),
    "tg.payments_fiat": (
        "no fiat provider account is provisioned; provider token "
        "is a reference the live leg must resolve",
        "provider-token checkout + shipping/pre-checkout proof"),
    "tg.business_connection": (
        "reply-as-business is gated on rights only a connected "
        "business account can grant",
        "live business connection can_reply send proof"),
    "tg.premium_gift": (
        "gifting spends real Stars; the owner-spend guard means "
        "fake transport is the only exercised route",
        "owner-approved live Premium gift proof"),
    "dc.stickers_emoji": (
        "bot route only; user-route sticker/emoji send unprobed "
        "and no bot account is provisioned",
        "sticker send + inventory proof in a live guild"),
    "dc.forward": (
        "native forward reference shape is unprobed on the bot "
        "route; copy-forward remains the labelled fallback",
        "native forward send + snapshot intake in a live guild"),
    "dc.presence_status": (
        "presence is a gateway (op 3) leg the REST transport "
        "seam does not bind",
        "gateway presence/custom-status proof on the bot route"),
    "dc.history_search": (
        "search can answer 202 while Discord indexes; no bot "
        "account is provisioned for a live guild read",
        "guild search + history paging proof in a live guild"),
}


@dataclass(frozen=True)
class NextWiring:
    feature_id: str
    platform: str
    methods: tuple[str, ...]
    status: str = "partial"      # honest: see NEXT_FEATURES
    live_owed: str = ""


NEXT_WIRING: tuple[NextWiring, ...] = tuple(
    NextWiring(fid, fid.split(".")[0].replace(
        "wa", "whatsapp").replace("tg", "telegram").replace(
        "dc", "discord"), methods, live_owed=NEXT_FEATURES[fid][1])
    for fid, methods in (
        ("wa.channel_stats", ("wa.channel_info", "wa.channel_posts")),
        ("wa.block_report", ("wa.blocklist", "wa.report_contact")),
        ("tg.stars_payments", ("sendInvoice", "createInvoiceLink",
                               "editUserStarSubscription",
                               "refundStarPayment",
                               "getStarTransactions")),
        ("tg.payments_fiat", ("sendInvoice", "createInvoiceLink",
                              "answerShippingQuery",
                              "answerPreCheckoutQuery")),
        ("tg.business_connection", ("getBusinessConnection",
                                    "sendMessage",
                                    "readBusinessMessage",
                                    "deleteBusinessMessages")),
        ("tg.premium_gift", ("giftPremiumSubscription",)),
        ("dc.stickers_emoji",
         ("GET /guilds/{id}/emojis", "GET /guilds/{id}/stickers",
          "POST /channels/{id}/messages")),
        ("dc.forward", ("POST /channels/{id}/messages",)),
        ("dc.presence_status", ("gateway op3 presence_update",)),
        ("dc.history_search",
         ("GET /guilds/{id}/messages/search",
          "GET /channels/{id}/messages")),
    ))


def _result(resp: Any) -> dict[str, Any]:
    if isinstance(resp, dict):
        inner = resp.get("result")
        if isinstance(inner, dict):
            return inner
        return resp
    return {}


def _int(value: Any, name: str, *, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GapError(f"{name} must be an integer")
    if not lo <= value <= hi:
        raise GapError(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _count(value: Any) -> Optional[int]:
    """A count the platform actually returned, else None (absence
    is never rendered as a fabricated 0)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


# ================================================================ WhatsApp

_NEWSLETTER_JID = re.compile(r"^[\d-]+@newsletter$")
_USER_JID = re.compile(r"^\d{5,15}@s\.whatsapp\.net$")
#: Native channel-insights fields WhatsApp shows owners that no
#: bridge verb returns today -- named absent, never estimated.
NATIVE_INSIGHTS_ABSENT = ("reach", "impressions", "demographics",
                          "follower_growth", "top_posts_by_reach")


def parse_channel_stats(info: Any, posts: Any = None) -> dict[str, Any]:
    """Bridge channel metadata + post rows -> honest stats dict.

    Only counts actually present survive; everything native
    insights would add is listed under ``insights_absent``.
    """
    if not isinstance(info, dict):
        raise GapError("channel info must be an object")
    rows = []
    total_views: Optional[int] = None
    for row in (posts or []):
        if not isinstance(row, dict):
            continue
        views = _count(row.get("views"))
        rows.append({"server_id": str(row.get("server_id")
                                      or row.get("id") or ""),
                     "views": views,
                     "reactions": _count(row.get("reactions"))})
        if views is not None:
            total_views = (total_views or 0) + views
    return {
        "name": str(info.get("name") or ""),
        "description": str(info.get("description") or ""),
        "followers": _count(info.get("subscribers",
                                     info.get("followers"))),
        "posts_sampled": len(rows),
        "post_views_total": total_views,
        "posts": rows,
        "native_insights": False,
        "insights_absent": list(NATIVE_INSIGHTS_ABSENT),
    }


class WhatsAppNextService:
    """wa.channel_stats + wa.block_report over the bridge seam."""

    def __init__(self, transport: Optional[GapTransport] = None) -> None:
        self.transport = transport or FakeTransport()
        self.blocks = 0
        self.reports = 0

    @staticmethod
    def _newsletter(chat_id: str) -> str:
        jid = require_text(chat_id, "chat_id", max_len=128)
        if not _NEWSLETTER_JID.match(jid):
            raise GapError(
                f"channel stats need a newsletter JID, got {jid!r}")
        return jid

    @staticmethod
    def _user(jid: str) -> str:
        text = require_text(jid, "jid", max_len=128)
        if not _USER_JID.match(text):
            raise GapError(f"expected a user JID, got {text!r}")
        return text

    def channel_stats(self, chat_id: str, *,
                      post_limit: int = 20) -> dict[str, Any]:
        """Follower count + sampled post views, insights absent.

        A bridge refusal (older build without the verb) is the
        result, not a zero-filled stats page.
        """
        jid = self._newsletter(chat_id)
        limit = _int(post_limit, "post_limit", lo=1, hi=100)
        info = _result(self.transport.request(
            "wa.channel_info", {"chat_id": jid}))
        if info.get("ok") is False:
            return {"ok": False, "chat_id": jid,
                    "error": str(info.get("error")
                                 or "channel_info refused"),
                    "native_insights": False,
                    "insights_absent": list(NATIVE_INSIGHTS_ABSENT)}
        posts_resp = _result(self.transport.request(
            "wa.channel_posts", {"chat_id": jid, "limit": limit}))
        posts = posts_resp.get("posts")
        stats = parse_channel_stats(
            info, posts if isinstance(posts, list) else [])
        return {"ok": True, "chat_id": jid, **stats}

    def block_contact(self, jid: str, *,
                      action: str = "block") -> dict[str, Any]:
        """Block/unblock via the bridges' real ``blocklist`` verb.
        Blocking is not reporting; the two never merge."""
        user = self._user(jid)
        act = require_text(action, "action", max_len=16).lower()
        if act not in ("block", "unblock"):
            raise GapError("action must be block or unblock")
        resp = _result(self.transport.request(
            "wa.blocklist", {"jid": user, "action": act}))
        ok = resp.get("ok") is not False
        if ok and act == "block":
            self.blocks += 1
        return {"ok": ok, "jid": user, "action": act,
                "reported": False,
                "error": None if ok else str(resp.get("error") or "")}

    def report_contact(self, jid: str, *, reason: str = "spam",
                       also_block: bool = False,
                       confirm_report: bool = False) -> dict[str, Any]:
        """Report a contact -- a separate, named act from blocking.

        The bridge report shape is unprobed (the partial leg), so
        this refuses without an explicit ``confirm_report`` and
        labels the result ``shape_unverified`` either way.  A
        report never silently blocks; ``also_block`` is its own
        explicit second call.
        """
        user = self._user(jid)
        why = require_text(reason, "reason", max_len=64).lower()
        if why not in ("spam", "abuse", "scam", "other"):
            raise GapError(f"unknown report reason {why!r}")
        if not confirm_report:
            raise GapError(
                "report_contact needs confirm_report=True: reporting "
                "sends the contact's recent messages to WhatsApp "
                "and is not a block")
        resp = _result(self.transport.request(
            "wa.report_contact", {"jid": user, "reason": why}))
        ok = resp.get("ok") is not False
        if ok:
            self.reports += 1
        out: dict[str, Any] = {
            "ok": ok, "jid": user, "reason": why, "reported": ok,
            "shape_unverified": True, "blocked": False,
            "error": None if ok else str(resp.get("error") or "")}
        if ok and also_block:
            out["blocked"] = self.block_contact(user)["ok"]
        return out

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "whatsapp",
                "features": ["wa.channel_stats", "wa.block_report"],
                "status": "partial", "blocks": self.blocks,
                "reports": self.reports,
                "native_insights": False}


# ================================================================ Telegram

STARS_SUBSCRIPTION_PERIOD = 2592000     # 30 days; the only value
                                        # Bot API accepts
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _prices(prices: Any, *, single: bool = False) -> list[dict[str, Any]]:
    if not isinstance(prices, (list, tuple)) or not prices:
        raise GapError("prices must be a non-empty list")
    if single and len(prices) != 1:
        raise GapError("a Stars subscription takes exactly one price")
    out = []
    for row in prices:
        if not isinstance(row, dict):
            raise GapError("each price must be {label, amount}")
        out.append({
            "label": require_text(row.get("label"), "price label",
                                  max_len=64),
            "amount": _int(row.get("amount"), "price amount",
                           lo=1, hi=10 ** 12)})
    return out


def parse_star_transaction(row: Any) -> Optional[dict[str, Any]]:
    """One StarTransaction; malformed rows return None."""
    if not isinstance(row, dict) or not row.get("id"):
        return None
    amount = _count(row.get("amount"))
    if amount is None:
        return None
    source = row.get("source") if isinstance(
        row.get("source"), dict) else {}
    receiver = row.get("receiver") if isinstance(
        row.get("receiver"), dict) else {}
    return {"id": str(row["id"]), "amount_stars": amount,
            "date": row.get("date"),
            "source_type": str(source.get("type") or ""),
            "receiver_type": str(receiver.get("type") or ""),
            "invoice_payload": str(
                source.get("invoice_payload") or "")}


def parse_successful_payment(message: Any) -> Optional[dict[str, Any]]:
    """Receipt of record from a successful_payment service
    message; anything else returns None, never upgraded."""
    if not isinstance(message, dict):
        return None
    pay = message.get("successful_payment")
    if not isinstance(pay, dict) or not pay.get("currency"):
        return None
    return {
        "currency": str(pay["currency"]),
        "total_amount": _count(pay.get("total_amount")),
        "invoice_payload": str(pay.get("invoice_payload") or ""),
        "telegram_payment_charge_id": str(
            pay.get("telegram_payment_charge_id") or ""),
        "provider_payment_charge_id": str(
            pay.get("provider_payment_charge_id") or ""),
        "shipping_option_id": str(pay.get("shipping_option_id") or ""),
        "is_recurring": bool(pay.get("is_recurring")),
        "is_first_recurring": bool(pay.get("is_first_recurring")),
        "subscription_expiration_date":
            pay.get("subscription_expiration_date"),
    }


def parse_business_connection(conn: Any) -> Optional[dict[str, Any]]:
    """BusinessConnection update/object -> rights-scoped record."""
    if not isinstance(conn, dict) or not conn.get("id"):
        return None
    rights = conn.get("rights") if isinstance(
        conn.get("rights"), dict) else {}
    user = conn.get("user") if isinstance(conn.get("user"), dict) else {}
    return {
        "id": str(conn["id"]),
        "user_id": str(user.get("id") or ""),
        "user_chat_id": conn.get("user_chat_id"),
        "is_enabled": bool(conn.get("is_enabled")),
        "rights": {str(k): bool(v) for k, v in rights.items()},
        "can_reply": bool(rights.get("can_reply")),
    }


class TelegramNextService:
    """tg.stars_payments + tg.payments_fiat +
    tg.business_connection + tg.premium_gift (Bot API shapes)."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 bot_username: str = "",
                 max_gift_stars: int = 10000) -> None:
        self.transport = transport or FakeTransport()
        self.bot_username = bot_username
        self.max_gift_stars = _int(max_gift_stars, "max_gift_stars",
                                   lo=1, hi=10 ** 7)
        self._connections: dict[str, dict[str, Any]] = {}
        self._expected: dict[str, dict[str, Any]] = {}
        self.ledger: list[dict[str, Any]] = []

    # --------------------------------------------------- stars payments
    def _stars_invoice(self, title: str, description: str,
                       prices: Any, payload: str,
                       subscription: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "title": require_text(title, "title", max_len=32),
            "description": require_text(description, "description",
                                        max_len=255),
            "payload": require_text(payload, "payload", max_len=128),
            "currency": "XTR",
            "prices": _prices(prices, single=subscription)}
        if subscription:
            body["subscription_period"] = STARS_SUBSCRIPTION_PERIOD
        return body

    def send_stars_subscription(self, chat_id: Any, title: str,
                                description: str, amount_stars: int,
                                *, payload: str) -> dict[str, Any]:
        """Recurring Stars subscription invoice (XTR, 30-day
        period, one price).  One-off Stars invoices already exist
        in the adapter; this names the subscription leg."""
        body = self._stars_invoice(
            title, description,
            [{"label": title, "amount": amount_stars}], payload,
            subscription=True)
        body["chat_id"] = require_id(chat_id, "chat_id")
        resp = self.transport.request("sendInvoice", body)
        mid = response_id(resp)
        self._expected[body["payload"]] = {
            "currency": "XTR",
            "total_amount": body["prices"][0]["amount"]}
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "currency": "XTR",
                "subscription_period": STARS_SUBSCRIPTION_PERIOD,
                "amount_stars": body["prices"][0]["amount"]}

    def create_stars_subscription_link(
            self, title: str, description: str, amount_stars: int,
            *, payload: str) -> dict[str, Any]:
        body = self._stars_invoice(
            title, description,
            [{"label": title, "amount": amount_stars}], payload,
            subscription=True)
        resp = _result(self.transport.request("createInvoiceLink",
                                              body))
        link = resp.get("result") if isinstance(
            resp.get("result"), str) else resp.get("link")
        self._expected[body["payload"]] = {
            "currency": "XTR",
            "total_amount": body["prices"][0]["amount"]}
        return {"ok": bool(link), "proven": bool(link),
                "link": str(link or ""), "currency": "XTR",
                "subscription_period": STARS_SUBSCRIPTION_PERIOD}

    def cancel_stars_subscription(
            self, user_id: Any,
            telegram_payment_charge_id: str) -> dict[str, Any]:
        resp = _result(self.transport.request(
            "editUserStarSubscription", {
                "user_id": require_id(user_id, "user_id"),
                "telegram_payment_charge_id": require_text(
                    telegram_payment_charge_id,
                    "telegram_payment_charge_id", max_len=256),
                "is_canceled": True}))
        return {"ok": resp.get("ok") is not False,
                "is_canceled": True}

    def refund_stars(self, user_id: Any,
                     telegram_payment_charge_id: str, *,
                     confirm_spend: bool = False) -> dict[str, Any]:
        """Refund a Stars payment.  Money moves, so the explicit
        confirm is required before any traffic."""
        if not confirm_spend:
            raise GapError("refund_stars needs confirm_spend=True")
        charge = require_text(telegram_payment_charge_id,
                              "telegram_payment_charge_id",
                              max_len=256)
        resp = _result(self.transport.request(
            "refundStarPayment", {
                "user_id": require_id(user_id, "user_id"),
                "telegram_payment_charge_id": charge}))
        ok = resp.get("ok") is not False
        if ok:
            self.ledger.append({"kind": "stars_refund",
                                "charge_id": charge})
        return {"ok": ok, "charge_id": charge}

    def star_transactions(self, *, offset: int = 0,
                          limit: int = 100) -> dict[str, Any]:
        body = {"offset": _int(offset, "offset", lo=0, hi=10 ** 9),
                "limit": _int(limit, "limit", lo=1, hi=100)}
        resp = _result(self.transport.request("getStarTransactions",
                                              body))
        rows = [parse_star_transaction(r)
                for r in (resp.get("transactions") or [])]
        rows = [r for r in rows if r is not None]
        return {"ok": True, "transactions": rows,
                "count": len(rows)}

    # ---------------------------------------------------- fiat payments
    def send_fiat_invoice(self, chat_id: Any, title: str,
                          description: str, *, payload: str,
                          currency: str, prices: Any,
                          provider_token_ref: str,
                          need_shipping_address: bool = False,
                          is_flexible: bool = False,
                          max_tip_amount: int = 0,
                          suggested_tip_amounts: Any = None,
                          start_parameter: str = "") -> dict[str, Any]:
        """Fiat invoice beside the Stars path.  The provider token
        rides as a ``secret://`` reference only -- a raw token in
        this call is refused, never recorded."""
        cur = require_text(currency, "currency", max_len=3).upper()
        if not _CURRENCY.match(cur) or cur == "XTR":
            raise GapError(
                "fiat currency must be an ISO 4217 code (not XTR; "
                "Stars invoices use the stars methods)")
        ref = require_text(provider_token_ref, "provider_token_ref",
                           max_len=256)
        if not ref.startswith("secret://"):
            raise GapError(
                "provider_token_ref must be a secret:// reference; "
                "raw provider tokens never enter this module")
        body: dict[str, Any] = {
            "chat_id": require_id(chat_id, "chat_id"),
            "title": require_text(title, "title", max_len=32),
            "description": require_text(description, "description",
                                        max_len=255),
            "payload": require_text(payload, "payload", max_len=128),
            "provider_token_ref": ref,
            "currency": cur,
            "prices": _prices(prices),
            "need_shipping_address": bool(need_shipping_address),
            "is_flexible": bool(is_flexible)}
        if max_tip_amount:
            body["max_tip_amount"] = _int(
                max_tip_amount, "max_tip_amount", lo=0, hi=10 ** 12)
        if suggested_tip_amounts:
            tips = [_int(t, "suggested tip", lo=1, hi=10 ** 12)
                    for t in suggested_tip_amounts]
            if tips != sorted(tips) or len(tips) > 4:
                raise GapError(
                    "suggested_tip_amounts: up to 4, ascending")
            body["suggested_tip_amounts"] = tips
        if start_parameter:
            body["start_parameter"] = require_text(
                start_parameter, "start_parameter", max_len=64)
        resp = self.transport.request("sendInvoice", body)
        mid = response_id(resp)
        self._expected[body["payload"]] = {
            "currency": cur,
            "total_amount": sum(p["amount"] for p in body["prices"])}
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "currency": cur,
                "total_amount": self._expected[body["payload"]]
                ["total_amount"]}

    def answer_shipping_query(self, query: Any, *,
                              options: Any = None,
                              error_message: str = "") -> dict[str, Any]:
        """answerShippingQuery: options (flexible invoices) or a
        named refusal -- never an empty ok."""
        if not isinstance(query, dict) or not query.get("id"):
            raise GapError("shipping query must carry an id")
        body: dict[str, Any] = {
            "shipping_query_id": str(query["id"])}
        if options:
            opts = []
            for opt in options:
                if not isinstance(opt, dict):
                    raise GapError("shipping option must be an object")
                opts.append({
                    "id": require_text(opt.get("id"), "option id",
                                       max_len=64),
                    "title": require_text(opt.get("title"),
                                          "option title", max_len=64),
                    "prices": _prices(opt.get("prices"))})
            body.update(ok=True, shipping_options=opts)
        else:
            body.update(ok=False, error_message=require_text(
                error_message or "shipping is not available",
                "error_message", max_len=200))
        resp = _result(self.transport.request("answerShippingQuery",
                                              body))
        return {"ok": resp.get("ok") is not False,
                "answered_ok": body["ok"]}

    def answer_pre_checkout(self, query: Any) -> dict[str, Any]:
        """Approve only a checkout matching an invoice this
        service issued (payload + currency + amount); anything
        else is refused by name inside Telegram's 10s window."""
        if not isinstance(query, dict) or not query.get("id"):
            raise GapError("pre-checkout query must carry an id")
        payload = str(query.get("invoice_payload") or "")
        expected = self._expected.get(payload)
        reason = ""
        if expected is None:
            reason = "unknown invoice payload"
        elif str(query.get("currency") or "") != expected["currency"]:
            reason = "currency mismatch"
        elif _count(query.get("total_amount")) is None or \
                int(query["total_amount"]) < expected["total_amount"]:
            # tips/shipping may raise the total; never below base
            reason = "amount below invoice total"
        body: dict[str, Any] = {
            "pre_checkout_query_id": str(query["id"]),
            "ok": not reason}
        if reason:
            body["error_message"] = (
                f"Devon cannot approve this payment: {reason}")
        resp = _result(self.transport.request(
            "answerPreCheckoutQuery", body))
        return {"ok": resp.get("ok") is not False,
                "approved": not reason, "reason": reason or None}

    # ---------------------------------------------- business connection
    def note_business_connection(self, conn: Any) -> Optional[dict[str, Any]]:
        """Intake leg: record a business_connection update."""
        parsed = parse_business_connection(conn)
        if parsed is not None:
            self._connections[parsed["id"]] = parsed
        return parsed

    def fetch_business_connection(
            self, business_connection_id: str) -> dict[str, Any]:
        cid = require_text(business_connection_id,
                           "business_connection_id", max_len=256)
        resp = _result(self.transport.request(
            "getBusinessConnection",
            {"business_connection_id": cid}))
        parsed = parse_business_connection(resp)
        if parsed is None:
            return {"ok": False, "connection": None,
                    "error": "no business connection in reply"}
        self._connections[parsed["id"]] = parsed
        return {"ok": True, "connection": parsed}

    def _connection(self, cid: str, right: str) -> dict[str, Any]:
        conn = self._connections.get(cid)
        if conn is None:
            raise GapError(
                f"unknown business connection {cid!r}: fetch or "
                "note it first so rights are known before acting")
        if not conn["is_enabled"]:
            raise GapError("business connection is disabled")
        if right and not conn["rights"].get(right):
            raise GapError(
                f"business connection lacks the {right} right; "
                "the account owner grants it in bot settings")
        return conn

    def reply_as_business(self, business_connection_id: str,
                          chat_id: Any, text: str) -> dict[str, Any]:
        """sendMessage on behalf of the business account, gated
        on the can_reply right -- never a bot-voice fallback."""
        cid = require_text(business_connection_id,
                           "business_connection_id", max_len=256)
        self._connection(cid, "can_reply")
        resp = self.transport.request("sendMessage", {
            "business_connection_id": cid,
            "chat_id": require_id(chat_id, "chat_id"),
            "text": require_text(text, "text")})
        mid = response_id(resp)
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "as_business": True}

    def read_business_message(self, business_connection_id: str,
                              chat_id: Any,
                              message_id: Any) -> dict[str, Any]:
        cid = require_text(business_connection_id,
                           "business_connection_id", max_len=256)
        self._connection(cid, "can_read_messages")
        resp = _result(self.transport.request(
            "readBusinessMessage", {
                "business_connection_id": cid,
                "chat_id": require_id(chat_id, "chat_id"),
                "message_id": _int(message_id, "message_id",
                                   lo=1, hi=10 ** 12)}))
        return {"ok": resp.get("ok") is not False}

    def delete_business_messages(self, business_connection_id: str,
                                 message_ids: Any) -> dict[str, Any]:
        cid = require_text(business_connection_id,
                           "business_connection_id", max_len=256)
        self._connection(cid, "can_delete_sent_messages")
        if not isinstance(message_ids, (list, tuple)) \
                or not 1 <= len(message_ids) <= 100:
            raise GapError("message_ids must hold 1..100 ids")
        ids = [_int(m, "message_id", lo=1, hi=10 ** 12)
               for m in message_ids]
        resp = _result(self.transport.request(
            "deleteBusinessMessages", {
                "business_connection_id": cid, "message_ids": ids}))
        return {"ok": resp.get("ok") is not False,
                "deleted": len(ids)}

    # ---------------------------------------------------- premium gift
    def gift_premium(self, user_id: Any, *, month_count: int,
                     star_count: int, text: str = "",
                     confirm_spend: bool = False) -> dict[str, Any]:
        """giftPremiumSubscription behind the owner-spend guard:
        explicit confirm, a star ceiling, and a ledger entry.
        The price is the caller's stated star_count -- never
        guessed from a table that may drift."""
        months = _int(month_count, "month_count", lo=1, hi=12)
        if months not in (3, 6, 12):
            raise GapError("Premium gifts run 3, 6 or 12 months")
        stars = _int(star_count, "star_count", lo=1,
                     hi=self.max_gift_stars)
        if not confirm_spend:
            raise GapError(
                "gift_premium spends real Stars and needs "
                "confirm_spend=True from the owner")
        body: dict[str, Any] = {
            "user_id": require_id(user_id, "user_id"),
            "month_count": months, "star_count": stars}
        if text:
            body["text"] = require_text(text, "text", max_len=128)
        resp = _result(self.transport.request(
            "giftPremiumSubscription", body))
        ok = resp.get("ok") is not False
        if ok:
            self.ledger.append({"kind": "premium_gift",
                                "user_id": body["user_id"],
                                "month_count": months,
                                "star_count": stars})
        return {"ok": ok, "month_count": months,
                "star_count": stars, "ledgered": ok}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "telegram",
                "features": ["tg.stars_payments", "tg.payments_fiat",
                             "tg.business_connection",
                             "tg.premium_gift"],
                "status": "partial",
                "business_connections": len(self._connections),
                "open_invoices": len(self._expected),
                "ledger": list(self.ledger)}


# ================================================================ Discord

_SNOWFLAKE = re.compile(r"^\d{5,25}$")
_EMOJI_MARKUP = re.compile(r"<(a)?:([A-Za-z0-9_]{2,32}):(\d{5,25})>")
STICKER_FORMATS = {1: "png", 2: "apng", 3: "lottie", 4: "gif"}
PRESENCE_STATUSES = ("online", "idle", "dnd", "invisible")
ACTIVITY_TYPES = {0: "playing", 1: "streaming", 2: "listening",
                  3: "watching", 4: "custom", 5: "competing"}
SEARCH_HAS = ("link", "embed", "file", "video", "image", "sound",
              "sticker")


def _snowflake(value: Any, name: str) -> str:
    text = require_id(value, name)
    if not _SNOWFLAKE.match(text):
        raise GapError(f"{name} must be a Discord snowflake id")
    return text


def custom_emoji_markup(name: str, emoji_id: Any, *,
                        animated: bool = False) -> str:
    """``<:name:id>`` / ``<a:name:id>`` send markup, validated."""
    clean = require_text(name, "emoji name", max_len=32)
    if not re.fullmatch(r"[A-Za-z0-9_]{2,32}", clean):
        raise GapError("emoji name must be 2..32 word characters")
    return (f"<{'a' if animated else ''}:{clean}:"
            f"{_snowflake(emoji_id, 'emoji_id')}>")


def parse_custom_emoji_markup(text: Any) -> list[dict[str, Any]]:
    """Every custom-emoji markup in a message, in order."""
    if not isinstance(text, str):
        return []
    return [{"name": m.group(2), "id": m.group(3),
             "animated": bool(m.group(1))}
            for m in _EMOJI_MARKUP.finditer(text)]


def parse_sticker_items(message: Any) -> list[dict[str, Any]]:
    """Intake leg: sticker_items on a received message.  A plain
    attachment is never upgraded to a sticker."""
    if not isinstance(message, dict):
        return []
    out = []
    for item in (message.get("sticker_items") or []):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        out.append({
            "id": str(item["id"]),
            "name": str(item.get("name") or ""),
            "format": STICKER_FORMATS.get(item.get("format_type"),
                                          "unknown")})
    return out


def parse_forward_snapshot(message: Any) -> Optional[dict[str, Any]]:
    """Intake leg: a native forward's message_snapshots +
    type-1 reference.  Ordinary messages (and copy-forwards,
    which carry neither) return None -- never upgraded."""
    if not isinstance(message, dict):
        return None
    ref = message.get("message_reference") or {}
    snapshots = message.get("message_snapshots") or []
    if ref.get("type") != 1 and not snapshots:
        return None
    snap = {}
    if snapshots and isinstance(snapshots[0], dict):
        snap = snapshots[0].get("message") or {}
    return {
        "kind": "native_forward",
        "source_message_id": str(ref.get("message_id") or ""),
        "source_channel_id": str(ref.get("channel_id") or ""),
        "source_guild_id": str(ref.get("guild_id") or ""),
        "snapshot_content": str(snap.get("content") or ""),
        "snapshot_author_id": str(
            (snap.get("author") or {}).get("id") or ""),
        "snapshot_timestamp": snap.get("timestamp"),
    }


def presence_payload(*, status: str = "online",
                     custom_status: str = "",
                     activity: Optional[dict[str, Any]] = None,
                     since_ms: Optional[int] = None,
                     afk: bool = False) -> dict[str, Any]:
    """Gateway op-3 presence update, incl. custom status
    (activity type 4, name "Custom Status", state = the text)."""
    st = require_text(status, "status", max_len=16).lower()
    if st not in PRESENCE_STATUSES:
        raise GapError(f"status must be one of {PRESENCE_STATUSES}")
    activities: list[dict[str, Any]] = []
    if custom_status:
        activities.append({
            "name": "Custom Status", "type": 4,
            "state": require_text(custom_status, "custom_status",
                                  max_len=128)})
    if activity is not None:
        if not isinstance(activity, dict):
            raise GapError("activity must be an object")
        atype = _int(activity.get("type"), "activity type",
                     lo=0, hi=5)
        row = {"name": require_text(activity.get("name"),
                                    "activity name", max_len=128),
               "type": atype}
        if atype == 1:      # streaming needs a url
            url = require_text(activity.get("url"), "stream url",
                               max_len=512)
            if not url.startswith("https://"):
                raise GapError("stream url must be https")
            row["url"] = url
        if activity.get("state"):
            row["state"] = require_text(activity["state"],
                                        "activity state",
                                        max_len=128)
        activities.append(row)
    if since_ms is not None:
        _int(since_ms, "since_ms", lo=0, hi=10 ** 15)
    return {"op": 3, "d": {"since": since_ms,
                           "activities": activities,
                           "status": st, "afk": bool(afk)}}


def parse_presence_update(event: Any) -> Optional[dict[str, Any]]:
    """PRESENCE_UPDATE dispatch -> normalized record."""
    if not isinstance(event, dict):
        return None
    user = event.get("user") or {}
    if not user.get("id") or not event.get("status"):
        return None
    acts = []
    for act in (event.get("activities") or []):
        if isinstance(act, dict):
            acts.append({
                "name": str(act.get("name") or ""),
                "type": ACTIVITY_TYPES.get(act.get("type"),
                                           "unknown"),
                "state": str(act.get("state") or "")})
    return {"user_id": str(user["id"]),
            "guild_id": str(event.get("guild_id") or ""),
            "status": str(event["status"]),
            "activities": acts,
            "custom_status": next(
                (a["state"] for a in acts
                 if a["type"] == "custom"), "")}


def parse_search_results(resp: Any) -> dict[str, Any]:
    """Guild search response: hit rows are the first message of
    each context group; the indexing state is surfaced, so a
    202-style answer never reads as "no results"."""
    data = _result(resp)
    hits = []
    for group in (data.get("messages") or []):
        if isinstance(group, list) and group \
                and isinstance(group[0], dict):
            msg = group[0]
            hits.append({
                "id": str(msg.get("id") or ""),
                "channel_id": str(msg.get("channel_id") or ""),
                "author_id": str(
                    (msg.get("author") or {}).get("id") or ""),
                "content": str(msg.get("content") or ""),
                "timestamp": msg.get("timestamp"),
                "context_size": len(group)})
    indexing = bool(data.get("doing_deep_historical_index"))
    return {"total_results": _count(data.get("total_results")),
            "hits": hits, "indexing": indexing,
            "documents_indexed": _count(
                data.get("documents_indexed")),
            "complete": not indexing}


class DiscordNextService:
    """dc.stickers_emoji + dc.forward + dc.presence_status +
    dc.history_search on the bot route (REST shapes; presence is
    the gateway leg, named as such)."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 application_id: str = "",
                 bot_token_ref: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.application_id = application_id
        self.bot_token_ref = bot_token_ref
        self.presence: Optional[dict[str, Any]] = None

    # ------------------------------------------------ stickers & emoji
    def list_guild_emojis(self, guild_id: Any) -> dict[str, Any]:
        gid = _snowflake(guild_id, "guild_id")
        resp = self.transport.request(
            f"GET /guilds/{gid}/emojis", {"guild_id": gid})
        rows = resp.get("result") if isinstance(resp, dict) else None
        if not isinstance(rows, list):
            rows = resp.get("emojis") if isinstance(resp, dict) else []
        emojis = [{"id": str(e["id"]), "name": str(e.get("name") or ""),
                   "animated": bool(e.get("animated")),
                   "available": bool(e.get("available", True)),
                   "markup": custom_emoji_markup(
                       str(e.get("name") or "emoji"), e["id"],
                       animated=bool(e.get("animated")))}
                  for e in (rows or [])
                  if isinstance(e, dict) and e.get("id")
                  and re.fullmatch(r"[A-Za-z0-9_]{2,32}",
                                   str(e.get("name") or ""))]
        return {"ok": True, "guild_id": gid, "emojis": emojis,
                "count": len(emojis)}

    def list_guild_stickers(self, guild_id: Any) -> dict[str, Any]:
        gid = _snowflake(guild_id, "guild_id")
        resp = self.transport.request(
            f"GET /guilds/{gid}/stickers", {"guild_id": gid})
        rows = resp.get("result") if isinstance(resp, dict) else None
        if not isinstance(rows, list):
            rows = resp.get("stickers") if isinstance(resp, dict) \
                else []
        stickers = [{"id": str(s["id"]),
                     "name": str(s.get("name") or ""),
                     "format": STICKER_FORMATS.get(
                         s.get("format_type"), "unknown"),
                     "available": bool(s.get("available", True)),
                     "tags": str(s.get("tags") or "")}
                    for s in (rows or [])
                    if isinstance(s, dict) and s.get("id")]
        return {"ok": True, "guild_id": gid, "stickers": stickers,
                "count": len(stickers)}

    def send_stickers(self, channel_id: Any, sticker_ids: Any, *,
                      content: str = "") -> dict[str, Any]:
        """Native sticker send: 1..3 sticker_ids on one message."""
        cid = _snowflake(channel_id, "channel_id")
        if not isinstance(sticker_ids, (list, tuple)) \
                or not 1 <= len(sticker_ids) <= 3:
            raise GapError("a message carries 1..3 stickers")
        ids = [_snowflake(s, "sticker_id") for s in sticker_ids]
        if len(set(ids)) != len(ids):
            raise GapError("duplicate sticker ids")
        body: dict[str, Any] = {"sticker_ids": ids}
        if content:
            body["content"] = require_text(content, "content",
                                           max_len=2000)
        resp = self.transport.request(
            f"POST /channels/{cid}/messages", body)
        mid = response_id(resp)
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "sticker_ids": ids}

    def send_custom_emoji(self, channel_id: Any, name: str,
                          emoji_id: Any, *, animated: bool = False,
                          text: str = "") -> dict[str, Any]:
        cid = _snowflake(channel_id, "channel_id")
        markup = custom_emoji_markup(name, emoji_id,
                                     animated=animated)
        content = f"{text} {markup}".strip() if text else markup
        resp = self.transport.request(
            f"POST /channels/{cid}/messages",
            {"content": require_text(content, "content",
                                     max_len=2000)})
        mid = response_id(resp)
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "markup": markup}

    # ---------------------------------------------------------- forward
    def forward_message(self, channel_id: Any, *,
                        source_channel_id: Any,
                        source_message_id: Any,
                        source_guild_id: Any = None) -> dict[str, Any]:
        """Native forward: message_reference type 1.  If the live
        route refuses this shape the refusal is the result --
        callers fall back to the labelled copy-forward below,
        never a silent relabel."""
        cid = _snowflake(channel_id, "channel_id")
        ref: dict[str, Any] = {
            "type": 1,
            "message_id": _snowflake(source_message_id, "message_id"),
            "channel_id": _snowflake(source_channel_id,
                                     "source_channel_id")}
        if source_guild_id is not None:
            ref["guild_id"] = _snowflake(source_guild_id, "guild_id")
        resp = self.transport.request(
            f"POST /channels/{cid}/messages",
            {"message_reference": ref})
        data = _result(resp)
        if data.get("ok") is False:
            return {"ok": False, "native_forward": False,
                    "error": str(data.get("error") or
                                 "forward refused"),
                    "fallback": "copy_forward"}
        mid = response_id(resp)
        return {"ok": mid is not None, "proven": mid is not None,
                "message_id": mid, "native_forward": True,
                "reference": ref}

    @staticmethod
    def copy_forward_plan(source: Any) -> dict[str, Any]:
        """The labelled equivalent: repost content with
        attribution.  ``native_forward`` is False by construction."""
        if not isinstance(source, dict) or not source.get("id"):
            raise GapError("copy-forward needs a source message")
        author = (source.get("author") or {}).get("username") or ""
        content = str(source.get("content") or "")
        header = f"Forwarded from {author}" if author else "Forwarded"
        return {"native_forward": False, "kind": "copy_forward",
                "content": f"{header}:\n{content}"[:2000],
                "source_message_id": str(source["id"])}

    # --------------------------------------------------------- presence
    def set_presence(self, *, status: str = "online",
                     custom_status: str = "",
                     activity: Optional[dict[str, Any]] = None,
                     afk: bool = False,
                     owner_controlled: bool = False) -> dict[str, Any]:
        """Queue a gateway presence update.  Owner-controlled:
        Devon never changes the account's visible status on its
        own initiative.  The gateway leg itself is the partial
        remainder -- the payload is exact, the binding is owed."""
        if not owner_controlled:
            raise GapError(
                "set_presence needs owner_controlled=True: presence "
                "is the owner's visible status")
        payload = presence_payload(status=status,
                                   custom_status=custom_status,
                                   activity=activity, afk=afk)
        resp = _result(self.transport.request(
            "gateway op3 presence_update", payload))
        self.presence = payload["d"]
        return {"ok": resp.get("ok") is not False,
                "gateway_leg_bound": bool(
                    resp.get("gateway_leg_bound")),
                "presence": payload["d"]}

    # --------------------------------------------------- history/search
    def search_guild_messages(
            self, guild_id: Any, *, content: str = "",
            author_ids: Any = None, channel_ids: Any = None,
            has: Any = None, pinned: Optional[bool] = None,
            before: Any = None, after: Any = None,
            sort_by: str = "timestamp", sort_order: str = "desc",
            limit: int = 25, offset: int = 0) -> dict[str, Any]:
        gid = _snowflake(guild_id, "guild_id")
        params: dict[str, Any] = {
            "limit": _int(limit, "limit", lo=1, hi=25),
            "offset": _int(offset, "offset", lo=0, hi=9975)}
        if content:
            params["content"] = require_text(content, "content",
                                             max_len=1024)
        for key, values in (("author_id", author_ids),
                            ("channel_id", channel_ids)):
            if values:
                params[key] = [_snowflake(v, key) for v in values]
        if has:
            kinds = [require_text(h, "has", max_len=16).lower()
                     for h in has]
            bad = [h for h in kinds if h not in SEARCH_HAS]
            if bad:
                raise GapError(f"has must be among {SEARCH_HAS}")
            params["has"] = kinds
        if pinned is not None:
            params["pinned"] = bool(pinned)
        if before is not None:
            params["before"] = _snowflake(before, "before")
        if after is not None:
            params["after"] = _snowflake(after, "after")
        if sort_by not in ("timestamp", "relevance"):
            raise GapError("sort_by must be timestamp or relevance")
        if sort_order not in ("asc", "desc"):
            raise GapError("sort_order must be asc or desc")
        params["sort_by"], params["sort_order"] = sort_by, sort_order
        if not any(k in params for k in
                   ("content", "author_id", "channel_id", "has",
                    "pinned", "before", "after")):
            raise GapError(
                "search needs at least one filter; an unfiltered "
                "guild dump is history paging, not search")
        resp = self.transport.request(
            f"GET /guilds/{gid}/messages/search", params)
        out = parse_search_results(resp)
        return {"ok": True, "guild_id": gid, **out}

    def channel_history(self, channel_id: Any, *, limit: int = 50,
                        before: Any = None, after: Any = None,
                        around: Any = None) -> dict[str, Any]:
        """History paging beside search: before/after/around are
        mutually exclusive cursors, as the platform enforces."""
        cid = _snowflake(channel_id, "channel_id")
        cursors = {k: v for k, v in (("before", before),
                                     ("after", after),
                                     ("around", around))
                   if v is not None}
        if len(cursors) > 1:
            raise GapError(
                "before/after/around are mutually exclusive")
        params: dict[str, Any] = {
            "limit": _int(limit, "limit", lo=1, hi=100)}
        for key, value in cursors.items():
            params[key] = _snowflake(value, key)
        resp = self.transport.request(
            f"GET /channels/{cid}/messages", params)
        rows = resp.get("result") if isinstance(resp, dict) else None
        if not isinstance(rows, list):
            rows = resp.get("messages") if isinstance(resp, dict) \
                else []
        messages = [{"id": str(m["id"]),
                     "author_id": str(
                         (m.get("author") or {}).get("id") or ""),
                     "content": str(m.get("content") or ""),
                     "timestamp": m.get("timestamp")}
                    for m in (rows or [])
                    if isinstance(m, dict) and m.get("id")]
        return {"ok": True, "channel_id": cid,
                "messages": messages, "count": len(messages),
                "cursor": next(iter(cursors), None)}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "discord",
                "features": ["dc.stickers_emoji", "dc.forward",
                             "dc.presence_status",
                             "dc.history_search"],
                "status": "partial", "presence": self.presence}


# ================================================================ wiring

@dataclass
class NextServices:
    """The three next-ten departments over one transport pool.

    ``build_next_services`` is the owned-scope wiring: it accepts
    the transport-seams pool duck-typed (``gap_transport(platform)``)
    or an explicit platform -> transport mapping, and defaults to
    fake transports.  Registering these rows in the pool's
    ``GAP_WIRING`` / bridge-verb translation lives outside
    ``platform_gaps`` and stays named as integrator work; the rows
    remain ``partial`` either way.
    """

    whatsapp: Optional[WhatsAppNextService] = None
    telegram: Optional[TelegramNextService] = None
    discord: Optional[DiscordNextService] = None
    wiring: tuple[NextWiring, ...] = NEXT_WIRING
    missing_platforms: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {
            "missing_platforms": list(self.missing_platforms),
            "wiring": [{"feature": w.feature_id,
                        "platform": w.platform,
                        "methods": list(w.methods),
                        "status": w.status,
                        "why_partial": NEXT_FEATURES[w.feature_id][0],
                        "live_owed": w.live_owed}
                       for w in self.wiring]}


def build_next_services(
        pool: Any = None, *,
        transports: Optional[Mapping[str, GapTransport]] = None,
        partial: bool = False) -> NextServices:
    """Construct the departments; fake by default, no traffic.

    With a pool/mapping missing a platform: ``partial=True``
    constructs what exists and names the rest, otherwise refuse.
    """
    resolved: dict[str, GapTransport] = {}
    if transports is not None:
        resolved = dict(transports)
    elif pool is not None:
        gap_transport = getattr(pool, "gap_transport", None)
        if gap_transport is None:
            raise GapError(
                "pool must expose gap_transport(platform) "
                "(transport-seams pool shape)")
        present = getattr(pool, "transports", None)
        platforms = ("whatsapp", "telegram", "discord")
        if isinstance(present, Mapping):
            route_platform = {"wa": "whatsapp", "tg": "telegram",
                              "discord": "discord"}
            have = {route_platform.get(str(r).split("-")[0])
                    for r in present}
            platforms = tuple(p for p in platforms if p in have)
        for platform in platforms:
            resolved[platform] = gap_transport(platform)
    else:
        resolved = {p: FakeTransport()
                    for p in ("whatsapp", "telegram", "discord")}
    missing = tuple(p for p in ("whatsapp", "telegram", "discord")
                    if p not in resolved)
    if missing and not partial:
        raise GapError(
            "next-ten services need a transport per platform; "
            "missing: " + ", ".join(missing)
            + " (pass partial=True to construct what exists)")
    return NextServices(
        whatsapp=(WhatsAppNextService(resolved["whatsapp"])
                  if "whatsapp" in resolved else None),
        telegram=(TelegramNextService(resolved["telegram"])
                  if "telegram" in resolved else None),
        discord=(DiscordNextService(resolved["discord"])
                 if "discord" in resolved else None),
        missing_platforms=missing)
