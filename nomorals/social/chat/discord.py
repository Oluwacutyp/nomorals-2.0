"""Discord adapter — **your own account** (discord.py user client).

Like the Telegram side (Telethon userbot), this runs as *you*: the token is
your personal account token (copied once from the browser — see ``nm
discord --guide``), so the companion sees and texts exactly what you can:

* every DM on your account — reply, follow up, and start new ones
  (``start_dm`` opens a DM with anyone by id, or by username if you've
  ever seen them: a DM, or a server you're both in)
* every server you're a member of — text channels and threads map to group
  chats, so games, long conversations and media all work there
* new members: when someone joins one of your servers the adapter reports
  it (``on_new_member``) so the brain can decide to say hi *first* — each
  person is offered once, deduplicated across restarts

The one honest caveat, kept in plain sight: Discord's ToS reserves
automation for bot accounts, so a user client is done at your own risk —
the account running it is the one on the line. Enable with
``chat.discord_enabled = true`` + ``NM_CHAT_DISCORD_TOKEN``; see
``nm chat doctor`` for a per-platform setup check.

The client owns its asyncio loop inside ``run()``; ``send``/``typing``/
``history``/``start_dm`` are called from other threads and are marshaled
onto that loop with ``run_coroutine_threadsafe``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import threading
import time
from typing import Any, Callable

from ...core.errors import ValidationError
from ...core.logging_setup import get_logger
from .base import ChatAdapter, ChatKind, ChatMessage, ChatRef, IncomingHandler, MediaRef, SendResult
from .failures import record_failure
from .live_edit import LiveEditQueue

__all__ = ["DiscordAdapter"]


def _is_command_text(text: str) -> bool:
    """True when *text* parses as a registered Devon command —
    the runtime's own verdict (``parse_control``), mirroring the
    WhatsApp adapter's recognizer so an owner command promoted
    here would actually dispatch there."""
    if not (text or "").strip().startswith("/"):
        return False
    try:
        from .control import parse_control

        return parse_control(text) is not None
    except Exception as exc:  # noqa: BLE001 - never breaks intake
        record_failure("discord._is_command_text", exc)
        return False

_log = get_logger(__name__)


def _discord_envelope(message: Any, text: str) -> dict[str, Any]:
    """The defense envelope (brief §1.3) from a discord.py
    message object: resolved mentions, @everyone, the first
    attachment's metadata, sticker format, reply depth."""
    mentions = [str(u.id) for u in
                (getattr(message, "mentions", None) or [])]
    entities: list[dict[str, Any]] = [
        {"type": "mention", "offset": 0, "length": 0,
         "user_id": m} for m in mentions]
    if getattr(message, "mention_everyone", False):
        entities.append({"type": "mention_everyone", "offset": 0,
                         "length": 0})
    media: dict[str, Any] | None = None
    atts = list(getattr(message, "attachments", ()) or ())
    if atts:
        first = atts[0]
        ctype = str(getattr(first, "content_type", "") or "")
        fname = str(getattr(first, "filename", "") or "")
        media = {"kind": ctype.split("/")[0] or "file",
                 "width": getattr(first, "width", None),
                 "height": getattr(first, "height", None),
                 "bytes": getattr(first, "size", None),
                 "mime": ctype, "count": len(atts)}
        if "." in fname:
            media["ext"] = fname.rsplit(".", 1)[-1].lower()
    sticker: dict[str, Any] | None = None
    stickers = list(getattr(message, "stickers", ()) or ())
    if stickers:
        s0 = stickers[0]
        sticker = {"animated": getattr(s0, "format_type", 0)
                   in (2, 3, 4),
                   "bytes": None,
                   "key": str(getattr(s0, "id", "") or ""),
                   "pack": str(getattr(s0, "name", "") or "")}
    return {"entities": entities, "mentions": mentions,
            "media": media, "forward": None,
            "quote_depth": 1 if getattr(message, "reference",
                                         None) else 0,
            "quoted_chars": 0, "sticker": sticker,
            "raw_len": len(text),
            # A poll message, when discord.py reports one.
            "poll": bool(getattr(message, "poll", None))}


def _discord_raw_envelope(data: dict[str, Any], text: str
                          ) -> dict[str, Any]:
    """The same envelope from a raw gateway update dict (the
    antiedit feed carries raw payloads, not message objects)."""
    mentions = [str(u.get("id")) for u in
                (data.get("mentions") or [])
                if isinstance(u, dict) and u.get("id")]
    entities: list[dict[str, Any]] = [
        {"type": "mention", "offset": 0, "length": 0,
         "user_id": m} for m in mentions]
    if data.get("mention_everyone"):
        entities.append({"type": "mention_everyone", "offset": 0,
                         "length": 0})
    media: dict[str, Any] | None = None
    atts = data.get("attachments") or []
    if atts and isinstance(atts[0], dict):
        first = atts[0]
        ctype = str(first.get("content_type") or "")
        fname = str(first.get("filename") or "")
        media = {"kind": ctype.split("/")[0] or "file",
                 "width": first.get("width"),
                 "height": first.get("height"),
                 "bytes": first.get("size"), "mime": ctype,
                 "count": len(atts)}
        if "." in fname:
            media["ext"] = fname.rsplit(".", 1)[-1].lower()
    return {"entities": entities, "mentions": mentions,
            "media": media, "forward": None, "quote_depth": 0,
            "quoted_chars": 0, "sticker": None,
            "raw_len": len(text),
            # A poll message, when the gateway payload carries one.
            "poll": bool(data.get("poll"))}


