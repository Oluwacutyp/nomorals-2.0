"""Telegram adapter — userbot style, full control.

This drives a real user account over MTProto (Telethon), which is what gives
the "full control" the companion needs: read and send in DMs, groups, and
channels, reply to specific messages, download media, and (when the account
has permission) post into channels.

Operational notes that matter:

* **First run is interactive.** ``client.start()`` asks for the phone number,
  login code, and 2FA password on the console. After that the session file
  (``*.session``) is the credential — treat it like a password and keep it
  out of any repo that gets backed up to git.
* **Userbot accounts can be limited by Telegram** if they behave bot-like at
  scale. The gateway's per-platform rate limit and the autonomy agent's caps
  exist for this reason.
* **Talking to yourself works.** The owner can message the companion by
  texting their own account (Saved Messages): outgoing messages in the
  self-chat are treated as inbound from the owner. Every other outgoing
  message is ignored, and messages this adapter sent itself are filtered by
  id so replies never re-trigger replies (loop guard).
* Everything async lives inside ``run()`` on this adapter's own thread.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ...core.errors import ValidationError
from ...core.http import tls_cafile
from ...core.limits import cap_value, register_cap
from ...core.logging_setup import get_logger, scrub_secrets
from ...core.text import safe_filename
from .action_schema import BUTTON_STYLES
from .base import ChatAdapter, ChatKind, ChatMessage, ChatRef, IncomingHandler, MediaRef, SendResult, contact_shape_error, location_shape_error, search_shape_error
from .platform_limits import for_platform
from .failures import record_failure
from .live_edit import LiveEditQueue
from .notification_ledger import redact_phones


def _is_entity_parse_error(exc: BaseException) -> bool:
    """True when a send failure is the API rejecting the *formatting*.

    The Bot API answers malformed entities with ``Bad Request: can't
    parse entities: …``. The adapters retry such a send once as PLAIN
    text rather than losing the message — a formatting failure must
    never eat an alert (F1). Deliberately narrow: peer-resolution
    errors ("Cannot find any entity corresponding to…") are about the
    *chat*, not the markup, and must not trigger the fallback.
    """
    s = str(exc or "").lower()
    if "corresponding to" in s:
        return False
    return ("can't parse entities" in s
            or "can not parse entities" in s
            or "cannot parse entities" in s
            or "parse entities" in s
            or "entity offset" in s)


def _utf16_len(text: str) -> int:
    """Length in UTF-16 code units — the Bot API's entity offset
    unit. An astral glyph (most emoji) is TWO units; counting code
    points instead is the classic broken offset."""
    return len(str(text).encode("utf-16-le")) // 2


def _is_custom_emoji_refusal(exc: BaseException) -> bool:
    """True when the API refused over the custom emoji themselves
    (the eligibility gate: owner Premium / Fragment usernames) —
    the refusal text names custom emoji, the button icon field,
    or the button style. The send ladder retries past exactly
    this, never past any other failure."""
    s = str(exc or "").lower()
    return ("custom_emoji" in s or "custom emoji" in s
            or "icon_custom_emoji" in s or "button style" in s)


def _keyboard_has_rich(markup: dict[str, Any]) -> bool:
    """True when an inline-keyboard markup carries a rich field
    (``style`` / ``icon_custom_emoji_id``) on any button."""
    if not isinstance(markup, dict):
        return False
    rows = markup.get("inline_keyboard") or []
    return any("style" in button or "icon_custom_emoji_id" in button
               for row in rows for button in row)


def _plain_keyboard(markup: dict[str, Any]) -> dict[str, Any]:
    """The same inline keyboard with every rich field stripped —
    the twin a refused rich send retries with."""
    rows = [[{key: value for key, value in button.items()
              if key not in ("style", "icon_custom_emoji_id")}
             for button in row]
            for row in (markup.get("inline_keyboard") or [])]
    return {"inline_keyboard": rows}


def _plain_reply_keyboard(markup: dict[str, Any]) -> dict[str, Any]:
    """The same reply keyboard with every rich field stripped —
    the twin a refused rich reply-keyboard send retries with."""
    rows = [[{key: value for key, value in cell.items()
              if key not in ("style", "icon_custom_emoji_id")}
             for cell in row]
            for row in (markup.get("keyboard") or [])]
    out = dict(markup)
    out["keyboard"] = rows
    return out


#: Bot API HTML tags the gateway can emit, mapped to the entity
#: type they become when a chunk is converted to the entities
#: form (see :func:`telegram_html_to_entities`). Tags Telegram
#: HTML does not know are dropped with their inner text kept.
_HTML_ENTITY_TAGS = {
    "b": "bold", "strong": "bold",
    "i": "italic", "em": "italic",
    "u": "underline", "ins": "underline",
    "s": "strikethrough", "strike": "strikethrough",
    "del": "strikethrough",
    "code": "code", "pre": "pre",
    "tg-spoiler": "spoiler", "blockquote": "blockquote",
}


class _HTMLToEntitiesParser(HTMLParser):
    """One pass over a Bot API HTML chunk: plain text + entities.

    Offsets/lengths are UTF-16 code units (the Bot API's unit).
    An unclosed tag runs to the end of the chunk; a stray end tag
    is ignored; unknown tags are dropped with their inner text
    kept. ``<br>`` is a newline. Never raises on malformed input
    — a chunk that will not parse cleanly is what the plain
    fallback is for.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.plain: list[str] = []
        self.entities: list[dict[str, Any]] = []
        self._open: list[tuple[str, int, dict[str, Any]]] = []

    def _pos(self) -> int:
        return _utf16_len("".join(self.plain))

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "br":
            self.plain.append("\n")
            return
        if tag == "a":
            href = ""
            for name, value in attrs:
                if name == "href" and value:
                    href = str(value)
            if href:
                self._open.append(
                    ("text_link", self._pos(), {"url": href}))
            return
        kind = _HTML_ENTITY_TAGS.get(tag)
        if kind is None:
            return
        extra: dict[str, Any] = {}
        if kind == "pre":
            for name, value in attrs:
                if name == "language" and value:
                    extra["language"] = str(value)
        self._open.append((kind, self._pos(), extra))

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        if tag == "br":
            self.plain.append("\n")

    def handle_data(self, data: str) -> None:
        self.plain.append(data)

    def handle_endtag(self, tag: str) -> None:
        kind = "text_link" if tag == "a" \
            else _HTML_ENTITY_TAGS.get(tag)
        if kind is None:
            return
        for j in range(len(self._open) - 1, -1, -1):
            if self._open[j][0] == kind:
                _, start, extra = self._open.pop(j)
                length = self._pos() - start
                if length > 0:
                    entity = {"type": kind, "offset": start,
                              "length": length}
                    entity.update(extra)
                    self.entities.append(entity)
                return

    def close(self) -> None:
        super().close()
        end = self._pos()
        for kind, start, extra in self._open:
            if end > start:
                entity = {"type": kind, "offset": start,
                          "length": end - start}
                entity.update(extra)
                self.entities.append(entity)
        self._open = []


def telegram_html_to_entities(
        text: str) -> tuple[str, list[dict[str, Any]]]:
    """A Bot API HTML chunk -> ``(plain text, entities)``.

    The entities form is what a send carries INSTEAD of
    ``parse_mode``: the Bot API takes one or the other, never
    both. The weaver merges custom-emoji entities into the list
    this returns, so an HTML reply animates exactly like a plain
    one. Pure: same input, same output, no I/O.
    """
    parser = _HTMLToEntitiesParser()
    try:
        parser.feed(str(text or ""))
        parser.close()
    except Exception as exc:  # noqa: BLE001 - malformed HTML degrades
        record_failure("telegram.html_to_entities", exc)
        from .platforms import strip_html

        return strip_html(text), []
    entities = sorted(parser.entities,
                      key=lambda e: (int(e["offset"]), int(e["length"]),
                                     str(e["type"])))
    return "".join(parser.plain), entities


__all__ = ["TelegramAdapter", "TelegramBotAdapter",
           "telegram_html_to_entities",
           "SLOWMODE_ALLOWED_S"]

#: The slow-mode delays Telegram accepts (TDLib doc for the same
#: setting; MTProto answers anything else with SECONDS_INVALID):
#: 0 disables, the rest are the client-offered steps.
SLOWMODE_ALLOWED_S = (0, 5, 10, 30, 60, 300, 900, 3600)

_log = get_logger(__name__)

def _flood_wait_seconds(exc: BaseException) -> int:
    """Telegram's native rate-limit signal, duck-typed.

    Telethon raises ``errors.FloodWaitError`` with a ``.seconds`` attr;
    the Bot API answers HTTP 429 with ``parameters.retry_after``. This
    helper reads either, so the retry logic doesn't import Telethon at
    module level (optional dependency). 0 = not a rate-limit signal.
    """
    try:
        seconds = int(getattr(exc, "seconds", 0) or 0)
        if seconds > 0 and "flood" in type(exc).__name__.lower():
            return seconds
    except (TypeError, ValueError) as _exc:
        record_failure("telegram._flood_wait_seconds", _exc)
    try:
        status = int(getattr(exc, "status", 0) or 0)
        if status == 429:
            return int((getattr(exc, "parameters", None) or {}).get("retry_after", 0) or 0)
    except (TypeError, ValueError) as exc:
        record_failure('telegram._flood_wait_seconds', exc)
    return 0


#: Inbound media size cap (slice 34): ``NM_CHAT_MEDIA_MAX_MB`` —
#: largest inbound media file downloaded, in MiB. Default 20.0
#: (ChatSettings.media_max_mb — the env knob's default); 0 = no
#: cap (media_download_allowed() below is truthiness-guarded). The
#: module constant is the import-time value; media_max_mb_live()
#: re-reads env at call time when set, so the knob takes effect
#: without a restart (the parties freeze-fix pattern, slice 33).
#: When the env knob is unset, the adapter's configured value
#: applies. Slice 35 unified the direct-construction defaults to
#: 20.0 (TelegramBotAdapter / TwoBotConfig were 25.0, predating the
#: settings path) — every path now agrees on the settings default.
CHAT_MEDIA_MAX_MB = register_cap(
    "NM_CHAT_MEDIA_MAX_MB", 20.0, area="social",
    what="largest inbound media file downloaded, in MiB (0 = no cap)",
    protective=True)


def media_max_mb_live(fallback: float = 20.0) -> float:
    """Live media cap: env wins when set, else the adapter's value."""
    if "NM_CHAT_MEDIA_MAX_MB" in os.environ:
        return float(cap_value("NM_CHAT_MEDIA_MAX_MB", 20.0) or 0.0)
    return float(fallback)


def media_download_allowed(kind: str, doc_size: int, media_in_groups: bool, media_max_mb: float) -> bool:
    """Pure gate for inbound media downloads (unit-testable without Telethon).

    Groups flood media (spam groups post a photo every few seconds), so group
    downloads are opt-in; oversized files are always skipped (0 = no cap).
    """
    if kind == ChatKind.GROUP and not media_in_groups:
        return False
    if media_max_mb > 0 and doc_size > media_max_mb * 1024 * 1024:
        return False
    return True


def _intake_scan(adapter: Any, path: str) -> str:
    """Scan a just-downloaded chat attachment; return the path, or \"\"
    when it was blocked.

    Infected files are quarantined (moved out of reach) and the caller
    treats the download as absent — the attachment never reaches the
    pipeline. Unknown files pass with a warning (see
    ``core.antivirus.check_intake``: blocking every unverified file on
    an engine-less box would break all media intake). Fail-open: a
    scanner fault never breaks chat. The quarantine dir is the
    adapter's explicit one when set, else ``<media_dir>/quarantine``.
    """
    try:
        from ...core.antivirus import check_intake

        qdir = getattr(adapter, "quarantine_dir", None)
        if qdir:
            qdir = Path(str(qdir))
        else:
            try:
                qdir = Path(adapter.media_dir) / "quarantine"
            except Exception:  # noqa: BLE001 - no media dir, no quarantine
                qdir = None
        ok, _verdict = check_intake(path, quarantine_dir=qdir)
        return str(path) if ok else ""
    except Exception:  # noqa: BLE001 - intake scan never breaks chat
        return str(path)


def _safe_ts(value: Any) -> float:
    """Coerce an external ``date`` field to a float timestamp.

    Telegram sends a Unix int, but a malformed / forged update can carry
    a string, list, or null — ``float(...)`` on those raises. Fall back
    to now so one bad timestamp never drops the message.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return time.time()


_MIME_HINTS = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".mp4": "video/mp4",
    ".mkv": "video/x-matroska", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
    # Voice-note / audio formats (Telegram voice notes are .ogg Opus;
    # WhatsApp/iOS/Android recorders send .opus/.m4a/.wav/.aac/.amr):
    ".m4a": "audio/mp4", ".opus": "audio/opus", ".oga": "audio/ogg",
    ".wav": "audio/wav", ".aac": "audio/aac", ".flac": "audio/flac",
    ".amr": "audio/amr", ".3gp": "audio/3gpp",
    ".aiff": "audio/aiff", ".aif": "audio/aiff",
    ".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    # An animated custom emoji (.tgs) is gzipped Lottie JSON.
    ".tgs": "application/gzip",
}


def _mime_for(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return _MIME_HINTS.get(ext, "application/octet-stream")


def _mime_for_download(path: str, doc_mime: str = "") -> str:
    """MIME for a downloaded file: the extension map first, then the
    Telegram document's own ``mime_type`` for extension-less downloads
    (the common MTProto case — Telethon returns a bare name, which
    otherwise lands as ``application/octet-stream`` and fails every
    STT check even though Telegram told us it's audio)."""
    mime = _mime_for(path)
    if mime == "application/octet-stream" and doc_mime:
        mime = doc_mime.lower()
    return mime


def _kind_for_mime(mime: str) -> str:
    """MediaRef kind from a MIME type: audio stays audio so the STT
    checks (``kind in ("audio", "voice")`` or ``mime.startswith("audio")``)
    match. Previously every non-image download became ``"file"`` and
    voice notes only survived via their mime — which the narrow MIME
    map usually got wrong."""
    mime = (mime or "").lower()
    if mime.startswith("audio"):
        return "audio"
    if mime.startswith("image"):
        return "image"
    if mime.startswith("video"):
        return "video"
    return "file"


def _kind_for(entity: Any) -> str:
    if getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False):
        return ChatKind.GROUP
    if getattr(entity, "channel", False) and not getattr(entity, "megagroup", False):
        return ChatKind.CHANNEL
    return ChatKind.DM


def _event_kind_override(kind: str, event: Any) -> str:
    """Force group/channel classification when the event says so.

    Basic groups (Telethon ``Chat``, not ``Channel``) resolved via a
    fallback carry no ``megagroup``/``channel`` flags, so :func:`_kind_for`
    defaults them to DM. Trust the event: if Telegram says it's a group,
    it's a group. Without this, a basic group like ``-5223197263`` was
    delivered as DM ``5223197263`` and every reply left the group.
    """
    if kind != ChatKind.DM:
        return kind
    if bool(getattr(event, "is_group", False)):
        _log.debug(
            "telegram: event.is_group=True but entity has no group flags — "
            "forcing kind=group"
        )
        return ChatKind.GROUP
    if bool(getattr(event, "is_channel", False)):
        _log.debug(
            "telegram: event.is_channel=True but entity has no channel flags — "
            "forcing kind=channel"
        )
        return ChatKind.CHANNEL
    return kind


def _canonical_chat_id(orig_chat_id: str, entity_id: str, kind: str) -> str:
    """Canonical chat id after entity resolution.

    Basic groups: Telethon ``Chat`` entities carry the positive id, but the
    real Telegram id is negative (``-5223197263``). Preserve the minus so
    routing, replies, and the allowlist target the group — not a phantom DM.

    Supergroups are unaffected and keep the existing positive-id convention:
    ``-100…`` lstrips to ``100…``, which never equals the entity id.
    """
    orig = (orig_chat_id or "").strip()
    if orig.startswith("-") and entity_id == orig.lstrip("-") and kind != ChatKind.DM:
        return orig
    return entity_id


def _sender_entity_matches(sender_entity: Any, event_sender_id: Any) -> bool:
    """True when ``event.sender`` really is the message's author.

    Telethon can populate ``event.sender`` with the GROUP/CHANNEL entity
    instead of the human sender (channels, channel-like supergroups where
    the post's author isn't a resolvable user). The numeric
    ``event.sender_id`` is authoritative for the human author; if the
    entity's id disagrees with it, the entity is the group itself and
    must not be used — it would set ``sender_id``/``sender_name`` to the
    group's id/title (e.g. entity.id=5223197263 vs
    event.sender_id=7541672134 → "xauusd_sentinel_signal" as the player
    name) and corrupt downstream identity lookups.

    Returns True (trust the entity) when there is no positive numeric
    ``event.sender_id`` to cross-check against — e.g. channel posts,
    whose sender id is the channel itself (negative), carry no human
    author to fall back to.
    """
    if sender_entity is None:
        return False
    evt_sender_id = str(event_sender_id or "")
    if not evt_sender_id.isdigit():
        return True
    ent_id = str(getattr(sender_entity, "id", "") or "")
    return not ent_id or ent_id == evt_sender_id


_MISS = object()  # negative-cache sentinel: "looked up, not found"


class EntityCache:
    """TTL entity cache with multi-key indexing, negative caching, and stats.

    One Telegram entity is reachable under several keys — numeric id
    (``7541672134``), ``@username``, phone digits — and every one of them
    is indexed, so a later lookup under any form is a cache hit instead
    of another MTProto round-trip.

    Failures are cached too (short TTL): a privacy-locked user that
    ``get_entity`` can't resolve won't be re-probed on every inbound
    message — the negative entry expires after ``negative_ttl`` so a
    later retry can still succeed (e.g. after the dialog pre-fetch).

    Thread-safe; oldest-first eviction past ``max_entries``.
    """

    def __init__(self, max_entries: int = 2000, ttl: float = 3600.0,
                 negative_ttl: float = 300.0) -> None:
        import threading
        self._lock = threading.Lock()
        self._max = max(1, int(max_entries))
        self._ttl = float(ttl)
        self._negative_ttl = float(negative_ttl)
        # primary key -> [value, expires_at, [alias keys...]]
        self._data: dict[str, list] = {}
        # alias key -> primary key
        self._aliases: dict[str, str] = {}
        # insertion order for oldest-first eviction
        self._order: list[str] = []
        self.hits = 0
        self.misses = 0
        self.sets = 0
        self.evictions = 0
        self.neg_hits = 0
        self.lookups = 0
        self.total_lookup_s = 0.0
        self.slow_lookups = 0  # > 0.5s

    # -- dict-compatible surface (existing call sites / tests) --------------
    def __len__(self) -> int:
        now = time.monotonic()
        with self._lock:
            return sum(1 for v in self._data.values() if v[0] is not _MISS and v[1] > now)

    def __contains__(self, key: object) -> bool:
        return self.get(key) is not None

    # -- core ----------------------------------------------------------------
    @staticmethod
    def _norm(key: object) -> str:
        return str(key or "").strip()

    def _primary(self, key: str) -> str:
        return self._aliases.get(key, key)

    def get(self, key: object) -> Any:
        """Return the cached entity, or None. Negative entries -> None."""
        k = self._norm(key)
        if not k:
            return None
        now = time.monotonic()
        with self._lock:
            pk = self._primary(k)
            row = self._data.get(pk)
            if row is None:
                return None
            value, expires, _aliases = row
            if expires <= now:
                self._drop_locked(pk)
                return None
            if value is _MISS:
                return None
            return value

    def is_negative(self, key: object) -> bool:
        """True if this key recently failed to resolve (don't re-probe yet)."""
        k = self._norm(key)
        if not k:
            return False
        now = time.monotonic()
        with self._lock:
            pk = self._primary(k)
            row = self._data.get(pk)
            if row is None:
                return False
            value, expires, _aliases = row
            if expires <= now:
                self._drop_locked(pk)
                return False
            return value is _MISS

    def set(self, key: object, value: Any, aliases: list[str] | None = None,
            ttl: float | None = None) -> None:
        """Store an entity under ``key`` plus optional alias keys."""
        k = self._norm(key)
        if not k or value is None:
            return
        now = time.monotonic()
        expires = now + (self._ttl if ttl is None else float(ttl))
        alias_keys = [self._norm(a) for a in (aliases or [])]
        alias_keys = [a for a in alias_keys if a and a != k]
        with self._lock:
            # don't let an alias hijack an existing primary entry
            if k in self._aliases and self._aliases[k] != k:
                old_pk = self._aliases[k]
                self._drop_locked(old_pk)
            self._data[k] = [value, expires, alias_keys]
            for a in alias_keys:
                # never overwrite a primary entry with an alias pointer
                if a not in self._data:
                    self._aliases[a] = k
                elif self._aliases.get(a, a) == a and a != k:
                    # alias collides with another primary: keep the primary
                    pass
                else:
                    self._aliases[a] = k
            if k not in self._order:
                self._order.append(k)
            self.sets += 1
            self._evict_locked()

    def set_negative(self, key: object) -> None:
        """Remember that ``key`` failed to resolve (short TTL)."""
        k = self._norm(key)
        if not k:
            return
        now = time.monotonic()
        with self._lock:
            pk = self._primary(k)
            # don't overwrite a good entry with a failure
            row = self._data.get(pk)
            if row is not None and row[0] is not _MISS and row[1] > now:
                return
            self._data[pk] = [_MISS, now + self._negative_ttl, []]
            if pk not in self._order:
                self._order.append(pk)

    def record_lookup(self, duration_s: float, hit: bool) -> None:
        with self._lock:
            self.lookups += 1
            self.total_lookup_s += duration_s
            if hit:
                self.hits += 1
            else:
                self.misses += 1
            if duration_s > 0.5:
                self.slow_lookups += 1

    def stats(self) -> dict[str, Any]:
        with self._lock:
            live = sum(1 for v in self._data.values()
                       if v[0] is not _MISS and v[1] > time.monotonic())
            avg = self.total_lookup_s / self.lookups if self.lookups else 0.0
            return {
                "entries": live,
                "max_entries": self._max,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": self.hits / (self.hits + self.misses) if (self.hits + self.misses) else 0.0,
                "sets": self.sets,
                "evictions": self.evictions,
                "neg_hits": self.neg_hits,
                "lookups": self.lookups,
                "avg_lookup_s": round(avg, 4),
                "slow_lookups": self.slow_lookups,
            }

    def _drop_locked(self, pk: str) -> None:
        row = self._data.pop(pk, None)
        if row is not None:
            for a in row[2]:
                if self._aliases.get(a) == pk:
                    self._aliases.pop(a, None)
        # also drop alias->pk pointers pointing at pk
        for a in [a for a, p in self._aliases.items() if p == pk]:
            self._aliases.pop(a, None)
        if pk in self._order:
            self._order.remove(pk)

    def _evict_locked(self) -> None:
        while len(self._data) > self._max and self._order:
            oldest = self._order[0]
            self._drop_locked(oldest)
            self.evictions += 1


def _entity_aliases(entity: Any) -> list[str]:
    """All cache keys one entity answers to: id, @username, phone digits."""
    out: list[str] = []
    try:
        eid = getattr(entity, "id", None)
        if eid:
            out.append(str(eid))
        for attr in ("user_id", "chat_id", "channel_id"):
            v = getattr(entity, attr, None)
            if v:
                out.append(str(v))
                break
        uname = getattr(entity, "username", None)
        if uname:
            out.append("@" + str(uname).strip().lstrip("@").lower())
        phone = getattr(entity, "phone", None)
        if phone:
            digits = re.sub(r"\D", "", str(phone))
            if digits:
                out.append("tel:" + digits)
    except Exception as exc:  # noqa: BLE001 - alias extraction is best-effort
        _log.debug("telegram: entity alias extraction failed: %s", exc)
    # de-dupe, preserve order
    seen: set[str] = set()
    return [k for k in out if k and not (k in seen or seen.add(k))]


#: Telethon last-seen classes → the cleanup scan's status kinds.
_USER_STATUS_KINDS = {
    "UserStatusOnline": "online",
    "UserStatusOffline": "offline",
    "UserStatusRecently": "recently",
    "UserStatusLastWeek": "last_week",
    "UserStatusLastMonth": "last_month",
    "UserStatusEmpty": "unknown",
}


def _user_status_fields(user: Any) -> dict[str, Any]:
    """One MTProto user's last-seen evidence for the cleanup
    scan: the class (``status_kind``) and, when Telegram shows
    the exact moment (UserStatusOffline), its unix stamp
    (``was_online``).  Privacy-hidden last-seen reads as
    ``unknown`` with no stamp — the scan abstains on those
    members rather than guessing."""
    status = getattr(user, "status", None)
    kind = _USER_STATUS_KINDS.get(
        type(status).__name__ if status is not None else "",
        "unknown")
    was_online: float | None = None
    if kind == "offline":
        raw = getattr(status, "was_online", None)
        try:
            was_online = float(raw.timestamp()) \
                if raw is not None else None
        except (AttributeError, TypeError, ValueError):
            was_online = None
    return {"status_kind": kind, "was_online": was_online}


def _member_row(user: Any) -> dict[str, Any]:
    """One MTProto user → the member row the roster reads
    share (member list, name search, contact list): id,
    display name, handle, the phone number WHEN Telegram
    shows one (visibility is per-user privacy, so "" for
    most members — never a Telegram id dressed up as a
    number), the bot/deleted flags, and the last-seen
    evidence. Shared by _members_coro and the lookup's
    name fan-out so both read the same shape."""
    return {
        "id": str(getattr(user, "id", "")),
        "name": " ".join(filter(None, [
            getattr(user, "first_name", ""),
            getattr(user, "last_name", "")])).strip(),
        "username": getattr(user, "username", "") or "",
        "phone": str(getattr(user, "phone", "") or ""),
        "bot": bool(getattr(user, "bot", False)),
        "deleted": bool(getattr(user, "deleted", False)),
        **_user_status_fields(user),
    }


#: /privacy on the personal Telegram surface (parity G5,
#: census bundle #8): the owner-facing category names —
#: chatops.TG_PRIVACY_CATEGORIES carries the same keys, and a
#: pin holds the two sets equal — mapped to the Telethon
#: InputPrivacyKey class names that carry them on the wire.
#: Resolved by name at call time so this module keeps its
#: lazy-Telethon discipline (no import at module load).
TG_PRIVACY_KEY_NAMES: dict[str, str] = {
    "lastseen": "InputPrivacyKeyStatusTimestamp",
    "profile": "InputPrivacyKeyProfilePhoto",
    "about": "InputPrivacyKeyAbout",
    "phone": "InputPrivacyKeyPhoneNumber",
    "groupadd": "InputPrivacyKeyChatInvite",
    "calls": "InputPrivacyKeyPhoneCall",
    "p2p": "InputPrivacyKeyPhoneP2P",
    "forwards": "InputPrivacyKeyForwards",
    "voice": "InputPrivacyKeyVoiceMessages",
    "birthday": "InputPrivacyKeyBirthday",
}


def _tg_privacy_word(rule_names: list[str]) -> str:
    """One privacy category's landed rule list, in words.

    The shared vocabulary (chatops.PRIVACY_VALUE_WORDS) where
    the rule list honestly IS one of its words — all /
    contacts / none / contact_blacklist / contact_allowlist.
    Telegram rule shapes with no shared word (close friends,
    premium, chat-member lists, per-person exceptions beyond
    the contacts-except shape) come back as NAMED labels
    instead: the read names what the account actually has,
    never squeezes it into a word it is not."""
    names = [str(n or "") for n in rule_names]
    if not names:
        return "not set — Telegram's default applies"
    if "PrivacyValueAllowCloseFriends" in names:
        return ("close friends only (a Telegram-only rule — "
                "no shared word for it)")
    if "PrivacyValueAllowPremium" in names:
        return ("premium users (a Telegram-only rule — "
                "no shared word for it)")
    if any("ChatParticipants" in n for n in names):
        return ("members of specific chats (a Telegram-only "
                "rule — no shared word for it)")
    present = set(names)
    if present == {"PrivacyValueAllowAll"}:
        return "all"
    if present == {"PrivacyValueAllowContacts"}:
        return "contacts"
    if present == {"PrivacyValueDisallowAll"}:
        return "none"
    if present == {"PrivacyValueAllowContacts",
                   "PrivacyValueDisallowUsers"}:
        return "contact_blacklist"
    if present == {"PrivacyValueAllowUsers"}:
        return "contact_allowlist"
    if present == {"PrivacyValueAllowAll",
                   "PrivacyValueDisallowUsers"}:
        return ("everyone except specific people "
                "(a Telegram-only rule — no shared word for it)")
    if "PrivacyValueDisallowContacts" in present:
        return ("everyone except contacts (a Telegram-only "
                "rule — no shared word for it)")
    if any(n.endswith("AllowBots") or n.endswith("DisallowBots")
           for n in names):
        return ("a rule list shaped around bots "
                "(a Telegram-only shape — no shared word for it)")
    return ("a custom rule list (a Telegram shape with no "
            "shared word for it)")


def _shape_full_user(full: Any, photo_count: int | None = None
                     ) -> dict[str, Any] | None:
    """One Telethon GetFullUser response → the member-intel
    dossier dict (the shape TelegramAdapter.user_full has
    always returned). Shared with the bot-token MTProto
    session so both spines render the same dossier from the
    same fields. Every field is read off the MTProto objects
    with getattr, so an older layer that lacks a field leaves
    it absent instead of crashing the read. ``photo_count``
    rides in from the caller (it is a second call); None when
    the caller could not read it — never 0 dressed up as "no
    photos". Never raises."""
    full_user = getattr(full, "full_user", None)
    user = getattr(full_user, "user", None)
    if user is None:
        users = getattr(full, "users", None) or []
        user = users[0] if users else None
    if user is None:
        return None
    first = str(getattr(user, "first_name", "") or "")
    last = str(getattr(user, "last_name", "") or "")
    out: dict[str, Any] = {
        "id": str(getattr(user, "id", "") or ""),
        "username": str(getattr(user, "username", "") or ""),
        "name": " ".join(p for p in (first, last) if p),
        "phone": getattr(user, "phone", None) or None,
        "bot": bool(getattr(user, "bot", False)),
        "premium": bool(getattr(user, "premium", False)),
        "verified": bool(getattr(user, "verified", False)),
        "scam": bool(getattr(user, "scam", False)),
        "fake": bool(getattr(user, "fake", False)),
        "restricted": bool(getattr(user, "restricted", False)),
        "support": bool(getattr(user, "support", False)),
        "contact": bool(getattr(user, "contact", False)),
        "mutual_contact": bool(getattr(user, "mutual_contact",
                                        False)),
        "deleted": bool(getattr(user, "deleted", False)),
        "lang_code": str(getattr(user, "lang_code", "") or ""),
        "about": str(getattr(full_user, "about", "") or ""),
        "common_chats_count": getattr(
            full_user, "common_chats_count", None),
    }
    # Every username the account holds: the primary plus any
    # collectible (fragment) usernames, active only. An
    # account with none keeps just the primary field.
    extra: list[str] = []
    for entry in getattr(user, "usernames", None) or []:
        handle = str(getattr(entry, "username", "") or "")
        if handle and getattr(entry, "active", True):
            extra.append(handle)
    out["usernames"] = extra
    # The profile photo: presence + id + the DC that serves
    # it, straight off the full-user object.
    photo = getattr(full_user, "profile_photo", None)
    out["has_photo"] = photo is not None
    out["photo_id"] = str(getattr(photo, "id", "") or "") \
        if photo is not None else ""
    out["photo_dc"] = getattr(photo, "dc_id", None) \
        if photo is not None else None
    # Last seen / online: the User.status object carries it —
    # online now, a was_online stamp for offline, or
    # Telegram's own coarse buckets (recently, last week,
    # last month). No stamp is ever invented.
    status = getattr(user, "status", None)
    kind = type(status).__name__ if status is not None else ""
    out["status_kind"] = {
        "UserStatusOnline": "online",
        "UserStatusOffline": "offline",
        "UserStatusRecently": "recently",
        "UserStatusLastWeek": "last_week",
        "UserStatusLastMonth": "last_month",
        "UserStatusEmpty": "",
    }.get(kind, "")
    was = getattr(status, "was_online", None) \
        if status is not None else None
    try:
        out["last_seen_ts"] = float(was.timestamp()) \
            if was is not None else None
    except Exception:  # noqa: BLE001 - no stamp, no field
        out["last_seen_ts"] = None
    # The linked personal channel, when the account has one:
    # the id off the full user, the title off the chats the
    # same response already carries.
    channel_id = getattr(full_user, "personal_channel_id", None)
    out["personal_channel_id"] = (
        str(channel_id) if channel_id else "")
    title = ""
    if channel_id:
        for chat in getattr(full, "chats", None) or []:
            if str(getattr(chat, "id", "") or "") == \
                    str(channel_id):
                title = str(getattr(chat, "title", "") or "")
                break
    out["personal_channel_title"] = title
    out["photo_count"] = photo_count
    return out


def _tg_sender_name(sender: Any) -> str:
    """Display name from a cached Telethon sender entity —
    first + last name, else the @username, else blank.  Pure
    attribute reads: a name that isn't cached stays blank
    (the export falls back to the sender id) and no fetch is
    ever triggered for a history row."""
    if sender is None:
        return ""
    first = str(getattr(sender, "first_name", "") or "").strip()
    last = str(getattr(sender, "last_name", "") or "").strip()
    name = f"{first} {last}".strip()
    if name:
        return name
    return str(getattr(sender, "username", "") or "").strip()


class TelegramAdapter(ChatAdapter):
    """A Telethon userbot: full account control over MTProto."""

    name = "telegram"

    def __init__(
        self,
        *,
        api_id: int | str,
        api_hash: str,
        session_path: str = "data/telegram.session",
        chat_allow: str = "",
        media_dir: str = "data/media/telegram",
        media_in_groups: bool = False,
        media_max_mb: float = 20.0,
        threads_enabled: bool = True,
        companion_bot_id: int | str | None = None,
        companion_bot_ids: Any = None,
        flood_max_wait_s: float = 300.0,
        # Where infected chat attachments go (quarantined by the intake
        # scan). None → <media_dir>/quarantine.
        quarantine_dir: str | None = None,
    ) -> None:
        super().__init__(media_dir=media_dir)
        self.quarantine_dir = quarantine_dir
        self.media_in_groups = bool(media_in_groups)
        self.media_max_mb = float(media_max_mb)
        # Telegram flood waits: how long a send retry will honor (per
        # retry). Larger waits fail fast instead of parking the send
        # thread — the gateway/outbound caller can retry later.
        self.flood_max_wait_s = max(1.0, float(flood_max_wait_s))
        # IDs of the companion BotFather bots (if any). The bots' messages
        # arrive at this userbot as incoming — without this, the
        # _sender_is_bot guard relies solely on Telethon's .bot flag,
        # which isn't always populated (unresolved senders, certain
        # chat types). An explicit ID match is bulletproof.
        # ``companion_bot_id`` (singular) is kept for back-compat: it is
        # folded into the set below. New code passes ``companion_bot_ids``
        # with BOTH bot IDs — the userbot must never reply to either bot.
        _ids: set[int] = set()
        _raw_ids: Any = companion_bot_ids
        if _raw_ids is None:
            _raw_ids = ()
        elif isinstance(_raw_ids, (str, int)):
            _raw_ids = (_raw_ids,)
        for _cand in _raw_ids:
            try:
                if _cand:
                    _ids.add(int(_cand))
            except (TypeError, ValueError) as exc:
                record_failure('telegram.TelegramAdapter.__init__', exc)
        try:
            if companion_bot_id:
                _ids.add(int(companion_bot_id))
        except (TypeError, ValueError) as exc:
            record_failure('telegram.TelegramAdapter.__init__#2', exc)
        self._companion_bot_ids: frozenset[int] = frozenset(_ids)
        # Singular back-compat view: the first (lowest) id, or None.
        self._companion_bot_id: int | None = min(_ids) if _ids else None
        try:
            self.api_id = int(api_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("telegram api_id must be an integer", field="api_id") from exc
        self.threads_enabled = bool(threads_enabled)
        self.api_hash = api_hash
        self.session_path = session_path
        self.chat_allow = {c.strip() for c in chat_allow.split(",") if c.strip()}
        self._client: Any = None
        self._me_id: int | None = None
        # the account's own handle/name — used to detect tags/mentions
        self._me_username: str = ""
        self._me_first_name: str = ""
        # ids of messages this adapter sent — the self-chat loop guard
        self._sent_ids: set[int] = set()
        # Last inbound /command per chat — the origin command for
        # origin-derived buttons on a reply, the same rule the Bot
        # API adapter tracks (its _last_command): a reply's buttons
        # come from the command that produced it. Only trusted when
        # the last inbound message in the chat WAS that command (see
        # ``_last_inbound_was_command``): a chat reply never inherits
        # buttons from an old command, and a scheduled push never
        # inherits any. The userbot had no tracking at all, so its
        # replies went out plain even though its transport carries
        # inline buttons.
        self._last_command: dict[str, str] = {}
        # Whether the last inbound message in each chat was a
        # ``/command`` (True) or plain chat (False).
        self._last_inbound_was_command: dict[str, bool] = {}
        # (chat_id, message_id) of inbound messages already delivered.
        # Telethon can replay the same Telegram update (channel difference
        # on reconnect, update re-delivery); the adapter guarantees
        # at-most-once processing per Telegram message here, at the source.
        self._seen_inbound: set[tuple[str, int]] = set()
        # the connection's event loop (set in run()); all outbound coroutines
        # must run on it — Telethon binds the client to that loop
        self._loop: asyncio.AbstractEventLoop | None = None
        # Entity cache: input entities from inbound messages + fully
        # resolved entities, keyed by id / @username / phone, with TTL.
        # Telethon's get_entity() fails for users not in the session cache
        # (fresh sessions, privacy settings), but get_input_entity() works
        # with input peers stored from received messages. We cache those so
        # outbound sends can reply to DM chats from users we've heard from
        # but can't fully resolve. Negative entries (failed lookups) are
        # cached briefly so one privacy-locked user doesn't cost an MTProto
        # round-trip on every inbound message.
        self._input_entity_cache: EntityCache = EntityCache(max_entries=2000)
        #: Hard cap on the entity cache (mirrors EntityCache max; kept as
        #: a plain attribute for introspection).
        self._input_entity_cache_max = 2000
        # Live-edit queue (wave 18): the userbot route edits its
        # OWN messages via MTProto (messages.editMessage, docs:
        # users and bots; MESSAGE_AUTHOR_REQUIRED for others').
        # It had the edit_message verb but no throttled/coalescing
        # seam, so progressive display bound only the Bot API
        # adapters. Same queue as the bot/WhatsApp routes: ticks
        # coalesce per message at ~1/s, flood waits back off.
        self._live_edit = LiveEditQueue(self._send_live_edit)

    @property
    def companion_bot_ids(self) -> frozenset[int]:
        """Both companion BotFather bot IDs (gated + personal)."""
        return self._companion_bot_ids

    def note_companion_bot_ids(self, ids: Any) -> bool:
        """Merge bot account ids into the peer-bot guard set
        (dupfix3, 2026-11-12): the runtime pushes ids it learned
        from the shared bot registry, so the guard holds even
        when this adapter was built without the bot tokens.
        Returns True when the set changed. Never raises."""
        try:
            fresh: set[int] = set()
            if ids is None:
                return False
            if isinstance(ids, (str, int)):
                ids = (ids,)
            for cand in ids:
                try:
                    if cand:
                        fresh.add(int(cand))
                except (TypeError, ValueError):
                    continue
            if not fresh:
                return False
            merged = set(self._companion_bot_ids) | fresh
            if merged == set(self._companion_bot_ids):
                return False
            self._companion_bot_ids = frozenset(merged)
            self._companion_bot_id = min(merged) if merged else None
            return True
        except Exception:  # noqa: BLE001 - a guard update never dies
            return False

    def _peer_is_bot_dm(self, chat_id: Any) -> bool:
        """True when ``chat_id`` is a DM whose peer is one of
        Devon's own bots (dupfix3, 2026-11-12).

        The peer IS the chat id in a DM — known before any entity
        resolution, and independent of Telethon's .bot flag. A DM
        with a bot is the primary's room; this surface observes
        only, never generates a turn there. Groups are never a
        bot DM (their chat id is the room, not a peer)."""
        try:
            cid = str(chat_id or "").strip()
            if not cid or cid.startswith("-"):
                return False
            companions = getattr(self, "_companion_bot_ids", None)
            if not companions or not cid.lstrip("-").isdigit():
                return False
            return int(cid) in companions
        except Exception:  # noqa: BLE001 - a guard never eats intake
            return False

    def _cache_input_entity(self, chat_id: str, entity: Any) -> None:
        """Store an input entity, indexed under every key it answers to."""
        if entity is None:
            return
        aliases = _entity_aliases(entity)
        # always index under the chat_id we were given, too
        cid = str(chat_id or "").strip()
        if cid and cid not in aliases:
            aliases.append(cid)
        stripped = cid.lstrip("-")
        if stripped and stripped != cid and stripped not in aliases:
            aliases.append(stripped)
        self._input_entity_cache.set(cid or (aliases[0] if aliases else ""),
                                     entity, aliases=aliases)

    def _run_on_loop(self, coro: Any, timeout: float = 60.0) -> Any:
        """Run a coroutine on the connection's loop from another thread.

        A fresh ``asyncio.run()`` here would fail with "the asyncio event
        loop must not change after connection" — the client is bound to the
        loop that holds the live connection.
        """
        if self._loop is None or self._loop.is_closed():
            raise RuntimeError("telegram adapter is not connected")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ── self-chat (Saved Messages) support ─────────────────────────────────
    @staticmethod
    def _me_id_from(me: Any) -> int | None:
        try:
            return int(getattr(me, "id", 0) or 0) or None
        except (TypeError, ValueError):
            return None

    def _remember_sent(self, message_id: Any) -> None:
        try:
            mid = int(message_id)
        except (TypeError, ValueError):
            return
        if mid:
            self._sent_ids.add(mid)
            if len(self._sent_ids) > 2000:
                # the guard only needs recent ids; keep the set bounded
                for old in list(self._sent_ids)[:1000]:
                    self._sent_ids.discard(old)

    def _mentions_me(self, text: str) -> bool:
        """True if this text tags the account itself — ``@username`` or its
        first name.  The companion's persona name is a DIFFERENT string, so
        without this check every Telegram tag/mention in a group would be
        silently ignored."""
        lowered = (text or "").lower()
        if not lowered.strip():
            return False
        if self._me_username and re.search(
            rf"(?<![a-z0-9_])@{re.escape(self._me_username.lower())}(?![a-z0-9_])", lowered
        ):
            return True
        name = self._me_first_name.lower()
        if len(name) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", lowered):
            return True
        return False

    def _note_inbound_seen(self, chat_id: str, message_id: int) -> bool:
        """Record an inbound Telegram message id; True if already seen.

        At-most-once delivery guard: Telethon can replay the same update
        (channel difference on reconnect, update re-delivery). The bounded
        set keeps the last ~5000 (chat_id, message_id) pairs.
        """
        key = (str(chat_id), int(message_id))
        if key in self._seen_inbound:
            return True
        self._seen_inbound.add(key)
        if len(self._seen_inbound) > 5000:
            for _ in range(2500):
                self._seen_inbound.pop()
        return False

    def _outgoing_is_self_chat(self, event: Any) -> bool:
        """True iff this outgoing event is the owner texting themselves
        (Saved Messages) and not one of our own replies (loop guard)."""
        if not self._me_id:
            return False
        if getattr(event, "chat_id", None) != self._me_id:
            return False
        if getattr(getattr(event, "message", None), "action", None):
            return False  # service message (pin, edit notice, ...)
        try:
            mid = int(getattr(event.message, "id", 0) or 0)
        except (TypeError, ValueError):
            mid = 0
        return mid not in self._sent_ids

    def saved_messages_ref(self) -> ChatRef | None:
        """ChatRef for the owner's Saved Messages (their self-chat).

        Generated artifacts on this personal surface default here (see
        ``social.chat.voice_transport``). The self-chat is addressed by
        the account's own user id — the same id the inbound self-chat
        gate keys on. None until connect() has learned the id: a send
        must never guess the destination.
        """
        if not self._me_id:
            return None
        return ChatRef(platform=self.name, chat_id=str(self._me_id),
                       kind=ChatKind.DM, title="Saved Messages")

    def _sender_is_bot(self, event: Any, message: Any) -> bool:
        """True iff the sender of this inbound message is a bot account.

        The companion BotFather bots run as separate Telegram accounts. When
        the adapters are live, the bots' messages arrive at this userbot as
        incoming — without this guard the userbot would reply to its own
        bots' output in a loop.
        """
        # Primary: explicit companion bot ID match — bulletproof even when
        # Telethon hasn't resolved the sender entity. Membership test
        # against the full set: the userbot must not reply to EITHER bot.
        # The set is read getattr-guarded and merged with the singular
        # id (dupfix3): a half-built adapter (or one whose ids arrived
        # through note_companion_bot_ids) must never crash this guard —
        # a crash here used to propagate out of _handle_inbound.
        companions: set[int] = set(
            getattr(self, "_companion_bot_ids", None) or ())
        singular = getattr(self, "_companion_bot_id", None)
        if singular:
            with contextlib.suppress(TypeError, ValueError):
                companions.add(int(singular))
        if companions:
            for candidate in (
                getattr(event, "sender_id", None),
                getattr(getattr(event, "message", None), "sender_id", None),
                getattr(message, "sender_id", None),
            ):
                try:
                    if candidate is not None and int(candidate) in companions:
                        return True
                except (TypeError, ValueError) as exc:
                    _log.debug("bot detection: candidate %r not numeric (%s)", candidate, exc)
        # Secondary: Telethon resolves event.sender to a User with .bot flag.
        sender = getattr(event, "sender", None)
        if sender is not None and bool(getattr(sender, "bot", False)):
            return True
        # Fallback (helpdup2): the raw message's from_id carries the
        # sender's NUMERIC id — compare it against the companion set.
        # The old ``from_id.bot`` read is dead for bot senders: a bot's
        # from_id is a PeerUser, which carries no .bot attribute, so
        # the guard fell through to the .bot flag alone whenever the
        # companion set was empty or the sender entity unresolved.
        # This tier fires on the id alone, with no entity resolution.
        from_id = getattr(message, "from_id", None)
        _fid_match = False
        if from_id is not None and companions:
            for attr in ("user_id", "channel_id", "chat_id"):
                try:
                    _fid = getattr(from_id, attr, None)
                    if _fid is not None and int(_fid) in companions:
                        _fid_match = True
                        break
                except (TypeError, ValueError):
                    continue
        if _fid_match:
            return True
        return False

    # ── entity resolution ────────────────────────────────────────────────────
    async def _timed_get_entity(self, peer: Any) -> Any | None:
        """Single get_entity call with timing + result caching.

        Successes are indexed under every key the entity answers to
        (id, @username, phone); failures are negative-cached briefly.
        Returns None instead of raising.
        """
        if self._client is None:
            return None
        t0 = time.perf_counter()
        try:
            entity = await self._client.get_entity(peer)
        except Exception as exc:  # noqa: BLE001
            record_failure('telegram.TelegramAdapter._timed_get_entity', exc)
            entity = None
        dt = time.perf_counter() - t0
        self._input_entity_cache.record_lookup(dt, entity is not None)
        if dt > 0.5:
            _log.debug("telegram: slow get_entity(%r) took %.2fs", peer, dt)
        if entity is None:
            self._input_entity_cache.set_negative(str(peer))
            return None
        aliases = _entity_aliases(entity)
        primary = aliases[0] if aliases else str(peer)
        self._input_entity_cache.set(primary, entity, aliases=aliases)
        return entity

    async def _resolve(self, chat: ChatRef) -> Any:
        """Resolve a chat entity, using cached input entities from inbound messages.

        Telethon's get_entity() fails for users not in the session cache (fresh
        sessions, privacy settings), causing send failures. Resolution order:
        1. Entity cache (id / @username / phone — TTL'd, negative-cached)
        2. client.get_input_entity() (uses Telethon's internal peer cache)
        3. client.get_entity() (full resolution — timed, result cached)
        4. Raw integer ID (Telethon can sometimes send to just the ID)
        """
        chat_id = chat.chat_id
        t0 = time.perf_counter()

        # 1. Entity cache (covers id, @username, stripped basic-group forms)
        entity = self._input_entity_cache.get(chat_id)
        if entity is None:
            stripped = chat_id.lstrip("-")
            if stripped != chat_id:
                entity = self._input_entity_cache.get(stripped)
        if entity is not None:
            self._input_entity_cache.record_lookup(time.perf_counter() - t0, True)
            _log.debug("telegram: entity cache hit for chat_id=%s", chat_id)
            return entity
        if self._input_entity_cache.is_negative(chat_id):
            self._input_entity_cache.neg_hits += 1
            _log.debug("telegram: negative cache hit for chat_id=%s — skipping probe", chat_id)
            if chat_id.lstrip("-").isdigit():
                return int(chat_id)
            return None

        # 2. Try get_input_entity (uses Telethon's internal peer cache)
        if self._client is not None:
            try:
                if chat_id.startswith("@"):
                    return await self._client.get_input_entity(chat_id)
                return await self._client.get_input_entity(int(chat_id))
            except Exception as exc:  # noqa: BLE001
                # Fall through to full resolution — but log it: a
                # silently-failing peer cache used to be invisible.
                _log.debug(
                    "telegram: get_input_entity failed for chat_id=%s: %s",
                    chat_id, exc,
                )

        # 3. Timed full resolution (caches success + failure)
        if self._client is not None:
            try:
                peer = chat_id if chat_id.startswith("@") else int(chat_id)
            except (TypeError, ValueError):
                peer = chat_id
            entity = await self._timed_get_entity(peer)
            if entity is not None:
                return entity

        # 4. Last resort: return the raw integer ID.
        # Telethon's send_message can sometimes work with just a user ID.
        if chat_id.lstrip("-").isdigit():
            _log.warning("telegram: could not resolve chat_id=%s, using raw ID", chat_id)
            return int(chat_id)
        return None

    async def resolve_username(self, username: str) -> Any | None:
        """Fast ``@username`` → entity resolution with caching.

        Returns the cached entity when seen before (no network), else a
        single timed ``get_entity`` whose result is indexed under the
        username, numeric id, and phone. None on failure.
        """
        uname = (username or "").strip().lstrip("@").lower()
        if not uname:
            return None
        key = "@" + uname
        t0 = time.perf_counter()
        entity = self._input_entity_cache.get(key)
        if entity is not None:
            self._input_entity_cache.record_lookup(time.perf_counter() - t0, True)
            return entity
        if self._input_entity_cache.is_negative(key):
            self._input_entity_cache.neg_hits += 1
            return None
        entity = await self._timed_get_entity(uname)
        # _timed_get_entity already cached under discovered aliases; make
        # sure the queried username form hits too
        if entity is not None and self._input_entity_cache.get(key) is None:
            self._input_entity_cache.set(key, entity,
                                         aliases=_entity_aliases(entity))
        return entity

    async def resolve_many(self, keys: list[str], limit: int = 5) -> dict[str, Any]:
        """Resolve many keys at once → ``{key: entity}`` for successes.

        Cache hits return instantly; uncached keys resolve concurrently
        (bounded by ``limit``) through the timed path, so a 50-member
        group roster doesn't cost 50 sequential round-trips.
        """
        out: dict[str, Any] = {}
        pending: list[str] = []
        for k in keys:
            k = str(k or "").strip()
            if not k:
                continue
            ent = self._input_entity_cache.get(k)
            if ent is not None:
                out[k] = ent
            elif not self._input_entity_cache.is_negative(k):
                pending.append(k)
        if pending and self._client is not None:
            sem = asyncio.Semaphore(max(1, int(limit)))

            async def _one(k: str) -> tuple[str, Any | None]:
                async with sem:
                    try:
                        peer: Any = k if k.startswith("@") else int(k)
                    except (TypeError, ValueError):
                        peer = k
                    return k, await self._timed_get_entity(peer)

            for k, ent in await asyncio.gather(*(_one(k) for k in pending)):
                if ent is not None:
                    out[k] = ent
        return out

    def entity_cache_stats(self) -> dict[str, Any]:
        """Cache health for the dashboard: hit rate, avg lookup time, etc."""
        return self._input_entity_cache.stats()

    # ── stories (§15 status saving) ──────────────────────────────────
    def fetch_active_stories(self) -> list[dict[str, Any]]:
        """Currently-visible stories from this account's peers,
        media downloaded to the media dir.

        Returns a list of ``{poster_id, poster_name, story_id,
        path, kind, ts}`` dicts — the feed the personal surface's
        story cycle saves from.  Any failure (not connected, an
        MTProto error, a Telethon build without the stories
        functions) returns []: absence of a feed, honestly, never
        invented stories."""
        client = self._client
        if client is None or self._loop is None:
            return []
        try:
            return self._run_on_loop(
                self._fetch_stories_async(client), timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - a story sweep is
            _log.debug("telegram: story fetch failed: %s", exc)
            return []                      # best-effort by contract

    async def _fetch_stories_async(self, client: Any) -> list[dict[str, Any]]:
        from telethon.tl.functions.stories import (
            GetAllStoriesRequest,
            GetPeerStoriesRequest,
        )
        from telethon.utils import get_peer_id

        out: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        async def _harvest(peer_stories_list: Any, users: dict,
                           chats: dict) -> None:
            for peer_stories in (peer_stories_list or []):
                peer = getattr(peer_stories, "peer", None)
                try:
                    poster_id = str(get_peer_id(peer))
                except Exception:  # noqa: BLE001 - unresolvable
                    continue                   # peer → skip it
                poster_key = (int(poster_id) if poster_id.lstrip("-")
                              .isdigit() else 0)
                poster_name = ""
                user = users.get(poster_key)
                if user is not None:
                    poster_name = str(
                        getattr(user, "username", None)
                        or getattr(user, "first_name", None) or "")
                if not poster_name:
                    chat = chats.get(poster_key)
                    if chat is not None:
                        poster_name = str(
                            getattr(chat, "title", None) or "")
                for story in (getattr(peer_stories, "stories", None)
                              or []):
                    media = getattr(story, "media", None)
                    if media is None:
                        continue  # text-only story: nothing to save
                    story_id = str(getattr(story, "id", "") or "")
                    if not story_id:
                        continue
                    if (poster_id, story_id) in seen:
                        continue
                    seen.add((poster_id, story_id))
                    try:
                        fname = f"story-{poster_id}-{story_id}"
                        path = await client.download_media(
                            media,
                            file=os.path.join(self.media_dir, fname))
                    except Exception as exc:  # noqa: BLE001
                        _log.debug("telegram: story media download "
                                   "failed: %s", exc)
                        continue
                    if not path:
                        continue
                    date = getattr(story, "date", None)
                    ts = (date.timestamp() if date is not None
                          else time.time())
                    mime = _mime_for_download(
                        str(path), str(getattr(
                            getattr(media, "document", None),
                            "mime_type", "") or ""))
                    out.append({
                        "poster_id": poster_id,
                        "poster_name": poster_name,
                        "story_id": story_id,
                        "path": str(path),
                        "kind": _kind_for_mime(mime),
                        "ts": ts,
                    })

        result = await client(GetAllStoriesRequest(
            next=False, hidden=False))
        users = {int(getattr(u, "id", 0) or 0): u
                 for u in (getattr(result, "users", None) or [])}
        chats = {}
        for c in (getattr(result, "chats", None) or []):
            try:
                chats[int(get_peer_id(c))] = c
            except Exception:  # noqa: BLE001 - unresolvable chat
                continue
        await _harvest(getattr(result, "peer_stories", None),
                       users, chats)
        # Channel stories (channel stories build, 2026-11-07):
        # GetAllStories is the contacts-shaped feed — channels
        # the account follows are not guaranteed a place in it,
        # so the sweep also asks each followed channel directly
        # (GetPeerStories per channel dialog, capped).  The
        # dedupe in _harvest keeps a channel that DID ride the
        # first feed from saving twice.  A Telethon build or an
        # account state without dialogs simply skips this half.
        try:
            dialogs = await client.get_dialogs()
        except Exception as exc:  # noqa: BLE001 - best-effort half
            _log.debug("telegram: channel story sweep skipped: %s",
                       exc)
            dialogs = []
        channel_dialogs = [
            d for d in (dialogs or [])
            if getattr(d, "is_channel", False)
            and getattr(d, "input_entity", None) is not None]
        for dialog in channel_dialogs[:25]:
            try:
                peer_result = await client(GetPeerStoriesRequest(
                    peer=dialog.input_entity))
            except Exception as exc:  # noqa: BLE001 - one dead
                _log.debug("telegram: channel stories fetch "  # channel
                           "failed: %s", exc)                  # ≠ sweep
                continue
            p_users = {int(getattr(u, "id", 0) or 0): u
                       for u in (getattr(peer_result, "users", None)
                                 or [])}
            p_chats = {}
            for c in (getattr(peer_result, "chats", None) or []):
                try:
                    p_chats[int(get_peer_id(c))] = c
                except Exception:  # noqa: BLE001
                    continue
            stories = getattr(peer_result, "stories", None)
            await _harvest([stories] if stories is not None else [],
                           p_users, p_chats)
        return out

    # ── presence + story viewing (§15 presence pack) ───────────────
    def set_presence(self, online: bool) -> bool:
        """Set the account's online status (Telethon
        ``account.UpdateStatusRequest`` — offline=False shows the
        account online).  Re-sent on the housekeeping beat while
        the owner wants the account held online; Telegram expires
        the assertion on its own when the calls stop.  False when
        not connected or the call fails — never a fake success."""
        client = self._client
        if client is None or self._loop is None:
            return False
        try:
            return bool(self._run_on_loop(
                self._set_presence_async(client, bool(online)),
                timeout=30.0))
        except Exception as exc:  # noqa: BLE001 - presence is a
            _log.debug("telegram: presence set failed: %s", exc)
            return False               # beat, not a user action

    async def _set_presence_async(self, client: Any,
                                  online: bool) -> bool:
        from telethon.tl.functions.account import UpdateStatusRequest

        await client(UpdateStatusRequest(offline=not online))
        return True

    # ── own identity (parity G5, census bundle #8) ─────────
    # The account self-management family, beside presence:
    # until this build the userbot could be READ (its name and
    # handle ride every inbound message) but nothing on the
    # account could be CHANGED from Devon — the WhatsApp
    # surface gained exactly this family in G3.  These are its
    # Telethon verbs (account.UpdateProfile / UpdateUsername,
    # photos.UploadProfilePhoto / DeletePhotos, account.Get/
    # SetPrivacy, contacts.AddContact), in the WhatsApp
    # family's verdict shape ({"ok", ...} / {"ok": False,
    # "error"}) so ONE command layer drives both surfaces.
    # A server refusal (a taken username, a rejected privacy
    # rule, a flood wait) surfaces in the verdict's error
    # VERBATIM — never retried, never dressed as success.

    def _identity_call(self, make_coro: Any, *,
                       timeout: float = 30.0) -> dict[str, Any]:
        """Run one identity coroutine on the connection's loop
        and shape the outcome as a verdict dict."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False, "error": (
                "the Telegram personal surface is not "
                "connected — /pair telegram first")}
        try:
            return dict(self._run_on_loop(
                make_coro(client), timeout=timeout))
        except Exception as exc:  # noqa: BLE001 - refusal IS the answer
            record_failure("telegram.identity_call", exc)
            return {"ok": False,
                    "error": str(exc) or type(exc).__name__}

    def get_profile(self) -> dict[str, Any]:
        """The account's current identity: {"ok", "name",
        "first_name", "last_name", "about", "username",
        "has_photo"}.  The About rides a full-user read; when
        that read fails the key is ABSENT and "info_error"
        says why — named, never invented (the WhatsApp
        read's contract)."""
        return self._identity_call(self._get_profile_async)

    async def _get_profile_async(self, client: Any
                                 ) -> dict[str, Any]:
        from telethon.tl.functions.users import GetFullUserRequest

        me = await client.get_me()
        first = str(getattr(me, "first_name", "") or "")
        last = str(getattr(me, "last_name", "") or "")
        out: dict[str, Any] = {
            "ok": True,
            "name": " ".join(p for p in (first, last) if p),
            "first_name": first,
            "last_name": last,
            "username": str(getattr(me, "username", "") or ""),
            "has_photo": getattr(me, "photo", None) is not None,
        }
        try:
            full = await client(GetFullUserRequest("me"))
            out["about"] = str(getattr(
                getattr(full, "full_user", None), "about", "")
                or "")
        except Exception as exc:  # noqa: BLE001 - named, not faked
            out["info_error"] = str(exc) or type(exc).__name__
        return out

    def set_profile_name(self, first_name: str,
                         last_name: str = "") -> dict[str, Any]:
        """Set the account's profile name (Telethon
        account.UpdateProfileRequest).  Telegram names are
        first + last: the pair lands exactly as given — a
        one-word name clears the last name, it does not leave
        a stale one behind."""
        first = str(first_name or "").strip()
        if not first:
            return {"ok": False,
                    "error": "a profile name cannot be empty"}
        last = str(last_name or "").strip()
        return self._identity_call(
            lambda client: self._set_profile_name_async(
                client, first, last))

    async def _set_profile_name_async(self, client: Any,
                                      first: str, last: str
                                      ) -> dict[str, Any]:
        from telethon.tl.functions.account import UpdateProfileRequest

        user = await client(UpdateProfileRequest(
            first_name=first, last_name=last))
        self._me_first_name = str(
            getattr(user, "first_name", "") or first)
        return {"ok": True,
                "name": " ".join(p for p in (first, last) if p),
                "first_name": first, "last_name": last}

    def set_about(self, text: str) -> dict[str, Any]:
        """Set the account's About text (UpdateProfileRequest's
        about field).  An empty text clears it."""
        return self._identity_call(
            lambda client: self._set_about_async(
                client, str(text or "")))

    async def _set_about_async(self, client: Any, text: str
                               ) -> dict[str, Any]:
        from telethon.tl.functions.account import UpdateProfileRequest

        await client(UpdateProfileRequest(about=text))
        return {"ok": True, "about": text}

    def set_username(self, username: str) -> dict[str, Any]:
        """Set (or, with an empty handle, remove) the
        account's username (account.UpdateUsernameRequest).
        Telegram's availability verdict — USERNAME_OCCUPIED
        and friends — surfaces verbatim in the error."""
        handle = str(username or "").strip().lstrip("@")
        return self._identity_call(
            lambda client: self._set_username_async(
                client, handle))

    async def _set_username_async(self, client: Any, handle: str
                                  ) -> dict[str, Any]:
        from telethon.tl.functions.account import UpdateUsernameRequest

        user = await client(UpdateUsernameRequest(handle))
        landed = str(getattr(user, "username", "") or handle)
        self._me_username = landed
        return {"ok": True, "username": landed}

    def set_profile_photo(self, path: str = "", *,
                          remove: bool = False) -> dict[str, Any]:
        """Set (or remove) the account's profile photo from a
        local image file — the WhatsApp verb's shape, so the
        command layer stays uniform across surfaces."""
        if remove:
            return self.remove_profile_photo()
        path = str(path or "").strip()
        if not path:
            return {"ok": False, "error": (
                "profile photo needs an image path "
                "(or remove=True)")}
        if not os.path.exists(path):
            return {"ok": False, "error": (
                f"that image is gone — no file at {path}")}
        return self._identity_call(
            lambda client: self._set_profile_photo_async(
                client, path), timeout=60.0)

    async def _set_profile_photo_async(self, client: Any,
                                       path: str
                                       ) -> dict[str, Any]:
        from telethon.tl.functions.photos import UploadProfilePhotoRequest

        uploaded = await client.upload_file(path)
        result = await client(
            UploadProfilePhotoRequest(file=uploaded))
        photo = getattr(result, "photo", None)
        return {"ok": True, "picture_id": str(
            getattr(photo, "id", "") or "")}

    def remove_profile_photo(self) -> dict[str, Any]:
        """Remove the account's current profile photo
        (photos.DeletePhotosRequest over the newest photo the
        account carries).  No photo set = a refusal in words,
        not a fake removal."""
        return self._identity_call(
            self._remove_profile_photo_async, timeout=60.0)

    async def _remove_profile_photo_async(self, client: Any
                                          ) -> dict[str, Any]:
        from telethon.tl.functions.photos import DeletePhotosRequest, GetUserPhotosRequest
        from telethon.tl.types import InputPhoto

        me = await client.get_input_entity("me")
        photos = await client(GetUserPhotosRequest(
            user_id=me, offset=0, max_id=0, limit=1))
        rows = list(getattr(photos, "photos", None) or [])
        if not rows:
            return {"ok": False, "error": (
                "no profile photo to remove — the account "
                "has none set")}
        current = rows[0]
        await client(DeletePhotosRequest(id=[InputPhoto(
            id=int(getattr(current, "id", 0) or 0),
            access_hash=int(
                getattr(current, "access_hash", 0) or 0),
            file_reference=bytes(
                getattr(current, "file_reference", b"")
                or b""))]))
        return {"ok": True}

    def get_privacy(self) -> dict[str, Any]:
        """The account's privacy settings as Telegram reads
        them back: {"ok", "settings": {category: word}} —
        each category read with its own GetPrivacyRequest; a
        category whose read fails is ABSENT from the map,
        never reported with a guessed value."""
        return self._identity_call(self._get_privacy_async)

    async def _get_privacy_async(self, client: Any
                                 ) -> dict[str, Any]:
        from telethon.tl import types as tl_types
        from telethon.tl.functions.account import GetPrivacyRequest

        settings: dict[str, str] = {}
        first_error = ""
        for category, key_name in \
                TG_PRIVACY_KEY_NAMES.items():
            key_cls = getattr(tl_types, key_name, None)
            if key_cls is None:
                continue
            try:
                res = await client(
                    GetPrivacyRequest(key=key_cls()))
            except Exception as exc:  # noqa: BLE001 - one key
                if not first_error:  # failing ≠ a dead read
                    first_error = (str(exc)
                                   or type(exc).__name__)
                continue
            settings[category] = _tg_privacy_word([
                type(rule).__name__ for rule in
                (getattr(res, "rules", None) or [])])
        if not settings:
            return {"ok": False, "error": (
                first_error or
                "Telegram returned no privacy rules")}
        return {"ok": True, "settings": settings}

    def set_privacy(self, category: str, value: str
                    ) -> dict[str, Any]:
        """Set one privacy category (account.SetPrivacy
        Request).  The settable words are the shared
        vocabulary's three rule shapes — all / contacts /
        none — validated here, before traffic, exactly as
        the command layer validates them (the WhatsApp
        family's two-layer law)."""
        category = str(category or "").strip().lower()
        value = str(value or "").strip().lower()
        if category not in TG_PRIVACY_KEY_NAMES:
            return {"ok": False, "error": (
                f"unknown Telegram privacy category "
                f"{category!r}")}
        if value not in ("all", "contacts", "none"):
            return {"ok": False, "error": (
                "Telegram privacy here takes all, contacts "
                f"or none — not {value!r}")}
        return self._identity_call(
            lambda client: self._set_privacy_async(
                client, category, value))

    async def _set_privacy_async(self, client: Any,
                                 category: str, value: str
                                 ) -> dict[str, Any]:
        from telethon.tl import types as tl_types
        from telethon.tl.functions.account import SetPrivacyRequest

        key_cls = getattr(
            tl_types, TG_PRIVACY_KEY_NAMES[category])
        rule_cls = {
            "all": tl_types.InputPrivacyValueAllowAll,
            "contacts": tl_types.InputPrivacyValueAllowContacts,
            "none": tl_types.InputPrivacyValueDisallowAll,
        }[value]
        res = await client(SetPrivacyRequest(
            key=key_cls(), rules=[rule_cls()]))
        landed = _tg_privacy_word([
            type(rule).__name__ for rule in
            (getattr(res, "rules", None) or [])])
        return {"ok": True, "settings": {category: landed}}

    def add_contact(self, first_name: str, phone: str,
                    last_name: str = "") -> dict[str, Any]:
        """Add a person to the account's Telegram contacts by
        phone number (contacts.ResolvePhoneRequest to find
        the account, then contacts.AddContactRequest).  A
        number Telegram cannot resolve — not on Telegram, or
        hidden from phone lookup by its owner's privacy —
        refuses in words; nothing is half-added."""
        first = str(first_name or "").strip()
        number = str(phone or "").strip()
        if not first:
            return {"ok": False,
                    "error": "a contact needs a name"}
        if not number:
            return {"ok": False,
                    "error": "a contact needs a phone number"}
        last = str(last_name or "").strip()
        return self._identity_call(
            lambda client: self._add_contact_async(
                client, first, number, last))

    async def _add_contact_async(self, client: Any, first: str,
                                 phone: str, last: str
                                 ) -> dict[str, Any]:
        from telethon.tl.functions.contacts import AddContactRequest, ResolvePhoneRequest

        resolved = await client(ResolvePhoneRequest(phone))
        users = list(getattr(resolved, "users", None) or [])
        if not users:
            return {"ok": False, "error": (
                f"no Telegram account answers to {phone} — "
                "the number may not be on Telegram, or its "
                "owner hides it from phone lookup")}
        user = users[0]
        target = await client.get_input_entity(user)
        await client(AddContactRequest(
            id=target, first_name=first, last_name=last,
            phone=phone))
        return {"ok": True,
                "user_id": str(getattr(user, "id", "") or ""),
                "name": " ".join(
                    p for p in (first, last) if p)}

    def view_stories(self, poster_id: str, max_story_id: int) -> bool:
        """Mark a peer's stories as viewed by this account
        (Telethon ``stories.ReadStoriesRequest`` — everything of
        that peer's up to ``max_story_id``).  Viewing only.  False
        when not connected, the peer can't be resolved, or the
        call fails."""
        client = self._client
        if client is None or self._loop is None:
            return False
        try:
            return bool(self._run_on_loop(
                self._view_stories_async(client, str(poster_id),
                                         int(max_story_id)),
                timeout=30.0))
        except Exception as exc:  # noqa: BLE001
            _log.debug("telegram: story view failed: %s", exc)
            return False

    async def _view_stories_async(self, client: Any, poster_id: str,
                                  max_story_id: int) -> bool:
        from telethon.tl.functions.stories import ReadStoriesRequest

        try:
            peer_ref: Any = int(poster_id)
        except (TypeError, ValueError):
            peer_ref = poster_id
        peer = await client.get_input_entity(peer_ref)
        await client(ReadStoriesRequest(peer, max_id=max_story_id))
        return True

    # ── story reactions (parity bundle #12) ───────────────────────

    def react_to_story(self, poster_id: str, story_id: int,
                       emoji: str) -> dict[str, Any]:
        """React to one Telegram story as the owner (MTProto
        ``stories.SendReactionRequest`` on the story's peer).

        The story-family verdict shape — a dict, like
        :meth:`send_channel_story`, because the refusal's REASON
        is the useful part (an expired story or a peer the
        account cannot reach answers in Telegram's own words).
        Shape failures answer BEFORE any traffic, in the same
        words the channel-story verb uses.  ``poster_id`` takes
        the numeric peer id or an @name; ``emoji`` is the reaction
        face itself."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}
        poster = str(poster_id or "").strip()
        if not poster:
            return {"ok": False,
                    "error": "react_to_story needs the story's "
                             "poster (@name or id)"}
        try:
            sid = int(story_id)
        except (TypeError, ValueError):
            return {"ok": False,
                    "error": "react_to_story needs the story's "
                             "numeric id"}
        face = str(emoji or "").strip()
        if not face:
            return {"ok": False,
                    "error": "react_to_story needs an emoji to "
                             "react with"}
        try:
            landed = self._run_on_loop(
                self._react_to_story_async(client, poster, sid,
                                           face),
                timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - verdict dict
            return {"ok": False, "error": str(exc)[:300]}
        if landed:
            return {"ok": True}
        return {"ok": False,
                "error": "the story reaction did not land"}

    async def _react_to_story_async(self, client: Any,
                                    poster_id: str, story_id: int,
                                    emoji: str) -> bool:
        from telethon.tl.functions.stories import (
            SendReactionRequest,
        )
        from telethon.tl.types import ReactionEmoji

        try:
            peer_ref: Any = int(poster_id)
        except (TypeError, ValueError):
            peer_ref = poster_id
        peer = await client.get_input_entity(peer_ref)
        await client(SendReactionRequest(
            peer=peer, story_id=int(story_id),
            reaction=ReactionEmoji(emoticon=str(emoji))))
        return True

    def send_story(self, media_path: str, caption: str = "") -> bool:
        """Post a story as the account owner (§15 status
        posting, the Telegram rung of /poststatus): Telethon
        ``stories.SendStoryRequest`` with an everyone-can-see
        privacy rule. Media only — Telegram stories ARE media
        posts; there is no text story to fake (the command
        layer says exactly that for a text-only ask). False
        when not connected, the file is gone, or the call
        fails — never a fake success."""
        client = self._client
        if client is None or self._loop is None:
            return False
        path = str(media_path or "").strip()
        if not path or not os.path.exists(path):
            return False
        try:
            return bool(self._run_on_loop(
                self._send_story_async(client, path,
                                       str(caption or "")),
                timeout=60.0))
        except Exception as exc:  # noqa: BLE001
            _log.debug("telegram: story post failed: %s", exc)
            return False

    async def _send_story_async(self, client: Any, path: str,
                                caption: str,
                                peer_ref: Any = "me") -> bool:
        import mimetypes
        import random

        from telethon.tl.functions.stories import SendStoryRequest
        from telethon.tl.types import (
            DocumentAttributeVideo,
            InputMediaUploadedDocument,
            InputMediaUploadedPhoto,
            InputPrivacyValueAllowAll,
        )

        mime = mimetypes.guess_type(path)[0] or ""
        uploaded = await client.upload_file(path)
        if mime.startswith("video/"):
            media: Any = InputMediaUploadedDocument(
                file=uploaded, mime_type=mime,
                attributes=[DocumentAttributeVideo(
                    duration=0, w=0, h=0)])
        else:
            media = InputMediaUploadedPhoto(file=uploaded)
        peer = await client.get_input_entity(peer_ref)
        await client(SendStoryRequest(
            peer=peer, media=media,
            privacy_rules=[InputPrivacyValueAllowAll()],
            caption=caption or None,
            random_id=random.getrandbits(63)))
        return True

    def send_channel_story(self, channel_ref: str, media_path: str,
                           caption: str = "") -> dict[str, Any]:
        """Post a story to a Telegram CHANNEL as the account
        owner (channel stories build, 2026-11-07): the same
        ``stories.SendStoryRequest`` as :meth:`send_story`, with
        the channel as the story's peer instead of "me".

        Platform truths, surfaced not hidden: the account must
        ADMIN the channel, and Telegram gates channel stories
        behind the channel's boost level — a refusal comes back
        as ``{"ok": False, "error": <Telegram's own words>}``
        (boost errors name themselves), never a fake success.
        Media only, exactly like own stories — Telegram has no
        text story.  The verdict is a dict (not send_story's
        bool) because the refusal's REASON is the useful part
        here: "not an admin" and "needs more boosts" ask
        different things of the owner."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}
        ref = str(channel_ref or "").strip()
        if not ref:
            return {"ok": False,
                    "error": "send_channel_story needs a channel "
                             "(@name or id)"}
        path = str(media_path or "").strip()
        if not path or not os.path.exists(path):
            return {"ok": False,
                    "error": "send_channel_story needs a media "
                             "file that exists"}
        try:
            peer_ref: Any = int(ref)
        except (TypeError, ValueError):
            peer_ref = ref
        try:
            landed = self._run_on_loop(
                self._send_story_async(client, path,
                                       str(caption or ""),
                                       peer_ref=peer_ref),
                timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - the refusal's
            # own words are the answer (boosts, admin rights)
            return {"ok": False, "error": str(exc)[:300]}
        if landed:
            return {"ok": True}
        return {"ok": False,
                "error": "the story post did not land"}

    # ── inbound ──────────────────────────────────────────────────────────────
    def preflight(self) -> None:
        """First-run login (once): Telethon's interactive start (phone number
        → code → optional 2FA) must own the keyboard before the console does.

        A session file existing is NOT proof of authorization — an
        interrupted first run leaves an unauthenticated stub behind — so we
        ask Telethon directly. After a successful login the session file is
        the credential and every later boot is silent."""
        from telethon import TelegramClient

        # Each client binds to the event loop of its first connection, so the
        # auth check and the interactive login must use SEPARATE clients —
        # sharing one across two asyncio.run() loops fails with "the asyncio
        # event loop must not change after connection".
        probe = TelegramClient(self.session_path, self.api_id, self.api_hash)
        try:
            authorized = asyncio.run(self._is_authorized(probe))
        except Exception as exc:  # noqa: BLE001 - network hiccup: let run() retry
            _log.warning("telegram preflight check failed (%s); adapter start will retry", exc)
            return
        if authorized:
            return
        print("\n" + "=" * 62, flush=True)
        print("TELEGRAM FIRST-TIME LOGIN (one-time)", flush=True)
        print("Enter your number in international format (e.g. 234803...),", flush=True)
        print("then the code Telegram sends you. The console starts after.", flush=True)
        print("=" * 62, flush=True)
        login = TelegramClient(self.session_path, self.api_id, self.api_hash)

        async def _login() -> None:
            try:
                await login.start()
            finally:
                await login.disconnect()

        asyncio.run(_login())
        _log.info("telegram first-run login complete; session saved to %s", self.session_path)

    async def _is_authorized(self, client: Any) -> bool:
        try:
            await client.connect()
            return bool(await client.is_user_authorized())
        finally:
            await client.disconnect()

    def run(self, handler: IncomingHandler) -> None:
        from telethon import TelegramClient, events

        os.makedirs(self.media_dir, exist_ok=True)
        client = TelegramClient(self.session_path, self.api_id, self.api_hash)
        self._client = client

        async def _loop() -> None:
            try:
                self._loop = asyncio.get_running_loop()
                await client.start()
                # Pre-fetch all dialogs to populate Telethon's internal entity
                # cache. Without this, get_entity() fails for users not yet
                # cached in the session (fresh login, privacy settings).
                # This makes DM replies work for everyone the account has
                # ever chatted with.
                try:
                    dialog_count = 0
                    async for dialog in client.iter_dialogs(limit=200):
                        dialog_count += 1
                        entity = getattr(dialog, "entity", None)
                        input_entity = getattr(dialog, "input_entity", None)
                        if entity is not None and input_entity is not None:
                            eid = str(getattr(entity, "id", ""))
                            if eid:
                                self._cache_input_entity(eid, input_entity)
                    _log.info("telegram: pre-cached %d dialogs (%d input entities)",
                              dialog_count, len(self._input_entity_cache))
                except Exception as exc:  # noqa: BLE001
                    _log.warning("telegram: dialog pre-fetch failed: %s", exc)
                # explicit get_me: client.me can still be None right after
                # start() — the self-chat gate depends on this id
                me = await client.get_me()
                self._me_id = self._me_id_from(me)
                self._me_username = str(getattr(me, "username", None) or "")
                self._me_first_name = str(getattr(me, "first_name", None) or "")
                if self._me_id:
                    _log.info(
                        "telegram userbot connected as %s (id=%s)",
                        getattr(me, "username", None) or getattr(me, "first_name", None),
                        self._me_id,
                    )
                else:
                    _log.warning("telegram: own user id unknown — self-chat (Saved Messages) is off")

                @client.on(events.NewMessage(incoming=True))
                async def on_incoming(event: Any) -> None:
                    # Loud on purpose: this line is the proof that a DM actually
                    # reached the userbot's update stream. If it never prints,
                    # the message is being stopped by Telegram itself (privacy
                    # settings / wrong account), not by this code.
                    _log.info("telegram: incoming message event (chat_id=%s)",
                              getattr(event, "chat_id", "?"))
                    await self._handle_inbound(event, client, handler, allow_check=True)

                # Self-chat (Saved Messages): when the owner texts their own
                # account, Telethon sees it as an OUTGOING message. Treat those
                # as inbound from the owner; everything else stays ignored.
                @client.on(events.NewMessage(outgoing=True))
                async def on_outgoing(event: Any) -> None:
                    if self._outgoing_is_self_chat(event):
                        await self._handle_inbound(event, client, handler, allow_check=False)
                        return
                    # Owner-replied suppression feed (register #28):
                    # an owner-sent message in any other chat is an
                    # own-echo for the runtime's ledger — Devon
                    # stays quiet on what he already answered.
                    self._deliver_owner_echo(event, handler)

                # Defense evidentiary feeds (brief §2.1): MTProto
                # is the ONLY Telegram surface that can see edits
                # and deletions at all — the Bot API has no such
                # events.  Both feed the group surface's
                # antidelete/antiedit sensors.
                @client.on(events.MessageEdited())
                async def on_edited(event: Any) -> None:
                    try:
                        event._devon_edited = True
                    except Exception:  # noqa: BLE001 - marker is
                        pass              # best-effort
                    await self._handle_inbound(
                        event, client, handler, allow_check=True)

                @client.on(events.MessageDeleted())
                async def on_deleted(event: Any) -> None:
                    chat_id = str(getattr(event, "chat_id", "")
                                  or "")
                    deleted = [str(d) for d in
                               (getattr(event, "deleted_ids", None)
                                or [])]
                    if not deleted or not chat_id:
                        return  # unattributable deletions journal
                        # against nothing — skip, never guess a chat
                    if not chat_id.startswith("-"):
                        # A DM deletion (§15 personal surface): the
                        # group sensors never see DMs, but the
                        # owner's DM antidelete cache does — the
                        # runtime's personal hook consumes this
                        # service message and journals the recovery
                        # for the owner alone.
                        handler(ChatMessage(
                            chat=ChatRef(platform=self.name,
                                         chat_id=chat_id,
                                         kind=ChatKind.DM,
                                         title="",
                                         peer=chat_id),
                            incoming=True, text="", sender="",
                            sender_id="",
                            meta={"service": "delete",
                                  "deleted_ids": deleted,
                                  "sender_deleted": True,
                                  "deleted_for_everyone": True,
                                  "deleted_message_id":
                                      deleted[0] if deleted else "",
                                  "deleted_message_ids": deleted,
                                  "envelope": None}))
                        return
                    _log.info("telegram: %d message(s) deleted in "
                              "%s", len(deleted), chat_id)
                    handler(ChatMessage(
                        chat=ChatRef(platform=self.name,
                                     chat_id=chat_id,
                                     kind=ChatKind.GROUP,
                                     title=""),
                        incoming=True, text="", sender="",
                        sender_id="",
                        meta={"service": "delete",
                              "deleted_ids": deleted,
                              "sender_deleted": True,
                              "deleted_for_everyone": True,
                              "deleted_message_id":
                                  deleted[0] if deleted else "",
                              "deleted_message_ids": deleted,
                              "envelope": None}))

                # Inline-button taps (AA-77): the userbot's own
                # messages now carry real inline keyboards (see
                # _inline_markup), and a tap comes back as a
                # CallbackQuery — route it through the same pipeline
                # as a typed command.  Guarded: an ancient Telethon
                # without the event class logs once instead of
                # taking the whole surface down.
                _cb_event_cls = getattr(events, "CallbackQuery", None)
                if _cb_event_cls is not None:
                    @client.on(_cb_event_cls())
                    async def on_callback(event: Any) -> None:
                        await self._handle_callback_query(event, handler)
                else:
                    _log.warning("telegram: Telethon has no "
                                 "CallbackQuery event — inline "
                                 "buttons on this surface are "
                                 "send-only")

                # Identity-change feed (member intel): a username
                # or display-name change arrives here the moment
                # Telegram broadcasts it — no message from the
                # member needed, so a silent rename is caught
                # while the member says nothing.  Guarded like
                # CallbackQuery: an old Telethon without the event
                # class logs once instead of taking the surface
                # down.  The runtime fans it out to every group
                # whose ledger knows the member; nothing replies.
                _uu_event_cls = getattr(events, "UserUpdate", None)
                if _uu_event_cls is not None:
                    @client.on(_uu_event_cls())
                    async def on_user_update(event: Any) -> None:
                        facts = self._user_update_facts(event)
                        if facts is None:
                            return
                        handler(ChatMessage(
                            chat=ChatRef(platform=self.name,
                                         chat_id=facts["user_id"],
                                         kind=ChatKind.DM,
                                         title="",
                                         peer=facts["user_id"]),
                            incoming=True, text="", sender="",
                            sender_id=facts["user_id"],
                            meta={"service": "user_update",
                                  "user_id": facts["user_id"],
                                  "username": facts["username"],
                                  "name": facts["name"],
                                  "online": facts["online"],
                                  "photo_id": facts.get(
                                      "photo_id") or "",
                                  "envelope": None}))
                else:
                    _log.warning("telegram: Telethon has no "
                                 "UserUpdate event — identity "
                                 "changes are caught only when the "
                                 "member next messages")

                await client.run_until_disconnected()
            finally:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass

        try:
            asyncio.run(_loop())
        except Exception as exc:  # noqa: BLE001 - surfaced to the guarded runner
            if self.stopped:
                return
            raise exc

    def _activity_ok(self) -> tuple[bool, str]:
        """Liveness: the MTProto client must still be connected.

        Telethon auto-reconnects internally, but when it gives up,
        ``run_until_disconnected()`` returns and the guarded runner
        restarts the adapter — the window that matters here is a live
        thread whose client silently dropped. ``is_connected()`` is a
        cheap synchronous check on the client object.
        """
        client = getattr(self, "_client", None)
        if client is None:
            return True, "connecting, no client yet"
        try:
            connected = client.is_connected()
        except Exception:  # noqa: BLE001 - a failed probe is a failed check
            return False, "is_connected() probe failed"
        if not connected:
            return False, "Telethon client is disconnected"
        return True, "connected"

    def _deliver_owner_echo(self, event: Any, handler: IncomingHandler) -> None:
        """Deliver an owner-sent group/DM message as an own-echo.

        Register #28 (owner-replied suppression): until now every
        non-self-chat outgoing event was dropped, so on the MTProto
        surface Devon could not know the owner had answered — she
        replied over him. The echo carries ``incoming=False`` and
        ``own_message`` meta; the runtime records it in the
        owner-reply ledger and the brain never treats it as a turn
        to answer. Devon's OWN sends are skipped via ``_sent_ids``
        (the loop guard), service messages via the action check.
        Never raises: an echo fault must not break the event loop.
        """
        try:
            message = getattr(event, "message", None) or event
            if getattr(message, "action", None):
                return
            try:
                mid = int(getattr(message, "id", 0) or 0)
            except (TypeError, ValueError):
                mid = 0
            if mid and mid in self._sent_ids:
                return
            chat_id = str(getattr(event, "chat_id", "") or "")
            if not chat_id:
                return
            reply_head = getattr(message, "reply_to", None)
            reply_to = str(
                getattr(reply_head, "reply_to_msg_id", None)
                or getattr(reply_head, "id", "") or "")
            text = str(getattr(message, "message", None)
                       or getattr(message, "text", "") or "")
            kind = (ChatKind.DM if not chat_id.startswith("-")
                    else ChatKind.GROUP)
            # dupfix2: the peer-is-a-bot stamp is the signal that
            # survives split hosting with no shared config — the
            # runtime's peer-bot-DM verdict reads it instead of
            # trusting companion ids that a long-running adapter
            # may predate. The peer entity is right here on the
            # event; the companion set is only the fallback.
            # dupfix2 / double-send-apps: the peer-is-a-bot stamp
            # is tri-state, and the runtime reads it that way —
            # True is proven bot, False is proven human (the echo
            # branch executes at once on it), and ABSENT is
            # unknown (the echo defers). The old code stamped
            # False whenever the peer entity was unresolved and
            # the companion set was empty — the live shape — so
            # the runtime read 'not proven a bot' as 'proven
            # human' and executed the echo at once while the
            # bot's own copy also handled it: the DM double.
            # A chat id NOT in the companion set proves nothing
            # either (the set may be incomplete) — only
            # membership proves bot-ness.
            peer_is_bot: bool | None = None
            _peer = getattr(event, "chat", None)
            # getattr: half-built adapters in tests never ran
            # __init__, so the set may not exist — the stamp is
            # best-effort, never a reason to drop an echo.
            _companion = getattr(self, "_companion_bot_ids", None) or ()
            if _peer is not None:
                # dm-proof-gap (candidate c): stamp False ONLY
                # when the peer entity positively carries a .bot
                # attribute that is False — a resolved human
                # User, whose echo the runtime may execute at
                # once. An entity WITHOUT a .bot attribute (a raw
                # dict, a partial Telethon entity, a type that
                # carries no bot flag) stamps NOTHING: unknown,
                # so the runtime defers instead of executing at
                # once. The old getattr default stamped such an
                # entity as proven human.
                if hasattr(_peer, "bot"):
                    peer_is_bot = bool(_peer.bot)
            elif str(chat_id).lstrip("-").isdigit() \
                    and int(chat_id) in _companion:
                peer_is_bot = True
            echo_meta: dict = {"own_message": True,
                               "from_owner": True,
                               "reply_to": reply_to}
            if peer_is_bot is not None:
                echo_meta["peer_is_bot"] = bool(peer_is_bot)
            echo = ChatMessage(
                chat=ChatRef(platform=self.name, chat_id=chat_id,
                             kind=kind),
                incoming=False,
                text=text,
                sender="owner",
                sender_id=str(self._me_id or ""),
                reply_to=reply_to,
                message_id=str(mid or getattr(message, "id", "") or ""),
                ts=(time.time() if not getattr(message, "date", None)
                    else message.date.timestamp()),
                meta=echo_meta,
            )
            self._deliver(handler, echo)
        except Exception as exc:  # noqa: BLE001 - echo is bookkeeping, never fatal
            record_failure("telegram.TelegramAdapter._deliver_owner_echo", exc)

    def _deliver_peer_post(self, event: Any, message: Any,
                           handler: IncomingHandler) -> None:
        """Deliver a bot's post as an observation, never a turn
        (dupfix2; groups since dupfix3). The runtime's peer-answer
        deferral resolves on it — did the primary answer the
        owner's command in that chat? — and the runtime's bot-turn
        law would drop it as a turn even if it arrived shaped as
        one. The kind follows the chat: a DM peer is the bot
        itself, a negative chat id is a group room. Never raises:
        an observation fault must not break the event loop."""
        try:
            chat_id = str(getattr(event, "chat_id", "") or "")
            if not chat_id:
                return
            kind = (ChatKind.GROUP if chat_id.startswith("-")
                    else ChatKind.DM)
            reply_head = getattr(message, "reply_to", None)
            reply_to = str(
                getattr(reply_head, "reply_to_msg_id", None)
                or getattr(reply_head, "id", "") or "")
            sender_id = ""
            for candidate in (
                    getattr(event, "sender_id", None),
                    getattr(message, "sender_id", None)):
                if candidate is not None:
                    sender_id = str(candidate)
                    break
            try:
                mid = int(getattr(message, "id", 0) or 0)
            except (TypeError, ValueError):
                mid = 0
            text = str(getattr(message, "raw_text", None)
                       or getattr(message, "message", None)
                       or getattr(message, "text", "") or "")
            obs = ChatMessage(
                chat=ChatRef(platform=self.name, chat_id=chat_id,
                             kind=kind),
                incoming=True,
                text=text,
                sender="",
                sender_id=sender_id,
                reply_to=reply_to,
                message_id=str(mid or getattr(message, "id", "") or ""),
                ts=(time.time() if not getattr(message, "date", None)
                    else message.date.timestamp()),
                meta={"service": "peer_post", "observe_only": True,
                      "peer_is_bot": True, "reply_to": reply_to},
            )
            self._deliver(handler, obs)
        except Exception as exc:  # noqa: BLE001 - observation is bookkeeping
            record_failure("telegram.TelegramAdapter._deliver_peer_post", exc)

    async def _handle_inbound(self, event: Any, client: Any, handler: IncomingHandler, *,
                              allow_check: bool) -> None:
        """Process one NewMessage event and deliver it to the handler.

        Telethon hands the handler an *Event* object in most builds, but some
        versions pass the raw *Message* — support both shapes.  The chat
        entity is resolved through the CLIENT (``client.get_entity(chat_id)``)
        rather than ``event.get_entity()``, which does not exist on every
        Telethon version; a missing method there used to drop every inbound
        message silently.

        Fallback chain (DM chats from unknown users break get_entity):
        1. event.chat / event.sender (already resolved by Telethon)
        2. input_chat / input_sender (Telethon internal refs)
        3. client.get_entity(chat_id) (the original method)
        4. Synthesize a minimal entity from event IDs (last resort —
           keeps the message alive even when Telethon can't resolve the user)"""
        message = getattr(event, "message", None) or event
        chat_id = str(getattr(event, "chat_id", "") or "")
        # ── at-most-once inbound ─────────────────────────────────────
        # Telethon can deliver the same Telegram message twice (channel
        # difference fetch on reconnect, update replay). Drop the replay
        # here so nothing downstream ever sees the message twice — the
        # dashboard, the brain, and the game engine all get exactly one
        # copy. This is delivery guarantee, not UI deduplication.
        try:
            _mid = int(getattr(message, "id", 0) or 0)
        except (TypeError, ValueError):
            _mid = 0
        # An EDIT of a message is a new version, not a replay
        # (dupfix4 D2): the primary's pick-list answer arrives as
        # an edit of its ack, and the dedupe below swallows it
        # because the ack's id was already seen — so the pick-list
        # answer can never be observed as a peer post, even when
        # the ack was. A recognised bot edit bypasses the dedupe
        # and is delivered as a peer_post observation (never a
        # turn); an unrecognised edit still falls through to the
        # dedupe, so a human's edited message keeps today's
        # behaviour and never becomes a second turn.
        if getattr(event, "_devon_edited", False) and (
                self._sender_is_bot(event, message)
                or self._peer_is_bot_dm(chat_id)):
            self._deliver_peer_post(event, message, handler)
            return
        if _mid and self._note_inbound_seen(chat_id, _mid):
            _log.debug(
                "telegram: skipping replayed message id=%s in chat_id=%s",
                _mid, chat_id,
            )
            return
        # ── bot self-reply loop guard ──────────────────────────────────
        # When the companion BotFather bot runs alongside this userbot, the
        # bot's outgoing messages arrive here as incoming (different account).
        # Processing them would make the bot reply to itself in a loop.
        # A bot's post is delivered — as an OBSERVATION, never a turn
        # (dupfix2): the runtime's peer-answer deferral resolves on it
        # (did the primary answer the owner's command in that chat?),
        # and the runtime's bot-turn law drops anything that arrives
        # shaped as a turn anyway. DMs AND groups alike (dupfix3):
        # the old group drop swallowed the bot's answer, so a pending
        # group deferral could never resolve by observation and the
        # 8s side failed over into a second answer. The peer is
        # recognised by sender OR by the DM chat id itself
        # (_peer_is_bot_dm) — the chat id needs no entity resolution
        # and no .bot flag.
        # helpdup2: log the routing decision for every group post —
        # companion-set size, sender id, verdict — so the live log
        # can prove the guard instead of leaving it to inference.
        # Peer posts are rare (only a bot's own posts), so the
        # recognised branch also logs at INFO; the unrecognised
        # branch rides the debug routing-decision log below.
        _is_bot_post = self._sender_is_bot(event, message) \
            or self._peer_is_bot_dm(chat_id)
        if str(chat_id or "").startswith("-"):
            _companions_n = len(
                getattr(self, "_companion_bot_ids", None) or ())
            _log.debug(
                "telegram: peer-post routing decision chat_id=%r "
                "sender_id=%r companions=%d is_bot_post=%s",
                chat_id, getattr(event, "sender_id", None),
                _companions_n, _is_bot_post)
        if _is_bot_post:
            _log.info(
                "telegram: peer post recognised in chat_id=%s "
                "sender_id=%s — delivering as observation, never a turn",
                chat_id, getattr(event, "sender_id", None))
            self._deliver_peer_post(event, message, handler)
            return
        entity = None

        # Try to get entity from the event first (already resolved by Telethon)
        event_chat = getattr(event, "chat", None)
        event_sender = getattr(event, "sender", None)

        # For DMs, try sender first (the person who messaged us).
        # For groups/channels, prefer the chat entity (the group itself).
        # Check chat kind to decide: if it looks like a group/channel, use chat;
        # otherwise (DM), use sender.
        if event_chat is not None:
            is_group_or_channel = (
                getattr(event_chat, "megagroup", False)
                or getattr(event_chat, "gigagroup", False)
                or getattr(event_chat, "channel", False)
            )
            if is_group_or_channel:
                entity = event_chat
            elif event_sender is not None:
                entity = event_sender
            else:
                entity = event_chat
        elif event_sender is not None:
            # CRITICAL: only fall back to the sender for DMs. If the original
            # chat_id looks like a group (negative), event_chat being None
            # means Telethon couldn't resolve the GROUP — using event_sender
            # here would make entity.id the sender's user ID, and the later
            # `chat_id = str(entity.id)` overwrite would redirect the message
            # to the sender's DM instead of the group.
            # (This was the persistent group→DM redirect bug.)
            _cid = (chat_id or "").strip()
            _looks_like_group = _cid.startswith("-")
            if not _looks_like_group:
                entity = event_sender
            else:
                _log.debug(
                    "telegram: event_chat is None for group chat_id=%s — "
                    "skipping event_sender fallback (would redirect to DM)",
                    chat_id,
                )

        # Last resort: try input_chat or input_sender.
        # CRITICAL ORDER: input_chat FIRST. For a group message, input_sender
        # is the SENDER's peer (their DM), not the group. If we resolve
        # input_sender first and it succeeds, the message gets misclassified
        # as a DM and replies go to the sender's inbox instead of the group.
        # (This was the persistent group→DM redirect bug.)
        if entity is None:
            input_chat = getattr(event, "input_chat", None)
            input_sender = getattr(event, "input_sender", None)

            _log.debug(
                "telegram: entity resolve via input peers chat_id=%s "
                "input_chat=%r input_sender=%r is_group=%r is_channel=%r",
                chat_id, input_chat, input_sender,
                getattr(event, "is_group", None),
                getattr(event, "is_channel", None),
            )

            if input_chat is not None:
                entity = await self._timed_get_entity(input_chat)
                if entity is not None:
                    _log.debug(
                        "telegram: entity resolved via input_chat chat_id=%s -> %r",
                        chat_id, getattr(entity, "id", None),
                    )

            if entity is None and input_sender is not None:
                # Same guard as the event_sender fallback above: for a group
                # chat_id, resolving input_sender yields the sender's user —
                # misclassifying the message as a DM. Only use it for DMs.
                _cid2 = (chat_id or "").strip()
                if not _cid2.startswith("-"):
                    entity = await self._timed_get_entity(input_sender)
                    if entity is not None:
                        _log.debug(
                            "telegram: entity resolved via input_sender chat_id=%s -> %r",
                            chat_id, getattr(entity, "id", None),
                        )
                else:
                    _log.debug(
                        "telegram: skipping input_sender resolve for group "
                        "chat_id=%s (would redirect to DM)",
                        chat_id,
                    )

        # Fallback: resolve through client using chat_id (timed + cached,
        # so a later message from the same chat is instant)
        if entity is None:
            try:
                peer: Any = chat_id
                if chat_id.lstrip("-").isdigit() and not chat_id.startswith("@"):
                    peer = int(chat_id)
            except (TypeError, ValueError):
                peer = chat_id
            entity = await self._timed_get_entity(peer)

        # FINAL FALLBACK: synthesize a minimal entity from event data.
        # This keeps DM messages alive even when Telethon can't resolve
        # the user (fresh session, user not cached, privacy settings).
        if entity is None:
            # CRITICAL: use the CHAT id (event.chat_id), not the sender id.
            # The old code preferred event.sender_id here, which for a group
            # message is the SENDER's user ID — synthesizing a DM entity for
            # a group chat. The runtime then treated the message as a DM and
            # every reply went to the sender's inbox instead of the group.
            # (This was the group→DM redirect bug.)
            target_id = chat_id or str(getattr(event, "sender_id", "") or "")
            if target_id:
                # Build a minimal synthetic entity
                from types import SimpleNamespace
                # Detect group vs DM from the event so _kind_for() classifies
                # the synthetic entity correctly.
                is_group = bool(
                    getattr(event, "is_group", False)
                    or getattr(event, "is_channel", False)
                )
                sender_username = ""
                sender_first_name = f"user_{target_id}"

                # Try to extract username from the message's sender info
                msg_from = getattr(message, "from_id", None) or getattr(message, "peer_id", None)
                if msg_from is not None:
                    from_user_id = getattr(msg_from, "user_id", None) or target_id
                    sender_first_name = f"user_{from_user_id}"

                entity = SimpleNamespace(
                    id=int(str(target_id).lstrip("-")),
                    first_name=sender_first_name,
                    last_name=None,
                    username=sender_username,
                    title=None,
                    megagroup=is_group,
                    gigagroup=False,
                    channel=is_group,
                    is_forum=False,
                )
                _log.info(
                    "telegram: synthesized minimal entity for chat_id=%s (user not cached, group=%s)",
                    chat_id,
                    is_group,
                )
            else:
                _log.warning(
                    "telegram: DROPPED inbound chat_id=%s — all entity resolve methods failed",
                    chat_id,
                )
                return

        # ── Finalize chat identity: kind + canonical chat_id ──
        # NOTE on ordering: kind must be resolved BEFORE the input-entity
        # cache below, because the cache decision depends on whether this
        # is a group (never cache the sender's DM peer under a group id).
        orig_chat_id = (chat_id or "").strip()
        entity_id = str(getattr(entity, "id", ""))
        kind = _event_kind_override(_kind_for(entity), event)
        event_is_group = bool(getattr(event, "is_group", False))
        chat_id = _canonical_chat_id(orig_chat_id, entity_id, kind)
        if allow_check and self.chat_allow and not any(
            c == chat_id or c == chat_id.lstrip("-") for c in self.chat_allow
        ):
            _log.info(
                "telegram: ignoring message in %s (id=%s) — not in NM_CHAT_TELEGRAM_CHATS",
                getattr(entity, "title", None) or chat_id,
                chat_id,
            )
            return
        # ── diagnostic: log full routing decision for group messages ──
        # The user reported group commands going to DM. This logs every
        # data point in the routing chain so we can see exactly where a
        # group message gets misclassified.
        _log.debug(
            "telegram: inbound routing decision "
            "event.chat_id=%r event.sender_id=%r event.is_group=%r event.is_channel=%r "
            "entity.id=%r entity.megagroup=%r entity.channel=%r entity.title=%r "
            "kind=%r final_chat_id=%r",
            getattr(event, "chat_id", None),
            getattr(event, "sender_id", None),
            getattr(event, "is_group", None),
            getattr(event, "is_channel", None),
            getattr(entity, "id", None),
            getattr(entity, "megagroup", None),
            getattr(entity, "channel", None),
            getattr(entity, "title", None),
            kind,
            chat_id,
        )

        # Cache the input entity for outbound sends. Telethon's get_entity()
        # fails for users not in the session cache, but we can use the input
        # peer from received messages to send replies.
        #
        # CRITICAL: never cache input_sender under a group chat's ID. If
        # input_chat is missing on a group message and we fall back to
        # input_sender, the group's cache entry points at the sender's DM
        # peer — and every later reply to that group lands in the DM instead.
        # (This was the group→DM redirect bug.) The check below uses the
        # FINAL kind (which accounts for basic groups resolved without
        # entity flags), not the raw entity flags.
        input_chat = getattr(event, "input_chat", None)
        if kind in (ChatKind.GROUP, ChatKind.CHANNEL):
            input_entity = input_chat
        else:
            input_entity = input_chat or getattr(event, "input_sender", None)
        if input_entity is not None:
            self._cache_input_entity(chat_id, input_entity)
            _log.debug("telegram: cached input entity for chat_id=%s", chat_id)
        text = getattr(message, "raw_text", None) or ""
        media: list[MediaRef] = []
        # Media that ARRIVED but was not fetched (gate skip, failed
        # or empty download). Until 2026-11-06 that fact died here:
        # the message proceeded with media=[] and the brain — and
        # the model speaking as the owner — could not tell "no
        # photo was sent" from "a photo was sent and we dropped
        # it". Stamped on the ChatMessage meta instead, so the
        # brain records the arrival honestly.
        media_unavailable: list[dict] = []

        def _note_media_missed() -> None:
            if getattr(message, "photo", None) is not None:
                _mkind = "image"
            elif getattr(message, "voice", None) is not None:
                _mkind = "voice"
            else:
                _mkind = _kind_for_mime(
                    str(getattr(doc, "mime_type", "") or ""))
            media_unavailable.append(
                {"kind": _mkind, "reason": "download_failed"})

        if getattr(message, "media", None):
            # Download gates: groups flood media (spam groups post a photo
            # every few seconds) — by default we only pull media in DMs, and
            # never pull files above the cap.
            doc_size = 0
            doc = getattr(getattr(message, "media", None), "document", None)
            if doc is not None:
                doc_size = int(getattr(doc, "size", 0) or 0)
            if not media_download_allowed(kind, doc_size, self.media_in_groups, media_max_mb_live(self.media_max_mb)):
                _log.debug("telegram: skipping media download (group/size gate)")
                _note_media_missed()
            else:
                try:
                    fname = f"tg-{int(time.time() * 1000)}-{len(media)}"
                    path = await client.download_media(
                        message,
                        file=os.path.join(self.media_dir, fname))
                    if path:
                        if not path.endswith(tuple(_MIME_HINTS)):
                            ext = os.path.splitext(str(path))[1]
                            if not ext:
                                path = f"{path}.bin"
                        mime = _mime_for_download(
                            str(path),
                            str(getattr(doc, "mime_type", "") or ""))
                        # Telethon voice-note detection: a Telegram
                        # ``voice`` message is a spoken note, never a song
                        # clip. Telethon exposes it as message.voice, or as
                        # a DocumentAttributeAudio with voice=True. Without
                        # this, voice notes collapse to kind="audio" and
                        # the brain sees a bare "audio: ..." note and can
                        # hallucinate a music-ID reply. Defensive: any
                        # unexpected shape falls back to the MIME kind.
                        _is_voice = False
                        try:
                            _voice_attr = getattr(message, "voice", None)
                            # Real Telethon: message.voice is a
                            # DocumentAttributeAudio with voice=True, or
                            # None. ``is True`` (not truthy) so a Mock's
                            # auto-created attribute can't false-positive.
                            if _voice_attr is not None and getattr(
                                    _voice_attr, "voice", False) is True:
                                _is_voice = True
                            else:
                                for _attr in (getattr(doc, "attributes", None)
                                              or []):
                                    if getattr(_attr, "voice", False) is True:
                                        _is_voice = True
                                        break
                        except Exception as exc:  # noqa: BLE001 - best-effort
                            record_failure('telegram.TelegramAdapter._handle_inbound', exc)
                            _is_voice = False
                        _kind = "voice" if _is_voice else _kind_for_mime(mime)
                        media.append(
                            MediaRef(
                                path=str(path),
                                mime=mime,
                                kind=_kind,
                                is_voice=_is_voice,
                            )
                        )
                    else:
                        _note_media_missed()
                except Exception as exc:  # noqa: BLE001 - media is best-effort
                    _log.debug("telegram media download failed: %s", exc)
                    _note_media_missed()
        # Replied-to media (the /sticker · /steal · /convert
        # family): a reply is the only chance to reach the quoted
        # message's bytes on this surface — there is no
        # get-by-message-id the resolver could call later, so the
        # replied message is fetched and downloaded NOW, under
        # the same gates as the message's own media, and carried
        # as replied_media_local meta for the resolver.  The Bot
        # API surface gets the same result from reply_to_message
        # file ids; before this, the userbot silently dropped it
        # and every reply-media command fell back to usage text.
        replied_local: dict[str, Any] = {}
        if getattr(message, "reply_to", None) is not None:
            try:
                _get_reply = getattr(
                    message, "get_reply_message", None)
                if callable(_get_reply):
                    _replied_msg = _get_reply()
                    if asyncio.iscoroutine(_replied_msg):
                        _replied_msg = await _replied_msg
                    if _replied_msg is not None and getattr(
                            _replied_msg, "media", None):
                        _rdoc = getattr(_replied_msg.media,
                                        "document", None)
                        _rsize = int(getattr(
                            _rdoc, "size", 0) or 0)
                        if not media_download_allowed(
                                kind, _rsize, self.media_in_groups,
                                media_max_mb_live(self.media_max_mb)):
                            _log.debug(
                                "telegram: skipping replied media "
                                "download (group/size gate)")
                        else:
                            _rfname = (
                                f"tg-reply-{int(time.time() * 1000)}")
                            _rpath = await client.download_media(
                                _replied_msg,
                                file=os.path.join(
                                    self.media_dir, _rfname))
                            if _rpath:
                                _rmime = _mime_for_download(
                                    str(_rpath),
                                    str(getattr(
                                        _rdoc, "mime_type", "")
                                        or ""))
                                _rkind = _kind_for_mime(_rmime)
                                if getattr(
                                        _replied_msg, "voice",
                                        None) is not None:
                                    _rkind = "voice"
                                replied_local = {
                                    "path": str(_rpath),
                                    "kind": _rkind,
                                    "mime": _rmime,
                                    "name": os.path.basename(
                                        str(_rpath)),
                                }
            except Exception as exc:  # noqa: BLE001 - best-effort
                _log.debug("telegram replied media download "
                           "failed: %s", exc)
        # Self-destruct TTL, read early: a view-once DM whose media
        # could not be downloaded (expired file reference, a gated
        # download) must NOT die at the drop below — the §15
        # personal surface needs the message to journal the miss,
        # the same honest record WhatsApp keeps.  Groups keep the
        # drop: the personal surface is DM-only.
        _ttl_early = 0
        try:
            _ttl_early = int(getattr(
                getattr(message, "media", None), "ttl_seconds", 0)
                or 0)
        except (TypeError, ValueError):
            _ttl_early = 0
        if not text and not media and not (
                _ttl_early and kind == ChatKind.DM):
            _log.info("telegram: DROPPED inbound chat_id=%s — message has no text or media", chat_id)
            return
        title = getattr(entity, "title", None) or getattr(entity, "first_name", None) or ""

        # For DMs, the sender is the same as the chat entity. For groups, we need
        # to get the actual sender from the message.
        sender_entity = getattr(event, "sender", None)
        # Cross-check: Telethon can hand us the GROUP/CHANNEL entity as
        # `event.sender` instead of the human sender (channels and
        # channel-like supergroups). A mismatch against the event's
        # numeric sender id means the entity is NOT the message's author —
        # treat it as unresolvable so the event.sender_id fallback below
        # attributes the message to the real human sender.
        if not _sender_entity_matches(
            sender_entity, getattr(event, "sender_id", None)
        ):
            if sender_entity is not None:
                _log.debug(
                    "telegram: sender entity mismatch — entity.id=%s != "
                    "event.sender_id=%s; treating sender as unresolvable",
                    getattr(sender_entity, "id", "?"),
                    getattr(event, "sender_id", "?"),
                )
                sender_entity = None
        if sender_entity is not None:
            first = getattr(sender_entity, "first_name", None) or ""
            last = getattr(sender_entity, "last_name", None) or ""
            sender_name = (first + " " + last).strip()
            if not sender_name:
                sender_name = getattr(sender_entity, "username", None) or title
            # Stable numeric Telegram user id — game identity keys off
            # this so display-name changes don't split profiles.
            sender_id = str(getattr(sender_entity, "id", "") or "")
            # Platform handle (no "@") — stored on the game profile for
            # @mention lookup. Same on every endpoint.
            sender_username = str(
                getattr(sender_entity, "username", None) or "")
        else:
            sender_id = ""
            sender_username = ""
            # Sender entity unresolvable — fall back to numeric IDs on the
            # event so game identity (and anything else keyed on sender_id)
            # doesn't fork into name-keyed phantom profiles like
            # `telegram:Mary`.
            #
            # Two legs, different scope:
            # 1. event.sender_id — the human who sent the message. Valid for
            #    DMs AND groups (a group /game must still attribute to the
            #    human sender). Only positive ids: negative sender ids are
            #    channel/group entities, not humans — never use those.
            # 2. chat_id as sender_id — DM-ONLY. In a DM the chat IS the user;
            #    in a group the chat is the group, and using it here would
            #    misattribute the message. Explicitly excluded for groups.
            evt_sender_id = str(getattr(event, "sender_id", "") or "")
            if evt_sender_id.isdigit():
                sender_id = evt_sender_id
            elif kind == ChatKind.DM and not event_is_group:
                if chat_id and chat_id.lstrip("-").isdigit():
                    sender_id = chat_id
            # Display name for an unresolvable sender: in a DM the chat
            # title IS the peer (= the sender), so it's the right label.
            # In a group the title is the GROUP's name — using it as the
            # sender's name misattributes the message ("xauusd_sentinel_
            # signal is already at the table") and, under the userbot's
            # name authority, clobbers the sender's canonical game profile
            # name with the group title.  Use a neutral `user_<id>`
            # placeholder instead; downstream layers resolve the real
            # display name from the stored profile.
            if kind == ChatKind.DM and not event_is_group:
                sender_name = title
            elif sender_id:
                sender_name = f"user_{sender_id}"
            else:
                sender_name = title
            if sender_id:
                _log.debug(
                    "telegram: sender_id fallback — using %s "
                    "(sender entity unresolvable, kind=%s)",
                    sender_id,
                    kind,
                )
        # Any bot sender — not just Devon's own companion bots — is
        # an observation, never a turn (2026-12-13: a third-party
        # signal bot's 128 warmup lines fell through the
        # companion-only early guard and filled the chat's rate
        # window as ordinary inbound). The resolved sender entity's
        # ``.bot`` flag is the authority: the early guard only sees
        # ``event.sender``, which Telethon often leaves unresolved
        # even when the entity resolves fine below. A bot post that
        # reaches here is delivered as a peer_post observation (the
        # runtime's deferral still resolves on it); the gateway's
        # machine-chatter filter drops warmup text earlier still.
        _sender_is_bot = bool(
            (sender_entity is not None
             and getattr(sender_entity, "bot", False))
            or (getattr(event, "sender", None) is not None
                and getattr(getattr(event, "sender", None),
                            "bot", False)))
        if _sender_is_bot:
            self._deliver_peer_post(event, message, handler)
            return
        # Forum-topic detection (best effort): in a forum supergroup, replies
        # inside a topic carry reply_to pointing at the topic's anchor.
        thread_id = ""
        if self.threads_enabled and kind == ChatKind.GROUP:
            is_forum = bool(getattr(entity, "is_forum", False)) or (
                bool(getattr(entity, "is_channel", False))
                and bool(getattr(entity, "megagroup", False))
            )
            if is_forum:
                reply_to = getattr(message, "reply_to", None)
                if reply_to is not None and getattr(reply_to, "id", 0):
                    thread_id = str(reply_to.id)
        # Group service events (DESIGN §1): Telethon delivers joins
        # and leaves as message actions, not text — surface them in
        # meta so the group surface's welcome/ledger organs fire.
        service_meta: dict = {}
        _action = getattr(message, "action", None)
        if _action is not None:
            _action_name = type(_action).__name__
            if _action_name in ("MessageActionChatAddUser",
                                "MessageActionChatJoinedByLink"):
                _users = [str(u) for u in
                          (getattr(_action, "users", None) or [])]
                if not _users and sender_id:
                    _users = [sender_id]
                # Acceptance (§28) judges joins on identity facts
                # — a bare id can't be judged.  Resolve each
                # joined user's entity while we're here (bounded,
                # best-effort: a miss keeps the id-only entry and
                # the criteria read as unknown, never as failed).
                _members = []
                for _u in _users[:10]:
                    _entry = {"id": _u, "username": "", "name": "",
                              "first_name": "", "last_name": "",
                              "is_bot": False}
                    try:
                        _client = client or getattr(
                            self, "_client", None)
                        if _client is not None:
                            _ent = await _client.get_entity(int(_u))
                            _first = str(getattr(
                                _ent, "first_name", "") or "")
                            _last = str(getattr(
                                _ent, "last_name", "") or "")
                            _entry.update({
                                "username": str(getattr(
                                    _ent, "username", "") or ""),
                                "name": _first,
                                "first_name": _first,
                                "last_name": _last,
                                "is_bot": bool(getattr(
                                    _ent, "bot", False)),
                                "has_photo": bool(
                                    getattr(_ent, "photo", None)
                                    is not None and getattr(
                                        getattr(_ent, "photo",
                                                None),
                                        "photo_id", None))})
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "telegram.mtproto_join_enrich", exc)
                    _members.append(_entry)
                service_meta = {
                    "service": "join",
                    "new_members": _members}
            elif _action_name == "MessageActionChatDeleteUser":
                service_meta = {
                    "service": "leave",
                    "left_member": {
                        "id": str(getattr(_action, "user_id", "")
                                  or ""),
                        "username": "", "name": ""}}
            elif _action_name == "MessageActionTopicCreate":
                # Forum topic birth (§16 P5).  MTProto carries
                # no is_name_implicit flag — the record notes
                # the topic; the rename duty's trigger is the
                # bot surface's flag, so implicit stays False
                # here and the duty never fires off this
                # surface's word alone.
                service_meta = {
                    "service": "forum_topic_created",
                    "topic": {
                        "title": str(getattr(_action, "title", "")
                                     or ""),
                        "icon_color": getattr(_action,
                                              "icon_color", None),
                        "implicit": False},
                    "thread_id": str(getattr(message, "id", "")
                                     or "")}
        # Defense envelope (brief §1.3) + the antiedit marker when
        # this delivery is an edit event (see the MessageEdited
        # registration in the connect loop).
        service_meta["envelope"] = _mtproto_envelope(message, text)
        if replied_local:
            service_meta["replied_media_local"] = replied_local
        if getattr(event, "_devon_edited", False):
            service_meta["edited"] = True
        # Self-destructing media (view-once photos, TTL media in
        # DMs and secret chats): the media above was downloaded on
        # arrival, so the file exists NOW — the §15 personal
        # surface preserves it into the owner's store when its
        # toggle is on.  Surface the TTL so it can tell.
        try:
            _ttl = getattr(getattr(message, "media", None),
                           "ttl_seconds", None)
            if _ttl:
                service_meta["ttl_seconds"] = int(_ttl)
                if not media:
                    # TTL media that never reached disk: the
                    # personal surface journals the miss.
                    service_meta["view_once_media_missing"] = True
        except Exception:  # noqa: BLE001 - a stamp, never a failure
            pass
        if media_unavailable:
            service_meta["media_unavailable"] = media_unavailable
        # Bot-ness for the gateway's machine-chatter filter: False
        # here by construction — a resolved bot sender returned
        # above as a peer_post observation — but the stamp records
        # that the check ran, and an unresolvable sender stays
        # honestly unknown (False) rather than guessed.
        service_meta["sender_is_bot"] = bool(_sender_is_bot)
        # Saved Messages is this surface's self-chat (wave 18
        # generalization): stamp it with the same verdict the
        # WhatsApp adapter stamps, so gateway owner tests, the
        # system-notification exemption, and the runtime operator
        # test agree on every surface instead of each re-deriving
        # it from chat-id shape. Only the account's own id in a
        # DM qualifies — a group id never does.
        if kind == ChatKind.DM and getattr(self, "_me_id", None) \
                and str(chat_id) == str(self._me_id):
            service_meta["self_chat"] = True
            service_meta["from_owner"] = True
        # Shared contact card (MTProto MessageMediaContact,
        # duck-typed): same closed shape / gateway door as
        # the Bot API stamp.  vCard body never rides meta.
        _media_obj = getattr(message, "media", None)
        if _media_obj is not None and "Contact" in type(
                _media_obj).__name__ and getattr(
                _media_obj, "phone_number", ""):
            service_meta["shared_contact"] = {
                "phone": str(getattr(
                    _media_obj, "phone_number", ""))[:32],
                "name": str(getattr(
                    _media_obj, "first_name", "") or "")[:120],
                "user_id": str(getattr(
                    _media_obj, "user_id", "") or "")[:64]}
        handler_msg = ChatMessage(
            chat=ChatRef(
                platform=self.name,
                chat_id=chat_id,
                kind=kind,
                title=str(title),
                peer=str(getattr(entity, "username", None) or chat_id) if kind == ChatKind.DM else "",
                thread_id=thread_id,
            ),
            incoming=True,
            text=text,
            sender=str(sender_name),
            sender_id=sender_id,
            sender_username=sender_username,
            mentioned=self._mentions_me(text),
            media=media,
            reply_to=str(getattr(getattr(message, "reply_to", None), "id", "") or ""),
            message_id=str(getattr(message, "id", "")),
            ts=(time.time() if not getattr(message, "date", None)
                else message.date.timestamp()),
            meta=service_meta,
        )
        _log.info("telegram: DELIVERING inbound from %s in %s: %.60s", handler_msg.sender, chat_id, text)
        # Origin tracking for derived buttons: this turn's answer
        # earns the keyboard of the command that produced it.
        self._note_inbound_origin(chat_id, text)
        self._deliver(handler, handler_msg)

    async def _handle_callback_query(self, event: Any,
                                     handler: IncomingHandler) -> None:
        """One inline-button tap on a userbot message → a command.

        The tap's data IS the command the button was authored with —
        the same convention as the Bot API adapter's callbacks and
        both WhatsApp bridges (a tap re-enters as ``/`` + data).  The
        synthetic message carries the TAPPER as its sender, so every
        downstream gate (owner-only kinds, public gates, §33) judges
        the tap exactly like the tapper typing the command: a tap
        never grants more than typing would.  The query is answered
        so the client spinner stops.  Never raises.
        """
        try:
            raw = getattr(event, "data", b"") or b""
            if isinstance(raw, (bytes, bytearray)):
                data = bytes(raw).decode("utf-8", "replace").strip()
            else:
                data = str(raw).strip()
            # The answer is cosmetic (it stops the client spinner);
            # the routing below is the substance.
            with contextlib.suppress(Exception):
                await event.answer()
            if not data:
                return
            chat_id = str(getattr(event, "chat_id", "") or "")
            sender_id = str(getattr(event, "sender_id", "") or "")
            if not chat_id:
                return
            kind: Any = (ChatKind.GROUP if chat_id.startswith("-")
                         else ChatKind.DM)
            title = ""
            try:
                entity = await event.get_chat()
                if entity is not None:
                    kind = _event_kind_override(_kind_for(entity),
                                                event)
                    title = str(getattr(entity, "title", "") or "")
                    chat_id = _canonical_chat_id(
                        chat_id, str(getattr(entity, "id", "")), kind)
            except Exception:  # noqa: BLE001 - sign heuristic stands
                pass
            who = sender_id
            username = ""
            try:
                sender = await event.get_sender()
                if sender is not None:
                    username = str(getattr(sender, "username", "")
                                   or "")
                    who = (username
                           or str(getattr(sender, "first_name", "")
                                  or "")
                           or sender_id)
            except Exception:  # noqa: BLE001 - id alone still routes
                pass
            text = data if data.startswith("/") else f"/{data}"
            # The tap IS this turn's origin: its answer derives the
            # tapped command's keyboard, like the Bot API adapter's
            # callback handler records it.
            self._note_inbound_origin(chat_id, text)
            message = ChatMessage(
                chat=ChatRef(platform=self.name, chat_id=chat_id,
                             kind=kind, title=title, peer=who),
                incoming=True,
                text=text,
                sender=who,
                sender_id=sender_id,
                sender_username=username,
                media=[],
                reply_to="",
                mentioned=False,
                ts=time.time(),
                message_id=f"cb_{getattr(event, 'message_id', '') or ''}",
                meta={"callback_query": True,
                      # A CallbackQuery event's message_id IS the
                      # message the tapped button rides on — the
                      # live-session path edits it in place.
                      "tapped_message_id": str(
                          getattr(event, "message_id", "") or ""),
                      "partner_context": getattr(
                          self, "partner_context", False)},
            )
            self._deliver(handler, message)
        except Exception as exc:  # noqa: BLE001 - a tap must never
            record_failure(                # break the event loop
                'telegram.TelegramAdapter._handle_callback_query', exc)

    # ── outbound ─────────────────────────────────────────────────────────────
    def _fresh_origin(self, chat: ChatRef) -> str:
        """The origin command for a reply in this chat — the last
        inbound message's command, trusted only when that message
        WAS the command (the Bot API adapter's rule, mirrored
        here). Slice 43: read the tracking dicts defensively —
        with no inbound history recorded (a minimally-constructed
        adapter, a verb shape that never took a turn) the honest
        origin is "", not an AttributeError out of edit_message.
        """
        last_command = getattr(self, "_last_command", {}) or {}
        was_command = getattr(self, "_last_inbound_was_command", {}) or {}
        return (last_command.get(chat.chat_id, "")
                if was_command.get(chat.chat_id)
                else "")

    def _note_inbound_origin(self, chat_id: str, text: str) -> None:
        """Record one delivered message's origin (the Bot API
        adapter's _convert rule): whether it WAS a /command, and
        if so which one. Called for every turn the intake delivers
        and for every button tap, before the handler runs — so the
        turn's answer derives its buttons from it."""
        _is_cmd = str(text or "").strip().startswith("/")
        self._last_inbound_was_command[str(chat_id)] = _is_cmd
        if _is_cmd:
            self._last_command[str(chat_id)] = str(text or "").strip()

    def _derive_buttons(self, chat: ChatRef, text: str, *,
                        origin_command: str = "",
                        output_kind: str | None = None,
                        output_meta: dict[str, Any] | None = None,
                        ) -> Any | None:
        """The action strip for a reply with no authored buttons:
        the personal strip for its origin command, else the adaptive
        content patterns — the Bot API adapter's owner_only branch,
        because this account IS the owner's. A passed ``origin_command``
        wins over the tracked one: the reply's own command is known
        even when the intake never recorded it (or a later inbound
        overwrote it). ``output_kind`` / ``output_meta`` drive the
        adaptive kind keyboards, exactly like the Bot API adapter's
        send. The strip is a keyboard SHAPE; this adapter renders
        it as tappable command lines in the text (no inline
        keyboard renders for a user account). None when nothing is
        relevant; a reply with no sensible next action ships plain
        rather than filler."""
        from .adaptive_buttons import adaptive_buttons_for
        from .content_buttons import content_buttons_for
        from .tgbot_buttons import personal_buttons_for

        origin = origin_command or self._fresh_origin(chat)
        return (personal_buttons_for(text, origin)
                or adaptive_buttons_for(output_kind=output_kind,
                                        payload=output_meta,
                                        origin_command=origin,
                                        text=text)
                or content_buttons_for(text, origin))

    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False,
             origin_command: str | None = None,
             output_kind: str | None = None,
             output_meta: dict[str, Any] | None = None) -> SendResult:
        # A reply with no authored buttons derives its keyboard
        # from its origin command, exactly like the Bot API
        # adapter's send — the userbot's replies used to go out
        # plain even though the transport carries inline buttons.
        # A persistent reply keyboard still wins over derivation:
        # it is chrome the chat owns (the live game action menu),
        # not the message's own actions. A passed origin_command
        # (the funnel's own command for this reply) wins over the
        # tracked origin, so a reply whose turn the intake never
        # recorded still earns its keyboard.
        #
        # USER ACCOUNTS CANNOT RENDER KEYBOARDS (2026-12-10,
        # verified against Telethon 1.46): inline keyboards are
        # bot-only — Telegram accepts the markup from a user
        # account and official clients silently show nothing, no
        # error anywhere, and the same holds for reply keyboards.
        # So the derived/authored buttons ride the message body
        # as tappable command lines instead (``label — /command``,
        # the WhatsApp text-fallback shape); _send_async never
        # attaches inline markup for this adapter. The Bot API
        # adapter (TelegramBotAdapter) is a different class and
        # keeps its real inline keyboards.
        if buttons is None and not reply_keyboard:
            buttons = self._derive_buttons(
                chat, text, origin_command=origin_command or "",
                output_kind=output_kind, output_meta=output_meta)
        from .tgbot_buttons import append_action_lines, append_reply_keyboard_lines

        text = append_action_lines(text, buttons,
                                   parse_mode=parse_mode)
        if reply_keyboard:
            # The persistent reply keyboard is equally invisible
            # from a user account — its cells (game moves, menu
            # commands) ride as copyable action lines instead of
            # dead markup, and no markup is attached.
            text = append_reply_keyboard_lines(
                text, reply_keyboard, parse_mode=parse_mode)
            reply_keyboard = None
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name, error="not connected")
        started = time.perf_counter()
        try:
            result = self._run_on_loop(self._send_async(
                client, chat, text, reply_to, parse_mode,
                reply_keyboard=reply_keyboard, buttons=None))
            try:
                from ...core.error_system import heartbeat
                heartbeat("telegram", True)
            except Exception as exc:  # noqa: BLE001 - telemetry never breaks sends
                record_failure('telegram.TelegramAdapter.send', exc)
            _views = getattr(result, "views", None)
            return SendResult(
                ok=True, platform=self.name, message_id=str(getattr(result, "id", "")),
                seconds=time.perf_counter() - started,
                # a channel post's Telethon message carries its
                # view count when Telegram reports one; anything
                # else stays None ("not returned"), never 0
                views=_views if isinstance(_views, int) else None,
            )
        except Exception as exc:  # noqa: BLE001 - ordinary failure, report as result
            self.stats["send_errors"] += 1
            try:
                from ...core.error_system import heartbeat
                heartbeat("telegram", False)
            except Exception as exc:  # noqa: BLE001 - telemetry never breaks sends
                record_failure('telegram.TelegramAdapter.send#2', exc)
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def send_scheduled(self, chat: ChatRef, text: str,
                       when: float, *,
                       reply_to: str = "") -> SendResult:
        """Queue one text message to land at ``when`` (epoch
        seconds) — MTProto's native scheduled send (parity
        bundle #14: the census graded scheduled messages
        ABSENT; the send path carried no schedule date).

        The message is composed exactly like :meth:`send` —
        same chunking, same flood-retry — with Telethon's
        ``schedule`` date riding every chunk, so Telegram
        itself holds and delivers it; nothing here parks a
        timer or re-sends later.  A past instant and an
        empty text refuse BEFORE any traffic: Telegram
        rejects the first, and a wordless schedule is a
        shape error, not a message."""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        if not str(text or "").strip():
            return SendResult(
                ok=False, platform=self.name,
                error="a scheduled message needs its words")
        try:
            at = float(when or 0)
        except (TypeError, ValueError):
            at = 0.0
        if at <= time.time():
            return SendResult(
                ok=False, platform=self.name,
                error="a scheduled message needs a future time")
        from datetime import UTC, datetime

        started = time.perf_counter()
        try:
            result = self._run_on_loop(self._send_async(
                client, chat, text, reply_to, "",
                schedule=datetime.fromtimestamp(
                    at, tz=UTC)))
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(getattr(result, "id", "")),
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001 - report as result
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter()
                              - started)

    def _thread_kwargs(self, chat: ChatRef) -> dict[str, Any]:
        """Forum-topic routing: replies land inside the topic, not the group."""
        if not getattr(chat, "thread_id", ""):
            return {}
        try:
            return {"message_thread_id": int(chat.thread_id)}
        except (TypeError, ValueError):
            return {}

    async def _send_with_flood_retry(self, fn: Any, what: str) -> Any:
        """Run one MTProto send, honoring ONE flood wait.

        Telegram answers bursts with FloodWaitError(seconds) — the native
        rate-limit signal. We sleep exactly that long (capped at
        ``flood_max_wait_s``) and retry once; a second flood means the
        account is genuinely throttled and the send fails honestly instead
        of parking the thread forever.
        """
        try:
            return await fn()
        except Exception as exc:  # noqa: BLE001 - check for the native signal
            wait = _flood_wait_seconds(exc)
            if wait <= 0:
                raise
            if wait > self.flood_max_wait_s:
                _log.warning(
                    "telegram %s: flood wait %ds exceeds cap %.0fs — failing fast",
                    what, wait, self.flood_max_wait_s)
                raise
            _log.info("telegram %s: flood wait %ds — sleeping then retrying once",
                      what, wait)
            await asyncio.sleep(min(wait, self.flood_max_wait_s))
            return await fn()

    def _inline_markup(self,
                       buttons: list[list[tuple[str, str]]] | None,
                       ) -> Any | None:
        """Telethon inline-button matrix for authored chat buttons.

        RETAINED BUT NO LONGER ATTACHED (2026-12-10): a user
        account cannot render inline keyboards — Telegram accepts
        the matrix and official clients silently show nothing —
        so the send/edit verbs degrade buttons to text action
        lines instead of attaching this. Kept because the button
        style tests pin its construction (per-label color styles)
        and because the matrix itself is valid; do NOT reattach
        it to a user-account send — that was the silent bug.
        The Bot API adapter builds its own keyboards and is
        unaffected.

        Each authored ``(label, data)`` becomes a native inline
        button whose callback data is the command string itself — a
        tap comes back through the CallbackQuery handler as that
        command (the Bot API adapter's and both WhatsApp bridges'
        convention).  URL payloads render as native URL buttons.
        Rows keep their authored shape — layout is the shared
        presentation layer's call, not the transport's.  A button
        whose data exceeds Telegram's 64-byte callback limit is
        skipped with a log, never a failed send.  None when nothing
        attachable remains (or Telethon is unavailable).  Never
        raises.
        """
        if not buttons:
            return None
        try:
            from telethon import Button
        except Exception:  # noqa: BLE001 - no Telethon, no buttons
            return None
        from .design import button_style as _button_style

        rows: list[list[Any]] = []
        for row in buttons:
            built: list[Any] = []
            for label, data in (row or ()):
                data = str(data or "")
                if data.startswith(("http://", "https://")):
                    built.append(Button.url(str(label), data))
                    continue
                raw = data.encode("utf-8")
                if not raw or len(raw) > 64:
                    _log.warning(
                        "telegram: dropping button %r — callback data "
                        "%d bytes (Telegram limit 64)", label, len(raw))
                    continue
                # Real color (MTProto layer 224+, Telethon 1.43.2+):
                # Button.inline takes the same primary/success/
                # danger style as the Bot API. Older Telethon
                # rejects the kwarg — the button still goes out,
                # plain, never a crash (owner correction,
                # 2026-12-06: color, not emoji markers).
                style = _button_style(data)
                if style:
                    try:
                        built.append(Button.inline(
                            str(label), raw, style=style))
                        continue
                    except TypeError:
                        pass
                built.append(Button.inline(str(label), raw))
            if built:
                rows.append(built)
        return rows or None

    async def _send_async(self, client: Any, chat: ChatRef, text: str, reply_to: str,
                          parse_mode: str = "",
                          reply_keyboard: list[list[str]] | None = None,
                          buttons: list[list[tuple[str, str]]] | None = None,
                          schedule: Any = None) -> Any:
        # Try to use cached input entity first (most reliable for DMs)
        entity = self._input_entity_cache.get(chat.chat_id)
        if entity is None:
            # Fall back to resolution
            entity = await self._resolve(chat)
        kwargs: dict[str, Any] = {}
        if reply_to:
            kwargs["reply_to"] = int(reply_to)
        if parse_mode in ("html", "HTML", "md", "markdown"):
            kwargs["parse_mode"] = parse_mode
        if schedule is not None:
            # A scheduled send (parity bundle #14): the date
            # rides EVERY chunk — a long message lands whole
            # at the instant, never half now, half later.
            kwargs["schedule"] = schedule
        kwargs.update(self._thread_kwargs(chat))
        # Persistent bottom reply keyboard (Telethon ReplyKeyboardMarkup).
        # Guarded import + best-effort: if Telethon lacks the type, the
        # message still goes out, just without the keyboard. resize +
        # single_use=False are the universally supported fields; the
        # Bot API side adds is_persistent explicitly.
        markup = None
        if reply_keyboard:
            try:
                from telethon.tl.types import (
                    KeyboardButton, ReplyKeyboardMarkup)
                # Real color on the reply-keyboard cells too
                # (MTProto layer 224 keyboardButtonStyle): the
                # styled TL construction is attempted per Telethon
                # version — older layers (no style field) and the
                # 1.45 layer-229 rewrite (different keyboard
                # constructors) fall back to the plain cell, never
                # a failed send. Unverified against a live
                # Telethon install (none in any workspace venv);
                # the Bot API path is the tested one.
                from .design import button_style as _button_style

                def _reply_cell(t: str) -> Any:
                    style = _button_style(t)
                    if not style:
                        return KeyboardButton(text=t)
                    try:
                        from telethon.tl.types import KeyboardButtonStyle as _KBS
                        tl_style = {
                            "primary": _KBS(bg_primary=True),
                            "success": _KBS(bg_success=True),
                            "danger": _KBS(bg_danger=True),
                        }[style]
                        return KeyboardButton(text=t, style=tl_style)
                    except Exception:  # noqa: BLE001 - plain fallback
                        return KeyboardButton(text=t)

                markup = ReplyKeyboardMarkup(
                    rows=[[_reply_cell(t) for t in row]
                          for row in reply_keyboard if row],
                    resize=True, single_use=False)
            except Exception:  # noqa: BLE001 - keyboard is cosmetic
                _log.debug("telegram: could not build reply keyboard",
                           exc_info=True)
        elif reply_keyboard is not None:
            # Empty keyboard = the remove verb: hide the persistent
            # reply keyboard (the Bot API side sends remove_keyboard).
            try:
                from telethon.tl.types import ReplyKeyboardHide
                markup = ReplyKeyboardHide()
            except Exception:  # noqa: BLE001 - keyboard is cosmetic
                _log.debug("telegram: could not build keyboard hide",
                           exc_info=True)
        # Inline action buttons are NEVER attached here (2026-12-10):
        # this account is a regular user, and Telegram renders no
        # inline keyboard for one — the markup would be accepted
        # and silently invisible. Any buttons that reach this
        # funnel ride the text as tappable command lines instead
        # (send()/send_media() already degraded them; this is the
        # backstop, idempotent, so a direct caller cannot silently
        # reintroduce dead markup). The persistent reply keyboard
        # below is the only markup this path still attaches — it
        # is the chat's own chrome, and it is equally invisible
        # to clients, but removing it is a separate decision (the
        # game action menu owns it); it never carries a message's
        # own actions.
        from .tgbot_buttons import append_action_lines

        text = append_action_lines(text, buttons,
                                   parse_mode=parse_mode)
        chunks = _chunk_text(text, for_platform("telegram").max_text)
        result = None
        plain_fallback = False
        for i, chunk in enumerate(chunks):
            # The keyboard goes on the last chunk only — it replaces the
            # chat's current keyboard, so an earlier chunk carrying it
            # would be immediately superseded anyway.
            if i == len(chunks) - 1:
                if markup is not None:
                    kwargs["buttons"] = markup
            if plain_fallback:
                from .platforms import strip_html

                chunk = strip_html(chunk)

            async def _one(body: str = chunk) -> Any:
                try:
                    return await client.send_message(entity, body, **kwargs)
                except TypeError:  # older Telethon without message_thread_id
                    thread = kwargs.pop("message_thread_id", None)
                    if thread is not None and not kwargs.get("reply_to"):
                        kwargs["reply_to"] = thread
                    return await client.send_message(entity, body, **kwargs)

            try:
                result = await self._send_with_flood_retry(_one, "send_message")
            except Exception as exc:  # noqa: BLE001 - classified below
                if not ("parse_mode" in kwargs and not plain_fallback
                        and _is_entity_parse_error(exc)):
                    raise
                # Telethon rejected the markup: retry this chunk as
                # PLAIN text (tags stripped) and keep the rest of the
                # message plain — a formatting failure must never eat
                # the message (mirrors the bot adapter's fallback).
                _log.warning(
                    "telegram: entity parse rejected (%s) — retrying "
                    "chunk %d/%d as plain text", exc, i + 1, len(chunks))
                plain_fallback = True
                kwargs.pop("parse_mode", None)
                from .platforms import strip_html

                result = await self._send_with_flood_retry(
                    lambda: _one(strip_html(chunk)), "send_message")
            # Only the first chunk carries the reply/thread reference.
            kwargs.pop("reply_to", None)
            kwargs.pop("message_thread_id", None)
            kwargs.pop("buttons", None)
        self._remember_sent(getattr(result, "id", None))  # self-chat loop guard
        return result

    def send_media(self, chat: ChatRef, media: MediaRef, *, caption: str = "",
                   parse_mode: str = "", reply_to: str = "",
                   buttons: list[list[tuple[str, str]]] | None = None,
                   origin_command: str | None = None,
                   output_kind: str | None = None,
                   output_meta: dict[str, Any] | None = None,
                   ) -> SendResult:
        """Send a photo/video/audio/document via Telethon's send_file.

        ``buttons`` rides as tappable command lines in the caption
        (the user-account rule: no inline keyboard renders for a
        regular user — see :meth:`send`); omitted, the lines derive
        from the origin command (passed, else tracked) exactly like
        :meth:`send`. ``output_kind`` / ``output_meta`` drive the
        adaptive kind keyboards, like :meth:`send`. A caption the
        lines would push past the 1024-char caption cap keeps its
        caption and the lines follow as their own text message —
        the house caption-chunking rule — never a dropped action
        and never a caption Telegram rejects.
        """
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name, error="not connected")
        if getattr(media, "view_once", False):
            # View-once is a WhatsApp form (parity bundle #10):
            # MTProto has no view-once media outside secret
            # chats, so the honest answer is a refusal — never a
            # permanent copy wearing a view-once label.
            return SendResult(
                ok=False, platform=self.name,
                error="view-once is a WhatsApp form — Telegram has "
                      "no view-once media outside secret chats")
        if buttons is None:
            buttons = self._derive_buttons(
                chat, caption, origin_command=origin_command or "",
                output_kind=output_kind, output_meta=output_meta)
        from .chunking import utf16_len
        from .tgbot_buttons import (
            append_action_lines,
            buttons_to_action_lines,
        )

        # The lines ride the caption when they fit it (the cap
        # counts UTF-16 units on Telegram); otherwise they follow
        # as a plain text message once the media has landed.
        _merged_caption = append_action_lines(
            caption, buttons, parse_mode=parse_mode)
        _followup_lines = ""
        if utf16_len(_merged_caption) <= for_platform(
                "telegram").max_caption:
            caption = _merged_caption
        else:
            _followup_lines = buttons_to_action_lines(
                buttons, parse_mode=parse_mode).strip()
        started = time.perf_counter()

        async def _do() -> Any:
            # Try to use cached input entity first (most reliable for DMs)
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            kwargs = self._thread_kwargs(chat)
            if getattr(media, "voice_note", False):
                kwargs["voice_note"] = True
            if (media.kind or "") == "video_note":
                # A round video note (bundle #10): Telethon's
                # send_file form flag — the document goes out
                # with the round-message attribute set, which is
                # what makes clients render the circle.
                kwargs["video_note"] = True
            # F7: the caption's parse mode rides Telethon's own
            # parser (same accepted spellings as send()).
            if parse_mode in ("html", "HTML", "md", "markdown"):
                kwargs["parse_mode"] = parse_mode
            # helpdup: the media quotes the command it answers,
            # so a sibling surface observes the proof exactly as
            # it does for a text answer.
            if reply_to and str(reply_to).isdigit():
                kwargs["reply_to"] = int(reply_to)

            async def _one(cap: str = caption, **overrides: Any) -> Any:
                call_kwargs = {**kwargs, **overrides}
                # B4: probe send_file's signature BEFORE dispatch
                # (an older Telethon without message_thread_id /
                # voice_note / … never receives them). A
                # TypeError from inside send_file may come after
                # the upload landed — it is never answered by
                # re-dispatching with fewer kwargs.
                try:
                    import inspect

                    _params = inspect.signature(
                        client.send_file).parameters
                    if not any(
                            p.kind is inspect.Parameter.VAR_KEYWORD
                            for p in _params.values()):
                        call_kwargs = {
                            k: v for k, v in call_kwargs.items()
                            if k in _params}
                except (TypeError, ValueError):
                    pass
                result = await client.send_file(
                    entity, media.path, caption=cap or None,
                    **call_kwargs)
                self._remember_sent(getattr(result, "id", None))  # self-chat loop guard
                return result

            try:
                return await self._send_with_flood_retry(_one, "send_file")
            except Exception as exc:  # noqa: BLE001 - classified below
                if not ("parse_mode" in kwargs
                        and _is_entity_parse_error(exc)):
                    raise
                # The caption's markup was rejected: retry once as
                # PLAIN text (tags stripped, no parse mode) — mirrors
                # send()'s fallback; the file itself must still land.
                _log.warning(
                    "telegram: caption entity parse rejected (%s) — "
                    "retrying send_file as plain text", exc)
                from .platforms import strip_html

                return await self._send_with_flood_retry(
                    lambda: _one(strip_html(caption), parse_mode=None),
                    "send_file")

        try:
            result = self._run_on_loop(_do())
            if _followup_lines:
                # The caption could not hold the lines: they follow
                # as their own message (buttons=[] so send() derives
                # nothing more — these lines ARE the actions).
                # Best-effort: the media landed, a failed follow-up
                # is logged, never a failed media result.
                try:
                    self.send(chat, _followup_lines, buttons=[])
                except Exception as exc:  # noqa: BLE001 - best effort
                    _log.warning(
                        "telegram: action-lines follow-up failed "
                        "after media send (%s)", exc)
            _views = getattr(result, "views", None)
            return SendResult(ok=True, platform=self.name,
                              message_id=str(getattr(result, "id", "")),
                              seconds=time.perf_counter() - started,
                              views=_views if isinstance(_views, int)
                              else None)
        except TypeError as exc:  # noqa: BLE001 - B4, see _one
            # Inside send_file: the upload may already have
            # landed. Delivery-unknown, never re-dispatched.
            self.stats["send_errors"] += 1
            return SendResult(
                ok=False, platform=self.name,
                error=("TypeError inside send_file, media not "
                       f"re-dispatched: {scrub_secrets(str(exc))}"),
                delivery_unknown=True,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def send_scheduled_media(self, chat: ChatRef,
                             media: MediaRef, when: float, *,
                             caption: str = "") -> SendResult:
        """Queue one attachment to land at ``when`` (epoch
        seconds) — the media form of :meth:`send_scheduled`
        (parity bundle #14): Telethon's send_file carries
        the same native ``schedule`` date, and the media
        form flags (voice note, round video note) ride
        unchanged, so a scheduled video note still lands
        AS a video note.  View-once gets send_media's own
        honest refusal — MTProto has no view-once media
        outside secret chats, scheduled or not."""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        if getattr(media, "view_once", False):
            return SendResult(
                ok=False, platform=self.name,
                error="view-once is a WhatsApp form — Telegram has "
                      "no view-once media outside secret chats")
        try:
            at = float(when or 0)
        except (TypeError, ValueError):
            at = 0.0
        if at <= time.time():
            return SendResult(
                ok=False, platform=self.name,
                error="a scheduled message needs a future time")
        from datetime import UTC, datetime

        started = time.perf_counter()

        async def _do() -> Any:
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            kwargs = self._thread_kwargs(chat)
            if getattr(media, "voice_note", False):
                kwargs["voice_note"] = True
            if (media.kind or "") == "video_note":
                kwargs["video_note"] = True
            kwargs["schedule"] = datetime.fromtimestamp(
                at, tz=UTC)

            async def _one() -> Any:
                call_kwargs = dict(kwargs)
                try:
                    result = await client.send_file(
                        entity, media.path,
                        caption=caption or None, **call_kwargs)
                except TypeError:  # older Telethon, no thread kwarg
                    call_kwargs.pop("message_thread_id", None)
                    result = await client.send_file(
                        entity, media.path,
                        caption=caption or None, **call_kwargs)
                self._remember_sent(getattr(result, "id", None))
                return result

            return await self._send_with_flood_retry(
                _one, "send_file")

        try:
            result = self._run_on_loop(_do())
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(getattr(result, "id", "")),
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter()
                              - started)

    def edit_media(self, chat: ChatRef, message_id: str, media: MediaRef,
                   *, caption: str = "") -> SendResult:
        """In-place media swap via Telethon ``edit_message`` (the live-view
        path: one message updated instead of a photo per action)."""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name, error="not connected")
        started = time.perf_counter()

        async def _do() -> Any:
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            # Editing keeps the message in place; no thread routing needed.
            result = await client.edit_message(
                entity, int(message_id), file=media.path,
                text=caption or None)
            self._remember_sent(getattr(result, "id", None))
            return result

        try:
            result = self._run_on_loop(_do())
            return SendResult(ok=True, platform=self.name,
                              message_id=str(getattr(result, "id", message_id)),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def react(self, chat: ChatRef, message_id: str, emoji: str) -> SendResult:
        """Place a reaction via MTProto ``SendReactionRequest``
        (§22). A userbot may react with ANY emoji — no standard
        set limit (that limit is Bot-API-only)."""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        started = time.perf_counter()

        async def _do() -> Any:
            from telethon.tl.functions.messages import SendReactionRequest
            from telethon.tl.types import ReactionEmoji

            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            return await client(SendReactionRequest(
                peer=entity, msg_id=int(message_id),
                reaction=[ReactionEmoji(emoticon=str(emoji))]))

        try:
            self._run_on_loop(_do())
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(message_id),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    # ── polls + channel joins (§14 mass tools) ──────────────────────
    # MTProto-only territory: the Bot API cannot vote in polls at
    # all, which is why these verbs live on the userbot adapter
    # and why the mass tools never run from a bot token.

    async def _poll_answers(self, client: Any, chat: ChatRef,
                            message_id: str) -> list[Any]:
        entity = self._input_entity_cache.get(chat.chat_id)
        if entity is None:
            entity = await self._resolve(chat)
        msg = await client.get_messages(entity, ids=int(message_id))
        media = getattr(msg, "media", None)
        poll = getattr(media, "poll", None)
        if poll is None:
            raise ValueError(
                f"message {message_id} is not a poll — pollvote "
                "needs a poll post")
        return list(poll.answers or [])

    @staticmethod
    def _answer_text(answer: Any) -> str:
        text = getattr(answer, "text", "")
        if isinstance(text, str):
            return text
        return str(getattr(text, "text", "") or "")

    def poll_options(self, chat: ChatRef,
                     message_id: str) -> list[str]:
        """The option texts of the poll at (chat, message_id),
        in order — the read the mass vote resolves option TEXT
        against.  Raises ValueError when the message is not a
        poll (the caller's refusal carries the reason)."""
        client = self._client
        if client is None:
            raise ValueError("not connected")

        async def _do() -> list[str]:
            answers = await self._poll_answers(client, chat,
                                               message_id)
            return [self._answer_text(a) for a in answers]

        return self._run_on_loop(_do())

    def vote_poll(self, chat: ChatRef, message_id: str,
                  option_index: int) -> SendResult:
        """Cast this account's vote in a poll via MTProto
        ``SendVoteRequest`` (§14).  ``option_index`` is 0-based
        into the poll's own answers (re-read here, so the bytes
        voted are the poll's, never a caller's guess)."""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        started = time.perf_counter()

        async def _do() -> Any:
            from telethon.tl.functions.messages import SendVoteRequest

            answers = await self._poll_answers(client, chat,
                                               message_id)
            if not (0 <= int(option_index) < len(answers)):
                raise ValueError(
                    f"option {int(option_index) + 1} doesn't exist "
                    f"— the poll has {len(answers)} options")
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            return await client(SendVoteRequest(
                peer=entity, msg_id=int(message_id),
                options=[bytes(answers[int(option_index)].option)]))

        try:
            self._run_on_loop(_do())
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(message_id),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    def join_channel(self, chat: ChatRef) -> SendResult:
        """Join/follow a channel via ``JoinChannelRequest``
        (§14 chfollow).  Already-a-participant collapses to a
        plain success — SendResult has no detail field to carry
        the distinction, and following twice is the idempotent
        no-op the mass tool promises, not an error.  (The
        per-account session actor keeps the explicit marker.)"""
        client = self._client
        if client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        started = time.perf_counter()

        async def _do() -> str:
            from telethon.errors import UserAlreadyParticipantError
            from telethon.tl.functions.channels import \
                JoinChannelRequest

            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            try:
                await client(JoinChannelRequest(channel=entity))
            except UserAlreadyParticipantError:
                return "already"
            return ""

        try:
            self._run_on_loop(_do())
            self.stats["sent"] += 1
            return SendResult(
                ok=True, platform=self.name,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    # ── create + leave (parity G2, census bundle #3) ─────────
    # The account could join chats (join_channel) but never
    # CREATE one or LEAVE one — no CreateChatRequest /
    # CreateChannelRequest / LeaveChannelRequest existed
    # anywhere in the repo.  These are the missing verbs, in
    # the dict-verdict shape send_channel_story set: the
    # refusal's own words are the useful part (CHANNELS_TOO_MUCH
    # and friends come back verbatim), and the create verdict
    # carries the new chat's id in this repo's peer form
    # (get_peer_id: -100… for channels, -… for basic groups).

    def create_chat(self, title: str) -> dict[str, Any]:
        """Create a basic group chat as the account owner.

        ``CreateChatRequest`` with an empty user list: the
        group starts with the owner alone (members are added
        through the existing member verbs).  Not connected or
        an empty title refuses BEFORE any traffic."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}
        title = str(title or "").strip()
        if not title:
            return {"ok": False,
                    "error": "create_chat needs a title"}

        async def _do() -> dict[str, Any]:
            from telethon.tl.functions.messages import CreateChatRequest
            from telethon.utils import get_peer_id

            result = await client(CreateChatRequest(
                users=[], title=title))
            chats = getattr(result, "chats", None) or []
            if not chats:
                return {"ok": False,
                        "error": "telegram did not return the "
                                 "new group"}
            entity = chats[0]
            return {"ok": True,
                    "chat_id": str(get_peer_id(entity)),
                    "title": str(getattr(entity, "title", "")
                                 or title)}

        try:
            return dict(self._run_on_loop(_do(), timeout=60.0))
        except Exception as exc:  # noqa: BLE001 - Telegram's
            # own words are the answer
            return {"ok": False, "error": str(exc)[:300]}

    def create_channel(self, title: str) -> dict[str, Any]:
        """Create a channel as the account owner.

        ``CreateChannelRequest`` with ``megagroup=False`` and
        ``broadcast=True``: a channel, not a supergroup.  A
        refusal (CHANNELS_TOO_MUCH when the account is at
        Telegram's channel cap) returns verbatim in the
        verdict.  Not connected or an empty title refuses
        BEFORE any traffic."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}
        title = str(title or "").strip()
        if not title:
            return {"ok": False,
                    "error": "create_channel needs a title"}

        async def _do() -> dict[str, Any]:
            from telethon.tl.functions.channels import CreateChannelRequest
            from telethon.utils import get_peer_id

            result = await client(CreateChannelRequest(
                title=title, about="", broadcast=True,
                megagroup=False))
            chats = getattr(result, "chats", None) or []
            if not chats:
                return {"ok": False,
                        "error": "telegram did not return the "
                                 "new channel"}
            entity = chats[0]
            return {"ok": True,
                    "chat_id": str(get_peer_id(entity)),
                    "title": str(getattr(entity, "title", "")
                                 or title)}

        try:
            return dict(self._run_on_loop(_do(), timeout=60.0))
        except Exception as exc:  # noqa: BLE001 - Telegram's
            # own words are the answer
            return {"ok": False, "error": str(exc)[:300]}

    def leave_chat(self, chat: ChatRef) -> dict[str, Any]:
        """Leave a group or channel as the account owner.

        Two Telethon shapes, routed by the resolved entity's
        type: a channel/supergroup (``types.Channel``) leaves
        via ``LeaveChannelRequest``; a basic group
        (``types.Chat``) leaves by removing "me" via
        ``DeleteChatUserRequest``.  When no typed entity
        resolves (the raw-id fallback ``_resolve`` ends at),
        the marked id decides: ``-100…`` goes through
        ``get_input_entity(PeerChannel(...))`` into the same
        LeaveChannelRequest, a plain negative id is the basic
        group's raw positive chat_id in the same
        DeleteChatUserRequest.  A DM is not leavable — the
        command layer says so before this is ever called, and
        a positive id here gets the same honest answer."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}
        raw = str(chat.chat_id or "").strip()
        if not raw.startswith("-"):
            return {"ok": False,
                    "error": "a DM is not leavable — leave "
                             "applies to groups and channels"}

        async def _do() -> dict[str, Any]:
            from telethon.tl.functions.channels import LeaveChannelRequest
            from telethon.tl.functions.messages import DeleteChatUserRequest
            from telethon.tl.types import Channel, Chat, PeerChannel

            entity = self._input_entity_cache.get(raw)
            if entity is None:
                entity = await self._resolve(chat)
            if isinstance(entity, Channel):
                await client(LeaveChannelRequest(
                    channel=entity))
                return {"ok": True, "chat_id": raw}
            if isinstance(entity, Chat):
                await client(DeleteChatUserRequest(
                    chat_id=int(entity.id), user_id="me"))
                return {"ok": True, "chat_id": raw}
            if raw.startswith("-100"):
                peer = await client.get_input_entity(
                    PeerChannel(int(raw[4:])))
                await client(LeaveChannelRequest(channel=peer))
                return {"ok": True, "chat_id": raw}
            await client(DeleteChatUserRequest(
                chat_id=abs(int(raw)), user_id="me"))
            return {"ok": True, "chat_id": raw}

        try:
            return dict(self._run_on_loop(_do(), timeout=60.0))
        except Exception as exc:  # noqa: BLE001 - Telegram's
            # own words are the answer
            return {"ok": False, "error": str(exc)[:300]}

    def clear_history(self, chat: ChatRef, *,
                      revoke: bool = False) -> dict[str, Any]:
        """Wipe a chat's history, keeping the chat itself
        (parity bundle #14: the census graded delete-chat /
        clear-history ABSENT — no DeleteHistory verb existed
        anywhere in the adapter).

        ``messages.DeleteHistoryRequest`` with
        ``just_clear=True``: the conversation stays in the
        dialog list, its messages go.  ``revoke=True`` asks
        Telegram to wipe the other side too — honored for
        DMs; for groups and channels the server decides,
        and its refusal returns verbatim in the verdict."""
        return self._delete_history(chat, just_clear=True,
                                    revoke=bool(revoke))

    def delete_chat(self, chat: ChatRef) -> dict[str, Any]:
        """Delete a conversation outright, as the account
        owner (parity bundle #14): ``DeleteHistoryRequest``
        with ``just_clear=False`` — the dialog itself goes,
        with its history.

        The revoke flag follows the chat kind, the Telegram
        client's own delete-chat semantics: a DM is deleted
        for BOTH sides; a group or channel is removed from
        this account's side (leaving a room other people
        stay in is /leave's verb — a different act, already
        built).  The server's own refusals (a channel whose
        history only its creator can purge, say) return
        verbatim — never dressed as success."""
        revoke = str(getattr(chat, "kind", "") or "") \
            == ChatKind.DM
        return self._delete_history(chat, just_clear=False,
                                    revoke=revoke)

    def _delete_history(self, chat: ChatRef, *,
                        just_clear: bool,
                        revoke: bool) -> dict[str, Any]:
        """The one DeleteHistory ride both verbs share."""
        client = self._client
        if client is None or self._loop is None:
            return {"ok": False,
                    "error": "telegram userbot not connected"}

        async def _do() -> dict[str, Any]:
            from telethon.tl.functions.messages import DeleteHistoryRequest

            entity = self._input_entity_cache.get(
                chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            await client(DeleteHistoryRequest(
                peer=entity, max_id=0,
                just_clear=just_clear, revoke=revoke))
            return {"ok": True,
                    "chat_id": str(chat.chat_id or "")}

        try:
            return dict(self._run_on_loop(_do(), timeout=60.0))
        except Exception as exc:  # noqa: BLE001 - Telegram's
            # own words are the answer
            return {"ok": False, "error": str(exc)[:300]}

    def typing(self, chat: ChatRef, seconds: float = 3.0,
             action: str = "typing") -> bool:
        """Chat action indicator: "typing" or "recording" (voice).

        Fire-and-forget (owner order, 2026-11-01): ONE action is
        scheduled on the adapter loop and this returns at once — the
        indicator must never delay the message it precedes. Telethon
        keeps the action up server-side on its own; a caller that
        wants it longer re-fires (the runtime's typing tick loop
        does). ``seconds`` stays in the signature for the shared
        protocol; it no longer holds anyone.
        """
        client = self._client
        if client is None or seconds <= 0:
            _log.debug("telegram typing: skipped (client=%s, seconds=%s)", client is not None, seconds)
            return False
        if self._loop is None or self._loop.is_closed():
            # Not connected (startup/shutdown/restart) — a typing indicator is
            # cosmetic; skip quietly instead of spamming warnings per message.
            _log.debug("telegram typing: skipped, adapter loop not running")
            return False

        async def _do() -> None:
            from telethon.tl.functions.messages import SetTypingRequest
            from telethon.tl.types import (SendMessageRecordAudioAction,
                                           SendMessageTypingAction)
            _action = (SendMessageRecordAudioAction()
                       if action == "recording" else SendMessageTypingAction())
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                try:
                    entity = await self._resolve(chat)
                except Exception as exc:
                    _log.warning("telegram typing: resolve raised for chat_id=%s: %s", chat.chat_id, exc)
                    return
            if entity is None:
                _log.warning("telegram typing: entity resolution failed for chat_id=%s", chat.chat_id)
                return
            try:
                # Use the low-level SetTypingRequest directly — more
                # reliable than send_action("typing") across Telethon
                # versions and userbot/bot differences.
                await client(SetTypingRequest(entity, _action))
            except Exception as exc:  # noqa: BLE001
                _log.warning("telegram typing: SetTypingRequest failed for chat_id=%s: %s, trying send_action", chat.chat_id, exc)
                try:
                    await client.send_action(entity, "record-audio" if action == "recording" else "typing")
                except Exception as exc2:
                    _log.warning("telegram typing: both methods failed for chat_id=%s: %s", chat.chat_id, exc2)

        try:
            asyncio.run_coroutine_threadsafe(_do(), self._loop)
            return True
        except Exception as exc:  # noqa: BLE001 - typing is cosmetic, never fatal
            _log.debug("telegram typing: schedule failed for chat_id=%s: %s", chat.chat_id, exc)
            return False


    def history(self, chat: ChatRef, limit: int = 20, *,
                include_own: bool = False,
                include_bots: bool = False) -> list[ChatMessage]:
        """Recent history, oldest first.  The userbot's own
        archive is the read — both sides of the conversation
        come back, so include_own/include_bots are accepted
        for the shared export shape and change nothing here.
        Sender names come from the sender entity Telethon
        already holds for the message, never a fetch: a name
        that isn't cached stays blank and the caller falls
        back to the sender id."""
        client = self._client
        if client is None:
            return []

        async def _do() -> list[ChatMessage]:
            # Try to use cached input entity first (most reliable for DMs)
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            out: list[ChatMessage] = []
            async for msg in client.iter_messages(entity, limit=limit):
                # Media kind only — the bytes stay on the
                # server until a caller asks for them (see
                # download_message_media); a path="" ref names
                # the attachment without pretending it is local.
                media_refs: list[MediaRef] = []
                media = getattr(msg, "media", None)
                if media is not None:
                    if getattr(media, "photo", None) is not None:
                        media_refs.append(MediaRef(
                            path="", kind="image",
                            mime="image/jpeg"))
                    elif getattr(msg, "voice", None) is not None:
                        media_refs.append(MediaRef(
                            path="", kind="voice", mime="audio/ogg",
                            is_voice=True))
                    else:
                        doc = getattr(media, "document", None)
                        mime = str(getattr(
                            doc, "mime_type", "") or "") \
                            if doc is not None else ""
                        media_refs.append(MediaRef(
                            path="", kind=_kind_for_mime(mime),
                            mime=mime))
                out.append(
                    ChatMessage(
                        chat=chat,
                        incoming=not bool(getattr(msg, "out", False)),
                        text=getattr(msg, "raw_text", None) or "",
                        sender=_tg_sender_name(
                            getattr(msg, "sender", None)),
                        sender_id=str(getattr(
                            msg, "sender_id", "") or ""),
                        media=media_refs,
                        message_id=str(getattr(msg, "id", "")),
                        ts=(msg.date.timestamp() if getattr(msg, "date", None) else time.time()),
                    )
                )
            out.reverse()
            return out

        try:
            return self._run_on_loop(_do())
        except Exception as exc:  # noqa: BLE001
            _log.debug("telegram history failed: %s", exc)
            return []

    def download_message_media(self, chat: ChatRef, message_id: str,
                               dest_dir: str) -> str:
        """Download one message's media via the userbot (the
        --pull verb for /channeltexts): the file lands under
        *dest_dir* and its path comes back, or "" when the
        message has no media, the message is gone, the size
        gate refuses, or the download fails.  Never raises.
        Whether a protected channel's media downloads is the
        server's call; a refusal lands as "" here and the pull
        reports it instead of failing the export."""
        client = self._client
        if client is None:
            return ""
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except OSError:
            return ""

        async def _do() -> str:
            entity = self._input_entity_cache.get(chat.chat_id)
            if entity is None:
                entity = await self._resolve(chat)
            try:
                mid = int(message_id)
            except (TypeError, ValueError):
                return ""
            msg = await client.get_messages(entity, ids=mid)
            if msg is None:
                return ""
            if isinstance(msg, (list, tuple)):
                msg = msg[0] if msg else None
                if msg is None:
                    return ""
            if getattr(msg, "media", None) is None:
                return ""
            doc = getattr(getattr(msg, "media", None),
                          "document", None)
            doc_size = int(getattr(doc, "size", 0) or 0) \
                if doc is not None else 0
            if not media_download_allowed(
                    chat.kind, doc_size, self.media_in_groups,
                    media_max_mb_live(self.media_max_mb)):
                # was hardcoded ChatKind.CHANNEL: the gate then
                # read every DM/group download as a channel one
                # (groups refused outright, DMs allowed without
                # the group gate).  The chat's own kind decides.
                _log.debug("telegram: pull download refused "
                           "(size gate) for %s", message_id)
                return ""
            try:
                path = await client.download_media(
                    msg, file=os.path.join(dest_dir, f"tg-{mid}"))
            except Exception as exc:  # noqa: BLE001 - "" is the answer
                _log.debug("telegram: pull download failed "
                           "for %s: %s", message_id, exc)
                return ""
            if not path:
                return ""
            # Chat-attachment intake scan: an infected download is
            # quarantined and the pull reports it as absent.
            return _intake_scan(self, str(path))

        try:
            return str(self._run_on_loop(_do()) or "")
        except Exception as exc:  # noqa: BLE001 - "" is the answer
            _log.debug("telegram: pull download failed for %s: %s",
                       message_id, exc)
            return ""

    # ── message search (parity bundle #11) ───────────────
    #: Telegram search reach, stated in the verdict: MTProto
    #: search is SERVER-side — Telegram's own index over the
    #: account's real archive, not a local cache.
    _SEARCH_COVERAGE = (
        "Telegram's own message index — the server "
        "searched the account's real archive")

    def search_messages(self, chat: ChatRef, query: str,
                        limit: int = 20) -> dict[str, Any]:
        """Search one chat via MTProto ``messages.Search``
        — the in-chat half of the search-depth bundle."""
        problem = search_shape_error(query)
        if problem:
            return {"ok": False, "error": problem}
        if self._client is None:
            return {"ok": False, "error": "not connected"}
        try:
            return self._run_on_loop(
                self._search_chat_coro(
                    chat, str(query).strip(), int(limit)),
                timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    def search_global(self, query: str,
                      limit: int = 20) -> dict[str, Any]:
        """Search every chat at once via MTProto
        ``messages.SearchGlobal`` — the cross-chat half of
        the search-depth bundle; each hit's ChatRef names
        the conversation it lives in."""
        problem = search_shape_error(query)
        if problem:
            return {"ok": False, "error": problem}
        if self._client is None:
            return {"ok": False, "error": "not connected"}
        try:
            return self._run_on_loop(
                self._search_global_coro(
                    str(query).strip(), int(limit)),
                timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def _search_chat_coro(self, chat: ChatRef,
                                query: str, limit: int
                                ) -> dict[str, Any]:
        from telethon.tl.functions.messages import SearchRequest
        from telethon.tl.types import InputMessagesFilterEmpty

        entity = await self._resolve(chat)
        result = await self._client(SearchRequest(
            peer=entity, q=query,
            filter=InputMessagesFilterEmpty(),
            min_date=None, max_date=None, offset_id=0,
            limit=max(1, limit)))
        return self._search_verdict(result, query,
                                    fallback_chat=chat)

    async def _search_global_coro(self, query: str,
                                  limit: int
                                  ) -> dict[str, Any]:
        from telethon.tl.functions.messages import (
            SearchGlobalRequest,
        )
        from telethon.tl.types import (
            InputMessagesFilterEmpty,
            InputPeerEmpty,
        )

        result = await self._client(SearchGlobalRequest(
            q=query, filter=InputMessagesFilterEmpty(),
            min_date=None, max_date=None, offset_rate=0,
            offset_peer=InputPeerEmpty(), offset_id=0,
            limit=max(1, limit)))
        return self._search_verdict(result, query)

    @staticmethod
    def _entity_name(entity: Any) -> str:
        """A display name for one result entity: a chat's
        title, else a person's full name, else a username —
        "" when the entity carries none (never an id)."""
        if entity is None:
            return ""
        title = str(getattr(entity, "title", None) or "")
        if title:
            return title
        first = str(getattr(entity, "first_name", None)
                    or "")
        last = str(getattr(entity, "last_name", None) or "")
        full = (first + " " + last).strip()
        if full:
            return full
        return str(getattr(entity, "username", None) or "")

    def _search_verdict(self, result: Any, query: str,
                        fallback_chat: ChatRef | None = None
                        ) -> dict[str, Any]:
        """One messages.Messages search result → the shared
        search verdict.  Peers resolve against the result's
        own chats/users lists; a hit whose peer is in
        neither falls back to the searched chat (in-chat
        search) or is skipped (global search — a hit that
        cannot name its conversation in words would have
        to print an id, which never happens)."""
        from telethon.utils import get_peer_id

        users: dict[int, Any] = {}
        chats: dict[int, Any] = {}
        for user in (getattr(result, "users", None) or []):
            try:
                users[int(get_peer_id(user))] = user
            except Exception:  # noqa: BLE001 - unkeyable
                continue
        for chat_ent in (getattr(result, "chats", None)
                         or []):
            try:
                chats[int(get_peer_id(chat_ent))] = chat_ent
            except Exception:  # noqa: BLE001 - unkeyable
                continue

        out: list[ChatMessage] = []
        for msg in (getattr(result, "messages", None)
                    or []):
            peer = getattr(msg, "peer_id", None)
            marked = 0
            if peer is not None:
                try:
                    marked = int(get_peer_id(peer))
                except Exception:  # noqa: BLE001
                    marked = 0
            entity = chats.get(marked) or users.get(marked)
            if entity is not None:
                ref = ChatRef(
                    platform=self.name, chat_id=str(marked),
                    kind=(ChatKind.DM if marked > 0
                          else ChatKind.GROUP),
                    title=self._entity_name(entity))
            elif fallback_chat is not None:
                ref = fallback_chat
            else:
                continue
            sender = ""
            from_id = getattr(msg, "from_id", None)
            if from_id is not None:
                try:
                    sender = self._entity_name(users.get(
                        int(get_peer_id(from_id))))
                except Exception:  # noqa: BLE001
                    sender = ""
            if not sender and not bool(
                    getattr(msg, "out", False)) and marked > 0:
                sender = self._entity_name(entity)
            date = getattr(msg, "date", None)
            out.append(ChatMessage(
                chat=ref,
                incoming=not bool(getattr(msg, "out", False)),
                text=str(getattr(msg, "message", None)
                         or ""),
                sender=sender,
                message_id=str(getattr(msg, "id", "")
                               or ""),
                ts=(date.timestamp() if date is not None
                    else time.time()),
            ))
        total = getattr(result, "count", None)
        if not isinstance(total, int) or total < len(out):
            total = len(out)
        return {"ok": True, "query": query, "messages": out,
                "total": total,
                "coverage": self._SEARCH_COVERAGE}

    # ── group admin power mode ─────────────────────────────────────
    # Full admin surface for when the account is an admin. Every method
    # is owner-gated at the tool layer (social_gate) — the adapter is a
    # dumb pipe, the enforcement lives in code above it.

    def _admin(self, coro: Any, what: str, timeout: float = 30.0) -> dict[str, Any]:
        """Run an admin coroutine, returning an honest result dict."""
        try:
            self._run_on_loop(coro, timeout=timeout)
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{what} failed: {exc}"}

    async def _pin_coro(self, chat: ChatRef, message_id: str, silent: bool) -> None:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        await self._client(functions.messages.UpdatePinnedMessageRequest(
            peer=entity, id=int(message_id), silent=silent))

    def admin_pin(self, chat: ChatRef, message_id: str, silent: bool = True) -> dict[str, Any]:
        """Pin a message in a group/channel."""
        return self._admin(self._pin_coro(chat, message_id, silent), "pin")

    async def _unpin_coro(self, chat: ChatRef) -> None:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        await self._client(functions.messages.UpdatePinnedMessageRequest(
            peer=entity, id=0, silent=True))

    def admin_unpin(self, chat: ChatRef) -> dict[str, Any]:
        """Unpin the pinned message."""
        return self._admin(self._unpin_coro(chat), "unpin")

    # ── chat & privacy ops (FEI gap wave F) ─────────────────────
    # Owner-invoked verbs on his own account, same _admin pipe
    # as the group-admin surface above.  Two honest ABSENCES
    # carry no method at all: Telegram has no mark-as-unread
    # and no message star — the command layer says so instead
    # of pretending.

    async def _mark_read_coro(self, chat: ChatRef) -> None:
        entity = await self._resolve(chat)
        await self._client.send_read_acknowledge(entity)

    def mark_read(self, chat: ChatRef) -> dict[str, Any]:
        """Acknowledge everything pending in one chat — it
        drops out of the unread list (read receipts ride the
        same MTProto call)."""
        return self._admin(self._mark_read_coro(chat), "read state")

    async def _edit_coro(self, chat: ChatRef, message_id: str,
                         text: str,
                         buttons: list[list[tuple[str, str]]]
                         | None = None,
                         parse_mode: str = "") -> None:
        entity = await self._resolve(chat)
        kwargs: dict[str, Any] = {}
        # No inline markup is attached (user-account rule, see
        # send()): buttons that reach an edit ride the edited text
        # as tappable command lines, so an edit never silently
        # drops the actions the send carried. edit_message already
        # degraded them; this is the backstop, idempotent.
        from .tgbot_buttons import append_action_lines

        text = append_action_lines(text, buttons,
                                   parse_mode=parse_mode)
        if parse_mode in ("html", "HTML", "md", "markdown"):
            kwargs["parse_mode"] = parse_mode
        await self._client.edit_message(entity, int(message_id),
                                        str(text or ""), **kwargs)

    def edit_message(self, chat: ChatRef, message_id: str,
                     text: str, *,
                     buttons: list[list[tuple[str, str]]] | None = None,
                     parse_mode: str = "",
                     origin_command: str = "",
                     ) -> dict[str, Any]:
        """Edit one message — MTProto edits the account's OWN
        messages; Telethon raises on anyone else's and that
        refusal surfaces verbatim.  Telegram sets no age window
        on editing own messages.  ``buttons`` (when given) swaps
        the message's action lines for the authored ones — the
        text form of the keyboard, since no inline keyboard
        renders for a user account (see :meth:`send`); omitted
        derives the lines from the origin command, exactly like
        send() — a working-message edit used to leave the final
        render keyboardless. An explicitly empty list still leaves
        any existing text untouched (the ack-edit path edits
        text-only messages, which never carried lines).
        ``parse_mode`` renders the edit exactly like the send it
        replaces (the live-session path passes the same mode its
        send would have used)."""
        if not str(message_id).strip().lstrip("-").isdigit():
            return {"ok": False,
                    "error": "message_id must be the numeric "
                             "Telegram message id"}
        resolved = buttons
        if resolved is None:
            resolved = self._derive_buttons(
                chat, text, origin_command=origin_command)
        from .tgbot_buttons import append_action_lines

        text = append_action_lines(text, resolved,
                                   parse_mode=parse_mode)
        return self._admin(
            self._edit_coro(chat, message_id, text, None,
                            parse_mode=parse_mode),
            "edit_message")

    def _send_live_edit(self, chat_id: str, message_id: str,
                        item) -> bool:
        """The live-edit queue's send_fn (userbot route): one
        MTProto edit of the account's OWN message. A tick (no
        buttons/origin) edits text-only with an explicit empty
        button list so no action lines are derived mid-stream; a
        final render carries its buttons as action lines via
        edit_message. FloodWait surfaces as LiveEditRateLimited
        (queue backs off, never counts a failure); 'not modified'
        counts as landed. Never raises past the queue contract."""
        chat = item.context
        if chat is None:
            return False
        buttons = item.buttons
        if buttons is None and not getattr(item, "origin_command", ""):
            buttons = []
        verdict = self.edit_message(
            chat, message_id, item.text, buttons=buttons,
            parse_mode=getattr(item, "parse_mode", "") or "",
            origin_command=getattr(item, "origin_command", "") or "")
        if isinstance(verdict, dict) and verdict.get("ok"):
            return True
        error = str((verdict or {}).get("error") or "")
        if "not modified" in error.lower() or \
                "MessageNotModified" in error:
            return True
        from .live_edit import LiveEditRateLimited, _rate_limit_from_error

        wait = _rate_limit_from_error(error)
        if wait is not None:
            raise LiveEditRateLimited(wait)
        return False

    def queue_live_edit(self, chat: ChatRef, message_id: str,
                        text: str, **kwargs: Any) -> bool:
        """Queued live edit (userbot route) — the countdown /
        streaming verb the Bot API and WhatsApp adapters already
        had. ``final=True`` marks the terminal render: ticks
        after it are ignored and it is due immediately."""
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
        """Queue a live progress edit; never blocks on the network
        (the userbot twin of the Bot API adapter's verb)."""
        if not message_id:
            return None
        if self.queue_live_edit(chat, message_id, new_text):
            return {"ok": True, "queued": True}
        return None

    async def _revoke_coro(self, chat: ChatRef,
                           message_id: str) -> None:
        entity = await self._resolve(chat)
        await self._client.delete_messages(
            entity, [int(message_id)], revoke=True)

    def revoke_message(self, chat: ChatRef,
                       message_id: str) -> dict[str, Any]:
        """Delete one message FOR EVERYONE (revoke=True): the
        account's own messages anywhere; anyone else's only
        where the account holds the rights — MTProto decides
        and its refusal surfaces."""
        if not str(message_id).strip().lstrip("-").isdigit():
            return {"ok": False,
                    "error": "message_id must be the numeric "
                             "Telegram message id"}
        return self._admin(
            self._revoke_coro(chat, message_id), "revoke_message")

    def delete_message(self, chat: ChatRef,
                       message_id: str) -> dict[str, Any]:
        """Delete one message — the uniform verb the play card's ack
        removal uses (the Bot API adapter spells it the same way).
        MTProto deletes via :meth:`revoke_message` (revoke=True).
        """
        return self.revoke_message(chat, message_id)

    async def _archive_coro(self, chat: ChatRef,
                            archived: bool) -> None:
        from telethon.tl import functions
        from telethon.tl.types import InputFolderPeer
        entity = await self._resolve(chat)
        folder = 1 if archived else 0
        await self._client(functions.folders.EditPeerFoldersRequest(
            id=folder,
            folder_peers=[InputFolderPeer(peer=entity,
                                          folder_id=folder)]))

    def archive_chat(self, chat: ChatRef,
                     archived: bool) -> dict[str, Any]:
        """Move a chat into (folder 1) or out of (folder 0) the
        archive — MTProto peer folders."""
        return self._admin(
            self._archive_coro(chat, archived), "archive state")

    async def _mute_coro(self, chat: ChatRef, muted: bool) -> None:
        from telethon.tl import functions
        from telethon.tl.types import InputNotifyPeer, InputPeerNotifySettings
        entity = await self._resolve(chat)
        await self._client(
            functions.account.UpdateNotifySettingsRequest(
                peer=InputNotifyPeer(entity),
                settings=InputPeerNotifySettings(
                    mute_until=2147483647 if muted else 0)))

    def mute_chat(self, chat: ChatRef, *,
                  muted: bool) -> dict[str, Any]:
        """Chat-level mute via the account's notify settings:
        mute_until at int32 max is Telegram's "forever"; 0
        unmutes.  (Per-MEMBER mute is the group-admin verb —
        a different thing, deliberately not conflated.)"""
        return self._admin(self._mute_coro(chat, muted),
                           "mute state")

    async def _block_coro(self, target: str, action: str) -> None:
        from telethon.tl import functions
        entity = await self._client.get_input_entity(str(target))
        if action == "unblock":
            await self._client(
                functions.contacts.UnblockRequest(id=entity))
        else:
            await self._client(
                functions.contacts.BlockRequest(id=entity))

    def block_user(self, target: str,
                   action: str) -> dict[str, Any]:
        """Block/unblock a user on this account.  ``target`` is
        anything the account can resolve — @username, numeric
        id, or a contact's phone."""
        return self._admin(self._block_coro(target, action),
                           "block state")

    async def _disappear_coro(self, chat: ChatRef,
                              seconds: int) -> None:
        from telethon.tl import functions
        fn = getattr(functions.messages, "SetHistoryTTLRequest",
                     None)
        if fn is None:
            raise RuntimeError(
                "this Telethon build has no SetHistoryTTLRequest "
                "— disappearing timers are unavailable on this "
                "surface")
        entity = await self._resolve(chat)
        await self._client(fn(peer=entity, period=int(seconds)))

    def set_disappearing(self, chat: ChatRef,
                         seconds: int) -> dict[str, Any]:
        """Set one chat's message TTL where the linked Telethon
        build carries messages.SetHistoryTTL — an honest
        absence where it doesn't."""
        return self._admin(
            self._disappear_coro(chat, seconds),
            "disappearing timer")

    async def _tagged_coro(self, chat: ChatRef, text: str,
                           members: list[tuple[str, str]],
                           hidden: bool,
                           holder: dict[str, Any]) -> None:
        from telethon.tl.types import InputMessageEntityMentionName

        def u16(s: str) -> int:
            return len(s.encode("utf-16-le")) // 2

        entity = await self._resolve(chat)
        entities: list[Any] = []
        parts: list[str] = []
        offset = 0
        for uid, name in members:
            try:
                user_id = int(str(uid))
            except (TypeError, ValueError):
                continue
            label = "​" if hidden else f"@{name or uid}"
            if parts:
                parts.append(" ")
                offset += 1
            parts.append(label)
            entities.append(InputMessageEntityMentionName(
                offset=offset, length=u16(label), user_id=user_id))
            offset += u16(label)
        if not entities:
            raise RuntimeError(
                "no member ids this surface can mention")
        body = "".join(parts)
        if text:
            body = f"{body}\n{text}"
        await self._client.send_message(
            entity, body, formatting_entities=entities)
        holder["mentioned"] = len(entities)

    def send_tagged(self, chat: ChatRef, text: str,
                    members: list[tuple[str, str]], *,
                    hidden: bool) -> dict[str, Any]:
        """Send a message mentioning members by id — /tagall
        (names visible) or /hidetag (the mention entities ride
        on zero-width characters: the text reads clean while
        every member is still notified).  MTProto mention-name
        entities resolve to the user even with no @username."""
        holder: dict[str, Any] = {}
        verdict = self._admin(
            self._tagged_coro(chat, text, members, hidden, holder),
            "tagged send")
        if verdict.get("ok"):
            verdict["mentioned"] = int(holder.get("mentioned") or 0)
        return verdict

    async def _ban_coro(self, chat: ChatRef, user_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights
        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=user,
            banned_rights=ChatBannedRights(
                until_date=None, view_messages=True)))

    def admin_ban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Ban a user from a group/channel."""
        return self._admin(self._ban_coro(chat, user_id), "ban")

    async def _unban_coro(self, chat: ChatRef, user_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights
        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=user,
            banned_rights=ChatBannedRights(until_date=None)))

    def admin_unban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Unban a user."""
        return self._admin(self._unban_coro(chat, user_id), "unban")

    async def _report_peer_coro(self, user_id: str, reason: str,
                                message: str) -> None:
        """MTProto account.reportPeer — the platform's own
        reporting route, the one Telegram Web's Report button
        calls. Only users can use this method: the userbot is the
        account, so it lives here and nowhere else. The reason
        names are Telegram's own ten ReportReason values
        (core.telegram.org/schema, account.reportPeer)."""
        from telethon.tl import functions, types
        reasons = {
            "spam": types.InputReportReasonSpam(),
            "violence": types.InputReportReasonViolence(),
            "pornography": types.InputReportReasonPornography(),
            "child_abuse": types.InputReportReasonChildAbuse(),
            "copyright": types.InputReportReasonCopyright(),
            "fake": types.InputReportReasonFake(),
            "illegal_drugs": types.InputReportReasonIllegalDrugs(),
            "personal_details": types.InputReportReasonPersonalDetails(),
            "geo_irrelevant": types.InputReportReasonGeoIrrelevant(),
            "other": types.InputReportReasonOther(),
        }
        if reason not in reasons:
            raise ValueError(f"unknown report reason {reason!r}")
        user = await self._client.get_entity(int(user_id))
        await self._client(functions.account.ReportPeerRequest(
            peer=user, reason=reasons[reason],
            message=str(message or "")[:400]))

    def admin_report_peer(self, user_id: str, reason: str = "other",
                          message: str = "") -> dict[str, Any]:
        """Report a user to Telegram for a Terms-of-Service
        violation. Telegram never tells the reporter the outcome —
        the returned Bool says only that the report was submitted,
        so the journal records the submission, never a claimed
        platform action."""
        return self._admin(
            self._report_peer_coro(user_id, reason, message),
            "report peer")

    async def _promote_coro(self, chat: ChatRef, user_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatAdminRights
        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        await self._client(functions.channels.EditAdminRequest(
            channel=entity, user_id=user,
            admin_rights=ChatAdminRights(
                change_info=True, post_messages=True,
                edit_messages=True, delete_messages=True,
                ban_users=True, invite_users=True,
                pin_messages=True, add_admins=False,
                manage_call=True),
            rank="admin"))

    def admin_promote(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Promote a user to admin."""
        return self._admin(self._promote_coro(chat, user_id), "promote")

    async def _demote_coro(self, chat: ChatRef, user_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatAdminRights
        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        await self._client(functions.channels.EditAdminRequest(
            channel=entity, user_id=user,
            admin_rights=ChatAdminRights(), rank=""))

    def admin_demote(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Demote an admin."""
        return self._admin(self._demote_coro(chat, user_id), "demote")

    async def _invite_link_coro(self, chat: ChatRef) -> str:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        result = await self._client(
            functions.messages.ExportChatInviteRequest(peer=entity))
        return getattr(result, "link", "")

    def admin_invite_link(self, chat: ChatRef) -> dict[str, Any]:
        """Get (or create) the group's invite link."""
        try:
            link = self._run_on_loop(self._invite_link_coro(chat), timeout=30.0)
            return {"ok": True, "link": link}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"invite link failed: {exc}"}

    async def _my_rights_coro(self, chat: ChatRef) -> dict[str, Any]:
        """What admin rights WE have in this chat. Honest capability check."""
        from telethon.tl import functions
        entity = await self._resolve(chat)
        me = await self._client.get_me()
        try:
            result = await self._client(functions.channels.GetParticipantRequest(
                channel=entity, participant=me))
            participant = getattr(result, "participant", None)
            rights = getattr(participant, "admin_rights", None)
            if rights is None:
                return {"is_admin": False, "rights": {}}
            return {
                "is_admin": True,
                "rights": {
                    k: bool(v) for k, v in vars(rights).items()
                    if not k.startswith("_")
                },
            }
        except Exception as exc:
            record_failure('telegram.TelegramAdapter._my_rights_coro', exc)
            return {"is_admin": False, "rights": {}}

    def admin_my_rights(self, chat: ChatRef) -> dict[str, Any]:
        """Check our own admin rights in a chat before acting."""
        try:
            return self._run_on_loop(self._my_rights_coro(chat), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"rights check failed: {exc}"}

    async def _member_role_coro(self, chat: ChatRef,
                                user_id: str) -> dict[str, Any]:
        """One member's participant type in a group/channel (MTProto).

        A user who is not a participant reports as LEFT, not as
        a lookup failure: the bot-claim probe reads this shape to
        learn the bot has left a room (presence False), and a
        network fault must never masquerade as a departure — so
        only the not-a-participant error maps to left, and every
        other failure stays a failure. The error is recognised
        by class name (Telethon's ``UserNotParticipantError``),
        never by message text."""
        from telethon.tl import functions
        entity = await self._resolve(chat)
        try:
            user = await self._client.get_entity(int(user_id))
        except Exception as exc:
            record_failure('telegram.TelegramAdapter._member_role_coro', exc)
            return {"ok": False, "error": "user not found"}
        try:
            result = await self._client(
                functions.channels.GetParticipantRequest(
                    channel=entity, participant=user))
        except Exception as exc:  # noqa: BLE001 - left vs fault
            if type(exc).__name__ == "UserNotParticipantError":
                return {"ok": True,
                        "participant_type":
                            "ChannelParticipantLeft"}
            raise
        participant = getattr(result, "participant", None)
        ptype = type(participant).__name__ if participant else ""
        return {"ok": True, "participant_type": ptype}

    def admin_member_mtproto(self, chat: ChatRef,
                             user_id: str) -> dict[str, Any]:
        """One member's role via MTProto (for group_roles resolution)."""
        try:
            return self._run_on_loop(
                self._member_role_coro(chat, user_id), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"member lookup failed: {exc}"}

    async def _restrict_coro(self, chat: ChatRef, user_id: str,
                             minutes: int = 60) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights
        import time as _t
        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        until = int(_t.time()) + max(60, minutes * 60) if minutes > 0 else None
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=user,
            banned_rights=ChatBannedRights(
                until_date=until, send_messages=True)))

    def admin_restrict(self, chat: ChatRef, user_id: str,
                       minutes: int = 60) -> dict[str, Any]:
        """Mute a user (restrict sending) for N minutes. 0 = indefinite."""
        return self._admin(
            self._restrict_coro(chat, user_id, minutes), "restrict")

    async def _unrestrict_coro(self, chat: ChatRef,
                               user_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights

        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        # Default banned rights = nothing banned: the mute lifts.
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=user,
            banned_rights=ChatBannedRights(until_date=None)))

    def admin_unrestrict(self, chat: ChatRef, user_id: str
                         ) -> dict[str, Any]:
        """Lift a mute (clear the send restriction)."""
        return self._admin(
            self._unrestrict_coro(chat, user_id), "unrestrict")

    async def _join_request_coro(self, chat: ChatRef,
                                 user_id: str,
                                 approve: bool) -> None:
        from telethon.tl import functions

        entity = await self._resolve(chat)
        user = await self._client.get_entity(int(user_id))
        await self._client(
            functions.messages.HideChatJoinRequestRequest(
                peer=entity, user_id=user, approved=bool(approve)))

    def admin_join_request(self, chat: ChatRef, user_id: str,
                           approve: bool) -> dict[str, Any]:
        """Decide a pending join request (DESIGN §28) over
        MTProto: HideChatJoinRequest with approved=True/False —
        the same decision the Bot API spells approve/decline."""
        return self._admin(
            self._join_request_coro(chat, user_id, approve),
            "join_request")

    # ── slow mode (DESIGN §4/§16) ─────────────────────────────
    # The Bot API has no slow-mode setter (slow_mode_delay is a
    # read-only Chat field) — this MTProto verb is the only way
    # Devon sets it: channels.toggleSlowMode.  The read rides
    # GetFullChannelRequest → full_chat.slowmode_seconds.

    async def _slow_mode_coro(self, chat: ChatRef,
                              seconds: int) -> None:
        from telethon.tl import functions

        entity = await self._resolve(chat)
        await self._client(
            functions.channels.ToggleSlowModeRequest(
                channel=entity, seconds=int(seconds)))

    def admin_set_slow_mode(self, chat: ChatRef,
                            seconds: int) -> dict[str, Any]:
        """Set the group's slow-mode delay: every member waits
        this long between messages.  0 disables.  Telegram
        accepts only 0, 5, 10, 30, 60, 300, 900, 3600 —
        anything else is refused here, never sent."""
        if int(seconds) not in SLOWMODE_ALLOWED_S:
            return {"ok": False,
                    "error": (f"slow mode delay {int(seconds)}s is not "
                              "one Telegram accepts — allowed: 0, 5, 10, "
                              "30, 60, 300, 900, 3600")}
        return self._admin(
            self._slow_mode_coro(chat, int(seconds)), "slow mode")

    async def _slow_mode_delay_coro(self, chat: ChatRef) -> int:
        from telethon.tl import functions

        entity = await self._resolve(chat)
        full = await self._client(
            functions.channels.GetFullChannelRequest(
                channel=entity))
        full_chat = getattr(full, "full_chat", None)
        value = getattr(full_chat, "slowmode_seconds", None)
        return int(value) if value is not None else 0

    def chat_slow_mode_delay(self, chat: ChatRef) -> dict[str, Any]:
        """The delay Telegram itself reports for this group
        (GetFullChannelRequest → slowmode_seconds; absent = off).
        Detection only — setting rides admin_set_slow_mode."""
        try:
            seconds = self._run_on_loop(
                self._slow_mode_delay_coro(chat), timeout=30.0)
            return {"ok": True, "seconds": int(seconds)}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False,
                    "error": f"slow mode read failed: {exc}"}

    # ── §16 P5 verbs (userbot surface) ─────────────────────────
    # MTProto carries two of the P5 acts itself (sender-chat
    # ban, topic rename); the rest are Bot-API-only affordances
    # and answer with the honest unsupported result in the same
    # shape the bot surface returns — never a silent no-op.

    async def _ban_sender_chat_coro(self, chat: ChatRef,
                                    sender_chat_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights
        entity = await self._resolve(chat)
        channel = await self._client.get_entity(int(sender_chat_id))
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=channel,
            banned_rights=ChatBannedRights(
                until_date=None, view_messages=True)))

    def admin_ban_sender_chat(self, chat: ChatRef,
                              sender_chat_id: str) -> dict[str, Any]:
        """Ban a CHANNEL identity from the room (MTProto: the
        same EditBannedRequest as a user ban, with the channel
        as the participant)."""
        return self._admin(
            self._ban_sender_chat_coro(chat, sender_chat_id),
            "ban_sender_chat")

    async def _unban_sender_chat_coro(self, chat: ChatRef,
                                      sender_chat_id: str) -> None:
        from telethon.tl import functions
        from telethon.tl.types import ChatBannedRights
        entity = await self._resolve(chat)
        channel = await self._client.get_entity(int(sender_chat_id))
        await self._client(functions.channels.EditBannedRequest(
            channel=entity, participant=channel,
            banned_rights=ChatBannedRights(until_date=None)))

    def admin_unban_sender_chat(self, chat: ChatRef,
                                sender_chat_id: str
                                ) -> dict[str, Any]:
        """Lift a sender-chat ban."""
        return self._admin(
            self._unban_sender_chat_coro(chat, sender_chat_id),
            "unban_sender_chat")

    async def _edit_forum_topic_coro(self, chat: ChatRef,
                                     thread_id: str,
                                     name: str) -> None:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        await self._client(functions.channels.EditForumTopicRequest(
            channel=entity, topic_id=int(thread_id),
            title=str(name or "")))

    def admin_forum_topic_edit(self, chat: ChatRef,
                               thread_id: str, name: str
                               ) -> dict[str, Any]:
        """Rename a forum topic over MTProto.  Note the duty's
        TRIGGER (is_name_implicit) is a Bot API flag — MTProto
        topics are recorded without it and never auto-renamed
        from this surface; the rename ACT works here."""
        return self._admin(
            self._edit_forum_topic_coro(chat, thread_id, name),
            "edit_forum_topic")

    def admin_set_member_tag(self, chat: ChatRef, user_id: str,
                             tag: str) -> dict[str, Any]:
        """Member tags are a Bot API affordance
        (setChatMemberTag, behind the bot's can_manage_tags
        right); MTProto has no equivalent."""
        return {"ok": False, "error": "unsupported: member tags "
                "are set by the bot surface (Bot API "
                "setChatMemberTag)"}

    def admin_reaction_wipe(self, chat: ChatRef, user_id: str
                            ) -> dict[str, Any]:
        """Reaction wipes are Bot-API-only
        (deleteAllMessageReactions)."""
        return {"ok": False, "error": "unsupported: reaction "
                "wipes run on the bot surface (Bot API "
                "deleteAllMessageReactions)"}

    def admin_answer_join_query(self, query_id: str, result: str
                                ) -> dict[str, Any]:
        """The join-request "queue" verdict is a guard-BOT
        affordance (answerChatJoinRequestQuery); the query id
        is minted for the bot that received the request."""
        return {"ok": False, "error": "unsupported: the queue "
                "verdict is answered by the bot that received "
                "the join query"}

    def admin_dm_applicant(self, user_chat_id: str, text: str
                           ) -> dict[str, Any]:
        """The applicant DM window keys off the Bot API's
        user_chat_id, which MTProto cannot address."""
        return {"ok": False, "error": "unsupported: the "
                "applicant DM window opens on the bot surface "
                "(user_chat_id is a Bot API address)"}

    def admin_user_boosts(self, chat: ChatRef, user_id: str
                          ) -> dict[str, Any]:
        """Per-user boost lookup is getUserChatBoosts (Bot
        API); boost intel reaches this surface's rooms
        through the bot's boost updates."""
        return {"ok": False, "error": "unsupported: per-user "
                "boost lookup runs on the bot surface (Bot API "
                "getUserChatBoosts)"}

    def admin_set_member_commands(self, chat: ChatRef,
                                  user_id: str,
                                  commands: Any) -> dict[str, Any]:
        """Command scopes are the BOT's own menu
        (setMyCommands) — a userbot has no bot menu to scope."""
        return {"ok": False, "error": "unsupported: command "
                "scopes belong to the bot surface (setMyCommands)"}

    def admin_clear_member_commands(self, chat: ChatRef,
                                    user_id: str) -> dict[str, Any]:
        return {"ok": False, "error": "unsupported: command "
                "scopes belong to the bot surface (setMyCommands)"}

    def admin_set_admin_commands(self, chat: ChatRef,
                                 commands: Any) -> dict[str, Any]:
        return {"ok": False, "error": "unsupported: command "
                "scopes belong to the bot surface (setMyCommands)"}

    def admin_clear_admin_commands(self, chat: ChatRef
                                   ) -> dict[str, Any]:
        return {"ok": False, "error": "unsupported: command "
                "scopes belong to the bot surface (setMyCommands)"}

    def send_ephemeral(self, chat: ChatRef, user_id: str,
                       text: str, *,
                       reply_to_message_id: str = "",
                       parse_mode: str = "",
                       buttons: Any = None
                       ) -> dict[str, Any]:
        """Ephemeral answers are a Bot API 10.2 affordance; a
        userbot message is visible to the whole room."""
        return {"ok": False, "error": "unsupported: ephemeral "
                "answers are sent by the bot surface (Bot API "
                "ephemeral_message_parameters)"}

    async def _member_photo_coro(self, user_id: str) -> bool:
        user = await self._client.get_entity(int(user_id))
        photo = getattr(user, "photo", None)
        return bool(photo is not None
                    and getattr(photo, "photo_id", None))

    def admin_member_photo(self, chat: ChatRef, user_id: str
                           ) -> dict[str, Any]:
        """Does this user have a profile photo (§28's photo
        criterion)?  The entity carries it directly — no extra
        call.  Errors read as ok=False = UNKNOWN to the caller,
        never as "no photo"."""
        try:
            has = self._run_on_loop(
                self._member_photo_coro(user_id), timeout=30.0)
            return {"ok": True, "has_photo": bool(has)}
        except Exception as exc:  # noqa: BLE001 - honest unknown
            return {"ok": False,
                    "error": f"member_photo failed: {exc}"}

    async def _delete_coro(self, chat: ChatRef, message_id: str) -> None:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        await self._client(functions.channels.DeleteMessagesRequest(
            channel=entity, id=[int(message_id)]))

    def admin_delete(self, chat: ChatRef, message_id: str) -> dict[str, Any]:
        """Delete a message (admin)."""
        return self._admin(self._delete_coro(chat, message_id), "delete")

    async def _members_coro(self, chat: ChatRef,
                            limit: int = 100,
                            cap: int = 500) -> list[dict[str, Any]]:
        entity = await self._resolve(chat)
        out: list[dict[str, Any]] = []
        async for u in self._client.iter_participants(
                entity, limit=max(1, min(cap, limit))):
            out.append(_member_row(u))
        return out

    def admin_members(self, chat: ChatRef,
                      limit: int = 100) -> dict[str, Any]:
        """List group/channel members."""
        try:
            members = self._run_on_loop(
                self._members_coro(chat, limit), timeout=60.0)
            return {"ok": True, "members": members,
                    "count": len(members)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"member list failed: {exc}"}

    def admin_members_full(self, chat: ChatRef,
                           limit: int = 20000) -> dict[str, Any]:
        """The FULL member list for the cleanup scan: same rows
        as :meth:`admin_members` (deleted flags + last-seen
        included) without the 500-row working cap.  ``truncated``
        is honest when a group outgrows even this: the scan then
        reports partial coverage instead of pretending it saw
        everyone."""
        cap = max(1, min(20000, limit))
        try:
            members = self._run_on_loop(
                self._members_coro(chat, cap + 1, cap=cap + 1),
                timeout=120.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"member list failed: {exc}"}
        truncated = len(members) > cap
        if truncated:
            members = members[:cap]
        return {"ok": True, "members": members,
                "count": len(members), "truncated": truncated}

    async def _administrators_coro(self, chat: ChatRef
                                   ) -> list[dict[str, Any]]:
        from telethon.tl.types import ChannelParticipantsAdmins

        entity = await self._resolve(chat)
        out = []
        try:
            async for u in self._client.iter_participants(
                    entity, filter=ChannelParticipantsAdmins):
                row = _member_row(u)
                participant = getattr(u, "participant", None)
                row["status"] = (
                    "creator" if type(participant).__name__
                    in ("ChannelParticipantCreator",
                        "ChatParticipantCreator")
                    else "administrator")
                out.append(row)
        except Exception:
            # Basic groups reject the channel filter: scan the
            # roster and keep participant types that carry
            # admin/creator standing — never guess from names.
            out = []
            async for u in self._client.iter_participants(entity):
                kind = type(getattr(u, "participant", None)).__name__
                if "Admin" not in kind and "Creator" not in kind:
                    continue
                row = _member_row(u)
                row["status"] = ("creator" if "Creator" in kind
                                 else "administrator")
                out.append(row)
        return out

    def admin_administrators(self, chat: ChatRef) -> dict[str, Any]:
        """Admin list with roles — the userbot twin of the bot
        adapter's getChatAdministrators, same result shape
        ({"ok", "administrators": [{id, name, username,
        status}]}), so /tagadmins + /listadmins ride either
        Telegram route."""
        try:
            admins = self._run_on_loop(
                self._administrators_coro(chat), timeout=60.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"admin list failed: {exc}"}
        return {"ok": True, "administrators": [
            {"id": a["id"], "name": a["name"],
             "username": a["username"], "status": a["status"],
             "title": ""} for a in admins]}

    # ── channel analytics reads (groups/channels census #3) ─────
    #
    # The MTProto route to the numbers the Bot API cannot give:
    # full-chat member counts, per-post view counts re-read from
    # the posts themselves, and the broadcast statistics Telegram
    # grants admin accounts on channels large enough to have
    # them.  Every read is honest: a number Telegram returned,
    # or ok=False with the reason — absence is never dressed
    # as 0.

    async def _member_count_coro(self, chat: ChatRef) -> int:
        from telethon.tl.functions.channels import \
            GetFullChannelRequest
        from telethon.tl.functions.messages import \
            GetFullChatRequest

        entity = await self._resolve(chat)
        count = None
        if getattr(entity, "broadcast", False) or getattr(
                entity, "megagroup", False):
            full = await self._client(
                GetFullChannelRequest(channel=entity))
            count = getattr(getattr(full, "full_chat", None),
                            "participants_count", None)
        else:
            full = await self._client(GetFullChatRequest(
                chat_id=int(getattr(entity, "id", 0) or 0)))
            count = getattr(getattr(full, "full_chat", None),
                            "participants_count", None)
            if count is None:
                chats = getattr(full, "chats", None) or []
                if chats:
                    count = getattr(chats[0],
                                    "participants_count", None)
        if count is None:
            count = getattr(entity, "participants_count", None)
        if count is None:
            raise ValueError(
                "telegram did not expose a member count here")
        return int(count)

    def admin_member_count(self, chat: ChatRef) -> dict[str, Any]:
        """Subscriber/member count over MTProto — the same
        result shape as the bot adapter's getChatMemberCount,
        for the surface the bot cannot ride (channels and
        groups the userbot holds).  A chat whose count Telegram
        will not expose reads ok=False, never a fabricated 0
        sample (the drive checks ``ok`` before recording)."""
        try:
            count = self._run_on_loop(
                self._member_count_coro(chat), timeout=30.0)
            return {"ok": True, "count": int(count), "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "count": 0,
                    "error": f"member count failed: {exc}"}

    async def _post_views_coro(self, chat: ChatRef,
                               message_ids: list[str]
                               ) -> dict[str, int]:
        from telethon.tl.functions.messages import \
            GetMessagesViewsRequest

        entity = await self._resolve(chat)
        out: dict[str, int] = {}
        ids = [int(m) for m in message_ids]
        # getMessagesViews answers at most 100 ids per call.
        for start in range(0, len(ids), 100):
            batch = ids[start:start + 100]
            result = await self._client(
                GetMessagesViewsRequest(
                    peer=entity, id=batch, increment=False))
            rows = list(getattr(result, "views", None) or [])
            if len(rows) == len(batch):
                for mid, row in zip(batch, rows):
                    views = getattr(row, "views", None)
                    if views is not None:
                        out[str(mid)] = int(views)
                continue
            # The vector came back a different length than the
            # ask — positional pairing would be a guess.  Re-read
            # the batch by id instead: each returned message
            # names itself and carries its own counter.
            msgs = await self._client.get_messages(
                entity, ids=batch)
            if not isinstance(msgs, list):
                msgs = [msgs]
            for msg in msgs:
                if msg is None:
                    continue
                views = getattr(msg, "views", None)
                if views is not None:
                    out[str(getattr(msg, "id"))] = int(views)
        return out

    def channel_post_views(self, chat: ChatRef,
                           message_ids: list[str]
                           ) -> dict[str, Any]:
        """Current view counts for published channel posts,
        re-read from Telegram (messages.getMessagesViews — the
        counters live on the posts, not on the send receipt,
        and they grow after posting).  Ids the platform returns
        no count for are simply absent from the mapping; the
        caller records only what is here."""
        ids = [str(m) for m in message_ids or [] if str(m)]
        if not ids:
            return {"ok": True, "views": {}}
        try:
            views = self._run_on_loop(
                self._post_views_coro(chat, ids), timeout=60.0)
            return {"ok": True, "views": views}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"post views failed: {exc}"}

    async def _broadcast_stats_coro(self, chat: ChatRef
                                    ) -> dict[str, Any]:
        from telethon.tl.functions.stats import \
            GetBroadcastStatsRequest

        entity = await self._resolve(chat)
        stats = await self._client(
            GetBroadcastStatsRequest(channel=entity))

        def _pair(value: Any) -> tuple[Any, Any]:
            return (getattr(value, "current", None),
                    getattr(value, "previous", None))

        followers, followers_prev = _pair(
            getattr(stats, "followers", None))
        views_pp, views_pp_prev = _pair(
            getattr(stats, "views_per_post", None))
        shares_pp, _shares_prev = _pair(
            getattr(stats, "shares_per_post", None))
        reactions_pp, _reactions_prev = _pair(
            getattr(stats, "reactions_per_post", None))
        notif = getattr(stats, "enabled_notifications", None)
        part = getattr(notif, "part", None)
        total = getattr(notif, "total", None)
        pct = None
        if part is not None and total:
            pct = round(100.0 * float(part) / float(total), 1)
        return {
            "followers": (int(followers)
                          if followers is not None else None),
            "followers_prev": (int(followers_prev)
                               if followers_prev is not None
                               else None),
            "views_per_post": (float(views_pp)
                               if views_pp is not None else None),
            "views_per_post_prev": (float(views_pp_prev)
                                    if views_pp_prev is not None
                                    else None),
            "shares_per_post": (float(shares_pp)
                                if shares_pp is not None else None),
            "reactions_per_post": (float(reactions_pp)
                                   if reactions_pp is not None
                                   else None),
            "enabled_notifications_pct": pct,
        }

    def channel_broadcast_stats(self, chat: ChatRef
                                ) -> dict[str, Any]:
        """Telegram's own broadcast statistics for a channel
        (stats.getBroadcastStats): follower level + growth and
        per-post view/share/reaction averages over the stats
        period.  Telegram grants this only to admins of
        channels with enough subscribers (500+); everywhere
        else the request refuses, and the refusal IS the
        result — ok=False with Telegram's reason, no zeros,
        no retry storm (the drive samples on the count
        cadence and records the refusal as the state)."""
        try:
            stats = self._run_on_loop(
                self._broadcast_stats_coro(chat), timeout=60.0)
            return {"ok": True, **stats}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"broadcast stats failed: {exc}"}

    # ── channel programming verbs (census gaps #8/#4) ──────────
    # The queue's non-text transports and the published-post
    # management reads/writes.  MTProto shapes here; the bot
    # adapter carries the Bot API shapes of the same verbs, and
    # the channel drive picks whichever adapter holds the
    # channel key — a surface missing a verb is honest absence
    # at the console, never a fake success.

    async def _send_poll_coro(self, chat: ChatRef, question: str,
                              options: list[str], *,
                              anonymous: bool, multiple: bool,
                              quiz: bool,
                              correct_option: int | None,
                              explanation: str) -> Any:
        import random as _random

        from telethon.tl.functions.messages import \
            SendMediaRequest
        from telethon.tl.types import InputMediaPoll, Poll, \
            PollAnswer

        entity = await self._resolve(chat)

        def _poll() -> Any:
            # Telethon ≥1.38 wants TextWithEntities for the
            # question/answers; older pins take plain strings.
            # Build the rich form, fall back on TypeError — the
            # poll that goes out is identical either way.
            try:
                from telethon.tl.types import TextWithEntities

                def _t(s: str) -> Any:
                    return TextWithEntities(text=s, entities=[])

                return Poll(
                    id=_random.getrandbits(63), quiz=bool(quiz),
                    public_voters=not anonymous,
                    multiple_choice=bool(multiple),
                    question=_t(question),
                    answers=[PollAnswer(text=_t(o),
                                        option=bytes([i]))
                             for i, o in enumerate(options)],
                    correct_answers=(
                        [bytes([int(correct_option)])]
                        if quiz and correct_option is not None
                        else None),
                    solution=str(explanation or "") or None)
            except TypeError:
                return Poll(
                    id=_random.getrandbits(63), quiz=bool(quiz),
                    public_voters=not anonymous,
                    multiple_choice=bool(multiple),
                    question=str(question),
                    answers=[PollAnswer(text=str(o),
                                        option=bytes([i]))
                             for i, o in enumerate(options)],
                    correct_answers=(
                        [bytes([int(correct_option)])]
                        if quiz and correct_option is not None
                        else None),
                    solution=str(explanation or "") or None)

        result = await self._client(SendMediaRequest(
            peer=entity, media=InputMediaPoll(poll=_poll()),
            message="", random_id=_random.getrandbits(63)))
        for upd in getattr(result, "updates", None) or []:
            msg = getattr(upd, "message", None)
            if msg is not None and getattr(msg, "id", None):
                return msg
        raise ValueError("poll send returned no message")

    def send_poll(self, chat: ChatRef, question: str,
                  options: list[str], *, anonymous: bool = True,
                  multiple: bool = False, quiz: bool = False,
                  correct_option: int | None = None,
                  explanation: str = "") -> SendResult:
        """Publish a poll to a channel/group via MTProto
        (messages.sendMedia with InputMediaPoll).  The flags
        are the ones Telegram itself supports: anonymous
        voting (the default; public_voters is its inverse),
        multiple answers, and quiz mode with a correct option
        + explanation.  Telegram's own shape rules are checked
        up front so a malformed poll fails in Devon's words,
        not as a raw TL error."""
        if self._client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        opts = [str(o or "").strip() for o in options or []]
        if not str(question or "").strip():
            return SendResult(ok=False, platform=self.name,
                              error="a poll needs a question")
        if not 2 <= len(opts) <= 10 or any(
                not o or len(o) > 100 for o in opts):
            return SendResult(
                ok=False, platform=self.name,
                error="a poll needs 2–10 options of ≤100 "
                      "characters each")
        if len(str(question)) > 255:
            return SendResult(ok=False, platform=self.name,
                              error="poll questions cap at 255 "
                                    "characters")
        if quiz and (correct_option is None
                     or not 0 <= int(correct_option) < len(opts)):
            return SendResult(
                ok=False, platform=self.name,
                error="a quiz poll names its correct option")
        started = time.perf_counter()
        try:
            msg = self._run_on_loop(self._send_poll_coro(
                chat, str(question), opts, anonymous=anonymous,
                multiple=multiple, quiz=quiz,
                correct_option=correct_option,
                explanation=explanation), timeout=60.0)
            self.stats["sent"] += 1
            views = getattr(msg, "views", None)
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(getattr(msg, "id", "") or ""),
                seconds=time.perf_counter() - started,
                views=views if isinstance(views, int) else None)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    async def _send_input_media_coro(self, chat: ChatRef,
                                     media: Any) -> Any:
        """Send one pre-built InputMedia via SendMediaRequest
        (the poll path's shape, shared by the location /
        venue / contact verbs of parity bundle #9): the
        message is extracted from the result's updates, and
        a send that produces no message raises — unproven is
        never success."""
        import random as _random

        from telethon.tl.functions.messages import SendMediaRequest

        entity = await self._resolve(chat)
        result = await self._client(SendMediaRequest(
            peer=entity, media=media, message="",
            random_id=_random.getrandbits(63)))
        for upd in getattr(result, "updates", None) or []:
            msg = getattr(upd, "message", None)
            if msg is not None and getattr(msg, "id", None):
                self._remember_sent(getattr(msg, "id", None))
                return msg
        raise ValueError("media send returned no message")

    def _send_input_media(self, chat: ChatRef,
                          media: Any) -> SendResult:
        """The sync wrapper every InputMedia verb shares:
        run the coro on the adapter loop, count the send,
        and turn any raise into an honest SendResult."""
        started = time.perf_counter()
        try:
            msg = self._run_on_loop(
                self._send_input_media_coro(chat, media),
                timeout=60.0)
            self.stats["sent"] += 1
            views = getattr(msg, "views", None)
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(getattr(msg, "id", "") or ""),
                seconds=time.perf_counter() - started,
                views=views if isinstance(views, int) else None)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    def send_location(self, chat: ChatRef, latitude: float,
                      longitude: float) -> SendResult:
        """Drop a static location pin via MTProto
        (messages.sendMedia with InputMediaGeoPoint) —
        parity bundle #9.  A bare geo point carries
        coordinates only; a named place is send_venue."""
        if self._client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        from telethon.tl.types import InputGeoPoint, InputMediaGeoPoint

        media = InputMediaGeoPoint(geo_point=InputGeoPoint(
            lat=float(latitude), long=float(longitude)))
        return self._send_input_media(chat, media)

    def send_venue(self, chat: ChatRef, latitude: float,
                   longitude: float, title: str,
                   address: str = "") -> SendResult:
        """Send a named place via MTProto InputMediaVenue
        (parity bundle #9): the pin carries its title and
        street address — Telegram's venue form."""
        if self._client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        title = str(title or "").strip()
        if not title:
            return SendResult(ok=False, platform=self.name,
                              error="a venue needs the place's "
                                    "title")
        from telethon.tl.types import InputGeoPoint, InputMediaVenue

        media = InputMediaVenue(
            geo_point=InputGeoPoint(lat=float(latitude),
                                    long=float(longitude)),
            title=title, address=str(address or ""),
            provider="", venue_id="", venue_type="")
        return self._send_input_media(chat, media)

    def send_contact(self, chat: ChatRef, phone: str, name: str,
                     *, vcard: str = "") -> SendResult:
        """Share a contact card via MTProto InputMediaContact
        (parity bundle #9): phone + first/last name are the
        type's own fields; a caller-supplied vCard rides
        along when given."""
        if self._client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        problem = contact_shape_error(phone, name)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        words = str(name).strip().split(None, 1)
        from telethon.tl.types import InputMediaContact

        media = InputMediaContact(
            phone_number=str(phone).strip(),
            first_name=words[0],
            last_name=words[1] if len(words) > 1 else "",
            vcard=str(vcard or ""))
        return self._send_input_media(chat, media)

    def channel_poll_results(self, chat: ChatRef,
                             message_id: str) -> dict[str, Any]:
        """Read a published poll's CURRENT results back from
        the platform: the counters live on the message's poll
        media (total voters + per-option voters), re-read long
        after posting like the view counters.  A message that
        is not a poll, or a poll whose results Telegram does
        not expose on this read, answers ok=False — absence,
        never invented numbers."""
        if self._client is None:
            return {"ok": False, "error": "not connected"}

        async def _do() -> dict[str, Any]:
            entity = await self._resolve(chat)
            msg = await self._client.get_messages(
                entity, ids=int(message_id))
            if isinstance(msg, list):
                msg = msg[0] if msg else None
            media = getattr(msg, "media", None)
            poll = getattr(media, "poll", None)
            if poll is None:
                return {"ok": False,
                        "error": "that post is not a poll"}
            results = getattr(media, "results", None)
            if results is None:
                return {"ok": False,
                        "error": "Telegram returned no results "
                                 "for this poll"}
            answers = list(getattr(poll, "answers", None) or [])
            voters = {bytes(v.option): v for v in
                      (getattr(results, "results", None) or [])}
            correct = {bytes(c) for c in
                       (getattr(poll, "correct_answers", None)
                        or [])}
            options = []
            for answer in answers:
                opt = bytes(getattr(answer, "option", b""))
                row = voters.get(opt)
                options.append({
                    "text": self._answer_text(answer),
                    "voters": (int(row.voters)
                               if row is not None
                               and getattr(row, "voters", None)
                               is not None else None),
                    "chosen": (bool(row.chosen)
                               if row is not None else False),
                    "correct": (opt in correct
                                if correct else None),
                })
            total = getattr(results, "total_voters", None)
            return {"ok": True,
                    "total_voters": (int(total)
                                     if total is not None
                                     else None),
                    "options": options}

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"poll results failed: {exc}"}

    def forward_post(self, from_chat: ChatRef, message_id: str,
                     to_chat: ChatRef) -> SendResult:
        """Native-forward one published post into another
        channel (messages.forwardMessages): the forward keeps
        Telegram's own attribution — it is the platform's
        cross-post, not a re-typed copy."""
        if self._client is None:
            return SendResult(ok=False, platform=self.name,
                              error="not connected")
        started = time.perf_counter()

        async def _do() -> Any:
            src = await self._resolve(from_chat)
            dst = await self._resolve(to_chat)
            out = await self._client.forward_messages(
                dst, [int(message_id)], from_peer=src)
            if isinstance(out, list):
                out = out[0] if out else None
            if out is None or not getattr(out, "id", None):
                raise ValueError(
                    "forward returned no message")
            return out

        try:
            msg = self._run_on_loop(_do(), timeout=60.0)
            self.stats["sent"] += 1
            views = getattr(msg, "views", None)
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(getattr(msg, "id", "") or ""),
                seconds=time.perf_counter() - started,
                views=views if isinstance(views, int) else None)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    def edit_post(self, chat: ChatRef, message_id: str,
                  text: str) -> dict[str, Any]:
        """Edit one of this account's own published posts
        (messages.editMessage).  Telegram refuses edits to
        polls and to other people's posts; the refusal is the
        result, in Telegram's words."""
        async def _do() -> None:
            entity = await self._resolve(chat)
            await self._client.edit_message(
                entity, int(message_id), str(text or ""))

        return self._admin(_do(), "edit post")

    async def _discussion_link_coro(self, chat: ChatRef
                                    ) -> str:
        from telethon.tl.functions.channels import \
            GetFullChannelRequest

        entity = await self._resolve(chat)
        full = await self._client(
            GetFullChannelRequest(channel=entity))
        linked = getattr(
            getattr(full, "full_chat", None),
            "linked_chat_id", None)
        if not linked:
            return ""
        raw = str(linked)
        # MTProto names the linked supergroup by its bare id;
        # Devon's chat keys carry the marked -100 form the Bot
        # API returns natively.
        return raw if raw.startswith("-") else f"-100{raw}"

    def channel_discussion_link(self, chat: ChatRef
                                ) -> dict[str, Any]:
        """The channel's linked discussion group, from the
        platform itself (channels.getFullChannel →
        linked_chat_id).  ``linked_chat_id`` is the marked
        chat id in Devon key form, or "" when the channel has
        no discussion group — a real state, not an error.  A
        chat Telegram won't describe answers ok=False."""
        try:
            linked = self._run_on_loop(
                self._discussion_link_coro(chat), timeout=30.0)
            return {"ok": True, "linked_chat_id": linked}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"discussion link failed: {exc}"}

    def member_by_username(self, chat: ChatRef, username: str
                           ) -> dict[str, Any] | None:
        """One Telegram user by @handle, via the username
        registry (DESIGN §29 path 5): the member-resolution
        organ's deep lookup when the ledger and the group's
        own lists miss.  A handle that names a channel/group,
        or no handle at all, returns None.  Read-only."""
        if self._client is None:
            return None

        async def _do() -> dict[str, Any] | None:
            entity = await self.resolve_username(username)
            if entity is None:
                return None
            if not hasattr(entity, "first_name"):
                return None  # a channel/group, not a person
            return {
                "id": str(getattr(entity, "id", "") or ""),
                "username": getattr(entity, "username", "") or "",
                "name": " ".join(filter(None, [
                    getattr(entity, "first_name", ""),
                    getattr(entity, "last_name", "")])).strip(),
                "bot": bool(getattr(entity, "bot", False)),
            }

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - a path, not a dependency
            _log.debug("telegram member_by_username failed: %s", exc)
            return None

    def user_full(self, user_id: str) -> dict[str, Any] | None:
        """One Telegram user, full (member-intel dossier): the
        entity behind an ID — username, display name, bio, last
        seen, every flag the platform itself carries (bot,
        premium, verified, scam, fake, restricted, support),
        language, all usernames (primary + collectible), the
        linked personal channel when the account has one, the
        profile photo (presence + count), and the phone number
        ONLY when Telegram itself hands it over, which is only
        for mutual contacts or an everybody-visible number.
        ``phone`` is None otherwise — never a guess, never
        borrowed from another account.  Every field is read
        off the MTProto objects with getattr, so an older
        layer that lacks a field leaves it absent instead of
        crashing the read.  Read-only; None when the userbot
        is down or the user cannot be read."""
        if self._client is None:
            return None

        async def _do() -> dict[str, Any] | None:
            from telethon.tl.functions.users import (
                GetFullUserRequest,
            )

            try:
                peer: Any = int(str(user_id))
            except (TypeError, ValueError):
                peer = str(user_id)
            full = await self._client(GetFullUserRequest(peer))
            # How many profile photos the account holds (a
            # second, cheap call — limit 1, the count rides
            # along). Absent when the read fails, never 0
            # dressed up as "no photos".
            photo_count: int | None = None
            try:
                from telethon.tl.functions.photos import (
                    GetUserPhotosRequest,
                )

                photos = await self._client(
                    GetUserPhotosRequest(peer, offset=0, max_id=0,
                                         limit=1))
                photo_count = int(getattr(photos, "count", 0) or 0)
            except Exception:  # noqa: BLE001 - count stays absent
                photo_count = None
            return _shape_full_user(full, photo_count=photo_count)

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - a path, not a dependency
            _log.debug("telegram user_full failed: %s", exc)
            return None

    def user_photo_path(self, user_id: str, dest_dir: str
                        ) -> str | None:
        """The target's CURRENT profile photo, downloaded to
        dest_dir — the picture itself behind a /lookup, not
        just its id.  None when there is no photo, the userbot
        is down, or the download fails.  Read-only; the caller
        owns the file afterwards (including deleting it)."""
        if self._client is None:
            return None

        async def _do() -> str | None:
            import os

            try:
                peer: Any = int(str(user_id))
            except (TypeError, ValueError):
                peer = str(user_id)
            path = await self._client.download_profile_photo(
                peer,
                file=os.path.join(
                    dest_dir, f"pfp-{user_id}.jpg"))
            return str(path) if path else None

        try:
            return self._run_on_loop(_do(), timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - no photo, no crash
            _log.debug("telegram user photo download failed: %s",
                       exc)
            return None

    def user_contact_phone(self, user_id: str) -> str | None:
        """The phone number for one user out of the userbot
        account's OWN contact list — the numbers Devon
        legitimately holds because the owner saved them (or
        /addcontact saved them).  A mutual contact's number is
        visible to the account by construction; a stranger
        returns None, never a guess.  Read-only."""
        if self._client is None:
            return None

        async def _do() -> str | None:
            contacts = await self._client.get_contacts()
            wanted = str(user_id)
            for entry in contacts or []:
                if str(getattr(entry, "id", "") or "") == wanted:
                    return str(getattr(entry, "phone", "") or "") \
                        or None
            return None

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - no number, no crash
            _log.debug("telegram contact phone read failed: %s",
                       exc)
            return None

    def list_contacts(self) -> list[dict[str, Any]]:
        """The userbot account's OWN contact list as member
        rows — the candidate-gathering fan-out for name
        lookups, and the contact route of the phone ladder.
        A contact is someone the owner saved, so a name
        match here is a real person he knows. [] when the
        userbot is down. Read-only."""
        if self._client is None:
            return []

        async def _do() -> list[dict[str, Any]]:
            contacts = await self._client.get_contacts()
            return [_member_row(entry) for entry in contacts or []]

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - no list, no crash
            _log.debug("telegram contact list read failed: %s", exc)
            return []

    def search_group_members(self, chat: ChatRef, query: str,
                             limit: int = 50
                             ) -> list[dict[str, Any]]:
        """Members of one group whose name or handle matches
        ``query`` — Telethon's iter_participants search, the
        name fan-out's per-group rung. [] when the userbot is
        down or the group cannot be read. Read-only."""
        if self._client is None:
            return []

        async def _do() -> list[dict[str, Any]]:
            entity = await self._resolve(chat)
            out: list[dict[str, Any]] = []
            async for u in self._client.iter_participants(
                    entity, search=str(query or ""),
                    limit=max(1, int(limit))):
                out.append(_member_row(u))
            return out

        try:
            return self._run_on_loop(_do(), timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - no rows, no crash
            _log.debug("telegram group member search failed: %s",
                       exc)
            return []

    def search_usernames(self, query: str,
                         limit: int = 10) -> list[dict[str, Any]]:
        """contacts.search: Telegram's own username-substring
        search — it matches HANDLE substrings only, never
        display names, and it is user-only (a bot session
        answers BOT_METHOD_INVALID). That is why it feeds the
        candidate list as one rung among several, never
        presented as a name search on its own. [] when the
        userbot is down. Read-only."""
        if self._client is None:
            return []

        async def _do() -> list[dict[str, Any]]:
            from telethon.tl.functions.contacts import SearchRequest

            result = await self._client(SearchRequest(
                q=str(query or ""), limit=max(1, int(limit))))
            out: list[dict[str, Any]] = []
            for user in getattr(result, "users", None) or []:
                out.append(_member_row(user))
            return out

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - no rows, no crash
            _log.debug("telegram username search failed: %s", exc)
            return []

    def _debounce_phone_call(self) -> None:
        """One phone call per 3 s, across resolvePhone and
        importContacts — Telegram floods fast on these, and a
        lookup must never burn the account's standing."""
        import time

        now = time.monotonic()
        last = float(getattr(self, "_last_phone_call_at", 0.0)
                     or 0.0)
        wait = 3.0 - (now - last)
        if wait > 0:
            time.sleep(wait)
        self._last_phone_call_at = time.monotonic()

    def resolve_phone(self, phone: str) -> dict[str, Any] | None:
        """contacts.resolvePhone: the account behind one
        number, without adding it as a contact. Debounced to
        one call per 3 s. PHONE_NOT_OCCUPIED — no account, or
        the account's privacy blocks the read — answers None,
        honestly. User-only: a bot session cannot call it.
        Read-only."""
        if self._client is None:
            return None
        digits = "".join(c for c in str(phone or "") if c.isdigit())
        if not digits:
            return None

        async def _do() -> dict[str, Any] | None:
            from telethon.tl.functions.contacts import (
                ResolvePhoneRequest,
            )

            result = await self._client(
                ResolvePhoneRequest(phone=digits))
            users = getattr(result, "users", None) or []
            user = users[0] if users else None
            if user is None:
                return None
            first = str(getattr(user, "first_name", "") or "")
            last = str(getattr(user, "last_name", "") or "")
            return {
                "id": str(getattr(user, "id", "") or ""),
                "username": str(getattr(user, "username", "")
                                or ""),
                "name": " ".join(p for p in (first, last) if p),
            }

        try:
            self._debounce_phone_call()
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - no account, no crash
            _log.debug("telegram resolve phone failed: %s", exc)
            return None

    def import_phone_contact(self, phone: str, first_name: str = "",
                             last_name: str = ""
                             ) -> dict[str, Any] | None:
        """contacts.importContacts in the Bellingcat shape: one
        number per lookup, debounced, and the contact is
        DELETED again right after (contacts.deleteContacts),
        so the lookup never pollutes the owner's contact
        list. The import answers with the account the number
        belongs to — the caller compares its id with the
        lookup target before trusting any number it returns.
        Hard per-lookup cap: this method imports exactly one
        number, never a batch. User-only. None when the
        number has no account or the read fails."""
        if self._client is None:
            return None
        digits = "".join(c for c in str(phone or "") if c.isdigit())
        if not digits:
            return None

        async def _do() -> dict[str, Any] | None:
            from telethon.tl.functions.contacts import (
                DeleteContactsRequest,
                ImportContactsRequest,
            )
            from telethon.tl.types import InputPhoneContact, InputUser

            result = await self._client(ImportContactsRequest([
                InputPhoneContact(client_id=0, phone=digits,
                                  first_name=str(first_name or ""),
                                  last_name=str(last_name or ""))]))
            users = getattr(result, "users", None) or []
            user = users[0] if users else None
            # Delete-after, best-effort: the lookup leaves no
            # contact behind. A failed delete never changes
            # the lookup's answer.
            try:
                ids: list[Any] = []
                for entry in getattr(result, "imported", None) or []:
                    uid = getattr(entry, "user_id", None)
                    if not uid:
                        continue
                    for known in users:
                        if str(getattr(known, "id", "")) == str(uid):
                            ids.append(InputUser(
                                uid,
                                getattr(known, "access_hash", 0)))
                            break
                if ids:
                    await self._client(DeleteContactsRequest(ids))
            except Exception:  # noqa: BLE001 - delete is best-effort
                pass
            if user is None:
                return None
            first = str(getattr(user, "first_name", "") or "")
            last = str(getattr(user, "last_name", "") or "")
            return {
                "id": str(getattr(user, "id", "") or ""),
                "username": str(getattr(user, "username", "")
                                or ""),
                "name": " ".join(p for p in (first, last) if p),
            }

        try:
            self._debounce_phone_call()
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - no account, no crash
            _log.debug("telegram import phone failed: %s", exc)
            return None

    def common_chats(self, user_id: str
                     ) -> list[dict[str, Any]] | None:
        """Groups/chats shared between the userbot account and a
        user (MTProto messages.getCommonChats) — the exact half
        of "which groups are they in" that Devon's own ledger
        cannot see.  These are the userbot account's shared
        groups, which may differ from the bot's groups; the
        dossier labels them as such.  None when unavailable."""
        if self._client is None:
            return None

        async def _do() -> list[dict[str, Any]]:
            from telethon.tl.functions.messages import (
                GetCommonChatsRequest,
            )

            try:
                peer: Any = int(str(user_id))
            except (TypeError, ValueError):
                peer = str(user_id)
            res = await self._client(
                GetCommonChatsRequest(peer, 0, 100))
            out: list[dict[str, Any]] = []
            for chat in getattr(res, "chats", None) or []:
                out.append({
                    "id": str(getattr(chat, "id", "") or ""),
                    "title": str(getattr(chat, "title", "") or ""),
                    "username": str(
                        getattr(chat, "username", "") or ""),
                })
            return out

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - a path, not a dependency
            _log.debug("telegram common_chats failed: %s", exc)
            return None

    @staticmethod
    def _user_update_facts(event: Any) -> dict[str, str] | None:
        """The identity facts out of a Telethon UserUpdate event:
        user id, username, display name, plus the presence
        transition the event carries ("online" when the user just
        came online, "offline" when they just went offline, "" when
        the update is not a presence transition — a rename, a
        typing pulse, anything else), plus the current profile
        photo id when the event carries a user object with one —
        a photo change rides the same event, so a silent photo
        swap is caught while the member says nothing.  None when
        the event carries no attributable user — an
        unattributable update journals against nothing, never a
        guess."""
        if getattr(event, "online", None) is True:
            online = "online"
        elif getattr(event, "offline", None) is True:
            online = "offline"
        else:
            online = ""
        user = getattr(event, "user", None)
        photo_id = ""
        if user is not None:
            uid = getattr(user, "id", None)
            username = str(getattr(user, "username", "") or "")
            first = str(getattr(user, "first_name", "") or "")
            last = str(getattr(user, "last_name", "") or "")
            name = " ".join(p for p in (first, last) if p)
            photo = getattr(user, "photo", None)
            photo_id = str(getattr(photo, "photo_id", "") or "") \
                if photo is not None else ""
        else:
            uid = (getattr(event, "user_id", None)
                   or getattr(event, "sender_id", None))
            username = str(getattr(event, "username", "") or "")
            name = str(getattr(event, "name", "") or "")
            if not name:
                first = str(getattr(event, "first_name", "") or "")
                last = str(getattr(event, "last_name", "") or "")
                name = " ".join(p for p in (first, last) if p)
        if not uid:
            return None
        return {"user_id": str(uid), "username": username,
                "name": name, "online": online,
                "photo_id": photo_id}

    def message_sender(self, chat: ChatRef, message_id: str
                       ) -> dict[str, Any] | None:
        """Who wrote ONE message, fetched by id (DESIGN §29
        path 5) — the only route that names the author of a
        message sent before the bot deployed, when neither
        the platform's reply payload nor any local record
        carries them.  ``kind`` is "user" for a person and
        "channel" for a channel post / anonymous admin post
        (its sender is a chat, not a member).  Read-only;
        None when the message or its sender is gone."""
        if self._client is None:
            return None

        async def _do() -> dict[str, Any] | None:
            entity = await self._resolve(chat)
            if entity is None:
                return None
            msgs = await self._client.get_messages(
                entity, ids=int(message_id))
            msg = msgs[0] if isinstance(msgs, list) else msgs
            if msg is None:
                return None
            sender = getattr(msg, "sender", None)
            if sender is None:
                sender_id = getattr(msg, "sender_id", None)
                if sender_id:
                    try:
                        sender = await self._client.get_entity(
                            sender_id)
                    except Exception:  # noqa: BLE001
                        sender = None
            if sender is None:
                return None
            if hasattr(sender, "first_name"):
                return {
                    "id": str(getattr(sender, "id", "") or ""),
                    "username": getattr(sender, "username", "")
                    or "",
                    "name": " ".join(filter(None, [
                        getattr(sender, "first_name", ""),
                        getattr(sender, "last_name", "")])).strip(),
                    "kind": "user",
                }
            return {
                "id": str(getattr(sender, "id", "") or ""),
                "username": getattr(sender, "username", "") or "",
                "name": str(getattr(sender, "title", "") or ""),
                "kind": "channel",
            }

        try:
            return self._run_on_loop(_do(), timeout=30.0)
        except Exception as exc:  # noqa: BLE001 - a path, not a dependency
            _log.debug("telegram message_sender failed: %s", exc)
            return None

    async def _forum_topic_coro(self, chat: ChatRef, title: str) -> int:
        from telethon.tl import functions
        entity = await self._resolve(chat)
        result = await self._client(functions.channels.CreateForumTopicRequest(
            channel=entity, title=title[:128], random_id=__import__(
                "random").randrange(1, 2**63)))
        topic = result.updates[0] if getattr(result, "updates", None) else None
        return int(getattr(topic, "id", 0) or 0)

    def admin_forum_topic(self, chat: ChatRef,
                          title: str) -> dict[str, Any]:
        """Create a forum topic (supergroups with topics enabled). MTProto."""
        try:
            tid = self._run_on_loop(
                self._forum_topic_coro(chat, title), timeout=30.0)
            return {"ok": True, "topic_id": tid}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"forum topic failed: {exc}"}


# ── Bot API adapter ────────────────────────────────────────────────────────────

_BOT_API = "https://api.telegram.org/bot{token}/{method}"
_BOT_FILE_API = "https://api.telegram.org/file/bot{token}/{path}"

_BOT_CHAT_TYPES = {
    "private": ChatKind.DM,
    "group": ChatKind.GROUP,
    "supergroup": ChatKind.GROUP,
    "channel": ChatKind.CHANNEL,
}


# ── join attribution (growth: referrals / add-the-bot) ─────────────
# The inviter signal the referral organ needs lives in three Bot
# API places, all previously dropped on the floor here: the sender
# of a new_chat_members service message (the adder), the
# invite_link on chat_join_request / chat_member updates (a
# per-member referral link is named ref:<code>), and the
# chat_member / my_chat_member updates themselves (member joins
# with their link; the bot being added/promoted). These pure
# parsers shape that signal into meta; the group surface decides
# what it means (group_growth.attribute_referral).

def _tg_user_shape(user: Any) -> dict[str, Any]:
    """One Bot API User as the meta shape join events carry."""
    if not isinstance(user, dict):
        return {"id": "", "username": "", "name": "",
                "first_name": "", "last_name": "", "is_bot": False}
    return {
        "id": str(user.get("id", "") or ""),
        "username": str(user.get("username") or ""),
        "name": str(user.get("first_name") or ""),
        "first_name": str(user.get("first_name") or ""),
        "last_name": str(user.get("last_name") or ""),
        "is_bot": bool(user.get("is_bot")),
    }


def _invite_link_meta(link: Any) -> dict[str, Any] | None:
    """A Bot API ChatInviteLink as meta, or None when absent.

    Carries the parsed referral code when the link is one of ours
    (named ``ref:<code>``) — that code is the attribution."""
    if not isinstance(link, dict) or not link:
        return None
    name = str(link.get("name") or "")
    code = None
    if name:
        try:
            from ...community.group_growth import (
                parse_referral_link_name)
            code = parse_referral_link_name(name)
        except Exception:  # noqa: BLE001 - attribution is best-effort
            code = None
    creator = link.get("creator") or {}
    return {
        "invite_link": str(link.get("invite_link") or ""),
        "name": name,
        "creator_id": str(creator.get("id", "") or "")
        if isinstance(creator, dict) else "",
        "creates_join_request": bool(
            link.get("creates_join_request")),
        "is_primary": bool(link.get("is_primary")),
        "is_revoked": bool(link.get("is_revoked")),
        "referral_code": code or "",
    }


def join_attribution_meta(msg: Any) -> dict[str, Any]:
    """Attribution meta for a join service message: who added the
    new members (the message sender — Telegram's adder signal;
    a self-join has adder == the joiner) and the invite link when
    the payload carries one. Pure; {} when there is no signal."""
    if not isinstance(msg, dict):
        return {}
    out: dict[str, Any] = {}
    adder = _tg_user_shape(msg.get("from"))
    if adder["id"]:
        out["adder"] = adder
    link = _invite_link_meta(msg.get("invite_link"))
    if link:
        out["invite_link"] = link
        if link["referral_code"]:
            out["referral_code"] = link["referral_code"]
    return out


def parse_chat_member_update(
        payload: Any, *, my: bool = False,
        bot_id: Any = None) -> dict[str, Any] | None:
    """A chat_member / my_chat_member update as service meta.

    ``my=True`` is the bot's own membership changing (added,
    promoted, demoted, removed — the add-the-bot landing signal);
    ``my=False`` is a member's, carrying the invite link they
    joined through when Telegram reports one (referral
    attribution) and the actor who caused the change. Returns
    None for a payload with no chat/member ids. Pure."""
    if not isinstance(payload, dict):
        return None
    chat = payload.get("chat") or {}
    if not isinstance(chat, dict):
        return None
    chat_id = str(chat.get("id", "") or "")
    old = payload.get("old_chat_member") or {}
    new = payload.get("new_chat_member") or {}
    if not isinstance(old, dict):
        old = {}
    if not isinstance(new, dict):
        new = {}
    member = _tg_user_shape(new.get("user") or old.get("user"))
    if not chat_id or not member["id"]:
        return None
    old_status = str(old.get("status") or "")
    new_status = str(new.get("status") or "")
    in_room = ("member", "administrator", "creator", "restricted")
    joined = new_status in in_room and old_status not in in_room
    left = old_status in in_room and new_status not in in_room
    is_bot_self = bool(
        bot_id is not None and str(bot_id) == member["id"])
    meta: dict[str, Any] = {
        "service": "bot_member_update" if my else "member_update",
        "chat_id": chat_id,
        "chat_title": str(chat.get("title") or ""),
        "chat_type": str(chat.get("type") or ""),
        "actor": _tg_user_shape(payload.get("from")),
        "member": member,
        "old_status": old_status,
        "new_status": new_status,
        "joined": joined,
        "left": left,
        "date": payload.get("date"),
    }
    link = _invite_link_meta(payload.get("invite_link"))
    if link:
        meta["invite_link"] = link
        if link["referral_code"]:
            meta["referral_code"] = link["referral_code"]
    if my or is_bot_self:
        meta["bot_added"] = bool(joined)
        meta["bot_promoted"] = bool(
            new_status == "administrator"
            and old_status != "administrator")
        meta["bot_removed"] = bool(left)
    return meta


def _chunk_text(text: str, limit: int) -> list[str]:
    """Split text into chunks of at most ``limit`` chars, preferring newlines."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    if rest:
        chunks.append(rest)
    return chunks


def _sent_file_id(result: Any) -> str:
    """The file_id of the media in a Bot API message result —
    what the expression library caches after a first upload
    (§21). Photo results carry a size ladder; the largest is
    the canonical handle."""
    if not isinstance(result, dict):
        return ""
    for key in ("sticker", "animation", "video", "document",
                "audio", "voice", "video_note"):
        node = result.get(key)
        if isinstance(node, dict) and node.get("file_id"):
            return str(node["file_id"])
    photos = result.get("photo")
    if isinstance(photos, list) and photos \
            and isinstance(photos[-1], dict):
        return str(photos[-1].get("file_id") or "")
    return ""


def _bot_message_envelope(msg: dict[str, Any], text: str
                          ) -> dict[str, Any]:
    """The defense envelope (brief §1.3) from a raw Bot API
    message: entities + resolved text_mention ids, media
    metadata, forward origin, reply-chain depth.  @username
    mentions stay unresolved (counted via entities) — inventing
    ids for them would be fabrication."""
    entities: list[dict[str, Any]] = []
    mentions: list[str] = []
    raw_entities = msg.get("entities") or msg.get("caption_entities") \
        or []
    if isinstance(raw_entities, list):
        for ent in raw_entities:
            if not isinstance(ent, dict):
                continue
            entry: dict[str, Any] = {
                "type": str(ent.get("type") or ""),
                "offset": ent.get("offset") or 0,
                "length": ent.get("length") or 0}
            user = ent.get("user") or {}
            if isinstance(user, dict) and user.get("id"):
                entry["user_id"] = str(user["id"])
                if entry["type"] == "text_mention":
                    mentions.append(str(user["id"]))
            if ent.get("url"):
                entry["url"] = str(ent["url"])
            entities.append(entry)
    media: dict[str, Any] | None = None
    photos = msg.get("photo") or []
    if isinstance(photos, list) and photos:
        dicts = [p for p in photos if isinstance(p, dict)]
        if dicts:
            biggest = max(dicts,
                          key=lambda p: p.get("file_size") or 0)
            media = {"kind": "photo",
                     "width": biggest.get("width"),
                     "height": biggest.get("height"),
                     "bytes": biggest.get("file_size"), "count": 1,
                     # the platform handle: the hunt photo-proof
                     # flow (and any re-fetch) needs it — a
                     # metadata dict without the file id drops the
                     # photo's only retrieval key.
                     "file_id": str(biggest.get("file_id") or "")}
    for kind_key in ("video", "animation", "audio", "voice",
                     "video_note", "document"):
        value = msg.get(kind_key)
        if isinstance(value, dict) and media is None:
            media = {"kind": kind_key,
                     "width": value.get("width"),
                     "height": value.get("height"),
                     "seconds": value.get("duration"),
                     "bytes": value.get("file_size"),
                     "mime": str(value.get("mime_type") or ""),
                     "count": 1,
                     "file_id": str(value.get("file_id") or "")}
            fname = str(value.get("file_name") or "")
            if "." in fname:
                media["ext"] = fname.rsplit(".", 1)[-1]
    sticker_env: dict[str, Any] | None = None
    sticker = msg.get("sticker")
    if isinstance(sticker, dict):
        sticker_env = {
            "animated": bool(sticker.get("is_animated")
                             or sticker.get("is_video")),
            "bytes": sticker.get("file_size"),
            "key": str(sticker.get("file_unique_id") or ""),
            "pack": str(sticker.get("set_name") or "")}
        if media is None:
            media = {"kind": "sticker",
                     "width": sticker.get("width"),
                     "height": sticker.get("height"),
                     "bytes": sticker.get("file_size"), "count": 1,
                     "file_id": str(sticker.get("file_id") or "")}
    forward: dict[str, Any] | None = None
    sender_chat = msg.get("sender_chat") or {}
    if not isinstance(sender_chat, dict):
        sender_chat = {}
    origin = msg.get("forward_origin") or {}
    if isinstance(origin, dict) and origin:
        otype = str(origin.get("type") or "")
        ochat = origin.get("chat") or {}
        if not isinstance(ochat, dict):
            ochat = {}
        forward = {
            "is_forwarded": True,
            "origin_kind": {"channel": "channel", "chat": "group",
                            "user": "user",
                            "hidden_user": "user"}.get(otype, otype),
            "origin_name": str(ochat.get("title") or ""),
            "sender_chat_id": str(sender_chat.get("id")
                                  or ochat.get("id") or ""),
            "is_automatic": bool(msg.get("is_automatic_forward"))}
    elif msg.get("forward_date") or msg.get("forward_from") \
            or msg.get("forward_from_chat"):
        fchat = msg.get("forward_from_chat") or {}
        if not isinstance(fchat, dict):
            fchat = {}
        ftype = str(fchat.get("type") or "")
        forward = {
            "is_forwarded": True,
            "origin_kind": "channel" if ftype == "channel" else (
                "group" if ftype in ("group", "supergroup")
                else "user"),
            "origin_name": str(fchat.get("title") or ""),
            "sender_chat_id": str(sender_chat.get("id")
                                  or fchat.get("id") or ""),
            "is_automatic": bool(msg.get("is_automatic_forward"))}
    elif sender_chat:
        forward = {
            "is_forwarded": False, "origin_kind": "",
            "origin_name": str(sender_chat.get("title") or ""),
            "sender_chat_id": str(sender_chat.get("id") or ""),
            "is_automatic": bool(msg.get("is_automatic_forward"))}
    depth = 0
    quoted = 0
    node: Any = msg
    while isinstance(node, dict) and depth < 64:
        nxt = node.get("reply_to_message")
        if not isinstance(nxt, dict) or not nxt:
            break
        depth += 1
        quoted += len(str(nxt.get("text")
                          or nxt.get("caption") or ""))
        node = nxt
    return {"entities": entities, "mentions": mentions,
            "media": media, "forward": forward,
            "quote_depth": depth, "quoted_chars": quoted,
            "sticker": sticker_env, "raw_len": len(text),
            # A game (HTML5 game or dice roll) or a poll: the
            # locks the defense sensor reads.  Absent fields
            # stay False — never invented.
            "game": bool(msg.get("game") or msg.get("dice")),
            "poll": bool(msg.get("poll"))}


def _mtproto_envelope(message: Any, text: str) -> dict[str, Any]:
    """The defense envelope (brief §1.3) from a Telethon message:
    entity classes, media attributes, forward header, reply
    depth.  Attribute-driven and defensive — a Telethon shape
    this build doesn't know degrades to absence, never to a
    crash or an invented value."""
    entities: list[dict[str, Any]] = []
    mentions: list[str] = []
    for ent in getattr(message, "entities", None) or []:
        cls = type(ent).__name__
        etype = {
            "MessageEntityMention": "mention",
            "MessageEntityTextMention": "text_mention",
            "MessageEntityMentionName": "text_mention",
            "MessageEntityCustomEmoji": "custom_emoji",
            "MessageEntityUrl": "url",
            "MessageEntityTextUrl": "text_link",
            "MessageEntityBold": "bold",
            "MessageEntityItalic": "italic",
            "MessageEntityCode": "code",
            "MessageEntityPre": "pre",
            "MessageEntityStrike": "strikethrough",
            "MessageEntitySpoiler": "spoiler",
        }.get(cls, cls.replace("MessageEntity", "").lower())
        entry: dict[str, Any] = {
            "type": etype,
            "offset": getattr(ent, "offset", 0) or 0,
            "length": getattr(ent, "length", 0) or 0}
        uid = getattr(ent, "user_id", None)
        if uid:
            entry["user_id"] = str(uid)
            if etype == "text_mention":
                mentions.append(str(uid))
        url = getattr(ent, "url", None)
        if url:
            entry["url"] = str(url)
        entities.append(entry)
    media: dict[str, Any] | None = None
    sticker_env: dict[str, Any] | None = None
    raw_media = getattr(message, "media", None)
    media_cls = type(raw_media).__name__ if raw_media else ""
    document = getattr(raw_media, "document", None) \
        if media_cls == "MessageMediaDocument" else None
    if media_cls == "MessageMediaPhoto":
        media = {"kind": "photo", "count": 1}
    elif document is not None:
        kind = "document"
        seconds = None
        width = height = None
        animated = False
        pack = ""
        ext = ""
        for attr in getattr(document, "attributes", None) or []:
            ac = type(attr).__name__
            if ac == "DocumentAttributeVideo":
                kind = "video"
                width = getattr(attr, "w", None)
                height = getattr(attr, "h", None)
                seconds = getattr(attr, "duration", None)
            elif ac == "DocumentAttributeAnimated":
                kind = "animation"
                animated = True
            elif ac == "DocumentAttributeAudio":
                kind = "audio"
                seconds = getattr(attr, "duration", None)
            elif ac == "DocumentAttributeSticker":
                kind = "sticker"
                pack = str(getattr(
                    getattr(attr, "stickerset", None), "short_name",
                    "") or "")
            elif ac == "DocumentAttributeFilename":
                fname = str(getattr(attr, "file_name", "") or "")
                if "." in fname:
                    ext = fname.rsplit(".", 1)[-1]
        media = {"kind": kind, "width": width, "height": height,
                 "seconds": seconds,
                 "bytes": getattr(document, "size", None),
                 "mime": str(getattr(document, "mime_type", "")
                             or ""),
                 "ext": ext, "count": 1}
        if kind == "sticker":
            sticker_env = {
                "animated": animated, "bytes": media["bytes"],
                "key": str(getattr(document, "id", "") or ""),
                "pack": pack}
    elif media_cls:
        media = {"kind": media_cls.replace("MessageMedia", "")
                 .lower(), "count": 1}
    forward: dict[str, Any] | None = None
    fwd = getattr(message, "fwd_from", None)
    if fwd is not None:
        peer = getattr(fwd, "from_id", None)
        peer_cls = type(peer).__name__ if peer else ""
        origin_kind = {"PeerChannel": "channel",
                       "PeerChat": "group",
                       "PeerUser": "user"}.get(peer_cls, "")
        channel_id = getattr(peer, "channel_id", None)
        forward = {
            "is_forwarded": True, "origin_kind": origin_kind,
            "origin_name": str(getattr(fwd, "from_name", "")
                               or getattr(fwd, "post_author", "")
                               or ""),
            "sender_chat_id": str(channel_id or ""),
            "is_automatic": False}
    else:
        sender_id = getattr(message, "sender_id", None)
        if isinstance(sender_id, int) and sender_id < 0:
            # Posted into the group AS a chat (channel identity).
            forward = {"is_forwarded": False, "origin_kind": "",
                       "origin_name": "",
                       "sender_chat_id": str(sender_id),
                       "is_automatic": False}
    reply_to = getattr(message, "reply_to", None)
    depth = 1 if (reply_to is not None
                  and getattr(reply_to, "reply_to_msg_id", None)
                  or getattr(message, "reply_to_msg_id", None)) \
        else 0
    return {"entities": entities, "mentions": mentions,
            "media": media, "forward": forward,
            "quote_depth": depth, "quoted_chars": 0,
            "sticker": sticker_env, "raw_len": len(text),
            # A game (Telethon .game, or a dice roll — the
            # MessageMediaDice shape) or a poll: the locks the
            # defense sensor reads.  Absent stays False.
            "game": bool(getattr(message, "game", None)
                         or media_cls == "MessageMediaDice"),
            "poll": bool(getattr(message, "poll", None))}


class TelegramBotAdapter(ChatAdapter):
    """Devon's own Telegram bot, over the Bot API.

    This is the bot's *own identity* (``@HerBot`` talking to people), not the
    owner's account — the companion to :class:`TelegramAdapter`, which drives
    the owner's user account over MTProto. Both can run at once: the userbot
    sees everything the owner sees, the bot talks as herself.

    Long-polling ``getUpdates`` on this adapter's own thread; no webhook
    server needed, works behind NAT. Media downloads go through
    ``getFile``. Sending splits at the PlatformLimits text cap.
    """

    name = "telegram-bot"
    supported_kinds = (ChatKind.DM, ChatKind.GROUP, ChatKind.CHANNEL)
    # Class-level defaults (the _fresh_origin defensive-read rule):
    # a partially-constructed adapter answers "gated bot", never
    # AttributeError, on the send/send_media button-derivation path.
    owner_only = False
    partner_context = False

    #: Bot API text limit per message.
    MAX_TEXT = for_platform("telegram-bot").max_text

    def __init__(
        self,
        *,
        token: str,
        chat_allow: str = "",
        media_dir: str = "data/media/telegram-bot",
        media_in_groups: bool = False,
        media_max_mb: float = 20.0,
        poll_timeout: int = 30,
        session: Any = None,
        lock_path: str = "data/telegram-bot.lock",
        # Durable getUpdates offset (2026-11-11 scheduler incident):
        # the in-memory ``_offset`` + the startup stale-skip only
        # protect a loop that starts cleanly — when the stale-skip's
        # own getUpdates fails at startup, ``_offset`` stays 0 and
        # the loop re-fetches (and re-handles) recent updates: one
        # input, two replies.  The offset file survives restarts
        # next to the lock file; pass an ABSOLUTE path (the
        # production builder resolves it against the data home —
        # a relative path here inherits the same CWD trap as the
        # lock path it derives from when omitted).
        offset_path: str | None = None,
        # ── two-bot support ──────────────────────────────────────────
        # ``adapter_name`` is the adapter's identity (``"telegram-bot"``
        # for the gated bot, ``"telegram-personal"`` for the personal
        # bot). It keys ChatRef.platform, chat keys, media routing and
        # the gateway's adapter map — same class, per-adapter config
        # as data, not code.
        adapter_name: str | None = None,
        # Whether this adapter's chats may carry partner (romantic)
        # context in the brain: True on the personal bot (every chat
        # on it is the owner), False on the gated bot (groups never
        # carry it; an owner DM on the gated bot still does — see
        # brain._generate_and_persist). Stamped on every inbound
        # message's meta so the brain never has to guess the adapter.
        partner_context: bool = False,
        # Personal-bot gate: when True, ONLY the owner may use this
        # bot. Non-owners get one honest denial sent directly (no
        # brain call, no credit spend) and the message never reaches
        # the pipeline. The personal bot is NOT public.
        owner_only: bool = False,
        # Owner recognition for the owner_only gate: sender IDs
        # (``partner.owner_sender_ids``) and full chat keys
        # (``partner.owner_chats``, e.g. ``"telegram-personal:123"``).
        owner_sender_ids: Any = (),
        owner_chat_keys: Any = (),
        # Honest denial for non-owners on the personal bot.
        deny_text: str = (
            "This is a private bot — only the owner can chat here."
        ),
        # Where infected chat attachments go (quarantined by the intake
        # scan). None → <media_dir>/quarantine.
        quarantine_dir: str | None = None,
    ) -> None:
        super().__init__(media_dir=media_dir)
        self.quarantine_dir = quarantine_dir
        if not token:
            raise ValidationError("telegram bot token is required")
        self.token = token
        # Instance identity: shadows the class-level ``name`` so one
        # class serves both BotFather bots with distinct chat keys.
        self.name = (adapter_name or "telegram-bot").strip().lower() \
            or "telegram-bot"
        self.partner_context = bool(partner_context)
        self.owner_only = bool(owner_only)
        self.owner_sender_ids = {str(v).strip() for v in (owner_sender_ids or ())
                                 if str(v).strip()}
        self.owner_chat_keys = {str(v).strip() for v in (owner_chat_keys or ())
                                if str(v).strip()}
        self.deny_text = deny_text or (
            "This is a private bot — only the owner can chat here.")
        self.chat_allow = {c.strip() for c in chat_allow.split(",") if c.strip()}
        self.media_in_groups = media_in_groups
        self.media_max_mb = media_max_mb
        self.poll_timeout = poll_timeout
        self._session = session
        # An injected session is the authoritative transport
        # leg (fake in tests, custom in production): short
        # posts must ride it, never bypass it for a raw
        # keep-alive socket. Keep-alive is only for the
        # default HttpClient session built by _sess().
        self._session_injected = session is not None
        self._offset = 0
        #: Monotonic wall time of the last successful getUpdates poll.
        #: Activity signal for liveness (hang-fix 2026-12-13): a poll
        #: loop wedged in a socket read still has a live thread, so
        #: thread-alive alone calls it healthy. None until the first
        #: successful poll.
        self._last_poll_ok_at: float | None = None
        #: Last successful getMe probe (bot_down.py) and the last
        #: probe failure text. getMe is the independent reachability
        #: signal: polls can go stale for many reasons, but a getMe
        #: round-trip proves the Bot API answers for this token.
        self._last_getme_ok_at: float | None = None
        self._last_getme_error: str = ""
        # Bot ID straight from the token ("<bot_id>:<secret>") — available
        # without a getMe round-trip, so the two-bot router and the
        # userbot loop guard can identify this bot before it ever polls.
        # preflight() overwrites it with the authoritative getMe id.
        try:
            self._bot_id: int | None = int(str(token).split(":", 1)[0])
        except (TypeError, ValueError):
            self._bot_id = None
        self._bot_username = ""
        # (chat_id, message_id) already delivered — getUpdates offset
        # tracking normally prevents replays, but a restarted poll loop
        # can re-fetch recent updates; guarantee at-most-once here too.
        self._seen_inbound: set[tuple[str, str]] = set()
        # Telegram Business connections this bot manages
        # (parity bundle #12): connection id -> recorded facts.
        # The Bot API's ONLY story verb (postStory) posts on
        # behalf of a connected business account, so the adapter
        # remembers every business_connection update the poll
        # loop delivers; post_story posts through the first
        # enabled connection carrying the stories right.
        self._business_connections: dict[str, dict[str, Any]] = {}
        # Single getUpdates consumer: lockfile path (see single_consumer).
        self._lock_path = lock_path
        # Durable offset file: alongside the lock file when the
        # caller did not pass one explicitly.
        if offset_path:
            self._offset_path = str(offset_path)
        else:
            _lock_p = str(lock_path or "")
            self._offset_path = (
                _lock_p.rsplit(".", 1)[0] + ".offset.json"
                if "." in _lock_p.rsplit("/", 1)[-1] else
                _lock_p + ".offset.json")
        # Last inbound /command per chat — the origin command for
        # origin-derived buttons on a command result (Retry re-runs
        # it). Only trusted when the last inbound message in the chat
        # WAS that command (see ``_last_inbound_was_command``): a
        # scheduled push must never inherit buttons from a stale
        # command the owner typed earlier.
        self._last_command: dict[str, str] = {}
        # Whether the last inbound message in each chat was a
        # ``/command`` (True) or plain chat (False). Origin-derived
        # buttons only attach when this is True — a chat reply never
        # inherits Retry for an old command.
        self._last_inbound_was_command: dict[str, bool] = {}
        # Screen-stack navigation: chat_id → (tapped message_id,
        # callback command, recorded_at). Set by _handle_callback;
        # send() consumes it once: the reply to a hub button tap
        # EDITS the tapped message into the new screen instead of
        # printing a new message. Single-use + 5-minute expiry, so a
        # stale tap can never redirect a later unrelated send.
        self._nav_edit: dict[str, tuple[str, str, float]] = {}
        # Progress-edit throttle (edit-in-place ~1/s, only on change).
        from .progress_throttle import ProgressThrottler
        self._progress = ProgressThrottler()
        # Live-edit queue (gapfix151 follow-up): the ticker used to
        # block on the synchronous network edit, so the observed
        # cadence was tick_s + edit round-trip (1s, 5s, 9s on the
        # owner's box). Edits now queue and the ticker never waits
        # on the wire; the per-message 1s throttle lives in the
        # queue, not in the one shared ProgressThrottler — displays
        # sharing this adapter no longer starve each other.
        self._live_edit = LiveEditQueue(self._send_live_edit)
        # Persistent Bot API connection for short posts (keep-alive):
        # a fresh TLS handshake per edit costs ~2.75x a reused one
        # on the same path. getUpdates never rides it — a 30s
        # long-poll must not hold the shared connection.
        self._api_conn: http.client.HTTPSConnection | None = None
        self._api_conn_lock = threading.Lock()
        # ── in-text custom-emoji weaving (F4, 2026-11-11) ──
        # The provider of her custom-emoji glyph map
        # (glyph → {"id", "format", "name"} — see
        # expression.CustomEmojiRegistry.glyph_map).  The
        # partner runtime stamps its library provider here at
        # boot; None means weaving is simply off (her text
        # goes out plain, as it always did).
        self.custom_emoji_weave_source: Any = None
        # Chat-type scopes ("dm"/"group"/"channel") where
        # Telegram has REFUSED a woven send over custom-emoji
        # eligibility this boot, with the API's own error
        # text.  A refused scope is never retried this boot:
        # the refusal is journaled once, the messages still
        # land plain — OFF after a named refusal is a state,
        # not a retry storm.
        self._weave_refused: dict[str, str] = {}

    def _note_inbound_seen(self, chat_id: str, message_id: str) -> bool:
        """Record an inbound Bot API message id; True if already seen.

        getUpdates offset tracking normally prevents replays, but a
        restarted poll loop can re-fetch recent updates. Same at-most-once
        guarantee as the userbot adapter.
        """
        key = (str(chat_id), str(message_id))
        if key in self._seen_inbound:
            return True
        self._seen_inbound.add(key)
        if len(self._seen_inbound) > 5000:
            for _ in range(2500):
                self._seen_inbound.pop()
        return False

    # ── HTTP ────────────────────────────────────────────────────────────────
    def _sess(self) -> Any:
        """The adapter's ONE session contract: the core ``HttpClient``
        surface (``post_json`` / ``get`` / ``post_multipart``).

        Every Bot API call — JSON posts AND media uploads — goes through
        that contract and nothing else. Media sends used to call a
        requests-style ``session.post(url, data=, files=)`` here; no
        production factory injects a session, so the session was always
        the core HttpClient, which has no ``.post`` — every media send
        died with ``'HttpClient' object has no attribute 'post'`` while
        text sends (``post_json``) worked. An injected ``session`` must
        implement the same HttpClient surface.
        """
        if self._session is None:
            from ...core.http import HttpClient

            self._session = HttpClient()
        return self._session

    def _api_upload(self, method: str, fields: dict[str, Any],
                    file_field: str, path: Path, *,
                    file_name: str = "") -> dict[str, Any]:
        """One Bot API multipart upload, via ``post_multipart`` only.

        ``fields`` are the form fields (chat_id, caption, …); the file
        rides as ``file_field`` with an explicit multipart filename
        (Bot API decides media type from the filename extension).
        Returns the API ``result`` object; raises ValidationError with
        Telegram's description when the API rejects the upload.
        """
        url = _BOT_API.format(token=self.token, method=method)
        files = [(file_field, path, _mime_for(str(path)),
                  file_name or path.name)]
        resp = self._sess().post_multipart(
            url, fields, files=files, timeout=120)
        result = resp.json()
        if not result.get("ok"):
            raise ValidationError(result.get("description", "send failed"))
        return result.get("result") or {}

    #: how many times _api replays a request after a 429 before giving up
    _API_429_MAX_RETRIES = 2

    def _api(self, method: str, *, flood_guard: bool = False,
             **params: Any) -> Any:
        url = _BOT_API.format(token=self.token, method=method)
        for attempt_429 in range(self._API_429_MAX_RETRIES + 1):
            data = self._api_post_json(url, params, method=method)
            if data.get("ok"):
                return data["result"]
            # Production behavior (Telegram Bot API): on 429 the response
            # carries parameters.retry_after — hold for exactly that long
            # (plus a small buffer) then replay, bounded attempts.  Racing
            # ahead would only earn more 429s.  Every other error (400/403
            # like "bot was blocked", chat-not-found, …) fails fast — a
            # retry can never fix those.
            if data.get("error_code") == 429 and flood_guard:
                # Live-edit lane: the queue/session owns backoff.
                # Sleeping here parked a sender lane (and the
                # final's caller) for up to ~2min — old-slow.
                from .live_edit import LiveEditRateLimited
                retry_after = (data.get("parameters") or {}).get(
                    "retry_after", 1)
                try:
                    retry_after = int(retry_after)
                except (TypeError, ValueError):
                    retry_after = 1
                raise LiveEditRateLimited(max(1, retry_after))
            if data.get("error_code") == 429 and attempt_429 < self._API_429_MAX_RETRIES:
                retry_after = (data.get("parameters") or {}).get("retry_after", 1)
                try:
                    wait = min(max(int(retry_after), 1), 60) + 1
                except (TypeError, ValueError):
                    wait = 2
                _log.warning("telegram bot api: %s rate-limited (429), "
                             "retrying in %ds (attempt %d/%d)",
                             method, wait, attempt_429 + 1,
                             self._API_429_MAX_RETRIES)
                time.sleep(wait)
                continue
            raise ValidationError(
                f"telegram bot api: {method} failed: {data.get('description', 'unknown')}"
            )
        # unreachable — the loop either returns or raises
        raise ValidationError(f"telegram bot api: {method} failed: rate limited")

    def _api_post_json(self, url: str, params: dict, *,
                       method: str) -> dict:
        """One Bot API POST, parsed to a dict. Short calls ride one
        persistent keep-alive connection: a fresh TLS handshake per
        edit costs ~2.75x a reused one on the same path, and that
        setup cost is part of the 1s, 5s, 9s lapse the owner sees.
        getUpdates stays on HttpClient — a 30s long-poll must never
        hold the shared connection. A keep-alive transport failure
        falls back to HttpClient (today's path): a dead connection
        degrades, never fails the call."""
        if method == "getUpdates":
            return self._api_post_httpclient(url, params, method=method)
        injected = getattr(
            self, "_session_injected",
            getattr(self, "_session", None) is not None)
        if injected:
            # Injected leg is authoritative (see __init__):
            # bypassing it would send real traffic around a
            # fake/custom transport.
            return self._api_post_httpclient(url, params, method=method)
        try:
            return self._api_post_keepalive(url, params)
        except (http.client.HTTPException, OSError, ssl.SSLError) as exc:
            _log.debug("telegram bot api: keep-alive post failed (%s); "
                       "falling back to HttpClient", exc)
            self._drop_api_conn()
            return self._api_post_httpclient(url, params, method=method)

    def _api_post_httpclient(self, url: str, params: dict, *,
                             method: str) -> dict:
        """The pre-keep-alive POST path (one fresh connection per
        call, via the core HttpClient): the fallback, and the only
        path getUpdates ever takes."""
        resp = self._sess().post_json(
            url, params, timeout=self.poll_timeout + 10)
        try:
            data = resp.json()
        except ValueError:
            raise ValidationError(
                f"telegram bot api: non-JSON reply from {method}") from None
        if not isinstance(data, dict):
            raise ValidationError(
                f"telegram bot api: non-JSON reply from {method}")
        return data

    def _api_post_keepalive(self, url: str, params: dict) -> dict:
        """POST one short Bot API call over the persistent
        connection. One retry on a stale connection (the server
        closed it while idle — the request never went out);
        anything else raises and the caller falls back to
        HttpClient. The whole request + response holds the
        connection lock: one HTTPSConnection cannot serve two
        concurrent requests without interleaving them."""
        body = json.dumps(params).encode("utf-8")
        parsed = urllib.parse.urlparse(url)
        with self._api_lock():
            for attempt in range(2):
                conn = self._api_conn_for(parsed.netloc)
                try:
                    conn.request("POST", parsed.path, body=body,
                                 headers={"Content-Type":
                                          "application/json"})
                    raw = conn.getresponse().read()
                except (http.client.RemoteDisconnected,
                        http.client.CannotSendRequest):
                    self._drop_api_conn_locked()
                    if attempt == 0:
                        continue
                    raise
                try:
                    data = json.loads(raw.decode("utf-8"))
                except ValueError:
                    raise ValidationError(
                        "telegram bot api: non-JSON reply") from None
                if not isinstance(data, dict):
                    raise ValidationError(
                        "telegram bot api: non-JSON reply")
                return data
        raise ValidationError("telegram bot api: keep-alive post failed")

    def _api_conn_for(self, host: str) -> http.client.HTTPSConnection:
        """The one persistent Bot API connection, built on first
        use. The TLS context is built the same way the core
        HttpClient builds its own (explicit CA bundle via
        ``tls_cafile``) — a bare HTTPSConnection must not fall back
        to a stale system store on the owner's Windows box.
        Caller holds ``_api_conn_lock``."""
        conn = self._api_conn
        if conn is None:
            context = ssl.create_default_context(cafile=tls_cafile())
            conn = http.client.HTTPSConnection(
                host, timeout=self.poll_timeout + 10, context=context)
            self._api_conn = conn
        return conn

    def _drop_api_conn_locked(self) -> None:
        """Close and forget the persistent connection. Caller holds
        ``_api_conn_lock``."""
        conn, self._api_conn = self._api_conn, None
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()

    # Class-level guard for lazy lock creation below: adapters
    # revived without __init__ (unpickle, __new__ rigs) must
    # still get exactly one connection lock, race-free.
    _api_lock_guard = threading.Lock()

    def _api_lock(self) -> threading.Lock:
        """The persistent-connection lock, built on first use
        when __init__ never ran (revived/__new__ adapters)."""
        lock = getattr(self, "_api_conn_lock", None)
        if lock is None:
            with type(self)._api_lock_guard:
                lock = getattr(self, "_api_conn_lock", None)
                if lock is None:
                    lock = threading.Lock()
                    self._api_conn_lock = lock
                    if not hasattr(self, "_api_conn"):
                        self._api_conn = None
        return lock

    def _drop_api_conn(self) -> None:
        """Close and forget the persistent connection."""
        with self._api_lock():
            self._drop_api_conn_locked()

    def get_chat(self, ref: Any) -> dict[str, Any] | None:
        """Bot API getChat: the bot's own read of one chat.

        @username works for public channels and groups; a
        USER answers only by numeric id AND only when the bot
        has already encountered them (a shared chat, a prior
        DM) — a stranger's id answers "chat not found", which
        is the API's own limit, not a bug in the lookup. None
        when the call fails. The normalized dict carries the
        id, the kind (private / group / supergroup /
        channel), the handle, the display name, and the bio
        for channels — the same fields the dossier renders.
        (The user-by-@username path is unprobed live: the
        survey's §2.4 reading says users need an id; the
        rung returns whatever the API answers and the dossier
        labels the source, so an unprobed shape can only
        under-deliver, never mislead.)"""
        try:
            result = self._api("getChat", chat_id=ref)
        except Exception:  # noqa: BLE001 - a failed read is None
            return None
        if not isinstance(result, dict):
            return None
        kind = str(result.get("type", "") or "")
        if kind == "private":
            first = str(result.get("first_name", "") or "")
            last = str(result.get("last_name", "") or "")
            name = " ".join(p for p in (first, last) if p)
        else:
            name = str(result.get("title", "") or "")
        return {
            "id": str(result.get("id", "") or ""),
            "type": kind,
            "username": str(result.get("username", "") or ""),
            "name": name,
            "bio": str(result.get("bio", "") or "")
                   or str(result.get("description", "") or ""),
        }

    # ── lifecycle ───────────────────────────────────────────────────────────
    def preflight(self) -> None:
        me = self._api("getMe")
        self._bot_id = me.get("id")
        self._bot_username = me.get("username", "")
        _log.info("telegram bot connected as @%s (id=%s)",
                  self._bot_username, self._bot_id)

    def run(self, handler: IncomingHandler) -> None:
        from .single_consumer import ConsumerAlreadyRunning, SingleConsumerLock

        lock = SingleConsumerLock(self._lock_path)
        if not lock.acquire():
            info = lock.holder() or {}
            raise ConsumerAlreadyRunning(
                "another getUpdates consumer is already running "
                f"(pid={info.get('pid')}); refusing to start — a second "
                "poll loop would silently steal updates / hit 409 Conflict")
        try:
            self._run_locked(handler)
        finally:
            lock.release()

    def _load_offset(self) -> int:
        """The getUpdates fetch offset from durable memory, or 0.

        The file stores the last SEEN update id; the fetch offset
        is one past it.  Never raises: a missing/corrupt offset
        file means "no memory", and the startup stale-skip still
        bounds the re-fetch — the durable file only closes the
        hole where that skip itself fails.
        """
        try:
            import json as _json

            with open(self._offset_path, encoding="utf-8") as fh:
                data = _json.load(fh)
            value = int(data.get("update_id", 0) or 0)
            return value + 1 if value > 0 else 0
        except Exception:  # noqa: BLE001 - no memory is a valid state
            return 0

    def _persist_offset(self, update_id: int) -> None:
        """Record that updates through ``update_id`` were seen.

        Best-effort and atomic-ish (write-then-replace): a crash
        mid-write must never leave a half-written offset behind.
        Never raises.
        """
        import json as _json
        import os as _os

        value = int(update_id)
        if value <= 0:
            return
        path = str(self._offset_path or "")
        if not path:
            return
        parent = path.rsplit("/", 1)[0] or "."
        with contextlib.suppress(OSError):
            _os.makedirs(parent, exist_ok=True)
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(_json.dumps({"update_id": value}))
            _os.replace(tmp, path)
        except Exception:  # noqa: BLE001 - the offset is a guard, not the delivery
            with contextlib.suppress(OSError):
                _os.unlink(tmp)

    def _run_locked(self, handler: IncomingHandler) -> None:
        try:
            self.preflight()
        except Exception as exc:  # noqa: BLE001 - fail fast, gateway logs the skip
            raise ValueError(f"telegram-bot unavailable: {exc}") from exc
        # Durable offset first: a restart must never re-handle an
        # update a previous loop already answered, even when the
        # stale-skip below fails outright.  _load_offset never
        # raises, so this cannot kill startup.
        self._offset = max(int(self._offset or 0), self._load_offset())
        # Drop whatever piled up while we were away; only fresh mail.
        try:
            pending = self._api("getUpdates", offset=-1, timeout=1)
            if pending:
                # Int-only ids: a malformed pending update (missing /
                # non-numeric update_id) used to raise here and kill
                # startup. Ignore those entries; valid ids still advance.
                ids = [
                    u["update_id"]
                    for u in pending
                    if isinstance(u, dict)
                    and isinstance(u.get("update_id"), int)
                    and not isinstance(u.get("update_id"), bool)
                ]
                if ids:
                    self._offset = max(ids) + 1
                _log.info("telegram-bot: skipped %d stale updates", len(pending))
        except Exception as exc:  # noqa: BLE001 - non-fatal, polling continues
            _log.debug("telegram-bot: stale-skip failed: %s", exc)
        if self._offset:
            self._persist_offset(self._offset - 1)
        # Menu sync (R3-49): the "/" picker is pushed from the registry
        # once per start, after preflight proved the token. Best-effort
        # and idempotent — a failed sync logs and polling continues.
        self._sync_bot_commands()
        poll_fail_delay = 5.0
        while not self._stopped.is_set():
            try:
                updates = self._api("getUpdates", offset=self._offset,
                                    timeout=self.poll_timeout,
                                    allowed_updates=["message", "edited_message",
                                                     "channel_post", "callback_query",
                                                     "inline_query",
                                                     "message_reaction",
                                                     "chat_join_request",
                                                     # Growth signals: member
                                                     # joins w/ invite link +
                                                     # the bot added/promoted.
                                                     "chat_member",
                                                     "my_chat_member",
                                                     "chat_boost",
                                                     "business_connection",
                                                     "removed_chat_boost",
                                                     "pre_checkout_query",
                                                     "shipping_query"])
            except Exception as exc:  # noqa: BLE001 - transient, back off a little
                # A persistent failure (revoked token, dead DNS) must not
                # hot-spin the poll loop every 5s — back off exponentially,
                # reset on the next success.
                _log.warning("telegram-bot poll failed (%s); retry in %.0fs",
                             exc, poll_fail_delay)
                self._stopped.wait(poll_fail_delay)
                poll_fail_delay = min(poll_fail_delay * 2.0, 300.0)
                continue
            poll_fail_delay = 5.0
            self._last_poll_ok_at = time.time()
            if not isinstance(updates, list):
                _log.warning("telegram-bot: getUpdates returned %s, not a list — skipping batch",
                             type(updates).__name__)
                continue
            for update in updates:
                # Per-update protection: one malformed update used to raise
                # out of this loop and kill the poll thread — the bot went
                # deaf with no further log. Now it is logged and skipped.
                try:
                    self._dispatch_update(update, handler)
                except Exception as exc:  # noqa: BLE001 - per-update isolation
                    _log.warning("telegram-bot: dropping malformed update %r: %s",
                                 type(update).__name__, exc)

    def _dispatch_update(self, update: Any, handler: IncomingHandler) -> None:
        """Route one polled update to its handler.

        Validates the update's shape first: external update payloads are
        untrusted, and every sub-handler assumes dicts. Malformed updates
        are logged and dropped, never raised.
        """
        try:
            if not isinstance(update, dict):
                _log.warning("telegram-bot: dropping non-dict update %r",
                             type(update).__name__)
                return
            uid = update.get("update_id")
            if isinstance(uid, int) and not isinstance(uid, bool):
                self._offset = max(self._offset, uid + 1)
                # Durable intake: an update once seen is never
                # re-handled after a restart, even if the next
                # loop's stale-skip fails outright.
                self._persist_offset(uid)
            # Business connections (parity bundle #12): adapter
            # state, never chat traffic — the poll loop records
            # them here so post_story can post through the
            # connection later; the handler never sees them.
            if "business_connection" in update:
                conn = update["business_connection"]
                if not isinstance(conn, dict):
                    _log.warning("telegram-bot: dropping non-dict "
                                 "business_connection %r",
                                 type(conn).__name__)
                    return
                self._note_business_connection(conn)
                return
            # Callback queries (inline button taps) get their own path.
            if "callback_query" in update:
                query = update["callback_query"]
                if not isinstance(query, dict):
                    _log.warning("telegram-bot: dropping non-dict callback_query %r",
                                 type(query).__name__)
                    return
                self._handle_callback(query, handler)
                return
            # Pre-checkout queries (parity bundle #18): a buyer
            # is paying one of this bot's Stars invoices and
            # Telegram waits up to 10 seconds for the bot's
            # approval — unanswered, the payment fails.  The
            # handler answers immediately; it is a payment
            # handshake, never conversation.
            # Shipping queries (wave 40, fiat invoices): Telegram
            # waits for shipping options before checkout can
            # complete — answered immediately, never conversation.
            if "shipping_query" in update:
                query = update["shipping_query"]
                if not isinstance(query, dict):
                    _log.warning("telegram-bot: dropping non-dict "
                                 "shipping_query %r",
                                 type(query).__name__)
                    return
                self._handle_shipping_query(query)
                return
            if "pre_checkout_query" in update:
                query = update["pre_checkout_query"]
                if not isinstance(query, dict):
                    _log.warning("telegram-bot: dropping non-dict "
                                 "pre_checkout_query %r",
                                 type(query).__name__)
                    return
                self._handle_pre_checkout_query(query)
                return
            # Join requests (DESIGN §28): an approval-mode invite
            # link produced a candidate — the group surface's
            # acceptance organ judges them, never the brain.
            if "chat_join_request" in update:
                request = update["chat_join_request"]
                if not isinstance(request, dict):
                    _log.warning("telegram-bot: dropping non-dict chat_join_request %r",
                                 type(request).__name__)
                    return
                self._handle_join_request(request, handler)
                return
            # Membership changes (growth): chat_member carries a
            # member join + the invite link they used (referral
            # attribution); my_chat_member is the bot itself being
            # added/promoted/removed (the add-the-bot landing).
            # Both surface as service messages; neither converses.
            if "chat_member" in update or "my_chat_member" in update:
                _my = "my_chat_member" in update
                _payload = update["my_chat_member" if _my
                                  else "chat_member"]
                if not isinstance(_payload, dict):
                    _log.warning("telegram-bot: dropping non-dict %s %r",
                                 "my_chat_member" if _my
                                 else "chat_member",
                                 type(_payload).__name__)
                    return
                converted = self._convert_chat_member(
                    _payload, my=_my)
                if converted is not None:
                    self._deliver(handler, converted)
                return
            # Inline queries (@BotName <query> in any chat).
            if "inline_query" in update:
                query = update["inline_query"]
                if not isinstance(query, dict):
                    _log.warning("telegram-bot: dropping non-dict inline_query %r",
                                 type(query).__name__)
                    return
                self._handle_inline_query(query)
                return
            # Reaction changes (§22): delivered as service events
            # for GROUP chats only — a DM reaction is a private
            # gesture, counted in stats and never surfaced to the
            # group organs.
            if "message_reaction" in update:
                reaction = update["message_reaction"]
                if not isinstance(reaction, dict):
                    _log.warning("telegram-bot: dropping non-dict message_reaction %r",
                                 type(reaction).__name__)
                    return
                converted = self._convert_reaction(reaction, update)
                if converted is not None:
                    self._deliver(handler, converted)
                return
            # Boost updates (§16 boost intel): who is boosting
            # the room, delivered as service events for the
            # group surface's ledger — never conversed with.
            if "chat_boost" in update or "removed_chat_boost" in update:
                _boost_key = ("removed_chat_boost" if
                              "removed_chat_boost" in update
                              else "chat_boost")
                boost = update[_boost_key]
                if not isinstance(boost, dict):
                    _log.warning("telegram-bot: dropping non-dict %s %r",
                                 _boost_key, type(boost).__name__)
                    return
                converted = self._convert_boost(
                    boost, removed=_boost_key == "removed_chat_boost")
                if converted is not None:
                    self._deliver(handler, converted)
                return
            message = self._convert(update)
            if message is not None:
                # At-most-once: a restarted poll loop can re-fetch
                # updates the offset already passed. Skip replays by
                # (chat_id, message_id) so the brain/feed see each
                # message exactly once.
                if message.message_id and self._note_inbound_seen(
                    message.chat.chat_id, message.message_id
                ):
                    _log.debug(
                        "telegram-bot: skipping replayed message %s in %s",
                        message.message_id, message.chat.chat_id,
                    )
                    return
                self._deliver(handler, message)
        except Exception as exc:  # noqa: BLE001 - per-update isolation
            _log.warning("telegram-bot: dropping malformed update: %s", exc)

    # ── inbound ───────────────────────────────────────────────────────────
    # ── two-bot: owner gate + partner-context stamping ──────────────
    def _is_owner_sender(self, sender_id: Any, chat_id: str) -> bool:
        """True iff this sender/chat is the owner (personal-bot gate).

        Sender-ID match covers DMs (chat_id == sender_id there) and
        groups the owner writes in; chat-key match covers owner chats
        registered as ``"<adapter>:<chat_id>"`` in
        ``partner.owner_chats``. Either is enough — both are data from
        settings, never code.
        """
        if str(sender_id or "").strip() in self.owner_sender_ids:
            return True
        # Chat-key proof only for a DM (positive chat id): a group
        # key in owner_chats must never make every member owner.
        if str(chat_id or "").lstrip("-").isdigit() \
                and not str(chat_id).startswith("-") \
                and f"{self.name}:{chat_id}" in self.owner_chat_keys:
            return True
        return False

    def _deny_non_owner(self, chat_id: str) -> None:
        """Send the honest personal-bot denial directly (no brain, no
        credit spend). Best-effort: a failed denial must never raise
        into the poll loop. Bot API getUpdates never delivers the bot's
        own messages back, so this cannot loop."""
        try:
            self._api("sendMessage", chat_id=int(chat_id),
                      text=self.deny_text)
        except Exception as exc:  # noqa: BLE001 - denial is best-effort
            _log.debug("telegram-personal: denial send failed: %s", exc)

    def _convert_boost(self, payload: dict[str, Any], *,
                       removed: bool) -> ChatMessage | None:
        """A ``chat_boost`` / ``removed_chat_boost`` update → a
        service ChatMessage (meta.service == "chat_boost" /
        "chat_boost_removed") carrying exactly what Telegram
        said: the boost id, its add/expiration dates, and its
        source — with the boosting user ONLY when the source
        names one (a claimed Premium/gift boost does; an
        unclaimed giveaway does not, and the surface counts
        those for the room, attributed to nobody)."""
        from .group_p5 import boost_source_kind

        chat = payload.get("chat") or {}
        if not isinstance(chat, dict):
            return None
        chat_id = str(chat.get("id", "") or "")
        if not chat_id:
            return None
        boost = payload.get("boost") or {}
        if not isinstance(boost, dict):
            boost = {}
        source = boost.get("source") or {}
        if not isinstance(source, dict):
            source = {}
        src_user = source.get("user") or {}
        if not isinstance(src_user, dict):
            src_user = {}
        chat_type = chat.get("type", "")
        kind = _BOT_CHAT_TYPES.get(
            chat_type if isinstance(chat_type, str) else "",
            ChatKind.DM)
        if kind == ChatKind.DM:
            return None
        meta = {
            "service": "chat_boost_removed" if removed
                       else "chat_boost",
            "boost": {
                "boost_id": str(boost.get("boost_id") or ""),
                "add_date": boost.get("add_date"),
                "expiration_date": boost.get("expiration_date"),
                "source_kind": boost_source_kind(source),
                "user_id": str(src_user.get("id") or "")}}
        return ChatMessage(
            chat=ChatRef(platform=self.name, chat_id=chat_id,
                         kind=kind,
                         title=str(chat.get("title", "") or "")),
            incoming=True, text="",
            sender=str(src_user.get("first_name") or ""),
            sender_id=str(src_user.get("id") or ""),
            sender_username=str(src_user.get("username") or ""),
            ts=_safe_ts(payload.get("date")
                        or boost.get("add_date") or time.time()),
            message_id="", meta=meta)

    def _convert_reaction(self, reaction: dict[str, Any],
                          update: dict[str, Any]) -> ChatMessage | None:
        """A ``message_reaction`` update → a service ChatMessage
        (meta.service == "reaction") for GROUP chats. DM
        reactions are counted in adapter stats only — they are
        a private gesture, not group signal."""
        chat = reaction.get("chat") or {}
        if not isinstance(chat, dict):
            return None
        chat_id = str(chat.get("id", ""))
        if not chat_id:
            return None
        chat_type = chat.get("type", "")
        kind = _BOT_CHAT_TYPES.get(
            chat_type if isinstance(chat_type, str) else "",
            ChatKind.DM)
        self.stats["reactions_seen"] = \
            int(self.stats.get("reactions_seen", 0)) + 1
        if kind == ChatKind.DM:
            return None
        user = reaction.get("user") or {}
        if not isinstance(user, dict):
            user = {}
        if user.get("is_bot"):
            return None

        def _emojis(rows: Any) -> list[str]:
            out: list[str] = []
            for row in rows or []:
                if isinstance(row, dict) and row.get("type") == "emoji" \
                        and row.get("emoji"):
                    out.append(str(row["emoji"]))
            return out

        title = chat.get("title") or chat.get("username") or ""
        return ChatMessage(
            chat=ChatRef(platform=self.name, chat_id=chat_id,
                         kind=kind, title=str(title)),
            incoming=True, text="",
            sender=str(user.get("first_name") or ""),
            sender_id=str(user.get("id") or ""),
            sender_username=str(user.get("username") or ""),
            message_id=str(reaction.get("message_id") or ""),
            meta={"update_id": update.get("update_id"),
                  "service": "reaction",
                  "reaction_new": _emojis(reaction.get("new_reaction")),
                  "reaction_old": _emojis(reaction.get("old_reaction")),
                  "reacted_message_id": str(
                      reaction.get("message_id") or "")},
        )

    def _convert(self, update: dict[str, Any]) -> ChatMessage | None:
        if not isinstance(update, dict):
            return None
        msg = update.get("message") or update.get("edited_message") \
            or update.get("channel_post")
        if not isinstance(msg, dict) or not msg:
            return None
        sender = msg.get("from") or {}
        if not isinstance(sender, dict):
            sender = {}
        if sender.get("is_bot"):
            return None  # loop guard: never answer other bots (or our echoes)
        chat = msg.get("chat") or {}
        if not isinstance(chat, dict):
            chat = {}
        chat_id = str(chat.get("id", ""))
        if not chat_id:
            return None
        # Personal bot (owner_only) FIRST, before the chat_allow filter:
        # its allowlist IS the owner, and a stranger must get the honest
        # denial — not a silent drop. Only fresh messages get a denial
        # (an edited_message re-denial would spam on every edit).
        if self.owner_only and not self._is_owner_sender(
                sender.get("id", ""), chat_id):
            _log.info("%s: denying non-owner sender %s in chat %s",
                      self.name, sender.get("id", "?"), chat_id)
            if "message" in update:
                self._deny_non_owner(chat_id)
            return None
        if self.chat_allow and chat_id not in self.chat_allow:
            _log.info("telegram-bot: ignoring chat %s — not in allowlist", chat_id)
            return None
        chat_type = chat.get("type", "")
        if not isinstance(chat_type, str):
            chat_type = ""
        kind = _BOT_CHAT_TYPES.get(chat_type, ChatKind.DM)
        text = msg.get("text") or msg.get("caption") or ""
        if not isinstance(text, str):
            text = str(text)
        # Track the origin per chat: whether the last inbound message
        # WAS a /command, and if so which one. Origin-derived buttons
        # (Retry) only attach to a reply when the last inbound message
        # was that command — a chat reply never inherits buttons from
        # an old command, and a scheduled push never inherits any.
        _is_cmd = text.strip().startswith("/")
        self._last_inbound_was_command[chat_id] = _is_cmd
        if _is_cmd:
            self._last_command[chat_id] = text.strip()
        mentioned = False
        if kind != ChatKind.DM and self._bot_username:
            entities = msg.get("entities") or msg.get("caption_entities") or []
            if not isinstance(entities, list):
                entities = []
            for ent in entities:
                # External entity entries are untrusted: non-dict,
                # non-int, or out-of-bounds offset/length used to raise
                # (TypeError / IndexError via slicing semantics) here.
                # Skip bad entries; a bad entity never drops the message.
                if not isinstance(ent, dict):
                    continue
                if ent.get("type") != "mention":
                    continue
                offset, length = ent.get("offset"), ent.get("length")
                if (not isinstance(offset, int) or isinstance(offset, bool)
                        or not isinstance(length, int) or isinstance(length, bool)):
                    continue
                if offset < 0 or length < 0 or offset + length > len(text):
                    continue
                piece = text[offset:offset + length]
                if piece.lower() == f"@{self._bot_username.lower()}":
                    mentioned = True
                    break
        media = self._inbound_media(msg, kind)
        reply_to = ""
        replied = msg.get("reply_to_message") or {}
        if not isinstance(replied, dict):
            replied = {}
        if replied.get("message_id"):
            reply_to = str(replied["message_id"])
        # /sham support: stash the replied-to audio/voice file_id so the
        # command can download it on demand. The Bot API includes the full
        # replied message object (with file ids), but there's no
        # get-by-message-id — this is the only chance to grab it.
        replied_audio_file_id = ""
        for _key in ("voice", "audio"):
            _rm = replied.get(_key) or {}
            if not isinstance(_rm, dict):
                continue
            if _rm.get("file_id"):
                replied_audio_file_id = str(_rm["file_id"])
                break
        meta = {"update_id": update.get("update_id"),
                "partner_context": self.partner_context,
                "bot_role": "personal" if self.owner_only else "gated"}
        # A paid Stars invoice lands as a message whose only
        # payload is successful_payment (parity bundle #18):
        # surface it as a payment service event carrying
        # exactly what Telegram reported — the amount, the
        # currency, the invoice payload it answers and both
        # charge ids (the durable receipt handles).  It is a
        # receipt, not conversation: text stays empty and the
        # service marker keeps it out of the chat pipeline,
        # the same shape as the boost/reaction events.
        payment = msg.get("successful_payment")
        if isinstance(payment, dict) and payment:
            meta["service"] = "successful_payment"
            meta["payment"] = {
                "currency": str(payment.get("currency") or ""),
                "total_amount": payment.get("total_amount"),
                "invoice_payload": str(
                    payment.get("invoice_payload") or ""),
                "telegram_payment_charge_id": str(
                    payment.get("telegram_payment_charge_id")
                    or ""),
                "provider_payment_charge_id": str(
                    payment.get("provider_payment_charge_id")
                    or "")}
        # A supplied location share (a static pin, a venue, or a
        # live location the sender started): the Bot API carries it
        # as data, and until M6 it was dropped on the floor here.
        # Surface it in meta — the position the SENDER supplied,
        # never anything this adapter went and got.  The partner
        # runtime's live-share hook reads it; nothing else changes.
        supplied_loc = msg.get("location")
        venue = msg.get("venue")
        if not isinstance(supplied_loc, dict) and isinstance(
                venue, dict):
            supplied_loc = venue.get("location")
        if isinstance(supplied_loc, dict) and supplied_loc:
            supplied_lat = supplied_lon = None
            try:
                supplied_lat = float(supplied_loc["latitude"])
                supplied_lon = float(supplied_loc["longitude"])
            except (KeyError, TypeError, ValueError):
                supplied_lat = supplied_lon = None
            if supplied_lat is not None and supplied_lon is not None:
                meta["location"] = {
                    "lat": supplied_lat, "lon": supplied_lon,
                    "live": supplied_loc.get("live_period")
                    is not None}
        # Shared contact card (Bot API msg.contact): closed
        # shape for the gateway ownership door — tier-1
        # only when user_id IS the sender; digits are
        # stripped at gateway intake either way.
        _contact = msg.get("contact")
        if isinstance(_contact, dict) and _contact.get(
                "phone_number"):
            meta["shared_contact"] = {
                "phone": str(
                    _contact.get("phone_number") or "")[:32],
                "name": str(
                    _contact.get("first_name") or "")[:120],
                "user_id": str(
                    _contact.get("user_id") or "")[:64]}
        if replied_audio_file_id:
            meta["replied_audio_file_id"] = replied_audio_file_id
        # /steal support (§21): the replied message's visual media
        # handles, for the same reason as the audio id above — a
        # reply is the ONLY chance to learn a sticker/GIF's file_id.
        for _mkey, _mkind, _mname in (
                ("sticker", "sticker", "sticker.webp"),
                ("animation", "animation", "animation.mp4"),
                ("video", "video", "video.mp4"),
                ("document", "document", "file")):
            _rm2 = replied.get(_mkey) or {}
            if isinstance(_rm2, dict) and _rm2.get("file_id"):
                _fname = _rm2.get("file_name") or _mname
                if _mkey == "sticker" and _rm2.get("is_video"):
                    _fname = "sticker.webm"
                meta["replied_media"] = {
                    "kind": _mkind,
                    "file_id": str(_rm2["file_id"]),
                    "file_unique_id": str(
                        _rm2.get("file_unique_id") or ""),
                    "name": str(_fname),
                    "set_name": str(_rm2.get("set_name") or ""),
                    "emoji": str(_rm2.get("emoji") or ""),
                }
                break
        else:
            _rphoto = replied.get("photo") or []
            if isinstance(_rphoto, list) and _rphoto \
                    and isinstance(_rphoto[-1], dict) \
                    and _rphoto[-1].get("file_id"):
                meta["replied_media"] = {
                    "kind": "image",
                    "file_id": str(_rphoto[-1]["file_id"]),
                    "file_unique_id": str(
                        _rphoto[-1].get("file_unique_id") or ""),
                    "name": "photo.jpg", "set_name": "", "emoji": "",
                }
        # Who wrote the replied-to message: reply-targeted group
        # admin commands (/mute /ban /warn …) act on the AUTHOR of
        # the message the admin replied to — the standard grammar
        # of every group-helper bot.  Without this the runtime only
        # ever saw the replied message's id, never its author.
        _replied_from = replied.get("from") or {}
        if not isinstance(_replied_from, dict):
            _replied_from = {}
        _replied_chat = replied.get("sender_chat") or {}
        if not isinstance(_replied_chat, dict):
            _replied_chat = {}
        # A channel post (or an admin posting anonymously, where
        # sender_chat is the group itself) has no member author:
        # moderation targeting must hear "posted as X", not hunt
        # for a person who isn't there (DESIGN §29).
        if _replied_chat.get("id"):
            meta["reply_to_sender_chat"] = {
                "id": str(_replied_chat.get("id") or ""),
                "title": str(_replied_chat.get("title") or "")}
            if replied.get("text"):
                meta["reply_to_text"] = redact_phones(
                    str(replied["text"]))[:200]
        elif _replied_from.get("id"):
            meta["reply_to_sender"] = {
                "id": str(_replied_from.get("id") or ""),
                "username": str(_replied_from.get("username") or ""),
                "name": str(_replied_from.get("first_name") or "")}
            if replied.get("text"):
                meta["reply_to_text"] = redact_phones(
                    str(replied["text"]))[:200]
        # Defense envelope (brief §1.3): the group surface's
        # sensors read structure, not text alone.
        meta["envelope"] = _bot_message_envelope(msg, text)
        if "edited_message" in update and "message" not in update:
            meta["edited"] = True
        # Group service events (DESIGN §1: the group surface claims
        # joins/leaves): Bot API service messages carry no text, so
        # without this they reached the runtime as empty messages
        # and the welcome/member-ledger organs never fired.
        _members = msg.get("new_chat_members")
        if isinstance(_members, list) and _members:
            meta["service"] = "join"
            meta["new_members"] = [
                {"id": str(m.get("id", "") or ""),
                 "username": str(m.get("username") or ""),
                 "name": str(m.get("first_name") or ""),
                 "first_name": str(m.get("first_name") or ""),
                 "last_name": str(m.get("last_name") or ""),
                 "is_bot": bool(m.get("is_bot"))}
                for m in _members if isinstance(m, dict)]
            # Who brought them: the service message's sender is
            # the adder (== the joiner on a self-join via link).
            # This is the referral attribution signal — it used to
            # be dropped, which is why invite earns could not pay.
            meta.update(join_attribution_meta(msg))
        _left = msg.get("left_chat_member")
        if isinstance(_left, dict) and _left:
            meta["service"] = "leave"
            meta["left_member"] = {
                "id": str(_left.get("id", "") or ""),
                "username": str(_left.get("username") or ""),
                "name": str(_left.get("first_name") or "")}
            # The actor: the leaver themselves, or the admin who
            # removed them (referral clawback cares which).
            _actor = _tg_user_shape(sender)
            if _actor["id"]:
                meta["actor"] = _actor
        # Forum topics (§16 P5): a topic's birth is a service
        # message too.  Telegram flags auto-named topics with
        # is_name_implicit — "likely needs to be changed by
        # the bot" — which is the rename duty's trigger.
        _topic = msg.get("forum_topic_created")
        if isinstance(_topic, dict) and _topic:
            meta["service"] = "forum_topic_created"
            meta["topic"] = {
                "title": str(_topic.get("name") or ""),
                "icon_color": _topic.get("icon_color"),
                "implicit": bool(_topic.get("is_name_implicit"))}
        # Communities (§16): a chat or the bot being added to /
        # removed from a Community, or a chat joined from one
        # (Bot API 10.2/10.3).  The added/joined payloads carry
        # the Community ({id, name}); removed holds NO information
        # — the organ clears only what the group currently carries.
        from .group_community import parse_community as _parse_community

        _added = msg.get("community_chat_added")
        if isinstance(_added, dict) and _added:
            _community = _parse_community(_added.get("community"))
            if _community is not None:
                meta["service"] = "community_chat_added"
                meta["community"] = _community
        _joined = msg.get("community_chat_joined")
        if isinstance(_joined, dict) and _joined:
            _community = _parse_community(_joined.get("community"))
            if _community is not None:
                meta["service"] = "community_chat_joined"
                meta["community"] = _community
        if msg.get("community_chat_removed") is not None:
            meta["service"] = "community_chat_removed"
        if msg.get("message_thread_id"):
            # Topic traffic: the thread id rides meta so the
            # rename duty can find its topic (the bot surface
            # doesn't fold threads into ChatRef).
            meta["thread_id"] = str(msg["message_thread_id"])
        who = sender.get("username") or sender.get("first_name") or str(sender.get("id", ""))
        if not isinstance(who, str):
            who = str(who)
        # Stable numeric Telegram user id — game identity keys off this
        # so username/display-name changes don't split profiles.
        who_id = str(sender.get("id", "") or "")
        who_username = str(sender.get("username") or "")
        _title = chat.get("title", "") or who
        if not isinstance(_title, str):
            _title = str(_title)
        return ChatMessage(
            chat=ChatRef(platform=self.name, chat_id=chat_id, kind=kind,
                         title=_title, peer=who),
            incoming=True,
            text=text,
            sender=who,
            sender_id=who_id,
            sender_username=who_username,
            media=media,
            reply_to=reply_to,
            mentioned=mentioned,
            ts=_safe_ts(msg.get("date", time.time())),
            message_id=str(msg.get("message_id", "")),
            meta=meta,
        )

    # ── inline buttons ──────────────────────────────────────────────────
    def _sign_callback(self, data: str) -> str:
        """HMAC-sign callback data to prevent spoofing."""
        from .tgbot_buttons import check_callback_data
        check_callback_data(data)
        sig = hmac.new(self.token.encode(), data.encode(),
                       hashlib.sha256).hexdigest()[:16]
        return f"{data}|{sig}"

    def _button_json(self, label: str, data: str, *,
                     style: str = "",
                     icon_custom_emoji_id: str = "") -> dict[str, Any]:
        """One inline-keyboard button.  A payload that is a URL
        renders as Telegram's native URL button (the closest
        equivalent of an HTML link — e.g. a group's rules page);
        anything else is a signed callback button.

        ``style`` (Bot API 9.4: primary / success / danger) colors
        the button and ``icon_custom_emoji_id`` shows a custom
        emoji before its text — on callback AND url buttons alike.
        Only the icon is eligibility-gated (owner Premium /
        Fragment usernames); the style is a plain 9.4 field, no
        gating. An unknown style or a malformed id is DROPPED
        here with a debug line, never allowed to fail the send,
        and a live refusal retries the message with a plain
        keyboard (see :meth:`send`).
        """
        data = str(data or "")
        if data.startswith(("http://", "https://")):
            button: dict[str, Any] = {"text": str(label), "url": data}
        else:
            button = {"text": str(label),
                      "callback_data": self._sign_callback(data)}
        style = str(style or "")
        if style:
            if style in BUTTON_STYLES:
                button["style"] = style
            else:
                _log.debug("telegram-bot: dropping unknown button "
                           "style %r", style)
        icon = str(icon_custom_emoji_id or "")
        if icon:
            if icon.isdigit() and len(icon) <= 19:
                button["icon_custom_emoji_id"] = icon
            else:
                _log.debug("telegram-bot: dropping malformed "
                           "icon_custom_emoji_id %r", icon)
        return button

    def _button_from_item(self, item: Any) -> dict[str, Any]:
        """One inline-keyboard button from a legacy ``(label, data)``
        pair, a gateway-normalized ``{label, data, style,
        icon_custom_emoji_id}`` dict, or a rich ``Action`` — the
        same button either way. An Action's ``emoji`` cue prefixes
        its label, exactly as ``render_card``'s tuple path does.

        The REAL color (Bot API 9.4 ``style``) is derived from the
        callback's action verb via :func:`design.button_style`
        whenever the item carries no explicit style — the builders
        below hand plain pairs and the adapter owns the color, so
        no label ever carries an emoji marker (owner correction,
        2026-12-06)."""
        from .design import button_style as _button_style

        if isinstance(item, dict):
            style = (str(item.get("style", "") or "")
                     or _button_style(str(item.get("data", ""))))
            return self._button_json(
                str(item.get("label", "")), str(item.get("data", "")),
                style=style,
                icon_custom_emoji_id=str(
                    item.get("icon_custom_emoji_id", "") or ""))
        if hasattr(item, "to_legacy"):
            label, data = item.to_legacy()
            label = str(label)
            emoji = str(getattr(item, "emoji", "") or "")
            if emoji and emoji not in label:
                label = f"{emoji} {label}"
            style = (str(getattr(item, "style", "") or "")
                     or _button_style(str(data)))
            return self._button_json(
                label, data,
                style=style,
                icon_custom_emoji_id=str(
                    getattr(item, "icon_custom_emoji_id", "") or ""))
        label, data = item
        return self._button_json(str(label), str(data),
                                 style=_button_style(str(data)))

    def _verify_callback(self, signed: str) -> str | None:
        """Verify signature, return the original data or None."""
        if not isinstance(signed, str):
            # Non-string callback data (external input) used to raise
            # AttributeError on ``"|" not in signed`` — reject it.
            return None
        if "|" not in signed:
            return None
        data, sig = signed.rsplit("|", 1)
        expected = hmac.new(self.token.encode(), data.encode(),
                            hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected):
            return None
        return data

    def _handle_callback(self, query: dict[str, Any],
                         handler: IncomingHandler) -> None:
        """Process an inline button tap as a synthetic command message."""
        if not isinstance(query, dict):
            _log.warning("telegram-bot: dropping non-dict callback_query %r",
                         type(query).__name__)
            return
        query_id = query.get("id", "")
        if not isinstance(query_id, str):
            query_id = str(query_id)
        sender = query.get("from") or {}
        if not isinstance(sender, dict):
            sender = {}
        if sender.get("is_bot"):
            self._answer_callback(query_id)
            return
        # Owner gate: only the owner can trigger button actions — EXCEPT
        # the commands a non-owner could already trigger by TYPING them.
        # A button tap must never grant more than typing the same
        # command: game + public commands flow to the normal pipeline
        # gates (game dispatch runs games; the public-bot gate redirects
        # owner-only kinds); owner-only buttons stay owner-gated here.
        # "arena" is the one deliberate exception: its button sits on
        # public game messages, so it flows to the public-bot gate's
        # friendly redirect instead of dying here as "Not authorized".
        msg = query.get("message") or {}
        if not isinstance(msg, dict):
            msg = {}
        chat = msg.get("chat") or {}
        if not isinstance(chat, dict):
            chat = {}
        chat_id = str(chat.get("id", ""))
        signed = query.get("data", "")
        data = self._verify_callback(signed)
        if data is None:
            _log.warning("telegram-bot: ignoring callback with bad signature")
            self._answer_callback(query_id, text="Invalid button")
            return
        # Personal bot: every callback must come from the owner — a
        # stranger's button tap dies here, before any pipeline spend.
        if self.owner_only and not self._is_owner_sender(
                sender.get("id", ""), chat_id):
            _log.info("%s: denying non-owner callback from %s in chat %s",
                      self.name, sender.get("id", "?"), chat_id)
            self._answer_callback(query_id, text="Not authorized")
            return
        if self.chat_allow and chat_id not in self.chat_allow:
            from .control import callback_command_kind, callback_may_run

            # Judge the payload by SCOPE, verb form included
            # (callback_may_run): public commands, catalog
            # navigation (list …), chat-bound document
            # continuations (read go/get … — Next/Contents taps)
            # and group-admin/decision payloads re-enter dispatch
            # for anyone; personal payloads only for the owner
            # (identity, any surface). Kind-only classification
            # killed reader/menu taps here (2026-12-22).
            # Exception: on the PERSONAL bot (owner_only) an
            # explicit chat_allow is the owner's own chat
            # restriction — owner identity does not override it
            # for personal payloads, exactly as a typed owner
            # command in a non-allowlisted chat is dropped by
            # _convert. The identity-any-surface pass is the
            # GATED bot's shape (owner tapping a personal button
            # in a group; dispatch + private reply handle it).
            kind = callback_command_kind(data)
            _tap_is_owner = self._is_owner_sender(
                sender.get("id", ""), chat_id)
            if kind != "arena" and not callback_may_run(
                    data,
                    is_owner=_tap_is_owner and not self.owner_only):
                _log.info("telegram-bot: ignoring callback from %s — not in allowlist",
                          chat_id)
                self._answer_callback(query_id, text="Not authorized")
                return
        self._answer_callback(query_id)
        # Deliver as a synthetic "/" command so the normal command
        # pipeline (owner gating, parsing, dispatch) handles it.
        chat_type = chat.get("type", "")
        if not isinstance(chat_type, str):
            chat_type = ""
        kind = _BOT_CHAT_TYPES.get(chat_type, ChatKind.DM)
        who = sender.get("username") or sender.get("first_name") or str(sender.get("id", ""))
        if not isinstance(who, str):
            who = str(who)
        _title = chat.get("title", "") or who
        if not isinstance(_title, str):
            _title = str(_title)
        _cb_text = data if data.startswith("/") else f"/{data}"
        # A button tap is a synthetic /command: the reply to it earns
        # origin-derived buttons for THAT command, not for whatever
        # the owner last typed.
        self._last_inbound_was_command[chat_id] = True
        self._last_command[chat_id] = _cb_text
        # Screen-stack navigation (hub): remember the tapped message
        # so send() can EDIT it into the new screen instead of
        # printing a new message. The marker is single-use (consumed
        # by the first send after this callback) and expires after
        # 5 minutes — it never redirects an unrelated later send.
        _tapped = msg.get("message_id", "")
        if _tapped != "" and _tapped is not None:
            self._nav_edit[chat_id] = (str(_tapped), _cb_text, time.monotonic())
        message = ChatMessage(
            chat=ChatRef(platform=self.name, chat_id=chat_id, kind=kind,
                         title=_title, peer=who),
            incoming=True,
            text=_cb_text,
            sender=who,
            sender_id=str(sender.get("id", "") or ""),
            sender_username=str(sender.get("username") or ""),
            media=[],
            reply_to="",
            mentioned=False,
            ts=time.time(),
            message_id=f"cb_{query_id}",
            meta={"callback_query": True,
                  # The message the tap landed on: the live-session
                  # presentation path edits THAT message in place
                  # (see live_session.edit_target).
                  "tapped_message_id": str(_tapped or ""),
                  "partner_context": self.partner_context,
                  "bot_role": "personal" if self.owner_only else "gated"},
        )
        self._deliver(handler, message)

    def _convert_chat_member(self, payload: dict[str, Any], *,
                             my: bool) -> ChatMessage | None:
        """A chat_member / my_chat_member update → a service
        ChatMessage (meta.service == "member_update" /
        "bot_member_update") via :func:`parse_chat_member_update`.
        Defensive: a malformed payload converts to None, never an
        exception into the poll loop."""
        try:
            meta = parse_chat_member_update(
                payload, my=my,
                bot_id=getattr(self, "_bot_id", None))
        except Exception as exc:  # noqa: BLE001 - never break polling
            _log.warning("telegram-bot: chat_member parse failed: %s",
                         exc)
            return None
        if meta is None:
            return None
        chat_type = meta.get("chat_type") or ""
        kind = _BOT_CHAT_TYPES.get(
            chat_type if isinstance(chat_type, str) else "",
            ChatKind.GROUP)
        actor = meta.get("actor") or {}
        meta["partner_context"] = self.partner_context
        meta["bot_role"] = "personal" if self.owner_only else "gated"
        return ChatMessage(
            chat=ChatRef(platform=self.name,
                         chat_id=str(meta["chat_id"]), kind=kind,
                         title=str(meta.get("chat_title") or ""),
                         peer=""),
            incoming=True, text="",
            sender=str(actor.get("username")
                       or actor.get("name") or ""),
            sender_id=str(actor.get("id") or ""),
            sender_username=str(actor.get("username") or ""),
            media=[], reply_to="", mentioned=False,
            ts=_safe_ts(meta.get("date") or time.time()),
            message_id="", meta=meta)

    def _handle_join_request(self, request: dict[str, Any],
                             handler: IncomingHandler) -> None:
        """Deliver one chat_join_request update to the pipeline
        as a service message: the group surface's acceptance
        organ (DESIGN §28) evaluates the candidate and the
        runtime approves / declines / queues through
        admin_join_request.  The candidate is NOT a member yet —
        nothing is recorded until an approval lands."""
        chat = request.get("chat") or {}
        if not isinstance(chat, dict):
            chat = {}
        chat_id = str(chat.get("id", "") or "")
        user = request.get("from") or {}
        if not isinstance(user, dict):
            user = {}
        user_id = str(user.get("id", "") or "")
        if not chat_id or not user_id:
            _log.warning("telegram-bot: join request without "
                         "chat/user ids — dropped")
            return
        chat_type = str(chat.get("type", "") or "")
        kind = _BOT_CHAT_TYPES.get(chat_type, ChatKind.GROUP)
        first = str(user.get("first_name") or "")
        last = str(user.get("last_name") or "")
        who = user.get("username") or first or user_id
        message = ChatMessage(
            chat=ChatRef(platform=self.name, chat_id=chat_id,
                         kind=kind,
                         title=str(chat.get("title", "") or ""),
                         peer=""),
            incoming=True,
            text="",
            sender=str(who),
            sender_id=user_id,
            sender_username=str(user.get("username") or ""),
            media=[],
            reply_to="",
            mentioned=False,
            ts=time.time(),
            message_id=f"jr_{chat_id}_{user_id}_"
                       f"{int(request.get('date') or 0)}",
            meta={"service": "join_request",
                  "partner_context": self.partner_context,
                  "bot_role": "personal" if self.owner_only
                              else "gated",
                  "requester": {
                      "id": user_id,
                      "username": str(user.get("username") or ""),
                      "name": first,
                      "first_name": first,
                      "last_name": last,
                      "is_bot": bool(user.get("is_bot"))},
                  "user_chat_id": str(
                      request.get("user_chat_id") or ""),
                  # The §16 P5 guard-bot query: when Telegram
                  # mints one, the verdict may be answered as
                  # approve / decline / QUEUE through
                  # answerChatJoinRequestQuery (within 10s).
                  # Absent on ordinary requests — the classic
                  # approve/decline calls then carry the day.
                  "join_query_id": str(
                      request.get("query_id") or "")},
        )
        # The invite link the candidate came through — a
        # per-member referral link (ref:<code>) attributes the
        # eventual join to its owner.
        _link = _invite_link_meta(request.get("invite_link"))
        if _link:
            message.meta["invite_link"] = _link
            if _link["referral_code"]:
                message.meta["referral_code"] = _link["referral_code"]
        self._deliver(handler, message)

    def _answer_callback(self, query_id: str, text: str = "") -> None:
        """Dismiss the button's loading spinner, optionally with a toast."""
        try:
            params: dict[str, Any] = {"callback_query_id": query_id}
            if text:
                params["text"] = text[:200]
            self._api("answerCallbackQuery", **params)
        except Exception as exc:  # noqa: BLE001 - non-fatal
            _log.debug("telegram-bot: answerCallbackQuery failed: %s", exc)

    # ── inline mode (@BotName <query> in any chat) ─────────────────────
    # NOTE: inline mode must be enabled for the bot via BotFather
    # (/setinline). Until then Telegram simply never sends inline_query
    # updates — everything else keeps working.
    def _handle_inline_query(self, query: dict[str, Any]) -> None:
        """Answer an inline query with tappable command articles."""
        from .tgbot_buttons import inline_results_for

        if not isinstance(query, dict):
            _log.warning("telegram-bot: dropping non-dict inline_query %r",
                         type(query).__name__)
            return
        query_id = query.get("id", "")
        if not isinstance(query_id, str):
            query_id = str(query_id)
        if not query_id:
            return
        sender = query.get("from") or {}
        if not isinstance(sender, dict):
            sender = {}
        if sender.get("is_bot"):
            return
        qtext = query.get("query", "") or ""
        if not isinstance(qtext, str):
            qtext = str(qtext)
        try:
            results = inline_results_for(qtext)
            self._api("answerInlineQuery", inline_query_id=query_id,
                      results=results, cache_time=300, is_personal=True)
            _log.info("telegram-bot: answered inline query %r from %s",
                      qtext[:40], sender.get("username") or sender.get("id"))
        except Exception as exc:  # noqa: BLE001 - non-fatal
            _log.debug("telegram-bot: answerInlineQuery failed: %s", exc)

    def _inbound_media(self, msg: dict[str, Any], kind: str) -> list[MediaRef]:
        """Download the largest attached file, when the gates allow it."""
        if not isinstance(msg, dict):
            return []
        file_id, fkind, fname, fmime = "", "", "", ""

        def _fid(entry: Any) -> str:
            # Direct ``entry["file_id"]`` indexing used to raise
            # KeyError / TypeError on malformed media entries.
            if not isinstance(entry, dict):
                return ""
            fid = entry.get("file_id")
            return fid if isinstance(fid, str) and fid else ""

        def _size(entry: Any) -> float:
            if not isinstance(entry, dict):
                return 0
            size = entry.get("file_size", 0)
            return size if isinstance(size, (int, float)) and not isinstance(size, bool) else 0

        photo = msg.get("photo")
        if isinstance(photo, list) and photo:
            candidates = [p for p in photo if _fid(p)]
            if candidates:
                biggest = max(candidates, key=_size)
                file_id, fkind, fname = _fid(biggest), "image", "photo.jpg"
        elif _fid(msg.get("document")):
            d = msg["document"]
            file_id, fkind = _fid(d), "document"
            _fn = d.get("file_name", "file")
            fname = _fn if isinstance(_fn, str) and _fn else "file"
            # Bot API: audio sent as a file arrives as "document" with
            # mime_type audio/* — previously kind="document", mime=""
            # matched NO STT check, so the note fell through entirely.
            _mt = d.get("mime_type", "")
            fmime = _mt if isinstance(_mt, str) else ""
            if fmime.lower().startswith("audio"):
                fkind = "audio"
        elif _fid(msg.get("video")):
            file_id, fkind, fname = _fid(msg.get("video")), "video", "video.mp4"
        elif _fid(msg.get("voice")):
            # Telegram ``voice`` = a spoken voice note, NEVER a song clip.
            # It keeps its own kind + is_voice flag so downstream routing
            # sends it to STT and never lets the brain mistake it for a
            # music clip to identify. (Previously it collapsed to
            # kind="audio", indistinguishable from a music file — the
            # brain saw a bare "audio: voice.ogg" and hallucinated a
            # Shazam-style "what's the clip? upload the audio file" reply.)
            file_id, fkind, fname = _fid(msg.get("voice")), "voice", "voice.ogg"
            fmime = "audio/ogg"
        elif _fid(msg.get("audio")):
            # Telegram ``audio`` = a music/audio file (title/artist).
            # Possible music — but music ID only ever runs on an explicit
            # /sham request, never automatically.
            file_id, fkind, fname = _fid(msg.get("audio")), "audio", "audio.mp3"
            _mt = msg["audio"].get("mime_type", "")
            fmime = _mt if isinstance(_mt, str) and _mt else "audio/mpeg"
        elif _fid(msg.get("video_note")):
            file_id, fkind, fname = _fid(msg.get("video_note")), "video", "note.mp4"
        elif _fid(msg.get("sticker")):
            # Stickers + animations used to fall through every
            # branch and vanish — the expression layer (§21) needs
            # them: a sticker replied to can be /steal'd, a sticker
            # sent can be answered in kind.
            _st = msg["sticker"]
            file_id, fkind = _fid(_st), "sticker"
            fname = "sticker.webm" if _st.get("is_video") else "sticker.webp"
            fmime = "video/webm" if _st.get("is_video") else "image/webp"
        elif _fid(msg.get("animation")):
            file_id, fkind, fname = _fid(msg.get("animation")), "animation", "animation.mp4"
            fmime = "video/mp4"
        if not file_id:
            return []
        size = 0
        try:
            info = self._api("getFile", file_id=file_id)
            size = int(info.get("file_size", 0))
            path = info.get("file_path", "")
        except Exception as exc:  # noqa: BLE001 - media is best-effort
            _log.debug("telegram-bot getFile failed: %s", exc)
            # Placeholder, NOT []: the message DID carry media. Returning
            # [] would make downstream think there was no attachment at
            # all, and the brain would see an empty message. With the
            # placeholder (empty path) the STT path reports "no audio
            # file" honestly instead of hallucinating about a clip.
            return [MediaRef(path="", kind=fkind, name=fname, mime=fmime,
                             is_voice=(fkind == "voice"), file_id=file_id)]
        if not media_download_allowed(kind, size, self.media_in_groups, media_max_mb_live(self.media_max_mb)):
            return []
        if not path:
            return [MediaRef(path="", kind=fkind, name=fname, mime=fmime,
                             is_voice=(fkind == "voice"), file_id=file_id)]
        # fname is sender-controlled (Telegram document file_name): it
        # can contain "../", ":", or other Windows-illegal characters.
        # Sanitise before it becomes a path — the MediaRef keeps the
        # original name for display.
        orig_fname = fname
        fname = safe_filename(fname, fallback="file")
        dest = Path(self.media_dir) / f"{file_id[:16]}_{fname}"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = _BOT_FILE_API.format(token=self.token, path=path)
            resp = self._sess().get(url, timeout=60)
            resp.raise_for_status()
            dest.write_bytes(resp.body)
        except Exception as exc:  # noqa: BLE001
            _log.debug("telegram-bot media download failed: %s", exc)
            return [MediaRef(path="", kind=fkind, name=orig_fname, mime=fmime,
                             is_voice=(fkind == "voice"), file_id=file_id)]
        return [MediaRef(path=str(dest), kind=fkind, name=orig_fname,
                         mime=fmime, is_voice=(fkind == "voice"),
                         file_id=file_id)]

    def download_file(self, file_id: str, fname: str = "audio.ogg") -> str:
        """Download a Telegram file_id to the media dir. Returns the local
        path, or "" on failure. Never raises. Used by /sham for
        replied-to audio the adapter didn't download inline."""
        if not file_id:
            return ""
        try:
            info = self._api("getFile", file_id=file_id)
            path = info.get("file_path", "")
            if not path:
                return ""
            # fname is caller/sender-controlled: sanitise before it
            # becomes a path (see the download branch above).
            fname = safe_filename(fname, fallback="audio.ogg")
            dest = Path(self.media_dir) / f"{file_id[:16]}_{fname}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = _BOT_FILE_API.format(token=self.token, path=path)
            resp = self._sess().get(url, timeout=60)
            resp.raise_for_status()
            dest.write_bytes(resp.body)
            # Chat-attachment intake scan: an infected download is
            # quarantined and the caller sees "" (no file).
            return _intake_scan(self, str(dest))
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log.debug("telegram-bot download_file failed: %s", exc)
            return ""

    # ── outbound ──────────────────────────────────────────────────────────
    def send_long(self, chat: ChatRef, text: str, *, reply_to: str = "",
                  stem: str = "output") -> SendResult:
        """Send long output as ONE document, not N message chunks.

        The document holds the full text (nothing truncated); the
        caption carries the char count. The temp file is removed after
        the send attempt, success or failure.
        """
        from .progress_throttle import LongOutput
        from .base import MediaRef as _MediaRef

        router = LongOutput()
        tmp = Path(self.media_dir) / f".long-{time.time_ns()}-{router.document_name(stem)}"
        try:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes((text or "").encode("utf-8"))
            return self.send_media(chat, _MediaRef(path=str(tmp), mime="text/plain",
                                                   kind="document", name=tmp.name),
                                   caption=router.caption(text))
        finally:
            try:
                tmp.unlink()
            except OSError as exc:
                record_failure("telegram.send_long", exc)

    def edit_progress(self, chat: ChatRef, message_id: str, new_text: str) -> dict[str, Any] | None:
        """Queue a live progress edit; never blocks on the network.

        The ticker used to block here on the synchronous edit, so
        the observed cadence was tick_s + the edit round-trip
        (1s, 5s, 9s on the owner's box). The queue takes the latest
        text per message and sends at most one edit per second per
        message — the per-message throttle that used to live in the
        one shared ProgressThrottler is now per message, so
        concurrent displays no longer starve each other. Returns
        the queued-accept dict, or None when the queue is stopped
        and the synchronous fallback also failed. Never raises.
        """
        try:
            if self._live_edit.submit(str(chat.chat_id),
                                      str(message_id), new_text):
                return {"ok": True, "queued": True}
        except Exception:  # noqa: BLE001 - fall through to sync path
            _log.debug("telegram-bot: live-edit queue submit failed",
                       exc_info=True)
        # Queue unavailable (stopped): the old synchronous path,
        # gated as before.
        if not self._progress.should_edit(new_text):
            return None
        try:
            return self._api("editMessageText", chat_id=int(chat.chat_id),
                             message_id=int(message_id),
                             text=(new_text or "")[:for_platform("telegram-bot").max_text])
        except Exception as exc:  # noqa: BLE001 - progress edits are best-effort
            _log.debug("telegram-bot: edit_progress failed: %s", exc)
            return None

    def _send_live_edit(self, chat_id: str, message_id: str,
                        item) -> bool:
        """The live-edit queue's send_fn: one editMessageText.
        Returns True only when the edit landed (Telegram 400
        \"message is not modified\" counts as landed — the text IS
        showing). The queue drops a message after three consecutive
        failures, so a dead message never retries forever.

        A final render (buttons / parse_mode present) rides the
        full edit instead — weave + keyboard — so the queued
        final render is byte-identical to the synchronous one it
        replaces. A tick (text only) rides the raw call, as
        before.

        The tick posts through :meth:`_api_post_json` directly —
        the same keep-alive transport :meth:`_api` uses, but
        WITHOUT its retry-sleep: a 429 must return to the queue
        at once as :class:`LiveEditRateLimited` (the queue backs
        the message off until the surface's retry_after), never
        sleep the single sender thread for up to a minute while
        every other display starves. A 429 here is a slow-down
        signal, not a failure, so it is never counted toward the
        drop-after-N rule."""
        if getattr(item, "final", False) or item.parse_mode \
                or getattr(item, "origin_command", ""):
            chat = item.context
            if chat is not None:
                from .live_edit import LiveEditRateLimited
                try:
                    return self.edit_message(
                        chat, message_id, item.text,
                        buttons=item.buttons,
                        parse_mode=item.parse_mode,
                        origin_command=item.origin_command,
                        flood_guard=True) is not None
                except LiveEditRateLimited:
                    raise  # queue backs off; never sleep in-lane
                except Exception as exc:  # noqa: BLE001 - the queue must not die
                    _log.debug("telegram-bot: live-edit send failed: %s",
                               exc)
                    return False
        # Tick: raw edit. Authored buttons ride as reply_markup on
        # the SAME raw call (wave 55) — a countdown tick used to
        # either strip the keyboard (buttons dropped by caller) or
        # pay full derivation/weave per second via edit_message.
        tick_params: dict[str, Any] = {
            "chat_id": int(chat_id), "message_id": int(message_id),
            "text": item.text}
        if item.buttons:
            tick_params["reply_markup"] = {"inline_keyboard": [
                [self._button_from_item(b) for b in row]
                for row in item.buttons if row]}
        try:
            from .live_edit import LiveEditRateLimited

            data = self._api_post_json(
                _BOT_API.format(token=self.token,
                                method="editMessageText"),
                tick_params,
                method="editMessageText")
        except ValidationError as exc:
            _log.debug("telegram-bot: live-edit send failed: %s", exc)
            return False
        except Exception:  # noqa: BLE001 - the queue must not die
            _log.debug("telegram-bot: live-edit send failed",
                       exc_info=True)
            return False
        if not isinstance(data, dict):
            return False
        if data.get("ok"):
            return True
        if data.get("error_code") == 429:
            retry_after = (data.get("parameters") or {}).get(
                "retry_after", 1)
            try:
                retry_after = int(retry_after)
            except (TypeError, ValueError):
                retry_after = 1
            raise LiveEditRateLimited(max(1, retry_after))
        description = str(data.get("description") or "")
        if data.get("error_code") == 400 \
                and "message is not modified" in description:
            return True
        _log.debug("telegram-bot: live-edit send failed: %s",
                   description or data.get("error_code"))
        return False

    def send_message_draft(self, chat: ChatRef, text: str, *,
                           draft_id: int | None = None) -> bool:
        """Stream an ephemeral draft (Bot API sendMessageDraft).

        Docs-verified, live-unverified on this account (wave 18):
        private chats only, the draft is a temporary preview and
        the complete final MUST still be sent with sendMessage —
        LiveEditSession(draft mode) owns that contract. Returns
        False outside a DM / on refusal; a 429 raises
        LiveEditRateLimited so the session backs off instead of
        spending the flood budget. One stable draft_id per chat
        so updates animate the same draft."""
        if getattr(chat, "kind", "") != ChatKind.DM:
            return False
        try:
            chat_id = int(chat.chat_id)
        except (TypeError, ValueError):
            return False
        if draft_id is None:
            drafts = getattr(self, "_draft_ids", None)
            if drafts is None:
                drafts = self._draft_ids = {}
            draft_id = drafts.setdefault(
                chat_id, 1_000_000 + (abs(chat_id) % 1_000_000))
        try:
            data = self._api_post_json(
                _BOT_API.format(token=self.token,
                                method="sendMessageDraft"),
                {"chat_id": chat_id, "draft_id": int(draft_id),
                 "text": (text or "")[:for_platform(
                     "telegram-bot").max_text]},
                method="sendMessageDraft")
        except Exception as exc:  # noqa: BLE001
            _log.debug("telegram-bot: sendMessageDraft failed: %s", exc)
            return False
        if isinstance(data, dict) and data.get("ok"):
            return True
        if isinstance(data, dict) and data.get("error_code") == 429:
            from .live_edit import LiveEditRateLimited

            retry_after = (data.get("parameters") or {}).get(
                "retry_after", 1)
            try:
                retry_after = int(retry_after)
            except (TypeError, ValueError):
                retry_after = 1
            raise LiveEditRateLimited(max(1, retry_after))
        _log.debug("telegram-bot: sendMessageDraft refused: %s",
                   (data or {}).get("description")
                   if isinstance(data, dict) else data)
        return False

    def queue_live_edit(self, chat: ChatRef, message_id: str,
                        text: str, **kwargs: Any) -> bool:
        """The countdown's queued verb: prefer this over the
        synchronous live-session edit — the countdown thread must
        never wait on the network either. Returns True when the
        edit was accepted by the queue.

        ``buttons`` / ``parse_mode`` ride the queued item when
        given (the control funnel's final render), so the queued
        edit reproduces the synchronous one exactly; a tick
        passes neither and rides the raw call, as before."""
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

    def _fresh_origin(self, chat: ChatRef) -> str:
        """The origin command for a reply in this chat — the last
        inbound message's command, trusted only when that message
        WAS the command (the same rule send() derives by). A chat
        reply never inherits buttons from an old command, and a
        scheduled push never inherits any. Slice 43: read the
        tracking dicts defensively — with no inbound history the
        honest origin is "", not an AttributeError.
        """
        last_command = getattr(self, "_last_command", {}) or {}
        was_command = getattr(self, "_last_inbound_was_command", {}) or {}
        return (last_command.get(chat.chat_id, "")
                if was_command.get(chat.chat_id)
                else "")

    def edit_message(self, chat: ChatRef, message_id: str, text: str,
                     *, origin_command: str = "",
                     buttons: list[list[tuple[str, str]]] | None = None,
                     parse_mode: str = "",
                     flood_guard: bool = False,
                     ) -> dict[str, Any] | None:
        """Replace a message's text + inline keyboard in place.

        BotFather-style screen navigation: tapping a hub button edits
        the tapped message into the new screen (new buttons included)
        instead of printing a new message. Buttons are derived exactly
        like send() derives them (explicit buttons win; personal first
        on the personal bot, else adaptive content patterns) — an edit
        with no authored buttons used to land keyboardless because the
        caller passed an empty list, so the /status card's final render
        (a working-message edit) carried no buttons at all. Returns
        the API result, or None on ANY failure — including "message
        is not modified" — so the caller falls back to a normal send.
        Never raises.

        ``parse_mode`` renders the edit exactly like the send it
        replaces (the live-session path passes the same mode its
        send would have used, so styled text — the stamp's italics,
        bold, code — survives the edit instead of showing raw tags).
        """
        from .adaptive_buttons import adaptive_buttons_for
        from .tgbot_buttons import personal_buttons_for

        if buttons is not None:
            resolved = buttons
        else:
            # The explicit origin wins; otherwise the adapter's own
            # tracked origin for this chat (a tap's answer, a live-
            # session render whose caller did not thread one).
            origin = origin_command or self._fresh_origin(chat)
            if self.owner_only:
                from .content_buttons import content_buttons_for

                resolved = (
                    personal_buttons_for(text, origin)
                    or adaptive_buttons_for(
                        origin_command=origin, text=text)
                    or content_buttons_for(text, origin))
            else:
                from .content_buttons import content_buttons_for

                resolved = (
                    self._public_rich_buttons(text, origin, chat=chat)
                    or adaptive_buttons_for(
                        origin_command=origin, text=text)
                    or content_buttons_for(text, origin,
                                           public_only=True))
        params: dict[str, Any] = {
            "chat_id": int(chat.chat_id),
            "message_id": int(message_id),
            "text": (text or "")[:for_platform("telegram-bot").max_text],
        }
        if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
            params["parse_mode"] = parse_mode
        markup: dict[str, Any] | None = None
        plain_markup: dict[str, Any] | None = None
        if resolved:
            keyboard = []
            for row in resolved:
                krow = []
                for item in row:
                    krow.append(self._button_from_item(item))
                keyboard.append(krow)
            markup = {"inline_keyboard": keyboard}
            if _keyboard_has_rich(markup):
                plain_markup = _plain_keyboard(markup)
        # An edit weaves exactly like a send (same helper, same
        # HTML -> entities conversion) and retries past a custom
        # emoji refusal the same way — entities first, then the
        # original form, then the plain keyboard. Best-effort as
        # ever: any failure returns None and the caller sends new.
        weave_text, weave_entities, _weave_mode = (
            self._weave_chunk_entities(
                chat, str(params["text"]), parse_mode))
        attempts: list[tuple[str, str | None, str,
                             dict[str, Any] | None]] = []
        if weave_entities:
            attempts.append((weave_text, weave_entities, "", markup))
            attempts.append((str(params["text"]), None, parse_mode,
                             markup))
        else:
            attempts.append((str(params["text"]), None, parse_mode,
                             markup))
        if plain_markup is not None:
            attempts.append((str(params["text"]), None, parse_mode,
                             plain_markup))
        woven_exc: Exception | None = None
        for ai, (atext, aentities, amode,
                 amarkup) in enumerate(attempts):
            aparams = dict(params)
            if amode:
                aparams["parse_mode"] = amode
            else:
                aparams.pop("parse_mode", None)
            aparams["text"] = atext
            if aentities:
                aparams["entities"] = aentities
            if amarkup:
                aparams["reply_markup"] = amarkup
            try:
                result = self._api("editMessageText",
                                   flood_guard=flood_guard, **aparams)
                if woven_exc is not None and ai == 1:
                    # The original-form edit landed, so the
                    # entities were the refusal — record it once
                    # for the send path too.
                    self._note_weave_refusal(chat, woven_exc)
                # A landed edit clears the refusal note the
                # live-session path journals on failure (see
                # _try_session_edit): a stale reason must never
                # explain a later, unrelated refusal.
                self._last_edit_error = ""
                return result
            except Exception as exc:  # noqa: BLE001 - next variant
                from .live_edit import LiveEditRateLimited
                if isinstance(exc, LiveEditRateLimited):
                    self._last_edit_error = str(exc)
                    raise
                if aentities is not None \
                        and _is_custom_emoji_refusal(exc):
                    woven_exc = exc
                    continue
                if amarkup is not None and plain_markup is not None \
                        and amarkup is not plain_markup \
                        and _is_custom_emoji_refusal(exc):
                    continue
                if "message is not modified" in str(exc).lower():
                    # The final text IS showing: landed, not a
                    # failure — returning None here made callers
                    # send a duplicate final message.
                    self._last_edit_error = ""
                    return {"ok": True, "not_modified": True}
                _log.debug("telegram-bot: edit_message failed: %s", exc)
                # The refusal reason, kept for the caller: the
                # live-session path journals it instead of
                # silently falling back to a fresh send.
                self._last_edit_error = str(exc)
                return None
        return None

    def delete_message(self, chat: ChatRef,
                       message_id: str) -> dict[str, Any] | None:
        """Delete one of the bot's own messages (Bot API deleteMessage).

        The play card's ack goes away once the file lands, so the chat
        holds ONE card — the file message with the designed caption —
        instead of the ack edited into a copy of it. Returns
        ``{"ok": True}`` on success, None on any failure (message
        already gone, too old, no rights) — the caller falls back to
        the ack edit, never to a crash. Never raises.
        """
        try:
            self._api("deleteMessage", chat_id=int(chat.chat_id),
                      message_id=int(message_id))
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001 - best-effort delete
            _log.debug("telegram-bot: delete_message failed: %s", exc)
            return None

    def _public_rich_buttons(self, text: str,
                             fresh_origin: str, chat: Any = None) -> Any:
        """The rich personal keyboards, gated-bot edition.

        ``personal_buttons_for`` keys real keyboards off the origin
        command (a search result's deepen/save/re-run row, a book's
        list/status row, a wisdom read's page turns). The old
        derivation consulted it only ``if self.owner_only``, so on
        the gated public bot those keyboards did not exist even for
        commands every visitor may run — the keyboard FORM was
        acting as the gate. It is not the gate: a tap re-enters
        dispatch, which re-checks the caller's grant, so a button
        can never grant what its command would refuse.

        The extension is therefore keyed on the ORIGIN's public
        standing (``caller_may_run`` for a non-owner — the same
        predicate dispatch enforces): public origins (search, book,
        wisdom…) get their rich keyboard here exactly as on the
        personal bot; owner-only origins (power, toolhub, task…)
        never reach the personal set from this branch. Menu-family
        origins are excluded — the live menu session owns those
        renders on this bot, with the public catalog, and the
        personal category grid names the owner-only catalog.
        Never raises: derivation must not break a send.
        """
        try:
            origin = (fresh_origin or "").strip().lstrip("/")
            kind = origin.split(None, 1)[0].lower() if origin else ""
            if not kind or kind in ("menu", "help", "list",
                                    "commands", "start"):
                return None
            from .control import caller_may_run
            # The owner's own DM on the public bot is a private
            # audience: personal origins earn their keyboards there
            # (identity rule). A group/stranger audience stays
            # public-filtered — button labels must not advertise
            # personal controls to a room.
            _owner_dm = bool(
                chat is not None
                and str(getattr(chat, "kind", "") or "") == "dm"
                and self._is_owner_sender(
                    getattr(chat, "chat_id", ""),
                    str(getattr(chat, "chat_id", "") or "")))
            _tail = origin.split(None, 1)[1] if len(
                origin.split(None, 1)) > 1 else ""
            if not caller_may_run(kind, _owner_dm, _tail):
                return None
            from .tgbot_buttons import personal_buttons_for

            return personal_buttons_for(text, fresh_origin)
        except Exception as exc:  # noqa: BLE001 - derivation is best-effort
            record_failure(
                "telegram.TelegramBotAdapter._public_rich_buttons", exc)
            return None

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             fresh: bool = False,
             output_kind: str | None = None,
             output_meta: dict[str, Any] | None = None,
             origin_command: str | None = None) -> SendResult:
        from .adaptive_buttons import adaptive_buttons_for
        from .progress_throttle import LongOutput
        from .tgbot_buttons import personal_buttons_for

        # Long output goes out as ONE document, not 40 chunks.
        if LongOutput().route(text)[0] == "document":
            if parse_mode:
                # A .txt document renders no markup — file the plain
                # text (tags stripped), not the HTML wire form.
                from .platforms import strip_html

                text = strip_html(text)
            return self.send_long(chat, text, reply_to=reply_to)
        # ── screen-stack navigation edit (hub button taps) ──
        # The reply to a hub button tap EDITS the tapped message into
        # the new screen instead of printing a new message. The marker
        # is consumed by the FIRST send after the callback no matter
        # what follows, so it can never redirect an unrelated send;
        # the edit itself requires all of: marker unexpired, origin
        # still that callback, single-chunk plain text, hub screen.
        # Any miss — including an edit failure such as "message is
        # not modified" — falls through to the normal send below.
        # Note the proxy-run case: the flow's first send is the intro
        # text, which consumes the marker (tapped message becomes the
        # intro, or the edit fails as not-modified and the progress
        # message goes out new); the file + summary then arrive as
        # new messages, as before. Pure navigation taps (hub ↔ tool
        # ↔ result ↔ help, Back included) always edit.
        _nav = self._nav_edit.pop(chat.chat_id, None)
        if (_nav is not None and not reply_keyboard and not parse_mode
                and time.monotonic() - _nav[2] < 300):
            _tapped_id, _nav_cmd, _ = _nav
            _fresh = (self._last_command.get(chat.chat_id, "")
                      if self._last_inbound_was_command.get(chat.chat_id)
                      else "")
            if _fresh == _nav_cmd:
                from .hub import is_hub_screen

                if (len(_chunk_text(text, self.MAX_TEXT)) == 1
                        and is_hub_screen(text)):
                    _edited = self.edit_message(chat, _tapped_id, text,
                                                origin_command=_fresh,
                                                buttons=buttons)
                    if _edited is not None and not (
                            isinstance(_edited, dict)
                            and _edited.get("not_modified")):
                        return SendResult(ok=True, platform=self.name,
                                          message_id=_tapped_id)
                    # not_modified: tapped screen already shows this
                    # text, but nav flow still needs its own message
                    # (proxy intro -> progress); fall through to send.
                    # Live-session edits keep not-modified = landed.
        started = time.perf_counter()
        last_id = ""
        try:
            params_base: dict[str, Any] = {"chat_id": int(chat.chat_id)}
            if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
                params_base["parse_mode"] = parse_mode
            if chat.thread_id:
                try:
                    params_base["message_thread_id"] = int(chat.thread_id)
                except (TypeError, ValueError) as e:
                    _log.debug("dropping bad thread_id %r: %s", chat.thread_id, e)
            if reply_to:
                try:
                    params_base["reply_parameters"] = {"message_id": int(reply_to)}
                except (TypeError, ValueError) as e:
                    _log.debug("dropping bad reply_to %r: %s", reply_to, e)
            # One keyboard per message — and the message's OWN buttons
            # win: an inline keyboard attaches to the message bubble
            # (a tap works behind the scenes, nothing is sent), while
            # a reply keyboard sits at the bottom of the screen above
            # the input field (a tap sends its text as a message).
            # Buttons that belong to the message go out inline (owner
            # order, 2026-12-06); a reply keyboard only ever carries
            # the live game action menu (move texts that must be SENT
            # as messages) or the remove verb. The remove verb still
            # wins outright — a removal carrier carries no actions
            # of its own.
            keyboard = None
            keyboard_is_inline = False
            if reply_keyboard is not None and not any(
                    cell for row in reply_keyboard for cell in row):
                # The remove verb: an EMPTY reply_keyboard hides the
                # persistent bottom keyboard (ReplyKeyboardRemove).
                # The 2026-11-06 menufix retired the catalog grid,
                # and a persistent keyboard lives in the client until
                # a remove lands. Removal wins over inline buttons
                # for this message — a removal carrier carries no
                # actions of its own.
                keyboard = {"remove_keyboard": True}
            else:
                # Inline keyboard: [[(label, callback_data), ...], ...]
                # Callback data is HMAC-signed to prevent spoofing.
                # When the caller passes no explicit buttons, derive
                # adaptive ones from the output (kind + content) — see
                # adaptive_buttons. The origin command only counts
                # when the last inbound message in this chat WAS that
                # command: a chat reply never inherits Retry for an
                # old command, and a scheduled push (which passes
                # explicit buttons via the Notifier) never reaches
                # this branch at all.
                if buttons is not None:
                    resolved = buttons
                else:
                    # A passed origin_command (the funnel's own
                    # command for this reply) wins over the tracked
                    # origin, so a reply whose turn the intake never
                    # recorded still earns its keyboard.
                    fresh_origin = (origin_command
                                    if origin_command is not None
                                    else self._fresh_origin(chat))
                    if self.owner_only:
                        # Personal bot only: richer keyboards (help
                        # categories, power controls, next-actions)
                        # first, then adaptive content/origin buttons.
                        # The gated bot never takes this branch.
                        from .content_buttons import content_buttons_for

                        resolved = (
                            personal_buttons_for(text, fresh_origin)
                            or adaptive_buttons_for(
                                output_kind=output_kind,
                                payload=output_meta,
                                origin_command=fresh_origin, text=text)
                            or content_buttons_for(text, fresh_origin)
                        )
                    else:
                        # Gated bot: the producer's output kind (when
                        # the send path carries one) drives the kind
                        # keyboards — a search result gets its
                        # deepen/save/re-run actions, a game its
                        # rematch — and public commands also earn the
                        # rich personal keyboards (see
                        # _public_rich_buttons). Deriving WITHOUT the
                        # kind, as this branch used to, left every
                        # kind handler unreachable and most replies
                        # keyboardless (expression audit, 2026-11-11).
                        from .content_buttons import content_buttons_for

                        resolved = (
                            self._public_rich_buttons(text, fresh_origin, chat=chat)
                            or adaptive_buttons_for(
                                output_kind=output_kind,
                                payload=output_meta,
                                origin_command=fresh_origin, text=text)
                            or content_buttons_for(
                                text, fresh_origin, public_only=True)
                        )
                if resolved:
                    keyboard = []
                    for row in resolved:
                        krow = []
                        for item in row:
                            krow.append(self._button_from_item(item))
                        keyboard.append(krow)
                    keyboard_is_inline = True
                elif reply_keyboard:
                    # Bot API 9.4: reply-keyboard cells carry the same
                    # real ``style`` as inline buttons — derived from
                    # the cell text's action verb, never an emoji
                    # marker (owner correction, 2026-12-06).
                    from .design import button_style as _button_style

                    def _cell(t: str) -> dict[str, str]:
                        cell: dict[str, str] = {"text": t}
                        style = _button_style(t)
                        if style:
                            cell["style"] = style
                        return cell

                    keyboard = {
                        "keyboard": [[_cell(t) for t in row]
                                     for row in reply_keyboard if row],
                        "resize_keyboard": True,
                        "one_time_keyboard": False,
                        "is_persistent": True,
                    }
            # A rich inline keyboard (style/icon on some button)
            # carries its plain twin: if Telegram refuses the rich
            # fields, the chunk retries with the plain keyboard
            # instead of eating the message. A rich REPLY keyboard
            # carries the same twin (style stripped from its cells).
            plain_keyboard: dict[str, Any] | None = None
            if keyboard and keyboard_is_inline:
                markup = {"inline_keyboard": keyboard}
                if _keyboard_has_rich(markup):
                    plain_keyboard = _plain_keyboard(markup)
            elif (keyboard and isinstance(keyboard, dict)
                    and keyboard.get("keyboard")):
                stripped = _plain_reply_keyboard(keyboard)
                if stripped != keyboard:
                    plain_keyboard = stripped
            chunks = _chunk_text(text, self.MAX_TEXT)
            plain_fallback = False
            for i, chunk in enumerate(chunks):
                params = dict(params_base)
                if plain_fallback:
                    # The rest of the message goes plain AND
                    # converted: the tags are stripped, never
                    # shipped literally (the personal adapter's
                    # fallback has always converted; raw tags on
                    # screen were the 2026-11-06 help-page leak).
                    from .platforms import strip_html

                    params.pop("parse_mode", None)
                    chunk = strip_html(chunk)
                # The keyboard goes on the last chunk only — every chunk
                # carrying it would repeat the buttons N times.
                if keyboard and i == len(chunks) - 1:
                    if keyboard_is_inline:
                        params["reply_markup"] = {"inline_keyboard": keyboard}
                    else:
                        # The reply-keyboard family (a grid, or the
                        # remove verb for an empty one) IS the markup.
                        params["reply_markup"] = keyboard
                # ── in-text custom-emoji weaving (F4, extended) ──
                # Plain chunks weave as before. HTML chunks convert
                # to plain text + entities first (the Bot API takes
                # entities INSTEAD of parse_mode), so registered
                # glyphs animate in the replies that actually go
                # out — the gateway renders most replies as HTML,
                # which used to leave the weaver with nothing to
                # do. HTML with no registered glyph keeps its parse
                # path byte-identical. The send runs a ladder of
                # variants: woven entities + rich keyboard, then
                # the chunk's original form, then the plain
                # keyboard. A refusal over eligibility steps down
                # the ladder and is journaled once per scope ONLY
                # when the original form lands — that is the proof
                # the entities (not the keyboard) were refused;
                # a parse-class failure resends plain WITHOUT the
                # refusal state; anything else raises into the
                # ordinary classification below. The message
                # always lands.
                try:
                    weave_text, weave_entities, _weave_mode = (
                            chunk, None, parse_mode)
                    if not plain_fallback:
                        weave_text, weave_entities, _weave_mode = (
                            self._weave_chunk_entities(
                                chat, chunk, parse_mode))
                    variants: list[tuple[
                        str, str | None, str | None,
                        dict[str, Any] | None]] = []
                    if weave_entities:
                        variants.append((weave_text, weave_entities, "",
                                         params.get("reply_markup")))
                        variants.append((chunk, None, None,
                                         params.get("reply_markup")))
                    else:
                        variants.append((chunk, None, None,
                                         params.get("reply_markup")))
                    if plain_keyboard is not None:
                        variants.append((chunk, None, None, plain_keyboard))
                    result = None
                    woven_exc: Exception | None = None
                    last_exc: Exception | None = None
                    landed_vi = -1
                    for vi, (vtext, ventities, vmode,
                             vmarkup) in enumerate(variants):
                        vparams = dict(params)
                        if vmode == "":
                            vparams.pop("parse_mode", None)
                        if vmarkup is None:
                            vparams.pop("reply_markup", None)
                        else:
                            vparams["reply_markup"] = vmarkup
                        vkwargs: dict[str, Any] = {"text": vtext}
                        if ventities:
                            vkwargs["entities"] = ventities
                        try:
                            result = self._api("sendMessage", **vkwargs,
                                               **vparams)
                            landed_vi = vi
                            break
                        except Exception as exc:  # noqa: BLE001 - ladder
                            last_exc = exc
                            if _is_entity_parse_error(exc):
                                record_failure(
                                    "telegram.weave.entities", exc)
                                if parse_mode:
                                    # HTML chunk: the outer handler
                                    # strips and resends plain, for
                                    # this chunk and the rest of the
                                    # message.
                                    raise
                                # Plain chunk: the next variant IS the
                                # plain resend (same text, no entities).
                                continue
                            if ventities is not None \
                                    and _is_custom_emoji_refusal(exc):
                                # The woven attempt died over custom
                                # emoji. The next variant (original
                                # form, no entities) proves whether
                                # the entities or the keyboard were
                                # at fault — the refusal is only
                                # recorded when it lands there.
                                woven_exc = exc
                                continue
                            if vmarkup is not None \
                                    and plain_keyboard is not None \
                                    and vmarkup is not plain_keyboard \
                                    and _is_custom_emoji_refusal(exc):
                                # A rich keyboard died over custom
                                # emoji — the plain twin is the next
                                # variant.
                                record_failure(
                                    "telegram.button.custom_emoji", exc)
                                continue
                            raise
                    if result is None:
                        if last_exc is not None:
                            raise last_exc
                        raise RuntimeError(
                            "no send variant produced a result")
                    if woven_exc is not None and landed_vi == 1:
                        # The original-form variant landed, so the
                        # entities were the refusal: journal once and
                        # stop weaving for this scope this boot.
                        self._note_weave_refusal(chat, woven_exc)
                except Exception as exc:  # noqa: BLE001 - classified below
                    if not (parse_mode and not plain_fallback
                            and _is_entity_parse_error(exc)):
                        raise
                    # The API rejected the markup itself: retry this
                    # chunk as PLAIN text — tags stripped, not just
                    # the parse mode dropped (and keep the rest of
                    # the message plain the same way — half-formatted
                    # reads worse than plain). A formatting failure
                    # must never eat the message, and it must never
                    # print the markup either.
                    from .platforms import strip_html

                    _log.warning(
                        "telegram-bot: entity parse rejected (%s) — "
                        "retrying chunk %d/%d as plain text",
                        exc, i + 1, len(chunks))
                    plain_fallback = True
                    params.pop("parse_mode", None)
                    result = self._api("sendMessage",
                                       text=strip_html(chunk), **params)
                last_id = str(result.get("message_id", ""))
                # Only the first chunk carries the reply reference.
                params_base.pop("reply_parameters", None)
            self.stats["sent"] += 1
            try:
                from ...core.error_system import heartbeat
                heartbeat("telegram", True)
            except Exception as exc:  # noqa: BLE001 - telemetry never breaks sends
                record_failure('telegram.TelegramBotAdapter.send', exc)
            return SendResult(ok=True, platform=self.name, message_id=last_id,
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001 - ordinary failure, report as result
            self.stats["send_errors"] += 1
            try:
                from ...core.error_system import heartbeat
                heartbeat("telegram", False)
            except Exception as exc:  # noqa: BLE001 - telemetry never breaks sends
                record_failure('telegram.TelegramBotAdapter.send#2', exc)
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    @property
    def username(self) -> str:
        """The bot's own @username ("" until preflight's getMe
        lands) — custom-emoji pack names are built from it."""
        return str(self._bot_username or "")

    def _inline_markup(self, buttons) -> dict[str, Any] | None:  # type: ignore[no-untyped-def]
        """The reply_markup dict for authored button rows —
        the same construction send()/edit_message use (labels
        + HMAC-signed callback data via _button_json)."""
        if not buttons:
            return None
        keyboard = []
        for row in buttons:
            krow = [self._button_from_item(item) for item in row]
            if krow:
                keyboard.append(krow)
        return {"inline_keyboard": keyboard} if keyboard else None

    def edit_caption(self, chat: ChatRef, message_id: str,
                     caption: str, *,
                     buttons: list[list[tuple[str, str]]] | None = None,
                     parse_mode: str = "",
                     origin_command: str = "",
                     ) -> dict[str, Any] | None:
        """Replace a MEDIA message's caption + inline keyboard
        in place (editMessageCaption) — the live-session edit
        verb for a session whose live message carries a photo
        head (the menu).  Mirrors edit_message's contract:
        the API result, or None on ANY failure, so the caller
        falls back to a fresh send.  Never raises.  An edit
        with no authored buttons derives its keyboard exactly
        like edit_message does, so a media-headed render never
        lands keyboardless for want of a threaded origin."""
        params: dict[str, Any] = {
            "chat_id": int(chat.chat_id),
            "message_id": int(message_id),
            "caption": (caption or "")[:for_platform(
                "telegram-bot").max_caption],
        }
        if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
            params["parse_mode"] = parse_mode
        resolved = buttons
        if resolved is None:
            from .adaptive_buttons import adaptive_buttons_for
            from .tgbot_buttons import personal_buttons_for

            origin = origin_command or self._fresh_origin(chat)
            if self.owner_only:
                from .content_buttons import content_buttons_for

                resolved = (
                    personal_buttons_for(caption, origin)
                    or adaptive_buttons_for(
                        origin_command=origin, text=caption)
                    or content_buttons_for(caption, origin))
            else:
                from .content_buttons import content_buttons_for

                resolved = (
                    self._public_rich_buttons(caption, origin, chat=chat)
                    or adaptive_buttons_for(
                        origin_command=origin, text=caption)
                    or content_buttons_for(caption, origin,
                                           public_only=True))
        markup = self._inline_markup(resolved)
        if markup:
            params["reply_markup"] = markup
        try:
            return self._api("editMessageCaption", **params)
        except Exception as exc:  # noqa: BLE001 - edit is best-effort
            _log.debug("telegram-bot: edit_caption failed: %s", exc)
            return None

    # ── custom emoji (expression completion, 2026-11-07) ────
    def custom_emoji_pack_name(self, slug: str) -> str:
        """Her custom-emoji pack's Bot API name for one slug:
        pack names must end ``_by_<bot username>``."""
        user = self.username or "devon"
        slug = "".join(ch for ch in str(slug or "devon").lower()
                       if ch.isalnum() or ch == "_")[:24] or "devon"
        return f"devon_{slug}_by_{user}"

    def create_or_extend_custom_emoji_pack(
            self, user_id: str, slug: str, title: str,
            art_path: str, fallback: str,
            format: str = "animated") -> dict[str, Any]:
        """Create her custom-emoji pack (or add to it when it
        already exists) with one new emoji file, and return
        ``{"pack", "custom_emoji_id", "created", "format"}``
        — the id read back from getStickerSet, never assumed,
        and the format the piece was actually registered
        under, so the caller's registry records the truth.

        ``format`` is the Bot API InputSticker format and it
        decides whether the emoji MOVES: ``"animated"`` (a
        .tgs Lottie file — the default since the owner's
        2026-11-11 "still using still emoji's" correction),
        ``"video"`` (.webm) or ``"static"`` (.png/.webp).
        The art file must match the format — Telegram refuses
        a mismatch, and that refusal is the API's own error.
        Raises ValidationError (the _api contract) on any
        refusal; the caller reports it honestly and keeps
        the art."""
        fmt = str(format or "animated").strip().lower()
        if fmt not in ("static", "animated", "video"):
            raise ValueError(
                f"unknown custom-emoji format: {format!r}")
        name = self.custom_emoji_pack_name(slug)
        sticker = json.dumps([{
            "sticker": "attach://emoji_file",
            "format": fmt,
            "emoji_list": [str(fallback or "✨")],
        }], ensure_ascii=False)
        created = False
        try:
            self._api("getStickerSet", name=name)
        except Exception:  # noqa: BLE001 - absent pack: create it
            self._api_upload("createNewStickerSet", {
                "user_id": str(user_id), "name": name,
                "title": str(title or "Devon's emoji"),
                "stickers": sticker, "sticker_type": "custom_emoji",
            }, "emoji_file", Path(art_path))
            created = True
        if not created:
            one = json.dumps({
                "sticker": "attach://emoji_file",
                "format": fmt,
                "emoji_list": [str(fallback or "✨")],
            }, ensure_ascii=False)
            self._api_upload("addStickerToSet", {
                "user_id": str(user_id), "name": name,
                "sticker": one,
            }, "emoji_file", Path(art_path))
        pack = self._api("getStickerSet", name=name)
        stickers = pack.get("stickers") or []
        chosen = None
        for entry in reversed(stickers):
            if str(entry.get("emoji") or "") == str(fallback or ""):
                chosen = entry
                break
        if chosen is None and stickers:
            chosen = stickers[-1]
        return {"pack": name, "created": created, "format": fmt,
                "custom_emoji_id": str(
                    (chosen or {}).get("custom_emoji_id") or "")}

    def send_custom_emoji(self, chat: ChatRef, fallback: str,
                          custom_emoji_id: str) -> SendResult:
        """Send one of her created emoji AS an emoji: a message
        whose text is the unicode fallback, carrying a
        custom_emoji entity over it — Telegram renders her art
        in place of the fallback.  (Bots may use custom emoji
        from packs they created; a refusal comes back as the
        API's own error and the caller falls back honestly.)"""
        started = time.perf_counter()
        fallback = str(fallback or "✨")
        utf16_len = len(fallback.encode("utf-16-le")) // 2
        entities = json.dumps([{
            "type": "custom_emoji", "offset": 0,
            "length": utf16_len,
            "custom_emoji_id": str(custom_emoji_id),
        }], ensure_ascii=False)
        try:
            result = self._api("sendMessage",
                               chat_id=int(chat.chat_id),
                               text=fallback, entities=entities)
            self.stats["sent"] += 1
            return SendResult(
                ok=True, platform=self.name,
                message_id=str(result.get("message_id", "")),
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    # ── in-text custom-emoji weaving (F4, 2026-11-11) ─────
    # Her Telegram text itself animates: registered glyphs
    # ride ordinary sentences as custom_emoji entities (the
    # Monarq shape the owner pointed at), not only as lone
    # emoji messages.  Telegram's gate is sender-side: a bot
    # may send custom_emoji entities only when its owner has
    # Telegram Premium or the bot bought Fragment usernames,
    # and only in the messages the bot itself sends to
    # private/group/supergroup chats (channels are the
    # Fragment route).  Everyone can SEE them.  A refusal is
    # a first-class state here — journaled once per boot per
    # chat-type, weaving off for that scope, text still out.

    @staticmethod
    def _weave_scope(chat: ChatRef) -> str:
        """The refusal scope of one send: its chat type."""
        return str(getattr(chat, "kind", "") or "dm")

    def _weave_chunk_entities(
            self, chat: ChatRef, chunk: str, parse_mode: str = ""
            ) -> tuple[str, str | None, str]:
        """The woven form of one outgoing chunk.

        Returns ``(text, entities_json, parse_mode)``: plain chunks
        keep their text and gain ``entities``; HTML chunks convert
        to plain text + entities first (the Bot API takes entities
        INSTEAD of parse_mode) and drop the mode — the gateway
        renders most replies as HTML, so without this the weaver
        never saw the texts that actually go out. Any OTHER parse
        mode (Markdown / MarkdownV2 — the reputation card still
        sends Markdown) keeps its parse path untouched: converting
        it to entities would print its markup literally. A chunk
        with no registered glyph, no provider wired, or a refused
        scope comes back unchanged (``entities_json`` None).
        """
        if self._weave_scope(chat) in self._weave_refused:
            return chunk, None, parse_mode
        provider = self.custom_emoji_weave_source
        if provider is None:
            return chunk, None, parse_mode
        try:
            glyph_map = provider() or {}
        except Exception as exc:  # noqa: BLE001 - plain text wins
            record_failure("telegram.weave.provider", exc)
            return chunk, None, parse_mode
        if not glyph_map:
            return chunk, None, parse_mode
        from .expression import weave_custom_emoji_entities

        if parse_mode == "HTML":
            plain, html_entities = telegram_html_to_entities(chunk)
            entities, woven = weave_custom_emoji_entities(
                plain, html_entities, glyph_map)
            if not woven:
                return chunk, None, parse_mode
            return plain, json.dumps(entities, ensure_ascii=False), ""
        if parse_mode:
            return chunk, None, parse_mode
        entities, woven = weave_custom_emoji_entities(
            chunk, (), glyph_map)
        if not woven:
            return chunk, None, parse_mode
        return chunk, json.dumps(entities, ensure_ascii=False), ""

    def _note_weave_refusal(self, chat: ChatRef,
                            exc: BaseException) -> bool:
        """Classify one failed woven send: True when the API
        refused over the custom emoji themselves (the
        eligibility gate) — the scope is recorded refused
        with the API's own words, journaled ONCE per boot,
        and the caller resends the chunk plain.  Any other
        failure returns False and keeps its ordinary path."""
        text = str(exc).lower()
        if "custom_emoji" not in text and "custom emoji" not in text:
            return False
        scope = self._weave_scope(chat)
        if scope not in self._weave_refused:
            self._weave_refused[scope] = str(exc)
            record_failure("telegram.weave.refused", exc)
            _log.warning(
                "telegram-bot: custom-emoji weaving refused for "
                "%s chats (%s) — weaving off for that scope this "
                "boot; text continues plain", scope, exc)
        return True

    def custom_emoji_weaving_status(self) -> dict[str, Any]:
        """The weaving state, plainly: whether a registry
        provider is wired, and which scopes stand refused
        (with the API's own refusal text) — OFF vs BROKEN
        stays distinguishable."""
        return {"wired": self.custom_emoji_weave_source is not None,
                "refused": dict(self._weave_refused)}

    def get_custom_emoji_pack(self, name: str
                              ) -> list[dict[str, Any]]:
        """Read a sticker set and return its CUSTOM-EMOJI
        stickers as registry rows: ``{"glyph",
        "custom_emoji_id", "format"}`` — glyph from the
        sticker's own ``emoji`` (its alt face), format read
        from the sticker itself (``is_animated`` /
        ``is_video`` — the truth, never a guess).  Regular
        stickers in the set import nothing.  Raises (the
        _api contract) when the set can't be read; the
        caller reports that honestly."""
        pack = self._api("getStickerSet", name=str(name))
        rows: list[dict[str, Any]] = []
        for sticker in (pack or {}).get("stickers") or []:
            if str(sticker.get("type") or "") != "custom_emoji":
                continue
            cid = str(sticker.get("custom_emoji_id") or "")
            glyph = str(sticker.get("emoji") or "")
            if not cid or not glyph:
                continue
            fmt = "static"
            if sticker.get("is_animated"):
                fmt = "animated"
            elif sticker.get("is_video"):
                fmt = "video"
            rows.append({"glyph": glyph, "custom_emoji_id": cid,
                         "format": fmt})
        return rows

    def verify_custom_emoji_ids(self, ids: Any) -> set[str] | None:
        """Cross-check custom-emoji ids through
        ``getCustomEmojiStickers``: the set Telegram confirms,
        or None when the verify call itself failed (journaled
        — the caller then imports unverified and SAYS so)."""
        wanted = [str(i) for i in (ids or ()) if str(i)]
        if not wanted:
            return set()
        try:
            got = self._api(
                "getCustomEmojiStickers",
                custom_emoji_ids=json.dumps(wanted))
        except Exception as exc:  # noqa: BLE001 - unverified is a state
            record_failure("telegram.custom_emoji.verify", exc)
            return None
        confirmed: set[str] = set()
        for sticker in got or []:
            cid = str((sticker or {}).get("custom_emoji_id") or "")
            if cid:
                confirmed.add(cid)
        return confirmed

    # ── business connections + bot stories (parity bundle #12) ──

    def _note_business_connection(self, conn: dict[str, Any]) -> None:
        """Record one business_connection update: the facts
        post_story needs — which connection, whose account,
        whether it is enabled, and whether it carries the
        stories right (rights.can_manage_stories)."""
        cid = str(conn.get("id") or "").strip()
        if not cid:
            return
        rights = conn.get("rights")
        if not isinstance(rights, dict):
            rights = {}
        user = conn.get("user")
        if not isinstance(user, dict):
            user = {}
        self._business_connections[cid] = {
            "id": cid,
            "user_id": str(user.get("id") or ""),
            "user_name": str(user.get("first_name") or ""),
            "is_enabled": bool(conn.get("is_enabled")),
            "can_manage_stories": bool(
                rights.get("can_manage_stories")),
        }

    def business_connections(self) -> list[dict[str, Any]]:
        """The business connections this bot currently knows
        (copies — callers never mutate adapter state)."""
        return [dict(row) for row in
                self._business_connections.values()]

    #: Bot API story lifetimes, in seconds — the only values
    #: postStory accepts for active_period.
    STORY_ACTIVE_PERIODS = (21600, 43200, 86400, 172800)

    def post_story(self, media_path: str = "", caption: str = "",
                   *, file_id: str = "", media_kind: str = "",
                   active_period: int = 86400) -> dict[str, Any]:
        """Post a story through this bot (Bot API ``postStory``)
        — the platform's one bot story route: on behalf of a
        Telegram Business account connected to this bot, using
        its *can_manage_stories* right.  The Bot API has NO
        channel-story method for bots at all; channel stories
        post from the personal account (``/chanstory`` there),
        and this verb says so instead of faking one.

        Verdict dict, like the personal adapter's story family:
        every refusal answers BEFORE traffic with its reason —
        no enabled connection carrying the stories right, a
        lifetime Telegram does not offer, a gone file, or a
        media kind a story cannot be.  An API refusal carries
        Telegram's own description."""
        conn = None
        for row in self._business_connections.values():
            if row.get("is_enabled") and \
                    row.get("can_manage_stories"):
                conn = row
                break
        if conn is None:
            if self._business_connections:
                return {"ok": False, "error": (
                    "the bot's Telegram Business connection does "
                    "not carry the stories right "
                    "(can_manage_stories) or is disabled — grant "
                    "it in the business account's bot settings, "
                    "then the bot can post stories for it")}
            return {"ok": False, "error": (
                "Telegram bots post stories only on behalf of a "
                "connected Telegram Business account (Bot API "
                "postStory, with the can_manage_stories right) — "
                "no business account is connected to this bot, "
                "and the Bot API has no channel-story method for "
                "bots at all; channel stories post from your "
                "personal Telegram (/chanstory there)")}
        try:
            period = int(active_period)
        except (TypeError, ValueError):
            period = 0
        if period not in self.STORY_ACTIVE_PERIODS:
            return {"ok": False, "error": (
                "a bot story's active period must be one of "
                "21600, 43200, 86400 or 172800 seconds")}
        text = str(caption or "").strip()
        fid = str(file_id or "").strip()
        path = str(media_path or "").strip()
        if fid:
            kind = str(media_kind or "").strip().lower()
            if kind not in ("photo", "video"):
                return {"ok": False, "error": (
                    "post_story with a file_id needs media_kind "
                    "'photo' or 'video' — the kind is never "
                    "guessed from the id")}
            content: dict[str, Any] = (
                {"type": "video", "video": fid} if kind == "video"
                else {"type": "photo", "photo": fid})
            params: dict[str, Any] = {
                "business_connection_id": conn["id"],
                "content": content,
                "active_period": period}
            if text:
                params["caption"] = text
            try:
                story = self._api("postStory", **params)
            except Exception as exc:  # noqa: BLE001 - verdict dict
                return {"ok": False, "error": str(exc)[:300]}
            sid = story.get("id") if isinstance(story, dict) \
                else None
            return {"ok": True, "story_id": str(sid or "")}
        if not path:
            return {"ok": False, "error": (
                "post_story needs a photo or video file (or a "
                "file_id) — a story is a media post")}
        file_path = Path(path)
        if not file_path.exists():
            return {"ok": False,
                    "error": f"story media file not found: {path}"}
        suffix = file_path.suffix.lower()
        if suffix in (".jpg", ".jpeg", ".png", ".webp"):
            kind = "photo"
        elif suffix in (".mp4", ".mov", ".m4v"):
            kind = "video"
        else:
            return {"ok": False, "error": (
                "a story is a photo (.jpg/.png/.webp) or a video "
                "(.mp4/.mov) — this file is neither")}
        content = {"type": kind, kind: "attach://story_media"}
        fields: dict[str, Any] = {
            "business_connection_id": conn["id"],
            "content": json.dumps(content),
            "active_period": str(period)}
        if text:
            fields["caption"] = text
        try:
            story = self._api_upload("postStory", fields,
                                     "story_media", file_path)
        except Exception as exc:  # noqa: BLE001 - verdict dict
            return {"ok": False, "error": str(exc)[:300]}
        sid = story.get("id") if isinstance(story, dict) else None
        return {"ok": True, "story_id": str(sid or "")}

    def send_media(self, chat: ChatRef, media: MediaRef, *, caption: str = "",
                   parse_mode: str = "",
                   buttons: list[list[tuple[str, str]]] | None = None,
                   reply_to: str = "",
                   origin_command: str | None = None,
                   output_kind: str | None = None,
                   output_meta: dict[str, Any] | None = None,
                   ) -> SendResult:
        # A media-headed reply used to go out bare on the bot: this
        # verb took no origin/kind and never derived. Mirror
        # send(): when the caller passes no explicit buttons, derive
        # from the output (kind + content) and the origin command.
        if buttons is None:
            from .adaptive_buttons import adaptive_buttons_for
            from .tgbot_buttons import personal_buttons_for

            fresh_origin = (origin_command
                            if origin_command is not None
                            else self._fresh_origin(chat))
            if self.owner_only:
                from .content_buttons import content_buttons_for

                buttons = (
                    personal_buttons_for(caption, fresh_origin)
                    or adaptive_buttons_for(
                        output_kind=output_kind,
                        payload=output_meta,
                        origin_command=fresh_origin, text=caption)
                    or content_buttons_for(caption, fresh_origin)
                )
            else:
                from .content_buttons import content_buttons_for

                buttons = (
                    self._public_rich_buttons(caption, fresh_origin, chat=chat)
                    or adaptive_buttons_for(
                        output_kind=output_kind,
                        payload=output_meta,
                        origin_command=fresh_origin, text=caption)
                    or content_buttons_for(caption, fresh_origin,
                                           public_only=True)
                )
        started = time.perf_counter()
        path = Path(media.path)
        if getattr(media, "view_once", False):
            # View-once is a WhatsApp form (parity bundle #10):
            # the Bot API has no view-once media for ordinary
            # chats, so the honest answer is a refusal — never a
            # permanent copy wearing a view-once label.
            return SendResult(
                ok=False, platform=self.name,
                error="view-once is a WhatsApp form — Telegram bots "
                      "have no view-once media to send",
                seconds=time.perf_counter() - started)
        if media.kind == "voice" or getattr(media, "voice_note", False):
            # A voice note must arrive as a voice bubble, not a file
            # attachment: kind="voice" used to fall through the map to
            # sendDocument, so TTS replies landed as documents on both
            # bots. (Producers convert to ogg first; see voice paths.)
            method = "sendVoice"
        else:
            method = {
                "image": "sendPhoto",
                "video": "sendVideo",
                "audio": "sendVoice" if path.suffix.lower() == ".ogg" else "sendAudio",
                # Expression kinds (§21): a sticker is sendSticker and
                # a GIF is sendAnimation — both used to fall through
                # to sendDocument and arrive as dull file attachments.
                "sticker": "sendSticker",
                "animation": "sendAnimation",
                "gif": "sendAnimation",
                # A round video note (bundle #10): the Bot API's
                # dedicated verb — a plain sendVideo lands as a
                # rectangular video, never as the circle.
                "video_note": "sendVideoNote",
            }.get(media.kind, "sendDocument")
        field = {"sendPhoto": "photo", "sendVideo": "video",
                 "sendVoice": "voice", "sendAudio": "audio",
                 "sendSticker": "sticker",
                 "sendAnimation": "animation",
                 "sendVideoNote": "video_note"}.get(method, "document")
        # A ref carrying a platform file_id re-sends BY HANDLE —
        # the expression library's cache means a GIF uploads once
        # and is re-sent by id forever after (§21).
        held_id = str(getattr(media, "file_id", "") or "")
        markup = self._inline_markup(buttons)
        # helpdup: the media quotes the command it answers, so a
        # sibling surface observes the proof exactly as it does
        # for a text answer.
        _reply_to = int(reply_to) if reply_to and str(
            reply_to).isdigit() else None
        if held_id:
            try:
                data: dict[str, Any] = {"chat_id": chat.chat_id,
                                        field: held_id}
                if _reply_to is not None:
                    data["reply_to_message_id"] = _reply_to
                if caption and method not in ("sendSticker",
                                              "sendVideoNote"):
                    cap0 = for_platform("telegram-bot").max_caption
                    data["caption"] = caption if parse_mode \
                        else caption[:cap0]
                    if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
                        data["parse_mode"] = parse_mode
                if markup:
                    data["reply_markup"] = markup
                result = self._api(method, **data)
                self.stats["sent"] += 1
                if method == "sendVideoNote" and caption:
                    self._note_caption_followup(chat, caption,
                                                parse_mode)
                return SendResult(
                    ok=True, platform=self.name,
                    message_id=str(result.get("message_id", "")),
                    media_file_id=_sent_file_id(result) or held_id,
                    seconds=time.perf_counter() - started)
            except Exception as exc:  # noqa: BLE001
                self.stats["send_errors"] += 1
                return SendResult(ok=False, platform=self.name,
                                  error=str(exc),
                                  seconds=time.perf_counter() - started)
        if not path.is_file():
            return SendResult(ok=False, platform=self.name,
                              error=f"media file not found: {media.path}")
        cap = for_platform("telegram-bot").max_caption
        try:
            data = {"chat_id": chat.chat_id}
            if _reply_to is not None:
                data["reply_to_message_id"] = _reply_to
            if caption and method in ("sendSticker", "sendVideoNote"):
                # Neither form takes a caption field; a video
                # note's caption follows as text (below), a
                # sticker's is dropped by the platform's shape.
                caption_for_data = ""
            else:
                caption_for_data = caption
            if caption_for_data:
                # A caption carrying a parse mode arrives pre-fitted
                # by the gateway (F7): it is sent whole — truncating
                # HTML mid-tag would break the entity parse.  Plain
                # captions keep the historical truncation.
                data["caption"] = caption if parse_mode else caption[:cap]
            if parse_mode in ("HTML", "Markdown", "MarkdownV2") \
                    and method != "sendVideoNote":
                data["parse_mode"] = parse_mode
            if markup:
                # Multipart fields are strings — the keyboard
                # rides as its JSON form.
                data["reply_markup"] = json.dumps(markup)
            try:
                result = self._api_upload(method, data, field, path)
            except Exception as exc:  # noqa: BLE001 - classified below
                if not (parse_mode and _is_entity_parse_error(exc)):
                    raise
                # The API rejected the caption's markup itself: retry
                # as PLAIN text (tags stripped, caption cap applied),
                # mirroring send()'s fallback — a formatting failure
                # must never eat the file.
                _log.warning(
                    "telegram-bot: caption entity parse rejected (%s) "
                    "— retrying %s as plain text", exc, method)
                from .platforms import strip_html

                data.pop("parse_mode", None)
                data["caption"] = strip_html(caption)[:cap]
                result = self._api_upload(method, data, field, path)
            self.stats["sent"] += 1
            if method == "sendVideoNote" and caption:
                self._note_caption_followup(chat, caption, parse_mode)
            return SendResult(ok=True, platform=self.name,
                              message_id=str(result.get("message_id", "")),
                              media_file_id=_sent_file_id(result),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def _note_caption_followup(self, chat: ChatRef, caption: str,
                               parse_mode: str = "") -> None:
        """A video note carries no caption on Telegram (bundle
        #10): the caption follows as its own text message —
        degraded, never dropped. Best-effort by design: the note
        itself already landed, so a failed caption follow-up
        never flips the send's verdict."""
        try:
            self.send(chat, caption, parse_mode=parse_mode)
        except Exception as exc:  # noqa: BLE001 - follow-up only
            _log.debug("telegram-bot: video-note caption follow-up "
                       "failed: %s", exc)

    def react(self, chat: ChatRef, message_id: str, emoji: str,
              *, big: bool = False) -> SendResult:
        """Place a reaction via ``setMessageReaction`` (§22). The
        Bot API only allows its standard reaction set for bots —
        ``expression.reaction_allowed`` is the pre-check; an
        emoji outside it comes back as Telegram's own error.

        ``big=True`` asks for the large animated reaction
        (``is_big`` — the celebration form).  Not every chat
        context accepts it; a refusal there is journaled and
        the reaction still lands at normal size — degraded,
        never dropped, never faked."""
        started = time.perf_counter()
        reaction = json.dumps(
            [{"type": "emoji", "emoji": str(emoji)}],
            ensure_ascii=False)

        def _place(with_big: bool) -> None:
            params: dict[str, Any] = {
                "chat_id": int(chat.chat_id),
                "message_id": int(message_id),
                "reaction": reaction}
            if with_big:
                params["is_big"] = True
            self._api("setMessageReaction", **params)

        try:
            try:
                _place(big)
            except Exception as exc:  # noqa: BLE001 - big refused
                if not big:
                    raise
                record_failure("telegram.react.big", exc)
                _place(False)
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(message_id),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name,
                              error=str(exc),
                              seconds=time.perf_counter() - started)

    def edit_media(self, chat: ChatRef, message_id: str, media: MediaRef,
                   *, caption: str = "") -> SendResult:
        """In-place media swap via Bot API ``editMessageMedia``."""
        started = time.perf_counter()
        path = Path(media.path)
        if not path.is_file():
            return SendResult(ok=False, platform=self.name,
                              error=f"media file not found: {media.path}")
        try:
            media_obj = {"type": "photo",
                         "media": f"attach://{path.name}"}
            if caption:
                media_obj["caption"] = caption[:for_platform("telegram-bot").max_caption]
            data = {"chat_id": chat.chat_id,
                    "message_id": message_id,
                    "media": json.dumps(media_obj)}
            result = self._api_upload("editMessageMedia", data, path.name,
                                      path, file_name=path.name)
            self.stats["sent"] += 1
            return SendResult(ok=True, platform=self.name,
                              message_id=str(result.get("message_id", message_id)),
                              seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            self.stats["send_errors"] += 1
            return SendResult(ok=False, platform=self.name, error=str(exc),
                              seconds=time.perf_counter() - started)

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        # Fire-and-forget (owner order, 2026-11-01): ONE sendChatAction,
        # return at once. The Bot API clears the indicator after ~5s
        # server-side; a caller that wants it longer re-fires (the
        # runtime's typing tick loop does). The indicator must never
        # delay the message it precedes — the old hold-the-window loop
        # slept the reply thread for the full requested duration,
        # which is exactly the delay the owner banned.
        # ``action="recording"`` maps to the Bot API's record_voice action.
        if seconds <= 0:
            return False
        api_action = "record_voice" if action == "recording" else "typing"
        try:
            self._api("sendChatAction", chat_id=int(chat.chat_id), action=api_action)
            return True
        except Exception as exc:  # noqa: BLE001 - best-effort
            record_failure('telegram.TelegramBotAdapter.typing', exc)
            return False

    # ── group/channel administration (Bot API) ──────────────────────────
    # The bot can only act where it is an admin with the right privilege.
    # Every method returns {"ok": True, ...} or {"ok": False, "error": ...}
    # with Telegram's honest reason. Call admin_rights() first — never
    # assume the bot can act.

    def _admin(self, method: str, chat: ChatRef, **params: Any) -> dict[str, Any]:
        try:
            result = self._api(method, chat_id=int(chat.chat_id), **params)
            return {"ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - honest error, never a crash
            return {"ok": False, "error": str(exc)[:200]}

    def get_chat_community(self, chat: ChatRef) -> dict[str, Any]:
        """The Telegram Community a chat belongs to (DESIGN §16).

        Bot API ``getChat`` → ``ChatFullInfo.community`` (Bot API
        10.2): ``{"id", "name"}`` or None when the chat belongs to
        no community.  ``{"ok": False, "error": ...}`` when the call
        fails — the bot must be a member to query a non-public chat.
        The userbot surface has no equivalent: MTProto ``channelFull``
        carries no community field, so detection rides this Bot API
        verb only.
        """
        from .group_community import parse_community

        out = self._admin("getChat", chat)
        if not out.get("ok"):
            return out
        result = out.get("result") or {}
        if not isinstance(result, dict):
            return {"ok": False, "error": "unexpected getChat shape"}
        return {"ok": True,
                "community": parse_community(result.get("community"))}

    def admin_rights(self, chat: ChatRef) -> dict[str, Any]:
        """Our OWN admin rights in a group/channel. Honest capability check."""
        if self._bot_id is None:
            try:
                self._bot_id = self._api("getMe").get("id")
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)[:200]}
        out = self._admin("getChatMember", chat, user_id=self._bot_id)
        if not out["ok"]:
            return out
        member = out["result"] or {}
        return {"ok": True, "status": member.get("status", ""),
                "can_post_messages": bool(member.get("can_post_messages")),
                "can_edit_messages": bool(member.get("can_edit_messages")),
                "can_delete_messages": bool(member.get("can_delete_messages")),
                "can_restrict_members": bool(member.get("can_restrict_members")),
                "can_promote_members": bool(member.get("can_promote_members")),
                "can_pin_messages": bool(member.get("can_pin_messages")),
                "can_invite_users": bool(member.get("can_invite_users")),
                "can_manage_tags": bool(member.get("can_manage_tags"))}

    def admin_pin(self, chat: ChatRef, message_id: str,
                 silent: bool = True) -> dict[str, Any]:
        return self._admin("pinChatMessage", chat,
                           message_id=int(message_id),
                           disable_notification=bool(silent))

    def admin_unpin(self, chat: ChatRef) -> dict[str, Any]:
        return self._admin("unpinChatMessage", chat)

    def admin_unpin_all(self, chat: ChatRef) -> dict[str, Any]:
        return self._admin("unpinAllChatMessages", chat)

    def admin_ban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        return self._admin("banChatMember", chat, user_id=int(user_id))

    def admin_unban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        return self._admin("unbanChatMember", chat, user_id=int(user_id),
                           only_if_banned=True)

    def admin_restrict(self, chat: ChatRef, user_id: str, *,
                       until: int = 0, **permissions: bool) -> dict[str, Any]:
        """Restrict a member. Permissions are Bot API ChatPermissions keys
        (can_send_messages, can_send_media_messages, …); omitted keys are
        denied. ``until`` is a unix timestamp, 0 = forever."""
        perms = {"can_send_messages": False,
                 "can_send_audios": False,
                 "can_send_documents": False,
                 "can_send_photos": False,
                 "can_send_videos": False,
                 "can_send_video_notes": False,
                 "can_send_voice_notes": False,
                 "can_send_polls": False,
                 "can_send_other_messages": False,
                 "can_add_web_page_previews": False,
                 "can_change_info": False,
                 "can_invite_users": False,
                 "can_pin_messages": False,
                 "can_manage_topics": False}
        perms.update({k: bool(v) for k, v in permissions.items()
                      if k in perms})
        params: dict[str, Any] = {"user_id": int(user_id),
                                  "permissions": perms}
        if until:
            params["until_date"] = int(until)
        return self._admin("restrictChatMember", chat, **params)

    def admin_unrestrict(self, chat: ChatRef, user_id: str
                         ) -> dict[str, Any]:
        """Lift a mute: re-grant the full standard permission set."""
        full = {key: True for key in (
            "can_send_messages", "can_send_audios",
            "can_send_documents", "can_send_photos",
            "can_send_videos", "can_send_video_notes",
            "can_send_voice_notes", "can_send_polls",
            "can_send_other_messages", "can_add_web_page_previews",
            "can_invite_users", "can_pin_messages")}
        return self._admin("restrictChatMember", chat,
                           user_id=int(user_id), permissions=full)

    def admin_join_request(self, chat: ChatRef, user_id: str,
                           approve: bool) -> dict[str, Any]:
        """Decide a pending join request (DESIGN §28):
        approveChatJoinRequest admits the candidate;
        declineChatJoinRequest refuses them (they can request
        again later — a decline is not a ban)."""
        method = ("approveChatJoinRequest" if approve
                  else "declineChatJoinRequest")
        return self._admin(method, chat, user_id=int(user_id))

    # ── §16 P5 verbs (bot surface) ─────────────────────────────
    # The P5 layer's platform acts.  Every one is Bot-API-only
    # by Telegram's own design; the userbot adapter carries
    # honest unsupported results for the same names so callers
    # read one shape on both surfaces.

    def admin_set_member_tag(self, chat: ChatRef, user_id: str,
                             tag: str) -> dict[str, Any]:
        """setChatMemberTag: the member's tag (0–16 chars, no
        emoji; "" clears).  Telegram gates it on the bot's own
        can_manage_tags admin right — without that right the
        API refuses and the refusal is the result."""
        return self._admin("setChatMemberTag", chat,
                           user_id=int(user_id),
                           tag=str(tag or ""))

    def admin_ban_sender_chat(self, chat: ChatRef,
                              sender_chat_id: str) -> dict[str, Any]:
        """banChatSenderChat: ban a CHANNEL identity from the
        room.  While banned, the channel's owner cannot post
        in this chat as ANY of their channels."""
        return self._admin("banChatSenderChat", chat,
                           sender_chat_id=int(sender_chat_id))

    def admin_unban_sender_chat(self, chat: ChatRef,
                                sender_chat_id: str
                                ) -> dict[str, Any]:
        """unbanChatSenderChat: lift a sender-chat ban."""
        return self._admin("unbanChatSenderChat", chat,
                           sender_chat_id=int(sender_chat_id))

    def admin_reaction_wipe(self, chat: ChatRef, user_id: str
                            ) -> dict[str, Any]:
        """deleteAllMessageReactions: wipe up to 10,000 of one
        member's recent reactions in this chat.  Needs the
        bot's can_delete_messages right."""
        return self._admin("deleteAllMessageReactions", chat,
                           user_id=int(user_id))

    def admin_set_slow_mode(self, chat: ChatRef,
                            seconds: int) -> dict[str, Any]:
        """Slow mode cannot be set through the Bot API — it
        only reads the delay (getChat's slow_mode_delay).  The
        userbot sets it (TelegramAdapter.admin_set_slow_mode)."""
        return {"ok": False,
                "error": "the Bot API cannot set slow mode — "
                "it only reads the delay; the userbot sets it"}

    def chat_slow_mode_delay(self, chat: ChatRef) -> dict[str, Any]:
        """The delay Telegram reports for this group, read off
        getChat's slow_mode_delay (absent = off).  Detection
        only — setting rides the userbot."""
        out = self._admin("getChat", chat)
        if not out.get("ok"):
            return {"ok": False,
                    "error": str(out.get("error") or "")}
        result = out.get("result") or {}
        try:
            return {"ok": True,
                    "seconds": int(result.get("slow_mode_delay")
                                   or 0)}
        except (TypeError, ValueError):
            return {"ok": False,
                    "error": "slow_mode_delay unreadable"}

    def admin_answer_join_query(self, query_id: str, result: str
                                ) -> dict[str, Any]:
        """answerChatJoinRequestQuery (§16 queue verdict): a
        guard bot resolves the join query it was handed as
        "approve" | "decline" | "queue" — queue hands the
        decision to the chat's other admins; the query id
        expires in seconds, so a late answer fails honestly."""
        try:
            out = self._api(
                "answerChatJoinRequestQuery",
                chat_join_request_query_id=str(query_id),
                result=str(result))
            return {"ok": True, "result": out}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    def admin_dm_applicant(self, user_chat_id: str, text: str
                           ) -> dict[str, Any]:
        """The §16 DM window: message a join applicant at the
        user_chat_id their request carried.  Telegram opens
        the window for 5 minutes after the request and only
        if no other admin contacted them first — outside it
        the API refuses and the refusal is the result."""
        try:
            out = self._api("sendMessage",
                            chat_id=int(user_chat_id),
                            text=str(text or ""))
            return {"ok": True, "result": out}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    def admin_user_boosts(self, chat: ChatRef, user_id: str
                          ) -> dict[str, Any]:
        """getUserChatBoosts: the boosts ONE user applied to
        this chat (admin rights required; a refusal is the
        result, never an empty list dressed as fact)."""
        return self._admin("getUserChatBoosts", chat,
                           user_id=int(user_id))

    def admin_forum_topic_edit(self, chat: ChatRef,
                               thread_id: str, name: str
                               ) -> dict[str, Any]:
        """editForumTopic: rename a forum topic (the §16
        auto-rename duty's act)."""
        return self._admin("editForumTopic", chat,
                           message_thread_id=int(thread_id),
                           name=str(name or ""))

    def admin_forum_topic_create(self, chat: ChatRef, name: str, *,
                                 icon_color: int = 0,
                                 icon_custom_emoji_id: str = ""
                                 ) -> dict[str, Any]:
        """createForumTopic: open a NEW forum topic in a forum
        supergroup (parity bundle #15 — the bot-side create the
        edit verb above always lacked; the userbot surface has
        its own create, admin_forum_topic).  Topics must be
        enabled and the bot needs can_manage_topics —
        admin_rights is the honest check; a refusal is the
        result.  icon_color is the Bot API's closed set of
        topic colors, validated by the API itself.  Returns
        the new topic's thread id."""
        title = str(name or "").strip()
        if not title:
            return {"ok": False, "error": "a topic needs a name"}
        params: dict[str, Any] = {"name": title}
        if icon_color:
            params["icon_color"] = int(icon_color)
        if str(icon_custom_emoji_id or ""):
            params["icon_custom_emoji_id"] = str(
                icon_custom_emoji_id)
        out = self._admin("createForumTopic", chat, **params)
        if not out["ok"]:
            return out
        topic = out["result"] or {}
        return {"ok": True,
                "thread_id": str(topic.get("message_thread_id")
                                 or ""),
                "name": str(topic.get("name") or title)}

    def _set_command_scope(self, scope: dict[str, Any],
                           commands: list[tuple[str, str]] | None
                           ) -> dict[str, Any]:
        """setMyCommands / deleteMyCommands for one scope
        (§16 per-member command scopes).  commands=None clears
        the scope back to the wider defaults."""
        try:
            if commands is None:
                out = self._api("deleteMyCommands",
                                scope=json.dumps(scope))
            else:
                # Telegram refuses a scope list over 100 commands
                # (BOT_COMMANDS_TOO_MUCH). The retry in
                # personal_commands.push_with_too_much_retry halves
                # before reaching here, so this is a backstop for
                # direct callers — priority head only, never a
                # silent middle cut.
                if len(commands) > 100:
                    _log.warning(
                        "telegram-bot %s: scope list of %d commands "
                        "truncated to 100 (priority head)",
                        self.name, len(commands))
                    commands = list(commands)[:100]
                out = self._api(
                    "setMyCommands",
                    commands=json.dumps(
                        [{"command": name, "description": desc}
                         for name, desc in commands]),
                    scope=json.dumps(scope))
            return {"ok": True, "result": out,
                    "pushed": 0 if commands is None else len(commands)}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    def admin_set_member_commands(self, chat: ChatRef,
                                  user_id: str,
                                  commands: list[tuple[str, str]]
                                  ) -> dict[str, Any]:
        """The command list ONE member of this chat sees
        (BotCommandScopeChatMember) — scope sync uses it to
        give this room's admins their full surface."""
        return self._set_command_scope(
            {"type": "chat_member", "chat_id": int(chat.chat_id),
             "user_id": int(user_id)}, commands)

    def admin_clear_member_commands(self, chat: ChatRef,
                                    user_id: str) -> dict[str, Any]:
        """Drop one member's scoped list (back to the chat /
        default scopes)."""
        return self._set_command_scope(
            {"type": "chat_member", "chat_id": int(chat.chat_id),
             "user_id": int(user_id)}, None)

    def admin_set_admin_commands(self, chat: ChatRef,
                                 commands: list[tuple[str, str]]
                                 ) -> dict[str, Any]:
        """The command list this chat's ADMINS see
        (BotCommandScopeChatAdministrators)."""
        return self._set_command_scope(
            {"type": "chat_administrators",
             "chat_id": int(chat.chat_id)}, commands)

    def admin_clear_admin_commands(self, chat: ChatRef
                                   ) -> dict[str, Any]:
        """Drop the administrators scope (deleteMyCommands) —
        admins fall back to the chat / default scopes."""
        return self._set_command_scope(
            {"type": "chat_administrators",
             "chat_id": int(chat.chat_id)}, None)

    def set_default_commands(self, commands: list[tuple[str, str]]
                             ) -> dict[str, Any]:
        """The command list EVERYONE sees for this bot
        (BotCommandScopeDefault) — the "/" picker. The list itself
        comes from the registry via
        :func:`nomorals.social.chat.personal_commands.sync_bot_commands`
        (gated bot: first 100 public commands in priority order;
        personal bot: its 100-command owner+public list); this method
        only performs the setMyCommands push."""
        return self._set_command_scope({"type": "default"}, commands)

    def get_default_commands(self) -> list[dict[str, Any]]:
        """Live default-scope list via getMyCommands (read-only).

        Raises on API failure — callers treat that as unreachable,
        never as an empty list.
        """
        out = self._api("getMyCommands",
                        scope=json.dumps({"type": "default"}))
        return list(out or [])

    def clear_default_commands(self) -> dict[str, Any]:
        """Drop the default scope (deleteMyCommands) — the "/" picker
        falls back to whatever BotFather holds, if anything."""
        return self._set_command_scope({"type": "default"}, None)

    def _sync_bot_commands(self) -> dict[str, Any] | None:
        """Best-effort startup sync of this bot's "/" list.

        Builds the registry-derived list for this adapter
        (``owner_only`` picks personal vs gated) and pushes it via
        setMyCommands. Never raises: a failed sync is logged and the
        bot keeps polling — the next start (or ``nm menu sync``)
        retries. Returns the sync result, or None when the sync
        itself could not run.
        """
        try:
            from .personal_commands import sync_bot_commands

            out = sync_bot_commands(self)
        except Exception as exc:  # noqa: BLE001 - sync must never kill startup
            _log.warning("telegram-bot %s: menu sync failed: %s",
                         self.name, exc)
            return None
        if out.get("ok"):
            _log.info("telegram-bot %s: menu synced (%d commands, %d past "
                      "the BotFather cap stay available in /list)%s",
                      self.name, out.get("pushed", 0), out.get("skipped", 0),
                      (f" — retried (attempts {out.get('attempts')})"
                       if out.get("retried") else ""))
        else:
            _log.warning("telegram-bot %s: menu sync refused: %s",
                         self.name, "; ".join(out.get("problems") or ["?"]))
        return out

    def send_ephemeral(self, chat: ChatRef, user_id: str,
                       text: str, *,
                       reply_to_message_id: str = "",
                       parse_mode: str = "",
                       buttons: Any = None
                       ) -> dict[str, Any]:
        """Bot API 10.2 ephemeral answers (§16): the message
        is visible only to ``user_id`` and the bot inside the
        group.  Eligibility is Telegram's — an admin bot may
        send to any non-bot member any time; a non-admin bot
        only within 15s of an eligible action (a callback tap
        or a reply to an ephemeral message), so
        ``reply_to_message_id`` carries that anchor when there
        is one.  Delivery is never guaranteed by the API; a
        refusal returns ok=False and the caller falls back —
        an ephemeral answer is never faked."""
        params: dict[str, Any] = {
            "chat_id": int(chat.chat_id),
            "text": str(text or ""),
            "ephemeral_message_parameters": json.dumps(
                {"receiver_user_id": int(user_id)})}
        # Wave 63 live: no parse_mode rendered raw HTML tags in
        # the only-visible sparks card, and no keyboard made it
        # non-actionable.  Thread both like send()/edit do.
        if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
            params["parse_mode"] = parse_mode
        elif "<" in str(text or ""):
            # Caller forgot the mode on authored HTML: parse it
            # rather than showing tags (same inference send uses
            # for system cards).
            params["parse_mode"] = "HTML"
        markup = self._inline_markup(buttons)
        if markup:
            params["reply_markup"] = markup
        if reply_to_message_id:
            params["reply_parameters"] = json.dumps(
                {"message_id": int(reply_to_message_id)})
        try:
            out = self._api("sendMessage", **params)
            return {"ok": True, "result": out}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    def admin_member_photo(self, chat: ChatRef, user_id: str
                           ) -> dict[str, Any]:
        """Does this user have ANY profile photo?  The §28 photo
        criterion's one platform fact (getUserProfilePhotos).
        An error returns ok=False — the caller reads that as
        UNKNOWN, never as "no photo"."""
        try:
            result = self._api("getUserProfilePhotos",
                               user_id=int(user_id), limit=1)
        except Exception as exc:  # noqa: BLE001 - honest unknown
            return {"ok": False, "error": str(exc)[:200]}
        total = 0
        if isinstance(result, dict):
            total = int(result.get("total_count") or 0)
        return {"ok": True, "has_photo": total > 0}

    def admin_promote(self, chat: ChatRef, user_id: str,
                      title: str = "") -> dict[str, Any]:
        """Promote to admin with standard rights. ``title`` = custom title."""
        params: dict[str, Any] = {
            "user_id": int(user_id),
            "can_change_info": True,
            "can_delete_messages": True,
            "can_invite_users": True,
            "can_restrict_members": True,
            "can_pin_messages": True,
            "can_promote_members": False,
            "can_manage_chat": True,
            "can_manage_video_chats": False,
            "can_manage_topics": True,
        }
        out = self._admin("promoteChatMember", chat, **params)
        if out["ok"] and title.strip():
            self._api("setChatAdministratorCustomTitle", chat_id=int(chat.chat_id),
                      user_id=int(user_id), custom_title=title.strip()[:16])
        return out

    def admin_demote(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Strip all admin rights (promoteChatMember with everything false)."""
        return self._admin("promoteChatMember", chat, user_id=int(user_id),
                           can_change_info=False, can_post_messages=False,
                           can_edit_messages=False, can_delete_messages=False,
                           can_invite_users=False, can_restrict_members=False,
                           can_pin_messages=False, can_promote_members=False,
                           can_manage_chat=False, can_manage_video_chats=False,
                           can_manage_topics=False)

    def admin_delete(self, chat: ChatRef, message_id: str) -> dict[str, Any]:
        return self._admin("deleteMessage", chat,
                           message_id=int(message_id))

    # ── channel programming verbs (census gaps #8/#4) ──────────
    # Bot API shapes of the userbot's programming verbs.  One
    # honest asymmetry: the Bot API gives a bot NO read-back of
    # a poll's results (results arrive only as poll updates for
    # polls the bot itself sent, which is not a read path), so
    # there is deliberately no channel_poll_results here — the
    # console reports that absence on bot-held channels.

    def send_poll(self, chat: ChatRef, question: str,
                  options: list[str], *, anonymous: bool = True,
                  multiple: bool = False, quiz: bool = False,
                  correct_option: int | None = None,
                  explanation: str = "",
                  buttons: list[list[tuple[str, str]]] | None = None
                  ) -> SendResult:
        """Publish a poll via sendPoll.  Flags are the Bot
        API's own: is_anonymous, allows_multiple_answers, and
        type=quiz with correct_option_id + explanation.

        ``buttons`` (optional) ride as the poll's ``reply_markup``
        inline keyboard — the Bot API accepts one on sendPoll, so
        a poll whose follow-up actions exist (results, close,
        re-run) can carry them instead of stranding the reader in
        text (expression audit, 2026-11-11: send_poll never passed
        reply_markup, so polls carried no buttons, ever)."""
        import json as _json

        opts = [str(o or "").strip() for o in options or []]
        if not str(question or "").strip():
            return SendResult(ok=False, platform=self.name,
                              error="a poll needs a question")
        if not 2 <= len(opts) <= 10 or any(
                not o or len(o) > 100 for o in opts):
            return SendResult(
                ok=False, platform=self.name,
                error="a poll needs 2–10 options of ≤100 "
                      "characters each")
        if len(str(question)) > 255:
            return SendResult(ok=False, platform=self.name,
                              error="poll questions cap at 255 "
                                    "characters")
        if quiz and (correct_option is None
                     or not 0 <= int(correct_option) < len(opts)):
            return SendResult(
                ok=False, platform=self.name,
                error="a quiz poll names its correct option")
        params: dict[str, Any] = {
            "chat_id": int(chat.chat_id),
            "question": str(question),
            "options": _json.dumps([{"text": o} for o in opts]),
            "is_anonymous": bool(anonymous),
            "allows_multiple_answers": bool(multiple),
            "type": "quiz" if quiz else "regular",
        }
        if quiz:
            params["correct_option_id"] = int(correct_option)
            if explanation:
                params["explanation"] = str(explanation)[:200]
        if buttons:
            keyboard = []
            for row in buttons:
                krow = [self._button_from_item(item) for item in row]
                if krow:
                    keyboard.append(krow)
            if keyboard:
                params["reply_markup"] = {"inline_keyboard": keyboard}
        started = time.perf_counter()
        try:
            result = self._api("sendPoll", **params)
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def send_location(self, chat: ChatRef, latitude: float,
                      longitude: float) -> SendResult:
        """Drop a static location pin via sendLocation
        (parity bundle #9).  The Bot API's location carries
        coordinates only — a named place is send_venue."""
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        started = time.perf_counter()
        try:
            result = self._api(
                "sendLocation", chat_id=int(chat.chat_id),
                latitude=float(latitude),
                longitude=float(longitude))
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def send_venue(self, chat: ChatRef, latitude: float,
                   longitude: float, title: str,
                   address: str = "") -> SendResult:
        """Send a named place via sendVenue (parity bundle
        #9): the pin carries its title and street address —
        Telegram's venue form."""
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        title = str(title or "").strip()
        if not title:
            return SendResult(ok=False, platform=self.name,
                              error="a venue needs the place's "
                                    "title")
        started = time.perf_counter()
        try:
            result = self._api(
                "sendVenue", chat_id=int(chat.chat_id),
                latitude=float(latitude),
                longitude=float(longitude), title=title,
                address=str(address or ""))
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def send_contact(self, chat: ChatRef, phone: str, name: str,
                     *, vcard: str = "") -> SendResult:
        """Share a contact card via sendContact (parity
        bundle #9): phone_number + first_name are the Bot
        API's required fields; the rest of the name rides
        last_name, and a caller-supplied vCard rides vcard."""
        problem = contact_shape_error(phone, name)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        words = str(name).strip().split(None, 1)
        params: dict[str, Any] = {
            "chat_id": int(chat.chat_id),
            "phone_number": str(phone).strip(),
            "first_name": words[0],
        }
        if len(words) > 1:
            params["last_name"] = words[1]
        if str(vcard or "").strip():
            params["vcard"] = str(vcard)
        started = time.perf_counter()
        try:
            result = self._api("sendContact", **params)
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def forward_post(self, from_chat: ChatRef, message_id: str,
                     to_chat: ChatRef) -> SendResult:
        """Native-forward one published post into another
        channel (forwardMessage): Telegram's own attribution
        rides the copy — the platform's cross-post."""
        started = time.perf_counter()
        try:
            result = self._api(
                "forwardMessage", chat_id=int(to_chat.chat_id),
                from_chat_id=int(from_chat.chat_id),
                message_id=int(message_id))
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def copy_message(self, chat: ChatRef, from_chat: ChatRef,
                     message_id: str, *,
                     caption: str = "") -> SendResult:
        """Copy one message into a chat via copyMessage
        (parity bundle #15): the duplicate stands as the BOT's
        own post — no "forwarded from" header, no original
        author.  forward_post is the attributed sibling; this
        is the clean re-post.  A caption, when given, REPLACES
        the original caption (the API's own semantics);
        media-less messages ignore it on the API side."""
        started = time.perf_counter()
        try:
            params: dict[str, Any] = {
                "chat_id": int(chat.chat_id),
                "from_chat_id": int(from_chat.chat_id),
                "message_id": int(message_id),
            }
            if str(caption or ""):
                params["caption"] = str(caption)[:1024]
            result = self._api("copyMessage", **params)
            mid = ""
            if isinstance(result, dict):
                mid = str(result.get("message_id") or "")
            return SendResult(
                ok=True, platform=self.name, message_id=mid,
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001
            return SendResult(ok=False, platform=self.name,
                              error=str(exc)[:200],
                              seconds=time.perf_counter() - started)

    def edit_post(self, chat: ChatRef, message_id: str,
                  text: str) -> dict[str, Any]:
        """Edit one of the bot's own published posts
        (editMessageText).  Polls and media posts refuse on
        the API; the refusal is the result."""
        return self._admin(
            "editMessageText", chat, message_id=int(message_id),
            text=(str(text or "")
                  [:for_platform("telegram-bot").max_text]))

    def channel_discussion_link(self, chat: ChatRef
                                ) -> dict[str, Any]:
        """The channel's linked discussion group from getChat:
        ``linked_chat_id`` in the Bot API's native marked
        form, or "" when the channel has none."""
        out = self._admin("getChat", chat)
        if not out["ok"]:
            return {"ok": False,
                    "error": str(out.get("error") or "")}
        result = out.get("result") or {}
        linked = result.get("linked_chat_id")
        return {"ok": True,
                "linked_chat_id": (str(linked) if linked
                                   else "")}

    def admin_member(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """One member's status/role in a group/channel."""
        out = self._admin("getChatMember", chat, user_id=int(user_id))
        if not out["ok"]:
            return out
        m = out["result"] or {}
        return {"ok": True, "status": m.get("status", ""),
                "user": (m.get("user") or {}).get("id", "")}

    def admin_member_profile(self, chat: ChatRef,
                             user_id: str) -> dict[str, Any]:
        """One member's status AND user object (getChatMember,
        unabridged).  The cleanup scan's probe on the Bot API
        path: the Bot API has no member list, so a member Devon
        knows from her ledger is checked one at a time — a
        deleted account is visible here in Telegram's own
        rendering (name "Deleted Account", no username)."""
        out = self._admin("getChatMember", chat,
                          user_id=int(user_id))
        if not out["ok"]:
            return out
        m = out["result"] or {}
        u = m.get("user") or {}
        return {"ok": True, "status": m.get("status", ""),
                "user": {
                    "id": str(u.get("id", "")),
                    "first_name": u.get("first_name", "") or "",
                    "last_name": u.get("last_name", "") or "",
                    "username": u.get("username", "") or "",
                    "is_bot": bool(u.get("is_bot", False)),
                }}

    def admin_administrators(self, chat: ChatRef) -> dict[str, Any]:
        """Full admin list with roles."""
        out = self._admin("getChatAdministrators", chat)
        if not out["ok"]:
            return out
        admins = []
        for m in out["result"] or []:
            u = m.get("user") or {}
            admins.append({"id": u.get("id", ""),
                           "name": u.get("first_name", ""),
                           "username": u.get("username", ""),
                           "status": m.get("status", ""),
                           "title": m.get("custom_title", "")})
        return {"ok": True, "administrators": admins}

    def admin_member_count(self, chat: ChatRef) -> dict[str, Any]:
        out = self._admin("getChatMemberCount", chat)
        return {"ok": out["ok"], "count": out["result"] if out["ok"] else 0,
                "error": out.get("error", "")}

    def admin_set_title(self, chat: ChatRef, title: str) -> dict[str, Any]:
        return self._admin("setChatTitle", chat, title=(title or "").strip())

    def admin_set_description(self, chat: ChatRef,
                              description: str) -> dict[str, Any]:
        return self._admin("setChatDescription", chat,
                           description=description or "")

    def admin_set_photo(self, chat: ChatRef, photo_path: str
                        ) -> dict[str, Any]:
        """setChatPhoto: replace the chat's photo with a local
        image file, uploaded as multipart (parity bundle #15).
        The bot needs the can_change_info admin right; without
        it the API refuses and the refusal is the result.  A
        missing file refuses BEFORE traffic — never an upload
        of nothing."""
        raw = str(photo_path or "").strip()
        if not raw:
            return {"ok": False, "error": "no photo file given"}
        path = Path(raw)
        if not path.is_file():
            return {"ok": False,
                    "error": f"photo file not found: {raw}"}
        try:
            result = self._api_upload(
                "setChatPhoto", {"chat_id": int(chat.chat_id)},
                "photo", path)
            return {"ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    @staticmethod
    def _invite_link_shape(out: dict[str, Any]) -> dict[str, Any]:
        """Shape one ChatInviteLink result into the family
        dict (admin_invite_link's keys, widened with the
        additional-link fields)."""
        if not out["ok"]:
            return {"ok": False, "invite": "",
                    "error": out.get("error", "")}
        link = out["result"] or {}
        return {"ok": True,
                "invite": str(link.get("invite_link") or ""),
                "name": str(link.get("name") or ""),
                "expire_date": int(link.get("expire_date") or 0),
                "member_limit": int(link.get("member_limit")
                                    or 0),
                "creates_join_request": bool(
                    link.get("creates_join_request")),
                "is_revoked": bool(link.get("is_revoked")),
                "error": ""}

    @staticmethod
    def _invite_link_params(name: str, expire_date: int,
                            member_limit: int,
                            creates_join_request: bool
                            ) -> dict[str, Any] | str:
        """The optional createChatInviteLink/editChatInviteLink
        fields, or the refusal string when the combination is
        one the API itself forbids: a join-request link cannot
        carry a member limit (each join is approved by hand)."""
        if creates_join_request and member_limit:
            return ("a join-request link cannot carry a member "
                    "limit — each join is approved by hand")
        params: dict[str, Any] = {}
        if str(name or ""):
            params["name"] = str(name)[:32]
        if expire_date:
            params["expire_date"] = int(expire_date)
        if member_limit:
            params["member_limit"] = int(member_limit)
        if creates_join_request:
            params["creates_join_request"] = True
        return params

    def admin_create_invite_link(self, chat: ChatRef, *,
                                 name: str = "",
                                 expire_date: int = 0,
                                 member_limit: int = 0,
                                 creates_join_request: bool = False
                                 ) -> dict[str, Any]:
        """createChatInviteLink: mint an ADDITIONAL invite link
        for the chat (parity bundle #15) — beyond the primary
        link admin_invite_link exports.  The additional link
        can carry a name (≤32 chars), an expiry (unix
        timestamp, 0 = never) and a member cap (0 = uncapped),
        or be a join-request link admins approve one by one.
        Only links the BOT created can be edited/revoked by
        the bot afterwards."""
        params = self._invite_link_params(
            name, expire_date, member_limit, creates_join_request)
        if isinstance(params, str):
            return {"ok": False, "invite": "", "error": params}
        return self._invite_link_shape(
            self._admin("createChatInviteLink", chat, **params))

    def admin_referral_invite_link(self, chat: ChatRef, code: str,
                                   **kwargs: Any) -> dict[str, Any]:
        """Mint one member's referral invite link: an additional
        invite link named ``ref:<code>`` so joins through it
        attribute back to that member (chat_member /
        chat_join_request carry the link name)."""
        from ...community.group_growth import referral_link_name

        return self.admin_create_invite_link(
            chat, name=referral_link_name(code), **kwargs)

    def referral_invite_link_for(self, chat: ChatRef, member: str,
                                 **kwargs: Any) -> dict[str, Any]:
        """Mint ``member``'s referral link for this chat, deriving
        their stable code from the group key
        (``<adapter>:<chat_id>`` — the surface's group-key shape,
        so the surface resolving the code must use the same key).
        The result carries the ``code`` beside the link verdict."""
        from ...community.group_growth import make_referral_code

        code = make_referral_code(
            f"{self.name}:{chat.chat_id}", str(member))
        out = self.admin_referral_invite_link(chat, code, **kwargs)
        out["code"] = code
        return out

    def admin_edit_invite_link(self, chat: ChatRef,
                               invite_link: str, *,
                               name: str = "",
                               expire_date: int = 0,
                               member_limit: int = 0,
                               creates_join_request: bool = False
                               ) -> dict[str, Any]:
        """editChatInviteLink: retune one additional link the
        bot created — only the fields passed change.  Editing
        the PRIMARY link is refused by the API (it is not
        bot-created); the refusal is the result."""
        link = str(invite_link or "").strip()
        if not link:
            return {"ok": False, "invite": "",
                    "error": "no invite link given to edit"}
        params = self._invite_link_params(
            name, expire_date, member_limit, creates_join_request)
        if isinstance(params, str):
            return {"ok": False, "invite": "", "error": params}
        return self._invite_link_shape(self._admin(
            "editChatInviteLink", chat, invite_link=link,
            **params))

    def admin_revoke_invite_link(self, chat: ChatRef,
                                 invite_link: str
                                 ) -> dict[str, Any]:
        """revokeChatInviteLink: kill one invite link for good.
        Telegram's own semantics: revoking the PRIMARY link
        automatically mints its replacement, and the result
        carries the link Telegram returns — the fresh primary
        in that case, the revoked link itself otherwise."""
        link = str(invite_link or "").strip()
        if not link:
            return {"ok": False, "invite": "",
                    "error": "no invite link given to revoke"}
        return self._invite_link_shape(self._admin(
            "revokeChatInviteLink", chat, invite_link=link))

    def admin_invite_link(self, chat: ChatRef) -> dict[str, Any]:
        out = self._admin("exportChatInviteLink", chat)
        return {"ok": out["ok"], "invite": out["result"] if out["ok"] else "",
                "error": out.get("error", "")}

    def admin_leave(self, chat: ChatRef) -> dict[str, Any]:
        return self._admin("leaveChat", chat)

    # ── bot self-profile + Stars invoices (parity bundle #18) ──
    # The bot's OWN public identity (the BotFather fields) and
    # its payment rail.  Until this bundle both lived outside
    # Devon entirely: the name/descriptions could only be
    # changed by hand in BotFather, and no invoice verb existed
    # at all.  Same verdict contract as the admin family —
    # {"ok": True, ...} or {"ok": False, "error": ...} with
    # Telegram's honest reason — and every shape rule is
    # checked before traffic.

    def _bot_self(self, method: str, **params: Any) -> dict[str, Any]:
        """One chat-less Bot API call (the getMy*/setMy*
        family), in the admin family's verdict shape."""
        try:
            result = self._api(method, **params)
            return {"ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}

    def get_bot_profile(self) -> dict[str, Any]:
        """The bot's own public identity as Telegram holds
        it: getMe for the account facts, getMyName /
        getMyDescription / getMyShortDescription for the
        BotFather fields.  A field read that fails is named
        in the verdict (``<field>_error``) beside the fields
        that DID read — never silently rendered as empty,
        which would read as "no description set"."""
        me = self._bot_self("getMe")
        if not me["ok"]:
            return me
        info = me["result"] if isinstance(me["result"], dict) else {}
        out: dict[str, Any] = {
            "ok": True,
            "id": info.get("id"),
            "username": str(info.get("username") or ""),
            "first_name": str(info.get("first_name") or "")}
        for field, method, key in (
                ("name", "getMyName", "name"),
                ("description", "getMyDescription", "description"),
                ("short_description", "getMyShortDescription",
                 "short_description")):
            got = self._bot_self(method)
            if got["ok"] and isinstance(got["result"], dict):
                out[field] = str(got["result"].get(key) or "")
            else:
                out[field] = ""
                out[field + "_error"] = str(
                    got.get("error") or "read failed")
        return out

    def _set_bot_field(self, field: str, method: str,
                       param: str, value: str) -> dict[str, Any]:
        from .base import bot_profile_shape_error

        error = bot_profile_shape_error(field, value)
        if error:
            return {"ok": False, "error": error}
        return self._bot_self(method, **{param: str(value or "")})

    def set_bot_name(self, name: str) -> dict[str, Any]:
        """setMyName — the bot's display name; "" reverts
        to the name Telegram defaults to."""
        return self._set_bot_field("name", "setMyName",
                                   "name", name)

    def set_bot_description(self, description: str
                            ) -> dict[str, Any]:
        """setMyDescription — the long text on the bot's
        profile page; "" clears it."""
        return self._set_bot_field(
            "description", "setMyDescription", "description",
            description)

    def set_bot_short_description(self, short: str
                                  ) -> dict[str, Any]:
        """setMyShortDescription — the one-liner shown when
        the bot's profile is shared; "" clears it."""
        return self._set_bot_field(
            "short_description", "setMyShortDescription",
            "short_description", short)

    def _invoice_params(self, title: str, description: str,
                        amount_stars: int, payload: str,
                        subscription_period: int = 0
                        ) -> dict[str, Any]:
        """The shared sendInvoice/createInvoiceLink body —
        or the shape refusal, in the same verdict shape.
        Currency XTR: the price is a whole number of Stars
        and no provider token rides (Telegram IS the
        provider for digital goods paid in Stars)."""
        from .base import invoice_shape_error

        error = invoice_shape_error(title, description,
                                    amount_stars)
        if error:
            return {"ok": False, "error": error}
        # Bot API: the only subscription period is 2592000 (30d).
        if subscription_period not in (0, 2592000):
            return {"ok": False,
                    "error": "subscription_period must be 2592000 "
                             "(30 days) or 0 for one-off"}
        params: dict[str, Any] = {
            "title": str(title).strip(),
            "description": str(description).strip(),
            "payload": (str(payload or "").strip()
                        or "devon-invoice"),
            "currency": "XTR",
            "prices": [{"label": str(title).strip(),
                        "amount": int(amount_stars)}]}
        if subscription_period:
            params["subscription_period"] = int(subscription_period)
        return params

    def send_invoice(self, chat: ChatRef, title: str,
                     description: str, amount_stars: int, *,
                     payload: str = "",
                     subscription_period: int = 0
                     ) -> dict[str, Any]:
        """sendInvoice into one chat.  The invoice lands as
        a message with a Pay button; Telegram runs the
        checkout and a paid invoice returns to this adapter
        as a successful_payment service message (answered
        upstream by the pre-checkout handler — without that
        answer no payment can complete)."""
        params = self._invoice_params(
            title, description, amount_stars, payload,
            subscription_period=subscription_period)
        if "error" in params:
            return params
        try:
            result = self._api(
                "sendInvoice", chat_id=int(chat.chat_id),
                **params)
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}
        message_id = ""
        if isinstance(result, dict):
            message_id = str(result.get("message_id") or "")
        return {"ok": True, "message_id": message_id,
                "amount": int(amount_stars), "currency": "XTR"}

    def create_invoice_link(self, title: str,
                            description: str,
                            amount_stars: int, *,
                            payload: str = "",
                            subscription_period: int = 0
                            ) -> dict[str, Any]:
        """createInvoiceLink — the same invoice as a t.me
        link, for sharing outside any one chat."""
        params = self._invoice_params(
            title, description, amount_stars, payload,
            subscription_period=subscription_period)
        if "error" in params:
            return params
        out = self._bot_self("createInvoiceLink", **params)
        if not out["ok"]:
            return out
        return {"ok": True, "link": str(out["result"] or ""),
                "amount": int(amount_stars), "currency": "XTR"}

    def _handle_pre_checkout_query(self, query: dict[str, Any]
                                   ) -> None:
        """Answer one pre_checkout_query — Telegram gives a
        bot 10 seconds to approve a payment before it can
        complete, and an unanswered query FAILS the payment.

        Policy: approve.  This bot only ever charges through
        invoices it sent itself (sendInvoice /
        createInvoiceLink above — there is no other invoice
        source in the system), so a pre-checkout arriving
        here is a buyer paying one of Devon's own invoices;
        the successful_payment service message that follows
        is the receipt of record.  A failed answer is logged
        with Telegram's reason — never retried blind, never
        raised into the poll loop."""
        query_id = str(query.get("id") or "")
        if not query_id:
            _log.warning("telegram-bot: pre-checkout query "
                         "without an id — cannot answer it")
            return
        try:
            self._api("answerPreCheckoutQuery",
                      pre_checkout_query_id=query_id, ok=True)
            _log.info("telegram-bot: pre-checkout %s approved "
                      "(%s %s, payload %r)", query_id,
                      query.get("total_amount"),
                      query.get("currency"),
                      str(query.get("invoice_payload") or ""))
        except Exception as exc:  # noqa: BLE001 - poll loop survives
            _log.warning("telegram-bot: pre-checkout %s answer "
                         "failed: %s", query_id, exc)

    # ── wave 40: Stars subscriptions/refunds + fiat payments ──
    # tg.stars_payments / tg.payments_fiat partial -> implemented:
    # subscription_period invoices above, refund + transaction
    # history + subscription edit here; fiat provider-token
    # invoices with shipping-query handshake beside Stars.

    def refund_star_payment(self, user_id: int,
                            telegram_payment_charge_id: str
                            ) -> dict[str, Any]:
        """refundStarPayment — refund one Stars charge."""
        charge = str(telegram_payment_charge_id or "").strip()
        if not charge:
            return {"ok": False,
                    "error": "telegram_payment_charge_id required"}
        return self._bot_self(
            "refundStarPayment", user_id=int(user_id),
            telegram_payment_charge_id=charge)

    def get_star_transactions(self, *, offset: int = 0,
                              limit: int = 100) -> dict[str, Any]:
        """getStarTransactions — the bot's Stars ledger page."""
        if not 1 <= int(limit) <= 100:
            return {"ok": False, "error": "limit must be 1..100"}
        out = self._bot_self("getStarTransactions",
                             offset=int(offset), limit=int(limit))
        if not out["ok"]:
            return out
        result = out["result"] if isinstance(out["result"], dict) \
            else {}
        txs = result.get("transactions") or []
        return {"ok": True,
                "transactions": txs if isinstance(txs, list) else []}

    def edit_user_star_subscription(
            self, user_id: int, telegram_payment_charge_id: str,
            *, is_canceled: bool) -> dict[str, Any]:
        """editUserStarSubscription — cancel/uncancel a Stars
        subscription by its charge id."""
        charge = str(telegram_payment_charge_id or "").strip()
        if not charge:
            return {"ok": False,
                    "error": "telegram_payment_charge_id required"}
        return self._bot_self(
            "editUserStarSubscription", user_id=int(user_id),
            telegram_payment_charge_id=charge,
            is_canceled=bool(is_canceled))

    def _fiat_invoice_params(
            self, title: str, description: str, payload: str,
            provider_token: str, currency: str,
            prices: list[tuple[str, int]], *,
            need_name: bool = False, need_phone_number: bool = False,
            need_email: bool = False,
            need_shipping_address: bool = False,
            is_flexible: bool = False) -> dict[str, Any]:
        """Fiat sendInvoice body or shape refusal. The provider
        token is a credential: it rides the API call only, never
        a verdict, log line, or record."""
        if not str(title or "").strip() or len(str(title)) > 32:
            return {"ok": False, "error": "title must be 1..32 chars"}
        if not str(description or "").strip() \
                or len(str(description)) > 255:
            return {"ok": False,
                    "error": "description must be 1..255 chars"}
        if not str(payload or "").strip() or len(str(payload)) > 128:
            return {"ok": False, "error": "payload must be 1..128 "
                                          "chars"}
        if not str(provider_token or "").strip():
            return {"ok": False,
                    "error": "provider_token required for fiat "
                             "invoices (Stars needs none)"}
        cur = str(currency or "").strip().upper()
        if len(cur) != 3 or cur == "XTR":
            return {"ok": False,
                    "error": "fiat currency must be a 3-letter ISO "
                             "code other than XTR"}
        if not prices:
            return {"ok": False, "error": "prices required"}
        built = []
        for label, amount in prices:
            if not str(label or "").strip() or int(amount) <= 0:
                return {"ok": False,
                        "error": "each price needs a label and a "
                                 "positive amount (minor units)"}
            built.append({"label": str(label).strip(),
                          "amount": int(amount)})
        params: dict[str, Any] = {
            "title": str(title).strip(),
            "description": str(description).strip(),
            "payload": str(payload).strip(),
            "provider_token": str(provider_token).strip(),
            "currency": cur, "prices": built}
        for flag, value in (
                ("need_name", need_name),
                ("need_phone_number", need_phone_number),
                ("need_email", need_email),
                ("need_shipping_address", need_shipping_address),
                ("is_flexible", is_flexible)):
            if value:
                params[flag] = True
        return params

    def send_fiat_invoice(self, chat: ChatRef, title: str,
                          description: str, payload: str,
                          provider_token: str, currency: str,
                          prices: list[tuple[str, int]], **kw: Any
                          ) -> dict[str, Any]:
        """sendInvoice on the fiat rail (provider token)."""
        params = self._fiat_invoice_params(
            title, description, payload, provider_token, currency,
            prices, **kw)
        if "error" in params:
            return params
        try:
            result = self._api("sendInvoice",
                               chat_id=int(chat.chat_id), **params)
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:200]}
        message_id = ""
        if isinstance(result, dict):
            message_id = str(result.get("message_id") or "")
        return {"ok": True, "message_id": message_id,
                "currency": params["currency"],
                "total": sum(p["amount"] for p in params["prices"])}

    def create_fiat_invoice_link(self, title: str, description: str,
                                 payload: str, provider_token: str,
                                 currency: str,
                                 prices: list[tuple[str, int]],
                                 **kw: Any) -> dict[str, Any]:
        """createInvoiceLink on the fiat rail."""
        params = self._fiat_invoice_params(
            title, description, payload, provider_token, currency,
            prices, **kw)
        if "error" in params:
            return params
        out = self._bot_self("createInvoiceLink", **params)
        if not out["ok"]:
            return out
        return {"ok": True, "link": str(out["result"] or ""),
                "currency": params["currency"]}

    #: Shipping options the shipping-query handler offers.
    #: Deployment sets real options; the default is one free
    #: option so a flexible invoice can complete checkout.
    shipping_options: tuple = (("standard", "Standard", 0),)

    def _handle_shipping_query(self, query: dict[str, Any]) -> None:
        """Answer one shipping_query with the configured options.

        Telegram gives the bot 10 seconds; unanswered, checkout
        fails. Options come from ``shipping_options`` —
        (id, title, price minor units) — never invented prices
        beyond the configured free default."""
        query_id = str(query.get("id") or "")
        if not query_id:
            _log.warning("telegram-bot: shipping query without "
                         "an id — cannot answer it")
            return
        options = [{"id": str(o[0]), "title": str(o[1]),
                    "prices": [{"label": str(o[1]),
                                "amount": int(o[2])}]}
                   for o in (self.shipping_options or ())]
        try:
            self._api("answerShippingQuery",
                      shipping_query_id=query_id, ok=True,
                      shipping_options=options)
        except Exception as exc:  # noqa: BLE001 - poll survives
            _log.warning("telegram-bot: shipping answer failed: %s",
                         exc)

    @staticmethod
    def parse_successful_payment(msg: dict[str, Any]
                                 ) -> dict[str, Any] | None:
        """SuccessfulPayment receipt fields, or None."""
        payment = (msg or {}).get("successful_payment")
        if not isinstance(payment, dict):
            return None
        return {
            "currency": str(payment.get("currency") or ""),
            "total_amount": payment.get("total_amount"),
            "invoice_payload": str(
                payment.get("invoice_payload") or ""),
            "telegram_payment_charge_id": str(
                payment.get("telegram_payment_charge_id") or ""),
            "provider_payment_charge_id": str(
                payment.get("provider_payment_charge_id") or ""),
            "subscription_expiration_date": payment.get(
                "subscription_expiration_date"),
            "is_recurring": bool(payment.get("is_recurring")),
            "is_first_recurring": bool(
                payment.get("is_first_recurring"))}

    # -- wave 41: checklists/gifts/boosts/business/paid/games/
    #    effects/protected/preview/deep-links lifecycles --
    def _verdict(self, method: str, **params: Any) -> dict[str, Any]:
        try:
            return {"ok": True, "result": self._api(method, **params)}
        except Exception as exc:  # noqa: BLE001 - honest error
            return {"ok": False, "error": str(exc)[:300]}

    @staticmethod
    def _chat_id(chat: Any) -> Any:
        raw = getattr(chat, "chat_id", getattr(chat, "id", chat))
        try:
            return int(raw)
        except (TypeError, ValueError):
            return str(raw)

    def send_checklist(self, chat: Any, title: str, tasks: list,
                       *, business_connection_id: str = "",
                       others_can_add: bool = False,
                       others_can_mark: bool = False
                       ) -> dict[str, Any]:
        """sendChecklist (Bot API): checklists ride a business
        connection; without one Telegram refuses, so we refuse
        first by name instead of faking a text list."""
        if not business_connection_id:
            return {"ok": False, "error": (
                "sendChecklist requires a business_connection_id "
                "(Bot API checklists are a business-account "
                "surface)")}
        title = str(title or "").strip()
        if not title or len(title) > 255:
            return {"ok": False, "error": "checklist title 1..255"}
        rows = []
        for i, task in enumerate(tasks or []):
            text = str(task.get("text") if isinstance(task, dict)
                       else task or "").strip()
            if not text or len(text) > 100:
                return {"ok": False,
                        "error": "checklist task text 1..100"}
            rows.append({"id": i + 1, "text": text})
        if not 1 <= len(rows) <= 30:
            return {"ok": False, "error": "checklist tasks 1..30"}
        return self._verdict(
            "sendChecklist", business_connection_id=
            business_connection_id, chat_id=self._chat_id(chat),
            checklist={"title": title, "tasks": rows,
                       "others_can_add_tasks": bool(others_can_add),
                       "others_can_mark_tasks_as_done":
                       bool(others_can_mark)})

    def edit_checklist(self, chat: Any, message_id: int,
                       title: str, tasks: list, *,
                       business_connection_id: str = ""
                       ) -> dict[str, Any]:
        """editMessageChecklist: full replacement incl. done ids."""
        if not business_connection_id:
            return {"ok": False, "error": (
                "editMessageChecklist requires a "
                "business_connection_id")}
        rows = []
        for i, task in enumerate(tasks or []):
            if isinstance(task, dict):
                rows.append({
                    "id": int(task.get("id") or i + 1),
                    "text": str(task.get("text") or "")[:100],
                    **({"completed_by": task["completed_by"]}
                       if task.get("completed_by") else {})})
            else:
                rows.append({"id": i + 1,
                             "text": str(task)[:100]})
        if not rows:
            return {"ok": False, "error": "checklist needs tasks"}
        return self._verdict(
            "editMessageChecklist", business_connection_id=
            business_connection_id, chat_id=self._chat_id(chat),
            message_id=int(message_id),
            checklist={"title": str(title)[:255], "tasks": rows})

    @staticmethod
    def parse_checklist(msg: dict[str, Any]) -> dict[str, Any] | None:
        cl = (msg or {}).get("checklist")
        if not isinstance(cl, dict):
            return None
        tasks = [{"id": t.get("id"), "text": str(t.get("text") or ""),
                  "done": bool(t.get("completed_by")
                               or t.get("completion_date"))}
                 for t in cl.get("tasks") or []
                 if isinstance(t, dict)]
        return {"title": str(cl.get("title") or ""), "tasks": tasks,
                "done": sum(1 for t in tasks if t["done"]),
                "total": len(tasks)}

    def available_gifts(self) -> dict[str, Any]:
        return self._verdict("getAvailableGifts")

    def send_gift(self, user_id: int, gift_id: str, *,
                  chat_id: Any = None, text: str = "",
                  pay_for_upgrade: bool = False,
                  owner_approved: bool = False) -> dict[str, Any]:
        """sendGift spends the bot's Stars: owner approval is a
        hard gate, never inferred."""
        if not owner_approved:
            return {"ok": False, "error": (
                "sendGift spends Stars; owner_approved=True "
                "required")}
        if not str(gift_id or "").strip():
            return {"ok": False, "error": "gift_id required"}
        params: dict[str, Any] = {"gift_id": str(gift_id),
                                  "pay_for_upgrade":
                                  bool(pay_for_upgrade)}
        if chat_id is not None:
            params["chat_id"] = self._chat_id(chat_id)
        else:
            params["user_id"] = int(user_id)
        if text:
            params["text"] = str(text)[:128]
        return self._verdict("sendGift", **params)

    @staticmethod
    def parse_received_gift(msg: dict[str, Any]
                            ) -> dict[str, Any] | None:
        gift = (msg or {}).get("gift")
        if not isinstance(gift, dict):
            return None
        inner = gift.get("gift") or {}
        return {"gift_id": str(inner.get("id") or ""),
                "star_count": inner.get("star_count"),
                "convert_star_count": gift.get(
                    "convert_star_count"),
                "is_private": bool(gift.get("is_private")),
                "text": str(gift.get("text") or "")}

    def user_chat_boosts(self, chat: Any, user_id: int
                         ) -> dict[str, Any]:
        out = self._verdict("getUserChatBoosts",
                            chat_id=self._chat_id(chat),
                            user_id=int(user_id))
        if out["ok"] and isinstance(out["result"], dict):
            boosts = out["result"].get("boosts") or []
            out["boost_count"] = len(boosts)
            out["sources"] = sorted({
                str((b.get("source") or {}).get("source") or "")
                for b in boosts if isinstance(b, dict)})
        return out

    @staticmethod
    def boost_perk_gate(boost_count: int, *,
                        required: int = 1) -> dict[str, Any]:
        return {"allowed": int(boost_count) >= int(required),
                "boost_count": int(boost_count),
                "required": int(required),
                "giving": "userbot-only; bot reads + gates"}

    def get_business_connection(self, connection_id: str
                                ) -> dict[str, Any]:
        out = self._verdict("getBusinessConnection",
                            business_connection_id=
                            str(connection_id))
        if out["ok"] and isinstance(out["result"], dict):
            self._note_business_connection(out["result"])
            out["rights"] = dict(
                out["result"].get("rights") or {})
        return out

    def _business_right(self, connection_id: str,
                        right: str) -> bool | None:
        row = self._business_connections.get(str(connection_id))
        if row is None:
            return None
        if right in row:
            return bool(row[right])
        return None

    def send_as_business(self, chat: Any, text: str, *,
                         business_connection_id: str,
                         reply_to: int = 0) -> dict[str, Any]:
        if not business_connection_id:
            return {"ok": False, "error":
                    "business_connection_id required"}
        if not str(text or "").strip():
            return {"ok": False, "error": "text required"}
        params: dict[str, Any] = {
            "business_connection_id": str(business_connection_id),
            "chat_id": self._chat_id(chat),
            "text": str(text)[:4096]}
        if reply_to:
            params["reply_parameters"] = {
                "message_id": int(reply_to)}
        return self._verdict("sendMessage", **params)

    def read_business_message(self, business_connection_id: str,
                              chat: Any, message_id: int
                              ) -> dict[str, Any]:
        return self._verdict(
            "readBusinessMessage",
            business_connection_id=str(business_connection_id),
            chat_id=self._chat_id(chat),
            message_id=int(message_id))

    def delete_business_messages(self, business_connection_id: str,
                                 message_ids: list
                                 ) -> dict[str, Any]:
        ids = [int(m) for m in message_ids or []]
        if not 1 <= len(ids) <= 100:
            return {"ok": False,
                    "error": "message_ids 1..100"}
        return self._verdict(
            "deleteBusinessMessages",
            business_connection_id=str(business_connection_id),
            message_ids=ids)

    def send_paid_media(self, chat: Any, star_count: int,
                        media: list, *, payload: str = "",
                        caption: str = "",
                        owner_approved: bool = False
                        ) -> dict[str, Any]:
        if not owner_approved:
            return {"ok": False, "error": (
                "sendPaidMedia monetizes; owner_approved=True "
                "required")}
        if not 1 <= int(star_count) <= 25000:
            return {"ok": False,
                    "error": "star_count must be 1..25000"}
        rows = []
        for item in media or []:
            kind = str((item or {}).get("type") or "")
            ref = str((item or {}).get("media") or "")
            if kind not in ("photo", "video") or not ref:
                return {"ok": False, "error": (
                    "paid media items need type photo|video "
                    "and a media file_id")}
            rows.append({"type": kind, "media": ref})
        if not 1 <= len(rows) <= 10:
            return {"ok": False, "error": "paid media 1..10 items"}
        params: dict[str, Any] = {
            "chat_id": self._chat_id(chat),
            "star_count": int(star_count), "media": rows}
        if payload:
            params["payload"] = str(payload)[:128]
        if caption:
            params["caption"] = str(caption)[:1024]
        return self._verdict("sendPaidMedia", **params)

    @staticmethod
    def parse_paid_media(msg: dict[str, Any]
                         ) -> dict[str, Any] | None:
        paid = (msg or {}).get("paid_media")
        if not isinstance(paid, dict):
            return None
        return {"star_count": paid.get("star_count"),
                "media_count": len(paid.get("paid_media") or [])}

    @staticmethod
    def parse_paid_media_purchased(update: dict[str, Any]
                                   ) -> dict[str, Any] | None:
        row = (update or {}).get("purchased_paid_media")
        if not isinstance(row, dict):
            return None
        return {"user_id": str((row.get("from") or {}).get("id")
                               or ""),
                "payload": str(row.get("paid_media_payload") or "")}

    @staticmethod
    def parse_paid_reaction(update: dict[str, Any]
                            ) -> dict[str, Any] | None:
        row = (update or {}).get("message_reaction_count") or {}
        paid = [r for r in row.get("reactions") or []
                if isinstance(r, dict)
                and (r.get("type") or {}).get("type") == "paid"]
        if not paid:
            return None
        return {"chat_id": str((row.get("chat") or {}).get("id")
                               or ""),
                "message_id": row.get("message_id"),
                "paid_count": sum(int(r.get("total_count") or 0)
                                  for r in paid)}

    def send_game(self, chat: Any, game_short_name: str
                  ) -> dict[str, Any]:
        name = str(game_short_name or "").strip()
        if not name:
            return {"ok": False, "error": (
                "game_short_name required (BotFather-registered)")}
        return self._verdict("sendGame",
                             chat_id=self._chat_id(chat),
                             game_short_name=name)

    def set_game_score(self, user_id: int, score: int, *,
                       chat: Any = None, message_id: int = 0,
                       inline_message_id: str = "",
                       force: bool = False,
                       disable_edit_message: bool = False
                       ) -> dict[str, Any]:
        if int(score) < 0:
            return {"ok": False, "error": "score must be >= 0"}
        params: dict[str, Any] = {
            "user_id": int(user_id), "score": int(score),
            "force": bool(force),
            "disable_edit_message": bool(disable_edit_message)}
        if inline_message_id:
            params["inline_message_id"] = str(inline_message_id)
        elif chat is not None and message_id:
            params["chat_id"] = self._chat_id(chat)
            params["message_id"] = int(message_id)
        else:
            return {"ok": False, "error": (
                "setGameScore needs chat+message_id or "
                "inline_message_id")}
        return self._verdict("setGameScore", **params)

    def game_high_scores(self, user_id: int, *, chat: Any = None,
                         message_id: int = 0,
                         inline_message_id: str = ""
                         ) -> dict[str, Any]:
        params: dict[str, Any] = {"user_id": int(user_id)}
        if inline_message_id:
            params["inline_message_id"] = str(inline_message_id)
        elif chat is not None and message_id:
            params["chat_id"] = self._chat_id(chat)
            params["message_id"] = int(message_id)
        else:
            return {"ok": False, "error": (
                "getGameHighScores needs chat+message_id or "
                "inline_message_id")}
        return self._verdict("getGameHighScores", **params)

    @staticmethod
    def parse_game_callback(update: dict[str, Any]
                            ) -> dict[str, Any] | None:
        cb = (update or {}).get("callback_query") or {}
        name = cb.get("game_short_name")
        if not name:
            return None
        return {"game_short_name": str(name),
                "user_id": str((cb.get("from") or {}).get("id")
                               or ""),
                "callback_query_id": str(cb.get("id") or "")}

    def send_with_effect(self, chat: Any, text: str, *,
                         message_effect_id: str) -> dict[str, Any]:
        if not str(message_effect_id or "").strip():
            return {"ok": False, "error": (
                "message_effect_id required (a real platform "
                "effect id, never invented)")}
        return self._verdict(
            "sendMessage", chat_id=self._chat_id(chat),
            text=str(text)[:4096],
            message_effect_id=str(message_effect_id))

    @staticmethod
    def parse_message_effect(msg: dict[str, Any]
                             ) -> dict[str, Any] | None:
        effect = (msg or {}).get("effect_id")
        if not effect:
            return None
        return {"effect_id": str(effect)}

    def send_protected(self, chat: Any, text: str
                       ) -> dict[str, Any]:
        return self._verdict(
            "sendMessage", chat_id=self._chat_id(chat),
            text=str(text)[:4096], protect_content=True)

    @staticmethod
    def may_forward(msg: dict[str, Any]) -> dict[str, Any]:
        protected = bool((msg or {}).get("has_protected_content"))
        return {"allowed": not protected, "protected": protected,
                "reason": ("has_protected_content: forward/save "
                           "refused" if protected else "ok")}

    def send_with_link_preview(self, chat: Any, text: str, *,
                               is_disabled: bool = False,
                               url: str = "",
                               prefer_small_media: bool = False,
                               prefer_large_media: bool = False,
                               show_above_text: bool = False
                               ) -> dict[str, Any]:
        if prefer_small_media and prefer_large_media:
            return {"ok": False, "error": (
                "prefer_small_media and prefer_large_media "
                "conflict")}
        options: dict[str, Any] = {"is_disabled": bool(is_disabled)}
        if url:
            options["url"] = str(url)
        if prefer_small_media:
            options["prefer_small_media"] = True
        if prefer_large_media:
            options["prefer_large_media"] = True
        if show_above_text:
            options["show_above_text"] = True
        return self._verdict(
            "sendMessage", chat_id=self._chat_id(chat),
            text=str(text)[:4096], link_preview_options=options)

    def build_deep_link(self, payload: str = "", *,
                        startapp: bool = False) -> dict[str, Any]:
        username = str(getattr(self, "_bot_username", "") or "")
        if not username:
            return {"ok": False, "error": (
                "bot username unknown yet (getMe first); a deep "
                "link is never guessed")}
        clean = str(payload or "")
        if clean and not all(c.isalnum() or c in "_-" for c in clean):
            return {"ok": False, "error": (
                "start payload charset is [A-Za-z0-9_-]")}
        if len(clean) > 64:
            return {"ok": False,
                    "error": "start payload caps at 64 chars"}
        key = "startapp" if startapp else "start"
        link = f"https://t.me/{username}"
        if clean:
            link += f"?{key}={clean}"
        return {"ok": True, "link": link, "payload": clean}

    @staticmethod
    def parse_deep_link(text: str) -> dict[str, Any] | None:
        body = str(text or "").strip()
        if not body.startswith("/start"):
            return None
        parts = body.split(maxsplit=1)
        payload = parts[1].strip() if len(parts) > 1 else ""
        if payload and (len(payload) > 64 or not all(
                c.isalnum() or c in "_-" for c in payload)):
            return {"payload": payload, "valid": False}
        return {"payload": payload, "valid": True}

    @staticmethod
    def route_start_payload(payload: str,
                            routes: dict[str, str]) -> dict[str, Any]:
        head = str(payload or "").split("_", 1)[0]
        target = (routes or {}).get(head) or (routes or {}).get(
            str(payload or ""))
        return {"payload": str(payload or ""), "route": target,
                "matched": target is not None}

    # -- wave 42: suggested posts / premium gift / profile /
    #    login widget / proxy links / translation lifecycles --
    @staticmethod
    def parse_suggested_post(msg: dict[str, Any]
                             ) -> dict[str, Any] | None:
        info = (msg or {}).get("suggested_post_info")
        if not isinstance(info, dict):
            return None
        price = info.get("price") or {}
        return {"state": str(info.get("state") or ""),
                "price_amount": price.get("amount"),
                "price_currency": str(price.get("currency") or ""),
                "send_date": info.get("send_date")}

    def approve_suggested_post(self, chat: Any, message_id: int, *,
                               send_date: int = 0
                               ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": self._chat_id(chat),
            "message_id": int(message_id)}
        if send_date:
            params["send_date"] = int(send_date)
        return self._verdict("approveSuggestedPost", **params)

    def decline_suggested_post(self, chat: Any, message_id: int, *,
                               comment: str = ""
                               ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": self._chat_id(chat),
            "message_id": int(message_id)}
        if comment:
            params["comment"] = str(comment)[:128]
        return self._verdict("declineSuggestedPost", **params)

    def gift_premium_subscription(self, user_id: int, *,
                                  month_count: int = 3,
                                  star_count: int = 0,
                                  text: str = "",
                                  owner_approved: bool = False
                                  ) -> dict[str, Any]:
        """giftPremiumSubscription spends the bot's Stars: owner
        approval hard gate; month/star pairing is Telegram's
        (3/6/12 months), validated before traffic."""
        if not owner_approved:
            return {"ok": False, "error": (
                "giftPremiumSubscription spends Stars; "
                "owner_approved=True required")}
        if int(month_count) not in (3, 6, 12):
            return {"ok": False, "error": (
                "premium gift month_count is 3, 6 or 12")}
        if int(star_count) <= 0:
            return {"ok": False, "error": (
                "premium gift needs the star_count Telegram "
                "quotes for that duration; never guessed")}
        params: dict[str, Any] = {
            "user_id": int(user_id),
            "month_count": int(month_count),
            "star_count": int(star_count)}
        if text:
            params["text"] = str(text)[:128]
        return self._verdict("giftPremiumSubscription", **params)

    # get_bot_profile lives with the parity-#18 family above
    # (getMe + the three BotFather fields, per-field errors
    # named). A second, poorer definition here shadowed it —
    # username vanished and a getMe failure read as ok
    # (wave67 root-fix; duplicate-method sweep is clean).

    def set_bot_profile(self, *, name: str = "",
                        description: str = "",
                        short_description: str = "",
                        language_code: str = ""
                        ) -> dict[str, Any]:
        """Bot profile write with Bot API caps (name 64,
        description 512, short 120). The userbot own-profile
        leg is a different route and is named, not conflated."""
        calls = []
        if name:
            if len(name) > 64:
                return {"ok": False, "error": "bot name caps 64"}
            calls.append(("setMyName", {"name": name}))
        if description:
            if len(description) > 512:
                return {"ok": False,
                        "error": "bot description caps 512"}
            calls.append(("setMyDescription",
                          {"description": description}))
        if short_description:
            if len(short_description) > 120:
                return {"ok": False,
                        "error": "short description caps 120"}
            calls.append(("setMyShortDescription",
                          {"short_description": short_description}))
        if not calls:
            return {"ok": False, "error": "nothing to set"}
        done = []
        for method, params in calls:
            if language_code:
                params["language_code"] = language_code
            verdict = self._verdict(method, **params)
            if not verdict.get("ok"):
                return {"ok": False, "done": done,
                        "failed": method,
                        "error": verdict.get("error")}
            done.append(method)
        return {"ok": True, "done": done,
                "userbot_profile_route": "separate MTProto leg, "
                "live proof owed"}

    @staticmethod
    def verify_login_widget(data: dict[str, Any], bot_token: str,
                            *, max_age_s: int = 86400,
                            now: float | None = None
                            ) -> dict[str, Any]:
        """Telegram Login widget verification: HMAC-SHA256 keyed
        by SHA256(bot_token) over the sorted data-check-string.
        Exact algorithm; stale auth_date refuses."""
        import hashlib
        import hmac as _hmac
        import time as _time
        data = dict(data or {})
        given = str(data.pop("hash", "") or "")
        if not given or not bot_token:
            return {"ok": False, "error": "hash and token required"}
        check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
        secret = hashlib.sha256(bot_token.encode()).digest()
        expect = _hmac.new(secret, check.encode(),
                           hashlib.sha256).hexdigest()
        if not _hmac.compare_digest(expect, given):
            return {"ok": False, "error": "login hash mismatch"}
        auth_date = int(data.get("auth_date") or 0)
        age = (now if now is not None else _time.time()) - auth_date
        if auth_date <= 0 or age > max_age_s or age < -300:
            return {"ok": False, "error": "login auth_date stale"}
        return {"ok": True, "user_id": data.get("id"),
                "username": str(data.get("username") or "")}

    def login_widget_embed(self, *, auth_url: str,
                           size: str = "large",
                           request_access: bool = False
                           ) -> dict[str, Any]:
        username = str(getattr(self, "_bot_username", "") or "")
        if not username:
            return {"ok": False, "error": (
                "bot username unknown yet (getMe first); the "
                "widget embed is never guessed")}
        if size not in ("small", "medium", "large"):
            return {"ok": False, "error": "widget size invalid"}
        access = ' data-request-access="write"' \
            if request_access else ""
        html = (
            '<script async src="https://telegram.org/js/'
            'telegram-widget.js?22" '
            f'data-telegram-login="{username}" '
            f'data-size="{size}" data-auth-url="{auth_url}"'
            f'{access}></script>')
        return {"ok": True, "html": html, "username": username}

    @staticmethod
    def build_proxy_link(server: str, port: int, secret: str
                         ) -> dict[str, Any]:
        server = str(server or "").strip()
        secret = str(secret or "").strip()
        if not server or not secret:
            return {"ok": False,
                    "error": "proxy link needs server and secret"}
        if not 1 <= int(port) <= 65535:
            return {"ok": False, "error": "proxy port invalid"}
        if not all(c in "0123456789abcdefABCDEF" for c in secret) \
                or len(secret) % 2:
            return {"ok": False,
                    "error": "proxy secret is even-length hex"}
        return {"ok": True, "link": (
            f"https://t.me/proxy?server={server}&port={int(port)}"
            f"&secret={secret.lower()}")}

    @staticmethod
    def parse_proxy_link(link: str) -> dict[str, Any] | None:
        from urllib.parse import parse_qs, urlparse
        parsed = urlparse(str(link or ""))
        if parsed.netloc not in ("t.me", "telegram.me") \
                or parsed.path != "/proxy":
            return None
        qs = parse_qs(parsed.query)
        try:
            return {"server": qs["server"][0],
                    "port": int(qs["port"][0]),
                    "secret": qs["secret"][0].lower()}
        except (KeyError, IndexError, ValueError):
            return None

    def translate_message(self, chat: Any, message_id: int,
                          text: str, translator, *,
                          target_lang: str = "en",
                          edit: bool = False) -> dict[str, Any]:
        """In-chat translation, Devon leg: injected translator,
        result edited in or posted as reply. Unbound translator
        refuses by name; output is labelled Devon translation,
        never passed off as Telegram Premium native."""
        if translator is None:
            return {"ok": False, "error": (
                "translation needs a bound translator")}
        source = str(text or "").strip()
        if not source:
            return {"ok": False, "error": "nothing to translate"}
        try:
            out = str(translator(source, target_lang)
                      or "").strip()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:300]}
        if not out:
            return {"ok": False,
                    "error": "translator returned no text"}
        labelled = f"{out}\n\n— Devon translation ({target_lang})"
        if edit:
            verdict = self._verdict(
                "editMessageText", chat_id=self._chat_id(chat),
                message_id=int(message_id),
                text=labelled[:4096])
        else:
            verdict = self._verdict(
                "sendMessage", chat_id=self._chat_id(chat),
                text=labelled[:4096],
                reply_parameters={"message_id": int(message_id)})
        verdict["translation"] = out
        verdict["native_premium"] = False
        return verdict

    # -- wave 43: collectible gifts, view-once TTL, voice
    #    transcription, giveaways, affiliate, AI editor --
    @staticmethod
    def parse_collectible_gift(msg: dict[str, Any]
                               ) -> dict[str, Any] | None:
        """Collectible-gift recognition: unique-gift fields
        (name/number/model/backdrop/symbol) when present,
        plain gift otherwise -- never upgraded in the telling."""
        gift = (msg or {}).get("gift")
        if not isinstance(gift, dict):
            return None
        inner = gift.get("gift") or {}
        unique = gift.get("unique_gift") or inner.get(
            "unique_gift") or {}
        return {
            "gift_id": str(inner.get("id") or ""),
            "star_count": inner.get("star_count"),
            "convert_star_count": gift.get(
                "convert_star_count"),
            "is_private": bool(gift.get("is_private")),
            "collectible": bool(unique),
            "unique_name": str(unique.get("name") or ""),
            "unique_number": unique.get("number"),
            "model": str((unique.get("model") or {}).get(
                "name") or ""),
            "backdrop": str((unique.get("backdrop") or {}).get(
                "name") or ""),
            "symbol": str((unique.get("symbol") or {}).get(
                "name") or ""),
            "text": str(gift.get("text") or "")}

    def upgrade_or_transfer_gift(self, *args: Any,
                                 **kwargs: Any
                                 ) -> dict[str, Any]:
        """Upgrade/transfer is MTProto/userbot territory, not
        Bot API: refuse by name instead of faking a send."""
        return {"ok": False, "error": (
            "gift upgrade/transfer rides the MTProto userbot "
            "route with owner flow; Bot API cannot do it -- "
            "live proof owed, never faked")}

    def send_ttl_media(self, chat: Any, media: str, *,
                       kind: str = "photo", ttl_seconds: int = 0,
                       caption: str = "",
                       userbot_sender=None) -> dict[str, Any]:
        """View-once / TTL media. Bot API has no TTL field:
        the send rides an injected userbot sender; unbound
        refuses by name. ttl_seconds 0 = view-once."""
        kind = str(kind or "").lower()
        if kind not in ("photo", "video"):
            return {"ok": False, "error": (
                "TTL media kind is photo or video")}
        if not str(media or "").strip():
            return {"ok": False, "error": "TTL media required"}
        if int(ttl_seconds) < 0:
            return {"ok": False, "error": "ttl_seconds >= 0"}
        if userbot_sender is None:
            return {"ok": False, "error": (
                "view-once/TTL send needs the MTProto userbot "
                "route bound; Bot API has no TTL field")}
        try:
            verdict = userbot_sender(
                self._chat_id(chat), str(media), kind=kind,
                ttl_seconds=int(ttl_seconds),
                caption=str(caption or ""))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:300]}
        out = dict(verdict) if isinstance(verdict, dict) \
            else {"ok": bool(verdict)}
        out.setdefault("view_once", int(ttl_seconds) == 0)
        out.setdefault("ttl_seconds", int(ttl_seconds))
        return out

    @staticmethod
    def parse_ttl_media(msg: dict[str, Any]
                        ) -> dict[str, Any] | None:
        """TTL receive guard: recognise, never persist the
        media reference -- hash-only audit shape."""
        msg = msg or {}
        ttl = msg.get("ttl_seconds")
        media = msg.get("photo") or msg.get("video")
        if ttl is None and not msg.get("view_once"):
            return None
        if not media and not msg.get("view_once"):
            return None
        import hashlib
        ref = str(msg.get("media_ref") or "")
        return {"view_once": bool(msg.get("view_once"))
                or int(ttl or 0) == 0,
                "ttl_seconds": int(ttl or 0),
                "persist_media": False,
                "audit_hash": hashlib.sha256(
                    ref.encode()).hexdigest()[:16] if ref
                else "",
                "message_id": msg.get("message_id")}

    def transcribe_voice(self, chat: Any, message_id: int,
                         voice_ref: str, transcriber, *,
                         edit: bool = False) -> dict[str, Any]:
        """Voice transcription, Devon leg: injected STT,
        labelled transcript edited in or replied. Unbound
        transcriber refuses; native Premium never claimed."""
        if transcriber is None:
            return {"ok": False, "error": (
                "voice transcription needs a bound transcriber")}
        if not str(voice_ref or "").strip():
            return {"ok": False, "error": "voice_ref required"}
        try:
            text = str(transcriber(str(voice_ref))
                       or "").strip()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:300]}
        if not text:
            return {"ok": False, "error": (
                "transcriber returned no text")}
        labelled = f"🎙️ Devon transcript:\n{text}"
        if edit:
            verdict = self._verdict(
                "editMessageText", chat_id=self._chat_id(chat),
                message_id=int(message_id),
                text=labelled[:4096])
        else:
            verdict = self._verdict(
                "sendMessage", chat_id=self._chat_id(chat),
                text=labelled[:4096],
                reply_parameters={"message_id": int(message_id)})
        verdict["transcript"] = text
        verdict["native_premium"] = False
        return verdict

    @staticmethod
    def parse_giveaway_message(msg: dict[str, Any]
                               ) -> dict[str, Any] | None:
        """Native giveaway intake (giveaway / giveaway_created
        / giveaway_winners shapes), recognition only."""
        msg = msg or {}
        for key in ("giveaway_winners", "giveaway_created",
                    "giveaway"):
            payload = msg.get(key)
            if isinstance(payload, dict):
                return {"kind": key,
                        "quantity": payload.get("quantity"),
                        "months": payload.get(
                            "premium_subscription_month_count"),
                        "winners": payload.get("winners") or [],
                        "prize_description": str(payload.get(
                            "prize_description") or ""),
                        "message_id": msg.get("message_id")}
        return None

    def open_giveaway_draw(self, chat: Any, prize: str, *,
                           winners_count: int = 1,
                           seed: str = "") -> dict[str, Any]:
        """Devon giveaway draw, labelled: announcement posts,
        draw state lives on the adapter, close picks winners
        deterministically from the seed (auditable replay)."""
        prize = str(prize or "").strip()
        if not prize:
            return {"ok": False, "error": "giveaway prize empty"}
        if int(winners_count) <= 0:
            return {"ok": False, "error": "winners_count > 0"}
        verdict = self._verdict(
            "sendMessage", chat_id=self._chat_id(chat),
            text=(f"🎁 Devon giveaway: {prize}\n"
                  f"{int(winners_count)} winner(s) — enter "
                  "with /enter")[:4096])
        if not verdict.get("ok"):
            return verdict
        draws = getattr(self, "_giveaway_draws", None)
        if draws is None:
            draws = self._giveaway_draws = {}
        draw_id = f"draw-{len(draws) + 1}"
        draws[draw_id] = {
            "prize": prize, "winners_count": int(winners_count),
            "seed": str(seed or draw_id), "entrants": [],
            "closed": False, "chat_id": self._chat_id(chat)}
        return {"ok": True, "draw_id": draw_id,
                "native_giveaway": False,
                "label": "Devon giveaway draw",
                "message_id": (verdict.get("result") or {}).get(
                    "message_id")}

    def enter_giveaway_draw(self, draw_id: str, user_id: Any
                            ) -> dict[str, Any]:
        draws = getattr(self, "_giveaway_draws", {}) or {}
        draw = draws.get(str(draw_id))
        if draw is None:
            return {"ok": False, "error": "unknown draw"}
        if draw["closed"]:
            return {"ok": False, "error": "draw closed"}
        uid = str(user_id)
        if uid in draw["entrants"]:
            return {"ok": True, "entered": False,
                    "reason": "already entered",
                    "entrants": len(draw["entrants"])}
        draw["entrants"].append(uid)
        return {"ok": True, "entered": True,
                "entrants": len(draw["entrants"])}

    def close_giveaway_draw(self, draw_id: str
                            ) -> dict[str, Any]:
        """Deterministic close: entrants ranked by
        sha256(seed:user) -- anyone can replay the draw."""
        import hashlib
        draws = getattr(self, "_giveaway_draws", {}) or {}
        draw = draws.get(str(draw_id))
        if draw is None:
            return {"ok": False, "error": "unknown draw"}
        if draw["closed"]:
            return {"ok": False, "error": "draw already closed"}
        if not draw["entrants"]:
            return {"ok": False, "error": "no entrants"}
        ranked = sorted(
            draw["entrants"],
            key=lambda u: hashlib.sha256(
                f"{draw['seed']}:{u}".encode()).hexdigest())
        winners = ranked[:draw["winners_count"]]
        draw["closed"] = True
        draw["winners"] = winners
        verdict = self._verdict(
            "sendMessage", chat_id=draw["chat_id"],
            text=(f"🎁 Devon giveaway closed: {draw['prize']}\n"
                  "Winner(s): "
                  + ", ".join(winners))[:4096])
        return {"ok": bool(verdict.get("ok")),
                "winners": winners, "seed": draw["seed"],
                "entrants": len(draw["entrants"]),
                "native_giveaway": False}

    def register_affiliate(self, ref_code: str, *,
                           commission_bps: int = 0
                           ) -> dict[str, Any]:
        """Affiliate attribution ledger (Devon side): ref code
        + commission rate; native program enrollment is the
        named live leg, the ledger precedes enabling."""
        code = str(ref_code or "").strip()
        if not code or not all(
                c.isalnum() or c in "_-" for c in code):
            return {"ok": False, "error": (
                "affiliate ref_code is one word")}
        if not 0 <= int(commission_bps) <= 10000:
            return {"ok": False, "error": (
                "commission_bps is 0..10000")}
        book = getattr(self, "_affiliates", None)
        if book is None:
            book = self._affiliates = {}
        if code in book:
            return {"ok": False, "error": (
                f"affiliate {code!r} already registered")}
        book[code] = {"commission_bps": int(commission_bps),
                      "referrals": [], "stars_revenue": 0,
                      "commission_stars": 0}
        username = str(getattr(self, "_bot_username", "")
                       or "")
        link = (f"https://t.me/{username}?start=ref_{code}"
                if username else "")
        return {"ok": True, "ref_code": code, "link": link,
                "link_proven": bool(link),
                "native_enrollment": "live proof owed"}

    def record_affiliate_referral(self, ref_code: str,
                                  user_id: Any
                                  ) -> dict[str, Any]:
        book = getattr(self, "_affiliates", {}) or {}
        entry = book.get(str(ref_code))
        if entry is None:
            return {"ok": False, "error": "unknown affiliate"}
        uid = str(user_id)
        if uid in entry["referrals"]:
            return {"ok": True, "recorded": False,
                    "reason": "already attributed",
                    "referrals": len(entry["referrals"])}
        entry["referrals"].append(uid)
        return {"ok": True, "recorded": True,
                "referrals": len(entry["referrals"])}

    def record_affiliate_revenue(self, ref_code: str,
                                 stars: int) -> dict[str, Any]:
        book = getattr(self, "_affiliates", {}) or {}
        entry = book.get(str(ref_code))
        if entry is None:
            return {"ok": False, "error": "unknown affiliate"}
        if int(stars) <= 0:
            return {"ok": False, "error": "stars > 0"}
        entry["stars_revenue"] += int(stars)
        entry["commission_stars"] = (
            entry["stars_revenue"]
            * entry["commission_bps"] // 10000)
        return {"ok": True, "ref_code": str(ref_code),
                "stars_revenue": entry["stars_revenue"],
                "commission_stars": entry["commission_stars"],
                "referrals": len(entry["referrals"])}

    REWRITE_STYLES = ("formal", "casual", "shorter", "longer",
                      "fix_grammar", "friendly", "professional")

    def rewrite_message(self, chat: Any, message_id: int,
                        text: str, style: str, rewriter, *,
                        edit: bool = True) -> dict[str, Any]:
        """AI editor, Devon leg: injected rewriter, style
        validated, output labelled Devon rewrite -- never
        passed off as Telegram's native AI editor."""
        style = str(style or "").strip().lower()
        if style not in self.REWRITE_STYLES:
            return {"ok": False, "error": (
                f"rewrite style is one of {self.REWRITE_STYLES}")}
        if rewriter is None:
            return {"ok": False, "error": (
                "AI editor needs a bound rewriter (LLM leg)")}
        source = str(text or "").strip()
        if not source:
            return {"ok": False, "error": "nothing to rewrite"}
        try:
            out = str(rewriter(source, style) or "").strip()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:300]}
        if not out:
            return {"ok": False, "error": (
                "rewriter returned no text")}
        labelled = f"{out}\n\n— Devon rewrite ({style})"
        if edit:
            verdict = self._verdict(
                "editMessageText", chat_id=self._chat_id(chat),
                message_id=int(message_id),
                text=labelled[:4096])
        else:
            verdict = self._verdict(
                "sendMessage", chat_id=self._chat_id(chat),
                text=labelled[:4096],
                reply_parameters={"message_id": int(message_id)})
        verdict["rewrite"] = out
        verdict["native_ai_editor"] = False
        return verdict

    def health(self) -> dict[str, Any]:
        info = super().health()
        info["bot_username"] = self._bot_username
        info["last_poll_ok_age_s"] = (
            None if self._last_poll_ok_at is None
            else round(time.time() - self._last_poll_ok_at, 1))
        info["last_getme_ok_age_s"] = (
            None if self._last_getme_ok_at is None
            else round(time.time() - self._last_getme_ok_at, 1))
        if self._last_getme_error:
            info["last_getme_error"] = self._last_getme_error
        return info

    def probe_get_me(self) -> tuple[bool, str]:
        """One getMe round-trip as a reachability probe.

        The Bot API's own answer for this token — independent of
        the poll loop, so a wedged loop and a dead token read
        differently. Never raises: (False, reason) is the failure.
        Reasons classify the failure so the down-detector can tell
        a revoked token (``token_invalid`` — the bot cannot come
        back without a config fix) from a stolen poll loop
        (``conflict_409``) from the network being down
        (``unreachable``).
        """
        try:
            me = self._api("getMe")
        except Exception as exc:  # noqa: BLE001 - probe never raises
            text = str(exc)
            lowered = text.lower()
            if "unauthorized" in lowered or "401" in lowered:
                reason = "token_invalid"
            elif "conflict" in lowered or "409" in lowered:
                reason = "conflict_409"
            elif ("timed out" in lowered or "timeout" in lowered
                  or "unreachable" in lowered
                  or "connection" in lowered
                  or "name or service not known" in lowered
                  or "temporary failure" in lowered):
                reason = "unreachable"
            else:
                reason = f"api_error: {text[:120]}"
            self._last_getme_error = reason
            return False, reason
        username = ""
        try:
            username = str(me.get("username", "") or "")
        except Exception:  # noqa: BLE001 - a weird payload is still a success
            pass
        self._last_getme_ok_at = time.time()
        self._last_getme_error = ""
        return True, f"getMe ok (@{username})" if username else "getMe ok"

    def _activity_ok(self) -> tuple[bool, str]:
        """Liveness: a successful getUpdates must land regularly.

        Long-poll returns at worst every ``poll_timeout`` seconds
        (empty batch still counts — it proves the loop is alive and
        the Bot API answers). A stale last-poll means the loop is
        wedged or the API is unreachable, even with a live thread.
        """
        last = self._last_poll_ok_at
        if last is None:
            return True, "polling, no poll completed yet"
        stale_after = max(3.0 * float(self.poll_timeout or 30), 120.0)
        age = time.time() - last
        if age > stale_after:
            return False, f"last successful poll {age:.0f}s ago"
        return True, "polling"
