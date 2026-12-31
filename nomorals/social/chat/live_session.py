"""Live sessions: ONE live message per interactive flow, edited in
place (presentation architecture, owner correction 2026-11-06).

The defect this organ kills: an interactive flow posted its opening
state as one message and every state change as a NEW message — the
riddle printed ``(/riddle answer reveals it)`` as raw text, and the
reveal arrived as a second post (``the answer was: …``). The owner's
law: interactive flows are ONE live message — actions are buttons on
it, and state changes EDIT that message in place.

The mechanism is declaration, not per-flow plumbing:

* A handler declares a render of the flow by returning
  ``actionable(text, buttons, session="<name>")`` (see
  :mod:`.tgbot_buttons`). A continuation render — the reveal, the
  next question — additionally passes ``session_edit=True``.
* The control-reply channel (``PartnerRuntime._send_control_reply``,
  the ONE funnel every command reply crosses) asks this module
  where the render belongs: :func:`edit_target` decides, the send
  records the live message in :class:`LiveSessionRegistry`, and a
  render that belongs in the live message goes out through
  :func:`edit_session_message` instead of a fresh send.

Edit targeting, in order:

1. The turn TAPPED the session's live message (the adapters stamp
   ``tapped_message_id`` into the synthetic callback message's
   meta; both WhatsApp bridges report the tapped message as the
   tap's ``reply_to``) → edit THAT message, wherever the tap
   landed, and it becomes the recorded live message.
2. The reply declares ``session_edit`` and a live message is
   recorded for the chat → edit the recorded message.
3. Otherwise → a fresh send; its message id becomes the record.

Surfaces degrade honestly, never fakely:

* A platform whose limits deny text editing
  (:mod:`.platform_limits` — SMS, local, Discord's adapter today)
  never edits: every render is a fresh send, exactly as before.
* An adapter edit verb that refuses (WhatsApp's ~15-minute window,
  a message the bridge no longer holds, Telegram's not-modified)
  falls back to a fresh send and the record moves to the new
  message. A failed edit is never reported as an edit.
* WhatsApp's edit verb carries the keyboard since the buttons
  completion (2026-11-08): both bridges rebuild the replacement
  (interactive / list / plain) inside the protocol edit wrap, so
  an edited render's declared buttons replace the original
  message's buttons there exactly as Telegram's edit swaps the
  keyboard with the text — and a settled render declared with
  ``buttons=[]`` ends with NO live buttons on either platform
  (a bridge that refuses the clearing edit is answered by the
  adapter with revoke + a fresh settled send).

This module never raises: a session failure degrades to the plain
send path, which is always available. The registry persists to
``<home>/state/live_sessions.json`` when the runtime wires a path
(ux-session1), so a restart edits the same live message instead
of orphaning it; expiry + a size cap keep the store bounded.
"""

from __future__ import annotations

import inspect
import json
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

_log = logging.getLogger(__name__)

__all__ = [
    "LiveSessionRegistry",
    "edit_target",
    "edit_session_message",
    "tapped_message_id",
]


