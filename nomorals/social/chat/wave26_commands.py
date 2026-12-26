"""Wave 26 command surface: wave-25 departments, wired for real.

The five wave-25 departments (stickers, themes, audiosticker,
birthdays, richmsg) each shipped a declared-intent parser + a service
facade, but no chat command could reach them.  This module is the
command layer that closes that gap:

* every kind here is registered in :mod:`.control`
  (``CONTROL_COMMANDS`` arity, ``PUBLIC_COMMANDS`` scope,
  ``COMMAND_DETAILS`` help, ``LIST_GROUPS``/``LIST_ONELINERS``
  catalog) — public-first multi-tenant: a stranger in a group they
  admin, a DM party, and the owner all reach the same surface, and
  each department's own authority gate (group-admin for a shared
  theme, saver-or-admin for sticker delete, consent for birthdays)
  is the authority in the room, never an owner-only blanket;
* dispatch goes to the department services through one seam
  (:class:`Wave26Services`).  The default seam is FAKE transport:
  sends are recorded in memory, nothing touches a network, and any
  reply that would imply a real send says so plainly.  The
  integrator injects real route transports into the same container
  (``live=True``) without touching this layer;
* only declared actions execute (:data:`DECLARED_ACTIONS` per kind,
  mirroring each department's own declared set); unknown kinds
  return ``None`` (not ours), unknown verbs return a usage reply
  with declared next-step actions — never silence, never a fake
  success;
* missing pieces that a next message can supply come back as a
  :class:`.control.PendingInput` (the dispatcher's capture seam),
  and media-shaped waits (quote a sticker, send a photo then audio)
  arm the department's own session instead of inventing a parallel
  one.

Runtime hook (one branch in ``_handle_control_inner``, owned by the
runtime builder)::

    if kind in {"setsticker", "liststickers", ...}:  # WAVE26_KINDS
        return handle_wave26_command(kind, command.tail, ctx).reply

with ``ctx`` built from the inbound message (see
:class:`CommandContext`); ``result.pending`` / ``result.actions``
ride the same seams every other command uses.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence

from .control import DeclaredAction, PendingInput

__all__ = [
    "WAVE26_KINDS", "DECLARED_ACTIONS", "CommandContext",
    "Wave26Result", "Wave26Services", "default_services",
    "handle_wave26_command", "handle_wave26_text",
    "RecordingStickerTransport", "RecordingAudioTransport",
    "FAKE_TRANSPORT_NOTE",
]

#: Every kind this module dispatches.  Registration (arity / scope /
#: help / catalog) lives in control.py; a test pins the two together.
WAVE26_KINDS: tuple[str, ...] = (
    # stickers department
    "setsticker", "salvarfig", "liststickers", "listarfig",
    "delsticker", "stickreact", "reactmsg",
    # themes department
    "theme", "bubblecolor", "wallpaper", "themecheck",
    # audiosticker department
    "audiosticker", "saudio",
    # birthdays department
    "birthday", "bday", "birthdays", "bdays",
    # richmsg department
    "richmsg", "card",
)

#: Declared actions per kind — the closed set dispatch may produce.
#: Sticker/theme/audio names mirror the departments' own declared
#: sets; birthday/richmsg names mirror their intent ids.
DECLARED_ACTIONS: dict[str, tuple[str, ...]] = {
    "setsticker": ("save_sticker",),
    "salvarfig": ("save_sticker",),
    "liststickers": ("list_stickers",),
    "listarfig": ("list_stickers",),
    "delsticker": ("delete_sticker",),
    "stickreact": ("sticker_react_sequence",),
    "reactmsg": ("emoji_react_sequence",),
    "theme": ("list_presets", "set_preset", "set_solid",
              "clear_theme", "undo_theme", "check_theme"),
    "bubblecolor": ("set_bubble_color",),
    "wallpaper": ("set_wallpaper_image", "set_wallpaper_stock",
                  "set_wallpaper_animated", "set_wallpaper_dim",
                  "clear_theme"),
    "themecheck": ("check_theme",),
    "audiosticker": ("arm", "arm_video", "cancel", "status",
                     "set_pack", "help"),
    "saudio": ("arm", "arm_video", "cancel", "status",
               "set_pack", "help"),
    "birthday": ("birthday.manage", "birthday.add", "birthday.show",
                 "birthday.consent", "birthday.wish",
                 "birthday.forget"),
    "bday": ("birthday.manage", "birthday.add", "birthday.show",
             "birthday.consent", "birthday.wish", "birthday.forget"),
    "birthdays": ("birthday.list", "birthday.today",
                  "birthday.banner"),
    "bdays": ("birthday.list", "birthday.today", "birthday.banner"),
    "richmsg": ("richmsg.catalog", "richmsg.buttons", "richmsg.poll",
                "richmsg.location", "richmsg.template",
                "richmsg.card"),
    "card": ("richmsg.card",),
}

FAKE_TRANSPORT_NOTE = (
    "(recorded on the fake transport seam — no real route is wired "
    "yet, so nothing was sent on WhatsApp/Telegram)")

_STICKER_KINDS = frozenset({
    "setsticker", "salvarfig", "liststickers", "listarfig",
    "delsticker", "stickreact", "reactmsg"})
_THEME_KINDS = frozenset(
    {"theme", "bubblecolor", "wallpaper", "themecheck"})
_AUDIO_KINDS = frozenset({"audiosticker", "saudio"})
_BIRTHDAY_KINDS = frozenset({"birthday", "bday", "birthdays", "bdays"})
_RICH_KINDS = frozenset({"richmsg", "card"})


@dataclass(frozen=True)
class CommandContext:
    """Who is asking, where — built by the dispatcher from the
    inbound message.  Everything tenant/authority-shaped derives
    from this; handlers never guess an identity."""

    platform: str = "whatsapp"
    chat_id: str = ""
    chat_kind: str = "dm"          # dm | group | channel
    sender_id: str = ""
    sender_name: str = ""
    is_owner: bool = False         # system owner (operator identity)
    is_group_admin: bool = False   # admin of THIS group/channel
    tenant_id: str = ""            # derived when empty (see .tenant)
    quoted_key: Mapping[str, Any] | None = None   # Baileys-style key
    quoted_media: bytes | None = None             # quoted sticker/img
    attachment_kind: str = ""      # photo | video | audio | ""
    attachment_ref: str = ""       # path/ref for media pipelines
    member_ids: tuple[str, ...] = ()
    home: str | Path | None = None  # NM_HOME override (tests)

    @property
    def tenant(self) -> str:
        """Multi-tenant scope: a group/channel is its own tenant; a
        DM belongs to the sender's workspace.  Consent, packs,
        templates and collections never leak across tenants."""
        if self.tenant_id:
            return self.tenant_id
        if self.chat_kind in ("group", "channel") and self.chat_id:
            return f"{self.platform}:{self.chat_id}"
        return f"{self.platform}:user:{self.sender_id or self.chat_id}"


@dataclass(frozen=True)
class Wave26Result:
    """One dispatch outcome.  ``reply`` is always non-empty for a
    kind we own; ``pending`` arms the capture seam; ``actions`` are
    declared tappable next steps; ``data`` is the structured result
    (specs, receipts, intent payloads) for richer surfaces."""

    ok: bool
    kind: str
    action: str
    reply: str
    data: dict[str, Any] = field(default_factory=dict)
    pending: PendingInput | None = None
    actions: tuple[DeclaredAction, ...] = ()


class RecordingStickerTransport:
    """Fake sticker-reaction transport: records, dedupes on the
    idempotency key like a correct route must, never networks."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self._keys: set[str] = set()

    def _send(self, kind: str, target: Any, payload: dict,
              idempotency_key: str) -> dict[str, Any]:
        if idempotency_key in self._keys:
            return {"id": "dup", "deduped": True, "transport": "fake"}
        self._keys.add(idempotency_key)
        receipt = {"id": f"fake-{len(self.sent) + 1}",
                   "transport": "fake"}
        self.sent.append({"kind": kind, "target": target,
                          "payload": payload,
                          "key": idempotency_key, **receipt})
        return receipt

    def send_sticker_reaction(self, target, payload, data, *,
                              idempotency_key):
        return self._send("sticker", target, payload, idempotency_key)

    def send_emoji_reaction(self, target, payload, *,
                            idempotency_key):
        return self._send("emoji", target, payload, idempotency_key)


