"""WhatsApp gap department (wave 26): business quick replies,
away/greeting automation, live location, group events, catalog
cart/orders, voice-note speed.

Bridge-shaped payloads over the shared fake-able transport
(``wa.*`` verbs a Baileys/whatsmeow leg would implement).  State that
must survive a restart in production (saved replies, automation
config, event rosters, carts) lives in plain dicts here so a store
leg can persist ``snapshot()`` verbatim; nothing claims native
app-state sync until a bridge leg proves it live.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .common import (FakeTransport, GapError, GapTransport, require_coords,
                     require_id, require_text, response_id)

__all__ = ["WhatsAppGapService", "SavedReply", "BusinessAutomation",
           "LiveLocationSession", "GroupEvent", "Cart", "Order",
           "voice_speed_plan", "FakeTransport"]

_SHORTCUT = re.compile(r"^/[a-z0-9][a-z0-9_-]{0,30}$")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
MAX_LIVE_LOCATION_S = 8 * 3600          # WhatsApp's longest share window
RSVP_STATES = ("going", "maybe", "declined")
ORDER_FLOW = ("pending", "confirmed", "preparing", "shipped",
              "delivered", "cancelled")


@dataclass
class SavedReply:
    """One business quick reply (saved_repl): ``/shortcut`` -> body."""
    shortcut: str
    body: str
    keywords: tuple[str, ...] = ()

    def render(self, variables: Optional[dict[str, Any]] = None) -> str:
        variables = variables or {}
        missing = [n for n in _PLACEHOLDER.findall(self.body)
                   if n not in variables]
        if missing:
            raise GapError(f"saved reply {self.shortcut} needs "
                           f"variables: {', '.join(sorted(set(missing)))}")
        return _PLACEHOLDER.sub(lambda m: str(variables[m.group(1)]),
                                self.body)


@dataclass
class BusinessAutomation:
    """Away/greeting automation config (business hours in UTC offset)."""
    greeting_message: str = ""
    away_message: str = ""
    open_hour: int = 9                  # local, inclusive
    close_hour: int = 17                # local, exclusive
    utc_offset_minutes: int = 0
    cooldown_s: float = 6 * 3600        # per-chat auto-reply cooldown
    greeting_only_first_contact: bool = True

    def __post_init__(self) -> None:
        for name in ("open_hour", "close_hour"):
            if not 0 <= getattr(self, name) <= 24:
                raise GapError(f"{name} must be in [0, 24]")
        if self.open_hour == self.close_hour:
            raise GapError("open_hour == close_hour is ambiguous; "
                           "use 0..24 for always-open")

    def is_open(self, now: float) -> bool:
        local = time.gmtime(now + self.utc_offset_minutes * 60)
        hour = local.tm_hour
        if self.open_hour < self.close_hour:
            return self.open_hour <= hour < self.close_hour
        return hour >= self.open_hour or hour < self.close_hour  # overnight


@dataclass
class LiveLocationSession:
    session_id: str
    chat_id: str
    latitude: float
    longitude: float
    started_at: float
    expires_at: float
    stopped: bool = False
    updates: int = 0

    def active(self, now: float) -> bool:
        return not self.stopped and now < self.expires_at


@dataclass
class GroupEvent:
    event_id: str
    group_id: str
    title: str
    starts_at: float
    ends_at: Optional[float] = None
    location: str = ""
    description: str = ""
    cancelled: bool = False
    rsvps: dict[str, str] = field(default_factory=dict)

    def roster(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {s: [] for s in RSVP_STATES}
        for user, state in sorted(self.rsvps.items()):
            out[state].append(user)
        return out


@dataclass
class Cart:
    chat_id: str
    currency: str = "USD"
    items: dict[str, dict[str, Any]] = field(default_factory=dict)

    def add(self, product_id: str, title: str, unit_price_minor: int,
            quantity: int = 1) -> None:
        product_id = require_id(product_id, "product_id")
        if unit_price_minor < 0 or quantity < 1:
            raise GapError("price must be >= 0 and quantity >= 1")
        item = self.items.setdefault(
            product_id, {"product_id": product_id,
                         "title": require_text(title, "title", max_len=200),
                         "unit_price_minor": int(unit_price_minor),
                         "quantity": 0})
        item["quantity"] += int(quantity)

    def total_minor(self) -> int:
        return sum(i["unit_price_minor"] * i["quantity"]
                   for i in self.items.values())


@dataclass
class Order:
    order_id: str
    chat_id: str
    items: list[dict[str, Any]]
    total_minor: int
    currency: str
    status: str = "pending"
    note: str = ""

    def advance(self, status: str) -> None:
        if status not in ORDER_FLOW:
            raise GapError(f"unknown order status {status!r}")
        if self.status in ("delivered", "cancelled"):
            raise GapError(f"order {self.order_id} is {self.status} (final)")
        if status != "cancelled" and \
                ORDER_FLOW.index(status) < ORDER_FLOW.index(self.status):
            raise GapError(f"order cannot move {self.status} -> {status}")
        self.status = status


def voice_speed_plan(duration_s: float, speed: float) -> dict[str, Any]:
    """Devon-side voice-note playback speed: an ffmpeg atempo re-encode
    plan (native 1.5x/2x is viewer-side; this is the honest equivalent,
    delivered as a new note).  Returns argv, never executes it."""
    if duration_s <= 0:
        raise GapError("duration_s must be positive")
    if speed not in (1.0, 1.5, 2.0):
        raise GapError("voice speed must be one of 1.0, 1.5, 2.0 "
                       "(WhatsApp's viewer speeds)")
    # atempo accepts [0.5, 2.0] per stage; chain stages if ever widened.
    stages, remaining = [], speed
    while remaining > 2.0:
        stages.append(2.0)
        remaining /= 2.0
    stages.append(remaining)
    filt = ",".join(f"atempo={s:g}" for s in stages)
    return {"speed": speed, "atempo_filter": filt,
            "expected_duration_s": duration_s / speed,
            "ffmpeg_argv": ["ffmpeg", "-i", "{input}", "-filter:a", filt,
                            "-vn", "{output}"]}


class WhatsAppGapService:
    """One department, six formerly-gap features, one transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None) -> None:
        self.transport = transport or FakeTransport()
        self.saved_replies: dict[str, SavedReply] = {}
        self.automation = BusinessAutomation()
        self._auto_last: dict[str, float] = {}
        self._greeted: set[str] = set()
        self.live_sessions: dict[str, LiveLocationSession] = {}
        self.events: dict[str, GroupEvent] = {}
        self.carts: dict[str, Cart] = {}
        self.orders: dict[str, Order] = {}
        self._seq = 0

    def _next(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    # ------------------------------------------ business quick replies
    def create_saved_reply(self, shortcut: str, body: str,
                           keywords: tuple[str, ...] = ()) -> SavedReply:
        shortcut = require_text(shortcut, "shortcut", max_len=32).lower()
        if not shortcut.startswith("/"):
            shortcut = "/" + shortcut
        if not _SHORTCUT.match(shortcut):
            raise GapError(f"invalid quick-reply shortcut {shortcut!r}")
        reply = SavedReply(shortcut,
                           require_text(body, "body", max_len=1024),
                           tuple(keywords))
        self.saved_replies[shortcut] = reply
        return reply

    def delete_saved_reply(self, shortcut: str) -> bool:
        return self.saved_replies.pop(
            shortcut if shortcut.startswith("/") else "/" + shortcut,
            None) is not None

    def list_saved_replies(self) -> list[SavedReply]:
        return [self.saved_replies[k] for k in sorted(self.saved_replies)]

    def quick_replies_sync_payload(self) -> dict[str, Any]:
        """App-state ``quickReplies`` shape a bridge leg would sync."""
        return {"quickReplies": [
            {"shortcut": r.shortcut, "message": r.body,
             "keywords": list(r.keywords)}
            for r in self.list_saved_replies()]}

    def suggest_saved_replies(self, text: str) -> list[SavedReply]:
        low = text.lower()
        return [r for r in self.list_saved_replies()
                if any(k.lower() in low for k in r.keywords)]

    def send_saved_reply(self, chat_id: str, shortcut: str,
                         variables: Optional[dict[str, Any]] = None
                         ) -> dict[str, Any]:
        key = shortcut if shortcut.startswith("/") else "/" + shortcut
        reply = self.saved_replies.get(key.lower())
        if reply is None:
            raise GapError(f"no saved reply {key!r}")
        text = reply.render(variables)
        resp = self.transport.request(
            "wa.send_text", {"chat_id": require_id(chat_id, "chat_id"),
                             "text": text, "saved_reply": reply.shortcut})
        return {"message_id": response_id(resp), "text": text}

    # --------------------------------------- away / greeting automation
    def configure_automation(self, **kwargs: Any) -> BusinessAutomation:
        self.automation = BusinessAutomation(**kwargs)
        return self.automation

    def decide_auto_reply(self, chat_id: str, *, now: float,
                          first_contact: bool = False) -> Optional[str]:
        """Which automation text (if any) an inbound message earns.

        Greeting wins for a first contact inside hours; away wins
        outside hours; per-chat cooldown stops reply loops.  Pure
        decision — sending is :meth:`handle_inbound`."""
        cfg = self.automation
        if now - self._auto_last.get(chat_id, -1e18) < cfg.cooldown_s:
            return None
        if not cfg.is_open(now):
            return cfg.away_message or None
        if cfg.greeting_message and (
                first_contact or not cfg.greeting_only_first_contact
                or chat_id not in self._greeted):
            return cfg.greeting_message
        return None

    def handle_inbound(self, chat_id: str, *, now: Optional[float] = None,
                       first_contact: bool = False) -> Optional[str]:
        now = time.time() if now is None else now
        text = self.decide_auto_reply(chat_id, now=now,
                                      first_contact=first_contact)
        if text is None:
            return None
        kind = ("away_message" if text == self.automation.away_message
                and not self.automation.is_open(now)
                else "greeting_message")
        self.transport.request("wa.send_text",
                               {"chat_id": chat_id, "text": text,
                                "automation": kind})
        self._auto_last[chat_id] = now
        self._greeted.add(chat_id)
        return text

    # --------------------------------------------------- live location
    def start_live_location(self, chat_id: str, latitude: float,
                            longitude: float, *, duration_s: float = 3600,
                            now: Optional[float] = None
                            ) -> LiveLocationSession:
        lat, lng = require_coords(latitude, longitude)
        if not 0 < duration_s <= MAX_LIVE_LOCATION_S:
            raise GapError(f"live location duration must be in "
                           f"(0, {MAX_LIVE_LOCATION_S}] seconds")
        now = time.time() if now is None else now
        session = LiveLocationSession(
            self._next("live"), require_id(chat_id, "chat_id"), lat, lng,
            now, now + duration_s)
        resp = self.transport.request("wa.live_location.start", {
            "chat_id": session.chat_id,
            "live_location": {"latitude": lat, "longitude": lng,
                              "duration_s": duration_s,
                              "expires_at": session.expires_at}})
        if response_id(resp):
            session.session_id = response_id(resp)  # type: ignore[assignment]
        self.live_sessions[session.session_id] = session
        return session

    def update_live_location(self, session_id: str, latitude: float,
                             longitude: float, *,
                             now: Optional[float] = None
                             ) -> LiveLocationSession:
        session = self.live_sessions.get(session_id)
        if session is None:
            raise GapError(f"unknown live location session {session_id!r}")
        now = time.time() if now is None else now
        if not session.active(now):
            raise GapError("live location session expired/stopped; "
                           "start a new share instead of reviving it")
        lat, lng = require_coords(latitude, longitude)
        self.transport.request("wa.live_location.update", {
            "chat_id": session.chat_id, "session_id": session_id,
            "live_location": {"latitude": lat, "longitude": lng}})
        session.latitude, session.longitude = lat, lng
        session.updates += 1
        return session

    def stop_live_location(self, session_id: str) -> LiveLocationSession:
        session = self.live_sessions.get(session_id)
        if session is None:
            raise GapError(f"unknown live location session {session_id!r}")
        if not session.stopped:
            self.transport.request("wa.live_location.stop", {
                "chat_id": session.chat_id, "session_id": session_id})
            session.stopped = True
        return session

    def expire_live_locations(self, now: float) -> list[str]:
        """Honest stop for sessions past expiry (no zombie shares)."""
        expired = [s.session_id for s in self.live_sessions.values()
                   if not s.stopped and now >= s.expires_at]
        for sid in expired:
            self.stop_live_location(sid)
        return expired

    # ----------------------------------------------------- group events
    def create_event(self, group_id: str, title: str, starts_at: float, *,
                     ends_at: Optional[float] = None, location: str = "",
                     description: str = "") -> GroupEvent:
        if ends_at is not None and ends_at <= starts_at:
            raise GapError("event ends_at must be after starts_at")
        event = GroupEvent(self._next("event"),
                           require_id(group_id, "group_id"),
                           require_text(title, "title", max_len=200),
                           float(starts_at), ends_at, location, description)
        resp = self.transport.request("wa.group_event.create", {
            "group_id": event.group_id,
            "event_message": {"title": event.title,
                              "starts_at": event.starts_at,
                              "ends_at": event.ends_at,
                              "location": location,
                              "description": description}})
        if response_id(resp):
            event.event_id = response_id(resp)  # type: ignore[assignment]
        self.events[event.event_id] = event
        return event

    def rsvp_event(self, event_id: str, user_id: str, state: str,
                   *, now: Optional[float] = None) -> GroupEvent:
        event = self.events.get(event_id)
        if event is None:
            raise GapError(f"unknown group_event {event_id!r}")
        if event.cancelled:
            raise GapError("cannot RSVP to a cancelled event")
        if state not in RSVP_STATES:
            raise GapError(f"RSVP state must be one of {RSVP_STATES}")
        if now is not None and now > (event.ends_at or event.starts_at):
            raise GapError("event already ended; RSVP closed")
        self.transport.request("wa.group_event.rsvp", {
            "group_id": event.group_id, "event_id": event_id,
            "user_id": require_id(user_id, "user_id"), "state": state})
        event.rsvps[user_id] = state
        return event

    def cancel_event(self, event_id: str) -> GroupEvent:
        event = self.events.get(event_id)
        if event is None:
            raise GapError(f"unknown group_event {event_id!r}")
        if not event.cancelled:
            self.transport.request("wa.group_event.cancel", {
                "group_id": event.group_id, "event_id": event_id})
            event.cancelled = True
        return event

    # ---------------------------------------------- catalog cart / orders
    def cart_for(self, chat_id: str, currency: str = "USD") -> Cart:
        return self.carts.setdefault(require_id(chat_id, "chat_id"),
                                     Cart(chat_id, currency))

    def checkout_cart(self, chat_id: str, note: str = "") -> Order:
        cart = self.carts.get(chat_id)
        if cart is None or not cart.items:
            raise GapError("cannot check out an empty cart")
        order = Order(self._next("order"), chat_id,
                      [dict(i) for i in cart.items.values()],
                      cart.total_minor(), cart.currency, note=note)
        resp = self.transport.request("wa.order_message.send", {
            "chat_id": chat_id,
            "order_message": {"items": order.items,
                              "total_minor": order.total_minor,
                              "currency": order.currency, "note": note}})
        if response_id(resp):
            order.order_id = response_id(resp)  # type: ignore[assignment]
        self.orders[order.order_id] = order
        cart.items.clear()
        return order

    def parse_order_message(self, chat_id: str,
                            payload: dict[str, Any]) -> Order:
        """Inbound catalog order intake (bridge order_message shape)."""
        items = payload.get("items") or []
        if not items:
            raise GapError("order_message carries no items")
        cart = Cart(chat_id, payload.get("currency", "USD"))
        for item in items:
            cart.add(item["product_id"], item.get("title", item["product_id"]),
                     int(item["unit_price_minor"]),
                     int(item.get("quantity", 1)))
        order = Order(str(payload.get("order_id") or self._next("order")),
                      chat_id, [dict(i) for i in cart.items.values()],
                      cart.total_minor(), cart.currency,
                      note=str(payload.get("note", "")))
        self.orders[order.order_id] = order
        return order

    def update_order_status(self, order_id: str, status: str) -> Order:
        order = self.orders.get(order_id)
        if order is None:
            raise GapError(f"unknown order {order_id!r}")
        order.advance(status)
        self.transport.request("wa.order_message.status", {
            "chat_id": order.chat_id, "order_id": order_id,
            "status": status})
        return order

    # ------------------------------------------------------------ misc
    def snapshot(self) -> dict[str, Any]:
        return {"saved_replies": [vars(r) for r in self.list_saved_replies()],
                "events": {k: {**vars(v)} for k, v in self.events.items()},
                "orders": {k: {**vars(v)} for k, v in self.orders.items()}}
