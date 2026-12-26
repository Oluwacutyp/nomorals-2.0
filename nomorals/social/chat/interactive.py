"""Native WhatsApp interactive buttons, properly (wave 28, builder F).

Stephanie's report: living-world-style groups have tappable WhatsApp
buttons; Devon did not — not on the arena/economy menus members
actually see.  The bridges could already send ONE shape (NativeFlow
``quick_reply``, <=3, plus a <=10-row ListMessage) for keyboards
authored as ``(label, command)`` pairs, and taps re-entered as
``"/" + id`` text.  Everything else was missing: CTA url/call/copy,
native-flow single/multi select, date/time, address and payment
buttons, a typed spec layer, and — the part that makes buttons safe
in public multi-tenant groups — tap binding.

This module is that layer.  One declared spec renders per route:

* **Baileys / whatsmeow** — ``interactiveMessage`` +
  ``nativeFlowMessage`` button specs (``name`` + ``buttonParamsJson``)
  and ``listMessage`` specs, as pure dicts a bridge/fake transport
  executes.  The existing bridge keyboard verb still only accepts
  ``[[label, command]]`` rows, so :func:`bridge_buttons` also emits
  that legacy row form for quick-reply/list actions (the shape that
  can ride the live send path today); CTA/native-flow kinds need a
  bridge ``interactive`` verb — named as proof/verb owed, never
  faked as sent.
* **Cloud API** — the official ``type: interactive`` payload
  (reply buttons / list / cta_url).  Kinds Cloud cannot author
  degrade to the numbered fallback, named.
* **Telegram** — inline keyboard parity from the same spec
  (callback_data = the bound wire id, inside the 64-byte budget;
  cta_url = url button; call/copy/date/address/payment degrade
  honestly per the cell matrix).
* **Fallback** — every render carries numbered text; a route that
  cannot render buttons loses nothing: replying with the number
  dispatches the same action through the same binding/dedupe path.

Binding laws (public-first, multi-tenant):

* A spec is **registered** before sending, bound to
  ``(tenant, room, member)`` with an expiry.  The wire id on every
  button is ``ix:<token>:<action>`` — the token is unguessable and
  the registry, not the payload, is the authority on what a tap
  means (command + args come from the registration, never from
  tap-supplied text).
* A tap from another tenant/room, or (member-scoped) another
  member, is refused by name — taps cannot cross rooms, and one
  member cannot spend another member's menu.
* **Exactly once per tap message id**: the first delivery claims
  ``(tenant, room, message_id)`` atomically; redeliveries replay
  the receipt as ``duplicate`` and never re-dispatch.  A tap with
  no message id is refused — exactly-once cannot be promised
  without one.
* Expiry is enforced at tap time; ``single_use`` registrations are
  consumed by the first accepted tap.
* Honest cells: :data:`INTERACTIVE_CELLS` grades every
  (kind x route) supported/partial/unverified/unsupported with
  evidence.  ``unverified`` renders only on explicit opt-in;
  otherwise the numbered fallback goes out.  No live claim is made
  anywhere in this module — fake transports only in tests.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlparse

__all__ = [
    "InteractiveError", "ButtonKind", "Action", "Section",
    "InteractiveSpec", "quick_reply_message", "cta_message",
    "list_message", "single_select_message", "multi_select_message",
    "date_time_message", "address_message", "payment_message",
    "BoundInteractive", "InteractiveRegistry", "REGISTRY",
    "render_baileys", "render_whatsmeow", "render_cloud",
    "render_telegram", "render_numbered", "bridge_buttons",
    "choose_render", "INTERACTIVE_CELLS", "cell_for", "ROUTES",
    "Tap", "parse_tap", "TapContext", "TapResult", "dispatch_tap",
    "dispatch_numbered", "FakeTransport",
    "WIRE_PREFIX", "DEFAULT_TTL_S", "CALLBACK_PAYLOAD_LIMIT",
    "resolve_wire_action_id", "wire_binding_state",
]

WIRE_PREFIX = "ix"
DEFAULT_TTL_S = 1800.0          # matches the arena menu session
MAX_NATIVE_BUTTONS = 10         # native-flow set ceiling (claim)
MAX_QUICK_REPLY = 3             # rendered quick-reply ceiling
MAX_LIST_ROWS = 10              # list rows TOTAL per message
MAX_BODY = 1024
MAX_LABEL = 25                  # native button display_text budget
MAX_ROW_TITLE = 24
MAX_ROW_DESC = 72
TG_CALLBACK_MAX = 64
#: Signed-payload budget every bound wire id must fit: Telegram's
#: 64-byte callback_data minus the adapter's 17-byte HMAC stamp
#: (``|`` + 16 hex, tgbot_buttons.CALLBACK_PAYLOAD_LIMIT).  A wire
#: id over this budget does not lose one button — actionable()
#: raises and the WHOLE keyboard falls back to numbered text
#: (wave-86 breaker: carnival/masquerade/seasonal child ids >31
#: chars did exactly that).  Long action ids therefore ride by
#: token indirection (``ix:<token>:~<index>``), never inline.
CALLBACK_PAYLOAD_LIMIT = 47
#: Indirection marker: ``~<index>`` names the action by position
#: in the registered spec; the registry is the authority.
_INDIRECT_PREFIX = "~"

ROUTES = ("wa-baileys", "wa-whatsmeow", "wa-cloud", "wa-official",
          "telegram-bot", "telegram-userbot")


class InteractiveError(ValueError):
    pass


class ButtonKind(str, Enum):
    QUICK_REPLY = "quick_reply"
    CTA_URL = "cta_url"
    CTA_CALL = "cta_call"
    CTA_COPY = "cta_copy"
    LIST = "list"
    SINGLE_SELECT = "single_select"
    MULTI_SELECT = "multi_select"
    DATE_TIME = "date_time"
    ADDRESS = "address"
    PAYMENT = "payment"


# Action ids are registration-side names, not wire payload: a
# long id (seasonal_equip_<title slug>) rides by indirection, so
# the cap is a sanity bound, not the callback budget.
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")


@dataclass(frozen=True)
class Action:
    """One tappable action.  ``command``/``args`` are the routing
    target a tap dispatches (from registration, never the wire);
    CTA kinds carry their payload instead and dispatch nothing."""

    id: str
    label: str
    kind: ButtonKind = ButtonKind.QUICK_REPLY
    command: str = ""
    args: tuple[str, ...] = ()
    description: str = ""
    url: str = ""
    phone: str = ""
    copy_text: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not _ID_RE.match(self.id or ""):
            raise InteractiveError(f"bad action id {self.id!r}")
        label = (self.label or "").strip()
        if not label or len(label) > 64:
            raise InteractiveError("action label required (<=64 chars)")
        kind = ButtonKind(self.kind)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "args", tuple(str(a) for a in self.args))
        if kind is ButtonKind.CTA_URL:
            parsed = urlparse(self.url or "")
            if parsed.scheme not in ("https", "http") or not parsed.netloc:
                raise InteractiveError(
                    f"cta_url needs an http(s) url, got {self.url!r}")
        if kind is ButtonKind.CTA_CALL:
            digits = re.sub(r"\D", "", self.phone or "")
            if len(digits) < 7:
                raise InteractiveError("cta_call needs a plausible phone")
            object.__setattr__(self, "phone", "+" + digits)
        if kind is ButtonKind.CTA_COPY and not (self.copy_text or "").strip():
            raise InteractiveError("cta_copy needs copy_text")
        if kind in (ButtonKind.QUICK_REPLY, ButtonKind.LIST,
                    ButtonKind.SINGLE_SELECT, ButtonKind.MULTI_SELECT) \
                and not (self.command or "").strip():
            raise InteractiveError(
                f"{kind.value} action {self.id!r} needs a command to route to")


@dataclass(frozen=True)
class Section:
    title: str
    rows: tuple[Action, ...]


@dataclass(frozen=True)
class InteractiveSpec:
    """A declared interactive message (unbound until registered)."""

    body: str
    form: str = "buttons"       # buttons|list|single_select|multi_select|native_flow
    actions: tuple[Action, ...] = ()
    sections: tuple[Section, ...] = ()
    header: str = ""
    footer: str = ""
    title: str = ""             # list title
    button_text: str = "Choose"  # list / select opener label
    meta: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not (self.body or "").strip():
            raise InteractiveError("body required")
        if len(self.body) > MAX_BODY:
            raise InteractiveError(f"body capped at {MAX_BODY} chars")
        for name in ("header", "footer", "title"):
            if len(getattr(self, name) or "") > 60:
                raise InteractiveError(f"{name} capped at 60 chars")
        if len(self.button_text or "") > 20:
            raise InteractiveError("button_text capped at 20 chars")
        all_actions = self.all_actions()
        if not all_actions:
            raise InteractiveError("at least one action required")
        ids = [a.id for a in all_actions]
        if len(set(ids)) != len(ids):
            raise InteractiveError("duplicate action ids")
        if self.form in ("list", "single_select", "multi_select"):
            if len(all_actions) > MAX_LIST_ROWS:
                raise InteractiveError(
                    f"{self.form} rows capped at {MAX_LIST_ROWS} total; "
                    "paginate into multiple messages")
        elif len(all_actions) > MAX_NATIVE_BUTTONS:
            raise InteractiveError(
                f"native button set capped at {MAX_NATIVE_BUTTONS}")

    def all_actions(self) -> tuple[Action, ...]:
        rows = tuple(r for s in self.sections for r in s.rows)
        return tuple(self.actions) + rows

    def action(self, action_id: str) -> Action | None:
        for a in self.all_actions():
            if a.id == action_id:
                return a
        return None

    def kinds(self) -> frozenset[ButtonKind]:
        if self.form == "list":
            return frozenset({ButtonKind.LIST})
        if self.form == "single_select":
            return frozenset({ButtonKind.SINGLE_SELECT})
        if self.form == "multi_select":
            return frozenset({ButtonKind.MULTI_SELECT})
        return frozenset(a.kind for a in self.all_actions())


# ── builders ──────────────────────────────────────────────────────────

def _actions(items: Iterable[Action | Mapping[str, Any]],
             kind: ButtonKind) -> tuple[Action, ...]:
    out = []
    for it in items:
        if isinstance(it, Action):
            out.append(it)
        else:
            data = dict(it)
            data.setdefault("kind", kind)
            if "label" not in data:  # row/button dict spellings
                data["label"] = data.pop("title", None) or \
                    data.pop("text", "")
            else:
                data.pop("title", None); data.pop("text", None)
            out.append(Action(**data))
    return tuple(out)


def quick_reply_message(body: str, buttons, *, header: str = "",
                        footer: str = "") -> InteractiveSpec:
    """NativeFlow quick-reply set.  More than 3 quick replies is a
    spec the bridges paginate/degrade — use a list/select form
    instead; this builder refuses to pretend otherwise."""
    actions = _actions(buttons, ButtonKind.QUICK_REPLY)
    if len(actions) > MAX_QUICK_REPLY:
        raise InteractiveError(
            f"quick_reply renders at most {MAX_QUICK_REPLY} buttons; "
            "use list_message/single_select_message for wider menus")
    return InteractiveSpec(body=body, form="buttons", actions=actions,
                           header=header, footer=footer)


def cta_message(body: str, buttons, *, header: str = "",
                footer: str = "") -> InteractiveSpec:
    """Mixed native-flow set: quick_reply + cta_url/cta_call/cta_copy
    (the living-world-style card).  At most one cta_url per card is the
    shape clients render reliably; enforced here."""
    actions = _actions(buttons, ButtonKind.QUICK_REPLY)
    urls = [a for a in actions if a.kind is ButtonKind.CTA_URL]
    if len(urls) > 1:
        raise InteractiveError("at most one cta_url button per card")
    return InteractiveSpec(body=body, form="buttons", actions=actions,
                           header=header, footer=footer)


def _sections(sections, kind: ButtonKind) -> tuple[Section, ...]:
    out = []
    for s in sections:
        if isinstance(s, Section):
            out.append(s)
            continue
        rows = _actions(s.get("rows") or (), kind)
        if not rows:
            raise InteractiveError("each section needs rows")
        out.append(Section(title=str(s.get("title", ""))[:24], rows=rows))
    if not out:
        raise InteractiveError("at least one section required")
    return tuple(out)


def list_message(body: str, sections, *, title: str = "",
                 button_text: str = "Choose",
                 footer: str = "") -> InteractiveSpec:
    """WhatsApp ListMessage: <=10 rows TOTAL, tap returns the row id."""
    return InteractiveSpec(
        body=body, form="list",
        sections=_sections(sections, ButtonKind.LIST),
        title=title, button_text=button_text, footer=footer)


def single_select_message(body: str, sections, *,
                          button_text: str = "Choose",
                          header: str = "",
                          footer: str = "") -> InteractiveSpec:
    """NativeFlow ``single_select``: one opener button, sectioned
    rows, tap returns the chosen row id in paramsJson."""
    return InteractiveSpec(
        body=body, form="single_select",
        sections=_sections(sections, ButtonKind.SINGLE_SELECT),
        button_text=button_text, header=header, footer=footer)


def multi_select_message(body: str, sections, *,
                         button_text: str = "Choose",
                         header: str = "",
                         footer: str = "") -> InteractiveSpec:
    """NativeFlow multi-select (claim-labelled: the flow name/params
    shape is unverified on personal routes — see cells).  The tap
    params carry the selected row ids; dispatch routes each."""
    return InteractiveSpec(
        body=body, form="multi_select",
        sections=_sections(sections, ButtonKind.MULTI_SELECT),
        button_text=button_text, header=header, footer=footer)


def _flow_message(body: str, action: Action, *, header: str,
                  footer: str) -> InteractiveSpec:
    return InteractiveSpec(body=body, form="native_flow",
                           actions=(action,), header=header,
                           footer=footer)


def date_time_message(body: str, *, action_id: str, label: str,
                      command: str, mode: str = "datetime",
                      min_ts: float | None = None,
                      max_ts: float | None = None,
                      header: str = "", footer: str = "") -> InteractiveSpec:
    """Native-flow date/time picker button (unverified shape).  The
    tap params carry the chosen timestamp; dispatch routes it to
    ``command`` as an arg.  Fallback text asks for a typed date."""
    if mode not in ("date", "time", "datetime"):
        raise InteractiveError("mode must be date|time|datetime")
    if min_ts is not None and max_ts is not None and max_ts <= min_ts:
        raise InteractiveError("max_ts must be after min_ts")
    return _flow_message(body, Action(
        id=action_id, label=label, kind=ButtonKind.DATE_TIME,
        command=command,
        params={"mode": mode, "min_ts": min_ts, "max_ts": max_ts}),
        header=header, footer=footer)


def address_message(body: str, *, action_id: str, label: str,
                    command: str, header: str = "",
                    footer: str = "") -> InteractiveSpec:
    """Native-flow address form button (``address_message`` claim).
    Tap params carry the submitted address fields; dispatch routes
    them to ``command``.  Never prefilled with anyone's address."""
    return _flow_message(body, Action(
        id=action_id, label=label, kind=ButtonKind.ADDRESS,
        command=command), header=header, footer=footer)