class DiscordAdapter(ChatAdapter):
    """A discord.py bot: DMs + server text channels, official API only."""

    name = "discord"
    supported_kinds = (ChatKind.DM, ChatKind.GROUP)

    #: callback(guild_name: str, member: dict) -> None, fired (at most once
    #: per member, across restarts) when someone joins one of your servers
    NewMemberCallback = Callable[[str, dict[str, Any]], None]

    def __init__(
        self,
        *,
        token: str,
        channel_allow: str = "",
        media_dir: str = "data/media/discord",
        greet_new: bool = True,
        on_new_member: "DiscordAdapter.NewMemberCallback | None" = None,
    ) -> None:
        super().__init__(media_dir=media_dir)
        if not token:
            raise ValidationError("discord token is empty", field="token")
        self.token = token
        self.channel_allow = {c.strip() for c in channel_allow.split(",") if c.strip()}
        self.greet_new = bool(greet_new)
        self.on_new_member = on_new_member
        self._bot: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._me: Any = None
        #: The discord module, captured inside ``run()``. ``import discord``
        #: stays lazy (the dependency is optional), but every method that
        #: touches the API goes through this instead of a bare ``discord``
        #: name — a NameError used to make every ``send_media`` and every
        #: ``send`` with ``reply_to`` fail.
        self._discord_mod: Any = None
        self._greeted_members: set[str] = self._load_greeted()
        #: Origin tracking for derived buttons (buttons everywhere,
        #: 2026-12-12): the last inbound command per chat, trusted
        #: only when that message WAS the command — the Telegram /
        #: WhatsApp adapters' rule, mirrored. This adapter rendered
        #: authored buttons but never derived any.
        self._last_command: dict[str, str] = {}
        self._last_inbound_was_command: dict[str, bool] = {}
        # Live-edit queue (wave 18): own messages are editable
        # (fetch + message.edit, view-carrying); the queue gives
        # this route the same coalescing/throttle/final contract
        # as Telegram/WhatsApp instead of unthrottled edits.
        self._live_edit = LiveEditQueue(self._send_live_edit)
        # Fetched message objects by (chat_id, message_id): a live
        # edit used to pay fetch_channel + fetch_message + edit
        # (3 RTT) EVERY tick; the object edits directly (1 RTT).
        self._live_msg_cache: dict[tuple[str, str], Any] = {}
        #: Message ids THIS adapter sent (wave 18): on a user
        #: account Devon's own sends echo back through on_message
        #: with author == us, exactly like the owner typing on
        #: his phone. The id registry tells her echoes apart
        #: from his typing — the loop guard the old
        #: drop-everything-own filter bought by also silencing
        #: every owner command. Bounded by count and age.
        self._sent_ids: dict[str, float] = {}

    def _note_sent_id(self, message_id: str) -> None:
        message_id = str(message_id or "")
        if not message_id:
            return
        now = time.time()
        sent_ids = getattr(self, "_sent_ids", None)
        if sent_ids is None:
            sent_ids = self._sent_ids = {}
        sent_ids[message_id] = now
        if len(self._sent_ids) > 512:
            stale = [k for k, ts in self._sent_ids.items()
                     if now - ts > 600.0]
            for k in stale:
                self._sent_ids.pop(k, None)
            while len(self._sent_ids) > 512:
                oldest = min(self._sent_ids,
                             key=lambda k: self._sent_ids[k])
                self._sent_ids.pop(oldest, None)

    def _own_message_verdict(self, *, message_id: str, text: str,
                             kind: str,
                             is_self_dm: bool) -> dict[str, Any]:
        """Fate of a message authored by the paired account
        itself (wave 18, the WhatsApp self-chat class on this
        surface): the old guard dropped EVERY author==me
        message, so a /help the owner typed on his phone — in
        his Discord self-DM, a DM, or a server channel — earned
        total silence while other surfaces answered.

        * Devon's own acked send echoing back: persist-only
          (``own_reply``), never a turn — no reply loop.
        * Self-DM (the DM peer IS the account): first-class
          owner surface, plain text and commands alike
          (``self_chat``), like WhatsApp Message-yourself and
          Telegram Saved Messages.
        * A registered command in a DM/channel: an owner turn
          (``owner_command``), the same summons as WhatsApp.
        * Plain own conversation elsewhere: persist-only
          own-echo with a named reason, never answered as-him.
        Returns meta stamps plus ``incoming``."""
        sent_ts = self._sent_ids.get(str(message_id or ""))
        if sent_ts is not None and time.time() - sent_ts <= 600.0:
            return {"incoming": False, "own_message": True,
                    "own_reply": True, "from_owner": True,
                    "own_ignored_reason": "own_reply_echo"}
        if is_self_dm:
            return {"incoming": True, "self_chat": True,
                    "from_owner": True}
        if _is_command_text(text):
            return {"incoming": True, "owner_command": True,
                    "from_owner": True}
        return {"incoming": False, "own_message": True,
                "from_owner": True,
                "own_ignored_reason": (
                    "unknown_command"
                    if str(text or "").strip().startswith("/")
                    else "plain_own_text")}

    def _dc(self) -> Any:
        """The discord module, however we can get it. Never raises."""
        if self._discord_mod is not None:
            return self._discord_mod
        try:
            import discord as _discord  # type: ignore[import-not-found]

            self._discord_mod = _discord
            return _discord
        except Exception:  # noqa: BLE001 - dependency genuinely missing
            return None

    def _me_id(self) -> str:
        """This account's user id, or "" before the ready event."""
        try:
            return str(getattr(self._me, "id", "") or "")
        except Exception as exc:  # noqa: BLE001
            record_failure('discord.DiscordAdapter._me_id', exc)
            return ""

    def _mentions_me(self, message: Any) -> bool:
        """True when the gateway tagged this account (or named it)."""
        me_id = self._me_id()
        try:
            for user in getattr(message, "mentions", ()) or ():
                if str(getattr(user, "id", "") or "") == me_id and me_id:
                    return True
        except Exception:  # noqa: BLE001 - mentions list unreadable
            pass
        # Fallback for user clients where the mentions array is empty:
        # a raw @username in the text.
        try:
            text = str(getattr(message, "content", "") or "").lower()
            name = str(getattr(self._me, "name", "") or "").lower()
            if me_id and name and f"@{name}" in text:
                return True
        except Exception as exc:  # noqa: BLE001
            record_failure('discord.DiscordAdapter._mentions_me', exc)
        return False

    def _author_identity(self, message: Any) -> tuple[str, str, str]:
        """(display_name, stable_id, username) for the message author."""
        author = getattr(message, "author", None)
        display = str(
            getattr(author, "global_name", "") or getattr(author, "name", "")
            or getattr(author, "display_name", "") or author or "")
        stable = str(getattr(author, "id", "") or "")
        username = str(getattr(author, "name", "") or "")
        return display, stable, username

    # ── newcomer bookkeeping ────────────────────────────────────────────────
    def _greeted_path(self) -> str:
        return os.path.join(self.media_dir, ".greeted.json")

    def _load_greeted(self) -> set[str]:
        try:
            with open(self._greeted_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            return {str(x) for x in data.get("members", [])}
        except Exception as exc:  # noqa: BLE001 - no file yet, corrupt file: start fresh
            record_failure('discord.DiscordAdapter._load_greeted', exc)
            return set()

    def _save_greeted(self) -> None:
        try:
            os.makedirs(self.media_dir, exist_ok=True)
            with open(self._greeted_path(), "w", encoding="utf-8") as fh:
                json.dump({"members": sorted(self._greeted_members)}, fh)
        except Exception as exc:  # noqa: BLE001 - dedupe persistence is best-effort
            _log.debug("discord greeted-state save failed: %s", exc)

    def _fire_new_member(self, guild_name: str, member: Any) -> None:
        """Report a new server member at most once, on a side thread.

        Called from the event loop — the callback may talk to the brain,
        which must never happen inside the gateway loop.
        """
        if not self.on_new_member or not self.greet_new:
            return
        user_id = str(getattr(member, "id", "") or "")
        if not user_id or user_id in self._greeted_members:
            return
        self._greeted_members.add(user_id)
        self._save_greeted()

        def _job() -> None:
            try:
                self.on_new_member(
                    str(guild_name),
                    {
                        "id": user_id,
                        "name": str(getattr(member, "global_name", "") or getattr(member, "name", "") or user_id),
                        "tag": str(member),
                        "joined": str(getattr(member, "joined_at", "") or ""),
                    },
                )
            except Exception:  # noqa: BLE001 - one bad greeting must not kill the loop
                _log.exception("discord new-member callback failed for %s", user_id)

        threading.Thread(target=_job, name=f"discord-new-member-{user_id}", daemon=True).start()

    def preflight(self) -> None:
        """Reject a BOT token before it's used as an account token.

        A bot token (from the developer portal) would fail obscurely at
        connect time; the user flow needs your *personal* account token.
        """
        try:
            payload = self.token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            data = json.loads(base64.urlsafe_b64decode(payload.encode()))
        except Exception:  # noqa: BLE001 - not a JWT; let connect() surface it
            return
        if data.get("bot"):
            raise ValidationError(
                "that is a BOT token (developer portal) — the Discord companion "
                "runs YOUR account and needs your personal account token; "
                "run `nm chat doctor` for the one-time copy guide",
                field="discord_token",
            )

    # ── helpers ──────────────────────────────────────────────────────────────
    def _allowed(self, channel_id: str, kind: str) -> bool:
        if kind == ChatKind.CHANNEL:
            return False  # the bot API does not post to news channels as a conversation
        if not self.channel_allow:
            return True
        return channel_id in self.channel_allow

    def _run_on_loop(self, coro: Any, timeout: float = 20.0) -> Any:
        if self._loop is None or self._loop.is_closed():
            raise RuntimeError("discord adapter is not connected")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ── inbound ──────────────────────────────────────────────────────────────
    def run(self, handler: IncomingHandler) -> None:
        try:
            import discord
        except ImportError:
            raise RuntimeError(
                "discord.py is not installed: pip install nomorals[chat]"
            ) from None
        # Capture the module so send/send_media (which run on other threads)
        # can reference discord.File / discord.MessageReference.
        self._discord_mod = discord

        # discord.py-self 2.x: user accounts take no intents
        bot = discord.Client()
        self._bot = bot

        @bot.event
        async def on_ready() -> None:  # pragma: no cover - needs a live token
            self._loop = asyncio.get_running_loop()
            self._me = bot.user
            _log.info("discord bot connected as %s", bot.user)

        @bot.event
        async def on_message(message: Any) -> None:
            try:
                author_id = str(getattr(message.author, "id", "") or "")
                me_id = self._me_id()
                is_own = bool(me_id and author_id == me_id)
                if getattr(message.author, "bot", False) and not is_own:
                    return
                channel = message.channel
                if isinstance(channel, discord.DMChannel):
                    chat_id, kind, peer = str(channel.id), ChatKind.DM, str(message.author)
                elif isinstance(channel, (discord.TextChannel, discord.Thread)):
                    # Thread channels are first-class here: the thread's own
                    # channel id is the chat_id, so each thread already gets
                    # its own key, rate window, and memory context.
                    chat_id, kind, peer = str(channel.id), ChatKind.GROUP, str(message.author)
                else:
                    return
                # Own-account messages (wave 18): author == us is
                # the owner typing on another client OR Devon's
                # own send echoing back. The old guard returned
                # here for both — loop-safe and command-deaf: a
                # /help in the Discord self-DM/DM/channel earned
                # the same total silence as the WhatsApp
                # self-chat. The verdict (sent-id loop guard,
                # self-DM first-class, command promotion,
                # persist-only plain conversation) is the
                # WhatsApp/Telegram law on this surface, and own
                # provenance bypasses the channel allowlist like
                # Telegram's Saved Messages allow_check=False.
                own_verdict: dict[str, Any] | None = None
                if is_own:
                    recipient = getattr(channel, "recipient", None)
                    is_self_dm = kind == ChatKind.DM and bool(
                        recipient is not None
                        and str(getattr(recipient, "id", "")
                                or "") == me_id)
                    own_verdict = self._own_message_verdict(
                        message_id=str(
                            getattr(message, "id", "") or ""),
                        text=str(getattr(message, "content", "")
                                 or ""),
                        kind=kind, is_self_dm=is_self_dm)
                elif not self._allowed(chat_id, kind):
                    return
                text = getattr(message, "content", "") or ""
                media: list[MediaRef] = []
                os.makedirs(self.media_dir, exist_ok=True)
                for i, attachment in enumerate(getattr(message, "attachments", ()) or ()):
                    try:
                        fname = f"dc-{int(time.time() * 1000)}-{i}{os.path.splitext(str(attachment.filename or ''))[1] or '.bin'}"
                        path = os.path.join(self.media_dir, fname)
                        await attachment.save(path)
                        # Kind from the content type, like every other
                        # adapter: the old image-or-"file" collapse sent
                        # voice messages and videos to the brain as
                        # generic files, so they were never transcribed
                        # or described. Discord voice messages are audio
                        # attachments the client flags as such — spoken
                        # notes, not song clips.
                        ctype = str(attachment.content_type or "").lower()
                        mkind = "file"
                        is_voice = False
                        if ctype.startswith("image"):
                            mkind = "image"
                        elif ctype.startswith("video"):
                            mkind = "video"
                        elif ctype.startswith("audio"):
                            mkind = "audio"
                            try:
                                ivm = getattr(attachment, "is_voice_message", None)
                                if callable(ivm) and ivm():
                                    mkind, is_voice = "voice", True
                            except Exception as exc:  # noqa: BLE001 - flag is best-effort
                                record_failure('discord.DiscordAdapter.run.on_message', exc)
                        media.append(
                            MediaRef(path=path, mime=str(attachment.content_type or ""),
                                     kind=mkind, is_voice=is_voice,
                                     name=str(attachment.filename or ""))
                        )
                    except Exception as exc:  # noqa: BLE001 - media is best-effort
                        _log.debug("discord media save failed: %s", exc)
                if not text and not media:
                    return
                display, stable_id, username = self._author_identity(message)
                dc_msg = ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=chat_id,
                        kind=kind,
                        title=str(getattr(channel, "name", "") or chat_id),
                        peer=display,
                    ),
                    incoming=(own_verdict["incoming"]
                              if own_verdict is not None
                              else True),
                    text=text,
                    sender=display,
                    sender_id=stable_id,
                    sender_username=username,
                    media=media,
                    message_id=str(message.id),
                    # A reply's target: without it the resolver's
                    # fetch-by-message seam (fetch_media) can never
                    # fire, so reply-media commands (/steal,
                    # /sticker, /convert) saw no reply at all.
                    reply_to=str(getattr(
                        getattr(message, "reference", None),
                        "message_id", "") or ""),
                    mentioned=self._mentions_me(message),
                    ts=(message.created_at.timestamp() if hasattr(message, "created_at") else time.time()),
                )
                self._note_inbound_origin(chat_id, text)
                dc_msg.meta["envelope"] = _discord_envelope(
                    message, text)
                if own_verdict is not None:
                    for _k, _v in own_verdict.items():
                        if _k != "incoming":
                            dc_msg.meta[_k] = _v
                    if not own_verdict["incoming"]:
                        _log.info(
                            "discord: own message in %s "
                            "persist-only (%s)", chat_id,
                            own_verdict.get("own_ignored_reason"))
                if getattr(message, "edited_at", None):
                    dc_msg.meta["edited"] = True
                self._deliver(handler, dc_msg)
            except Exception as exc:  # noqa: BLE001 - one bad message must not kill the bot
                _log.exception("discord on_message failed: %s", exc)

        @bot.event
        async def on_interaction(interaction: Any) -> None:
            # Button taps on our messages re-enter as commands —
            # the interaction path (the surface had none until now).
            try:
                await self._handle_interaction(interaction, handler)
            except Exception as exc:  # noqa: BLE001 - a tap must never
                _log.debug("discord on_interaction failed: %s", exc)  # break the loop

        @bot.event
        async def on_raw_message_delete(payload: Any) -> None:
            # Evidentiary antidelete feed (defense brief §2.1):
            # raw events fire even for messages this session never
            # cached — the surface's own cache decides what
            # evidence exists.
            try:
                if not getattr(payload, "guild_id", None):
                    return
                self._deliver(handler, ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=str(payload.channel_id),
                        kind=ChatKind.GROUP, title=""),
                    incoming=True, text="", sender="", sender_id="",
                    message_id=str(payload.message_id),
                    meta={"service": "delete",
                          "deleted_ids": [str(payload.message_id)],
                          "sender_deleted": True,
                          "deleted_for_everyone": True,
                          "deleted_message_id":
                              str(payload.message_id),
                          "deleted_message_ids":
                              [str(payload.message_id)]}))
            except Exception as exc:  # noqa: BLE001
                _log.debug("discord on_raw_message_delete failed: "
                           "%s", exc)

        @bot.event
        async def on_raw_message_edit(payload: Any) -> None:
            # Evidentiary antiedit feed: the raw update carries
            # the new content + author; the surface holds the old.
            try:
                if not getattr(payload, "guild_id", None):
                    return
                data = getattr(payload, "data", None) or {}
                content = data.get("content")
                if content is None:
                    return  # embed-only edit: nothing to record
                author = data.get("author") or {}
                msg = ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=str(payload.channel_id),
                        kind=ChatKind.GROUP, title=""),
                    incoming=True, text=str(content),
                    sender=str(author.get("global_name")
                               or author.get("username") or ""),
                    sender_id=str(author.get("id") or ""),
                    sender_username=str(
                        author.get("username") or ""),
                    message_id=str(payload.message_id),
                )
                msg.meta["edited"] = True
                msg.meta["envelope"] = _discord_raw_envelope(
                    data, str(content))
                self._deliver(handler, msg)
            except Exception as exc:  # noqa: BLE001
                _log.debug("discord on_raw_message_edit failed: %s",
                           exc)

        @bot.event
        async def on_member_join(member: Any) -> None:
            try:
                guild = getattr(member, "guild", None)
                self._fire_new_member(str(getattr(guild, "name", "") or ""), member)
            except Exception as exc:  # noqa: BLE001
                _log.debug("discord on_member_join failed: %s", exc)

        try:
            bot.run(self.token, log_handler=None)
        except Exception as exc:  # noqa: BLE001 - bad token, network down, ...
            if self.stopped:
                return
            raise exc

    # ── outbound ─────────────────────────────────────────────────────────────
    async def _channel(self, chat: ChatRef) -> Any:
        if chat.kind == ChatKind.DM:
            # This adapter's DM chat ids are CHANNEL ids everywhere:
            # inbound stores ``channel.id`` and ``start_dm()`` returns
            # ``dm.id``. Resolve the channel itself — the old code ran
            # ``fetch_user(chat_id)``, treating a channel snowflake as
            # a user id, so every DM send resolved a wrong/nonexistent
            # user and failed. Fall back to the user interpretation
            # only when no such channel exists (a ref built by hand
            # from a user id).
            try:
                return await self._bot.fetch_channel(int(chat.chat_id))
            except Exception:  # noqa: BLE001 - not a channel id: try user
                user = await self._bot.fetch_user(int(chat.chat_id))
                return await user.create_dm()
        return await self._bot.fetch_channel(int(chat.chat_id))

    # ── buttons (the interaction path) ─────────────────────────────────
    @staticmethod
    def _button_parts(item: Any) -> tuple[str, str, str]:
        """(label, data, style) from a legacy ``(label, data)`` pair,
        a gateway-normalized ``{label, data, style}`` dict, or a rich
        ``Action`` — the Telegram Bot API adapter's
        ``_button_from_item``, same forms."""
        if isinstance(item, dict):
            return (str(item.get("label", "") or ""),
                    str(item.get("data", "") or ""),
                    str(item.get("style", "") or ""))
        if hasattr(item, "to_legacy"):
            label, data = item.to_legacy()
            return (str(label), str(data),
                    str(getattr(item, "style", "") or ""))
        label, data = item
        return (str(label), str(data), "")

    def _view_for(self, buttons: Any) -> Any | None:
        """A discord.ui.View for authored button rows — the same
        construction the Telegram adapters do, in Discord's shape.

        Each authored pair becomes a native Discord button whose
        custom_id IS the callback data — a tap comes back through
        ``on_interaction`` as that command (the Telegram callback
        convention). URL payloads render as native link buttons.
        Real colour: an explicit style wins, else
        ``design.button_style(data)`` (danger red / success green /
        primary blue — never the plain app default). Discord caps a
        view at 5 rows x 5 buttons; beyond 25 the extras are dropped
        with one log line, never a failed send. None when nothing
        attachable remains (or discord.py is unavailable). Never
        raises.
        """
        if not buttons:
            return None
        dc = self._dc()
        if dc is None:
            return None
        try:
            from .design import button_style as _button_style

            ui = dc.ui
            view = ui.View(timeout=None)
            count = 0
            warned = False
            for row in buttons or []:
                for item in row or []:
                    try:
                        label, data, style = self._button_parts(item)
                    except Exception:  # noqa: BLE001 - one bad item
                        continue  # never drops the rest of the row
                    if not label or not data:
                        continue
                    if count >= 25:
                        if not warned:
                            _log.warning(
                                "discord: dropping buttons past the "
                                "view cap of 25")
                            warned = True
                        continue
                    if str(data).startswith(("http://", "https://")):
                        view.add_item(ui.Button(
                            label=label, url=str(data),
                            style=ui.ButtonStyle.link))
                    else:
                        tone = (str(style or "")
                                or _button_style(str(data)))
                        view.add_item(ui.Button(
                            label=label, custom_id=str(data),
                            style=getattr(
                                ui.ButtonStyle, tone,
                                ui.ButtonStyle.primary)))
                    count += 1
            return view if count else None
        except Exception as exc:  # noqa: BLE001 - buttons never eat a send
            record_failure('discord.DiscordAdapter._view_for', exc)
            return None

    async def _handle_interaction(self, interaction: Any,
                                  handler: IncomingHandler) -> None:
        """One Discord button tap → a command.

        Mirrors the Telegram CallbackQuery convention: the tap's
        custom_id IS the command the button was authored with — a tap
        re-enters as ``/`` + data. The synthetic message carries the
        TAPPER as its sender, so every downstream gate judges the tap
        exactly like the tapper typing the command. The interaction is
        acked (deferred) so Discord never shows "interaction failed".
        Never raises.
        """
        try:
            data = getattr(interaction, "data", None) or {}
            if isinstance(data, dict):
                raw = str(data.get("custom_id", "") or "").strip()
            else:
                raw = str(getattr(data, "custom_id", "") or "").strip()
            with contextlib.suppress(Exception):
                response = getattr(interaction, "response", None)
                defer = getattr(response, "defer", None) \
                    if response is not None else None
                if callable(defer):
                    await defer()
            if not raw:
                return
            user = getattr(interaction, "user", None)
            sender_id = str(getattr(user, "id", "") or "")
            who = (str(getattr(user, "global_name", "") or "")
                   or str(getattr(user, "name", "") or "")
                   or sender_id)
            channel = getattr(interaction, "channel", None)
            channel_id = str(
                getattr(interaction, "channel_id", "") or "")
            if not channel_id and channel is not None:
                channel_id = str(getattr(channel, "id", "") or "")
            if not channel_id:
                return
            kind: Any = ChatKind.GROUP
            if channel is not None:
                dc = self._dc()
                dm_cls = getattr(dc, "DMChannel", None) \
                    if dc is not None else None
                if dm_cls is not None and isinstance(channel, dm_cls):
                    kind = ChatKind.DM
            message = getattr(interaction, "message", None)
            text = raw if raw.startswith("/") else f"/{raw}"
            self._deliver(handler, ChatMessage(
                chat=ChatRef(platform=self.name, chat_id=channel_id,
                             kind=kind, title=""),
                incoming=True, text=text, sender=who,
                sender_id=sender_id,
                sender_username=str(getattr(user, "name", "") or ""),
                media=[], reply_to="",
                mentioned=False, ts=time.time(),
                message_id=f"cb_{getattr(message, 'id', '') or ''}",
                meta={"callback_query": True,
                      "tapped_message_id": str(
                          getattr(message, "id", "") or "")},
            ))
        except Exception as exc:  # noqa: BLE001 - a tap must never
            record_failure(                # break the event loop
                'discord.DiscordAdapter._handle_interaction', exc)

    def _note_inbound_origin(self, chat_id: str, text: str) -> None:
        """Record one delivered message's origin for derivation."""
        try:
            body = str(text or "").strip()
            self._last_inbound_was_command[str(chat_id)] = \
                body.startswith("/")
            if body.startswith("/"):
                self._last_command[str(chat_id)] = body
            if len(self._last_command) > 256:
                self._last_command.pop(
                    next(iter(self._last_command)), None)
        except Exception as exc:  # noqa: BLE001
            record_failure(
                'discord.DiscordAdapter._note_inbound_origin', exc)

    def _derive_buttons(self, chat: ChatRef, text: str, *,
                        origin_command: str | None = None,
                        output_kind: str | None = None,
                        output_meta: dict[str, Any] | None = None
                        ) -> Any:
        """The keyboard a plain send carries when none was
        declared: adaptive kind/content patterns, then the
        content strip — public commands only, this bot sits in
        public servers and an owner command's verbs must not
        leak onto a public reply. Never raises."""
        try:
            from .adaptive_buttons import adaptive_buttons_for
            from .content_buttons import content_buttons_for

            if origin_command:
                origin = origin_command
            elif self._last_inbound_was_command.get(chat.chat_id):
                origin = self._last_command.get(chat.chat_id, "")
            else:
                origin = ""
            return (adaptive_buttons_for(
                        output_kind=output_kind,
                        payload=output_meta,
                        origin_command=origin, text=text)
                    or content_buttons_for(text, origin,
                                           public_only=True))
        except Exception as exc:  # noqa: BLE001
            record_failure(
                'discord.DiscordAdapter._derive_buttons', exc)
            return None

    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False,
             output_kind: str | None = None,
             output_meta: dict[str, Any] | None = None,
             origin_command: str | None = None) -> SendResult:
        # Declaring output_kind/output_meta/origin_command is the
        # seam the gateway threads them through; without them a
        # reply here could never earn its derived keyboard.
        if buttons is None and not reply_keyboard:
            buttons = self._derive_buttons(
                chat, text, origin_command=origin_command,
                output_kind=output_kind, output_meta=output_meta)
        started = time.perf_counter()
        dc = self._dc()
        if dc is None:
            return SendResult(ok=False, platform=self.name,
                              error="discord.py is not installed",
                              seconds=time.perf_counter() - started)
        last_error = ""
        for attempt in (1, 2):
            try:

                async def _do() -> Any:
                    channel = await self._channel(chat)
                    kwargs: dict[str, Any] = {}
                    if reply_to:
                        try:
                            kwargs["reference"] = dc.MessageReference(
                                message_id=int(reply_to), channel_id=int(chat.chat_id))
                        except (TypeError, ValueError) as exc:  # noqa: E103 - invalid reply_to id, send without reference
                            record_failure('discord.DiscordAdapter.send._do', exc)
                    view = self._view_for(buttons)
                    if view is not None:
                        kwargs["view"] = view
                    return await channel.send(text, **kwargs)

                message = self._run_on_loop(_do())
                self.stats["sent"] += 1
                self._note_sent_id(str(getattr(message, "id", "")))
                return SendResult(ok=True, platform=self.name,
                                  message_id=str(getattr(message, "id", "")),
                                  seconds=time.perf_counter() - started)
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                # Discord 429: honor the server's own backoff once. (The
                # library usually pre-handles rate limits; this catches the
                # leftover case on user clients.)
                retry_after = getattr(exc, "retry_after", 0) or 0
                if getattr(exc, "status", 0) == 429 and attempt == 1 and retry_after > 0:
                    wait = min(float(retry_after), 10.0) + 0.5
                    _log.info("discord 429 — waiting %.1fs before retry", wait)
                    time.sleep(wait)
                    continue
                break
        self.stats["send_errors"] += 1
        return SendResult(ok=False, platform=self.name, error=last_error,
                          seconds=time.perf_counter() - started)

    def edit_message(self, chat: ChatRef, message_id: str, text: str, *,
                     buttons: list[list[tuple[str, str]]] | None = None,
                     parse_mode: str = "",
                     origin_command: str = "") -> SendResult:
        """Edit one of our own messages in place, carrying the
        keyboard — the reader's page-turns and the funnel's edit
        paths land here. Discord's API can edit own messages; this
        adapter had no edit seam until now (the limits row named it
        absent). A refused edit fails honestly (SendResult ok=False),
        never a second message. ``parse_mode`` is accepted for the
        shared edit signature and ignored — Discord renders the
        Markdown the gateway already converted. Never raises."""
        if buttons is None:
            buttons = self._derive_buttons(
                chat, text, origin_command=origin_command or None)
        started = time.perf_counter()
        dc = self._dc()
        if dc is None:
            return SendResult(ok=False, platform=self.name,
                              error="discord.py is not installed",
                              seconds=time.perf_counter() - started)
        try:
            cache = getattr(self, "_live_msg_cache", None)
            if cache is None:
                cache = self._live_msg_cache = {}
            cache_key = (str(chat.chat_id), str(message_id))

            async def _do() -> Any:
                message = cache.get(cache_key)
                if message is None:
                    channel = await self._channel(chat)
                    message = await channel.fetch_message(
                        int(message_id))
                    if len(cache) > 256:
                        cache.clear()
                    cache[cache_key] = message
                kwargs: dict[str, Any] = {"content": text}
                view = self._view_for(buttons)
                if view is not None:
                    kwargs["view"] = view
                return await message.edit(**kwargs)

            try:
                message = self._run_on_loop(_do())
            except Exception:
                cache.pop(cache_key, None)  # stale object: refetch
                raise
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(getattr(message, "id", "")),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            error = str(exc)
            retry_after = getattr(exc, "retry_after", 0) or 0
            if getattr(exc, "status", 0) == 429 or retry_after:
                error = (f"429 rate limit retry_after "
                         f"{float(retry_after or 1):g} {error}")
            return SendResult(ok=False, platform=self.name,
                              error=error,
                              seconds=time.perf_counter() - started)

    def _send_live_edit(self, chat_id: str, message_id: str,
                        item) -> bool:
        """The live-edit queue's send_fn: one fetch + edit of our
        OWN message. A tick carries an explicit empty button list
        (no derived view mid-stream; an existing view is left
        untouched by edit_message), a final render carries its
        view. A surfaced 429 raises LiveEditRateLimited so the
        queue backs off; discord.py normally honours retry_after
        internally before it ever surfaces."""
        chat = item.context
        if chat is None:
            return False
        buttons = item.buttons
        if buttons is None and not getattr(item, "origin_command", ""):
            buttons = []
        result = self.edit_message(
            chat, message_id, item.text, buttons=buttons,
            origin_command=getattr(item, "origin_command", "") or "")
        if getattr(result, "ok", False):
            return True
        from .live_edit import LiveEditRateLimited, _rate_limit_from_error

        wait = _rate_limit_from_error(
            str(getattr(result, "error", "") or ""))
        if wait is not None:
            raise LiveEditRateLimited(wait)
        return False

    def queue_live_edit(self, chat: ChatRef, message_id: str,
                        text: str, **kwargs: Any) -> bool:
        """Queued live edit (Discord route); ``final=True`` marks
        the terminal render (ticks after it are ignored)."""
        try:
            return bool(self._live_edit.submit(
                str(chat.chat_id), str(message_id), text,
                buttons=kwargs.get("buttons"),
                parse_mode=kwargs.get("parse_mode") or "",
                origin_command=kwargs.get("origin_command") or "",
                context=chat, final=bool(kwargs.get("final")),
                sequence=kwargs.get("sequence"),
                stream=kwargs.get("stream") or ""))
        except Exception:  # noqa: BLE001
            return False

    def supersede_live_edit(self, chat: ChatRef,
                            message_id: str) -> bool:
        try:
            return bool(self._live_edit.supersede(
                str(chat.chat_id), str(message_id)))
        except Exception:  # noqa: BLE001
            return False

    def release_live_edit(self, chat: ChatRef,
                          message_id: str) -> None:
        try:
            self._live_edit.release_final(
                str(chat.chat_id), str(message_id))
        except Exception:  # noqa: BLE001
            pass

    def edit_progress(self, chat: ChatRef, message_id: str,
                      new_text: str) -> dict[str, Any] | None:
        """Queue a live progress edit; never blocks on the network."""
        if not message_id:
            return None
        if self.queue_live_edit(chat, message_id, new_text):
            return {"ok": True, "queued": True}
        return None

    def send_media(self, chat: ChatRef, media: MediaRef, *, caption: str = "",
                   parse_mode: str = "",
                   buttons: list[list[tuple[str, str]]] | None = None,
                   origin_command: str | None = None,
                   output_kind: str | None = None,
                   output_meta: dict[str, Any] | None = None
                   ) -> SendResult:
        # A media-headed reply carries its keyboard on the same
        # message (the view rides channel.send beside the file);
        # undeclared buttons derive from caption + origin.
        if buttons is None:
            buttons = self._derive_buttons(
                chat, caption, origin_command=origin_command,
                output_kind=output_kind, output_meta=output_meta)
        started = time.perf_counter()
        dc = self._dc()
        if dc is None:
            return SendResult(ok=False, platform=self.name,
                              error="discord.py is not installed",
                              seconds=time.perf_counter() - started)
        last_error = ""
        for attempt in (1, 2):
            try:

                async def _do() -> Any:
                    channel = await self._channel(chat)
                    with open(media.path, "rb") as fh:
                        file = dc.File(fh, filename=os.path.basename(media.path))
                    kwargs: dict[str, Any] = {}
                    view = self._view_for(buttons)
                    if view is not None:
                        kwargs["view"] = view
                    return await channel.send(
                        caption or None, file=file, **kwargs)

                message = self._run_on_loop(_do())
                self.stats["sent"] += 1
                self._note_sent_id(str(getattr(message, "id", "")))
                return SendResult(ok=True, platform=self.name,
                                  message_id=str(getattr(message, "id", "")),
                                  seconds=time.perf_counter() - started)
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                retry_after = getattr(exc, "retry_after", 0) or 0
                if getattr(exc, "status", 0) == 429 and attempt == 1 and retry_after > 0:
                    wait = min(float(retry_after), 10.0) + 0.5
                    _log.info("discord 429 — waiting %.1fs before retry", wait)
                    time.sleep(wait)
                    continue
                break
        self.stats["send_errors"] += 1
        return SendResult(ok=False, platform=self.name, error=last_error,
                          seconds=time.perf_counter() - started)

    def react(self, chat: ChatRef, message_id: str, emoji: str) -> SendResult:
        """Place a reaction (§22): Discord accepts any unicode
        emoji, and guild custom emoji as ``<:name:id>``."""
        started = time.perf_counter()
        dc = self._dc()
        if dc is None:
            return SendResult(ok=False, platform=self.name,
                              error="discord.py is not installed",
                              seconds=time.perf_counter() - started)
        try:
            async def _do() -> Any:
                channel = await self._channel(chat)
                message = await channel.fetch_message(int(message_id))
                await message.add_reaction(str(emoji))
                return message

            self._run_on_loop(_do())
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(message_id),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def read_reactions(self, chat: ChatRef,
                       message_id: str) -> dict[str, int]:
        """Live reaction counts on one message (§22) — the read
        path that feeds engagement surfaces. {} on any failure:
        an unreadable message is not an unreacted one, and the
        caller treats {} as 'unknown', not zero."""
        try:
            async def _do() -> dict[str, int]:
                channel = await self._channel(chat)
                message = await channel.fetch_message(int(message_id))
                return {str(reaction.emoji): int(reaction.count)
                        for reaction in (message.reactions or [])}

            return self._run_on_loop(_do())
        except Exception:  # noqa: BLE001 - best-effort read
            return {}

    def fetch_media(self, chat: ChatRef,
                    message_id: str) -> MediaRef | None:
        """Download a message's first attachment into the media
        dir (the Discord seam for /steal — Discord media is not
        file_id-addressable the way Telegram's is)."""
        dc = self._dc()
        if dc is None:
            return None
        try:
            async def _do() -> MediaRef | None:
                channel = await self._channel(chat)
                message = await channel.fetch_message(int(message_id))
                attachments = list(message.attachments or [])
                if not attachments:
                    return None
                att = attachments[0]
                os.makedirs(self.media_dir, exist_ok=True)
                fname = os.path.basename(str(att.filename or "media"))
                path = os.path.join(self.media_dir,
                                    f"{message_id}_{fname}")
                await att.save(path)
                kind = "image"
                ctype = str(getattr(att, "content_type", "") or "")
                if ctype.startswith("video"):
                    kind = "video"
                elif ctype.startswith("audio"):
                    kind = "audio"
                return MediaRef(path=path, mime=ctype, kind=kind,
                                name=fname)

            return self._run_on_loop(_do())
        except Exception:  # noqa: BLE001 - best-effort
            return None

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        """Typing indicator. ``action`` is accepted for the shared protocol
        (the gateway passes it) — Discord only has typing, so "recording"
        maps to the same indicator.

        Fire-and-forget (owner order, 2026-11-01): ONE send_typing is
        scheduled on the adapter loop and this returns at once — the
        indicator must never delay the message it precedes. Discord
        clears it after ~10s server-side; a caller that wants it
        longer re-fires (the runtime's typing tick loop does).
        ``seconds`` stays for the shared protocol; it no longer holds
        anyone.
        """
        if seconds <= 0:
            return False
        if self._loop is None or self._loop.is_closed():
            return False

        async def _do() -> None:
            try:
                channel = await self._channel(chat)
                await channel.send_typing()
            except Exception as exc:  # noqa: BLE001 - cosmetic
                _log.debug("discord typing event failed: %s", exc)

        try:
            asyncio.run_coroutine_threadsafe(_do(), self._loop)
            return True
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord typing failed: %s", exc)
            return False


    def history(self, chat: ChatRef, limit: int = 20, *,
                include_own: bool = False,
                include_bots: bool = False) -> list[ChatMessage]:
        """Recent messages from the channel, oldest first.
        include_own/include_bots default OFF (existing callers
        — the ledger and command handlers — keep the old shape:
        others' messages only, bots and our own skipped);
        with them on, the bot's own messages come back as
        incoming=False and bot authors are kept."""
        try:

            async def _do() -> list[ChatMessage]:
                channel = await self._channel(chat)
                out: list[ChatMessage] = []
                me_id = self._me_id()
                async for message in channel.history(limit=limit, oldest_first=True):
                    author_id = str(getattr(message.author, "id", "") or "")
                    # Skip bots and our own messages — history feeds the
                    # brain's context, and neither is "someone talking to us".
                    if not include_bots \
                            and getattr(message.author, "bot", False):
                        continue
                    is_own = bool(me_id) and author_id == me_id
                    if is_own and not include_own:
                        continue
                    out.append(
                        ChatMessage(
                            chat=chat,
                            incoming=not is_own,
                            text=message.content or "",
                            sender=str(getattr(
                                message.author, "name", "")
                                or message.author),
                            sender_id=author_id,
                            message_id=str(message.id),
                            ts=message.created_at.timestamp() if hasattr(message, "created_at") else time.time(),
                        )
                    )
                return out

            return self._run_on_loop(_do())
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord history failed: %s", exc)
            return []

    # ── people: who's on my account, and DM them first ──────────────────────
    def servers(self) -> list[dict[str, Any]]:
        """Every server this account is a member of."""
        try:

            async def _do() -> list[dict[str, Any]]:
                return [
                    {
                        "id": str(g.id),
                        "name": str(getattr(g, "name", "") or g.id),
                        "members": int(getattr(g, "member_count", 0) or 0),
                    }
                    for g in getattr(self._bot, "guilds", []) or []
                ]

            return self._run_on_loop(_do())
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord servers failed: %s", exc)
            return []

    def members(self, guild: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """People in one of your servers (id or name; default: first server)."""
        try:

            async def _do() -> list[dict[str, Any]]:
                guilds = list(getattr(self._bot, "guilds", []) or [])
                target = None
                for g in guilds:
                    if guild and (str(g.id) == guild or str(getattr(g, "name", "")).lower() == guild.lower()):
                        target = g
                        break
                if target is None and guild and guild.isdigit():
                    for g in guilds:
                        if str(g.id) == guild:
                            target = g
                            break
                if target is None and not guild:  # no name given: first server
                    target = guilds[0] if guilds else None
                if target is None:
                    return []
                people = list(getattr(target, "members", []) or [])
                if not people:  # big server: cache is empty, ask the API
                    people = [m async for m in target.fetch_members(limit=limit)]
                out: list[dict[str, Any]] = []
                for m in people[: max(1, int(limit))]:
                    joined = getattr(m, "joined_at", None)
                    out.append(
                        {
                            "id": str(m.id),
                            "name": str(getattr(m, "global_name", "") or getattr(m, "name", "") or m.id),
                            "tag": str(m),
                            "joined": str(joined) if joined else "",
                        }
                    )
                return out

            return self._run_on_loop(_do(), timeout=30)
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord members failed: %s", exc)
            return []

    def contacts(self, limit: int = 20) -> list[dict[str, Any]]:
        """Recent DM people, most recent conversation first."""
        try:

            async def _do() -> list[dict[str, Any]]:
                channels = list(getattr(self._bot, "get_private_channels", lambda: [])() or [])
                rows: list[tuple[int, dict[str, Any]]] = []
                for ch in channels:
                    user = getattr(ch, "recipient", None)
                    if user is None:
                        continue
                    last = int(getattr(ch, "last_message_id", 0) or 0)
                    rows.append(
                        (
                            last,
                            {
                                "id": str(user.id),
                                "name": str(getattr(user, "global_name", "") or getattr(user, "name", "") or user.id),
                                "tag": str(user),
                                "dm_id": str(ch.id),
                                "last": last,
                            },
                        )
                    )
                rows.sort(key=lambda r: r[0], reverse=True)
                return [r[1] for r in rows[: max(1, int(limit))]]

            return self._run_on_loop(_do())
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord contacts failed: %s", exc)
            return []

    def start_dm(self, target: str) -> ChatRef | None:
        """Open (or find) the DM with a person and hand back its chat ref.

        ``target`` is a user id, or a username you've already seen — in a DM
        or a shared server (Discord has no global username search). The
        ref works with ``send``/``typing``/``history`` exactly like any
        other chat; this is the "say hi first" primitive.
        """
        target = str(target).strip()
        if not target:
            return None
        try:

            async def _do() -> ChatRef | None:
                user: Any = None
                if target.isdigit():
                    user = getattr(self._bot, "get_user", lambda _id: None)(int(target))
                    if user is None:
                        user = await self._bot.fetch_user(int(target))
                else:
                    needle = target.lower()
                    for u in getattr(self._bot, "get_users", lambda: iter(()))():
                        if str(u).lower() == needle or str(getattr(u, "name", "")).lower() == needle:
                            user = u
                            break
                    if user is None:
                        for ch in getattr(self._bot, "get_private_channels", lambda: iter(()))():
                            r = getattr(ch, "recipient", None)
                            if r is not None and (str(r).lower() == needle or str(getattr(r, "name", "")).lower() == needle):
                                user = r
                                break
                    if user is None:
                        for g in getattr(self._bot, "guilds", []) or []:
                            for m in getattr(g, "members", []) or []:
                                if str(m).lower() == needle or str(getattr(m, "name", "")).lower() == needle:
                                    user = m
                                    break
                            if user is not None:
                                break
                if user is None:
                    _log.info("discord start_dm: could not resolve %r (seen DMs/servers only)", target)
                    return None
                dm = await user.create_dm()
                return ChatRef(
                    platform=self.name,
                    chat_id=str(dm.id),
                    kind=ChatKind.DM,
                    title=str(getattr(user, "global_name", "") or getattr(user, "name", "") or dm.id),
                    peer=str(user),
                )

            return self._run_on_loop(_do(), timeout=30)
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord start_dm failed for %r: %s", target, exc)
            return None

    def health(self) -> dict[str, Any]:
        base = super().health()
        base["platform"] = self.name
        base["me"] = str(self._me) if self._me is not None else ""
        base["connected"] = self._loop is not None and not self._loop.is_closed()
        try:
            base["servers"] = len(getattr(self._bot, "guilds", []) or [])
            base["dms"] = len(getattr(self._bot, "get_private_channels", lambda: [])() or [])
        except Exception as exc:  # noqa: BLE001
            record_failure('discord.DiscordAdapter.health', exc)
        return base