class LiveSessionRegistry:
    """(chat key, session) → the platform message id of the one
    live message.

    With ``path`` set the map survives a restart: a render after
    reboot edits the SAME live message instead of orphaning it
    above a fresh post (the stale menu stayed tappable). The
    store is one small JSON file, written atomically on every
    record/forget; a corrupt, oversized or unwritable store
    degrades to the old in-memory behaviour — this module never
    raises. Entries expire (``max_age_s``) and the map is capped
    (``max_entries``, newest kept) so a long-lived house cannot
    grow it without bound; an expired record is never returned,
    so a months-old message is not edited as if it were live.
    Without ``path`` the registry is purely in-memory, exactly
    as before (tests, ephemeral surfaces)."""

    _MAX_KEY = 512
    _MAX_ID = 256

    def __init__(self, path: str | Path | None = None, *,
                 max_entries: int = 512,
                 max_age_s: float = 30 * 86400.0,
                 clock: Callable[[], float] = time.time) -> None:
        self._lock = threading.Lock()
        self._live: dict[tuple[str, str], str] = {}
        # Which live messages carry MEDIA (a photo head): their
        # renders edit through the caption verb, not the text
        # verb (Telegram: editMessageCaption).
        self._media: dict[tuple[str, str], bool] = {}
        self._updated: dict[tuple[str, str], float] = {}
        self._path = Path(path) if path else None
        self._max_entries = max(1, int(max_entries))
        self._max_age_s = float(max_age_s)
        self._clock = clock
        if self._path is not None:
            with self._lock:
                self._load_locked()

    # -- persistence (never raises) ------------------------------
    def _fresh(self, updated: float, now: float) -> bool:
        return (math.isfinite(updated)
                and now - self._max_age_s <= updated <= now + 3600.0)

    def _prune_locked(self, now: float) -> None:
        stale = [k for k, ts in self._updated.items()
                 if not self._fresh(ts, now)]
        for k in stale:
            self._live.pop(k, None)
            self._media.pop(k, None)
            self._updated.pop(k, None)
        if len(self._live) > self._max_entries:
            newest = sorted(self._updated.items(),
                            key=lambda kv: kv[1], reverse=True)
            for k, _ts in newest[self._max_entries:]:
                self._live.pop(k, None)
                self._media.pop(k, None)
                self._updated.pop(k, None)

    def _load_locked(self) -> None:
        try:
            raw = self._path.read_bytes()  # type: ignore[union-attr]
            if len(raw) > 1_000_000:
                return
            data = json.loads(raw.decode("utf-8"))
            rows = data.get("sessions") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                return
            now = float(self._clock())
            for row in rows:
                if not isinstance(row, dict):
                    continue
                chat = str(row.get("chat") or "")
                session = str(row.get("session") or "")
                mid = str(row.get("message_id") or "")
                if (not chat or not session or not mid
                        or len(chat) > self._MAX_KEY
                        or len(session) > self._MAX_KEY
                        or len(mid) > self._MAX_ID):
                    continue
                try:
                    updated = float(row.get("updated_at") or 0.0)
                except (TypeError, ValueError):
                    continue
                if not self._fresh(updated, now):
                    continue
                key = (chat, session)
                if updated >= self._updated.get(key, -1.0):
                    self._live[key] = mid
                    self._media[key] = bool(row.get("media"))
                    self._updated[key] = updated
            self._prune_locked(now)
        except Exception as exc:  # noqa: BLE001 - degrade to memory
            _log.debug("live_session: store load failed: %s", exc)
            self._live.clear()
            self._media.clear()
            self._updated.clear()

    def _save_locked(self) -> None:
        if self._path is None:
            return
        tmp = None
        try:
            self._prune_locked(float(self._clock()))
            rows = [
                {"chat": chat, "session": session,
                 "message_id": self._live[(chat, session)],
                 "media": bool(self._media.get((chat, session))),
                 "updated_at": self._updated[(chat, session)]}
                for (chat, session) in sorted(self._live)
            ]
            payload = json.dumps(
                {"version": 1, "sessions": rows},
                ensure_ascii=False, separators=(",", ":"))
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(
                f".{self._path.name}.{os.getpid()}.tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self._path)
        except Exception as exc:  # noqa: BLE001 - degrade to memory
            _log.debug("live_session: store save failed: %s", exc)
            try:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass

    # -- registry -------------------------------------------------
    def record(self, chat_key: str, session: str, message_id: str,
               *, media: bool = False) -> None:
        chat, sess, mid = str(chat_key or ""), str(session or ""), str(message_id or "")
        if (not chat or not sess or not mid
                or len(chat) > self._MAX_KEY
                or len(sess) > self._MAX_KEY
                or len(mid) > self._MAX_ID):
            return
        with self._lock:
            key = (chat, sess)
            self._live[key] = mid
            self._media[key] = bool(media)
            self._updated[key] = float(self._clock())
            self._save_locked()

    def lookup(self, chat_key: str, session: str) -> str:
        if not chat_key or not session:
            return ""
        with self._lock:
            key = (str(chat_key), str(session))
            if not self._fresh(self._updated.get(key, 0.0),
                               float(self._clock())):
                return ""
            return self._live.get(key, "")

    def is_media(self, chat_key: str, session: str) -> bool:
        if not chat_key or not session:
            return False
        with self._lock:
            key = (str(chat_key), str(session))
            if not self._fresh(self._updated.get(key, 0.0),
                               float(self._clock())):
                return False
            return bool(self._media.get(key, False))

    def forget(self, chat_key: str, session: str) -> None:
        with self._lock:
            key = (str(chat_key), str(session))
            existed = key in self._live
            self._live.pop(key, None)
            self._media.pop(key, None)
            self._updated.pop(key, None)
            if existed:
                self._save_locked()

    def snapshot(self) -> list[dict[str, Any]]:
        """JSON-safe view of the live records (newest first)."""
        with self._lock:
            now = float(self._clock())
            return [
                {"chat": chat, "session": session,
                 "message_id": self._live[(chat, session)],
                 "media": bool(self._media.get((chat, session))),
                 "updated_at": self._updated[(chat, session)]}
                for (chat, session), ts in sorted(
                    self._updated.items(), key=lambda kv: kv[1],
                    reverse=True)
                if (chat, session) in self._live
                and self._fresh(ts, now)
            ]


def tapped_message_id(message: Any) -> str:
    """The platform id of the message this turn's button tap landed
    on, or "" when the turn was not a tap (or the surface cannot
    say). Telegram's two adapters stamp it into the synthetic
    callback message's meta; both WhatsApp bridges surface the
    tapped message as the tap message's ``reply_to`` (the button
    response's context stanza), which the caller compares against
    the recorded live message."""
    meta = getattr(message, "meta", None) or {}
    if isinstance(meta, dict):
        tapped = str(meta.get("tapped_message_id") or "")
        if tapped:
            return tapped
    return ""


def edit_target(registry: LiveSessionRegistry, message: Any,
                session: str, *, session_edit: bool) -> str:
    """The message id this session render should EDIT, or "" when
    it must go out as a fresh send. See the module docstring for
    the targeting order."""
    chat = getattr(message, "chat", None)
    chat_key = str(getattr(chat, "key", "") or "")
    if not chat_key or not session:
        return ""
    recorded = registry.lookup(chat_key, session)
    tapped = tapped_message_id(message)
    if not tapped and recorded:
        # WhatsApp shape: the tap carries no meta stamp; the
        # bridges report the tapped message as reply_to instead.
        reply_to = str(getattr(message, "reply_to", "") or "")
        if reply_to and reply_to == recorded:
            tapped = reply_to
    if tapped:
        return tapped
    if session_edit and recorded:
        return recorded
    return ""


def _edit_verdict(result: Any) -> bool:
    """One success rule across the adapters' edit shapes: the Bot
    API adapter returns the API dict (None on ANY failure, its
    documented contract); the userbot and WhatsApp adapters return
    verdict dicts carrying ``ok``."""
    if result is None:
        return False
    if isinstance(result, dict) and "ok" in result:
        return bool(result.get("ok"))
    return True


def edit_session_message(adapter: Any, chat: Any, message_id: str,
                         text: str, *, buttons: Any = None,
                         parse_mode: str = "", media: bool = False,
                         origin_command: str = "",
                         ) -> bool:
    """Edit one live session message through whichever edit verb
    the surface's adapter exposes. Returns True only when the
    edit landed. Never raises.

    The verb shapes differ per surface and each is called in its
    own grammar: Telegram's adapters take the declared buttons
    (their edits swap the keyboard with the text); WhatsApp's
    adapter takes them too since the buttons completion (its
    bridges rebuild the replacement inside the edit wrap — the
    parameter is passed because the verb declares it, detected
    by signature like every other surface); the Bot API adapter
    additionally takes the send's parse mode so the edited
    render formats exactly like the send it replaces.

    A MEDIA live message (``media=True`` — it was sent as a
    photo with the render in its caption) edits through the
    adapter's caption verb instead; a surface whose adapter
    has no caption verb reports False and the caller falls
    back to a fresh send.
    """
    verb = None
    if media:
        verb = getattr(adapter, "edit_caption", None)
        if not callable(verb):
            return False
    else:
        verb = getattr(adapter, "edit_message", None)
    if not callable(verb) or not message_id:
        return False
    try:
        params = inspect.signature(verb).parameters
    except (TypeError, ValueError):  # pragma: no cover - exotic verb
        params = {}
    kwargs: dict[str, Any] = {}
    if "buttons" in params and buttons is not None:
        kwargs["buttons"] = buttons
    if "parse_mode" in params and parse_mode:
        kwargs["parse_mode"] = parse_mode
    # The origin command the edit answers: an edit with no authored
    # buttons derives its keyboard from it (the same derivation a
    # fresh send runs) instead of landing keyboardless. A caller
    # that passes no origin leaves the adapter to fall back to its
    # own tracked origin.
    if "origin_command" in params and origin_command:
        kwargs["origin_command"] = origin_command
    try:
        result = verb(chat, str(message_id), text, **kwargs)
    except TypeError:
        # A verb whose real shape differs from its signature's
        # promise: one honest retry in the minimal grammar.
        try:
            result = verb(chat, str(message_id), text)
        except Exception as exc:  # noqa: BLE001 - degrade to send
            _log.debug("live_session: edit retry failed: %s", exc)
            return False
    except Exception as exc:  # noqa: BLE001 - degrade to send
        _log.debug("live_session: edit failed: %s", exc)
        return False
    return _edit_verdict(result)