def payment_message(body: str, *, action_id: str, label: str,
                    command: str, amount_minor: int, currency: str,
                    reference: str, header: str = "",
                    footer: str = "") -> InteractiveSpec:
    """Native-flow payment button spec (``order_details`` /
    payment-info claim).  Integer minor units only.  This is a
    spec: real money movement stays behind the richmsg guard +
    confirmation flow; the tap routes to ``command`` which owns
    that gate — a button tap alone never charges anyone."""
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) \
            or amount_minor <= 0:
        raise InteractiveError("amount_minor must be a positive int")
    if not re.match(r"^[A-Z]{3}$", currency or ""):
        raise InteractiveError("currency must be ISO-4217 alpha-3")
    if not (reference or "").strip():
        raise InteractiveError("payment reference required")
    return _flow_message(body, Action(
        id=action_id, label=label, kind=ButtonKind.PAYMENT,
        command=command,
        params={"amount_minor": amount_minor, "currency": currency,
                "reference": reference}), header=header, footer=footer)


# ── honest route cells ────────────────────────────────────────────────
# (kind, route) -> (support, evidence, fallback).  Support grades
# mirror wa_routes: supported/partial/unverified/unsupported.
# "unverified" = shape believed present, no live proof in this repo
# and/or no bridge verb accepts it yet; it renders only on opt-in.