class RecordingAudioTransport:
    """Fake audio-sticker transport (records proto + media sizes)."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send_audio_sticker(self, principal, proto_bytes, sticker_webp,
                           audio_ogg, session_id) -> str:
        ref = f"fake-audiosticker-{len(self.sent) + 1}"
        self.sent.append({
            "principal": principal, "proto_bytes": proto_bytes,
            "sticker_bytes": len(sticker_webp),
            "audio_bytes": len(audio_ogg),
            "session_id": session_id, "ref": ref})
        return ref


class Wave26Services:
    """The department seam: lazily built services over one home,
    fake transports by default.  Inject real transports (and pass
    ``live=True``) to go live; inject whole services in tests."""

    def __init__(self, home: str | Path | None = None, *,
                 live: bool = False,
                 stickers: Any = None, themes: Any = None,
                 audiosticker: Any = None, birthdays: Any = None,
                 richmsg: Any = None) -> None:
        self.home = Path(home).expanduser() if home is not None \
            and str(home).strip() else Path(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals").expanduser()
        self.live = live
        self._stickers = stickers
        self._themes = themes
        self._audiosticker = audiosticker
        self._birthdays = birthdays
        self._richmsg = richmsg
        self._lock = threading.Lock()

    @property
    def stickers(self):
        with self._lock:
            if self._stickers is None:
                from ...stickers.service import StickerDepartment
                self._stickers = StickerDepartment(
                    home=self.home,
                    transport=RecordingStickerTransport())
            return self._stickers

    @property
    def themes(self):
        with self._lock:
            if self._themes is None:
                from ...themes.service import ThemeDepartment
                # Department default transport is FakeThemeTransport.
                self._themes = ThemeDepartment(home=self.home)
            return self._themes

    @property
    def audiosticker(self):
        with self._lock:
            if self._audiosticker is None:
                from ...audiosticker.media import MediaPipeline
                from ...audiosticker.service import AudioStickerService
                from ...audiosticker.session import SessionStore
                root = self.home / "audiosticker"
                self._audiosticker = AudioStickerService(
                    SessionStore(root / "sessions.db"),
                    MediaPipeline(),
                    RecordingAudioTransport(),
                    root / "work")
            return self._audiosticker

    @property
    def birthdays(self):
        with self._lock:
            if self._birthdays is None:
                from ...birthdays.service import BirthdayService
                self.home.mkdir(parents=True, exist_ok=True)
                self._birthdays = BirthdayService(
                    db_path=self.home / "birthdays.db")
            return self._birthdays

    @property
    def richmsg(self):
        with self._lock:
            if self._richmsg is None:
                from ...richmsg.ledger import Ledger
                from ...richmsg.studio import RichMessageStudio
                # Ledger is lazy: catalog/card/send-direct create
                # nothing on disk; only ledger writes materialize it.
                root = self.home / "richmsg"
                self._richmsg = RichMessageStudio(
                    Ledger(root / "ledger.db"))
            return self._richmsg

    def close(self) -> None:
        for svc in (self._stickers, self._themes, self._birthdays):
            close = getattr(svc, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass


_SERVICES: dict[str, Wave26Services] = {}
_SERVICES_LOCK = threading.Lock()


def default_services(home: str | Path | None = None) -> Wave26Services:
    """Process-wide services per home (departments hold sqlite
    stores; one instance per home, built on first use)."""
    key = str(Path(home).expanduser()) if home is not None \
        and str(home).strip() else str(Path(
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals").expanduser())
    with _SERVICES_LOCK:
        svc = _SERVICES.get(key)
        if svc is None:
            svc = _SERVICES[key] = Wave26Services(home=key)
        return svc


# ── shared helpers ───────────────────────────────────────────────────

def _result(kind: str, action: str, reply: str, *, ok: bool = True,
            data: dict | None = None,
            pending: PendingInput | None = None,
            actions: Sequence[DeclaredAction] = ()) -> Wave26Result:
    if action not in DECLARED_ACTIONS.get(kind, ()):
        # Declared-actions discipline: a handler bug must surface as
        # an honest failure, never as an undeclared execution.
        return Wave26Result(
            False, kind, action,
            f"⛔ /{kind} tried an undeclared action ({action}); "
            "nothing ran.")
    reply = (reply or "").strip() or f"/{kind} ran with no reply."
    return Wave26Result(ok, kind, action, reply, data or {},
                        pending, tuple(actions))


def _pending(kind: str, prefix: str, prompt: str) -> PendingInput:
    return PendingInput(command=kind, prefix=prefix, prompt=prompt,
                        scope="public")


def _help_action(kind: str) -> DeclaredAction:
    return DeclaredAction(f"❓ /help {kind}", f"/help {kind}")


def _fake_note(services: Wave26Services) -> str:
    return "" if services.live else f"\n{FAKE_TRANSPORT_NOTE}"


def _role(ctx: CommandContext):
    from ...stickers.models import Role
    if ctx.is_owner or ctx.is_group_admin:
        return Role.ADMIN
    return Role.MEMBER


# ── stickers ─────────────────────────────────────────────────────────

def _sticker_key(ctx: CommandContext) -> dict[str, Any]:
    """The quoted key if the surface supplied one; otherwise a key
    for this chat, so save/list/delete scope to the room (group
    collection) or the sender (DM collection) exactly as the
    department's tenancy rule derives it."""
    if ctx.quoted_key:
        return dict(ctx.quoted_key)
    remote = ctx.chat_id or ctx.sender_id
    key: dict[str, Any] = {"remoteJid": remote, "fromMe": False,
                           "id": ""}
    if ctx.chat_kind in ("group", "channel") and ctx.sender_id:
        key["participant"] = ctx.sender_id
    return key


