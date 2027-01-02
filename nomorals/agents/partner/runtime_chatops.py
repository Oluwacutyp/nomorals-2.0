"""RuntimeChatOpsMixin: the chat & privacy command set (FEI
gap wave F) in the live event path.

The last FEI wave: the FEI XMD menu's chat & privacy verbs,
built on Devon's PERSONAL-account surfaces and blended into
the presence/pair organs — chat-state ops (archive, mute,
read/unread, star, disappearing timers), message ops (unsend,
edit, antiedit, forward), privacy (block, anticall),
status reactions, ban checking, group info, poll results,
and the tagging trio (tagall / hidetag / antitag).

The laws this mixin is built under:

- **Owner-invoked only.**  Every kind here is a control
  command and NOT in PUBLIC_COMMANDS, so ``caller_may_run``
  admits the owner alone.  Nothing in this file is called
  from a beat, a schedule, or a proactive brain path — the
  only automatic actors are the personal organ's observe
  paths (status_react / anticall / antitag), each behind its
  own default-OFF toggle in the SAME home as the presence
  pack (``PERSONAL_TOGGLES``, flipped via /pair toggle or the
  dedicated commands here), each honoring the owner's sticky
  stop, and none of them brain output.
- **§33 does not gate these.**  They are the owner's account
  ops, like /pair — invoked by him, acting on his accounts.
  (Bot-SYSTEM output is what §33 gates; an owner typing
  /archive is not bot-system output.)
- **Human targets, never raw keys.**  Chat targets resolve
  through ``partner/chat_targets.resolve_chat_target`` — a
  name, a number, or "this chat" — the register-#35 lesson.
- **Honest absences.**  Where a platform offers no verb
  (Telegram mark-as-unread and message star, the Bot API's
  poll re-read and member enumeration, Baileys DM disappearing
  timers), the reply names the limit plainly instead of
  faking a result.  WhatsApp poll tallies left this list in
  the parity-G3 build: the bridges now tally the votes they
  decrypt on polls they have seen (bridge memory — a poll
  outside it still answers in words, never invented numbers).
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .failures import record_failure

_log = logging.getLogger(__name__)

#: WhatsApp's delete-for-everyone window, named in replies
#: when an unsend fails — the platform refuses old messages
#: server-side; the note keeps the refusal self-explanatory.
_WA_UNSEND_WINDOW = ("WhatsApp lets you delete for everyone "
                     "for about 60 hours after sending.")
#: WhatsApp's edit window, same treatment.
_WA_EDIT_WINDOW = ("WhatsApp lets you edit a message for "
                   "about 15 minutes after sending.")


def _digits(value: Any) -> str:
    """The digit string of an id in any of its address forms:
    a WhatsApp phone JID, a ``@c.us`` JID and a ``@lid`` JID for
    the same person differ in everything but the digits, and a
    Telegram chat id IS the digits — comparing digit strings
    folds the forms into one identity."""
    return "".join(c for c in str(value or "") if c.isdigit())


def _row_in_chat_scope(row: dict, scope: set) -> bool:
    """True when a capture row belongs to a conversation in
    *scope* (digit-folded ids). The row's chat_key is the
    conversation itself — in a group, counterpart_id is the
    sender, so counterpart alone can never scope a group
    capture to its room (wave 24). Legacy rows without
    chat_key fall back to the counterpart match."""
    if _digits(row.get("counterpart_id")) in scope:
        return True
    chat_key = str(row.get("chat_key") or "")
    # chat_key is "<platform>:<chat id>"; digit-fold only the
    # id half so a platform name can never contribute digits.
    tail = chat_key.split(":", 1)[1] if ":" in chat_key else chat_key
    return bool(tail) and _digits(tail) in scope


def _scoped_reply_target(entries: list, message: Any,
                         reply_to: str,
                         account_id: str = "") -> dict | None:
    """The view-once capture a REPLY to *reply_to* means — or
    None, with the caller explaining the miss.

    Message ids are unique only inside one conversation
    (Telegram numbers every chat's messages from 1), so a bare
    source_id match across the whole vault can hand back a
    capture from an unrelated chat that happens to share the
    id — the cross-chat collision the command audit reproduced.
    A reply therefore resolves inside its OWN conversation:
    same platform, same account when the seat's account is
    known, and the capture's counterpart being this chat (its
    peer / chat id / sender, digit-folded).  The one deliberate
    exception is the owner's self-chat — his command seat,
    where a reply names a capture on purpose: there the lookup
    stays account/platform-scoped but is not counterpart-bound,
    because no counterpart conversation exists in that seat.
    Numbered and list forms are the intentional cross-chat
    browsing and never pass through here."""
    chat = getattr(message, "chat", None)
    platform = str(getattr(chat, "platform", "") or "")
    scope = {_digits(v) for v in (
        getattr(chat, "peer", ""), getattr(chat, "chat_id", ""),
        getattr(message, "sender_id", ""))}
    scope.discard("")
    meta = getattr(message, "meta", None)
    self_chat = bool(isinstance(meta, dict) and meta.get("self_chat"))
    matches = [r for r in entries
               if str(r.get("source_id") or "") == reply_to]

    def _account_ok(row: dict) -> bool:
        return not account_id \
            or str(row.get("account") or "") == account_id

    def _platform_ok(row: dict) -> bool:
        return not platform \
            or str(row.get("platform") or "") == platform

    for row in matches:
        if not (_platform_ok(row) and _account_ok(row)):
            continue
        if _row_in_chat_scope(row, scope):
            return row
    if self_chat:
        for row in matches:
            if _platform_ok(row) and _account_ok(row):
                return row
    return None


def _reply_fallback_target(entries: list, message: Any,
                           account_id: str = "") -> dict | None:
    """The fallback when a reply names no capture exactly: the
    newest capture in THIS conversation from the hour before
    the reply.  Same scope as _scoped_reply_target (platform,
    account, digit-folded counterpart; the self-chat exception
    is unbound) — never another chat's capture — and only a
    capture whose file is still in the vault, so the fallback
    never lands on a record with nothing to show.  A reply
    with no usable timestamp cannot bound the window, so it
    gets no fallback: the caller answers the honest miss."""
    from pathlib import Path

    chat = getattr(message, "chat", None)
    platform = str(getattr(chat, "platform", "") or "")
    scope = {_digits(v) for v in (
        getattr(chat, "peer", ""), getattr(chat, "chat_id", ""),
        getattr(message, "sender_id", ""))}
    scope.discard("")
    meta = getattr(message, "meta", None)
    self_chat = bool(isinstance(meta, dict) and meta.get("self_chat"))
    reply_ts = float(getattr(message, "ts", 0.0) or 0.0)
    if not reply_ts:
        return None

    def _account_ok(row: dict) -> bool:
        return not account_id \
            or str(row.get("account") or "") == account_id

    def _platform_ok(row: dict) -> bool:
        return not platform \
            or str(row.get("platform") or "") == platform

    # Entries arrive newest-first; the first in-window,
    # in-scope, still-present capture is the newest.
    for row in entries:
        if not (_platform_ok(row) and _account_ok(row)):
            continue
        if not self_chat \
                and not _row_in_chat_scope(row, scope):
            continue
        try:
            ts = float(row.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if not (reply_ts - 3600.0 <= ts <= reply_ts):
            continue
        path = str(row.get("path") or "")
        if not path or not Path(path).exists():
            continue
        return row
    return None


class RuntimeChatOpsMixin:
    """Chat & privacy commands for PartnerRuntime."""

    # ── shared plumbing ──────────────────────────────────────

    def _chatops_adapters(self) -> list[Any]:
        gateway = getattr(self, "gateway", None)
        if gateway is None:
            return []
        try:
            return list(gateway.adapters.values())
        except Exception:  # noqa: BLE001 - listing is a hint
            return []

    def _chatops_target(self, message: Any, raw: str,
                        platform_scope: str = ""
                        ) -> tuple[Any, Any, str]:
        """Resolve one chat target for a chat-state op.

        Returns (ref, adapter, error): on success ``error`` is
        "" and ref/adapter are set; on failure the error is the
        one plain line to answer with.  An empty ``raw`` means
        the chat the command was sent in.  The adapter is the
        one holding the TARGET chat's platform (chat ops act
        where the chat lives, which may differ from the surface
        the owner typed on).  ``platform_scope`` limits the
        name and bare-number paths to one platform (a wa:/
        tg:/dc: prefix) — a full key still resolves verbatim."""
        from ...partner.chat_targets import resolve_chat_target
        from ...social.chat.base import ChatRef
        from ...social.chat.chatops import kind_for_chat_key

        chat = getattr(message, "chat", None)
        if chat is None:
            return None, None, "run it in a chat — the op needs a home."
        raw = str(raw or "").strip()
        if not raw:
            platform = str(getattr(chat, "platform", "") or "")
            adapter = self._adapter_for(platform)
            return chat, adapter, ""
        res = resolve_chat_target(
            raw,
            current_key=str(getattr(chat, "key", "") or ""),
            current_title=str(getattr(chat, "title", "") or ""),
            current_platform=str(getattr(chat, "platform", "")
                                 or ""),
            db=getattr(self.context, "db", None),
            adapters=self._chatops_adapters(),
            platform_scope=platform_scope)
        if not res.resolved:
            return None, None, res.describe(raw)
        platform, _, chat_id = res.key.partition(":")
        ref = ChatRef(platform=platform, chat_id=chat_id,
                      kind=kind_for_chat_key(res.key),
                      title=res.title or "",
                      peer=chat_id)
        return ref, self._adapter_for(platform), ""

    def _chatops_verdict(self, verdict: Any, done: str,
                         platform: str = "") -> str:
        """Render one adapter verdict dict as the reply line."""
        if isinstance(verdict, dict) and verdict.get("ok"):
            return done
        error = ""
        if isinstance(verdict, dict):
            error = str(verdict.get("error") or "")
        return f"couldn't do it — {error or 'the surface refused'}"

    def _chatops_call(self, fn: Any, *args: Any,
                      **kwargs: Any) -> Any:
        """One adapter call, exception-proofed: a raised adapter
        becomes an ok:False verdict carrying the reason, so a
        command always answers with an honest line."""
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_chatops.adapter_call", exc)
            return {"ok": False, "error": str(exc)}

    def _chatops_personal_account(self, platform: str
                                  ) -> tuple[Any, Any]:
        """(service bundle, resolved account) for one personal
        platform — the toggle commands' home.  (None, None)
        when the platform has no paired account."""
        from ...social.pairing import resolve_account

        svc = self._pairing_personal()
        rec = resolve_account(svc["registry"], platform)
        return svc, rec

    def _chatops_history_row(self, adapter: Any, chat: Any,
                             message_id: str) -> Any | None:
        """The adapter-history row for one message id, when the
        surface's history carries ids at all — the own/other
        evidence for unsend/edit.  None = not found (the
        platform verb then decides, and its refusal rules)."""
        history = getattr(adapter, "history", None)
        if not callable(history):
            return None
        try:
            rows = history(chat, 50) or []
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_chatops.history", exc)
            return None
        for row in rows:
            if str(getattr(row, "message_id", "") or "") \
                    == str(message_id):
                return row
        return None

    def _chatops_reply_target(self, message: Any) -> str:
        """The message id the owner's command replies to."""
        return str(getattr(message, "reply_to", "") or "").strip()

    # ── the one handler ──────────────────────────────────────

    def _control_chatops(self, kind: str, tail: str,
                         message: Any = None) -> Any:
        kind = str(kind or "").strip().lower()
        tail = str(tail or "").strip()
        if message is None:
            return (f"/{kind} needs a live chat to act on — "
                    f"run it from the surface it belongs to.")
        try:
            if kind in ("archive", "unarchive", "mutechat",
                        "unmutechat", "readchat", "unreadchat"):
                return self._chatops_chat_state(kind, tail,
                                                message)
            if kind == "disappear":
                return self._chatops_disappear(tail, message)
            if kind == "fade":
                return self._chatops_fade(tail, message)
            if kind == "setprefix":
                return self._chatops_setprefix(tail)
            if kind == "echo":
                return self._chatops_echo(tail, message)
            if kind == "statusmention":
                return self._chatops_statusmention(tail, message)
            if kind in ("star", "unstar"):
                return self._chatops_star(kind, message)
            if kind == "forward":
                return self._chatops_forward(tail, message)
            if kind == "unsend":
                return self._chatops_unsend(message)
            if kind in ("edit", "editmsg"):
                return self._chatops_edit(tail, message)
            if kind == "antiedit":
                return self._chatops_toggle_command(
                    "antiedit", tail, message)
            if kind in ("block", "unblock"):
                return self._chatops_block(kind, tail, message)
            if kind == "anticall":
                return self._chatops_anticall(tail, message)
            if kind in ("autoread", "autotyping", "autodl",
                        "autoreact", "pmblocker", "autobio"):
                return self._chatops_toggle_command(
                    "anticall", tail, message)
            if kind in ("autoread", "autotyping", "autovv"):
                return self._chatops_toggle_command(
                    kind, tail, message)
            if kind in ("alwaysonline", "autoviewstatus"):
                # Peer words onto the presence-pack toggles that
                # only /pair toggle could reach before.
                return self._chatops_toggle_command(
                    {"alwaysonline": "always_online",
                     "autoviewstatus": "status_viewing"}[kind],
                    tail, message, display=kind)
            if kind == "statusreact":
                return self._chatops_statusreact(tail, message)
            if kind in ("viewonce", "vv"):
                return self._chatops_viewonce(kind, tail, message)
            if kind == "poststatus":
                return self._chatops_poststatus(tail, message)
            if kind == "gstatus":
                return self._chatops_gstatus(tail, message)
            if kind in ("sendonce", "sendnote"):
                return self._chatops_sendform(kind, tail, message)
            if kind == "chanstory":
                return self._chatops_chanstory(tail, message)
            if kind == "channeltexts":
                return self._chatops_channeltexts(tail, message)
            if kind in ("convtexts", "convtxt"):
                return self._chatops_convtexts(tail, message)
            if kind == "joinlink":
                return self._chatops_joinlink(tail, message)
            if kind in ("newgroup", "newchannel"):
                return self._chatops_newchat(kind, tail, message)
            if kind == "leave":
                return self._chatops_leave(tail, message)
            if kind == "antitag":
                return self._chatops_toggle_command(
                    "antitag", tail, message)
            if kind == "banchecker":
                return self._chatops_banchecker(tail, message)
            if kind in ("gcstatus", "statusinfo"):
                return self._chatops_gcstatus(message)
            if kind == "pollres":
                return self._chatops_pollres(message)
            if kind == "myprofile":
                return self._chatops_myprofile(tail, message)
            if kind == "botprofile":
                return self._chatops_botprofile(tail, message)
            if kind == "invoice":
                return self._chatops_invoice(tail, message)
            if kind == "privacy":
                return self._chatops_privacy(tail, message)
            if kind == "makepoll":
                return self._chatops_makepoll(tail, message)
            if kind == "sendloc":
                return self._chatops_sendloc(tail, message)
            if kind == "sendcontact":
                return self._chatops_sendcontact(tail, message)
            if kind in ("find", "findall"):
                return self._chatops_find(kind, tail, message)
            if kind == "searchall":
                return self._chatops_searchall(tail, message)
            if kind == "statusaud":
                return self._chatops_statusaud(tail, message)
            if kind == "statusviewers":
                return self._chatops_statusviewers(tail, message)
            if kind == "sendlater":
                return self._chatops_schedule(tail, message)
            if kind in ("deletechat", "clearhistory"):
                return self._chatops_deletechat(kind, tail,
                                                 message)
            if kind == "labels":
                return self._chatops_labels(tail, message)
            if kind == "catalog":
                return self._chatops_catalog(tail, message)
            if kind == "broadcast":
                return self._chatops_broadcast(tail, message)
            if kind == "wpay":
                return self._chatops_wpay(tail, message)
            if kind == "vcf":
                return self._chatops_vcf(tail, message)
            if kind == "addcontact":
                return self._chatops_addcontact(tail, message)
            if kind in ("tagall", "hidetag"):
                return self._chatops_tagall(kind, tail, message)
            if kind == "fakequote":
                return self._chatops_fakequote(tail, message)
            if kind in ("nativeform", "webview", "btnicon",
                        "bizpills", "adminbadge",
                        "statusreactpost", "voalbum"):
                return self._chatops_peaceport(kind, tail,
                                               message)
        except Exception as exc:  # noqa: BLE001 - a command answers
            record_failure("runtime_chatops.control", exc)
            return f"/{kind} hit a wall: {exc}"
        return f"unknown chat op {kind!r}"

    # ── chat-state ops ───────────────────────────────────────

    def _chatops_chat_state(self, kind: str, tail: str,
                            message: Any) -> str:
        ref, adapter, error = self._chatops_target(message, tail)
        if error:
            return error
        platform = str(getattr(ref, "platform", "") or "")
        name = str(getattr(ref, "title", "") or getattr(
            ref, "chat_id", "") or "that chat")
        if adapter is None:
            return (f"no live {platform} surface here to act "
                    f"on {name}.")
        if platform == "whatsapp":
            if kind in ("archive", "unarchive"):
                verdict = self._chatops_call(
                    adapter.chat_archive, ref,
                    kind == "archive")
                done = (f"archived {name}." if kind == "archive"
                        else f"unarchived {name}.")
                return self._chatops_verdict(verdict, done)
            if kind in ("mutechat", "unmutechat"):
                verdict = self._chatops_call(
                    adapter.chat_mute, ref,
                    seconds=-1 if kind == "mutechat" else 0)
                done = (f"muted {name} (no end date)."
                        if kind == "mutechat"
                        else f"unmuted {name}.")
                return self._chatops_verdict(verdict, done)
            verdict = self._chatops_call(
                adapter.chat_mark_read, ref, kind == "readchat")
            done = (f"marked {name} read."
                    if kind == "readchat"
                    else f"marked {name} unread.")
            return self._chatops_verdict(verdict, done)
        if platform.startswith("telegram"):
            if kind in ("archive", "unarchive"):
                fn = getattr(adapter, "archive_chat", None)
                if not callable(fn):
                    return self._chatops_bot_absence(kind)
                verdict = self._chatops_call(
                    fn, ref, kind == "archive")
                done = (f"archived {name}." if kind == "archive"
                        else f"unarchived {name}.")
                return self._chatops_verdict(verdict, done)
            if kind in ("mutechat", "unmutechat"):
                fn = getattr(adapter, "mute_chat", None)
                if not callable(fn):
                    return self._chatops_bot_absence(kind)
                verdict = self._chatops_call(
                    fn, ref, muted=kind == "mutechat")
                done = (f"muted {name} (until you unmute)."
                        if kind == "mutechat"
                        else f"unmuted {name}.")
                return self._chatops_verdict(verdict, done)
            if kind == "unreadchat":
                # MTProto can acknowledge a read; nothing on any
                # Telegram surface un-acknowledges one.
                return ("Telegram has no mark-as-unread — "
                        "MTProto acknowledges reads, it never "
                        "un-acknowledges them.")
            fn = getattr(adapter, "mark_read", None)
            if not callable(fn):
                return self._chatops_bot_absence(kind)
            verdict = self._chatops_call(fn, ref)
            return self._chatops_verdict(
                verdict, f"marked {name} read.")
        return (f"{platform} doesn't offer chat-state ops on "
                f"this surface.")

    def _chatops_bot_absence(self, kind: str) -> str:
        return (f"the bot surface can't /{kind} — that's a "
                f"personal-account verb. Run it from your "
                f"personal surface in that chat.")

    def _chatops_disappear(self, tail: str,
                           message: Any) -> str:
        from ...social.chat.chatops import parse_disappear_duration

        parts = tail.split(None, 1)
        if not parts:
            return ("usage: /disappear off, 24h, 7d or 90d "
                    "[chat name] — set a chat's disappearing-"
                    "messages timer.")
        seconds = parse_disappear_duration(parts[0])
        if seconds is None:
            return (f"“{parts[0]}” isn't a duration I speak — "
                    f"use off, 24h, 7d, 90d, or a number of "
                    f"seconds.")
        raw_target = parts[1] if len(parts) > 1 else ""
        ref, adapter, error = self._chatops_target(
            message, raw_target)
        if error:
            return error
        platform = str(getattr(ref, "platform", "") or "")
        name = str(getattr(ref, "title", "")
                   or getattr(ref, "chat_id", "") or "that chat")
        fn = getattr(adapter, "set_disappearing", None)
        if not callable(fn):
            return (f"{platform} doesn't offer disappearing-"
                    f"message timers on this surface.")
        verdict = self._chatops_call(fn, ref, seconds)
        done = (f"disappearing messages off in {name}."
                if seconds == 0 else
                f"disappearing messages on in {name}: "
                f"{parts[0]}.")
        return self._chatops_verdict(verdict, done)


    # ── per-message fade (parity gap 1) ──────────────────────

    def _fade_scheduler(self) -> Any:
        sched = getattr(self, "_fade_sched", None)
        if sched is None:
            from ...social.chat.chatops import FadeScheduler
            sched = FadeScheduler()
            self._fade_sched = sched
        return sched

    def _fade_note_read(self, platform: str, chat_id: str,
                        message_id: str) -> bool:
        """Read/open signal seam: a route that reports reads
        re-anchors that message's fade fuse (first read
        only).  No route wires this yet — the send-anchored
        fallback is the live truth and replies say so."""
        return self._fade_scheduler().note_read(
            f"{platform}:{chat_id}:{message_id}",
            now=time.time())

    def _chatops_fade(self, tail: str, message: Any) -> str:
        """fade <seconds> <text> — ONE message on a fuse.

        Converges the existing departments, no parallel
        surface: the send rides the chatops send home
        (personal WhatsApp/Telegram as the owner, bot chat
        as the bot), reply/attached media rides the
        /poststatus extraction, and the delete rides each
        route's real unsend verb (WhatsApp admin_delete,
        Telegram revoke_message, bot delete_message).
        Exactly-once via chatops.FadeScheduler: armed at
        send (honest fallback), first read signal
        re-anchors, firing pops before deleting so nothing
        deletes twice.  Owner-only by the control gate;
        personal surfaces honor the standing stop and
        journal send + fade; the confirmation never echoes
        the words (no group leak beyond what the owner
        typed).  A send with no message id back cannot be
        faded honestly — it says so instead of arming a
        fuse on nothing."""
        from ...social.chat.base import MediaRef
        from ...social.chat.chatops import parse_fade_args

        parsed = parse_fade_args(tail)
        if not parsed.get("ok"):
            return str(parsed.get("error") or "bad fade shape")
        seconds = int(parsed["seconds"])
        text = str(parsed.get("text") or "")
        media_path, media_kind = self._chatops_media_of(message)
        if not text and not media_path:
            return ("usage: fade <seconds> <text> — or reply "
                    "to media with fade <seconds> [caption].")
        svc, rec, adapter, platform, error = \
            self._chatops_send_home(message, "fade")
        if error:
            return error
        personal = svc is not None
        if personal and svc["registry"].owner_stopped(platform):
            label = ("WhatsApp" if platform == "whatsapp"
                     else "Telegram")
            return (f"{label} is under your standing stop — "
                    f"it stays halted until you start it "
                    f"again; nothing was sent.")
        chat = message.chat
        if media_path:
            kind = media_kind or "document"
            if kind == "photo":
                kind = "image"
            result = self._chatops_call(
                adapter.send_media, chat,
                MediaRef(path=media_path, kind=kind),
                caption=text)
            what = "that media"
        else:
            result = self._chatops_call(adapter.send, chat, text)
            what = "your message"
        if isinstance(result, dict):
            ok = bool(result.get("ok"))
            why = str(result.get("error") or "")
            mid = str(result.get("message_id")
                      or result.get("server_id") or "")
        else:
            ok, why, mid = self._send_verdict(result)
        if not ok:
            if "queued for delivery" in why:
                return (f"the {platform} bridge is down — "
                        f"nothing was sent, so no fade was "
                        f"armed; try again once it reconnects.")
            return (f"couldn't send it — "
                    f"{why or 'the surface refused the send'}")
        chat_id = str(getattr(chat, "chat_id", "") or "")
        if personal:
            svc["personal"].note_message_acted(
                platform, kind="message_fade_sent",
                account_id=rec.id, chat_id=chat_id,
                dest_id=mid,
                note=f"fade armed {seconds}s via fade")
        if not mid:
            return (f"sent — but this route returned no "
                    f"message id, so I can't delete it on a "
                    f"timer; it will NOT fade. /unsend it by "
                    f"reply if you need it gone.")
        delete = self._fade_delete_verb(adapter, platform)
        if delete is None:
            return (f"sent — but this {platform} surface has "
                    f"no delete verb wired, so it will NOT "
                    f"fade.")
        key = f"{platform}:{chat_id}:{mid}"

        def _fire() -> None:
            verdict = self._chatops_call(delete, chat, mid)
            landed = (bool(verdict.get("ok"))
                      if isinstance(verdict, dict)
                      else verdict is not None)
            if personal:
                svc["personal"].note_message_acted(
                    platform,
                    kind=("message_faded" if landed
                          else "message_fade_failed"),
                    account_id=rec.id, chat_id=chat_id,
                    dest_id=mid,
                    note=(f"faded after {seconds}s fuse"
                          if landed else
                          "fade delete refused by route"))

        armed = self._fade_scheduler().arm(
            key, seconds=seconds, now=time.time(), fire=_fire)
        if not armed:
            return (f"sent — that message already carries a "
                    f"fade fuse; it deletes once, on the "
                    f"first timer.")
        return (f"sent — {what} fades in {seconds}s "
                f"(timer from send; a read signal on routes "
                f"that report one re-anchors it).")

    def _chatops_setprefix(self, tail: str) -> str:
        """setprefix [!] — ONE extra command prefix beside /.

        Bare shows the current prefix; a char sets it (the
        parse layer honours it for real commands only);
        reset clears it. ``/`` and plain words never stop
        working, so this can never lock the owner out.
        Owner-only by the control gate."""
        from ...social.chat.control import (
            COMMAND_PREFIX_CHARS, command_prefix,
            set_command_prefix)
        want = str(tail or "").strip()
        if not want:
            cur = command_prefix()
            shown = ("/ only" if cur == "/"
                     else f"/ and {cur}")
            return (f"command prefix: {shown}. "
                    f"setprefix <one of {COMMAND_PREFIX_CHARS}> "
                    f"adds it beside / (setprefix !, then "
                    f"!help works); setprefix reset clears it. "
                    f"/ and plain words always work.")
        ok, result = set_command_prefix(want)
        if not ok:
            return result
        if result == "/":
            return ("prefix reset — / and plain words, "
                    "as before.")
        return (f"prefix set: {result} now works beside / "
                f"({result}help, {result}menu, {result}fade). "
                f"/ and plain words still work; "
                f"setprefix reset clears it.")

    def _chatops_echo(self, tail: str, message: Any) -> str:
        """echo <words> — repeat the words into THIS chat.

        Rides the chatops send home like fade: personal
        surfaces send as the owner (standing stop halts,
        landed send journals), bot chats as the bot. The
        words go exactly as typed; the confirmation is
        short and never re-quotes them into another room."""
        text = str(tail or "").strip()
        if not text:
            return "usage: echo <words> — I repeat them here."
        svc, rec, adapter, platform, error = \
            self._chatops_send_home(message, "echo")
        if error:
            return error
        personal = svc is not None
        if personal and svc["registry"].owner_stopped(platform):
            label = ("WhatsApp" if platform == "whatsapp"
                     else "Telegram")
            return (f"{label} is under your standing stop — "
                    f"it stays halted until you start it "
                    f"again; nothing was sent.")
        result = self._chatops_call(
            adapter.send, message.chat, text)
        if isinstance(result, dict):
            ok = bool(result.get("ok"))
            why = str(result.get("error") or "")
            mid = str(result.get("message_id")
                      or result.get("server_id") or "")
        else:
            ok, why, mid = self._send_verdict(result)
        if not ok:
            return (f"couldn't echo it — "
                    f"{why or 'the surface refused the send'}")
        if personal:
            svc["personal"].note_message_acted(
                platform, kind="message_echo_sent",
                account_id=rec.id,
                chat_id=str(getattr(message.chat, "chat_id", "")
                            or ""),
                dest_id=mid, note="echo via echo")
        return "echoed."

    def _chatops_statusmention(self, tail: str,
                               message: Any) -> str:
        """statusmention @number words — a WhatsApp status
        that mentions people.

        The @<digits> in the tail ride the status as real
        mentions (mentionedJid, both bridges) so the named
        people are notified; the @number stays in the text
        so the mention renders. Media rides like
        /poststatus (caption or reply). WhatsApp shape
        only; owner-only; standing stop halts; a landed
        post journals; the confirmation counts mentions
        without repeating numbers into the room."""
        from ...social.chat.chatops import status_mention_jids
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform != "whatsapp":
            return ("/statusmention posts a WhatsApp status "
                    "— status mentions are a WhatsApp shape; "
                    "run it from your WhatsApp surface.")
        mentions = status_mention_jids(tail)
        if not mentions:
            return ("usage: statusmention @2348012345678 "
                    "the words — name at least one person "
                    "by @number so the status mentions them.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return ("no paired whatsapp account — /pair one "
                    "first; /statusmention posts from the "
                    "personal account.")
        if svc["registry"].owner_stopped(platform):
            return ("whatsapp is under your standing stop — "
                    "it stays halted until you start it "
                    "again; nothing was posted.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return "no live whatsapp surface here to post from."
        fn = getattr(adapter, "send_status", None)
        if not callable(fn):
            return ("this WhatsApp surface has no "
                    "status-post verb wired.")
        media_path, media_kind = self._chatops_media_of(message)
        text = str(tail or "").strip()
        verdict = self._chatops_call(
            fn, text, media_path=media_path,
            caption=text if media_path else "",
            mentions=mentions)
        if isinstance(verdict, dict) and verdict.get("ok"):
            svc["personal"].note_status_posted(
                platform, account_id=rec.id, text=text,
                media_kind=media_kind,
                source_id=str(verdict.get("message_id") or ""),
                via="/statusmention")
            n = len(mentions)
            return (f"posted to your WhatsApp status, "
                    f"mentioning {n} "
                    f"{'person' if n == 1 else 'people'}.")
        return self._chatops_verdict(verdict, "")

    @staticmethod
    def _fade_delete_verb(adapter: Any, platform: str) -> Any:
        """Each route's real delete-for-everyone verb — the
        same verbs /unsend rides, never a second delete
        path."""
        if platform == "whatsapp":
            fn = getattr(adapter, "admin_delete", None)
        elif platform in ("telegram", "telegram-personal"):
            fn = (getattr(adapter, "revoke_message", None)
                  or getattr(adapter, "delete_message", None))
        elif platform == "telegram-bot":
            fn = getattr(adapter, "delete_message", None)
        else:
            fn = None
        return fn if callable(fn) else None

    # ── message ops ──────────────────────────────────────────

    def _chatops_star(self, kind: str, message: Any) -> str:
        mid = self._chatops_reply_target(message)
        if not mid:
            return (f"reply to the message you want to "
                    f"/{kind} — the star lands on the replied "
                    f"message.")
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform.startswith("telegram"):
            return ("Telegram has no message star — Saved "
                    "Messages is its bookmark, and no API stars "
                    "a message in place.")
        if platform != "whatsapp":
            return (f"{platform} has no message star on this "
                    f"surface.")
        adapter = self._adapter_for(platform)
        fn = getattr(adapter, "star_message", None)
        if not callable(fn):
            return "the WhatsApp surface here has no star verb."
        verdict = self._chatops_call(fn, chat, mid,
                                     kind == "star")
        done = "starred ⭐" if kind == "star" else "unstarred."
        return self._chatops_verdict(verdict, done)

    def _chatops_gated_account(self, platform: str,
                               kind: str) -> tuple[Any, Any, str]:
        """The personal-surface gate /poststatus and /chanstory
        stand behind, shared by the message acts (parity G1):
        a paired account must exist and no standing owner stop
        may cover the platform.  Returns (svc, rec, error) —
        error is the one plain line to answer with."""
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return None, None, (
                f"no paired {platform} account — /pair one "
                f"first; /{kind} acts from the personal "
                f"account.")
        if svc["registry"].owner_stopped(platform):
            return None, None, (
                f"{platform} is under your standing stop — "
                f"it stays halted until you start it again; "
                f"nothing was done.")
        return svc, rec, ""

    def _chatops_forward(self, tail: str, message: Any) -> str:
        """/forward — forward the replied message into another
        chat AS the owner (parity G1: no forward verb existed
        anywhere on WhatsApp; Telegram's surfaces already
        carried forward_post).  The destination is named the
        way humans name chats (chat_targets grammar — a name,
        a number, or a full key) and must live on the SAME
        platform: a WhatsApp forward is a WhatsApp act, it is
        not a cross-platform repost.  Both engines re-send the
        ORIGINAL out of bridge memory with the forwarded mark
        — never a retyped copy — and one command is exactly
        one forward: the verb never retries, so nothing
        double-sends by accident.  Owner-only; a standing
        owner stop halts it; a landed forward is journaled."""
        mid = self._chatops_reply_target(message)
        if not mid:
            return ("reply to the message with /forward "
                    "<chat name or number> — it lands there "
                    "as a forward, from you.")
        if not tail:
            return ("usage: /forward <chat name or number> "
                    "(as a reply to the message) — where should "
                    "it land?")
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform not in ("whatsapp", "telegram"):
            return (f"{platform} has no message-forward verb "
                    f"on this surface.")
        dest, _dest_adapter, error = self._chatops_target(
            message, tail)
        if error:
            return error
        dest_platform = str(getattr(dest, "platform", "") or "")
        if dest_platform != platform:
            return (f"that destination is on {dest_platform} — "
                    f"a forward stays on its own platform. "
                    f"(Cross-posting it there is a repost, not "
                    f"a forward.)")
        svc, rec, error = self._chatops_gated_account(
            platform, "forward")
        if error:
            return error
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        personal = svc["personal"]
        dest_name = str(getattr(dest, "title", "")
                        or getattr(dest, "chat_id", "") or "")
        chat_id = str(getattr(chat, "chat_id", "") or "")
        dest_id = str(getattr(dest, "chat_id", "") or "")
        if platform == "whatsapp":
            fn = getattr(adapter, "forward_message", None)
            if not callable(fn):
                return ("this WhatsApp surface has no forward "
                        "verb wired.")
            verdict = self._chatops_call(fn, chat, mid, dest)
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_message_acted(
                    platform, kind="message_forwarded",
                    account_id=rec.id, chat_id=chat_id,
                    source_id=mid, dest_id=dest_id,
                    note="forwarded as the owner via /forward")
                return f"forwarded to {dest_name}."
            return self._chatops_verdict(verdict, "")
        fn = getattr(adapter, "forward_post", None)
        if not callable(fn):
            return self._chatops_bot_absence("forward")
        landed = self._chatops_call(fn, chat, mid, dest)
        if landed is True or bool(getattr(landed, "ok", False)):
            personal.note_message_acted(
                platform, kind="message_forwarded",
                account_id=rec.id, chat_id=chat_id,
                source_id=mid, dest_id=dest_id,
                note="forwarded as the owner via /forward")
            return f"forwarded to {dest_name}."
        error = str(getattr(landed, "error", "") or "")
        return f"couldn't do it — {error or 'the surface refused'}"

    def _chatops_unsend(self, message: Any) -> str:
        mid = self._chatops_reply_target(message)
        if not mid:
            return ("reply to your message with /unsend — it "
                    "deletes that message for everyone.")
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        row = self._chatops_history_row(adapter, chat, mid)
        if row is not None and bool(getattr(row, "incoming",
                                            False)):
            return ("that's not your message — /unsend "
                    "removes your own messages. (Deleting other "
                    "people's is the group moderation verb.)")
        if platform == "whatsapp":
            fn = getattr(adapter, "admin_delete", None)
            if not callable(fn):
                return ("this WhatsApp surface has no delete "
                        "verb wired.")
            verdict = self._chatops_call(fn, chat, mid)
            if isinstance(verdict, dict) and verdict.get("ok"):
                return "deleted for everyone."
            line = self._chatops_verdict(verdict, "")
            return f"{line} {_WA_UNSEND_WINDOW}"
        if platform.startswith("telegram"):
            fn = getattr(adapter, "revoke_message", None)
            if not callable(fn):
                return self._chatops_bot_absence("unsend")
            verdict = self._chatops_call(fn, chat, mid)
            return self._chatops_verdict(
                verdict, "deleted for everyone.")
        return (f"{platform} doesn't offer delete-for-everyone "
                f"on this surface.")

    def _chatops_edit(self, tail: str, message: Any) -> str:
        mid = self._chatops_reply_target(message)
        if not mid:
            return ("reply to your message with "
                    "/editmsg the new text — the edit lands on "
                    "the replied message.")
        if not tail:
            return "usage: /editmsg the new text"
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        row = self._chatops_history_row(adapter, chat, mid)
        if row is not None and bool(getattr(row, "incoming",
                                            False)):
            return ("that's not your message — editing other "
                    "people's messages is impossible on every "
                    "platform, not just this one.")
        fn = getattr(adapter, "edit_message", None)
        if not callable(fn):
            if platform.startswith("telegram"):
                return self._chatops_bot_absence("editmsg")
            return (f"{platform} has no message-edit verb on "
                    f"this surface.")
        verdict = self._chatops_call(fn, chat, mid, tail)
        if isinstance(verdict, dict) and verdict.get("ok"):
            return "edited."
        line = self._chatops_verdict(verdict, "")
        if platform == "whatsapp":
            line = f"{line} {_WA_EDIT_WINDOW}"
        return line

    # ── the toggle commands (presence-pack home) ─────────────

    def _chatops_toggle_platform(self, name: str,
                                 message: Any) -> str:
        """Which personal platform a toggle command governs:
        anticall lives on WhatsApp (the only surface whose
        bridges see calls); antiedit/antitag follow the surface
        the owner typed on, defaulting to WhatsApp."""
        if name == "anticall":
            return "whatsapp"
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform in ("whatsapp", "telegram"):
            return platform
        return "whatsapp"

    def _chatops_toggle_command(self, name: str, tail: str,
                                message: Any,
                                display: str = "") -> str:
        """Status + on/off for one PERSONAL_TOGGLES member —
        the same store /pair toggle flips (one home, two
        doors). ``display`` is the door word the owner typed
        when it differs from the toggle's store name
        (alwaysonline -> always_online)."""
        display = display or name
        platform = self._chatops_toggle_platform(name, message)
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return (f"no paired {platform} account — /pair one "
                    f"first; /{display} lives on the personal "
                    f"account.")
        personal = svc["personal"]
        word = tail.strip().lower()
        label = str(rec.label or rec.id)
        if word in ("on", "off"):
            on = word == "on"
            try:
                personal.set_toggle(rec.id, name, on)
            except ValueError as exc:
                return str(exc)
            return (f"/{display} {'ON' if on else 'OFF'} for "
                    f"{label} ({platform})."
                    + self._chatops_toggle_note(name, platform,
                                                on))
        if word:
            return f"usage: /{display} [on|off]"
        state = "ON" if rec.toggle(name) else "OFF"
        line = f"/{display} is {state} for {label} ({platform})."
        if name == "antiedit":
            line += self._chatops_antiedit_recent(rec)
        elif name == "anticall":
            line += (" Incoming WhatsApp calls are rejected "
                     "as you while it's on."
                     if rec.toggle("anticall") else "")
        elif name == "autoread":
            line += (" Incoming DMs on this account are marked "
                     "read as you, once per message. Groups are "
                     "not auto-read — only DMs reach this organ."
                     if rec.toggle("autoread") else "")
        elif name == "autotyping":
            line += (" A typing pulse shows in a DM when a "
                     "message lands (at most one per chat per "
                     "12 seconds). Groups get no pulse."
                     if rec.toggle("autotyping") else "")
        elif name == "always_online":
            line += (" The presence beat keeps this account "
                     "showing online; /platforms reports the "
                     "computed truth."
                     if rec.toggle("always_online") else "")
        elif name == "status_viewing":
            line += (" Contacts' statuses are viewed as you "
                     "by the status sweep. Reacting stays "
                     "/statusreact."
                     if rec.toggle("status_viewing") else "")
        elif name == "autodl":
            line += (" Supported media links posted in a DM "
                     "or group are downloaded and the file "
                     "sent back into that chat, once per link."
                     if rec.toggle("autodl") else "")
        elif name == "autoreact":
            line += (" Incoming DMs get a ❤️ reaction as you, "
                     "once per message. Groups are not reacted to."
                     if rec.toggle("autoreact") else "")
        elif name == "pmblocker":
            line += (" Anyone who DMs this account is blocked "
                     "as you, once per sender. /unblock undoes it."
                     if rec.toggle("pmblocker") else "")
        elif name == "autobio":
            line += (" Your About/bio clock refreshes on the "
                     "housekeeping beat when the minute changes."
                     if rec.toggle("autobio") else "")
        elif name == "autovv":
            line += (" Incoming view-once media is captured and "
                     "forwarded to your self-chat exactly once, "
                     "sender name only."
                     if rec.toggle("autovv") else "")
        elif name == "antitag":
            line += (" Mass tags that include you get flagged "
                     "to your DM (at most one flag per chat "
                     "per hour)."
                     if rec.toggle("antitag") else "")
        return line + self._chatops_toggle_note(name, platform,
                                                rec.toggle(name))

    def _chatops_anticall(self, tail: str, message: Any) -> str:
        """/anticall — the toggle, the chosen clip, and the truth.

        on|off flips the presence-pack toggle (same store /pair
        toggle flips); set — as a reply to a video, or riding
        one as its caption — stores that clip per account and
        arms the toggle; video off forgets the clip (the toggle
        is untouched; /anticalloff switches anticall itself
        off); bare/status reports toggle + clip + the honest
        route limit.  Owner-only by the control gate, like
        every chatops kind."""
        from ...social.pairing import anticall_video_line

        words = tail.strip().lower().split()
        head = words[0] if words else ""
        if head in ("on", "off") and len(words) == 1:
            return self._chatops_toggle_command(
                "anticall", head, message)
        svc, rec = self._chatops_personal_account("whatsapp")
        if rec is None:
            return ("no paired whatsapp account — /pair one "
                    "first; /anticall lives on the personal "
                    "account.")
        personal = svc["personal"]
        label = str(rec.label or rec.id)
        if head == "set":
            media_path, media_kind = "", ""
            for m in (getattr(message, "media", None) or []):
                pth = str(getattr(m, "path", "") or "")
                if pth:
                    media_path = pth
                    media_kind = str(getattr(m, "kind", "") or "")
                    break
            if not media_path:
                meta = getattr(message, "meta", None) or {}
                quoted = meta.get("replied_media_local") or {}
                if isinstance(quoted, dict) and quoted.get("path"):
                    media_path = str(quoted["path"])
                    media_kind = str(quoted.get("kind") or "")
            if not media_path:
                return ("reply to a video with /anticall set — "
                        "or send the video with /anticall set as "
                        "its caption — and that clip becomes "
                        "your anticall video.")
            if media_kind and media_kind not in (
                    "video", "video_note", "animation"):
                return (f"that's a {media_kind}, not a video — "
                        "reply to a video with /anticall set.")
            try:
                rec = personal.set_anticall_video(
                    rec.id, path=media_path,
                    kind=media_kind or "video",
                    source_id=self._chatops_reply_target(message))
            except ValueError as exc:
                return str(exc)
            return (f"anticall ON for {label} (whatsapp) with "
                    f"your chosen video. "
                    f"{anticall_video_line(rec)}.")
        if head == "video" and len(words) > 1 \
                and words[1] in ("off", "clear", "remove"):
            try:
                personal.clear_anticall_video(rec.id)
            except ValueError as exc:
                return str(exc)
            return (f"anticall video forgotten for {label} — "
                    "the anticall toggle itself is untouched "
                    "(/anticalloff switches it off).")
        if head not in ("", "status", "video"):
            return ("usage: /anticall [on|off] · reply to a "
                    "video with /anticall set · /anticall "
                    "video off · /anticalloff")
        state = "ON" if rec.toggle("anticall") else "OFF"
        line = (f"/anticall is {state} for {label} (whatsapp). "
                f"{anticall_video_line(rec)}.")
        return line + self._chatops_toggle_note(
            "anticall", "whatsapp", rec.toggle("anticall"))

    def _chatops_toggle_note(self, name: str, platform: str,
                             on: bool) -> str:
        """The standing-law footnote where it bites: a toggle
        that's on under a standing owner stop is armed but
        halted — say so, don't let the owner think it acts."""
        if not on:
            return ""
        try:
            svc = self._pairing_personal()
            if svc["registry"].owner_stopped(platform):
                return (f" Heads up: {platform} is under your "
                        f"standing stop, so it stays halted "
                        f"until you start it again.")
        except Exception as exc:  # noqa: BLE001 - a note never dies
            record_failure("runtime_chatops.toggle_note", exc)
        return ""

    def _chatops_antiedit_recent(self, rec: Any) -> str:
        """The recent antiedit recoveries count for one
        account, read from the personal vault's journal — the
        same evidence /pair recovered shows."""
        try:
            svc = self._pairing_personal()
            entries = [e for e in svc["personal"].vault.recoveries(
                account_id=rec.id)
                if str(e.get("kind") or "") == "edit"]
            if entries:
                return (f" {len(entries)} edited message"
                        f"{'' if len(entries) == 1 else 's'} "
                        f"recovered so far — /pair recovered "
                        f"shows the originals.")
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_chatops.antiedit_recent",
                           exc)
        return ""

    def _chatops_statusreact(self, tail: str,
                             message: Any) -> str:
        """/statusreact — the presence-pack toggle that reacts
        to contacts' WhatsApp statuses as the owner, plus its
        emoji.  Default OFF (it ships off); it is not brain
        output — a reaction is the toggle's whole job — and
        the owner's standing stop halts it like every other
        personal-surface act."""
        svc, rec = self._chatops_personal_account("whatsapp")
        if rec is None:
            return ("no paired whatsapp account — /pair one "
                    "first; /statusreact lives on the personal "
                    "WhatsApp account.")
        personal = svc["personal"]
        label = str(rec.label or rec.id)
        parts = tail.split(None, 1)
        head = parts[0].lower() if parts else ""

        def _pool() -> list[str]:
            from ...social.pairing import status_react_pool_for

            custom: list[str] = []
            provider = getattr(personal, "status_react_pool", None)
            if provider is not None:
                try:
                    custom = list(provider(rec) or [])
                except Exception:  # noqa: BLE001 - display garnish
                    custom = []
            return status_react_pool_for(rec, custom)

        def _mode() -> str:
            if rec.status_react_rotate:
                return (f"rotating through {len(_pool())} emojis "
                        f"(her custom set + yours + the built-in "
                        f"pool)")
            return f"pinned to {rec.status_react_emoji}"

        if head == "emoji":
            emoji = parts[1].strip() if len(parts) > 1 else ""
            if not emoji:
                return "usage: /statusreact emoji 🔥 — pins that one face"
            try:
                personal.set_status_react_emoji(rec.id, emoji)
                personal.set_status_react_rotation(
                    rec.id, rotate=False)
            except ValueError as exc:
                return str(exc)
            return (f"status reactions on {label} now use "
                    f"{emoji} — pinned (rotation off). "
                    f"/statusreact rotate on brings the rotation "
                    f"back.")
        if head == "rotate":
            words = parts[1].split() if len(parts) > 1 else []
            if not words or words[0].lower() not in ("on", "off"):
                return "usage: /statusreact rotate on|off"
            on = words[0].lower() == "on"
            try:
                personal.set_status_react_rotation(rec.id,
                                                   rotate=on)
            except ValueError as exc:
                return str(exc)
            rec = svc["registry"].get(rec.id) or rec
            return (f"status reaction rotation {'ON' if on else 'OFF'} "
                    f"for {label} — {_mode()}.")
        if head == "pool":
            words = parts[1].split(None, 1) if len(parts) > 1 \
                else []
            sub = words[0].lower() if words else ""
            if sub in ("add", "remove") and len(words) > 1:
                emoji = words[1].strip()
                try:
                    if sub == "add":
                        personal.set_status_react_rotation(
                            rec.id, add=[emoji])
                    else:
                        personal.set_status_react_rotation(
                            rec.id, remove=[emoji])
                except ValueError as exc:
                    return str(exc)
                rec = svc["registry"].get(rec.id) or rec
                return (f"{emoji} {'added to' if sub == 'add' else 'removed from'} "
                        f"the rotation pool for {label} "
                        f"({len(_pool())} emojis now).")
            if sub:
                return ("usage: /statusreact pool · "
                        "/statusreact pool add 🔥 · "
                        "/statusreact pool remove 🔥")
            return (f"the rotation pool for {label} "
                    f"({len(_pool())}): {' '.join(_pool())} — "
                    f"her custom set leads; /statusreact pool "
                    f"add 🔥 adds yours.")
        if head in ("on", "off"):
            on = head == "on"
            try:
                personal.set_toggle(rec.id, "status_react", on)
            except ValueError as exc:
                return str(exc)
            return (f"/statusreact {'ON' if on else 'OFF'} "
                    f"for {label} — Devon reacts to contacts' "
                    f"statuses as you, {_mode()}."
                    + self._chatops_toggle_note(
                        "status_react", "whatsapp", on))
        if tail:
            return ("usage: /statusreact [on|off] · "
                    "/statusreact emoji 🔥 (pins one) · "
                    "/statusreact rotate on|off · "
                    "/statusreact pool [add|remove 🔥]")
        state = "ON" if rec.toggle("status_react") else "OFF"
        last = (f" Last face used: {rec.status_react_last}."
                if rec.status_react_last else "")
        return (f"/statusreact is {state} for {label} "
                f"({_mode()}). When it's on, one reaction lands "
                f"on each contact's status once, as you — it "
                f"never messages anyone.{last}"
                + self._chatops_toggle_note(
                    "status_react", "whatsapp",
                    rec.toggle("status_react")))

    def _chatops_viewonce(self, kind: str, tail: str,
                          message: Any) -> str:
        """/viewonce · /vv — REVEAL a captured view-once (truth
        pass, 2026-11-07: the capture half shipped with the
        presence pack — the personal organ keeps view-once media
        in the vault before it vanishes — but no command ever
        showed it back; the owner typed /viewonce and /vv and
        got conversation filler, because neither kind existed.
        This is the reveal half: the newest capture (or the one
        named, or the one replied to) is sent back into THIS
        chat as a normal media message the owner can open.

        Forms: bare → the newest capture + the recent list;
        ``n`` → the nth newest; ``list`` → the list only;
        ``today`` → the last-24-hours list, newest first;
        as a reply → the capture whose source message is the
        replied-to one, falling back (and saying so) to the
        newest capture in this chat from the hour before the
        reply when the reply names no capture exactly.  Owner-only by the control gate like
        every chatop; reading his own vault back to his own
        chat is not an act on the account, so no surface stop
        applies — but an empty vault answers honestly, naming
        whether capture is even on.

        Per-account (multi-account completion): captures are
        keyed by the account that received them — the vault row
        has carried its account since the capture half shipped —
        and the reveal reads ONE account's captures, never a
        merged pool where one account's media could surface in
        another's list or index space.  The account resolves the
        way the system's other surfaces resolve one: an explicit
        account token in the tail (the /pair saved [id] ·
        /pair journal [account] precedent — the account's id,
        its number, or a unique tail of its id, in any token
        position; a number of ≤3 digits is the capture index,
        the /pair journal token rule), else the chat's own
        account (the seat platform's ONLY paired account — the
        one case the seat alone can name), else the configured
        default (resolve_account: the /pair use primary, else
        the earliest linked, else the earliest registered).
        When more than one personal account exists the reply
        NAMES the account it acted for — a resolution the owner
        did not spell out is visible, never silent.  With
        exactly one personal account every reply is
        byte-identical to the single-account surface.  A row
        whose account was never recorded attributes to the
        resolved account ONLY when it is the registry's only
        personal account — with one account there is nothing
        else the row could have come from; with several, no
        scoped view claims it (it stays visible in /pair saved)
        rather than guessing an owner for it."""
        from datetime import datetime
        from pathlib import Path

        from ...social.pairing import resolve_account

        svc = self._pairing_personal()
        vault = svc["personal"].vault
        registry = svc["registry"]
        personal_recs = [r for r in registry.all()
                         if r.platform in ("whatsapp", "telegram")]
        multi = len(personal_recs) > 1
        reply_to = str(getattr(message, "reply_to", "") or "")
        supervisor = svc.get("supervisor")

        def _find(tok: str) -> Any:
            if supervisor is None:
                return None
            found = self._pair_find(supervisor, tok)
            if found is None or found.platform not in (
                    "whatsapp", "telegram"):
                return None
            return found

        # ── the tail's tokens (any order — /pair journal) ──
        index: int | None = None
        want_list = False
        want_today = False
        selector = None
        bad_tail = False
        for tok in tail.split():
            if tok.lower() == "list":
                if want_list:
                    bad_tail = True
                    break
                want_list = True
                continue
            if tok.lower() == "today":
                if want_today:
                    bad_tail = True
                    break
                want_today = True
                continue
            digits = tok.lstrip("-")
            if digits.isdigit() and len(digits) <= 3:
                if index is not None:
                    bad_tail = True
                    break
                index = int(tok)
                continue
            if selector is not None:
                bad_tail = True
                break
            selector = _find(tok)
            if selector is None:
                bad_tail = True
                break
        usage = ("usage: /viewonce · /viewonce N · "
                 "/viewonce list · /viewonce today · or reply "
                 "to the view-once message with /viewonce")
        if multi:
            usage += (" · /viewonce ACCOUNT [N|list] names "
                      "the account (its number or id)")
        if reply_to:
            # The shipped reply form never read the tail — a
            # reply names its capture and stray words change
            # nothing — except that a valid account token
            # still scopes the lookup.
            bad_tail = False
            index = None
            want_list = False
            want_today = False
            if selector is None:
                for tok in tail.split():
                    selector = _find(tok)
                    if selector is not None:
                        break
        if bad_tail:
            # A usage error is not a reveal attempt (shipped
            # pin): it answers and journals nothing.
            return usage

        # ── resolve: selector → the chat's own → default ──
        resolved = selector
        if resolved is None:
            seat_platform = str(getattr(message.chat, "platform",
                                        "") or "")
            if seat_platform.startswith("whatsapp"):
                seat_platform = "whatsapp"
            elif seat_platform.startswith("telegram"):
                seat_platform = "telegram"
            else:
                seat_platform = ""
            if seat_platform:
                seat_recs = [r for r in personal_recs
                             if r.platform == seat_platform]
                if len(seat_recs) == 1:
                    resolved = seat_recs[0]
            if resolved is None:
                for platform in (seat_platform, "whatsapp",
                                 "telegram"):
                    if not platform:
                        continue
                    resolved = resolve_account(registry, platform)
                    if resolved is not None:
                        break
        label = (str(resolved.label or resolved.id)
                 if resolved is not None else "")

        # ── this account's captures, newest first ──
        all_entries = [r for r in vault.saved_entries()
                       if r.get("kind") == "view_once"]
        all_entries.reverse()      # journal is oldest-first
        if resolved is None:
            entries = all_entries
        else:
            sole = len(personal_recs) == 1
            entries = [
                r for r in all_entries
                if str(r.get("account") or "") == resolved.id
                or (sole and not str(r.get("account") or ""))]

        # The account a rowless attempt (empty vault, reply
        # miss) is recorded against: the resolved account —
        # else, as before, the vault's own first capture's
        # account, else the first personal record — so the
        # attempt lands in that account's journal view instead
        # of an accountless limbo no /pair journal filter
        # would ever show.
        fallback_account = ""
        if resolved is not None:
            fallback_account = resolved.id
        elif entries:
            fallback_account = str(entries[0].get("account")
                                   or "")
        else:
            for rec in personal_recs:
                fallback_account = rec.id
                break

        def _note_reveal(outcome: str, form: str,
                         row: dict | None = None) -> None:
            # Every reveal attempt journals (2026-11-08 truth
            # fix): "the owner asked and the vault missed" must
            # be distinguishable in the record from "the owner
            # never reached the handler" — the distinction the
            # /viewonce silence investigation had to prove by
            # reading code because the journal said nothing.
            try:
                svc["personal"].note_viewonce_reveal(
                    outcome=outcome, form=form,
                    account_id=str((row or {}).get("account")
                                   or fallback_account),
                    platform=str((row or {}).get("platform")
                                 or ""),
                    source_id=str((row or {}).get("source_id")
                                  or ""),
                    poster_name=str((row or {}).get("poster_name")
                                    or ""))
            except Exception as exc:  # noqa: BLE001 - journal only
                record_failure(
                    "runtime_chatops.viewonce_reveal_note", exc)

        def _when(row: dict) -> str:
            try:
                return datetime.fromtimestamp(
                    float(row.get("ts") or 0)).strftime("%d %b %H:%M")
            except (TypeError, ValueError, OSError):
                return "earlier"

        def _line(i: int, row: dict) -> str:
            who = str(row.get("poster_name") or "someone")
            mk = str(row.get("media_kind") or "media")
            return f"  {i}. {_when(row)} · {who} · {mk}"

        def _others() -> str:
            """The other accounts' holdings, when more than one
            account exists: scoping must never read as absence —
            what this account's view leaves out is named, with
            the door to it."""
            if not multi or resolved is None:
                return ""
            parts = []
            for rec in personal_recs:
                if rec.id == resolved.id:
                    continue
                n = sum(1 for r in all_entries
                        if str(r.get("account") or "") == rec.id)
                if n:
                    parts.append(
                        f"{str(rec.label or rec.id)} "
                        f"({n} capture{'s' if n != 1 else ''})")
            if not parts:
                return ""
            return ("\nother accounts: " + " · ".join(parts)
                    + " — add the account's number or id to "
                      "/viewonce to open theirs.")

        def _with_buttons(text: str, count: int) -> Any:
            """A capture list is tappable, not numbers to type:
            one open button per listed capture (scoped to this
            account when several exist) plus the door into the
            museum's view-once shelf, where the whole collection
            browses. Buttons reflect exactly what the list shows."""
            from ...social.chat.tgbot_buttons import (
                actionable,
                grid_layout,
            )

            rows: list[list[tuple[str, str]]] = []
            row: list[tuple[str, str]] = []
            for i in range(1, min(count, 10) + 1):
                cmd = f"viewonce {i}"
                if multi and resolved is not None:
                    scoped = f"viewonce {resolved.id} {i}"
                    if len(scoped.encode()) <= 40:
                        cmd = scoped
                row.append((f"👁️ {i}", cmd))
                if len(row) == 5:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
            rows.append([("🏛️ Museum shelf",
                          "museum shelf view-once-captures")])
            return actionable(text, grid_layout(rows),
                              session="viewonce")

        form = ("reply" if reply_to else
                "index" if index is not None else
                "today" if want_today else
                "list" if want_list else "bare")

        if not entries:
            _note_reveal("empty", form)
            # ── arrival truth: what the record actually saw ──
            # (2026-11-12 diagnostic): an empty vault must say
            # whether any view-once arrival was ever observed,
            # and name the last one when arrivals came but none
            # saved — the second live failure answered "no
            # captures yet" while the toggle sat ON and a photo
            # had arrived minutes earlier.  Three states:
            # (a) zero trace rows — nothing ever observed;
            # (b) traces, none saved — last trace named;
            # (b') traces only under another account (the
            # whatsapp:primary stand-in: the observing runtime
            # had no registry account) — that account named.
            traces = [r for r in vault.journal()
                      if r.get("kind") == "view_once_trace"]
            mine = ([r for r in traces
                     if resolved is not None
                     and str(r.get("account") or "")
                     == resolved.id]
                    if resolved is not None else [])
            if mine:
                last = mine[-1]
                if str(last.get("outcome") or "") == "withheld":
                    # A withheld arrival (Nov 2026): the view-once
                    # reached this linked device, but WhatsApp
                    # withheld its content before it arrived —
                    # name it as withheld, never as a missed
                    # download, and tell him where to open it.
                    arrival_note = (
                        f" A view-once arrived {_when(last)} but "
                        "WhatsApp withheld its content from this "
                        "linked device — open it on your phone.")
                else:
                    arrival_note = (
                        f" Arrivals WERE observed ({len(mine)}) but "
                        f"none saved — last {_when(last)}, outcome "
                        f"{str(last.get('outcome') or 'unknown')}"
                        + (" (media missing at arrival)"
                           if last.get("media_missing") else "")
                        + ".")
            elif traces:
                others = sorted({str(r.get("account") or "?")
                                 for r in traces})
                arrival_note = (
                    " Arrivals were observed but traced under "
                    f"{', '.join(others)} — not this account, "
                    "so the observing runtime had no registry "
                    "account for this platform.")
            else:
                arrival_note = (
                    " No view-once arrival has ever been "
                    "observed on this account (zero trace "
                    "rows).")
            # ── WhatsApp platform truth (Nov 2026): on a
            # WhatsApp account the capture promise is dead —
            # view-once is withheld from linked devices before
            # it ever arrives, and no toggle changes that. The
            # reply says so instead of promising the vault will
            # keep it. Telegram accounts keep the capture story:
            # Telegram still delivers the bytes to clients.
            _wa_account = False
            if resolved is not None:
                _wa_account = str(
                    getattr(resolved, "platform", "") or "") \
                    == "whatsapp"
            elif personal_recs and all(
                    str(getattr(r, "platform", "") or "")
                    == "whatsapp" for r in personal_recs):
                _wa_account = True
            if multi:
                state = ("ON" if resolved.toggle("view_once")
                         else "OFF")
                if _wa_account:
                    return (
                        f"no view-once captures yet on {label} — "
                        f"capture is {state} for that account. On "
                        "WhatsApp, view-once cannot be captured "
                        "from a linked device: since November 2026 "
                        "WhatsApp withholds it before it ever "
                        "arrives, so open it on your phone."
                        + arrival_note
                        + _others())
                return (
                    f"no view-once captures yet on {label} — "
                    f"capture is {state} for that account. When "
                    f"it's on, view-once media sent to {label} "
                    f"is kept in your vault before it vanishes, "
                    f"and /viewonce shows it back."
                    + arrival_note
                    + _others()
                    + ("" if state == "ON" else
                       f" Turn it on with /pair toggle "
                       f"{resolved.id} view_once on."))
            states = []
            for rec in personal_recs:
                states.append(
                    f"{rec.id}: capture "
                    f"{'ON' if rec.toggle('view_once') else 'OFF'}")
            state = ("; ".join(states) if states else
                     "no paired personal account")
            # The turn-on pointer names the account and prints
            # only when its toggle is actually OFF — the old
            # text told the owner to turn it on while it sat ON.
            turn_on = ""
            if (resolved is not None
                    and not resolved.toggle("view_once")):
                turn_on = (f" Turn it on with /pair toggle "
                           f"{resolved.id} view_once on.")
            if _wa_account:
                return ("no view-once captures yet — on WhatsApp, "
                        "view-once cannot be captured from a linked "
                        "device: since November 2026 WhatsApp "
                        "withholds it before it ever arrives, so "
                        "open it on your phone. Right now: "
                        f"{state}." + arrival_note)
            return ("no view-once captures yet — when the "
                    "view_once toggle is on, view-once media "
                    "sent to your personal accounts is kept in "
                    "your vault before it vanishes, and /viewonce "
                    f"shows it back. Right now: {state}."
                    + arrival_note + turn_on)
        listing = "\n".join(
            _line(i + 1, r) for i, r in enumerate(entries[:10]))
        more = (f"\n  …and {len(entries) - 10} older (in "
                f"/pair saved)" if len(entries) > 10 else "")

        target = None
        note = ""
        if reply_to:
            # Scoped resolution (truth build): the reply means
            # the capture taken in THIS conversation — message
            # ids repeat across chats, so the vault never
            # resolves a reply across them.  The seat's account
            # joins the scope when the platform has exactly one
            # paired account (the only case where the seat's
            # account is knowable from the message alone) —
            # under per-account resolution the resolved account
            # scopes it the same way, so one account's capture
            # can never be handed back under another's ask.
            target = _scoped_reply_target(
                entries, message, reply_to,
                account_id=(resolved.id if resolved is not None
                            else ""))
            if target is None:
                # The reply named no capture exactly (the
                # quoted message's id is gone from the vault,
                # or the reply sits on a different message than
                # the capture): fall back to the newest capture
                # in THIS conversation from the hour before the
                # reply — same scope, never another chat's —
                # and SAY it fell back.  No fallback, no
                # capture: the honest miss below.
                target = _reply_fallback_target(
                    entries, message,
                    account_id=(resolved.id if resolved is not None
                                else ""))
                if target is not None:
                    form = "reply_fallback"
                    note = ("\n(fell back: that reply didn't "
                            "point at a capture exactly, so this "
                            "is the newest capture from this chat "
                            "in the hour before your reply — "
                            "reply to the view-once itself for "
                            "the exact one.)")
            if target is None:
                _note_reveal("miss", "reply")
                if multi:
                    return (
                        "that message has no view-once capture "
                        f"from this chat in {label}'s vault — a "
                        "reply only ever opens the capture taken "
                        "in the chat you're replying in, because "
                        "message ids repeat across chats. It "
                        "may have arrived with capture off, "
                        "never reached the surface, or live in "
                        "another chat — /viewonce N opens one "
                        f"by number. Captures I do hold on "
                        f"{label}:\n{listing}{more}"
                        + _others())
                return ("that message has no view-once capture "
                        "from this chat in the vault — a reply "
                        "only ever opens the capture taken in "
                        "the chat you're replying in, because "
                        "message ids repeat across chats. It "
                        "may have arrived with capture off, "
                        "never reached the surface, or live in "
                        "another chat — /viewonce N opens one "
                        f"by number. Captures I do hold:\n"
                        f"{listing}{more}")
        elif index is not None:
            if not 1 <= index <= len(entries):
                _note_reveal("miss", "index")
                if multi:
                    return (f"there are {len(entries)} capture"
                            f"{'s' if len(entries) != 1 else ''} "
                            f"on {label} — pick "
                            f"1–{len(entries)}:\n{listing}{more}"
                            + _others())
                return (f"there are {len(entries)} capture"
                        f"{'s' if len(entries) != 1 else ''} — "
                        f"pick 1–{len(entries)}:\n{listing}{more}")
            target = entries[index - 1]
        elif want_today:
            # Last-24-hours list, newest first: the day's
            # captures without opening one.  An empty day says
            # so honestly and names how many older captures the
            # vault still holds, instead of reading as "none
            # ever".
            now = time.time()
            today = [r for r in entries
                     if float(r.get("ts") or 0) >= now - 86400.0]
            if not today:
                _note_reveal("empty", "today")
                if multi:
                    return (f"no view-once captures in the last "
                            f"24 hours on {label} — the vault "
                            f"still holds {len(entries)} older "
                            f"capture"
                            f"{'s' if len(entries) != 1 else ''}. "
                            f"/viewonce list shows them all."
                            + _others())
                return (f"no view-once captures in the last 24 "
                        f"hours — the vault still holds "
                        f"{len(entries)} older capture"
                        f"{'s' if len(entries) != 1 else ''}. "
                        f"/viewonce list shows them all.")
            listing_today = "\n".join(
                _line(i + 1, r) for i, r in enumerate(today[:10]))
            more_today = (f"\n  …and {len(today) - 10} older today"
                          f" (in /pair saved)" if len(today) > 10
                          else "")
            if multi:
                return _with_buttons(
                    f"👁️ view-once captures in the last 24 "
                    f"hours on {label} (newest first) — "
                    f"/viewonce N opens one:\n{listing_today}"
                    f"{more_today}" + _others(), len(today))
            return _with_buttons(
                f"👁️ view-once captures in the last 24 hours "
                f"(newest first) — /viewonce N opens one:\n"
                f"{listing_today}{more_today}", len(today))
        elif want_list:
            if multi:
                return _with_buttons(
                    f"👁️ view-once captures on {label} "
                    f"(newest first) — /viewonce N opens "
                    f"one:\n{listing}{more}" + _others(),
                    len(entries))
            return _with_buttons(
                f"👁️ view-once captures (newest first) — "
                f"/viewonce N opens one:\n{listing}{more}",
                len(entries))
        else:
            target = entries[0]
            if len(entries) > 1:
                note = (f"\nthe rest:\n{listing}{more}\n"
                        f"/viewonce N opens another.")
                if multi:
                    note += _others()
        path = str(target.get("path") or "")
        who = str(target.get("poster_name") or "someone")
        if not path or not Path(path).exists():
            _note_reveal("file_gone", form, target)
            if multi:
                return (f"the capture from {who} "
                        f"({_when(target)}) on {label} is in "
                        f"the record but its file is gone from "
                        f"the vault — nothing left to show. "
                        f"/pair saved holds the record.")
            return (f"the capture from {who} ({_when(target)}) "
                    f"is in the record but its file is gone from "
                    f"the vault — nothing left to show. "
                    f"/pair saved holds the record.")
        gateway = getattr(self, "gateway", None)
        send_file = getattr(gateway, "send_file", None)
        if gateway is None or send_file is None:
            _note_reveal("send_failed", form, target)
            if multi:
                return (f"the capture from {who} is safe in "
                        f"{label}'s vault, but this surface "
                        f"can't carry media back — ask again "
                        f"from a chat that can.")
            return (f"the capture from {who} is safe in the "
                    f"vault, but this surface can't carry media "
                    f"back — ask again from a chat that can.")
        caption = (f"👁️ view-once from {who} · "
                   f"{_when(target)} — kept in your vault "
                   f"before it could vanish")
        if multi:
            caption += f" · {label}"
        result = send_file(
            str(getattr(message.chat, "platform", "") or ""),
            message.chat, path,
            caption=caption,
            # The record's own media kind (truth build): without
            # it the gateway defaults the reveal to a document
            # and a photo lands as an attachment instead of a
            # photo.  The gateway still downgrades an oversized
            # item to a document itself — the platform's cap,
            # honestly labelled by the send path.
            kind=str(target.get("media_kind") or ""))
        if not getattr(result, "ok", False):
            _note_reveal("send_failed", form, target)
            if multi:
                return (f"the capture from {who} is in "
                        f"{label}'s vault but sending it back "
                        f"failed: "
                        f"{getattr(result, 'error', '') or 'send refused'}")
            return (f"the capture from {who} is in the vault "
                    f"but sending it back failed: "
                    f"{getattr(result, 'error', '') or 'send refused'}")
        _note_reveal("found", form, target)
        if multi:
            return (f"👁️ that's the view-once from {who} "
                    f"({_when(target)}), straight from your "
                    f"vault ({label}).{note}")
        return (f"👁️ that's the view-once from {who} "
                f"({_when(target)}), straight from your vault."
                f"{note}")

    def _chatops_poststatus(self, tail: str,
                            message: Any) -> str:
        """/poststatus — post a status AS the owner on his
        personal surface (the status family's send half: the
        presence pack shipped viewing/saving/reacting, posting
        was never built).  WhatsApp takes text or media; the
        Telegram userbot takes media (stories are media posts
        — a text-only ask gets that platform truth, not a fake).
        Media comes from the command message itself (a photo or
        video sent with /poststatus as its caption) or from the
        message it replies to (the bridges download the quote's
        bytes for exactly this).  Owner-only by the control
        gate; a standing owner stop halts it like every other
        personal-surface act; a landed post is journaled in the
        personal vault, never a silent act as him.  From a bot
        chat the ask routes to the bot's own story verb (parity
        bundle #12): the Bot API's postStory, which posts on
        behalf of the bot's connected Telegram Business
        account — the one story route the platform gives bots."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "telegram-bot":
            return self._chatops_poststatus_bot(tail, message)
        if platform not in ("whatsapp", "telegram"):
            return ("/poststatus lives on your personal "
                    "WhatsApp or Telegram — run it from there.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return (f"no paired {platform} account — /pair one "
                    f"first; /poststatus posts from the personal "
                    f"account.")
        if svc["registry"].owner_stopped(platform):
            return (f"{platform} is under your standing stop — "
                    f"it stays halted until you start it again; "
                    f"nothing was posted.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here to post from."
        media_path = ""
        media_kind = ""
        for m in (getattr(message, "media", None) or []):
            p = str(getattr(m, "path", "") or "")
            if p:
                media_path = p
                media_kind = str(getattr(m, "kind", "") or "")
                break
        if not media_path:
            meta = getattr(message, "meta", None) or {}
            quoted = meta.get("replied_media_local") or {}
            if isinstance(quoted, dict) and quoted.get("path"):
                media_path = str(quoted["path"])
                media_kind = str(quoted.get("kind") or "")
        text = tail.strip()
        personal = svc["personal"]
        if platform == "whatsapp":
            fn = getattr(adapter, "send_status", None)
            if not callable(fn):
                return ("this WhatsApp surface has no "
                        "status-post verb wired.")
            if not text and not media_path:
                return ("usage: /poststatus text — or send "
                        "a photo/video with /poststatus as the "
                        "caption, or reply to one with it.")
            verdict = self._chatops_call(
                fn, text, media_path=media_path,
                caption=text if media_path else "")
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_status_posted(
                    platform, account_id=rec.id, text=text,
                    media_kind=media_kind,
                    source_id=str(verdict.get("message_id")
                                  or ""))
                return ("posted to your WhatsApp status"
                        + (f" — “{text}”" if text and not media_path
                           else "."))
            return self._chatops_verdict(verdict, "")
        fn = getattr(adapter, "send_story", None)
        if not callable(fn):
            return ("this Telegram surface has no story-post "
                    "verb wired.")
        if not media_path:
            return ("Telegram stories are media posts — send "
                    "a photo or video with /poststatus as the "
                    "caption. (Text statuses are a WhatsApp "
                    "shape; nothing was posted.)")
        landed = self._chatops_call(fn, media_path, text)
        if landed is True:
            personal.note_status_posted(
                platform, account_id=rec.id, text=text,
                media_kind=media_kind)
            return "posted to your Telegram story."
        if isinstance(landed, dict):
            return self._chatops_verdict(landed, "")
        return ("couldn't do it — the story post did not land "
                "(not connected, or Telegram refused it).")

    def _chatops_gstatus(self, tail: str, message: Any) -> str:
        """/gstatus — post a GROUP status (groupStatusMessageV2,
        the purple-ring status a group shows) as the owner on
        his personal WhatsApp surface. The group the command
        runs in, or a named one (``/gstatus to <group> [text]``).
        Text, or an image/video from the command message itself
        (a photo or video sent with /gstatus as its caption) or
        from the message it replies to — the same media
        extraction as /poststatus. Both engines refuse media
        group statuses today, each naming its reason (the Go
        engine cannot type the stanza; the pinned Baileys has
        no V2 field in its protocol definitions), so a media
        ask is refused honestly, never faked. Owner-only by the control
        gate; a standing owner stop halts it like every other
        personal-surface act; a landed post is journaled in
        the personal vault, never a silent act as him. Group
        statuses are a WhatsApp shape — any other surface gets
        that platform truth, not a fake. Not /gcstatus: that
        command READS this group's stats; this one POSTS a
        status to a group."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform != "whatsapp":
            return ("/gstatus posts a WhatsApp group status — "
                    "group statuses are a WhatsApp shape; run "
                    "it from your WhatsApp surface.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return ("no paired whatsapp account — /pair one "
                    "first; /gstatus posts from the personal "
                    "account.")
        if svc["registry"].owner_stopped(platform):
            return ("whatsapp is under your standing stop — "
                    "it stays halted until you start it again; "
                    "nothing was posted.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return "no live whatsapp surface here to post from."
        fn = getattr(adapter, "send_group_status", None)
        if not callable(fn):
            return ("this WhatsApp surface has no group-status "
                    "verb wired.")
        media_path = ""
        media_kind = ""
        for m in (getattr(message, "media", None) or []):
            p = str(getattr(m, "path", "") or "")
            if p:
                media_path = p
                media_kind = str(getattr(m, "kind", "") or "")
                break
        if not media_path:
            meta = getattr(message, "meta", None) or {}
            quoted = meta.get("replied_media_local") or {}
            if isinstance(quoted, dict) and quoted.get("path"):
                media_path = str(quoted["path"])
                media_kind = str(quoted.get("kind") or "")
        group_jid, group_name, text, error = \
            self._gstatus_target(adapter, tail, message)
        if error:
            return error
        if not text and not media_path:
            return ("usage: /gstatus [text] — or send a "
                    "photo/video with /gstatus as the caption, "
                    "or reply to one with it. In a DM, name the "
                    "group: /gstatus to <group> [text].")
        verdict = self._chatops_call(
            fn, group_jid, text, media_path=media_path,
            caption=text if media_path else "")
        if isinstance(verdict, dict) and verdict.get("ok"):
            personal = svc["personal"]
            personal.note_status_posted(
                platform, account_id=rec.id, text=text,
                media_kind=media_kind,
                source_id=str(verdict.get("message_id") or ""),
                via="/gstatus", group_id=group_jid)
            display = self._gstatus_display(adapter, group_jid,
                                            group_name)
            return ("posted to the " + display + " group status"
                    + (f" — “{text}”" if text and not media_path
                       else "."))
        return self._chatops_verdict(verdict, "")

    def _gstatus_target(self, adapter: Any, tail: str,
                        message: Any
                        ) -> tuple[str, str, str, str]:
        """Which group's status /gstatus posts to.

        Returns ``(group_jid, display_name, text, error)`` —
        ``error`` is "" on success. The group the command runs
        in wins, unless the tail opens with ``to <group>``: a
        full @g.us JID, or a group subject matched as the
        LONGEST prefix of the rest (subjects are multi-word,
        so the match is against the account's known groups and
        the longest wins when one subject prefixes another —
        "Devon Fans" beats "Devon"). A name no known group
        matches is an honest refusal, never a post to a
        guessed group."""
        chat = getattr(message, "chat", None)
        chat_id = str(getattr(chat, "chat_id", "") or "").strip()
        title = str(getattr(chat, "title", "") or "").strip()
        text = str(tail or "").strip()
        if text.lower().startswith("to "):
            rest = text[3:].strip()
            if not rest:
                return ("", "", "",
                        "usage: /gstatus to <group> [text] — "
                        "name the group.")
            first = rest.split(None, 1)[0]
            if first.endswith("@g.us"):
                return (first, "",
                        rest[len(first):].strip(), "")
            try:
                groups = adapter.groups(limit=500) or []
            except Exception:  # noqa: BLE001 - honest refusal
                return ("", "", "",
                        "couldn't list your groups to find that "
                        "one — nothing was posted.")
            lowered = rest.lower()
            best = None
            for g in groups:
                if not isinstance(g, dict):
                    continue
                subject = str(g.get("subject") or "").strip()
                if not subject:
                    continue
                if (lowered == subject.lower() or
                        lowered.startswith(subject.lower() + " ")) \
                        and (best is None or len(subject) > len(
                            str(best.get("subject") or ""))):
                    best = g
            if best is None:
                return ("", "", "",
                        "no group matches that name — check the "
                        "spelling, or run /gstatus in the group "
                        "itself.")
            subject = str(best.get("subject") or "").strip()
            return (str(best.get("id") or ""), subject,
                    rest[len(subject):].strip(), "")
        if chat_id.endswith("@g.us"):
            return chat_id, title, text, ""
        return ("", "", "",
                "/gstatus posts to a group's status — run it in "
                "a group, or name one: /gstatus to <group> "
                "[text].")

    def _gstatus_display(self, adapter: Any, group_jid: str,
                         group_name: str) -> str:
        """The name a posted group status is reported under:
        the resolved subject when known, else the subject from
        the account's group list, else the JID itself — never
        a blank, never a guessed name."""
        if group_name:
            return group_name
        try:
            for g in adapter.groups(limit=500) or []:
                if isinstance(g, dict) and \
                        str(g.get("id") or "") == group_jid:
                    subject = str(g.get("subject") or "").strip()
                    if subject:
                        return subject
        except Exception:  # noqa: BLE001 - display only
            pass
        return group_jid

    def _chatops_sendform(self, kind: str, tail: str,
                          message: Any) -> str:
        """/sendonce + /sendnote — send media INTO THIS CHAT in
        a special form, AS the owner (parity bundle #10: the
        census graded view-once sending and video-note sending
        ABSENT on every surface).

        /sendonce re-sends a photo/video the recipient can open
        ONCE. It is a WhatsApp form: Telegram has no view-once
        media outside secret chats, and the Telegram answer
        says exactly that rather than sending a permanent copy
        under a view-once label. /sendnote re-sends a video as
        a ROUND video note — WhatsApp's ptv form, Telegram's
        video-note form on both its surfaces.

        The media is the command message's own attachment or
        the message it replies to (the /poststatus extraction);
        the tail is the caption. Owner-only by the control
        gate; a standing owner stop halts it like every other
        personal-surface act; a landed send is journaled in
        the personal vault, never a silent act as him."""
        from ...social.chat.base import MediaRef

        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform not in ("whatsapp", "telegram"):
            return (f"/{kind} lives on your personal WhatsApp "
                    f"or Telegram — run it from there.")
        if kind == "sendonce" and platform == "telegram":
            return ("Telegram has no view-once media outside "
                    "secret chats — nothing was sent. "
                    "View-once is a WhatsApp form; run /sendonce "
                    "from your WhatsApp surface.")
        svc, rec, error = self._chatops_gated_account(
            platform, kind)
        if error:
            return error
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here to send from."
        media_path, media_kind = self._chatops_media_of(message)
        if not media_path:
            return (f"usage: send a photo/video with /{kind} "
                    f"[caption] as its caption, or reply to one "
                    f"with /{kind} [caption].")
        personal = svc["personal"]
        chat_id = str(getattr(chat, "chat_id", "") or "")
        if kind == "sendonce":
            if media_kind not in ("image", "photo", "video"):
                return ("/sendonce needs a photo or a video — "
                        f"that attachment is a "
                        f"{media_kind or 'unknown'}; nothing "
                        f"was sent.")
            media = MediaRef(path=media_path, kind=media_kind,
                             view_once=True)
            journal_kind = "message_viewonce_sent"
            done = ("sent view-once — one look, then it's gone.")
        else:
            if media_kind not in ("video", "video_note"):
                return ("/sendnote needs a video — that "
                        f"attachment is a "
                        f"{media_kind or 'unknown'}; nothing "
                        f"was sent.")
            media = MediaRef(path=media_path, kind="video_note")
            journal_kind = "message_videonote_sent"
            done = "sent as a round video note."
        result = self._chatops_call(
            adapter.send_media, chat, media, caption=tail)
        if isinstance(result, dict):
            ok = bool(result.get("ok"))
            err = str(result.get("error") or "")
            mid = str(result.get("message_id") or "")
        else:
            ok = bool(getattr(result, "ok", False))
            err = str(getattr(result, "error", "") or "")
            mid = str(getattr(result, "message_id", "") or "")
        if ok:
            personal.note_message_acted(
                platform, kind=journal_kind,
                account_id=rec.id, chat_id=chat_id,
                dest_id=mid,
                note=f"sent as the owner via /{kind}")
            return done
        if "queued for delivery" in err:
            # The bridge is down and the adapter's outbox holds
            # the send WITH its form: it goes out in form on
            # reconnect, and the answer says so plainly.
            return (f"the {platform} bridge is down — queued; "
                    f"it goes out in form the moment it "
                    f"reconnects.")
        return (f"couldn't do it — "
                f"{err or 'the surface refused the send'}")

    def _chatops_poststatus_bot(self, tail: str,
                                message: Any) -> str:
        """/poststatus from a bot chat (parity bundle #12): the
        bot adapter's post_story — Bot API postStory through the
        bot's Telegram Business connection.  Not a paired
        personal surface, so no personal-vault journal and no
        personal-account gate: the act is the BOT's, on behalf
        of the business account that connected it, and the
        adapter's refusal (no connection, no stories right)
        answers in the platform's own terms."""
        adapter = self._adapter_for("telegram-bot")
        if adapter is None:
            return "no live Telegram bot surface here to post from."
        fn = getattr(adapter, "post_story", None)
        if not callable(fn):
            return ("this bot surface has no story-post verb "
                    "wired.")
        media_path, _kind = self._chatops_media_of(message)
        if not media_path:
            return ("bot stories are media posts — send a photo "
                    "or video with /poststatus as its caption, "
                    "or reply to one with it. The bot posts "
                    "through its Telegram Business connection "
                    "(the one story route the Bot API gives "
                    "bots); a channel story is not a bot act — "
                    "/chanstory posts those from your personal "
                    "Telegram.")
        verdict = self._chatops_call(fn, media_path,
                                     caption=tail.strip())
        return self._chatops_verdict(
            verdict,
            "posted to your story through the bot's business "
            "connection.")

    def _chatops_chanstory(self, tail: str,
                           message: Any) -> str:
        """/chanstory — post to a CHANNEL as the owner, on his
        personal surface (channel stories build, 2026-11-07).
        On WhatsApp this posts a channel POST — it lands in the
        channel feed and persists like one.  WhatsApp's Channel
        Status (the Status-tray stories that expire in 24h) is
        a DIFFERENT feature, and no bridge library exposes
        posting one (status mining, 2026-11-07): a named wall,
        so the WhatsApp half of this command says "channel
        post" and never "story".  On Telegram it IS a real
        story — stories.SendStory with the channel as peer.
        The channel is named first: a WhatsApp channel link or
        JID or invite code or the channel's name, a Telegram
        @name or channel id.  Media comes from the command
        message itself or the message it replies to, exactly
        like /poststatus.  Owner-only by the control gate; a
        standing owner stop halts it like every other
        personal-surface act; a landed post is journaled in the
        personal vault, never a silent act as him.  From a bot
        chat the answer is the platform truth (parity bundle
        #12): the Bot API has no channel-story method for bots
        at all, so the command names its real homes."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "telegram-bot":
            return ("channel stories are a personal-account "
                    "post — the Bot API gives bots no "
                    "channel-story method at all. Run /chanstory "
                    "from your personal Telegram to post one; "
                    "from this bot chat, /poststatus posts a "
                    "story through the bot's Telegram Business "
                    "connection instead.")
        if platform not in ("whatsapp", "telegram"):
            return ("/chanstory lives on your personal "
                    "WhatsApp or Telegram — run it from there.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return (f"no paired {platform} account — /pair one "
                    f"first; /chanstory posts from the personal "
                    f"account.")
        if svc["registry"].owner_stopped(platform):
            return (f"{platform} is under your standing stop — "
                    f"it stays halted until you start it again; "
                    f"nothing was posted.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here to post from."
        usage = ("usage: /chanstory channel text — on WhatsApp "
                 "the channel as its link, JID, invite code or "
                 "name; on Telegram its @name or id. Or send a "
                 "photo/video with /chanstory channel caption "
                 "as its caption, or reply to one with it.")
        if not tail:
            return usage
        parts = tail.split(None, 1)
        target = parts[0].strip()
        text = parts[1].strip() if len(parts) > 1 else ""
        media_path = ""
        media_kind = ""
        for m in (getattr(message, "media", None) or []):
            p = str(getattr(m, "path", "") or "")
            if p:
                media_path = p
                media_kind = str(getattr(m, "kind", "") or "")
                break
        if not media_path:
            meta = getattr(message, "meta", None) or {}
            quoted = meta.get("replied_media_local") or {}
            if isinstance(quoted, dict) and quoted.get("path"):
                media_path = str(quoted["path"])
                media_kind = str(quoted.get("kind") or "")
        personal = svc["personal"]
        if platform == "whatsapp":
            jid, name, text, error = self._chanstory_wa_channel(
                adapter, tail)
            if error:
                return error
            fn = getattr(adapter, "channel_send", None)
            if not callable(fn):
                return ("this WhatsApp surface has no "
                        "channel-post verb wired.")
            if not text and not media_path:
                return usage
            verdict = self._chatops_call(
                fn, jid, text, media_path=media_path,
                caption=text if media_path else "")
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_channel_posted(
                    platform, account_id=rec.id, channel_id=jid,
                    channel_name=name, text=text,
                    media_kind=media_kind,
                    source_id=str(verdict.get("server_id") or ""))
                where = f"“{name}”" if name else "your channel"
                return (f"posted to {where} on WhatsApp — a "
                        f"channel post in the channel feed. "
                        f"(WhatsApp's Channel Status tray stories "
                        f"can't be posted by any bridge library "
                        f"yet.)")
            return self._chatops_verdict(verdict, "")
        # Telegram: a channel story is a media post, and the
        # channel must be one this account admins — Telegram
        # itself refuses otherwise (boost level included), and
        # its refusal comes back in the verdict's own words.
        fn = getattr(adapter, "send_channel_story", None)
        if not callable(fn):
            return ("this Telegram surface has no channel-story "
                    "verb wired.")
        if not media_path:
            return ("Telegram channel stories are media posts "
                    "— send a photo or video with /chanstory "
                    "channel caption as its caption. (Text "
                    "channel posts are a WhatsApp shape; nothing "
                    "was posted.)")
        ref = target
        if "t.me/" in ref:
            ref = "@" + ref.split("t.me/")[-1].strip("/")
        verdict = self._chatops_call(fn, ref, media_path, text)
        if isinstance(verdict, dict) and verdict.get("ok"):
            personal.note_channel_posted(
                platform, account_id=rec.id, channel_id=ref,
                text=text, media_kind=media_kind)
            return "posted to the channel's story on Telegram."
        return self._chatops_verdict(verdict, "")

    def _chanstory_wa_channel(self, adapter: Any, tail: str
                              ) -> tuple[str, str, str, str]:
        """Resolve the WhatsApp channel a /chanstory tail names:
        (jid, name, rest_text, error) — exactly one of jid /
        error is set, and rest_text is what follows the channel
        reference (the post's text).  Accepted forms, in order:
        the channel JID itself; a whatsapp.com/channel link
        (its invite code resolves through the bridge); the
        channel's NAME among the channels this surface already
        knows — the longest word-prefix of the tail that
        uniquely matches a known channel title, so multi-word
        names work (a guess between two channels is a mispost
        waiting to happen, so ambiguity is an error, never a
        pick); a bare invite code."""
        tail = tail.strip()
        tokens = tail.split()
        if not tokens:
            return "", "", "", "usage: /chanstory channel text"
        first = tokens[0]
        if first.endswith("@newsletter"):
            return first, "", tail[len(first):].strip(), ""
        if "whatsapp.com/channel/" in first:
            code = first.split("whatsapp.com/channel/")[-1]
            code = code.strip("/").split("/")[0].strip()
            jid, name, error = self._chanstory_resolve_code(
                adapter, code)
            return jid, name, tail[len(first):].strip(), error
        rows: list[dict[str, Any]] = []
        chats = getattr(adapter, "chats", None)
        if callable(chats):
            try:
                rows = [r for r in (chats(limit=500) or [])
                        if str(r.get("kind") or "") == "channel"]
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_chatops.chanstory_chats",
                               exc)
                rows = []
        for k in range(len(tokens), 0, -1):
            cand = " ".join(tokens[:k]).lower()
            matches = [r for r in rows
                       if str(r.get("title") or "").lower() == cand]
            if len(matches) == 1:
                return (str(matches[0].get("id") or ""),
                        str(matches[0].get("title") or ""),
                        " ".join(tokens[k:]), "")
            if len(matches) > 1:
                return "", "", "", (
                    f"more than one channel named "
                    f"“{' '.join(tokens[:k])}” here — use its "
                    f"link or JID so the post lands on the "
                    f"right one.")
        if "@" not in first and "." not in first:
            jid, name, error = self._chanstory_resolve_code(
                adapter, first)
            if not error:
                return jid, name, tail[len(first):].strip(), ""
            return "", "", "", error
        return "", "", "", (
            f"no channel here answers to “{first}” — pass its "
            f"link, its invite code, its name, or its JID (it "
            f"ends in @newsletter).")

    def _chanstory_resolve_code(self, adapter: Any, code: str
                                ) -> tuple[str, str, str]:
        """(jid, name, error) for one channel invite code."""
        fn = getattr(adapter, "channel_resolve_invite", None)
        if not callable(fn):
            return "", "", ("this WhatsApp surface cannot "
                            "resolve channel links — pass the "
                            "channel JID (it ends in @newsletter).")
        verdict = self._chatops_call(fn, code)
        if isinstance(verdict, dict) and verdict.get("ok"):
            return (str(verdict.get("chat") or ""),
                    str(verdict.get("name") or ""), "")
        return "", "", self._chatops_verdict(verdict, "")

    # ── channel texts (owner ask, 2026-11-08) ────────────────

    def _chatops_channeltexts(self, tail: str,
                               message: Any) -> str:
        """/channeltexts — pull one channel's stored texts as
        a FILE (owner ask 2026-11-08 01:31, file delivery per
        his 01:34 addendum): the export lands in the chat as a
        document — channel name, timestamps, senders, full
        texts — and this reply carries only the coverage
        summary.  WhatsApp texts read from the personal vault's
        channel_post rows (the sweep's saves, captions
        included); Telegram texts from the vault's
        brain-isolated tg_channel_post archive (the sighting
        funnel's writer — posts before that archive existed
        were noted and dropped by the channel posture, and the
        export's header says so rather than reading as a quiet
        channel).  Resolution spans BOTH platforms' stores and
        never guesses between two channels with the same name.
        Owner-only by the control gate; read-only — a standing
        stop does not block reading his own archive."""
        import shutil
        import tempfile
        import zipfile
        from pathlib import Path

        from ...social.chat import channeltexts as _ct
        from ...social.chat.base import ChatKind, ChatRef
        from ...social.pairing import resolve_account

        usage = ("usage: /channeltexts channel [--days N] "
                 "[--since DATE] [--until DATE] [--limit N] "
                 "[--format txt|md|csv] [--pull [N]] — the "
                 "channel by name, its WhatsApp JID/link or "
                 "its Telegram @name/id; prefix wa: or tg: to "
                 "pick a platform when a name lives on both.")
        query, opts, error = _ct.parse_tail(tail)
        if error:
            return f"{error} {usage}"
        if not query:
            return usage
        svc = self._pairing_personal()
        personal = svc["personal"]
        vault = personal.vault
        registry = svc["registry"]

        want_platform = ""
        lowered = query.lower()
        for prefix, plat in (("whatsapp:", "whatsapp"),
                             ("wa:", "whatsapp"),
                             ("telegram:", "telegram"),
                             ("tg:", "telegram")):
            if lowered.startswith(prefix):
                want_platform = plat
                query = query[len(prefix):].strip()
                break
        if not query:
            return usage

        # The candidate universe: channels with stored texts
        # (the vault index) + channels Devon knows (the group
        # registry's notes, the WhatsApp surface's channel
        # chats) — knowing a channel and holding its texts are
        # different facts, and the answers below keep them so.
        candidates: dict[tuple[str, str], dict[str, Any]] = {}

        def _note(platform: str, channel_id: str,
                  name: str, stored: bool) -> None:
            if not platform or not channel_id:
                return
            slot = candidates.setdefault(
                (platform, channel_id),
                {"platform": platform, "channel_id": channel_id,
                 "channel_name": "", "stored": False})
            if name:
                slot["channel_name"] = name
            slot["stored"] = slot["stored"] or stored

        for slot in vault.channel_index():
            _note(str(slot["platform"]), str(slot["channel_id"]),
                  str(slot["channel_name"]), True)
        surface_fn = getattr(self, "_group_surface", None)
        if callable(surface_fn):
            try:
                surface = surface_fn()
                for key in surface.channel_keys():
                    plat, _, cid = str(key).partition(":")
                    _note("telegram" if plat.startswith("telegram")
                          else plat, cid,
                          surface.channel_title(key), False)
            except Exception as exc:  # noqa: BLE001 - a hint
                record_failure("runtime_chatops.channeltexts_"
                               "registry", exc)
        wa_adapter = self._adapter_for("whatsapp")
        chats_fn = getattr(wa_adapter, "chats", None)
        if callable(chats_fn):
            try:
                for row in (chats_fn(limit=500) or []):
                    if str(row.get("kind") or "") == "channel":
                        _note("whatsapp",
                              str(row.get("id") or ""),
                              str(row.get("title") or ""), False)
            except Exception as exc:  # noqa: BLE001 - a hint
                record_failure("runtime_chatops.channeltexts_"
                               "chats", exc)

        def _scoped(slot: dict[str, Any]) -> bool:
            return not want_platform \
                or slot["platform"] == want_platform

        matches: list[dict[str, Any]] = []
        if query.endswith("@newsletter"):
            matches = [s for s in candidates.values()
                       if s["channel_id"] == query and _scoped(s)]
            if not matches:
                matches = [{"platform": "whatsapp",
                            "channel_id": query,
                            "channel_name": "", "stored": False}]
        elif query.startswith("@") or "t.me/" in query:
            name = query.split("t.me/")[-1].strip("/") \
                .lstrip("@").lower()
            matches = [s for s in candidates.values()
                       if s["platform"] == "telegram" and _scoped(s)
                       and (s["channel_name"].lower() == name
                            or s["channel_id"].lower() == name)]
            if not matches:
                ref, _ad, err = self._chatops_target(message,
                                                     query)
                if not err and ref is not None:
                    plat = str(getattr(ref, "platform", "") or "")
                    if plat.startswith("telegram"):
                        matches = [{
                            "platform": "telegram",
                            "channel_id": str(
                                getattr(ref, "chat_id", "") or ""),
                            "channel_name": str(
                                getattr(ref, "title", "") or ""),
                            "stored": False}]
                        for s in candidates.values():
                            if (s["platform"] == "telegram"
                                    and s["channel_id"]
                                    == matches[0]["channel_id"]):
                                matches = [s]
                                break
        elif query.lstrip("-").isdigit():
            matches = [s for s in candidates.values()
                       if s["channel_id"] == query and _scoped(s)]
            if not matches:
                matches = [{"platform": "telegram",
                            "channel_id": query,
                            "channel_name": "", "stored": False}]
        else:
            q = query.lower()
            exact = [s for s in candidates.values()
                     if _scoped(s)
                     and s["channel_name"].lower() == q]
            matches = exact or [
                s for s in candidates.values()
                if _scoped(s) and q in s["channel_name"].lower()]

        if len(matches) > 1:
            listing = "; ".join(
                f"“{s['channel_name'] or s['channel_id']}” on "
                f"{'WhatsApp' if s['platform'] == 'whatsapp' else 'Telegram'}"
                for s in matches)
            return (f"more than one channel answers to "
                    f"“{query}”: {listing} — prefix wa: or tg:, "
                    f"or use the channel's JID/@name/id, so the "
                    f"pull reads the right one.")
        if not matches:
            stored_names = sorted({
                s["channel_name"] for s in candidates.values()
                if s["stored"] and s["channel_name"]})
            hint = (f" Channels with stored texts: "
                    f"{', '.join(stored_names)}."
                    if stored_names else
                    " No channel has any stored texts yet.")
            return (f"no channel here answers to “{query}”."
                    f"{hint}")
        target = matches[0]
        platform = str(target["platform"])
        channel_id = str(target["channel_id"])
        channel_name = str(target["channel_name"] or channel_id)

        pulled = 0
        pull_note = ""
        if opts["pull"]:
            if platform != "telegram":
                pull_note = (" --pull reads Telegram history; "
                             "WhatsApp posts arrive through the "
                             "saving sweep.")
            else:
                adapter = self._adapter_for("telegram")
                history = getattr(adapter, "history", None)
                if not callable(history):
                    pull_note = (" --pull found no history verb "
                                 "on this Telegram surface (the "
                                 "bot API keeps no channel "
                                 "history; the userbot surface "
                                 "can pull).")
                else:
                    ref = ChatRef(platform="telegram",
                                  chat_id=channel_id,
                                  kind=ChatKind.CHANNEL,
                                  title=channel_name)
                    try:
                        history_rows = history(ref,
                                               int(opts["pull"])) \
                            or []
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "runtime_chatops.channeltexts_pull",
                            exc)
                        history_rows = []
                        pull_note = (" --pull's history read "
                                     "failed; the archive below "
                                     "is what arrived live.")
                    download = getattr(
                        adapter, "download_message_media", None)
                    tmpdir = None
                    dl_ok = 0
                    dl_fail = 0
                    try:
                        for hrow in history_rows:
                            hmedia = getattr(hrow, "media", None) \
                                or []
                            kind = str(getattr(
                                hmedia[0], "kind", "")
                                or "") if hmedia else ""
                            # A media post's bytes come down here,
                            # into a scratch dir, and land in the
                            # vault with the row (the archive keeps
                            # the copy; the scratch dir is removed
                            # below).  A failed download never
                            # blocks the text: the post archives
                            # text-only and the pull note says so.
                            media_path = ""
                            if kind and kind != "text" \
                                    and callable(download):
                                if tmpdir is None:
                                    tmpdir = tempfile.mkdtemp(
                                        prefix="channeltexts-pull-")
                                try:
                                    media_path = str(download(
                                        ref,
                                        str(getattr(
                                            hrow, "message_id", "")
                                            or ""),
                                        tmpdir) or "")
                                except Exception as exc:  # noqa: BLE001
                                    record_failure(
                                        "runtime_chatops."
                                        "channeltexts_pull_dl", exc)
                                    media_path = ""
                                if media_path:
                                    dl_ok += 1
                                else:
                                    dl_fail += 1
                            landed = personal.observe_channel_text(
                                "telegram", channel_id=channel_id,
                                channel_name=channel_name,
                                text=str(getattr(hrow, "text", "")
                                         or ""),
                                media_kind=kind,
                                media_path=media_path,
                                source_id=str(getattr(
                                    hrow, "message_id", "") or ""),
                                ts=float(getattr(hrow, "ts", 0.0)
                                         or 0.0))
                            pulled += len(landed)
                    finally:
                        if tmpdir is not None:
                            shutil.rmtree(tmpdir, ignore_errors=True)
                    if history_rows and not pull_note:
                        pull_note = (f" Pulled {pulled} more "
                                     f"post(s) from the "
                                     f"channel's history into "
                                     f"the archive.")
                        if dl_ok or dl_fail:
                            pull_note += (
                                f" {dl_ok} image(s) downloaded"
                                f" into the archive, {dl_fail}"
                                f" could not be downloaded.")

        rows = vault.channel_texts(platform=platform,
                                   channel_id=channel_id,
                                   channel_name=channel_name)
        rec = resolve_account(registry, platform)
        if not rows:
            plat_name = ("WhatsApp" if platform == "whatsapp"
                         else "Telegram")
            if rec is None:
                return (f"“{channel_name}” is a {plat_name} "
                        f"channel, but no {plat_name} account is "
                        f"paired — nothing archives its posts. "
                        f"/pair one first.")
            if not rec.toggle("status_saving"):
                return (f"nothing stored for “{channel_name}” "
                        f"— status_saving is off for {rec.id}, "
                        f"and that switch is what saves channel "
                        f"posts on {plat_name} (statuses and "
                        f"channel posts share it). /pair toggle "
                        f"{rec.id} status_saving on starts "
                        f"saving; posts from before then were "
                        f"never kept.")
            depth = ("the sweep keeps the newest 50 posts per "
                     "followed channel on each beat — a post "
                     "older than that window when a beat ran "
                     "was never fetched."
                     if platform == "whatsapp" else
                     "the archive keeps posts that arrive from "
                     "now on; --pull backfills from the "
                     "userbot's history.")
            return (f"channel saving is on for {rec.id}, but "
                    f"no posts from “{channel_name}” are stored "
                    f"yet — {depth}")

        stored_cov = _ct.coverage(rows)
        shown = _ct.filter_rows(rows, opts)
        if not shown:
            return (f"“{channel_name}”: nothing in that window "
                    f"— the store holds "
                    f"{_ct.coverage_line(stored_cov)}. Widen "
                    f"the window and the texts are here.")
        bundle, missing = _ct.plan_bundle(shown)
        bundle_names = {i: name for i, _p, name in bundle}
        body = _ct.render_export(
            shown, channel_name=channel_name, platform=platform,
            channel_id=channel_id, fmt=str(opts["format"]),
            stored=stored_cov, opts=opts,
            exported_ts=float(time.time()),
            bundle_names=bundle_names)
        filename = (f"{_ct.slugify(channel_name)}-texts."
                    f"{opts['format']}")
        ws = Path(str(getattr(
            getattr(getattr(self, "context", None), "settings",
                    None), "workspace_dir", ".") or "."))
        out_dir = ws / "data" / "exports"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / filename
            path.write_text(body, encoding="utf-8")
        except OSError as exc:
            record_failure("runtime_chatops.channeltexts_write",
                           exc)
            return (f"the export for “{channel_name}” was "
                    f"built but writing the file failed: {exc}")
        # The bundle: the texts file plus every media file that
        # still exists, in one ZIP.  No images → the plain file
        # goes out exactly as before.  A ZIP that cannot be
        # built falls back to the plain texts file, re-rendered
        # without bundle names so no note promises a bundle
        # that never left.
        zip_failed = ""
        if bundle:
            zip_name = f"{_ct.slugify(channel_name)}-texts.zip"
            zip_path = out_dir / zip_name
            try:
                with zipfile.ZipFile(zip_path, "w",
                                     zipfile.ZIP_DEFLATED) as zf:
                    zf.write(path, arcname=filename)
                    for _i, src, arcname in bundle:
                        zf.write(src, arcname=arcname)
            except OSError as exc:
                record_failure("runtime_chatops.channeltexts_zip",
                               exc)
                zip_failed = str(exc)
                bundle = []
                bundle_names = {}
                body = _ct.render_export(
                    shown, channel_name=channel_name,
                    platform=platform, channel_id=channel_id,
                    fmt=str(opts["format"]), stored=stored_cov,
                    opts=opts, exported_ts=float(time.time()))
                path.write_text(body, encoding="utf-8")
            else:
                path = zip_path
                filename = zip_name
        windowed = _ct.filter_rows(
            rows, {**opts, "limit": 0})
        summary = (f"📄 “{channel_name}” "
                   f"({'WhatsApp' if platform == 'whatsapp' else 'Telegram'})"
                   f" — {len(shown)} post(s) in {filename}. "
                   f"Stored coverage: "
                   f"{_ct.coverage_line(stored_cov)}.")
        if bundle:
            summary += (f" {len(bundle)} image(s) bundled in the "
                        f"zip.")
        if missing:
            summary += (f" {missing} media post(s) have no saved "
                        f"file.")
        if zip_failed:
            summary += (f" The image bundle could not be built "
                        f"({zip_failed}); the texts file went out "
                        f"on its own.")
        if len(shown) < len(windowed):
            summary += (f" Showing the latest {len(shown)} of "
                        f"{len(windowed)} in the window — "
                        f"raise --limit or narrow the window "
                        f"for the rest.")
        summary += pull_note
        gateway = getattr(self, "gateway", None)
        send_file = getattr(gateway, "send_file", None)
        if gateway is None or send_file is None:
            return (f"{summary} The file is built at {path}, "
                    f"but this surface can't carry files back.")
        result = send_file(
            str(getattr(message.chat, "platform", "") or ""),
            message.chat, str(path), caption=summary,
            name=filename)
        if not getattr(result, "ok", False):
            return (f"{summary} Sending the file failed: "
                    f"{getattr(result, 'error', '') or 'send refused'} "
                    f"(it is kept at {path}.)")
        try:
            personal.note_channel_texts_exported(
                platform,
                account_id=str(rows[0].get("account") or ""),
                channel_id=channel_id,
                channel_name=channel_name, count=len(shown),
                fmt=str(opts["format"]), filename=filename)
        except Exception as exc:  # noqa: BLE001 - a record,
            record_failure(  # never a gate on the delivery
                "runtime_chatops.channeltexts_journal", exc)
        return summary

    # ── /convtxt picker: every channel + group, one pick ─────
    #
    # Plain /convtxt (alias kind) and plain /convtexts list ALL
    # channels + groups the real stores know — the vault's
    # channel journal (Telegram + WhatsApp channels with stored
    # texts), the group surface's registry (groups Devon serves
    # + channel notes, Discord guild channels included), the
    # WhatsApp bridge's chat/group lists (its ledger's rooms),
    # and the chat-title index (every titled chat seen in live
    # traffic; kind inferred from the id shape — a Discord id
    # alone cannot tell a DM from a guild channel, so Discord
    # entries enter only through the group registry / an
    # adapter listing that names the kind).  DMs never list.
    # The reply is dynamic buttons (one per entry, callback
    # ``convtxt pick <token> <n>`` inside Telegram's 47-byte
    # budget) over the same numbered text list, and the numbers
    # are armed in the button-pick operation store so a bare
    # number reply runs exactly the command a tap would.  The
    # token state binds (chat, owner) and expires with the
    # numbered list; a pick re-arms the numbers so several
    # pulls can ride one list.  Selection reuses the export
    # paths whole: groups through _chatops_convtexts' live
    # read, channels through _chatops_channeltexts' archive —
    # file + coverage summary either way.

    _CONVTXT_PICKER_TTL_S = 600.0
    _CONVTXT_PAGE_SIZE = 20

    @staticmethod
    def _convtxt_owner_key(message: Any) -> str:
        """The (chat, owner) slot key the runtime's bare-number
        hook resolves picks in — same derivation as
        runtime._pick_owner_key (WhatsApp phone/LID fold)."""
        sender_id = str(getattr(message, "sender_id", "") or "")
        sender = str(getattr(message, "sender", "") or "")
        meta = getattr(message, "meta", None)
        alt_id = ""
        if isinstance(meta, dict):
            alt_id = str(meta.get("sender_alt_id") or "").strip()
        try:
            from ...games.players import canonical_whatsapp_sender_id
            folded = canonical_whatsapp_sender_id(
                sender_id, alt_id)
        except Exception:  # noqa: BLE001 - fold is a hint
            folded = ""
        return folded or sender_id or sender

    def _convtxt_entries(self, message: Any) -> list[dict[str, Any]]:
        """Every channel + group the real stores know, deduped
        by (platform, id), channels winning kind disputes."""
        entries: dict[tuple[str, str], dict[str, Any]] = {}

        def _plat(raw: Any) -> str:
            plat = str(raw or "").strip().lower()
            if plat.startswith("telegram"):
                return "telegram"
            return plat if plat in ("whatsapp", "discord") else ""

        def _note(platform: Any, chat_id: Any, name: Any,
                  kind: str, stored: int = 0) -> None:
            plat = _plat(platform)
            cid = str(chat_id or "").strip()
            if not plat or not cid or kind not in (
                    "channel", "group"):
                return
            slot = entries.setdefault(
                (plat, cid),
                {"platform": plat, "chat_id": cid, "name": "",
                 "kind": kind, "stored": 0})
            if kind == "channel":
                slot["kind"] = "channel"
            title = str(name or "").strip()
            if title and not slot["name"]:
                slot["name"] = title
            slot["stored"] = max(slot["stored"], int(stored or 0))

        # 1. The vault channel journal — channels with texts.
        try:
            vault = self._pairing_personal()["personal"].vault
            for slot in vault.channel_index() or []:
                stored = sum(int(slot.get(k) or 0) for k in
                             ("text", "media", "missed", "own"))
                _note(slot.get("platform"),
                      slot.get("channel_id"),
                      slot.get("channel_name"), "channel",
                      stored)
        except Exception as exc:  # noqa: BLE001 - one source
            record_failure("runtime_chatops.convtxt_vault", exc)

        # 2. The group surface registry — groups served +
        # channel notes (the Discord guild-channel store).
        surface_fn = getattr(self, "_group_surface", None)
        if callable(surface_fn):
            try:
                surface = surface_fn()
                channel_keys = set()
                chan_fn = getattr(surface, "channel_keys", None)
                if callable(chan_fn):
                    channel_keys = {str(k) for k in
                                    chan_fn() or []}
                keys_fn = getattr(surface, "known_group_keys",
                                  None)
                keys = (list(keys_fn() or [])
                        if callable(keys_fn)
                        else sorted(channel_keys))
                data = getattr(getattr(surface, "store", None),
                               "data", None)
                for key in keys:
                    plat, _, cid = str(key).partition(":")
                    if not cid:
                        continue
                    entry = (data.get(key)
                             if isinstance(data, dict) else None)
                    title = ""
                    if isinstance(entry, dict):
                        title = str(entry.get("title") or "")
                        if not title:
                            settings = entry.get("settings")
                            if isinstance(settings, dict):
                                title = str(
                                    settings.get("title")
                                    or settings.get("name")
                                    or "")
                    is_chan = str(key) in channel_keys
                    if not is_chan:
                        probe = getattr(surface, "is_channel",
                                        None)
                        if callable(probe):
                            is_chan = bool(probe(key))
                    if is_chan and not title:
                        title_fn = getattr(
                            surface, "channel_title", None)
                        if callable(title_fn):
                            title = str(title_fn(key) or "")
                    _note(plat, cid, title,
                          "channel" if is_chan else "group")
            except Exception as exc:  # noqa: BLE001 - one source
                record_failure(
                    "runtime_chatops.convtxt_registry", exc)

        # 3. Adapter listings — WhatsApp's bridge chats/groups
        # today; any adapter exposing the same verbs joins.
        for adapter in self._chatops_adapters():
            plat = _plat(getattr(adapter, "name", ""))
            if not plat:
                continue
            chats_fn = getattr(adapter, "chats", None)
            if callable(chats_fn):
                try:
                    for row in chats_fn(limit=500) or []:
                        if not isinstance(row, dict):
                            continue
                        kind = str(row.get("kind") or "")
                        if kind not in ("channel", "group"):
                            continue
                        _note(plat, row.get("id"),
                              row.get("title"), kind)
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_chatops.convtxt_chats", exc)
            groups_fn = getattr(adapter, "groups", None)
            if callable(groups_fn):
                try:
                    for row in groups_fn(limit=500) or []:
                        if not isinstance(row, dict):
                            continue
                        _note(plat, row.get("id"),
                              row.get("subject")
                              or row.get("title"), "group")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_chatops.convtxt_groups", exc)

        # 4. The title index — every titled chat from live
        # traffic; kind from the id shape (Discord ids are
        # ambiguous alone, so they only fill names above).
        try:
            from ...partner.chat_targets import chat_title_index
            for key, title in chat_title_index(
                    getattr(self.context, "db", None)):
                plat, _, cid = str(key).partition(":")
                plat = _plat(plat)
                if not plat or not cid:
                    continue
                if (plat, cid) in entries:
                    _note(plat, cid, title,
                          entries[(plat, cid)]["kind"])
                elif plat == "whatsapp":
                    if cid.endswith("@newsletter"):
                        _note(plat, cid, title, "channel")
                    elif cid.endswith("@g.us"):
                        _note(plat, cid, title, "group")
                elif plat == "telegram" and cid.startswith("-"):
                    _note(plat, cid, title, "group")
        except Exception as exc:  # noqa: BLE001 - one source
            record_failure("runtime_chatops.convtxt_titles", exc)

        # 5. The chat the command was typed in, when it is
        # itself a group/channel no store has noted yet.
        chat = getattr(message, "chat", None)
        if chat is not None:
            kind = str(getattr(chat, "kind", "") or "")
            if kind in ("channel", "group"):
                _note(getattr(chat, "platform", ""),
                      getattr(chat, "chat_id", ""),
                      getattr(chat, "title", ""), kind)

        order = {"telegram": 0, "whatsapp": 1, "discord": 2}
        return sorted(
            entries.values(),
            key=lambda e: (order.get(e["platform"], 9),
                           0 if e["kind"] == "channel" else 1,
                           (e["name"] or e["chat_id"]).lower()))

    def _convtxt_pickers(self) -> dict[str, dict[str, Any]]:
        pickers = getattr(self, "_convtxt_picker_state", None)
        if not isinstance(pickers, dict):
            pickers = self._convtxt_picker_state = {}
        return pickers

    def _convtxt_arm_numbers(self, message: Any,
                             commands: list[str]) -> None:
        """Arm the bare-number reply for this picker in the
        shared button-pick operation store (uncapped register:
        every rendered number must resolve)."""
        chat_key = str(getattr(getattr(message, "chat", None),
                               "key", "") or "")
        if not chat_key or not commands:
            return
        try:
            store_fn = getattr(self, "_button_pick_store", None)
            if callable(store_fn):
                store = store_fn()
            else:
                store = getattr(self, "_button_pick_store_obj",
                                None)
                if store is None:
                    from .button_picks import ButtonPickStore
                    store = ButtonPickStore()
                    self._button_pick_store_obj = store
            owner = self._convtxt_owner_key(message)
            register_op = getattr(store, "register_operation",
                                  None)
            if callable(register_op):
                register_op(chat_key, commands,
                            owner_key=owner,
                            kind="convtxt-picker")
            else:
                store.register(chat_key, commands,
                               owner_key=owner)
        except Exception as exc:  # noqa: BLE001 - buttons remain
            record_failure("runtime_chatops.convtxt_arm", exc)

    def _convtxt_render(self, token, state, message, page=1):
        from ...social.chat.tgbot_buttons import actionable
        entries = state["entries"]
        total_all = state.get("total_all", len(entries))
        pages = max(1, (len(entries) + self._CONVTXT_PAGE_SIZE - 1)
                    // self._CONVTXT_PAGE_SIZE)
        page = min(max(1, page), pages)
        state["page"] = page
        lo = (page - 1) * self._CONVTXT_PAGE_SIZE
        shown = entries[lo:lo + self._CONVTXT_PAGE_SIZE]
        plat_name = {"telegram": "Telegram",
                     "whatsapp": "WhatsApp",
                     "discord": "Discord"}
        counts = {}
        for e in entries:
            k = f"{plat_name[e['platform']]} {e['kind']}s"
            counts[k] = counts.get(k, 0) + 1
        count_line = " · ".join(f"{v} {k}" for k, v in
                                 sorted(counts.items()))
        search = state.get("search") or ""
        head = (f"📄 {len(entries)} of {total_all} channel(s) + "
                f"group(s)" if search else
                f"📄 {len(entries)} channel(s) + group(s)")
        lines = [f"{head} — page {page}/{pages}, showing "
                 f"{lo + 1}–{lo + len(shown)} of {len(entries)}"
                 + (f" matching “{search}”" if search else "")
                 + f" ({count_line}). Pick one and its texts "
                 "land here as a file with the coverage "
                 "summary. Reply with a number, or pick:"]
        buttons = []
        for i, entry in enumerate(shown, lo + 1):
            name = entry["name"] or entry["chat_id"]
            stored = (f" · {entry['stored']} stored"
                      if entry["kind"] == "channel"
                      and entry["stored"] else "")
            done = " ✓ pulled" if i in state.get("consumed", set()) else ""
            lines.append(
                f"{i}. [{plat_name[entry['platform']]} "
                f"{entry['kind']}] {name}{stored}{done}")
            label = f"{i}. {name}"
            if len(label) > 48:
                label = label[:47].rstrip() + "…"
            buttons.append([(label, f"convtxt pick {token} {i}")])
        nav = []
        if page > 1:
            nav.append(("◀ Prev", f"convtxt page {token} {page - 1}"))
        if page < pages:
            nav.append(("Next ▶", f"convtxt page {token} {page + 1}"))
        if nav:
            buttons.append(nav)
        lines.append(
            "Groups read live; channels pull the stored "
            "archive. Numbers are stable on this list; each "
            "pick pulls once. The list stays live for 10 "
            "minutes — /convtxt page <n>, /convtxt search "
            "<words>, or run /convtxt again for a fresh one.")
        self._convtxt_arm_numbers(message, [
            f"convtxt pick {token} {i}"
            for i in range(1, len(entries) + 1)])
        return actionable("\n".join(lines), buttons)

    def _chatops_convtxt_picker(self, opts_tail: str,
                                message: Any,
                                search: str = "") -> Any:
        """Plain /convtxt · /convtexts — the picker card.
        ``search`` filters the snapshot by name/platform/kind
        words; counts in the header are the real filtered and
        total counts."""
        import secrets

        all_entries = self._convtxt_entries(message)
        entries = all_entries
        if search:
            words = search.lower().split()
            entries = [e for e in all_entries if all(
                w in f"{e['name']} {e['platform']} {e['kind']} "
                     f"{e['chat_id']}".lower() for w in words)]
            if not entries:
                return (f"no channels or groups match “{search}” "
                        f"— {len(all_entries)} in the stores. "
                        "Try /convtxt search <other words> or "
                        "plain /convtxt for the whole list.")
        if not entries:
            return ("no channels or groups in any store yet — "
                    "the vault channel journal, the group "
                    "registry, the WhatsApp chat list and the "
                    "chat-title index all came back empty. "
                    "Name one directly (/convtxt <group>, "
                    "/channeltexts <channel>) or let traffic "
                    "from a group/channel land first, then "
                    "plain /convtxt lists it here.")
        now = time.time()
        pickers = self._convtxt_pickers()
        chat_key = str(getattr(getattr(message, "chat", None),
                               "key", "") or "")
        owner = self._convtxt_owner_key(message)
        # The newest picker in this (chat, owner) slot owns the
        # numbers; older tokens answer stale, never wrong.
        for old in [t for t, p in pickers.items()
                    if (p["chat_key"] == chat_key
                        and p["owner_key"] == owner)
                    or now - p["ts"] > self._CONVTXT_PICKER_TTL_S]:
            pickers.pop(old, None)
        token = secrets.token_hex(4)
        state = {
            "entries": entries, "opts_tail": opts_tail,
            "chat_key": chat_key, "owner_key": owner,
            "ts": now, "consumed": set(), "page": 1,
            "search": search, "total_all": len(all_entries)}
        pickers[token] = state
        return self._convtxt_render(token, state, message, 1)

    def _chatops_convtxt_page(self, token: str, page: int,
                              message: Any) -> Any:
        """Turn the picker page; mapping/numbers unchanged."""
        pickers = self._convtxt_pickers()
        state = pickers.get(token) if token else None
        if state is None:
            chat_key = str(getattr(
                getattr(message, "chat", None), "key", "") or "")
            owner = self._convtxt_owner_key(message)
            for tok, cand in pickers.items():
                if (cand["chat_key"] == chat_key
                        and cand["owner_key"] == owner):
                    token, state = tok, cand
                    break
        stale = ("that /convtxt list has expired or been "
                 "replaced — run /convtxt again and pick from "
                 "the fresh list.")
        if state is None:
            return stale
        chat_key = str(getattr(getattr(message, "chat", None),
                               "key", "") or "")
        if time.time() - state["ts"] > self._CONVTXT_PICKER_TTL_S:
            pickers.pop(token, None)
            return stale
        if (state["chat_key"] != chat_key
                or state["owner_key"]
                != self._convtxt_owner_key(message)):
            return stale
        return self._convtxt_render(token, state, message, page)

    def _chatops_convtxt_pick(self, token: str, number: int,
                              message: Any) -> str:
        """One picker selection — button callback, bare number
        (via the armed command) and typed /convtxt <n> all land
        here; the export itself is the existing paths."""
        pickers = self._convtxt_pickers()
        now = time.time()
        state = pickers.get(token) if token else None
        if state is None and not token:
            # Typed number: the live picker for this slot.
            chat_key = str(getattr(
                getattr(message, "chat", None), "key", "") or "")
            owner = self._convtxt_owner_key(message)
            for tok, cand in pickers.items():
                if (cand["chat_key"] == chat_key
                        and cand["owner_key"] == owner):
                    token, state = tok, cand
                    break
        stale = ("that /convtxt list has expired or been "
                 "replaced — run /convtxt again and pick from "
                 "the fresh list.")
        if state is None:
            return stale
        chat_key = str(getattr(getattr(message, "chat", None),
                               "key", "") or "")
        if now - state["ts"] > self._CONVTXT_PICKER_TTL_S:
            pickers.pop(token, None)
            return stale
        if (state["chat_key"] != chat_key
                or state["owner_key"]
                != self._convtxt_owner_key(message)):
            # Wrong tenant/chat cannot spend (or kill) the
            # owner's picker.
            return stale
        entries = state["entries"]
        if not 1 <= number <= len(entries):
            return (f"pick a number 1–{len(entries)} — "
                    f"“{number}” is out of range. The list is "
                    "still live.")
        consumed = state.setdefault("consumed", set())
        if number in consumed:
            entry0 = entries[number - 1]
            return (f"already pulled {entry0['name'] or entry0['chat_id']} "
                    "from this list — each pick pulls exactly "
                    "once. Pick another number, or run /convtxt "
                    "again for a fresh list to pull it again.")
        consumed.add(number)
        entry = entries[number - 1]
        opts_tail = str(state["opts_tail"] or "").strip()
        tail = f"{entry['platform']}:{entry['chat_id']}"
        if opts_tail:
            tail = f"{tail} {opts_tail}"
        if entry["kind"] == "channel":
            summary = self._chatops_channeltexts(tail, message)
        else:
            summary = self._chatops_convtexts(tail, message)
        # Re-arm the numbers: the bare-number store is
        # single-use, the picker is not — several pulls can
        # ride one list until it expires.
        self._convtxt_arm_numbers(message, [
            f"convtxt pick {token} {i}"
            for i in range(1, len(entries) + 1)])
        return summary

    def _chatops_convtexts(self, tail: str,
                           message: Any) -> Any:
        """/convtexts — the conversation version of
        /channeltexts: pull one DM's or group's messages as
        a FILE.  The read is LIVE (conversations have no
        stored archive — nothing is kept for them, nothing
        is written back): Telegram DMs + groups via the
        userbot history, Discord DMs + channels via
        channel.history, WhatsApp where the ledger already
        holds the messages.  The export reuses the channel
        version's render/bundle path (same formats, same
        media ZIP shape, same download honesty), with the
        header in conversation words.  A conversation that
        cannot be read says so plainly with the reason —
        never silence, never a faked row.  A resolved
        channel is redirected to /channeltexts.  Owner-only
        by the control gate; read-only — a standing stop
        does not block reading his own messages.  /convtxt is
        the alias kind; plain (no conversation named, options
        allowed) opens the channel+group picker instead of
        exporting this chat — ``this``/``here`` still exports
        the chat it was typed in, and a picker selection
        (``pick <token> <n>``, or a bare typed number) lands
        back here / in _chatops_channeltexts by kind."""
        import shutil
        import tempfile
        import zipfile
        from pathlib import Path

        from ...partner.chat_targets import chat_title_index
        from ...social.chat import channeltexts as _ct
        from ...social.chat import convtexts as _cv
        from ...social.chat.base import ChatKind, ChatRef

        usage = ("usage: /convtexts [conversation] [--days N] "
                 "[--since DATE] [--until DATE] [--limit N] "
                 "[--format txt|md|csv] [--pull [N]] — plain "
                 "lists every channel + group to pick from; "
                 "or the conversation by name, phone, @name/id "
                 "(this = this chat); prefix wa: or tg: to "
                 "pick a platform when a name lives on both. "
                 "/convtxt is the same command.")
        # Picker selection first: the button callback grammar
        # and the typed-number form are not conversation names.
        words = str(tail or "").split()
        if len(words) == 3 and words[0].lower() == "pick" \
                and words[2].isdigit():
            return self._chatops_convtxt_pick(
                words[1], int(words[2]), message)
        if len(words) == 3 and words[0].lower() == "page" \
                and words[2].isdigit():
            return self._chatops_convtxt_page(
                words[1], int(words[2]), message)
        if len(words) == 2 and words[0].lower() == "page" \
                and words[1].isdigit():
            return self._chatops_convtxt_page(
                "", int(words[1]), message)
        if words and words[0].lower() == "search" and len(words) > 1:
            # options (--format etc.) ride the pick as before
            rest = str(tail or "").split(None, 1)[1]
            query, opts, error = _ct.parse_tail(rest)
            if error:
                return f"{error} {usage}"
            opts_tail = f"--format {opts['format']}"
            if opts.get("days"):
                opts_tail += f" --days {opts['days']}"
            if opts.get("limit"):
                opts_tail += f" --limit {opts['limit']}"
            if opts.get("pull"):
                opts_tail += f" --pull {opts['pull']}"
            return self._chatops_convtxt_picker(
                opts_tail, message, search=query)
        if len(words) == 1 and words[0].isdigit():
            # Only while a picker is live in this slot — a bare
            # numeric id with no list open is a conversation
            # target, exactly as before.
            chat_key = str(getattr(
                getattr(message, "chat", None), "key", "") or "")
            owner = self._convtxt_owner_key(message)
            if any(p["chat_key"] == chat_key
                   and p["owner_key"] == owner
                   and time.time() - p["ts"]
                   <= self._CONVTXT_PICKER_TTL_S
                   for p in self._convtxt_pickers().values()):
                return self._chatops_convtxt_pick(
                    "", int(words[0]), message)
        query, opts, error = _ct.parse_tail(tail)
        if error:
            return f"{error} {usage}"
        if not query:
            # Plain: the picker.  Options typed with no
            # conversation ride the selection.
            return self._chatops_convtxt_picker(
                str(tail or "").strip(), message)
        svc = self._pairing_personal()
        personal = svc["personal"]
        vault = personal.vault

        # Platform scoping: an alias prefix (tg:/wa:/dc:)
        # scopes the name/number match to that platform.  A
        # canonical full key (telegram:777…) is passed through
        # untouched — the resolver reads it verbatim, and
        # stripping it would strand a bare id on the wrong
        # platform's rules.
        want_platform = ""
        lowered = query.lower()
        for prefix, plat in (("wa:", "whatsapp"),
                             ("tg:", "telegram"),
                             ("dc:", "discord")):
            if lowered.startswith(prefix):
                want_platform = plat
                query = query[len(prefix):].strip()
                break

        ref, adapter, err = self._chatops_target(
            message, query, platform_scope=want_platform)
        unproven_err = ""
        if err:
            # @username / t.me/ — no title-index entry names a
            # chat by its handle.  The adapter's own entity
            # resolution is the decider, and the read itself
            # proves it: try the history read against the
            # handle; rows back mean the target is real, an
            # empty read means the handle never resolved and
            # the resolver's line stands.
            handle = ""
            q = query.strip()
            if q.startswith("@"):
                handle = q[1:].strip()
            elif "t.me/" in q:
                handle = q.split("t.me/")[-1].strip("/") \
                    .split("/")[0].split("?")[0].strip()
            if handle:
                tg = self._adapter_for("telegram")
                if tg is not None:
                    ref = ChatRef(
                        platform="telegram",
                        chat_id="@" + handle,
                        kind=ChatKind.DM, title=handle)
                    adapter = tg
                    unproven_err = err
                    err = ""
        if err:
            return err
        platform = str(getattr(ref, "platform", "") or "")
        plat_name = {"whatsapp": "WhatsApp",
                     "telegram": "Telegram",
                     "discord": "Discord"}.get(platform, platform)
        if adapter is None:
            return (f"no {plat_name} surface is connected — "
                    f"pair one first, then the pull can read it.")
        if want_platform and platform != want_platform:
            return (f"“{query}” resolved on {plat_name}, not "
                    f"{want_platform} — drop the prefix, or use "
                    f"the name as it stands there.")
        conv_id = str(getattr(ref, "chat_id", "") or "")
        kind = str(getattr(ref, "kind", "") or "")
        conv_name = str(getattr(ref, "title", "") or "")
        settled = bool(conv_name)
        if not settled:
            # the full-key path resolves without a title — the
            # title index knows the chat's name from live
            # traffic.
            try:
                for key, title in chat_title_index(
                        getattr(self.context, "db", None)):
                    if key == f"{platform}:{conv_id}" and title:
                        conv_name = str(title)
                        settled = True
                        break
            except Exception:  # noqa: BLE001 - a hint
                pass
        conv_name = conv_name or conv_id

        # A channel is not a conversation: its texts live in
        # /channeltexts.  WhatsApp says so by JID; a Telegram
        # -100… id is a supergroup OR a channel, and the two
        # read alike — the vault's channel index is the
        # decider: a -100… id it knows is a channel, one it
        # doesn't is exported as a conversation.
        is_channel = kind == ChatKind.CHANNEL
        if not is_channel and platform == "telegram" \
                and conv_id.startswith("-100"):
            try:
                is_channel = any(
                    str(slot.get("platform") or "") == "telegram"
                    and str(slot.get("channel_id") or "") == conv_id
                    for slot in vault.channel_index() or [])
            except Exception:  # noqa: BLE001 - a hint
                is_channel = False
        if is_channel:
            return (f"“{conv_name}” is a channel — its texts "
                    f"live in /channeltexts, not here. Run "
                    f"/channeltexts {conv_name}.")

        # The live read.  --pull is the read depth here
        # (conversations have no archive to backfill into):
        # default 100, max 500, both sides of the chat.
        # parse_tail defaults --pull to 0 (no pull, the
        # channel meaning) — here 0 means the default depth.
        depth = int(opts["pull"]) or _cv.DEFAULT_PULL
        history = getattr(adapter, "history", None)
        if not callable(history):
            return (f"“{conv_name}” lives on {plat_name}, but "
                    f"that surface has no history read — "
                    f"nothing to pull from.")
        try:
            msgs = history(ref, depth,
                           include_own=True, include_bots=True) \
                or []
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_chatops.convtexts_read", exc)
            return (f"reading “{conv_name}” on {plat_name} "
                    f"failed: {exc}")
        if not msgs:
            if unproven_err:
                return unproven_err
            return (f"nothing to export from “{conv_name}” on "
                    f"{plat_name} — the history read came back "
                    f"empty; the chat may be empty, or this "
                    f"surface can't read its history.")

        # Rows + the Telegram media download.  The downloaded
        # bytes live in a scratch dir until the ZIP below has
        # copied them in — unlike /channeltexts, nothing is
        # saved into the vault, so the dir must outlive the
        # pull loop.
        rows: list[dict[str, Any]] = []
        tmpdir = None
        dl_ok = 0
        dl_fail = 0
        try:
            download = getattr(adapter, "download_message_media",
                               None)
            for msg in msgs:
                row = _cv.history_row_to_row(
                    msg, platform=platform, conv_id=conv_id,
                    conv_name=conv_name)
                media = getattr(msg, "media", None) or []
                mkind = str(getattr(media[0], "kind", "")
                            or "") if media else ""
                if mkind and mkind != "text" \
                        and callable(download):
                    if tmpdir is None:
                        tmpdir = tempfile.mkdtemp(
                            prefix="convtexts-pull-")
                    try:
                        media_path = str(download(
                            ref,
                            str(getattr(msg, "message_id", "")
                                or ""),
                            tmpdir) or "")
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "runtime_chatops.convtexts_dl", exc)
                        media_path = ""
                    if media_path:
                        dl_ok += 1
                        row["path"] = media_path
                    else:
                        dl_fail += 1
                rows.append(row)

            # A DM read names its counterpart in its own rows —
            # the display name when neither the resolution nor
            # the title index knew the chat.  (Groups keep the
            # index/id name: a member's name is not the group's.)
            if kind == ChatKind.DM and not settled:
                for row in rows:
                    if _ct.row_class(row) != "own" \
                            and str(row.get("poster_name") or ""):
                        conv_name = str(row["poster_name"])
                        break

            read_cov = _ct.coverage(rows)
            shown = _ct.filter_rows(rows, opts)
            if not shown:
                return (f"“{conv_name}”: nothing in that window "
                        f"— the read holds "
                        f"{_ct.coverage_line(read_cov, subject='conversation')}. "
                        f"Widen the window and the messages are "
                        f"here.")
            bundle, missing = _ct.plan_bundle(shown)
            bundle_names = {i: name for i, _p, name in bundle}
            body = _ct.render_export(
                shown, channel_name=conv_name, platform=platform,
                channel_id=conv_id, fmt=str(opts["format"]),
                stored=read_cov, opts=opts,
                exported_ts=float(time.time()),
                bundle_names=bundle_names,
                subject="conversation")
            filename = (f"{_ct.slugify(conv_name)}-texts."
                        f"{opts['format']}")
            ws = Path(str(getattr(
                getattr(getattr(self, "context", None), "settings",
                        None), "workspace_dir", ".") or "."))
            out_dir = ws / "data" / "exports"
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                path = out_dir / filename
                path.write_text(body, encoding="utf-8")
            except OSError as exc:
                record_failure("runtime_chatops.convtexts_write",
                               exc)
                return (f"the export for “{conv_name}” was "
                        f"built but writing the file failed: {exc}")
            # The bundle: the texts file plus every media file
            # that still exists, in one ZIP.  No images → the
            # plain file goes out exactly as before.  A ZIP
            # that cannot be built falls back to the plain
            # texts file, re-rendered without bundle names so
            # no note promises a bundle that never left.
            zip_failed = ""
            if bundle:
                zip_name = f"{_ct.slugify(conv_name)}-texts.zip"
                zip_path = out_dir / zip_name
                try:
                    with zipfile.ZipFile(zip_path, "w",
                                         zipfile.ZIP_DEFLATED) as zf:
                        zf.write(path, arcname=filename)
                        for _i, src, arcname in bundle:
                            zf.write(src, arcname=arcname)
                except OSError as exc:
                    record_failure("runtime_chatops.convtexts_zip",
                                   exc)
                    zip_failed = str(exc)
                    bundle = []
                    bundle_names = {}
                    body = _ct.render_export(
                        shown, channel_name=conv_name,
                        platform=platform, channel_id=conv_id,
                        fmt=str(opts["format"]), stored=read_cov,
                        opts=opts,
                        exported_ts=float(time.time()),
                        subject="conversation")
                    path.write_text(body, encoding="utf-8")
                else:
                    path = zip_path
                    filename = zip_name
            windowed = _ct.filter_rows(
                rows, {**opts, "limit": 0})
            summary = (f"📄 “{conv_name}” ({plat_name}) — "
                       f"{len(shown)} message(s) in {filename}. "
                       f"Read coverage: "
                       f"{_ct.coverage_line(read_cov, subject='conversation')}.")
            if bundle:
                summary += (f" {len(bundle)} image(s) bundled "
                            f"in the zip.")
            if missing:
                summary += (f" {missing} media message(s) have "
                            f"no saved file.")
            if zip_failed:
                summary += (f" The image bundle could not be "
                            f"built ({zip_failed}); the texts "
                            f"file went out on its own.")
            if len(shown) < len(windowed):
                summary += (f" Showing the latest {len(shown)} "
                            f"of {len(windowed)} in the window — "
                            f"raise --limit or narrow the window "
                            f"for the rest.")
            if dl_ok or dl_fail:
                summary += (f" {dl_ok} image(s) downloaded, "
                            f"{dl_fail} could not be downloaded.")
            gateway = getattr(self, "gateway", None)
            send_file = getattr(gateway, "send_file", None)
            if gateway is None or send_file is None:
                return (f"{summary} The file is built at {path}, "
                        f"but this surface can't carry files back.")
            result = send_file(
                str(getattr(message.chat, "platform", "") or ""),
                message.chat, str(path), caption=summary,
                name=filename)
            if not getattr(result, "ok", False):
                return (f"{summary} Sending the file failed: "
                        f"{getattr(result, 'error', '') or 'send refused'} "
                        f"(it is kept at {path}.)")
            try:
                personal.note_conversation_texts_exported(
                    platform,
                    account_id=str(rows[0].get("account") or ""),
                    conversation_id=conv_id,
                    conversation_name=conv_name,
                    count=len(shown),
                    fmt=str(opts["format"]), filename=filename)
            except Exception as exc:  # noqa: BLE001 - a record,
                record_failure(  # never a gate on the delivery
                    "runtime_chatops.convtexts_journal", exc)
            return summary
        finally:
            if tmpdir is not None:
                shutil.rmtree(tmpdir, ignore_errors=True)

    # ── join + create + leave (parity G2) ────────────────────

    def _chatops_joinlink(self, tail: str, message: Any) -> str:
        """/joinlink — join a WhatsApp group through its invite
        link AS the owner (parity G2, census bundle #4: Devon
        could issue and revoke invite links but never accept
        one — no join verb existed on either bridge engine).
        The bridge resolves the link BEFORE any join attempt,
        so a dead link fails as itself — revoked and malformed
        are different lines — and the landed state is read back
        from membership, never assumed from the accept: joined,
        already_member (no act taken, nothing journaled), and
        approval_pending (the request is filed; the owner is
        NOT a member yet) are three different answers.
        Owner-only; the paired-account + owner-stop gate is the
        /poststatus family gate; a landed join or filed request
        journals in the personal vault."""
        if not tail:
            return ("usage: /joinlink link or code — the "
                    "chat.whatsapp.com link to the group, or "
                    "just its code.")
        svc, rec, error = self._chatops_gated_account(
            "whatsapp", "joinlink")
        if error:
            return error
        adapter = self._adapter_for("whatsapp")
        if adapter is None:
            return "no live whatsapp surface here."
        fn = getattr(adapter, "group_join_link", None)
        if not callable(fn):
            return ("this WhatsApp surface has no group-join "
                    "verb wired.")
        verdict = self._chatops_call(fn, tail)
        if not (isinstance(verdict, dict) and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        state = str(verdict.get("state") or "")
        subject = str(verdict.get("subject") or "")
        jid = str(verdict.get("chat") or "")
        name = f"“{subject}”" if subject else "the group"
        if state == "already_member":
            return (f"you're already a member of {name} — "
                    f"nothing to join.")
        personal = svc["personal"]
        if state == "approval_pending":
            personal.note_message_acted(
                "whatsapp", kind="group_join_requested",
                account_id=rec.id, chat_id=jid,
                note="join requested as the owner via /joinlink")
            return (f"{name} files joins for admin approval — "
                    f"your request is in. You're not a member "
                    f"yet; an admin there has to approve it.")
        personal.note_message_acted(
            "whatsapp", kind="group_joined",
            account_id=rec.id, chat_id=jid,
            note="joined as the owner via /joinlink")
        return f"joined {name}."

    def _chatops_newchat(self, kind: str, tail: str,
                         message: Any) -> str:
        """/newgroup · /newchannel — create a Telegram group or
        channel AS the owner (parity G2, census bundle #3: the
        userbot could join chats but never create one — no
        CreateChatRequest / CreateChannelRequest existed
        anywhere in the repo).  The verbs live on the personal
        Telegram surface only: the account that creates is the
        paired userbot, so on any other surface the answer
        names where the command lives rather than creating
        from the wrong hat.  Telegram's refusals (at the
        channel cap, CHANNELS_TOO_MUCH) come back in its own
        words via the adapter verdict.  Owner-only behind the
        family gate; a landed creation journals chat_created."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform != "telegram":
            return (f"/{kind} lives on your personal Telegram "
                    f"— run it from there (it creates as your "
                    f"userbot account).")
        if not tail:
            return f"usage: /{kind} title — the new chat's name."
        svc, rec, error = self._chatops_gated_account(
            "telegram", kind)
        if error:
            return error
        adapter = self._adapter_for("telegram")
        fn = getattr(
            adapter,
            "create_chat" if kind == "newgroup"
            else "create_channel", None)
        if not callable(fn):
            return ("this Telegram surface has no chat-create "
                    "verb wired — /newgroup and /newchannel "
                    "live on your personal (userbot) surface.")
        verdict = self._chatops_call(fn, tail)
        if not (isinstance(verdict, dict) and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        new_id = str(verdict.get("chat_id") or "")
        svc["personal"].note_message_acted(
            "telegram", kind="chat_created",
            account_id=rec.id, chat_id=new_id,
            note=f"created as the owner via /{kind}")
        what = "group" if kind == "newgroup" else "channel"
        return f"created your Telegram {what} “{tail}”."

    def _chatops_leave(self, tail: str, message: Any) -> str:
        """/leave — leave a group or channel AS the owner
        (parity G2: census bundle #3's leave half, plus the
        WhatsApp ride): the target follows the chatops grammar
        (the chat it was sent in, or another named the way
        chats are named).  WhatsApp rides the bridge's
        group_leave; Telegram rides the userbot's leave_chat,
        with the bot adapter's admin_leave as the bot-hat ride
        when the surface at hand is the bot.  A DM is not
        leavable on either platform and answers as exactly
        that — never a fake leave.  Owner-only behind the
        family gate; a landed leave journals chat_left."""
        ref, adapter, error = self._chatops_target(message, tail)
        if error:
            return error
        platform = str(getattr(ref, "platform", "") or "")
        chat_kind = str(getattr(ref, "kind", "") or "")
        name = str(getattr(ref, "title", "")
                   or getattr(ref, "chat_id", "") or "that chat")
        if platform not in ("whatsapp", "telegram"):
            return (f"/leave has no ride on {platform} — it "
                    f"leaves WhatsApp and Telegram chats.")
        if chat_kind == "dm":
            return (f"{name} is a DM — a one-to-one chat "
                    f"isn't leavable. /leave applies to groups "
                    f"and channels.")
        svc, rec, error = self._chatops_gated_account(
            platform, "leave")
        if error:
            return error
        if adapter is None:
            return f"no live {platform} surface here."
        if platform == "whatsapp":
            if chat_kind != "group":
                return (f"{name} isn't a WhatsApp group — "
                        f"/leave on WhatsApp leaves groups.")
            fn = getattr(adapter, "group_leave", None)
            if not callable(fn):
                return ("this WhatsApp surface has no "
                        "group-leave verb wired.")
            verdict = self._chatops_call(fn, ref)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
        else:
            fn = getattr(adapter, "leave_chat", None)
            if not callable(fn):
                fn = getattr(adapter, "admin_leave", None)
            if not callable(fn):
                return ("this Telegram surface has no leave "
                        "verb wired.")
            verdict = self._chatops_call(fn, ref)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
        svc["personal"].note_message_acted(
            platform, kind="chat_left",
            account_id=rec.id,
            chat_id=str(getattr(ref, "chat_id", "") or ""),
            note="left as the owner via /leave")
        return f"left {name}."

    # ── privacy: block / unblock ─────────────────────────────

    def _chatops_block(self, kind: str, tail: str,
                       message: Any) -> str:
        action = "block" if kind == "block" else "unblock"
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        target = tail.strip()
        target_note = ""
        if not target:
            mid = self._chatops_reply_target(message)
            kind_here = str(getattr(chat, "kind", "") or "")
            if mid and kind_here == "dm":
                target = str(getattr(chat, "peer", "") or "")
                target_note = " (the person in this chat)"
            elif mid and platform == "telegram":
                sender = getattr(adapter, "message_sender",
                                 None)
                row = (self._chatops_call(sender, chat, mid)
                       if callable(sender) else None)
                if isinstance(row, dict) and row.get("ok"):
                    target = str(row.get("sender_id") or "")
            if not target:
                return (f"usage: /{kind} a number or @username "
                        f"— or reply to a message in a DM to "
                        f"{kind} that person.")
        if platform == "whatsapp":
            fn = getattr(adapter, "block_user", None)
            if not callable(fn):
                return ("this WhatsApp surface has no block "
                        "verb wired.")
            jid = target
            if "@" not in jid:
                digits = "".join(c for c in jid if c.isdigit())
                if not digits:
                    return (f"“{target}” isn't a number or JID "
                            f"I can block on WhatsApp.")
                jid = f"{digits}@s.whatsapp.net"
            verdict = self._chatops_call(fn, jid, action)
            done = (f"blocked {target}{target_note} on "
                    f"WhatsApp." if action == "block" else
                    f"unblocked {target}{target_note} on "
                    f"WhatsApp.")
            return self._chatops_verdict(verdict, done)
        if platform.startswith("telegram"):
            fn = getattr(adapter, "block_user", None)
            if not callable(fn):
                return self._chatops_bot_absence(kind)
            verdict = self._chatops_call(fn, target, action)
            done = (f"{'blocked' if action == 'block' else 'unblocked'} "
                    f"{target}{target_note} on Telegram.")
            return self._chatops_verdict(verdict, done)
        return (f"{platform} doesn't offer blocking on this "
                f"surface.")

    # ── banchecker ───────────────────────────────────────────

    def _chatops_banchecker(self, tail: str,
                            message: Any) -> str:
        number = tail.strip()
        if number:
            adapter = self._adapter_for("whatsapp")
            fn = getattr(adapter, "check_number", None)
            if not callable(fn):
                return ("no live WhatsApp surface to ask — "
                        "the number check rides the personal "
                        "WhatsApp bridge.")
            digits = "".join(c for c in number if c.isdigit())
            if not digits:
                return (f"“{number}” isn't a phone number I "
                        f"can check.")
            verdict = self._chatops_call(fn, digits)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            if verdict.get("exists"):
                head = (f"{number} is on WhatsApp "
                        f"({verdict.get('jid') or digits}).")
            else:
                head = f"{number} is not on WhatsApp."
            return (head + " That's the only signal WhatsApp "
                    "publishes for other numbers — it publishes "
                    "no ban state, so no honest checker can "
                    "call a number banned or clean.")
        # Own accounts: what the pairing registry + bridges
        # honestly hold — status, the recorded last error (a
        # temporary ban lands there when a bridge reports one),
        # and the standing stop.
        svc = self._pairing_personal()
        registry = svc["registry"]
        rows = list(registry.all())
        if not rows:
            return ("no paired accounts to check — /pair one "
                    "first. For a number: /banchecker number.")
        lines = ["Your accounts:"]
        for rec in rows:
            bits = [f"{rec.platform} · {rec.label or rec.id}",
                    f"status: {rec.status}"]
            if registry.owner_stopped(rec.platform):
                bits.append("under your standing stop")
            if rec.last_error:
                bits.append(f"last error: {rec.last_error}")
            lines.append(" — ".join(bits))
        lines.append(
            "A WhatsApp temporary ban shows up as a bridge "
            "connection error on the account (above); WhatsApp "
            "publishes no ban verdict beyond that.")
        return "\n".join(lines)

    # ── group info ───────────────────────────────────────────

    def _chatops_gcstatus(self, message: Any) -> str:
        from ...social.chat.chatops import compose_group_status

        chat = message.chat
        kind_here = str(getattr(chat, "kind", "") or "")
        if kind_here not in ("group", "channel"):
            return ("run /gcstatus inside the group — it "
                    "reports on the room it's in.")
        platform = str(getattr(chat, "platform", "") or "")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        title = str(getattr(chat, "title", "") or "")
        if platform == "whatsapp":
            info = self._chatops_call(adapter.group_info, chat)
            if not isinstance(info, dict):
                info = {}
            roster = self._chatops_call(
                adapter.group_participants, chat)
            roster = roster if isinstance(roster, list) else []
            count = int(info.get("size") or 0) or (
                len(roster) if roster else None)
            admins = [str(p.get("name") or p.get("jid") or "")
                      for p in roster
                      if str(p.get("role") or "") in (
                          "admin", "superadmin")]
            if not admins and info.get("admins"):
                admins = [str(j) for j in info["admins"]]
            extra: list[tuple[str, str]] = []
            if info.get("desc"):
                extra.append(("About", str(info["desc"])))
            extra.append(("Announce-only",
                          "yes" if info.get("announce") else "no"))
            extra.append(("Join approval",
                          "on" if info.get("join_approval_mode")
                          else "off"))
            if info.get("ephemeral_hours"):
                extra.append(("Disappearing messages",
                              f"{info['ephemeral_hours']}h"))
            return compose_group_status(
                title=title or str(info.get("subject") or ""),
                platform=platform, kind=kind_here,
                member_count=count, admins=admins, extra=extra,
                source="the WhatsApp bridge's group metadata "
                       "and member roster")
        if platform.startswith("telegram"):
            count = None
            counter = getattr(adapter, "admin_member_count",
                              None)
            if callable(counter):
                verdict = self._chatops_call(counter, chat)
                if isinstance(verdict, dict) \
                        and verdict.get("ok"):
                    count = verdict.get("count")
            extra = []
            source = "the member count this surface exposes"
            if platform == "telegram" and kind_here == "channel":
                stats_fn = getattr(
                    adapter, "channel_broadcast_stats", None)
                if callable(stats_fn):
                    stats = self._chatops_call(stats_fn, chat)
                    if isinstance(stats, dict) \
                            and stats.get("ok"):
                        if stats.get("followers") is not None:
                            count = stats["followers"]
                        if stats.get("views_per_post") is not None:
                            extra.append(
                                ("Avg views/post",
                                 str(stats["views_per_post"])))
                        if stats.get("reactions_pp") is not None:
                            extra.append(
                                ("Avg reactions/post",
                                 str(stats["reactions_pp"])))
                        source = ("Telegram's own broadcast "
                                  "statistics")
            return compose_group_status(
                title=title, platform=platform, kind=kind_here,
                member_count=(int(count)
                              if count is not None else None),
                admins=[], extra=extra, source=source)
        return (f"{platform} doesn't expose group data on "
                f"this surface.")

    # ── poll results ─────────────────────────────────────────

    def _chatops_pollres(self, message: Any) -> str:
        from ...social.chat.chatops import format_poll_results

        mid = self._chatops_reply_target(message)
        if not mid:
            return ("reply to the poll with /pollres — the "
                    "results live on that message.")
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform == "whatsapp":
            # Parity G3: the bridges tally the votes they
            # decrypt on polls they have seen (there is still
            # no server-side tally to fetch — bridge memory is
            # the count, and a poll outside it refuses in
            # words rather than inventing numbers).
            adapter = self._adapter_for(platform)
            fn = getattr(adapter, "poll_results", None)
            if not callable(fn):
                return ("this WhatsApp surface can't re-read "
                        "poll results.")
            verdict = self._chatops_call(fn, chat, mid)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            text = format_poll_results(verdict)
            unreadable = verdict.get("unreadable_votes")
            if unreadable:
                text += (f"\n({unreadable} vote"
                         f"{'s' if unreadable != 1 else ''} "
                         f"arrived that the bridge couldn't "
                         f"decrypt — not counted.)")
            return text
        if platform != "telegram":
            return ("the bot surface can't re-read a poll's "
                    "results — the Bot API has no such "
                    "endpoint. Your personal surface can: "
                    "reply to the poll there with /pollres.")
        adapter = self._adapter_for(platform)
        fn = getattr(adapter, "channel_poll_results", None)
        if not callable(fn):
            return ("this Telegram surface can't re-read poll "
                    "results.")
        verdict = self._chatops_call(fn, chat, mid)
        if not (isinstance(verdict, dict)
                and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        return format_poll_results(verdict)

    # ── own identity + poll sending (parity G3) ─────────────

    def _chatops_media_of(self, message: Any) -> tuple[str, str]:
        """(path, kind) of the media a command rides on or
        replies to — the /poststatus extraction, shared by the
        profile-photo setter."""
        for m in (getattr(message, "media", None) or []):
            p = str(getattr(m, "path", "") or "")
            if p:
                return p, str(getattr(m, "kind", "") or "")
        meta = getattr(message, "meta", None) or {}
        quoted = meta.get("replied_media_local") or {}
        if isinstance(quoted, dict) and quoted.get("path"):
            return (str(quoted["path"]),
                    str(quoted.get("kind") or ""))
        return "", ""

    def _chatops_identity_home(self, message: Any, kind: str
                               ) -> tuple[Any, Any, Any, str, str]:
        """The shared gate for the /myprofile + /privacy
        family: (svc, rec, adapter, platform, error) — the
        WhatsApp personal surface (G3) and the Telegram
        personal (userbot) surface (G5) are the two homes; a
        paired account must exist for the surface the command
        was run on, and a live adapter must be attached.
        Setters additionally honor the owner's standing stop
        (checked by the caller, since reads are not acts as
        him)."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform not in ("whatsapp", "telegram"):
            return None, None, None, "", (
                f"/{kind} shapes your personal WhatsApp or "
                f"Telegram identity — run it from your "
                f"WhatsApp or your personal Telegram.")
        label = ("WhatsApp" if platform == "whatsapp"
                 else "Telegram")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return None, None, None, "", (
                f"no paired {label} account — /pair one "
                f"first; /{kind} acts on the personal account.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return None, None, None, "", (
                f"no live {label} surface here to act from.")
        return svc, rec, adapter, platform, ""

    def _chatops_commerce_home(self, message: Any, kind: str
                               ) -> tuple[Any, Any, Any, str]:
        """The shared gate for the commerce family
        (/labels + /catalog, parity bundle #17):
        (svc, rec, adapter, error).  WhatsApp is the only
        home — labels and product catalogs are WhatsApp
        Business surfaces — and Telegram answers that
        truth in words rather than pretending an
        equivalent exists there.  Setters additionally
        honor the owner's standing stop (checked by the
        caller, since reads are not acts as him)."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "telegram":
            return None, None, None, (
                f"/{kind} is a WhatsApp Business surface "
                f"— Telegram has no labels or product "
                f"catalog for Devon to reach. Run it from "
                f"your WhatsApp.")
        if platform != "whatsapp":
            return None, None, None, (
                f"/{kind} lives on your personal WhatsApp "
                f"— run it from there.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return None, None, None, (
                f"no paired WhatsApp account — /pair one "
                f"first; /{kind} acts on the personal "
                f"account.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return None, None, None, (
                "no live WhatsApp surface here to act "
                "from.")
        return svc, rec, adapter, ""

    def _chatops_label_row(self, adapter: Any, token: str
                           ) -> tuple[Any, str]:
        """Resolve one /labels listing number to its
        definition row: (row, error) — the number is the
        handle the listing printed, resolved against a
        fresh read in the listing's own order."""
        from ...social.chat.chatops import visible_labels

        try:
            n = int(str(token or "").strip())
        except (TypeError, ValueError):
            return None, ("name the label by its number "
                          "from /labels.")
        verdict = self._chatops_call(adapter.get_labels)
        if not (isinstance(verdict, dict)
                and verdict.get("ok")):
            return None, self._chatops_verdict(verdict, "")
        rows = visible_labels(verdict)
        if n < 1 or n > len(rows):
            return None, (f"there is no label {n} — "
                          f"/labels lists {len(rows)}.")
        return rows[n - 1], ""

    def _chatops_product_row(self, adapter: Any, token: str
                             ) -> tuple[Any, str]:
        """Resolve one /catalog listing number to its
        product row: (row, error), the labels resolver's
        twin over the catalog's own order."""
        from ...social.chat.chatops import visible_products

        try:
            n = int(str(token or "").strip())
        except (TypeError, ValueError):
            return None, ("name the product by its number "
                          "from /catalog.")
        verdict = self._chatops_call(
            adapter.get_catalog, limit=50)
        if not (isinstance(verdict, dict)
                and verdict.get("ok")):
            return None, self._chatops_verdict(verdict, "")
        rows = visible_products(verdict)
        if n < 1 or n > len(rows):
            return None, (f"there is no product {n} — "
                          f"/catalog lists {len(rows)}.")
        return rows[n - 1], ""

    def _chatops_myprofile(self, tail: str, message: Any) -> str:
        """/myprofile — read and set the paired personal
        account's own identity: WhatsApp (parity G3, census
        bundle #5) and the Telegram userbot (parity G5, bundle
        #8) under ONE grammar — the name people see, the About
        text, the profile photo, and on Telegram the username
        (WhatsApp accounts have none; asked there, the command
        says exactly that).  Before G3/G5 Devon could only
        READ a push name off inbound messages; nothing on
        either account could change.  Setters are acts as the
        owner: the standing stop gates them and every landed
        change journals."""
        svc, rec, adapter, platform, error = \
            self._chatops_identity_home(message, "myprofile")
        if error:
            return error
        label = ("WhatsApp" if platform == "whatsapp"
                 else "Telegram")
        personal = svc["personal"]
        parts = tail.split(None, 1)
        head = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        if not head:
            verdict = self._chatops_call(adapter.get_profile)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            lines = [f"👤 Your {label} identity:"]
            lines.append(f"• name: {verdict.get('name') or '—'}")
            if "about" in verdict:
                lines.append(
                    f"• about: {verdict.get('about') or '(empty)'}")
            else:
                lines.append(
                    "• about: couldn't read it just now"
                    + (f" ({verdict.get('info_error')})"
                       if verdict.get("info_error") else ""))
            if "username" in verdict:
                handle = str(verdict.get("username") or "")
                lines.append("• username: "
                             + (f"@{handle}" if handle
                                else "none"))
            lines.append("• photo: "
                         + ("set" if verdict.get("has_photo")
                            else "none"))
            if platform == "telegram":
                lines.append(
                    "Change it: /myprofile name First Last · "
                    "/myprofile about some text · "
                    "/myprofile username newhandle · "
                    "/myprofile photo (reply to a picture)")
            else:
                lines.append(
                    "Change it: /myprofile name New Name · "
                    "/myprofile about some text · "
                    "/myprofile photo (reply to a picture)")
            return "\n".join(lines)
        if svc["registry"].owner_stopped(platform):
            return (f"{label} is under your standing stop — "
                    "it stays halted until you start it again; "
                    "nothing was changed.")
        if head == "name":
            if not rest:
                return ("usage: /myprofile name Your New Name")
            if platform == "telegram":
                # Telegram names are first + last: the typed
                # words split on the first space, and a single
                # word clears the last name — the name becomes
                # exactly what was typed, as on WhatsApp.
                words = rest.split(None, 1)
                verdict = self._chatops_call(
                    adapter.set_profile_name, words[0],
                    words[1] if len(words) > 1 else "")
            else:
                verdict = self._chatops_call(
                    adapter.set_profile_name, rest)
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_profile_changed(
                    platform, account_id=rec.id,
                    field="name", value=rest)
                return (f"done — your {label} name is now "
                        f"“{rest}”.")
            return self._chatops_verdict(verdict, "")
        if head == "username":
            if platform != "telegram":
                return ("usernames are a Telegram thing — "
                        "WhatsApp accounts don't have one to "
                        "set. Run /myprofile username … from "
                        "your Telegram.")
            clearing = rest.lower() == "clear"
            handle = ("" if clearing
                      else rest.lstrip("@").strip())
            if not handle and not clearing:
                return ("usage: /myprofile username newhandle "
                        "— or /myprofile username clear to "
                        "remove it")
            verdict = self._chatops_call(
                adapter.set_username, handle)
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_profile_changed(
                    platform, account_id=rec.id,
                    field="username", value=handle)
                if handle:
                    return (f"done — your Telegram username "
                            f"is now @{handle}.")
                return ("done — your Telegram username is "
                        "removed.")
            return self._chatops_verdict(verdict, "")
        if head == "about":
            if rest.lower() == "clear":
                rest = ""
            verdict = self._chatops_call(adapter.set_about, rest)
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_profile_changed(
                    platform, account_id=rec.id,
                    field="about", value=rest)
                if rest:
                    return f"done — your About now reads “{rest}”."
                return "done — your About is cleared."
            return self._chatops_verdict(verdict, "")
        if head == "photo":
            if rest.lower() == "remove":
                verdict = self._chatops_call(
                    adapter.set_profile_photo, remove=True)
                if isinstance(verdict, dict) and verdict.get("ok"):
                    personal.note_profile_changed(
                        platform, account_id=rec.id,
                        field="photo", value="removed")
                    return "done — your profile photo is removed."
                return self._chatops_verdict(verdict, "")
            path, _kind = self._chatops_media_of(message)
            if not path:
                if platform == "telegram":
                    return (
                        "reply to a picture with /myprofile photo "
                        "(or send the picture with /myprofile photo "
                        "as its caption) — Telegram needs the "
                        "image itself.")
                return ("reply to a picture with /myprofile photo "
                        "(or send the picture with /myprofile photo "
                        "as its caption) — WhatsApp needs the "
                        "image itself, and on the Go bridge it "
                        "must be a JPEG.")
            verdict = self._chatops_call(
                adapter.set_profile_photo, path)
            if isinstance(verdict, dict) and verdict.get("ok"):
                personal.note_profile_changed(
                    platform, account_id=rec.id, field="photo",
                    value=str(verdict.get("picture_id") or "set"))
                return "done — your new profile photo is up."
            return self._chatops_verdict(verdict, "")
        if platform == "telegram":
            return ("usage: /myprofile — or /myprofile name …, "
                    "/myprofile about …, /myprofile username …, "
                    "/myprofile photo")
        return ("usage: /myprofile — or /myprofile name …, "
                "/myprofile about …, /myprofile photo")

    def _chatops_bot_home(self, message: Any, kind: str
                          ) -> tuple[Any, str]:
        """The shared gate for the bot-surface family
        (/botprofile + /invoice, parity bundle #18):
        (adapter, error) — these verbs belong to a Telegram
        BOT: its own public identity, and its Stars payment
        rail.  The bot acted on is the one whose chat the
        command was sent in (the gated bot and the personal
        bot each carry their own profile and their own
        invoices).  Personal surfaces have neither shape —
        a personal account's identity is /myprofile's, and
        no personal account or WhatsApp chat can charge
        Stars — so they answer that truth."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform in ("telegram-bot", "telegram-personal"):
            adapter = self._adapter_for(platform)
            if adapter is None:
                return None, (f"no live bot surface here to "
                              f"run /{kind} from.")
            return adapter, ""
        if kind == "botprofile":
            return None, (
                "/botprofile shapes a Telegram bot's own "
                "identity — run it in a chat with the bot. "
                "Your personal accounts' identity is "
                "/myprofile.")
        return None, (
            "/invoice charges Telegram Stars — a bot "
            "payment rail. Run it in a chat with the bot; "
            "personal accounts and WhatsApp can't take "
            "Stars payments.")

    def _chatops_botprofile(self, tail: str,
                            message: Any) -> str:
        """/botprofile — read and set a Telegram bot's OWN
        public identity (parity bundle #18, the census's
        "bot self-profile" row): the display name, the long
        description on its profile page, and the short
        description shown when the profile is shared.
        Before this bundle those fields lived only in
        BotFather — nothing in Devon could even read them.
        They are Bot API verbs now (getMyName/setMyName and
        family) behind one grammar: bare reads; naming a
        part changes it; "clear" empties a field (for the
        name, that reverts to Telegram's default).  A
        refusal — Telegram rate-limits identity changes —
        comes back in Telegram's own words."""
        adapter, error = self._chatops_bot_home(
            message, "botprofile")
        if error:
            return error
        parts = tail.split(None, 1)
        head = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        if not head:
            verdict = self._chatops_call(
                adapter.get_bot_profile)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            handle = str(verdict.get("username") or "")
            lines = ["🤖 The bot's identity"
                     + (f" (@{handle}):" if handle else ":")]
            for field, label in (
                    ("name", "name"),
                    ("description", "description"),
                    ("short_description", "short")):
                if verdict.get(field + "_error"):
                    lines.append(
                        f"• {label}: couldn't read it just "
                        f"now ({verdict[field + '_error']})")
                else:
                    lines.append(
                        f"• {label}: "
                        f"{verdict.get(field) or '(not set)'}")
            lines.append(
                "Change it: /botprofile name New Name · "
                "/botprofile description some text · "
                "/botprofile short one line — append 'clear' "
                "as the value to empty a field.")
            return "\n".join(lines)
        fields = {
            "name": ("set_bot_name", "name"),
            "description": ("set_bot_description",
                            "description"),
            "short": ("set_bot_short_description",
                      "short description")}
        if head not in fields:
            return ("usage: /botprofile — or /botprofile "
                    "name …, /botprofile description …, "
                    "/botprofile short …")
        clearing = rest.lower() == "clear"
        if clearing:
            rest = ""
        fn_name, label = fields[head]
        verdict = self._chatops_call(
            getattr(adapter, fn_name), rest)
        if isinstance(verdict, dict) and verdict.get("ok"):
            if clearing and head == "name":
                return ("done — the bot's name is back to "
                        "its default.")
            if clearing:
                return f"done — the bot's {label} is cleared."
            return (f"done — the bot's {label} is now "
                    f"“{rest}”.")
        return self._chatops_verdict(verdict, "")

    def _chatops_invoice(self, tail: str,
                         message: Any) -> str:
        """/invoice — charge Telegram Stars (parity bundle
        #18, the census's "Telegram Stars / invoice
        payments" row): an invoice posted INTO THIS CHAT,
        or — with 'link' first — a shareable t.me invoice
        link.  The buyer pays in Stars inside Telegram;
        Telegram runs the checkout and asks this bot to
        approve it first (the pre-checkout query the
        adapter now answers — a payment cannot complete
        unanswered), and a paid invoice lands back in the
        chat as a successful_payment receipt.  Before this
        bundle Devon had no payment verb of any kind."""
        from ...social.chat.chatops import invoice_payload_for, parse_invoice_args

        adapter, error = self._chatops_bot_home(
            message, "invoice")
        if error:
            return error
        want_link = False
        body = tail
        head, _, remainder = tail.partition(" ")
        if head.lower() == "link":
            want_link = True
            body = remainder.strip()
        parsed = parse_invoice_args(body)
        if not parsed.get("ok"):
            return str(parsed.get("error")
                       or "usage: /invoice Title | "
                          "Description | Stars")
        payload = invoice_payload_for(parsed["title"])
        if want_link:
            verdict = self._chatops_call(
                adapter.create_invoice_link, parsed["title"],
                parsed["description"], parsed["amount"],
                payload=payload)
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                return (
                    f"⭐ {parsed['amount']} XTR — "
                    f"“{parsed['title']}”\n"
                    f"{verdict.get('link')}\n"
                    "anyone with the link can open it and "
                    "pay in Stars.")
            return self._chatops_verdict(verdict, "")
        verdict = self._chatops_call(
            adapter.send_invoice, message.chat,
            parsed["title"], parsed["description"],
            parsed["amount"], payload=payload)
        if isinstance(verdict, dict) and verdict.get("ok"):
            return (
                f"invoice posted — ⭐ {parsed['amount']} XTR "
                f"for “{parsed['title']}”. The buyer pays in "
                f"this chat; the paid receipt lands here "
                f"when it completes.")
        return self._chatops_verdict(verdict, "")

    def _chatops_privacy(self, tail: str, message: Any) -> str:
        """/privacy — read and set the paired personal
        account's privacy settings: WhatsApp (parity G3,
        census bundle #5) and the Telegram userbot (parity
        G5, bundle #8) under one grammar — each platform's
        own categories, the values validated against that
        platform's vocabulary before traffic.  On Telegram
        the settable words are the three rule shapes a bare
        word can honestly name (all / contacts / none);
        finer Telegram rules read back as named labels,
        never squeezed into a word they are not.  A category
        an engine has no setter for answers unsupported on
        that rung, in the verdict's own words."""
        from ...social.chat.chatops import (
            PRIVACY_VALUE_WORDS,
            format_privacy_settings,
            format_tg_privacy_settings,
            privacy_pair_error,
            tg_privacy_pair_error,
        )

        svc, rec, adapter, platform, error = \
            self._chatops_identity_home(message, "privacy")
        if error:
            return error
        label = ("WhatsApp" if platform == "whatsapp"
                 else "Telegram")
        parts = tail.split()
        if not parts:
            verdict = self._chatops_call(adapter.get_privacy)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            if platform == "telegram":
                return format_tg_privacy_settings(
                    verdict.get("settings"))
            return format_privacy_settings(
                verdict.get("settings"))
        if len(parts) != 2:
            return ("usage: /privacy category value — e.g. "
                    "/privacy lastseen contacts; bare /privacy "
                    "lists what each category is set to.")
        category, value = parts[0].lower(), parts[1].lower()
        problem = (tg_privacy_pair_error(category, value)
                   if platform == "telegram"
                   else privacy_pair_error(category, value))
        if problem:
            return f"couldn't do it — {problem}"
        if svc["registry"].owner_stopped(platform):
            return (f"{label} is under your standing stop — "
                    "it stays halted until you start it again; "
                    "nothing was changed.")
        verdict = self._chatops_call(
            adapter.set_privacy, category, value)
        if not (isinstance(verdict, dict) and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        svc["personal"].note_profile_changed(
            platform, account_id=rec.id,
            field=f"privacy:{category}", value=value)
        word = PRIVACY_VALUE_WORDS.get(value, value)
        line = f"done — {category} is now {word}."
        back = (verdict.get("settings") or {}).get(category)
        if back and back != value:
            line += (f" It reads back as {back} — {label} "
                     f"kept its own value.")
        return line

    def _chatops_labels(self, tail: str, message: Any) -> str:
        """/labels — the paired WhatsApp account's labels
        (parity bundle #17): read them bare; manage them by
        the numbers the listing prints — the label ids
        themselves never travel through chat.  The writes
        (new / rename / delete / chat / msg) are acts as
        the owner: the standing stop gates them and every
        landed one journals.  The list itself is a read,
        and reads are not acts."""
        from ...social.chat.chatops import format_labels

        svc, rec, adapter, error = \
            self._chatops_commerce_home(message, "labels")
        if error:
            return error
        personal = svc["personal"]
        parts = tail.split(None, 1)
        head = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        if not head:
            verdict = self._chatops_call(adapter.get_labels)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            return format_labels(verdict)
        if head not in ("new", "rename", "delete", "chat",
                        "msg"):
            return ("usage: /labels — or /labels new Name "
                    "[| color], /labels rename N New Name, "
                    "/labels delete N, /labels chat N [off] "
                    "(this chat), /labels msg N [off] (the "
                    "message you reply to). N is the number "
                    "from the /labels list.")
        if svc["registry"].owner_stopped("whatsapp"):
            return ("WhatsApp is under your standing stop "
                    "— it stays halted until you start it "
                    "again; nothing was changed.")
        if head == "new":
            name, _, color_word = rest.partition("|")
            name = name.strip()
            color = None
            if color_word.strip():
                try:
                    color = int(color_word.strip())
                except ValueError:
                    return ("the color after | must be a "
                            "number from 0 to 19 — "
                            "WhatsApp's twenty label colors.")
            if not name:
                return ("usage: /labels new Name — the "
                        "name the label will carry.")
            verdict = self._chatops_call(
                adapter.edit_label, name, color=color)
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                personal.note_label_changed(
                    "whatsapp", account_id=rec.id,
                    action="created",
                    label_id=str(verdict.get("label_id")
                                 or ""),
                    label_name=name)
                return (f"done — label “{name}” is "
                        f"created. /labels lists them "
                        f"numbered.")
            return self._chatops_verdict(verdict, "")
        if head == "rename":
            words = rest.split(None, 1)
            if len(words) != 2:
                return ("usage: /labels rename N New Name")
            row, problem = self._chatops_label_row(
                adapter, words[0])
            if problem:
                return problem
            new_name = words[1].strip()
            verdict = self._chatops_call(
                adapter.edit_label, new_name,
                label_id=str(row.get("id") or ""),
                color=row.get("color"))
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                personal.note_label_changed(
                    "whatsapp", account_id=rec.id,
                    action="renamed",
                    label_id=str(row.get("id") or ""),
                    label_name=new_name)
                return (f"done — that label is now "
                        f"“{new_name}”.")
            return self._chatops_verdict(verdict, "")
        if head == "delete":
            row, problem = self._chatops_label_row(
                adapter, rest)
            if problem:
                return problem
            verdict = self._chatops_call(
                adapter.edit_label,
                label_id=str(row.get("id") or ""),
                deleted=True)
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                personal.note_label_changed(
                    "whatsapp", account_id=rec.id,
                    action="deleted",
                    label_id=str(row.get("id") or ""),
                    label_name=str(row.get("name") or ""))
                return (f"done — label "
                        f"“{row.get('name') or ''}” is "
                        f"deleted.")
            return self._chatops_verdict(verdict, "")
        # chat / msg: "<N> [off]" against this chat, or the
        # replied message in this chat.
        words = rest.split()
        if not words:
            return (f"usage: /labels {head} N [off] — N "
                    f"is the number from /labels.")
        off = len(words) > 1 and words[1].lower() == "off"
        row, problem = self._chatops_label_row(
            adapter, words[0])
        if problem:
            return problem
        chat = getattr(message, "chat", None)
        label_id = str(row.get("id") or "")
        name = str(row.get("name") or "")
        if head == "chat":
            verdict = self._chatops_call(
                adapter.label_chat, chat, label_id,
                labeled=not off)
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                personal.note_label_changed(
                    "whatsapp", account_id=rec.id,
                    action=("chat_unlabeled" if off
                            else "chat_labeled"),
                    label_id=label_id, label_name=name,
                    chat_key=str(getattr(chat, "key", "")
                                 or ""))
                if off:
                    return (f"done — the “{name}” label "
                            f"is off this chat.")
                return (f"done — this chat is labeled "
                        f"“{name}”.")
            return self._chatops_verdict(verdict, "")
        mid = self._chatops_reply_target(message)
        if not mid:
            return ("reply to the message with /labels "
                    "msg N — the label lands on the message "
                    "you reply to.")
        verdict = self._chatops_call(
            adapter.label_message, chat, mid, label_id,
            labeled=not off)
        if isinstance(verdict, dict) and verdict.get("ok"):
            personal.note_label_changed(
                "whatsapp", account_id=rec.id,
                action=("message_unlabeled" if off
                        else "message_labeled"),
                label_id=label_id, label_name=name,
                chat_key=str(getattr(chat, "key", "") or ""),
                source_id=mid)
            if off:
                return (f"done — the “{name}” label is "
                        f"off that message.")
            return (f"done — that message is labeled "
                    f"“{name}”.")
        return self._chatops_verdict(verdict, "")

    def _chatops_catalog(self, tail: str,
                         message: Any) -> str:
        """/catalog — the paired WhatsApp account's
        product catalog (parity bundle #17): read it bare,
        read another business's by its number, and write
        by the numbers the listing prints — create with
        the pipe grammar, edit one field, delete.  The
        writes are acts as the owner: the standing stop
        gates them and every landed one journals.  Reads
        are not acts.  The catalog rides the Baileys
        engine's business socket; on the Go engine the
        bridge's own refusal (whatsmeow has no catalog
        API) is the verdict, in its words."""
        from ...social.chat.chatops import format_catalog

        svc, rec, adapter, error = \
            self._chatops_commerce_home(message, "catalog")
        if error:
            return error
        personal = svc["personal"]
        parts = tail.split(None, 1)
        head = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        if not head:
            verdict = self._chatops_call(
                adapter.get_catalog, limit=50)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            return format_catalog(verdict, own=True)
        if head.isdigit() and not rest:
            verdict = self._chatops_call(
                adapter.get_catalog,
                f"{head}@s.whatsapp.net", limit=50)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                return self._chatops_verdict(verdict, "")
            return format_catalog(verdict, own=False)
        if head not in ("add", "edit", "del"):
            return ("usage: /catalog — or /catalog "
                    "<number> for another business's "
                    "catalog, /catalog add Name | price | "
                    "CUR [| description], /catalog edit N "
                    "name|price|currency|description "
                    "value, /catalog del N. N is the number "
                    "from the /catalog list.")
        if svc["registry"].owner_stopped("whatsapp"):
            return ("WhatsApp is under your standing stop "
                    "— it stays halted until you start it "
                    "again; nothing was changed.")
        if head == "add":
            fields = [f.strip() for f in rest.split("|")]
            if len(fields) not in (3, 4) or not fields[0]:
                return ("usage: /catalog add Name | "
                        "price | CUR [| description] — "
                        "e.g. /catalog add Ankara Gown | "
                        "45000 | NGN | Hand-dyed, size M")
            try:
                price = float(fields[1])
            except ValueError:
                return ("the price must be a number — "
                        "/catalog add Name | price | CUR.")
            verdict = self._chatops_call(
                adapter.create_product, fields[0], price,
                fields[2],
                description=(fields[3]
                             if len(fields) == 4 else ""))
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                product = verdict.get("product") or {}
                personal.note_catalog_changed(
                    "whatsapp", account_id=rec.id,
                    action="created",
                    product_id=str(product.get("id")
                                   or ""),
                    product_name=fields[0])
                return (f"done — “{fields[0]}” is in "
                        f"your catalog. /catalog lists "
                        f"them numbered.")
            return self._chatops_verdict(verdict, "")
        if head == "del":
            row, problem = self._chatops_product_row(
                adapter, rest)
            if problem:
                return problem
            verdict = self._chatops_call(
                adapter.delete_product,
                str(row.get("id") or ""))
            if isinstance(verdict, dict) \
                    and verdict.get("ok"):
                personal.note_catalog_changed(
                    "whatsapp", account_id=rec.id,
                    action="deleted",
                    product_id=str(row.get("id") or ""),
                    product_name=str(row.get("name")
                                     or ""))
                return (f"done — “{row.get('name') or ''}” "
                        f"is out of your catalog.")
            return self._chatops_verdict(verdict, "")
        words = rest.split(None, 2)
        if len(words) != 3:
            return ("usage: /catalog edit N "
                    "name|price|currency|description "
                    "value")
        field = words[1].lower()
        if field not in ("name", "price", "currency",
                         "description"):
            return ("the editable fields are name, price, "
                    "currency and description.")
        row, problem = self._chatops_product_row(
            adapter, words[0])
        if problem:
            return problem
        value: Any = words[2].strip()
        if field == "price":
            try:
                value = float(value)
            except ValueError:
                return "the new price must be a number."
        verdict = self._chatops_call(
            adapter.update_product,
            str(row.get("id") or ""), **{field: value})
        if isinstance(verdict, dict) and verdict.get("ok"):
            personal.note_catalog_changed(
                "whatsapp", account_id=rec.id,
                action="updated",
                product_id=str(row.get("id") or ""),
                product_name=str(row.get("name") or ""))
            return (f"done — “{row.get('name') or ''}” "
                    f"now has {field} {words[2].strip()}.")
        return self._chatops_verdict(verdict, "")

    def _chatops_broadcast(self, tail: str,
                           message: Any) -> str:
        """/broadcast — the broadcast-list row of the
        commerce bundle, closed honestly in words (parity
        bundle #17).  WhatsApp broadcast lists are a
        phone-side object: neither bridge library exposes
        them to a linked device — whatsmeow refuses
        non-status broadcast sends outright at the library
        level, and Baileys has no broadcast-list support
        at all — so there is no verb for any surface to
        ride, and inventing one would fake a send that
        never lands.  Nothing is read or sent here, so no
        account gate stands in front of the answer: the
        answer IS the platform truth."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "telegram":
            return ("broadcast lists are a WhatsApp "
                    "shape — and on WhatsApp itself a "
                    "linked device can't reach them "
                    "either; the /broadcast answer there "
                    "carries the whole truth.")
        if platform != "whatsapp":
            return ("/broadcast concerns your WhatsApp "
                    "broadcast lists — run it from there.")
        return ("WhatsApp broadcast lists live on your "
                "phone only: a linked device can't read "
                "them, create them, or send to them. The "
                "Go bridge's library refuses non-status "
                "broadcast sends outright (“sending to "
                "non-status broadcast lists is not yet "
                "supported”), and the Baileys engine has "
                "no broadcast-list support at all — there "
                "is no bridge verb for Devon to ride, on "
                "either engine. Nothing was sent. The "
                "one-to-many reach Devon does have here "
                "is your status — /poststatus posts to "
                "it, and /statusaud shapes who sees it.")

    def _chatops_wpay(self, tail: str,
                      message: Any) -> str:
        """/wpay — the WhatsApp Pay row of the commerce
        bundle, closed honestly in words (parity bundle
        #17).  Neither bridge library exposes payments:
        whatsmeow and Baileys can each read an order's
        details off an order message, but neither can
        send or request a payment, and WhatsApp Pay is
        not offered in the owner's region on top of that.
        Nothing is attempted, so — like /broadcast — the
        answer is the platform truth itself, no gate in
        front of it."""
        return ("WhatsApp Pay can't be reached from a "
                "linked device: neither of Devon's "
                "bridge libraries exposes payments — "
                "they can read an order's details off an "
                "order message, but neither can send or "
                "request a payment — and WhatsApp Pay "
                "isn't offered in Nigeria. Nothing was "
                "sent or requested.")

    def _chatops_addcontact(self, tail: str, message: Any) -> str:
        """/addcontact Name | +number — add a person to the
        paired Telegram account's contacts (parity G5, census
        bundle #8).  Telegram-personal only: WhatsApp contacts
        live in the phone's own address book and neither
        bridge carries an add-contact verb, so asked on
        WhatsApp the command answers exactly that instead of
        faking one.  An act as the owner — the standing stop
        gates it and a landed add journals contact_added."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "whatsapp":
            return ("adding a contact is a Telegram-surface "
                    "act here — on WhatsApp your contacts live "
                    "in the phone's address book and the "
                    "bridges have no verb for them. Run "
                    "/addcontact from your Telegram.")
        svc, rec, adapter, _platform, error = \
            self._chatops_identity_home(message, "addcontact")
        if error:
            return error
        name_part, sep, phone_part = tail.partition("|")
        name = name_part.strip()
        phone = phone_part.strip()
        if not sep or not name or not phone:
            return ("usage: /addcontact Name | +number — "
                    "e.g. /addcontact Ada Lovelace | "
                    "+2348000000000")
        if svc["registry"].owner_stopped("telegram"):
            return ("Telegram is under your standing stop — "
                    "it stays halted until you start it again; "
                    "nothing was changed.")
        words = name.split(None, 1)
        verdict = self._chatops_call(
            adapter.add_contact, words[0], phone,
            words[1] if len(words) > 1 else "")
        if not (isinstance(verdict, dict)
                and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        svc["personal"].note_contact_added(
            "telegram", account_id=rec.id,
            counterpart_id=str(verdict.get("user_id") or ""),
            name=name, phone=phone)
        return f"done — {name} is in your Telegram contacts."

    def _chatops_makepoll(self, tail: str, message: Any) -> str:
        """/makepoll — post a native poll in THIS WhatsApp chat
        as the owner (parity G3, census bundle #6; /poll is the
        group-economy poll — a different instrument, kept
        distinct).  Grammar: /makepoll Question | Option |
        Option, with a leading 'multi |' for several choices.
        A landed poll journals, and its results read back with
        /pollres (reply to the poll) now that something can
        finally produce one."""
        from ...social.chat.chatops import parse_makepoll_args

        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform != "whatsapp":
            return ("/makepoll posts on your personal WhatsApp "
                    "— run it in the WhatsApp chat that should "
                    "carry the poll.")
        svc, rec = self._chatops_personal_account(platform)
        if rec is None:
            return ("no paired WhatsApp account — /pair one "
                    "first; /makepoll posts from the personal "
                    "account.")
        if svc["registry"].owner_stopped(platform):
            return ("WhatsApp is under your standing stop — "
                    "it stays halted until you start it again; "
                    "no poll was posted.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return "no live WhatsApp surface here to post from."
        fn = getattr(adapter, "send_poll", None)
        if not callable(fn):
            return ("this WhatsApp surface has no poll verb "
                    "wired.")
        parsed = parse_makepoll_args(tail)
        if not parsed.get("ok"):
            return str(parsed.get("error") or "bad poll shape")
        result = self._chatops_call(
            fn, message.chat, parsed["question"],
            parsed["options"], multiple=parsed["multiple"])
        if not getattr(result, "ok", False):
            return (f"couldn't post the poll — "
                    f"{getattr(result, 'error', '') or 'the surface refused'}")
        svc["personal"].note_poll_posted(
            platform, account_id=rec.id, counterpart_id=str(
                getattr(message.chat, "key", "")
                or getattr(message.chat, "chat_id", "")),
            source_id=str(result.message_id or ""),
            question=parsed["question"],
            options=parsed["options"])
        return (f"🗳️ poll posted: “{parsed['question']}” — "
                f"reply to it with /pollres to read the count "
                f"as votes land.")

    # ── location + contact sending (parity bundle #9) ──────

    def _chatops_send_home(self, message: Any, kind: str
                           ) -> tuple[Any, Any, Any, str, str]:
        """The send home for /sendloc + /sendcontact:
        (svc, rec, adapter, platform, error).  On the
        personal surfaces (WhatsApp, the Telegram userbot)
        the act is AS the owner, so the identity home
        resolves the paired account + live adapter and the
        caller applies the standing stop and journals.  On
        the bot surfaces the bot posts in the very chat the
        command was typed in — no personal account is
        involved and nothing journals as an as-him act."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform in ("whatsapp", "telegram"):
            return self._chatops_identity_home(message, kind)
        if platform in ("telegram-bot", "telegram-personal"):
            adapter = self._adapter_for(platform)
            if adapter is None:
                return None, None, None, platform, (
                    "no live Telegram bot surface here to "
                    "post from.")
            return None, None, adapter, platform, ""
        return None, None, None, platform, (
            f"/{kind} posts into a chat — run it from your "
            f"WhatsApp, your Telegram, or a chat the bot "
            f"sits in.")

    @staticmethod
    def _send_verdict(result: Any) -> tuple[bool, str, str]:
        """(ok, error, message_id) for one adapter send —
        SendResult-shaped, with _chatops_call's dict fallback
        read as a dict."""
        if isinstance(result, dict):
            return (bool(result.get("ok")),
                    str(result.get("error") or ""), "")
        return (bool(getattr(result, "ok", False)),
                str(getattr(result, "error", "") or ""),
                str(getattr(result, "message_id", "") or ""))

    def _chatops_sendloc(self, tail: str, message: Any) -> str:
        """/sendloc — drop a location pin in THIS chat
        (parity bundle #9, the location/contact census rows
        on every surface).  Grammar: /sendloc <lat>, <lng>
        [| Place name | Address] — bare coordinates send a
        plain pin; a name (or an address standing as the
        label) sends the platform's named-place form.  On
        the personal surfaces the pin drops as the owner:
        the standing stop gates it and a landed pin
        journals location_sent."""
        from ...social.chat.chatops import parse_sendloc_args

        svc, rec, adapter, platform, error = \
            self._chatops_send_home(message, "sendloc")
        if error:
            return error
        personal = svc is not None
        if personal and svc["registry"].owner_stopped(platform):
            label = ("WhatsApp" if platform == "whatsapp"
                     else "Telegram")
            return (f"{label} is under your standing stop — "
                    f"it stays halted until you start it "
                    f"again; no location was sent.")
        parsed = parse_sendloc_args(tail)
        if not parsed.get("ok"):
            return str(parsed.get("error")
                       or "bad location shape")
        chat = message.chat
        lat = parsed["latitude"]
        lon = parsed["longitude"]
        coords = (f"{lat:.6f}".rstrip("0").rstrip(".")
                  + ", "
                  + f"{lon:.6f}".rstrip("0").rstrip("."))
        if parsed["name"] or parsed["address"]:
            title = parsed["name"] or parsed["address"]
            result = self._chatops_call(
                adapter.send_venue, chat, lat, lon, title,
                parsed["address"])
            what = f"📍 {title} ({coords})"
        else:
            result = self._chatops_call(
                adapter.send_location, chat, lat, lon)
            what = f"📍 location pin ({coords})"
        ok, why, message_id = self._send_verdict(result)
        if not ok:
            return (f"couldn't send the location — "
                    f"{why or 'the surface refused'}")
        if personal:
            svc["personal"].note_location_sent(
                platform, account_id=rec.id,
                counterpart_id=str(
                    getattr(chat, "key", "")
                    or getattr(chat, "chat_id", "")),
                source_id=message_id, latitude=lat,
                longitude=lon, name=parsed["name"],
                address=parsed["address"])
        return f"{what} sent to this chat."

    def _chatops_sendcontact(self, tail: str,
                             message: Any) -> str:
        """/sendcontact — share a contact card in THIS chat
        (parity bundle #9): /sendcontact Name | +number.
        The card is the saveable kind — name + number a
        recipient adds to their own address book with one
        tap (distinct from /addcontact, which saves into
        YOUR Telegram contacts).  On the personal surfaces
        the card goes out as the owner: the standing stop
        gates it and a landed card journals
        contact_shared."""
        from ...social.chat.chatops import parse_sendcontact_args

        svc, rec, adapter, platform, error = \
            self._chatops_send_home(message, "sendcontact")
        if error:
            return error
        personal = svc is not None
        if personal and svc["registry"].owner_stopped(platform):
            label = ("WhatsApp" if platform == "whatsapp"
                     else "Telegram")
            return (f"{label} is under your standing stop — "
                    f"it stays halted until you start it "
                    f"again; no card was shared.")
        parsed = parse_sendcontact_args(tail)
        if not parsed.get("ok"):
            return str(parsed.get("error")
                       or "bad contact shape")
        result = self._chatops_call(
            adapter.send_contact, message.chat,
            parsed["phone"], parsed["name"])
        ok, why, message_id = self._send_verdict(result)
        if not ok:
            return (f"couldn't share the contact card — "
                    f"{why or 'the surface refused'}")
        if personal:
            svc["personal"].note_contact_shared(
                platform, account_id=rec.id,
                counterpart_id=str(
                    getattr(message.chat, "key", "")
                    or getattr(message.chat, "chat_id", "")),
                source_id=message_id, name=parsed["name"],
                phone=parsed["phone"])
        return (f"contact card shared: {parsed['name']} · "
                f"{parsed['phone']} — anyone in this chat "
                f"can save it.")

    # ── message search (parity bundle #11) ───────────────

    def _chatops_find(self, kind: str, tail: str,
                      message: Any) -> str:
        """/find + /findall — message search, the census's
        "search depth" rows: WhatsApp in-chat search was a
        history fetch with no filter and cross-chat search
        did not exist; the Telegram userbot had no search
        verb at all.  /find searches THIS chat; /findall
        searches every chat on the surface, each hit naming
        its conversation.  Both are READS: on the personal
        surfaces they resolve through the identity home (a
        paired account and a live adapter must exist), and
        like every read in this family they are not acts as
        the owner, so the standing stop — which gates acts
        — does not halt them.  The bot surface answers the
        platform truth instead: the Bot API has no
        message-search endpoint."""
        from ...social.chat.chatops import format_search_results

        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform == "telegram-bot":
            return ("the bot surface can't search messages "
                    "— the Bot API has no message-search "
                    "endpoint. Your personal surfaces can: "
                    "run /find in the chat there, or /findall "
                    "from any of your own chats.")
        if platform in ("whatsapp", "telegram"):
            svc, rec, adapter, _p, error = \
                self._chatops_identity_home(message, kind)
            if error:
                return error
        elif platform == "telegram-personal":
            adapter = self._adapter_for(platform)
            if adapter is None:
                return ("no live Telegram surface here to "
                        "search from.")
        else:
            return (f"/{kind} searches your chats — run it "
                    f"from your WhatsApp or your Telegram.")
        query = str(tail or "").strip()
        if not query:
            return (f"usage: /{kind} words to look for — "
                    f"e.g. /{kind} invoice")
        if kind == "findall":
            verdict = self._chatops_call(
                adapter.search_global, query, 20)
            return format_search_results(
                verdict, scope="every chat on this surface",
                show_chat=True)
        chat = message.chat
        verdict = self._chatops_call(
            adapter.search_messages, chat, query, 20)
        title = str(getattr(chat, "title", "") or "")
        return format_search_results(
            verdict, scope=title or "this chat")

    def _chatops_searchall(self, tail: str,
                           message: Any) -> str:
        """/searchall — one query over EVERY surface: the
        census's superhuman candidate #1.  /find and
        /findall each resolve exactly one adapter from the
        message's own platform; this fans out to both
        personal surfaces — WhatsApp and the Telegram
        userbot — and merges newest-first under one cap,
        every hit naming its platform and its chat.

        Each surface resolves independently (paired
        account + live adapter): a surface with no paired
        account, no live adapter, or a refused search is
        NAMED in the reply and the other surface's hits
        still show — one surface down never silences the
        search.  Both down is a named failure, never
        silence.  The origin surface does not limit the
        search: run from the bot DM it still searches the
        personal accounts, because the targets are the
        personal accounts, not the room the command
        arrived in.  A READ, not an act as you: like /find
        and /findall, the standing stop does not halt it."""
        from ...social.chat.chatops import format_search_results

        query = str(tail or "").strip()
        if not query:
            return ("usage: /searchall words to look for — "
                    "e.g. /searchall invoice")
        merged: list[Any] = []
        total = 0
        coverages: list[str] = []
        down: list[str] = []
        for platform, label in (("whatsapp", "WhatsApp"),
                                ("telegram", "Telegram")):
            _svc, rec = self._chatops_personal_account(platform)
            if rec is None:
                down.append(f"{label} — no paired account")
                continue
            adapter = self._adapter_for(platform)
            if adapter is None:
                down.append(f"{label} — no live surface here")
                continue
            verdict = self._chatops_call(
                adapter.search_global, query, 20)
            if not (isinstance(verdict, dict)
                    and verdict.get("ok")):
                error = ""
                if isinstance(verdict, dict):
                    error = str(verdict.get("error") or "")
                down.append(
                    f"{label} — {error or 'the surface refused'}")
                continue
            messages = list(verdict.get("messages") or [])
            merged.extend(messages)
            subtotal = verdict.get("total")
            if not isinstance(subtotal, int) \
                    or subtotal < len(messages):
                subtotal = len(messages)
            total += subtotal
            coverage = str(verdict.get("coverage") or "")
            coverages.append(
                f"{label}: {coverage}" if coverage else label)
        if not coverages:
            return ("the search didn't run on any surface — "
                    + "; ".join(down) + ".")
        merged.sort(key=lambda m: m.ts, reverse=True)
        out = format_search_results(
            {"ok": True, "query": query,
             "messages": merged[:20], "total": total,
             "coverage": "; ".join(coverages)},
            scope="every chat on every surface",
            show_chat=True, show_platform=True)
        if down:
            out += ("\n(" + "; ".join(down)
                    + " — not searched.)")
        return out

    # ── status depth (parity #13) ───────────────────────────

    def _chatops_audience_names(self, adapter: Any
                                ) -> dict[str, str]:
        """JID → display name from the account's own DM
        chats, for rendering audience and viewer lists:
        people print by the name the owner knows them by;
        a JID with no row renders as its number (or, for a
        LID, is worded — see chatops'
        _audience_person_label)."""
        names: dict[str, str] = {}
        rows = self._chatops_call(adapter.chats, 200)
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                jid = str(row.get("id") or "")
                title = str(row.get("title") or "").strip()
                if jid and title:
                    names[jid] = title
        return names

    def _chatops_resolve_people(self, adapter: Any,
                                tokens: list[str]
                                ) -> tuple[list[str], str]:
        """Resolve /statusaud's people tokens to person
        JIDs: a phone number (7–15 digits, optional + and
        spaces) IS the JID; anything else is a name matched
        against the account's DM chats — exact title first,
        then a unique substring match.  An ambiguous name
        answers with its candidates and an unknown name
        answers plainly: neither guesses, because a wrong
        person in an audience list is a privacy act aimed
        at the wrong human.  Returns (jids, error)."""
        rows = self._chatops_call(adapter.chats, 200)
        dms = []
        if isinstance(rows, list):
            dms = [r for r in rows if isinstance(r, dict)
                   and str(r.get("id") or "").endswith(
                       "@s.whatsapp.net")]
        jids: list[str] = []
        for token in tokens:
            text = str(token or "").strip()
            digits = "".join(
                ch for ch in text if ch.isdigit())
            if digits and all(
                    ch.isdigit() or ch in "+ -()"
                    for ch in text) and 7 <= len(digits) <= 15:
                jid = digits + "@s.whatsapp.net"
            else:
                low = text.lower()
                exact = [r for r in dms
                         if str(r.get("title") or "")
                         .strip().lower() == low]
                pool = exact or [
                    r for r in dms
                    if low in str(r.get("title") or "").lower()]
                if not pool:
                    return [], (
                        f"I can't find {text} among your "
                        f"WhatsApp chats — the audience was "
                        f"not changed. Use the name as it "
                        f"appears in your chats, or their "
                        f"number.")
                if len(pool) > 1:
                    cands = ", ".join(
                        str(r.get("title") or "?")
                        for r in pool[:5])
                    return [], (
                        f"{text} matches more than one "
                        f"contact ({cands}) — say which one; "
                        f"the audience was not changed.")
                jid = str(pool[0].get("id") or "")
            if jid and jid not in jids:
                jids.append(jid)
        return jids, ""

    def _chatops_statusaud(self, tail: str, message: Any
                           ) -> str:
        """/statusaud — the account's status audience
        (parity #13, the census's "choose status audience"
        ABSENT row).  Bare, it READS the current audience —
        a read, so like /find it resolves through the
        identity home and the standing stop does not halt
        it.  With a mode word it SETS the audience: an act
        as the owner, so the standing stop gates it and a
        landed change journals (personal
        .note_status_audience_set) with the values the
        surface read back.  WhatsApp-only: Telegram stories
        publish no audience list a program can read or
        set, and the reply there says exactly that."""
        from ...social.chat.chatops import format_status_audience, parse_statusaud_args

        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform.startswith("telegram"):
            return ("status audience is a WhatsApp shape — "
                    "Telegram stories don't publish an "
                    "audience list a program can read or "
                    "set. Your WhatsApp status audience "
                    "lives behind /statusaud in your "
                    "WhatsApp.")
        if platform != "whatsapp":
            return ("/statusaud reads and sets who your "
                    "WhatsApp status goes to — run it from "
                    "your WhatsApp.")
        svc, rec, adapter, _p, error = \
            self._chatops_identity_home(message, "statusaud")
        if error:
            return error
        parsed = parse_statusaud_args(tail)
        if not parsed.get("ok"):
            return str(parsed.get("error") or "")
        if parsed.get("action") == "show":
            verdict = self._chatops_call(
                adapter.status_audience)
            return format_status_audience(
                verdict,
                names=self._chatops_audience_names(adapter))
        if svc["registry"].owner_stopped("whatsapp"):
            return ("WhatsApp is under your standing stop "
                    "— it stays halted until you start it "
                    "again; the audience was not changed.")
        jids, problem = self._chatops_resolve_people(
            adapter, list(parsed.get("people") or []))
        if problem:
            return problem
        verdict = self._chatops_call(
            adapter.set_status_audience,
            str(parsed.get("mode") or ""), jids)
        if isinstance(verdict, dict) and verdict.get("ok"):
            svc["personal"].note_status_audience_set(
                "whatsapp", account_id=rec.id,
                mode=str(verdict.get("mode") or ""),
                audience=[str(j) for j in
                          (verdict.get("list") or [])])
        return format_status_audience(
            verdict,
            names=self._chatops_audience_names(adapter))

    def _chatops_statusviewers(self, tail: str, message: Any
                               ) -> str:
        """/statusviewers — who viewed the owner's status
        (parity #13, the census's second ABSENT row).  A
        READ: identity home, no standing-stop gate (the
        /find doctrine).  The target is the status id when
        given, else the newest status the journal remembers
        the owner posting through Devon — a post made
        elsewhere has no id here to ask about, and the
        reply says so rather than guessing.  The count is
        views the bridge has seen since it connected (the
        verdict's coverage line says so in the reply);
        WhatsApp gives a linked device no server-side
        viewer list."""
        from ...social.chat.chatops import format_status_viewers

        platform = str(getattr(message.chat, "platform", "")
                       or "")
        if platform.startswith("telegram"):
            return ("status viewers are a WhatsApp shape "
                    "here — Telegram doesn't hand this "
                    "surface a viewer list for your stories. "
                    "Your WhatsApp status viewers live "
                    "behind /statusviewers in your WhatsApp.")
        if platform != "whatsapp":
            return ("/statusviewers shows who viewed your "
                    "WhatsApp status — run it from your "
                    "WhatsApp.")
        svc, rec, adapter, _p, error = \
            self._chatops_identity_home(
                message, "statusviewers")
        if error:
            return error
        target = str(tail or "").strip()
        if not target:
            rows = svc["personal"].vault.journal(
                account_id=rec.id, kind="status_posted")
            for row in reversed(rows):
                if str(row.get("platform") or "") \
                        == "whatsapp" and \
                        str(row.get("source_id") or ""):
                    target = str(row["source_id"])
                    break
        if not target:
            return ("I don't have a status post of yours "
                    "to check — post one with /poststatus "
                    "and I'll track its viewers from the "
                    "moment it goes up.")
        verdict = self._chatops_call(
            adapter.status_viewers, target)
        return format_status_viewers(
            verdict,
            names=self._chatops_audience_names(adapter))
    # ── scheduled sends + chat deletion (bundle #14) ─────

    def _chatops_schedule(self, tail: str, message: Any) -> str:
        """/sendlater — queue a message to land in THIS chat
        later, AS the owner (parity bundle #14: the census
        graded Telegram-personal scheduled messages ABSENT —
        the send path carried no schedule date).  The kind
        is sendlater because /schedule is the cron surface.

        Telegram's own scheduled send does the holding:
        the message goes out now with a schedule date and
        Telegram delivers it at the instant — no timer is
        parked here, nothing re-sends later.  The when is a
        relative offset (+45s/+30m/+2h/+1d) or an absolute
        UTC instant, parsed by chatops.parse_schedule_args;
        the reply restates the exact instant it parsed.
        Attached or replied-to media is what gets scheduled
        (the /poststatus extraction), the words riding as
        its caption.  Personal Telegram only: the Bot API
        has no schedule parameter and neither WhatsApp
        bridge library exposes a scheduled send — asked on
        those surfaces, the command says exactly that.
        Owner-only; the standing stop gates it; a landed
        schedule journals message_scheduled."""
        from ...social.chat.base import MediaRef
        from ...social.chat.chatops import format_schedule_instant, parse_schedule_args

        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform == "telegram-bot":
            return ("the bot surface can't schedule messages "
                    "— the Bot API has no schedule parameter; "
                    "a scheduled send is a personal-account "
                    "act. Run /sendlater from your personal "
                    "Telegram, in the chat it should land in.")
        if platform == "whatsapp":
            return ("WhatsApp has no scheduled send — "
                    "neither bridge library exposes one, so "
                    "there is nothing honest to queue behind. "
                    "Scheduled sends live on your personal "
                    "Telegram.")
        if platform not in ("telegram", "telegram-personal"):
            return ("/sendlater sends later from your "
                    "personal Telegram — run it from there.")
        parsed = parse_schedule_args(tail, time.time())
        if not parsed.get("ok"):
            return str(parsed.get("error")
                       or "bad schedule shape")
        media_path, media_kind = self._chatops_media_of(
            message)
        text = str(parsed.get("text") or "")
        if not text and not media_path:
            return ("usage: /sendlater +2h the words to "
                    "send — or attach a photo/video (or "
                    "reply to one) with /sendlater +2h "
                    "[caption] to schedule the media.")
        svc, rec, error = self._chatops_gated_account(
            "telegram", "sendlater")
        if error:
            return error
        adapter = self._adapter_for(platform)
        if adapter is None:
            adapter = self._adapter_for("telegram")
        if adapter is None:
            return ("no live Telegram surface here to "
                    "schedule from.")
        when = float(parsed["at"])
        stamp = format_schedule_instant(when)
        if media_path:
            media = MediaRef(path=media_path,
                             kind=media_kind)
            result = self._chatops_call(
                adapter.send_scheduled_media, chat, media,
                when, caption=text)
            what = "that media"
        else:
            result = self._chatops_call(
                adapter.send_scheduled, chat, text, when)
            what = "your message"
        ok, why, message_id = self._send_verdict(result)
        if not ok:
            return (f"couldn't schedule it — "
                    f"{why or 'the surface refused'}")
        svc["personal"].note_message_acted(
            "telegram", kind="message_scheduled",
            account_id=rec.id,
            chat_id=str(getattr(chat, "chat_id", "") or ""),
            source_id=message_id,
            note=f"scheduled for {stamp} via /sendlater")
        return (f"scheduled — {what} lands here {stamp}.")

    def _chatops_deletechat(self, kind: str, tail: str,
                            message: Any) -> str:
        """/deletechat + /clearhistory — the chat-lifecycle
        half of parity bundle #14: the census graded
        Telegram-personal delete-a-chat / clear-history
        ABSENT (no DeleteHistory verb anywhere).

        The target follows the chatops grammar (the chat it
        was sent in, or another named the way chats are
        named).  /deletechat removes the conversation
        outright — a DM for both sides, a group/channel
        from the owner's side; /clearhistory wipes the
        messages and keeps the chat in his list.  Both are
        acts as the owner on his personal Telegram: the
        standing stop gates them, a landed act journals
        (chat_deleted / history_cleared), and Telegram's
        own refusals come back in Telegram's words.  The
        bot surface gets the family absence line; WhatsApp
        has no delete-chat verb wired on either bridge."""
        ref, adapter, error = self._chatops_target(
            message, tail)
        if error:
            return error
        platform = str(getattr(ref, "platform", "") or "")
        name = str(getattr(ref, "title", "")
                   or getattr(ref, "chat_id", "")
                   or "that chat")
        if platform == "telegram-bot":
            return self._chatops_bot_absence(kind)
        if platform == "whatsapp":
            return ("WhatsApp has no delete-chat verb "
                    "wired on this surface — chat deletion "
                    "here rides your personal Telegram.")
        if platform not in ("telegram", "telegram-personal"):
            return (f"/{kind} lives on your personal "
                    f"Telegram — run it from there.")
        svc, rec, error = self._chatops_gated_account(
            "telegram", kind)
        if error:
            return error
        if adapter is None:
            return "no live Telegram surface here."
        verb = ("delete_chat" if kind == "deletechat"
                else "clear_history")
        fn = getattr(adapter, verb, None)
        if not callable(fn):
            return ("this Telegram surface has no "
                    "delete-chat verb wired.")
        verdict = self._chatops_call(fn, ref)
        if not (isinstance(verdict, dict)
                and verdict.get("ok")):
            return self._chatops_verdict(verdict, "")
        svc["personal"].note_message_acted(
            "telegram",
            kind=("chat_deleted" if kind == "deletechat"
                  else "history_cleared"),
            account_id=rec.id,
            chat_id=str(getattr(ref, "chat_id", "") or ""),
            note=f"{kind} as the owner via /{kind}")
        if kind == "deletechat":
            return (f"deleted {name} — the conversation "
                    f"is gone.")
        return (f"cleared the history of {name} — the "
                f"chat itself stays.")

    # ── fabricated quote ─────────────────────────────────────

    def _chatops_fakequote(self, tail: str,
                           message: Any) -> str:
        """``/fakequote words | reply`` — one message sent under
        a quote bubble carrying words the owner wrote,
        attributed to the person replied to / @mentioned / the
        DM partner. WhatsApp only: both bridges fabricate the
        quote context (stanza + participant + quoted body);
        Telegram quotes must anchor a REAL message on every
        route Devon has (Bot API reply_parameters, MTProto
        reply_to), so there the honest answer names that.
        Exactly once rides the adapter's send-once guard (the
        quote is part of its key); the confirmation names no
        number, ever."""
        from ...social.chat.chatops import parse_fakequote_args

        parsed = parse_fakequote_args(tail)
        if parsed is None:
            return ("usage: /fakequote <words they said> | "
                    "<your reply> — reply to their message (or "
                    "@mention them) so the quote knows whose "
                    "name to wear; each side up to 1000 chars.")
        quoted, reply = parsed
        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform.startswith("telegram"):
            return ("Telegram can't fabricate a quote — its "
                    "quotes must anchor a real message on both "
                    "the bot and personal routes, so nothing "
                    "was sent. /fakequote rides WhatsApp.")
        if platform != "whatsapp":
            return (f"the {platform or 'this'} surface has no "
                    f"fabricated-quote verb — /fakequote rides "
                    f"WhatsApp.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        meta = getattr(message, "meta", None) or {}
        participant = str(
            meta.get("quoted_participant") or "").strip()
        if not participant:
            mentions = ((meta.get("envelope") or {})
                        .get("mentions") or [])
            participant = str(
                mentions[0] if mentions else "").strip()
        if not participant and str(
                getattr(chat, "kind", "") or "") == "dm":
            participant = str(
                getattr(chat, "peer", "")
                or getattr(chat, "chat_id", "") or "").strip()
        if not participant or "@" not in participant:
            return ("whose name should the quote wear? Reply "
                    "to their message or @mention them in the "
                    "command — in a group I won't guess a "
                    "person, and nothing was sent.")
        result = self._chatops_call(
            adapter.send, chat, reply,
            fake_quote={"participant": participant,
                        "text": quoted})
        if isinstance(result, dict):
            if result.get("ok"):
                return "sent under the fabricated quote."
            return ("the quote send refused: "
                    f"{result.get('error') or 'unknown'} — "
                    "nothing went out unquoted instead.")
        if getattr(result, "ok", False):
            return "sent under the fabricated quote."
        if getattr(result, "queued", False):
            return ("queued — the fabricated quote lands "
                    "when the bridge reconnects, once.")
        return ("the quote send refused: "
                f"{getattr(result, 'error', '') or 'unknown'} "
                "— nothing went out unquoted instead.")

    # ── peaceport doors ──────────────────────────────────────

    def _chatops_peaceport(self, kind: str, tail: str,
                           message: Any) -> str:
        """The seven Peace-xmd bridge shapes as owner doors.

        WhatsApp only — each shape is a WhatsApp proto form;
        another surface gets that truth named, never a text
        lookalike claiming the shape landed. Capability
        routing: the adapter verb must exist and the bridge
        must carry peaceport_verbs (Node always; Go mirrors
        six and refuses status_reaction_post in words, since
        whatsmeow cannot set a per-post status audience).
        Confirmations never print a phone number."""
        from ...social.chat import chatops as _co

        chat = message.chat
        platform = str(getattr(chat, "platform", "") or "")
        if platform != "whatsapp":
            return (f"/{kind} is a WhatsApp shape — the "
                    f"{platform or 'this'} surface has no such "
                    "verb, so nothing was sent.")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        verb = {
            "nativeform": "send_native_form",
            "webview": "send_webview",
            "btnicon": "send_icon_buttons",
            "bizpills": "send_biz_pills",
            "adminbadge": "admin_badge",
            "statusreactpost": "status_reaction_post",
            "voalbum": "send_vo_album",
        }[kind]
        fn = getattr(adapter, verb, None)
        if not callable(fn):
            return (f"this WhatsApp surface has no /{kind} "
                    "verb wired — it rides the peaceport "
                    "bridge shapes; nothing was sent.")

        def _media_items() -> list[dict[str, Any]]:
            items = []
            for m in (getattr(message, "media", None) or []):
                p = str(getattr(m, "path", "") or "")
                k = str(getattr(m, "kind", "") or "").lower()
                if p and k in ("image", "video", "photo"):
                    items.append({
                        "path": p,
                        "kind": "video" if k == "video"
                        else "image"})
            if not items:
                meta = getattr(message, "meta", None) or {}
                quoted = meta.get("replied_media_local") or {}
                if isinstance(quoted, dict) and quoted.get("path"):
                    k = str(quoted.get("kind") or "").lower()
                    if k in ("image", "video", "photo"):
                        items.append({
                            "path": str(quoted["path"]),
                            "kind": "video" if k == "video"
                            else "image"})
            return items

        if kind == "nativeform":
            parsed = _co.parse_nativeform_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            verdict = self._chatops_call(
                fn, chat, parsed["title"], parsed["fields"])
            return self._chatops_verdict(verdict, (
                f"📋 form “{parsed['title']}” sent "
                f"({len(parsed['fields'])} step"
                f"{'s' if len(parsed['fields']) > 1 else ''}) — "
                "answers land back here."))
        if kind == "webview":
            parsed = _co.parse_webview_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            verdict = self._chatops_call(
                fn, chat, parsed["url"],
                label=parsed["label"])
            return self._chatops_verdict(verdict, (
                "🌐 webview card sent — it opens inside "
                "WhatsApp."))
        if kind == "btnicon":
            parsed = _co.parse_btnicon_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            verdict = self._chatops_call(
                fn, chat, parsed["body"], parsed["buttons"])
            return self._chatops_verdict(verdict, (
                f"🎛️ sent with {len(parsed['buttons'])} "
                "icon button"
                f"{'s' if len(parsed['buttons']) > 1 else ''}."))
        if kind == "bizpills":
            parsed = _co.parse_bizpills_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            number = parsed["number"]
            if not number:
                peer = str(getattr(chat, "peer", "")
                           or getattr(chat, "chat_id", "")
                           or "")
                number = "".join(c for c in peer.split("@")[0]
                                 if c.isdigit())
            if not number:
                return ("whose card? /bizpills +234… [Name] — "
                        "or run it bare in their DM.")
            verdict = self._chatops_call(
                fn, chat, number, name=parsed["name"])
            mode = (verdict.get("mode")
                    if isinstance(verdict, dict) else "")
            done = ("business card sent with interaction "
                    "pills." if mode == "pills" else
                    "contact card sent — pills unavailable "
                    "on this connection, so no pills claim.")
            return self._chatops_verdict(verdict, done)
        if kind == "adminbadge":
            parsed = _co.parse_adminbadge_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            verdict = self._chatops_call(
                fn, chat, on=parsed["on"],
                label=parsed["label"])
            if parsed["label"] == "":
                done = "member label cleared."
            elif parsed["on"]:
                done = ("admin badge on"
                        + (f" — label “{parsed['label']}”."
                           if parsed["label"] else "."))
            else:
                done = "admin badge off."
            return self._chatops_verdict(verdict, done)
        if kind == "statusreactpost":
            parsed = _co.parse_statusreactpost_args(tail)
            if not parsed["ok"]:
                return parsed["error"]
            items = _media_items()
            if not items:
                return ("the reaction sticker rides media — "
                        "send a photo/video with "
                        f"/statusreactpost {parsed['emoji']} "
                        "@234… as its caption, or reply to one.")
            verdict = self._chatops_call(
                fn, parsed["emoji"], items[0]["path"],
                audience=parsed["audience"],
                caption=parsed["caption"])
            return self._chatops_verdict(verdict, (
                f"{parsed['emoji']} status posted to "
                f"{len(parsed['audience'])} named viewer"
                f"{'s' if len(parsed['audience']) > 1 else ''}"
                " — taps come back privately."))
        # voalbum
        parsed = _co.parse_voalbum_args(tail)
        if not parsed["ok"]:
            return parsed["error"]
        items = parsed["items"] or _media_items()
        if not 2 <= len(items) <= 10:
            return ("a view-once album takes 2..10 items — "
                    "attach 2..10 photos/videos with /voalbum "
                    "as caption, or name local paths: "
                    "/voalbum a.jpg b.mp4")
        verdict = self._chatops_call(fn, chat, items)
        return self._chatops_verdict(verdict, (
            f"view-once album sent ({len(items)} items) — "
            "each opens once."))

    # ── tagging ──────────────────────────────────────────────

    def _chatops_tagall(self, kind: str, tail: str,
                        message: Any) -> str:
        from ...social.chat.chatops import chunk_mentions

        hidden = kind == "hidetag"
        chat = message.chat
        kind_here = str(getattr(chat, "kind", "") or "")
        if kind_here != "group":
            return (f"/{kind} works in a group — it mentions "
                    f"the room's members.")
        platform = str(getattr(chat, "platform", "") or "")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return f"no live {platform} surface here."
        members: list[tuple[str, str]] = []
        if platform == "whatsapp":
            roster = self._chatops_call(
                adapter.group_participants, chat)
            own = str(getattr(adapter, "user_jid", "") or "")
            for p in roster if isinstance(roster, list) else []:
                jid = str(p.get("jid") or "")
                if jid and jid != own:
                    members.append(
                        (jid, str(p.get("name") or "")))
        elif platform == "telegram":
            listing = self._chatops_call(
                adapter.admin_members_full, chat, 20000)
            if not (isinstance(listing, dict)
                    and listing.get("ok")):
                return self._chatops_verdict(listing, "")
            for row in listing.get("members") or []:
                uid = str(row.get("id") or "")
                if uid:
                    members.append(
                        (uid, str(row.get("username")
                                  or row.get("name") or "")))
        else:
            return (f"the {platform} surface can't list a "
                    f"group's members — /{kind} rides your "
                    f"personal surface, which can enumerate "
                    f"the room.")
        if not members:
            return ("no members came back from this surface "
                    "to tag.")
        chunks, tagged, capped = chunk_mentions(members)
        sent = 0
        for chunk in chunks:
            if platform == "whatsapp":
                if hidden:
                    text = tail or "📣"
                else:
                    names = "\n".join(
                        f"@{jid.split('@')[0]}"
                        for jid, _ in chunk)
                    text = names + (f"\n{tail}" if tail else "")
                result = self._chatops_call(
                    adapter.send, chat, text,
                    mentions=[jid for jid, _ in chunk])
                if not getattr(result, "ok", False):
                    return (f"tagged {sent} member"
                            f"{'' if sent == 1 else 's'}, then "
                            f"the send refused: "
                            f"{getattr(result, 'error', '') or 'unknown'}")
                sent += len(chunk)
            else:
                verdict = self._chatops_call(
                    adapter.send_tagged, chat, tail, chunk,
                    hidden=hidden)
                if not (isinstance(verdict, dict)
                        and verdict.get("ok")):
                    return (f"tagged {sent} member"
                            f"{'' if sent == 1 else 's'}, then "
                            + self._chatops_verdict(verdict, ""))
                sent += int(verdict.get("mentioned")
                            or len(chunk))
        line = (f"tagged {sent} member"
                f"{'' if sent == 1 else 's'} "
                f"({'hidden mentions' if hidden else 'by name'}).")
        if capped:
            from ...social.chat.chatops import TAG_CAP

            line += (f" The group is bigger than the "
                     f"{TAG_CAP}-member cap — the first "
                     f"{TAG_CAP} got tagged; the cap keeps a "
                     f"tag from becoming a flood.")
        return line

    # ── contacts export (/vcf) ───────────────────────────────

    def _vcf_operator(self, message: Any) -> bool:
        """The owner's own hand, wherever this runtime exposes
        it — guarded so bare rigs answer False, never crash."""
        fn = getattr(self, "_is_operator", None)
        if not callable(fn):
            return False
        try:
            return bool(fn(message))
        except Exception:  # noqa: BLE001 - no proof, no owner
            return False

    def _vcf_admin_ok(self, message: Any) -> bool:
        """Group-admin proof for the sender in this room (the
        cleanup family's gate: operator, or the platform's own
        word that this sender admins the group) — guarded the
        same way as the operator check."""
        fn = getattr(self, "_group_admin_ok", None)
        if not callable(fn):
            return False
        try:
            return bool(fn(message))
        except Exception:  # noqa: BLE001 - no proof, no admin
            return False

    def _vcf_ledger_rows(self, keys: list[str], *,
                         whatsapp: bool) -> list[dict[str, Any]]:
        """Member-ledger rows for one group, from Devon's own
        group surface — the people she has SEEN join and speak.
        Observed, never probed: a row she holds is evidence; a
        person she has never seen is simply not in this source.
        Left members are excluded."""
        from ...social.chat import vcf as _vcf

        surface_fn = getattr(self, "_group_surface", None)
        if not callable(surface_fn):
            return []
        try:
            surface = surface_fn()
        except Exception:  # noqa: BLE001 - a source, not a need
            return []
        rows: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for key in keys:
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            try:
                members = surface.members(key)
            except Exception:  # noqa: BLE001 - degrade a source
                continue
            for uid, led in (members or {}).items():
                if not isinstance(led, dict) or led.get("left_ts"):
                    continue
                numbers: list[str] = []
                if whatsapp:
                    disp, _d = _vcf.whatsapp_number_from_jid(uid)
                    if disp:
                        numbers.append(disp)
                rows.append({
                    "platform_id": str(uid),
                    "name": str(led.get("name") or ""),
                    "name_rank": _vcf.RANK_LEDGER,
                    "username": str(led.get("username") or ""),
                    "numbers": numbers,
                    "bot": bool(led.get("is_bot")),
                    "source": "member ledger"})
        return rows

    def _vcf_roster(self, ref: Any, platform: str
                    ) -> tuple[list[dict[str, Any]], str]:
        """Assemble one group's roster rows from EVERY route
        this deployment has, for the merge.  Returns
        (rows, group_title).  No route is a precondition for
        another: whatever answers, contributes; the coverage
        line names the sources that actually did."""
        from ...social.chat import vcf as _vcf

        rows: list[dict[str, Any]] = []
        title = str(getattr(ref, "title", "") or "")
        chat_id = str(getattr(ref, "chat_id", "") or "")
        if platform == "whatsapp":
            adapter = self._adapter_for("whatsapp")
            if adapter is not None:
                info = self._chatops_call(adapter.group_info, ref)
                if isinstance(info, dict) and info.get("subject"):
                    title = str(info["subject"])
                roster = self._chatops_call(
                    adapter.group_participants, ref)
                for p in roster if isinstance(roster, list) else []:
                    if not isinstance(p, dict):
                        continue
                    jid = str(p.get("jid") or "")
                    disp, _d = _vcf.whatsapp_number_from_jid(jid)
                    rows.append({
                        "platform_id": jid,
                        # The bridges resolve this name from
                        # the account's contact store first
                        # (saved name, then push name) — the
                        # strongest name WhatsApp offers.
                        "name": str(p.get("name") or ""),
                        "name_rank": _vcf.RANK_CONTACT,
                        "username": "",
                        "numbers": [disp] if disp else [],
                        "source": "WhatsApp roster"})
            rows.extend(self._vcf_ledger_rows(
                [f"whatsapp:{chat_id}"], whatsapp=True))
            return rows, title
        # Telegram family: ledger + bot-API administrators +
        # the personal surface's member fetch, merged.  The
        # personal fetch is ONE rung — the export stands on
        # the ledger and the admin list without it.
        plats = [platform, "telegram", "telegram-bot",
                 "telegram-personal"]
        adapters: list[tuple[str, Any]] = []
        seen_obj: set[int] = set()
        for plat in plats:
            fn = getattr(self, "_group_adapter", None)
            adapter = fn(plat) if callable(fn) else None
            if adapter is None:
                adapter = self._adapter_for(plat)
            if adapter is not None and id(adapter) not in seen_obj:
                seen_obj.add(id(adapter))
                adapters.append((plat, adapter))
        fetched: list[dict[str, Any]] = []
        for _plat, adapter in adapters:
            fn = getattr(adapter, "admin_members_full", None)
            if not callable(fn):
                continue
            verdict = self._chatops_call(fn, ref, 20000)
            if isinstance(verdict, dict) and verdict.get("ok"):
                fetched = [r for r in verdict.get("members") or []
                           if isinstance(r, dict)]
                break
        if not fetched:
            for _plat, adapter in adapters:
                fn = getattr(adapter, "admin_members", None)
                if not callable(fn):
                    continue
                verdict = self._chatops_call(fn, ref, 500)
                if isinstance(verdict, dict) and verdict.get("ok"):
                    fetched = [r for r in verdict.get("members")
                               or [] if isinstance(r, dict)]
                    break
        for r in fetched:
            rows.append({
                "platform_id": str(r.get("id") or ""),
                "name": str(r.get("name") or ""),
                "name_rank": _vcf.RANK_DISPLAY,
                "username": str(r.get("username") or ""),
                "numbers": [str(r["phone"])] if r.get("phone")
                else [],
                "bot": bool(r.get("bot") or r.get("is_bot")),
                "deleted": bool(r.get("deleted")),
                "source": "personal member list"})
        for _plat, adapter in adapters:
            fn = getattr(adapter, "admin_administrators", None)
            if not callable(fn):
                continue
            verdict = self._chatops_call(fn, ref)
            if isinstance(verdict, dict) and verdict.get("ok"):
                for a in verdict.get("administrators") or []:
                    if not isinstance(a, dict):
                        continue
                    rows.append({
                        "platform_id": str(a.get("id") or ""),
                        "name": str(a.get("name") or ""),
                        "name_rank": _vcf.RANK_DISPLAY,
                        "username": str(a.get("username") or ""),
                        "numbers": [],
                        "source": "admin list"})
                break
        rows.extend(self._vcf_ledger_rows(
            [f"{p}:{chat_id}" for p in dict.fromkeys(plats)],
            whatsapp=False))
        return rows, title

    def _vcf_deliver(self, message: Any, title: str,
                     merged: dict[str, Any], *,
                     operator: bool,
                     filename: str = "") -> str:
        """Render the merged people to a .vcf, send it into
        this chat with the coverage line as its caption, and
        journal the export.  Shared by the group and manual
        forms."""
        from pathlib import Path

        from ...social.chat import vcf as _vcf

        people = merged["people"]
        carded = [p for p in people if p["numbers"]]
        hidden = len(people) - len(carded)
        sources: list[str] = []
        for p in people:
            for s in p["sources"]:
                if s not in sources:
                    sources.append(s)
        line = _vcf.compose_export_line(
            title=title, people=len(people), cards=len(carded),
            hidden=hidden, sources=sources)
        if not carded:
            return (f"{line} — so no file: a card needs a "
                    f"number, and none were visible.")
        body = _vcf.build_vcf(carded)
        if not filename:
            filename = (f"{_vcf.slugify_filename(title)}"
                        f"-contacts.vcf")
        ws = Path(str(getattr(
            getattr(getattr(self, "context", None), "settings",
                    None), "workspace_dir", ".") or "."))
        out_dir = ws / "data" / "exports"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / filename
            path.write_bytes(body.encode("utf-8"))
        except OSError as exc:
            record_failure("runtime_chatops.vcf_write", exc)
            return (f"{line} — but writing the file failed: "
                    f"{exc}")
        gateway = getattr(self, "gateway", None)
        send_file = getattr(gateway, "send_file", None)
        if gateway is None or send_file is None:
            return (f"{line} — the file is built at {path}, "
                    f"but this surface can't carry files back.")
        result = send_file(
            str(getattr(message.chat, "platform", "") or ""),
            message.chat, str(path), caption=line, name=filename)
        if not getattr(result, "ok", False):
            return (f"{line} — but sending the file failed: "
                    f"{getattr(result, 'error', '') or 'send refused'} "
                    f"(it is kept at {path}.)")
        self._vcf_journal(message, title, len(people),
                          len(carded), hidden, sources,
                          personal_ok=operator)
        return (f"📇 sent {filename} — {len(carded)} contact "
                f"card{'' if len(carded) == 1 else 's'} for "
                f"{title}.")

    def _vcf_journal(self, message: Any, title: str, people: int,
                     cards: int, hidden: int,
                     sources: list[str], *,
                     personal_ok: bool) -> None:
        """The export in the record: the owner's own acts land
        in the personal vault when a paired account covers
        this platform (the personal-surface pattern); an
        admin's export in a group lands in the group's own
        audit trail instead — his journal is for HIS acts."""
        platform = str(getattr(message.chat, "platform", "")
                       or "")
        base_platform = ("whatsapp" if platform == "whatsapp"
                         else "telegram")
        svc, rec = None, None
        if personal_ok:
            try:
                svc, rec = self._chatops_personal_account(
                    base_platform)
            except Exception:  # noqa: BLE001 - a record,
                svc, rec = None, None    # never a gate
        if svc is not None and rec is not None:
            try:
                svc["personal"].note_vcf_exported(
                    base_platform, account_id=rec.id,
                    counterpart_id=str(
                        getattr(message.chat, "key", "") or ""),
                    group_title=title, people=people,
                    cards=cards, hidden=hidden, sources=sources)
                return
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_chatops.vcf_journal", exc)
        surface_fn = getattr(self, "_group_surface", None)
        key = str(getattr(message.chat, "key", "") or "")
        if callable(surface_fn) and key:
            try:
                surface_fn()._audit(
                    key, "vcf_exported", people=people,
                    cards=cards, hidden=hidden,
                    sources=list(sources))
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_chatops.vcf_audit", exc)

    def _chatops_vcf(self, tail: str, message: Any) -> str:
        """/vcf — export a group's people as one import-ready
        contacts file: each person a card, their own number
        with their own name (owner ask, 2026-11-08).

        Forms: bare in a group exports THAT group; a group
        name from a DM exports that group; the manual shape
        ``Name | +number [| +number]`` (one person per line)
        cards people who share no group with her.  The roster
        merges every route she has (see _vcf_roster) — no
        route is a gate.  Posture: the owner anywhere; inside
        a group, the owner or a group admin — it hands out
        people's numbers, so it is never public."""
        from ...social.chat import vcf as _vcf

        chat = message.chat
        kind_here = str(getattr(chat, "kind", "") or "")
        operator = self._vcf_operator(message)

        if "|" in tail:
            if kind_here == "group" and not operator \
                    and not self._vcf_admin_ok(message):
                return ("/vcf hands out people's numbers — "
                        "that's the owner's or a group admin's "
                        "call, not a member's.")
            if kind_here != "group" and not operator:
                return ("/vcf is the owner's tool — it makes "
                        "contact cards with people's numbers.")
            parsed = _vcf.parse_manual_entries(tail)
            if not parsed.get("ok"):
                return str(parsed.get("error") or "bad shape")
            rows = [{
                "platform_id": "", "name": e["name"],
                "name_rank": _vcf.RANK_CONTACT, "username": "",
                "numbers": list(e["numbers"]),
                "source": "manual entry"}
                for e in parsed["entries"]]
            merged = _vcf.merge_people(rows)
            return self._vcf_deliver(
                message, "manual contacts", merged,
                operator=operator, filename="contacts.vcf")

        if tail:
            if not operator:
                return ("/vcf by group name is the owner's "
                        "tool — inside the group itself, a "
                        "group admin can run it too.")
            ref, _adapter, error = self._chatops_target(
                message, tail)
            if error:
                return error
        else:
            if kind_here != "group":
                return ("run /vcf inside a group to export "
                        "its people — or /vcf Group Name from "
                        "here, or /vcf Name | +number for a "
                        "person with no group in common.")
            ref = chat
        if str(getattr(ref, "kind", "") or "") != "group":
            return ("that's not a group — /vcf exports a "
                    "group's people; channels and DMs have no "
                    "member roster to card.")
        platform = str(getattr(ref, "platform", "") or "")
        same_room = str(getattr(ref, "key", "") or "") == \
            str(getattr(chat, "key", "") or "")
        if same_room and not operator \
                and not self._vcf_admin_ok(message):
            return ("/vcf hands out people's numbers — "
                    "that's the owner's or a group admin's "
                    "call, not a member's.")
        if platform != "whatsapp" \
                and not platform.startswith("telegram"):
            return (f"/vcf rides WhatsApp and Telegram — the "
                    f"{platform} surface has no roster route "
                    f"to build from.")
        rows, title = self._vcf_roster(ref, platform)
        if not rows:
            return (f"no roster came back for "
                    f"{title or 'that group'} from any route — "
                    f"nothing to export.")
        merged = _vcf.merge_people(rows)
        return self._vcf_deliver(
            message, title or "this group", merged,
            operator=operator)