S, P, V, U = "supported", "partial", "unverified", "unsupported"
_NUM = "numbered text menu; reply with the number"
_BRIDGE_QR = ("bridge implements NativeFlow quick_reply (<=3) + "
              "ListMessage (<=10 rows) for [[label, command]] rows "
              "(gobridge messages.go / whatsapp-bridge.mjs); "
              "personal-account rendering is flaky and unacked-"
              "interactive learning degrades it (whatsapp.py)")
_NO_VERB = ("native-flow params shape is known from the Baileys/"
            "Empire ecosystem, but neither bridge verb accepts "
            "typed buttons yet — spec only until an `interactive` "
            "bridge verb lands and a live render is proven")

INTERACTIVE_CELLS: dict[tuple[ButtonKind, str], tuple[str, str, str]] = {}
for _route in ("wa-baileys", "wa-whatsmeow"):
    INTERACTIVE_CELLS.update({
        (ButtonKind.QUICK_REPLY, _route): (P, _BRIDGE_QR, _NUM),
        (ButtonKind.LIST, _route): (P, _BRIDGE_QR, _NUM),
        (ButtonKind.CTA_URL, _route): (V, _NO_VERB,
                                       "url as a plain text line"),
        (ButtonKind.CTA_CALL, _route): (V, _NO_VERB,
                                        "phone number as text"),
        (ButtonKind.CTA_COPY, _route): (V, _NO_VERB,
                                        "copyable ```text``` line"),
        (ButtonKind.SINGLE_SELECT, _route): (
            V, _NO_VERB + "; ListMessage covers the same menu today",
            _NUM),
        (ButtonKind.MULTI_SELECT, _route): (V, _NO_VERB, _NUM),
        (ButtonKind.DATE_TIME, _route): (
            V, "date/time picker flow name+params unverified on "
               "personal routes; no bridge verb", "typed date reply"),
        (ButtonKind.ADDRESS, _route): (
            V, "address_message flow is a Business-surface shape; "
               "unverified on personal routes", "typed address reply"),
        (ButtonKind.PAYMENT, _route): (
            V, "order_details/payment flow unverified; real money "
               "stays behind richmsg guard + confirmation",
            "payment instructions as text + confirm command"),
    })
INTERACTIVE_CELLS.update({
    (ButtonKind.QUICK_REPLY, "wa-cloud"): (
        S, "Cloud interactive type=button, <=3 reply buttons "
           "(official authoring route; DM + 24h window)", _NUM),
    (ButtonKind.LIST, "wa-cloud"): (
        S, "Cloud interactive type=list, <=10 rows total", _NUM),
    (ButtonKind.SINGLE_SELECT, "wa-cloud"): (
        S, "maps onto the Cloud list message", _NUM),
    (ButtonKind.CTA_URL, "wa-cloud"): (
        S, "Cloud interactive type=cta_url", "url as text"),
    (ButtonKind.CTA_CALL, "wa-cloud"): (
        U, "no call button in the Cloud interactive types",
        "phone number as text"),
    (ButtonKind.CTA_COPY, "wa-cloud"): (
        U, "copy-code exists only on auth templates, not "
           "interactive messages", "copyable text line"),
    (ButtonKind.MULTI_SELECT, "wa-cloud"): (
        U, "no multi-select interactive type (Flows are a "
           "separate, unprovisioned surface)", _NUM),
    (ButtonKind.DATE_TIME, "wa-cloud"): (
        U, "no date/time interactive type outside Flows",
        "typed date reply"),
    (ButtonKind.ADDRESS, "wa-cloud"): (
        U, "address capture is a Flows surface, unprovisioned",
        "typed address reply"),
    (ButtonKind.PAYMENT, "wa-cloud"): (
        U, "no payment interactive type on this account/region "
           "surface", "payment instructions as text"),
    (ButtonKind.QUICK_REPLY, "telegram-bot"): (
        S, "inline keyboard callback_data (tgbot_buttons.py)", _NUM),
    (ButtonKind.LIST, "telegram-bot"): (
        S, "inline keyboard rows (sections flattened)", _NUM),
    (ButtonKind.SINGLE_SELECT, "telegram-bot"): (
        S, "inline keyboard rows", _NUM),
    (ButtonKind.CTA_URL, "telegram-bot"): (
        S, "inline url button", "url as text"),
    (ButtonKind.CTA_CALL, "telegram-bot"): (
        U, "no call button in Bot API inline keyboards",
        "phone number as text"),
    (ButtonKind.CTA_COPY, "telegram-bot"): (
        P, "copy_text inline button exists in recent Bot API; "
           "not yet exercised by this repo's adapter",
        "copyable text line"),
    (ButtonKind.MULTI_SELECT, "telegram-bot"): (
        P, "toggle-keyboard pattern over callback_data + Done "
           "button; adapter support owed", _NUM),
    (ButtonKind.DATE_TIME, "telegram-bot"): (
        P, "calendar/time inline keyboard pattern; adapter "
           "support owed", "typed date reply"),
    (ButtonKind.ADDRESS, "telegram-bot"): (
        P, "request_location is a reply-keyboard button, not "
           "inline; address form has no native shape",
        "typed address reply"),
    (ButtonKind.PAYMENT, "telegram-bot"): (
        P, "sendInvoice is the native shape (richmsg.parity); "
           "provider token + payload owed",
        "payment instructions as text"),
})
for _kind in ButtonKind:
    INTERACTIVE_CELLS[(_kind, "wa-official")] = (
        U, "official client renders/taps interactive messages but "
           "a personal account cannot author them; capability "
           "reference, not a send route", _NUM)
    INTERACTIVE_CELLS[(_kind, "telegram-userbot")] = (
        U, "a user account cannot author inline keyboards; "
           "authored buttons degrade to tappable action lines "
           "(parity telegram-personal evidence)", _NUM)