def _dispatch_stickers(kind: str, tail: str, ctx: CommandContext,
                       services: Wave26Services) -> Wave26Result:
    from ...stickers.commands import parse_command
    from ...stickers.models import Actor

    text = f"/{kind} {tail}".strip()
    # Parse before building the department: an unknown/garbage sticker
    # command creates no store on disk.
    if services._stickers is not None:
        config = services.stickers.config
    else:
        from ...stickers.models import StickerConfig
        config = StickerConfig()
    parsed = parse_command(text, config)
    if not parsed.ok or parsed.intent is None:
        action = DECLARED_ACTIONS[kind][0]
        pending = None
        if kind == "delsticker" and not tail.strip():
            pending = _pending(
                kind, "/delsticker ",
                "Which sticker? Send its name or id as your next "
                "message and I'll delete it — or send any /command "
                "to cancel.")
        elif kind == "reactmsg" and not tail.strip():
            pending = _pending(
                kind, "/reactmsg ",
                "Send the emoji(s) as your next message (quote the "
                "message to react to) — or any /command to cancel.")
        return _result(kind, action,
                       parsed.reply or f"usage: /{kind}",
                       ok=False, pending=pending,
                       actions=(_help_action(kind),))
    action = parsed.intent.action
    actor = Actor(id=ctx.sender_id or ctx.chat_id, role=_role(ctx),
                  is_system_owner=ctx.is_owner)
    key = _sticker_key(ctx)
    if action == "save_sticker" and not ctx.quoted_media:
        return _result(
            kind, action,
            "Quote (reply to) a sticker with /setsticker [name] "
            "[#tag …] [pack:<pack>] and I'll save it to this "
            + ("group's" if ctx.chat_kind == "group" else "your")
            + " collection. Nothing was saved yet.",
            ok=False,
            actions=(DeclaredAction("📋 /liststickers",
                                    "/liststickers"),
                     _help_action(kind)))
    if action in ("sticker_react_sequence", "emoji_react_sequence") \
            and not ctx.quoted_key:
        return _result(
            kind, action,
            f"Quote (reply to) the message to react to, with "
            f"/{kind} {tail}".rstrip()
            + " — reactions need a target message. Nothing was sent.",
            ok=False, actions=(_help_action(kind),))
    out = services.stickers.handle_command(
        text, actor, quoted_key=key, quoted_media=ctx.quoted_media)
    reply = str(out.get("reply") or "")
    if out.get("ok") and action in ("sticker_react_sequence",
                                    "emoji_react_sequence"):
        reply += _fake_note(services)
    actions = ()
    if out.get("ok") and action == "save_sticker":
        actions = (DeclaredAction("📋 /liststickers", "/liststickers"),)
    return _result(kind, action, reply, ok=bool(out.get("ok")),
                   data={k: v for k, v in out.items()
                         if k not in ("reply", "intent")},
                   actions=actions)