def cell_for(kind: ButtonKind | str, route: str) -> dict[str, Any]:
    kind = ButtonKind(kind)
    support, evidence, fallback = INTERACTIVE_CELLS[(kind, route)]
    return {"kind": kind.value, "route": route, "support": support,
            "evidence": evidence, "fallback": fallback,
            "probed": False}


# ── binding registry ──────────────────────────────────────────────────

@dataclass
class BoundInteractive:
    """A registered spec: who it was sent to, where, until when."""

    token: str
    spec: InteractiveSpec
    tenant: str
    room: str                   # chat id / room key the menu lives in
    member: str                 # member it was opened for
    scope: str = "member"       # member | room
    platform: str = "whatsapp"
    expires_at: float = 0.0
    single_use: bool = False
    consumed: bool = False
    sent_message_id: str = ""

    def wire_id(self, action_id: str) -> str:
        """The bound wire id for one action, always inside the
        47-byte signed-callback budget.  Short ids keep the
        readable legacy form ``ix:<token>:<action>`` (delivered
        buttons and direct tail parsers keep working); an id
        that would bust the budget rides by indirection,
        ``ix:<token>:~<index>``, resolved against this
        registration at tap time — the keyboard survives whole
        instead of one long child sinking every button."""
        wire = f"{WIRE_PREFIX}:{self.token}:{action_id}"
        if len(wire.encode("utf-8")) <= CALLBACK_PAYLOAD_LIMIT:
            return wire
        for index, action in enumerate(self.spec.all_actions()):
            if action.id == action_id:
                return (f"{WIRE_PREFIX}:{self.token}:"
                        f"{_INDIRECT_PREFIX}{index}")
        return wire

    def resolve_action_id(self, tail: str) -> str:
        """Wire tail -> registered action id.  ``~<index>``
        resolves by position; a plain tail is itself (legacy
        delivered buttons).  Unknown index -> "" (stale)."""
        tail = str(tail or "").strip()
        if tail.startswith(_INDIRECT_PREFIX):
            digits = tail[len(_INDIRECT_PREFIX):]
            if digits.isdigit():
                actions = self.spec.all_actions()
                index = int(digits)
                if 0 <= index < len(actions):
                    return actions[index].id
            return ""
        return tail

    def live(self, now: float) -> bool:
        return not self.consumed and now < self.expires_at


class InteractiveRegistry:
    """Thread-safe registration + exactly-once tap claims.

    In-memory by design (a menu is a short-lived session, like the
    arena menu session); expiry + a size cap keep it bounded.
    Claims survive the registration's expiry so a late redelivery
    still replays as duplicate instead of re-dispatching."""

    def __init__(self, *, max_sessions: int = 4096,
                 max_claims: int = 16384) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, BoundInteractive] = {}
        self._claims: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._max_sessions = max_sessions
        self._max_claims = max_claims

    def register(self, spec: InteractiveSpec, *, tenant: str,
                 room: str, member: str, scope: str = "member",
                 platform: str = "whatsapp",
                 ttl_s: float = DEFAULT_TTL_S,
                 single_use: bool = False,
                 now: float | None = None) -> BoundInteractive:
        if not str(tenant or "").strip() or not str(room or "").strip():
            raise InteractiveError("tenant and room are required to bind")
        if scope not in ("member", "room"):
            raise InteractiveError("scope must be member|room")
        if scope == "member" and not str(member or "").strip():
            raise InteractiveError("member-scoped binding needs a member")
        if ttl_s <= 0:
            raise InteractiveError("ttl_s must be positive")
        moment = time.time() if now is None else now
        with self._lock:
            self._purge(moment)
            if len(self._sessions) >= self._max_sessions:
                raise InteractiveError("interactive registry full")
            token = secrets.token_hex(6)
            while token in self._sessions:
                token = secrets.token_hex(6)
            bound = BoundInteractive(
                token=token, spec=spec, tenant=str(tenant),
                room=str(room), member=str(member or ""), scope=scope,
                platform=platform, expires_at=moment + ttl_s,
                single_use=single_use)
            self._sessions[token] = bound
            return bound

    def get(self, token: str) -> BoundInteractive | None:
        with self._lock:
            return self._sessions.get(token)

    def mark_sent(self, token: str, message_id: str) -> None:
        """Record the sent message id so a tap quoting a different
        message (a forwarded/stale copy) can be refused."""
        with self._lock:
            bound = self._sessions.get(token)
            if bound is not None:
                bound.sent_message_id = str(message_id or "")

    def _purge(self, now: float) -> None:
        dead = [t for t, b in self._sessions.items()
                if now >= b.expires_at + 3600]
        for t in dead:
            del self._sessions[t]
        if len(self._claims) > self._max_claims:
            for key in list(self._claims)[:len(self._claims)
                                            - self._max_claims]:
                del self._claims[key]

    def claim(self, tenant: str, room: str,
              message_id: str) -> dict[str, Any] | None:
        """Atomically claim a tap message id.  Returns the prior
        receipt when this id was already claimed (duplicate), else
        None and the caller owns dispatch."""
        key = (str(tenant), str(room), str(message_id))
        with self._lock:
            prior = self._claims.get(key)
            if prior is not None:
                return dict(prior)
            self._claims[key] = {"status": "claimed"}
            return None

    def receipt(self, tenant: str, room: str,
                message_id: str) -> dict[str, Any] | None:
        """The settled/claimed receipt for one tap message id,
        or None when that id never claimed (wave 32: the buttons
        probe reads dispatch evidence through this public door,
        never the private claim table)."""
        with self._lock:
            prior = self._claims.get(
                (str(tenant), str(room), str(message_id)))
            return dict(prior) if prior is not None else None

    def settle(self, tenant: str, room: str, message_id: str,
               receipt: dict[str, Any]) -> None:
        key = (str(tenant), str(room), str(message_id))
        with self._lock:
            self._claims[key] = dict(receipt)


#: Process-wide registry the surfaces share (one lock domain).
REGISTRY = InteractiveRegistry()


def _split_wire_id(wire_id: str) -> tuple[str, str]:
    parts = str(wire_id or "").strip().lstrip("/").split(":")
    if len(parts) == 3 and parts[0] == WIRE_PREFIX and parts[1]:
        return parts[1], parts[2]
    return "", ""


def resolve_wire_action_id(wire_id: str, *,
                           registry: InteractiveRegistry
                           | None = None) -> str:
    """Full action id a bound wire id names, for direct tail
    parsers that never reach dispatch_tap (arena menu/session
    resolution).  Indirection (``~<index>``) resolves through
    the registration; an unknown/purged token with an indirect
    tail resolves to "" — stale, never guessed.  A plain legacy
    tail names itself even when its token is gone, so a stale
    delivered button still routes to its leaf's honest refusal."""
    token, tail = _split_wire_id(wire_id)
    if not token:
        return ""
    bound = (registry or REGISTRY).get(token)
    if bound is not None:
        return bound.resolve_action_id(tail)
    return "" if tail.startswith(_INDIRECT_PREFIX) else tail


def wire_binding_state(wire_id: str, *,
                       registry: InteractiveRegistry | None = None,
                       now: float | None = None) -> str:
    """``live`` | ``expired`` | ``consumed`` | ``unknown`` for a
    bound wire id — direct parsers use it to refuse a stale
    bound tap instead of re-dispatching its tail unbound."""
    token, _tail = _split_wire_id(wire_id)
    if not token:
        return "unknown"
    bound = (registry or REGISTRY).get(token)
    if bound is None:
        return "unknown"
    if bound.consumed:
        return "consumed"
    moment = time.time() if now is None else now
    return "live" if moment < bound.expires_at else "expired"


def _wire(spec_or_bound, action_id: str) -> str:
    if isinstance(spec_or_bound, BoundInteractive):
        return spec_or_bound.wire_id(action_id)
    return action_id


def _spec_of(spec_or_bound) -> InteractiveSpec:
    if isinstance(spec_or_bound, BoundInteractive):
        return spec_or_bound.spec
    return spec_or_bound


# ── renderers (pure dicts; a bridge/fake transport executes) ─────────

def _native_params(bound_or_spec, action: Action) -> dict[str, Any]:
    wire = _wire(bound_or_spec, action.id)
    label = action.label[:MAX_LABEL]
    if action.kind is ButtonKind.QUICK_REPLY:
        return {"display_text": label, "id": wire}
    if action.kind is ButtonKind.CTA_URL:
        return {"display_text": label, "url": action.url,
                "merchant_url": action.url}
    if action.kind is ButtonKind.CTA_CALL:
        return {"display_text": label, "phone_number": action.phone}
    if action.kind is ButtonKind.CTA_COPY:
        return {"display_text": label, "copy_code": action.copy_text}
    if action.kind is ButtonKind.DATE_TIME:
        return {"display_text": label, "id": wire,
                **{k: v for k, v in action.params.items()
                   if v is not None}}
    if action.kind is ButtonKind.ADDRESS:
        return {"display_text": label, "id": wire, "version": 1}
    if action.kind is ButtonKind.PAYMENT:
        return {"display_text": label, "id": wire,
                "amount_minor": action.params.get("amount_minor"),
                "currency": action.params.get("currency"),
                "reference_id": action.params.get("reference")}
    return {"display_text": label, "id": wire}


_FLOW_NAME = {
    ButtonKind.QUICK_REPLY: "quick_reply",
    ButtonKind.CTA_URL: "cta_url",
    ButtonKind.CTA_CALL: "cta_call",
    ButtonKind.CTA_COPY: "cta_copy",
    ButtonKind.DATE_TIME: "date_time_picker",
    ButtonKind.ADDRESS: "address_message",
    ButtonKind.PAYMENT: "order_details",
}


def _select_params(bound_or_spec, spec: InteractiveSpec) -> dict:
    return {
        "title": spec.button_text,
        "sections": [{
            "title": s.title,
            "rows": [{"id": _wire(bound_or_spec, r.id),
                      "title": r.label[:MAX_ROW_TITLE],
                      "description": r.description[:MAX_ROW_DESC]}
                     for r in s.rows],
        } for s in spec.sections],
    }


def render_baileys(spec_or_bound) -> dict[str, Any]:
    """Baileys content spec: ``interactiveMessage`` (native flow)
    or ``listMessage``.  Feed to generateWAMessageFromContent +
    relayMessage bridge-side; the numbered fallback rides along."""
    spec = _spec_of(spec_or_bound)
    if spec.form == "list":
        content: dict[str, Any] = {"listMessage": {
            "title": spec.title or spec.body[:60],
            "description": spec.body,
            "buttonText": spec.button_text,
            "listType": 1,
            "sections": [{
                "title": s.title,
                "rows": [{"rowId": _wire(spec_or_bound, r.id),
                          "title": r.label[:MAX_ROW_TITLE],
                          "description": r.description[:MAX_ROW_DESC]}
                         for r in s.rows],
            } for s in spec.sections],
            "footerText": spec.footer,
        }}
    else:
        if spec.form in ("single_select", "multi_select"):
            name = spec.form
            buttons = [{"name": name,
                        "buttonParamsJson": json.dumps(
                            _select_params(spec_or_bound, spec))}]
        else:
            buttons = [{
                "name": _FLOW_NAME[a.kind],
                "buttonParamsJson": json.dumps(
                    _native_params(spec_or_bound, a)),
            } for a in spec.all_actions()]
        interactive: dict[str, Any] = {
            "body": {"text": spec.body},
            "nativeFlowMessage": {"buttons": buttons,
                                  "messageVersion": 3},
        }
        if spec.header:
            interactive["header"] = {"title": spec.header,
                                     "hasMediaAttachment": False}
        if spec.footer:
            interactive["footer"] = {"text": spec.footer}
        content = {"interactiveMessage": interactive}
    return {"route": "wa-baileys", "form": spec.form,
            "content": content,
            "fallback_text": render_numbered(spec_or_bound),
            "bound": isinstance(spec_or_bound, BoundInteractive)}


def render_whatsmeow(spec_or_bound) -> dict[str, Any]:
    """whatsmeow proto-shaped spec (waE2E field names as claims;
    the Go bridge constructs the proto).  Same content as Baileys,
    named for the route that will execute it."""
    rendered = render_baileys(spec_or_bound)
    rendered["route"] = "wa-whatsmeow"
    rendered["proto"] = ("waE2E.InteractiveMessage" if
                         _spec_of(spec_or_bound).form != "list"
                         else "waE2E.ListMessage")
    return rendered