# ── themes ───────────────────────────────────────────────────────────

def _dispatch_themes(kind: str, tail: str, ctx: CommandContext,
                     services: Wave26Services) -> Wave26Result:
    from ...themes.commands import parse_command
    from ...themes.models import Actor, ChatKind, ChatRef, Role
    from ...themes.preflight import SenderContext

    text = f"/{kind} {tail}".strip()
    parsed = parse_command(text)
    if not parsed.ok or parsed.intent is None:
        pending = None
        if kind == "bubblecolor" and not tail.strip():
            pending = _pending(
                kind, "/bubblecolor ",
                "Send a preset name or #RRGGBB as your next message "
                "— or any /command to cancel.")
        return _result(kind, DECLARED_ACTIONS[kind][0],
                       parsed.reply or f"usage: /{kind}", ok=False,
                       pending=pending,
                       actions=(DeclaredAction("🎨 /theme list",
                                               "/theme list"),
                                _help_action(kind)))
    action = parsed.intent.action
    chat_kind = {"group": ChatKind.GROUP, "channel": ChatKind.CHANNEL,
                 "dm": ChatKind.DM}.get(ctx.chat_kind, ChatKind.UNKNOWN)
    chat = ChatRef(tenant_id=ctx.tenant,
                   chat_id=ctx.chat_id or ctx.sender_id,
                   kind=chat_kind,
                   participants=(ctx.sender_id, ctx.chat_id))
    role = Role.ADMIN if (ctx.is_group_admin or ctx.is_owner) \
        else Role.MEMBER
    actor = Actor(id=ctx.sender_id or ctx.chat_id, role=role,
                  is_system_owner=ctx.is_owner)
    # Sender rights as known from the room: an admin sender can edit
    # group info on WhatsApp's default setting; anything else stays
    # honestly unknown (preflight labels the risk, never fakes it).
    sender = SenderContext(
        sender_id=ctx.sender_id or None, role=role,
        provenance={"role": "command-context"})
    image = ctx.quoted_media if kind == "wallpaper" else None
    if action == "set_wallpaper_image" and not image:
        return _result(
            kind, action,
            "🖼️ Attach or quote an image with /wallpaper to set "
            "it as this chat's wallpaper — or /wallpaper stock "
            "<id>, /wallpaper animated <id>, /wallpaper dim "
            "<0..1>. Nothing changed yet.",
            ok=False,
            actions=(DeclaredAction("🔎 /themecheck", "/themecheck"),
                     _help_action(kind)))
    reply = services.themes.handle_command(
        chat, actor, text, image_bytes=image, sender=sender)
    ok = not reply.startswith("⛔")
    if ok and action not in ("list_presets", "check_theme"):
        reply += _fake_note(services)
    actions = ()
    if action == "list_presets":
        actions = (DeclaredAction("🔎 /themecheck", "/themecheck"),)
    elif ok and action not in ("check_theme", "undo_theme"):
        actions = (DeclaredAction("↩ /theme undo", "/theme undo"),
                   DeclaredAction("🔎 /themecheck", "/themecheck"))
    return _result(kind, action, reply, ok=ok,
                   data={"chat_id": chat.chat_id,
                         "tenant_id": ctx.tenant,
                         "transport": "live" if services.live
                         else "fake"},
                   actions=actions)