def render_cloud(spec_or_bound, *, to: str = "") -> dict[str, Any]:
    """Official Cloud API ``type: interactive`` payload.  Kinds
    Cloud cannot author raise — choose_render degrades those to
    numbered text instead of emitting a payload Meta would reject."""
    spec = _spec_of(spec_or_bound)
    kinds = spec.kinds()
    unsupported = [k.value for k in kinds
                   if cell_for(k, "wa-cloud")["support"] == U]
    if unsupported:
        raise InteractiveError(
            f"Cloud API cannot author {unsupported}; use fallback")
    interactive: dict[str, Any] = {"body": {"text": spec.body}}
    if spec.header:
        interactive["header"] = {"type": "text", "text": spec.header}
    if spec.footer:
        interactive["footer"] = {"text": spec.footer}
    if spec.form in ("list", "single_select"):
        interactive["type"] = "list"
        interactive["action"] = {
            "button": spec.button_text,
            "sections": [{
                "title": s.title[:24],
                "rows": [{"id": _wire(spec_or_bound, r.id),
                          "title": r.label[:MAX_ROW_TITLE],
                          "description": r.description[:MAX_ROW_DESC]}
                         for r in s.rows],
            } for s in spec.sections],
        }
    elif kinds == frozenset({ButtonKind.CTA_URL}):
        action = spec.all_actions()[0]
        interactive["type"] = "cta_url"
        interactive["action"] = {
            "name": "cta_url",
            "parameters": {"display_text": action.label[:20],
                           "url": action.url}}
    else:
        replies = [a for a in spec.all_actions()
                   if a.kind is ButtonKind.QUICK_REPLY]
        if len(replies) != len(spec.all_actions()) \
                or len(replies) > MAX_QUICK_REPLY:
            raise InteractiveError(
                "Cloud reply buttons: <=3 quick_reply only; "
                "mixed/CTA sets degrade to fallback")
        interactive["type"] = "button"
        interactive["action"] = {"buttons": [{
            "type": "reply",
            "reply": {"id": _wire(spec_or_bound, a.id),
                      "title": a.label[:20]},
        } for a in replies]}
    payload: dict[str, Any] = {
        "messaging_product": "whatsapp", "type": "interactive",
        "interactive": interactive}
    if to:
        payload["to"] = to
    return {"route": "wa-cloud", "form": spec.form,
            "payload": payload,
            "fallback_text": render_numbered(spec_or_bound),
            "bound": isinstance(spec_or_bound, BoundInteractive)}


def render_telegram(spec_or_bound) -> dict[str, Any]:
    """Telegram inline-keyboard parity from the same spec.
    callback_data is the bound wire id (budget-checked, never
    truncated); call/copy/date/address/payment degrade to named
    gaps + fallback lines, url stays a native url button."""
    spec = _spec_of(spec_or_bound)
    rows: list[list[dict[str, Any]]] = []
    gaps: list[str] = []
    # Bound wire ids must fit the 47-byte signed budget, not
    # Telegram's raw 64: the adapter HMAC stamp takes 17 bytes
    # and an over-budget payload sinks the whole keyboard.
    budget = (CALLBACK_PAYLOAD_LIMIT
              if isinstance(spec_or_bound, BoundInteractive)
              else TG_CALLBACK_MAX)
    actions = spec.all_actions()
    if spec.form in ("list", "single_select", "multi_select"):
        if spec.form == "multi_select":
            gaps.append("multi-select renders as toggle rows + "
                        "Done on TG (adapter pattern owed)")
        for a in actions:
            data = _wire(spec_or_bound, a.id)
            if len(data.encode()) > budget:
                gaps.append(f"action {a.id}: callback over "
                            f"{budget}-byte budget, "
                            "numbered fallback only")
                continue
            rows.append([{"text": a.label, "callback_data": data}])
    else:
        row: list[dict[str, Any]] = []
        for a in actions:
            if a.kind is ButtonKind.CTA_URL:
                row.append({"text": a.label, "url": a.url})
            elif a.kind is ButtonKind.CTA_COPY:
                row.append({"text": a.label,
                            "copy_text": {"text": a.copy_text}})
                gaps.append("cta_copy: copy_text button is "
                            "partial on this adapter")
            elif a.kind is ButtonKind.QUICK_REPLY:
                data = _wire(spec_or_bound, a.id)
                if len(data.encode()) > budget:
                    gaps.append(f"action {a.id}: callback over "
                                f"{budget}-byte budget, "
                                "numbered fallback only")
                    continue
                row.append({"text": a.label, "callback_data": data})
            else:
                gaps.append(
                    f"{a.kind.value} has no inline TG shape; "
                    f"fallback line carries it ({a.label})")
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
    return {"route": "telegram-bot", "form": spec.form,
            "method": "sendMessage", "text": spec.body,
            "reply_markup": {"inline_keyboard": rows},
            "fallback_text": render_numbered(spec_or_bound),
            "gaps": gaps,
            "bound": isinstance(spec_or_bound, BoundInteractive)}


def render_numbered(spec_or_bound) -> str:
    """The always-available fallback: numbered actions + CTA lines
    in plain text.  Replying with a number dispatches the same
    action (dispatch_numbered) under the same binding."""
    spec = _spec_of(spec_or_bound)
    lines = []
    if spec.header:
        lines.append(spec.header)
    lines.append(spec.body)
    for i, a in enumerate(spec.all_actions(), 1):
        extra = ""
        if a.kind is ButtonKind.CTA_URL:
            extra = f" — {a.url}"
        elif a.kind is ButtonKind.CTA_CALL:
            extra = f" — {a.phone}"
        elif a.kind is ButtonKind.CTA_COPY:
            extra = f" — ```{a.copy_text}```"
        elif a.kind is ButtonKind.PAYMENT:
            extra = (f" — {a.params.get('amount_minor')} minor "
                     f"{a.params.get('currency')} "
                     f"ref {a.params.get('reference')}")
        desc = f" · {a.description}" if a.description else ""
        lines.append(f"{i}. {a.label}{desc}{extra}")
    if spec.footer:
        lines.append(spec.footer)
    lines.append("Reply with a number, or tap a button.")
    return "\n".join(lines)


def bridge_buttons(spec_or_bound) -> dict[str, Any]:
    """Legacy bridge keyboard rows ``[[label, command]]`` — the
    shape both live bridges accept today (quick_reply <=3 paginated
    bridge-side, list <=10 with buttons_style=list).  The command
    is the bound wire id, so a tap re-enters as ``/ix:<token>:<id>``
    and dispatch_tap owns it.  CTA/flow actions cannot ride this
    verb: they are returned as named ``degraded`` lines."""
    spec = _spec_of(spec_or_bound)
    rows, degraded = [], []
    for a in spec.all_actions():
        if a.kind in (ButtonKind.QUICK_REPLY, ButtonKind.LIST,
                      ButtonKind.SINGLE_SELECT):
            rows.append([a.label, _wire(spec_or_bound, a.id)])
        else:
            degraded.append({"action": a.id, "kind": a.kind.value,
                             "reason": "bridge keyboard verb carries "
                                       "reply/list only; interactive "
                                       "bridge verb owed"})
    style = "list" if spec.form in ("list", "single_select") \
        or len(rows) > MAX_QUICK_REPLY else ""
    return {"buttons": [rows] if rows else [],
            "buttons_style": style, "degraded": degraded}


_RENDERERS = {"wa-baileys": render_baileys,
              "wa-whatsmeow": render_whatsmeow,
              "wa-cloud": render_cloud,
              "telegram-bot": render_telegram}