# ── audiosticker ─────────────────────────────────────────────────────

def _dispatch_audiosticker(kind: str, tail: str, ctx: CommandContext,
                           services: Wave26Services) -> Wave26Result:
    from ...audiosticker.commands import parse_command
    from ...audiosticker.session import Principal

    text = f"/{kind} {tail}".strip()
    has_video = ctx.attachment_kind == "video"
    intent = parse_command(text, has_video_attachment=has_video,
                           has_photo_attachment=
                           ctx.attachment_kind == "photo")
    if intent is None:  # pragma: no cover - kind is ours by construction
        return _result(kind, "help", f"usage: /{kind}", ok=False)
    action = intent.kind.value
    if action == "unknown":
        return _result(
            kind, "help",
            intent.reply_hint or f"usage: /{kind} [cancel|status|"
            "pack \"Name\" \"Author\"]",
            ok=False, pending=_pending(
                kind, f"/{kind} pack ",
                "Send the pack name and author as your next message "
                "— or any /command to cancel.")
            if tail.strip().lower().startswith("pack") else None,
            actions=(_help_action(kind),))
    if action == "set_pack" and not intent.pack_author:
        return _result(
            kind, action,
            f'Pack name noted ({intent.pack_name!r}) — send the '
            "pack author as your next message and I'll set both, "
            "or any /command to cancel.",
            ok=False, pending=_pending(
                kind, f'/{kind} pack "{intent.pack_name}" ',
                "Send the pack author as your next message."))
    principal = Principal(tenant_id=ctx.tenant,
                          user_id=ctx.sender_id or ctx.chat_id,
                          chat_id=ctx.chat_id or ctx.sender_id)
    if action in ("status", "cancel") and services._audiosticker is None:
        # Read/cancel on an absent store creates nothing (parity query).
        from ...audiosticker.query import audiosticker_query
        out = audiosticker_query(
            "session" if action == "status" else "cancel",
            root=str(services.home), tenant_id=ctx.tenant,
            user_id=principal.user_id, chat_id=principal.chat_id)
        if action == "status":
            reply = (f"Audio sticker: {out['session']['state']}"
                     if out.get("ok") else
                     "No active audio-sticker session.")
        else:
            reply = out.get("reply") or \
                "No active audio-sticker session to cancel."
        return _result(kind, action, reply, data={
            "tenant_id": ctx.tenant,
            "transport": "live" if services.live else "fake"})
    try:
        reply = services.audiosticker.handle_command(
            principal, text, has_video_attachment=has_video,
            video_ref=ctx.attachment_ref if has_video else "")
    except Exception as exc:  # media pipeline honesty, never silence
        return _result(kind, action,
                       f"⛔ audio sticker failed: "
                       f"{type(exc).__name__}: {exc}", ok=False)
    reply = str(reply or "")
    if action == "arm_video":
        reply = (f"✅ audio sticker built ({reply})"
                 + _fake_note(services))
    actions = ()
    if action == "arm":
        actions = (DeclaredAction(f"✖ /{kind} cancel",
                                  f"/{kind} cancel"),
                   DeclaredAction(f"🔎 /{kind} status",
                                  f"/{kind} status"))
    return _result(kind, action, reply, data={
        "tenant_id": ctx.tenant,
        "transport": "live" if services.live else "fake"},
        actions=actions)


# ── birthdays ────────────────────────────────────────────────────────

_BDAY_FLAGS = ("--groups", "--age", "--wishes")