def choose_render(spec_or_bound, route: str, *,
                  allow_unverified: bool = False) -> dict[str, Any]:
    """Best honest render for a route: native spec when every kind
    is supported/partial (unverified only on opt-in), else the
    numbered fallback with the reason named.  Never silent."""
    spec = _spec_of(spec_or_bound)
    if route not in ROUTES:
        raise InteractiveError(f"unknown route {route!r}")
    cells = [cell_for(k, route) for k in spec.kinds()]
    blockers = [c for c in cells if c["support"] == U
                or (c["support"] == V and not allow_unverified)]
    if blockers or route not in _RENDERERS:
        reasons = [f"{c['kind']}: {c['support']} on {route} — "
                   f"{c['fallback']}" for c in blockers] or \
            [f"{route} is not a programmable send route"]
        return {"route": route, "form": "numbered",
                "text": render_numbered(spec_or_bound),
                "fallback_text": render_numbered(spec_or_bound),
                "degraded": reasons, "cells": cells,
                "bound": isinstance(spec_or_bound, BoundInteractive)}
    try:
        rendered = _RENDERERS[route](spec_or_bound)
    except InteractiveError as exc:
        return {"route": route, "form": "numbered",
                "text": render_numbered(spec_or_bound),
                "fallback_text": render_numbered(spec_or_bound),
                "degraded": [str(exc)], "cells": cells,
                "bound": isinstance(spec_or_bound, BoundInteractive)}
    rendered["cells"] = cells
    rendered["degraded"] = []
    return rendered


# ── tap parsing ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class Tap:
    """A parsed button tap, whatever shape it arrived in."""

    wire_id: str                # ix:<token>:<action> or a legacy id
    token: str = ""
    action_id: str = ""
    kind: str = ""              # response kind / flow name
    display_text: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)
    stanza_id: str = ""         # quoted button-message id, when known
    selected_ids: tuple[str, ...] = ()   # multi-select wire ids


def _split_wire(wire_id: str) -> tuple[str, str]:
    parts = str(wire_id or "").strip().lstrip("/").split(":")
    if len(parts) == 3 and parts[0] == WIRE_PREFIX and parts[1]:
        return parts[1], parts[2]
    return "", ""


def _tap(wire_id: str, kind: str, display: str = "",
         params: Mapping[str, Any] | None = None,
         stanza: str = "",
         selected: Iterable[str] = ()) -> Tap | None:
    wire = str(wire_id or "").strip().lstrip("/")
    if not wire and not selected:
        return None
    token, action_id = _split_wire(wire)
    return Tap(wire_id=wire, token=token, action_id=action_id,
               kind=kind, display_text=str(display or ""),
               params=dict(params or {}), stanza_id=str(stanza or ""),
               selected_ids=tuple(selected))


def _json_obj(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    try:
        parsed = json.loads(str(raw or ""))
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_tap(payload: Any) -> Tap | None:
    """Parse any inbound tap shape into a :class:`Tap`, else None.

    Shapes: Baileys/whatsmeow proto dicts (buttonsResponseMessage,
    templateButtonReplyMessage, listResponseMessage,
    interactiveResponseMessage.nativeFlowResponseMessage), Cloud
    webhook ``interactive`` objects (button_reply / list_reply /
    nfm_reply), Telegram callback_query / callback_data, the
    bridges' flattened ``"/ix:..."`` text, and a bare wire id."""
    if payload is None:
        return None
    if isinstance(payload, str):
        text = payload.strip()
        token, _ = _split_wire(text)
        return _tap(text, "text") if token else None
    if not isinstance(payload, Mapping):
        return None
    p = payload
    # Telegram callback_query / bare callback_data
    if "callback_data" in p or "data" in p and "message" in p:
        data = p.get("callback_data") or p.get("data") or ""
        msg = p.get("message") or {}
        return _tap(str(data), "telegram_callback",
                    stanza=str(msg.get("message_id") or ""))
    # Cloud webhook interactive reply
    interactive = p.get("interactive") if isinstance(
        p.get("interactive"), Mapping) else None
    if interactive is not None:
        itype = str(interactive.get("type") or "")
        reply = interactive.get(itype) or {}
        if itype in ("button_reply", "list_reply"):
            return _tap(str(reply.get("id") or ""), itype,
                        display=str(reply.get("title") or ""))
        if itype == "nfm_reply":
            params = _json_obj(reply.get("response_json"))
            return _tap(str(params.get("id") or ""), "nfm_reply",
                        params=params)
    # proto dicts (Baileys camelCase; whatsmeow JSON mirrors it)
    msg = p.get("message") if isinstance(p.get("message"), Mapping) \
        else p
    for key, id_field, kind in (
            ("buttonsResponseMessage", "selectedButtonId",
             "buttons_response"),
            ("templateButtonReplyMessage", "selectedId",
             "template_button_reply")):
        node = msg.get(key)
        if isinstance(node, Mapping):
            ctx = node.get("contextInfo") or {}
            return _tap(str(node.get(id_field) or ""), kind,
                        display=str(node.get("selectedDisplayText")
                                    or ""),
                        stanza=str(ctx.get("stanzaId") or ""))
    node = msg.get("listResponseMessage")
    if isinstance(node, Mapping):
        single = node.get("singleSelectReply") or {}
        ctx = node.get("contextInfo") or {}
        return _tap(str(single.get("selectedRowId") or ""),
                    "list_response",
                    display=str(node.get("title") or ""),
                    stanza=str(ctx.get("stanzaId") or ""))
    node = msg.get("interactiveResponseMessage")
    if isinstance(node, Mapping):
        flow = node.get("nativeFlowResponseMessage") or {}
        params = _json_obj(flow.get("paramsJson")
                           or flow.get("paramsJSON"))
        ctx = node.get("contextInfo") or {}
        selected = params.get("selected_ids") or \
            params.get("selectedIds") or []
        if isinstance(selected, str):
            selected = [selected]
        wire = str(params.get("id") or "")
        if not wire and selected:
            wire = str(selected[0])
        return _tap(wire, str(flow.get("name") or "native_flow"),
                    display=str((node.get("body") or {}).get("text")
                                or ""),
                    params=params,
                    stanza=str(ctx.get("stanzaId") or ""),
                    selected=[str(s) for s in selected])
    # flattened bridge text: "/ix:<token>:<action>"
    text = p.get("text") or p.get("body") or ""
    if isinstance(text, str):
        token, _ = _split_wire(text.strip())
        if token:
            return _tap(text.strip(), "text")
    return None


# ── tap dispatch ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class TapContext:
    tenant: str
    room: str
    member: str
    message_id: str = ""        # tap message id (dedupe anchor)
    platform: str = "whatsapp"


@dataclass
class TapResult:
    ok: bool
    status: str     # dispatched|duplicate|refused|not_a_tap
    reason: str = ""
    command: str = ""
    args: tuple[str, ...] = ()
    action_id: str = ""
    value: Any = None
    receipt: dict[str, Any] = field(default_factory=dict)


def _refuse(reason: str, tap: Tap | None = None) -> TapResult:
    return TapResult(ok=False, status="refused", reason=reason,
                     action_id=tap.action_id if tap else "")


def dispatch_tap(payload: Any, ctx: TapContext,
                 handler: Callable[..., Any], *,
                 registry: InteractiveRegistry = REGISTRY,
                 now: float | None = None) -> TapResult:
    """Route one tap to ``handler(command, args, params, ctx)``.

    Binding, expiry and exactly-once are enforced here; the command
    and args come from the registration, never from tap text.  CTA
    actions dispatch nothing (the client already opened the
    url/dialer/clipboard) and report ``dispatched`` with the CTA
    named so callers can journal the tap."""
    tap = parse_tap(payload)
    if tap is None:
        return TapResult(ok=False, status="not_a_tap",
                         reason="payload carries no button tap")
    if not tap.token:
        return _refuse("unbound tap id (no registration token); "
                       "legacy ids route through their own handler",
                       tap)
    moment = time.time() if now is None else now
    bound = registry.get(tap.token)
    if bound is None:
        return _refuse("unknown or expired menu token", tap)
    if bound.tenant != str(ctx.tenant) or bound.room != str(ctx.room):
        return _refuse("tap crossed rooms: this menu belongs to "
                       "another tenant/room", tap)
    if bound.scope == "member" and bound.member != str(ctx.member):
        return _refuse("this menu was opened for another member; "
                       "open your own menu to tap", tap)
    if moment >= bound.expires_at:
        return _refuse("menu expired; open it again", tap)
    if bound.consumed:
        return _refuse("menu already used (single-use)", tap)
    if bound.sent_message_id and tap.stanza_id \
            and tap.stanza_id != bound.sent_message_id:
        return _refuse("tap quotes a different message than the "
                       "menu that was sent", tap)
    # indirection tail (~<index>) resolves through the
    # registration; the full id never rode the wire
    resolved_id = bound.resolve_action_id(tap.action_id)
    action = bound.spec.action(resolved_id) if resolved_id else None
    if action is None:
        return _refuse(f"action {tap.action_id!r} is not on this "
                       "menu", tap)
    if not str(ctx.message_id or "").strip():
        return _refuse("tap carries no message id; exactly-once "
                       "cannot be promised", tap)
    prior = registry.claim(ctx.tenant, ctx.room, ctx.message_id)
    if prior is not None:
        return TapResult(ok=True, status="duplicate",
                         reason="this tap message id already "
                                "dispatched; replaying receipt",
                         command=str(prior.get("command") or ""),
                         action_id=action.id, receipt=prior)
    if bound.single_use:
        bound.consumed = True
    params = dict(tap.params)
    if tap.selected_ids:
        params["selected_ids"] = list(tap.selected_ids)
        params["selected_action_ids"] = [
            resolve_wire_action_id(s, registry=registry) or s
            for s in tap.selected_ids]
    args = tuple(action.args)
    # flow answers ride as trailing args the command can read
    for key in ("date", "time", "datetime", "timestamp",
                "address", "selected_action_ids"):
        if params.get(key) not in (None, "", []):
            value = params[key]
            args = args + (",".join(map(str, value))
                           if isinstance(value, list)
                           else str(value),)
    try:
        if action.kind in (ButtonKind.CTA_URL, ButtonKind.CTA_CALL,
                           ButtonKind.CTA_COPY):
            value = {"cta": action.kind.value}
        else:
            value = handler(action.command, args, params, ctx)
    except Exception as exc:  # noqa: BLE001 - receipt names it
        receipt = {"status": "failed", "command": action.command,
                   "action_id": action.id, "error": str(exc)}
        registry.settle(ctx.tenant, ctx.room, ctx.message_id, receipt)
        return TapResult(ok=False, status="refused",
                         reason=f"handler failed: {exc}",
                         command=action.command, args=args,
                         action_id=action.id, receipt=receipt)
    receipt = {"status": "dispatched", "command": action.command,
               "action_id": action.id, "args": list(args),
               "tenant": bound.tenant, "room": bound.room,
               "member": str(ctx.member)}
    registry.settle(ctx.tenant, ctx.room, ctx.message_id, receipt)
    return TapResult(ok=True, status="dispatched",
                     command=action.command, args=args,
                     action_id=action.id, value=value,
                     receipt=receipt)


def dispatch_numbered(token: str, text: Any, ctx: TapContext,
                      handler: Callable[..., Any], *,
                      registry: InteractiveRegistry = REGISTRY,
                      now: float | None = None) -> TapResult:
    """Numbered-fallback reply against a bound menu: same binding,
    expiry and exactly-once as a tap.  ``None``-shaped text (not a
    number in range) is ``not_a_tap`` so ordinary chat is never
    eaten."""
    raw = str(text or "").strip()
    bound = registry.get(token)
    if bound is None or not raw.isdigit():
        return TapResult(ok=False, status="not_a_tap",
                         reason="not a numbered menu reply")
    actions = bound.spec.all_actions()
    idx = int(raw) - 1
    if not (0 <= idx < len(actions)):
        return TapResult(ok=False, status="not_a_tap",
                         reason="number outside this menu")
    return dispatch_tap(bound.wire_id(actions[idx].id), ctx, handler,
                        registry=registry, now=now)


# ── fake transport (tests / dry runs; never a live claim) ────────────

class FakeTransport:
    """Records renders per route and can fabricate the tap payload
    a real client would send back, for loopback tests."""

    def __init__(self, route: str = "wa-baileys",
                 registry: InteractiveRegistry = REGISTRY) -> None:
        self.route = route
        self.registry = registry
        self.sent: list[dict[str, Any]] = []
        self._seq = 0

    def send(self, spec_or_bound, *, room: str = "",
             allow_unverified: bool = False) -> dict[str, Any]:
        rendered = choose_render(spec_or_bound, self.route,
                                 allow_unverified=allow_unverified)
        self._seq += 1
        message_id = f"fake-{self._seq}"
        record = {"message_id": message_id, "room": room,
                  "render": rendered}
        self.sent.append(record)
        if isinstance(spec_or_bound, BoundInteractive):
            self.registry.mark_sent(spec_or_bound.token, message_id)
        return record

    def tap_payload(self, bound: BoundInteractive, action_id: str,
                    *, stanza_id: str = "") -> dict[str, Any]:
        """The inbound shape this route's client would produce."""
        wire = bound.wire_id(action_id)
        if self.route == "wa-cloud":
            kind = "list_reply" if bound.spec.form in (
                "list", "single_select") else "button_reply"
            return {"interactive": {"type": kind,
                                    kind: {"id": wire,
                                           "title": action_id}}}
        if self.route == "telegram-bot":
            return {"callback_data": wire,
                    "message": {"message_id": stanza_id}}
        if bound.spec.form == "list":
            return {"listResponseMessage": {
                "singleSelectReply": {"selectedRowId": wire},
                "contextInfo": {"stanzaId": stanza_id}}}
        return {"interactiveResponseMessage": {
            "nativeFlowResponseMessage": {
                "name": "quick_reply",
                "paramsJson": json.dumps({"id": wire})},
            "contextInfo": {"stanzaId": stanza_id}}}