def _dispatch_birthdays(kind: str, tail: str, ctx: CommandContext,
                        services: Wave26Services) -> Wave26Result:
    from ...birthdays.intents import parse_command
    from ...birthdays.models import ConsentState

    flags = {f for f in _BDAY_FLAGS if f in tail.split()}
    clean_tail = " ".join(t for t in tail.split()
                          if t not in _BDAY_FLAGS)
    intent = parse_command(f"/{kind} {clean_tail}".strip())
    if intent is None:  # pragma: no cover - kind is ours
        return _result(kind, DECLARED_ACTIONS[kind][0],
                       f"usage: /{kind}", ok=False)
    action = intent.intent
    args = intent.args
    svc = services.birthdays
    tenant = ctx.tenant
    me = ctx.sender_id
    if me and args.get("contact_id") == "me":
        args = {**args, "contact_id": me}

    if args.get("error"):
        pending = None
        if kind in ("birthday", "bday") and not clean_tail:
            pending = _pending(
                kind, f"/{kind} add {me} ",
                "Send your birthday (YYYY-MM-DD or --MM-DD) as your "
                "next message and I'll record it — or any /command "
                "to cancel.") if me else None
        return _result(
            kind, action,
            f"⛔ {args['error']}\n"
            "Shapes: /birthday add <id> <YYYY-MM-DD|--MM-DD> [name] "
            "[--groups] [--age] [--wishes] · /birthday show <id> · "
            "/birthday opt-in|opt-out <id> · /birthday wish <id> "
            "<message…> · /birthday forget <id> · /birthdays "
            "[upcoming [days]|today|banner]",
            ok=False, pending=pending,
            actions=(DeclaredAction("🎂 /birthdays", "/birthdays"),
                     _help_action(kind)))

    # Wave 235: delegate to the one birthdays_query (endpoint/chat
    # parity); legacy reply shapes kept here.
    from ...birthdays.query import birthdays_query
    trusted = bool(ctx.is_owner or ctx.is_group_admin)
    def _q(qaction, **kw):
        return birthdays_query(qaction, tenant_id=tenant,
                               actor_id=me or "anonymous",
                               service=svc, trusted_admin=trusted,
                               limit=100, **kw)
    try:
        if action == "birthday.manage":
            return _result(
                kind, action,
                "🎂 Birthdays, per tenant and consent-first: "
                "/birthday add <id> <YYYY-MM-DD|--MM-DD> [name] "
                "records (your own add opts you in; someone else's "
                "stays invisible until they opt in) · /birthday "
                "show|opt-in|opt-out|forget <id> · /birthday wish "
                "<id> <message…> schedules a wish · /birthdays "
                "lists what's coming up.",
                actions=(DeclaredAction("🎂 /birthdays", "/birthdays"),))
        if action == "birthday.add":
            out = _q("add", contact_id=args["contact_id"],
                     name=args["display_name"], date=args["date"],
                     share_in_groups="--groups" in flags,
                     show_age="--age" in flags,
                     receive_wishes="--wishes" in flags)
            if not out.get("ok"):
                return _result(kind, action, f"⛔ {out.get('error')}",
                               ok=False, actions=(_help_action(kind),))
            contact = out["contact"]
            state = ("opted in" if contact["consent"] == "opted_in"
                     else "pending — invisible until they opt in "
                     f"(/birthday opt-in {args['contact_id']})")
            return _result(kind, action,
                f"🎂 recorded {contact['display_name']}: "
                f"{args['date']} ({state}) in this tenant.",
                data={"contact_id": args["contact_id"],
                      "consent": contact["consent"],
                      "tenant_id": tenant})
        if action == "birthday.show":
            out = _q("show", contact_id=args["contact_id"])
            if not out.get("ok"):
                return _result(kind, action,
                               f"⛔ {out.get('error')}", ok=False)
            contact = out["contact"]
            return _result(kind, action,
                f"🎂 {contact['display_name']}: "
                f"{contact.get('birthday', '')} "
                f"(consent: {contact['consent']}"
                f"{', groups' if contact['share_in_groups'] else ''}"
                f"{', age shown' if contact['show_age'] else ''}"
                f"{', wishes on' if contact['receive_wishes'] else ''})",
                data={"contact_id": contact["contact_id"],
                      "consent": contact["consent"]})
        if action == "birthday.consent":
            opt_in = args.get("action") == "opt-in"
            out = _q("consent", contact_id=args["contact_id"],
                     consent="opted_in" if opt_in else "opted_out",
                     share_in_groups=(bool(args.get("share_in_groups"))
                                      or "--groups" in flags)
                     if opt_in else None,
                     show_age=(bool(args.get("show_age"))
                               or "--age" in flags) if opt_in else None,
                     receive_wishes=(bool(args.get("receive_wishes"))
                                     or "--wishes" in flags)
                     if opt_in else None)
            if not out.get("ok"):
                reply = out.get("error", "consent refused")
                if "personal" in reply:
                    reply = ("Consent is personal: only "
                             f"{args['contact_id']} themselves (or a "
                             "group admin) can change it. "
                             "Nothing changed.")
                return _result(kind, action, reply, ok=False)
            contact = out["contact"]
            return _result(kind, action,
                f"🎂 {contact['display_name']} is now "
                f"{'opted in' if opt_in else 'opted out'} in this tenant.",
                data={"contact_id": args["contact_id"],
                      "consent": contact["consent"]})
        if action == "birthday.forget":
            out = _q("forget", contact_id=args["contact_id"],
                     confirm=True)
            if not out.get("ok"):
                return _result(kind, action,
                    "Only the person themselves (or a group admin) "
                    "can erase a birthday record. Nothing changed."
                    if out.get("error_kind") == "refused"
                    else f"⛔ {out.get('error')}", ok=False)
            return _result(kind, action,
                f"🗑 erased {args['contact_id']}'s birthday record "
                "in this tenant.", ok=True)
        if action == "birthday.wish":
            out = _q("wish", contact_id=args["contact_id"],
                     message=args["message"])
            if not out.get("ok"):
                return _result(kind, action, f"⛔ {out.get('error')}",
                               ok=False, actions=(_help_action(kind),))
            wish = out["wish"]
            return _result(kind, action,
                "🎂 wish " + ("scheduled" if out.get("created")
                              else "already scheduled")
                + f" for {args['contact_id']} on "
                f"{wish['occurrence']} — it sends only if their "
                "wish consent still stands then.",
                data={"wish_id": wish["wish_id"],
                      "occurrence": wish["occurrence"],
                      "created": out.get("created")})
        if action in ("birthday.list", "birthday.today",
                      "birthday.banner"):
            in_group = ctx.chat_kind in ("group", "channel")
            if action == "birthday.banner" and in_group:
                members = ctx.member_ids or ((me,) if me else ())
                out = _q("banner", group_id=ctx.chat_id,
                         member_ids=list(members), within_days=7)
                entries = out.get("items", [])
                reply = "\n".join(e["text"] for e in entries) or (
                    "🎂 no opted-in birthdays today or in the next "
                    "7 days in this group.")
                return _result(kind, action, reply, data={
                    "entries": len(entries),
                    "intents": out.get("intents", []),
                    "tenant_id": tenant})
            days = 0 if action == "birthday.today" else int(
                args.get("within_days", 30))
            out = _q("upcoming", within_days=days,
                     group_visible_only=in_group)
            entries = out.get("items", [])
            if not entries:
                return _result(kind, action,
                    "🎂 no opted-in birthdays "
                    + ("today" if days == 0
                       else f"in the next {days} days")
                    + " in this tenant. Add yours: "
                    f"/birthday add {me or '<id>'} <YYYY-MM-DD> --groups")
            return _result(kind, action,
                "\n".join(e["text"] for e in entries),
                data={"entries": entries, "tenant_id": tenant})
    except (KeyError, ValueError) as exc:
        return _result(kind, action, f"⛔ {exc}", ok=False,
                       actions=(_help_action(kind),))
    return _result(kind, action, f"⛔ unhandled birthday action "
                   f"{action}", ok=False)  # pragma: no cover

# ── richmsg ──────────────────────────────────────────────────────────

_RICH_USAGE = (
    "usage: /richmsg [catalog] · /richmsg buttons <body> | <btn> | "
    "<btn>… · /richmsg poll <question> | <opt> | <opt>… · "
    "/richmsg location <lat> <lon> [name…] · /richmsg template "
    "<name> [lang] [params…] · /card <amount> <currency> [note…] "
    "(labelled creative card, preview only)")


def _card(kind: str, tail: str, ctx: CommandContext,
          services: Wave26Services) -> Wave26Result:
    from ...richmsg.core import exponent

    parts = tail.split(None, 2)
    if len(parts) < 2:
        return _result(
            kind, "richmsg.card",
            "usage: /card <amount> <currency> [note…] — e.g. "
            "/card 250.00 USD thanks for lunch. Creative cards are "
            "always labelled NOT A REAL PAYMENT REQUEST.",
            ok=False,
            pending=_pending(
                kind, f"/{kind} ",
                "Send amount, currency and an optional note as "
                "your next message (e.g. 250.00 USD lunch) — or "
                "any /command to cancel."),
            actions=(_help_action(kind),))
    amount_s, currency = parts[0], parts[1].upper()
    note = parts[2] if len(parts) > 2 else ""
    try:
        minor = int((Decimal(amount_s.replace(",", ""))
                     * (10 ** exponent(currency))).to_integral_value())
    except (InvalidOperation, ValueError):
        return _result(kind, "richmsg.card",
                       "⛔ amount is not a number; "
                       "try /card 250.00 USD", ok=False)
    try:
        bundle = services.richmsg.creative_payment_card(
            tenant_id=ctx.tenant, amount_minor=minor,
            currency=currency,
            request_from=ctx.sender_name or ctx.sender_id
            or "this chat",
            note=note, seed=f"{ctx.tenant}:{ctx.sender_id}",
            personal={"name": ctx.sender_name or "friend"})
    except Exception as exc:
        return _result(kind, "richmsg.card", f"⛔ {exc}", ok=False)
    return _result(
        kind, "richmsg.card",
        bundle["preview_text"]
        + "\n(labelled creative card — preview only, nothing was "
          "sent and no payment was requested)",
        data={"spec": bundle["spec"], "telegram": bundle["telegram"],
              "tenant_id": ctx.tenant})


def _dispatch_richmsg(kind: str, tail: str, ctx: CommandContext,
                      services: Wave26Services) -> Wave26Result:
    from ...richmsg import core
    from ...richmsg.catalog import BY_KEY, catalog_summary
    from ...richmsg.preview import render_text_preview

    if kind == "card":
        return _card(kind, tail, ctx, services)
    verb, _, rest = tail.strip().partition(" ")
    verb = verb.lower()

    def _send(action: str, spec: dict) -> Wave26Result:
        try:
            receipt = services.richmsg.send_direct(
                ctx.tenant, spec, ctx.chat_id or ctx.sender_id)
        except Exception as exc:
            return _result(kind, action, f"⛔ {exc}", ok=False)
        return _result(
            kind, action,
            render_text_preview(spec) + _fake_note(services),
            data={"spec": spec, "receipt": receipt,
                  "tenant_id": ctx.tenant})

    try:
        if verb in ("", "catalog", "kinds", "list", "help"):
            summary = catalog_summary()
            kinds = ", ".join(sorted(BY_KEY))
            return _result(
                kind, "richmsg.catalog",
                f"🧩 rich messages: {summary['total']} catalogued "
                f"kinds ({summary['provenance']}).\n{kinds}\n"
                + _RICH_USAGE,
                data={"summary": summary},
                actions=(DeclaredAction("🃏 /card", "/card"),
                         _help_action(kind)))
        if verb == "card":
            return _card(kind, rest, ctx, services)
        if verb == "buttons":
            pieces = [p.strip() for p in rest.split("|")
                      if p.strip()]
            if len(pieces) < 2:
                return _result(
                    kind, "richmsg.buttons",
                    "usage: /richmsg buttons <body> | <button> | "
                    "<button>…", ok=False,
                    pending=_pending(
                        kind, "/richmsg buttons ",
                        "Send body and buttons separated by | as "
                        "your next message — or any /command to "
                        "cancel."))
            spec = core.build_interactive_buttons(
                body=pieces[0],
                buttons=[{"id": f"b{i + 1}", "text": t}
                         for i, t in enumerate(pieces[1:])])
            return _send("richmsg.buttons", spec)
        if verb == "poll":
            pieces = [p.strip() for p in rest.split("|")
                      if p.strip()]
            if len(pieces) < 3:
                return _result(
                    kind, "richmsg.poll",
                    "usage: /richmsg poll <question> | <option> | "
                    "<option>… (2–12 options)", ok=False,
                    pending=_pending(
                        kind, "/richmsg poll ",
                        "Send question and options separated by | "
                        "as your next message — or any /command "
                        "to cancel."))
            return _send("richmsg.poll", core.build_poll(
                question=pieces[0], options=pieces[1:]))
        if verb == "location":
            parts = rest.split(None, 2)
            if len(parts) < 2:
                return _result(
                    kind, "richmsg.location",
                    "usage: /richmsg location <lat> <lon> [name…]",
                    ok=False)
            return _send("richmsg.location", core.build_location(
                lat=float(parts[0]), lon=float(parts[1]),
                name=parts[2] if len(parts) > 2 else ""))
        if verb == "template":
            parts = rest.split()
            if not parts:
                return _result(
                    kind, "richmsg.template",
                    "usage: /richmsg template <name> [lang] "
                    "[params…]", ok=False)
            lang = parts[1] if len(parts) > 1 and re.fullmatch(
                r"[a-z]{2}(_[A-Z]{2})?", parts[1]) else "en"
            params = parts[2:] if lang != "en" or (
                len(parts) > 1 and parts[1] == "en") else parts[1:]
            return _send("richmsg.template",
                         core.build_template_message(
                             template_name=parts[0], language=lang,
                             params=params))
    except Exception as exc:
        return _result(kind, f"richmsg.{verb}" if verb in (
            "buttons", "poll", "location", "template", "catalog")
            else "richmsg.catalog",
            f"⛔ {exc}\n{_RICH_USAGE}", ok=False)
    return _result(kind, "richmsg.catalog",
                   f"⛔ unknown richmsg verb\n{_RICH_USAGE}",
                   ok=False, actions=(_help_action(kind),))


# ── entry points ─────────────────────────────────────────────────────

def handle_wave26_command(
        kind: str, tail: str = "",
        ctx: CommandContext | None = None,
        services: Wave26Services | None = None) -> Wave26Result | None:
    """Dispatch one registered kind.  ``None`` = not a wave-26 kind
    (the caller keeps its ordinary behaviour); a result always has
    a non-empty reply.  Never raises."""
    kind = str(kind or "").strip().lstrip("/").lower()
    kind = kind.partition("@")[0]
    if kind not in WAVE26_KINDS:
        return None
    ctx = ctx or CommandContext()
    services = services or default_services(ctx.home)
    tail = str(tail or "").strip()
    try:
        if kind in _STICKER_KINDS:
            return _dispatch_stickers(kind, tail, ctx, services)
        if kind in _THEME_KINDS:
            return _dispatch_themes(kind, tail, ctx, services)
        if kind in _AUDIO_KINDS:
            return _dispatch_audiosticker(kind, tail, ctx, services)
        if kind in _BIRTHDAY_KINDS:
            return _dispatch_birthdays(kind, tail, ctx, services)
        return _dispatch_richmsg(kind, tail, ctx, services)
    except Exception as exc:  # never silent, never a crash upstream
        from .failures import record_failure
        record_failure(f"wave26_commands.{kind}", exc)
        return Wave26Result(
            False, kind, DECLARED_ACTIONS[kind][0],
            f"⛔ /{kind} failed: {type(exc).__name__}: {exc}")


_TEXT_RE = re.compile(r"^[./!]([A-Za-z][A-Za-z0-9-]*)(?:@\w+)?\s*(.*)$",
                      re.DOTALL)


def handle_wave26_text(
        text: str, ctx: CommandContext | None = None,
        services: Wave26Services | None = None) -> Wave26Result | None:
    """Dispatch a raw command line (``/theme emerald``, ``.saudio``);
    ``None`` when the text is not a wave-26 command at all."""
    m = _TEXT_RE.match(str(text or "").strip())
    if not m:
        return None
    return handle_wave26_command(m.group(1), m.group(2), ctx, services)
