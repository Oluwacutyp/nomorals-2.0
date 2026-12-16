"""Chat targeting by human reference (register #30).

Owner-facing commands that act on a chat (``/chatmode`` first)
used to demand the full raw chat key — ``whatsapp:<jid>`` — as
their target.  Nobody should have to paste a JID.  A target may
now be given the way a human names a chat:

1. nothing / ``this`` / ``here`` — the chat the command was sent in;
2. a full chat key (``platform:chat_id``) — the original form,
   still accepted verbatim;
3. a phone number (``+234 801 234 5678`` or bare digits) — that
   person's WhatsApp DM.  From a Telegram-family chat a bare
   numeric id is that chat's platform id instead (a number means
   different things on different networks; the reply always names
   the key it resolved to, so a surprise is visible, never silent);
4. a chat or group NAME — resolved against every name source
   Devon has: the title index (every chat title she has seen,
   recorded from live traffic), the current chat's own title, and
   any adapter that can list its chats/groups (WhatsApp's bridge
   lists both).  An exact title match wins; otherwise a unique
   substring match resolves.  Several matches are REPORTED as
   candidates — never guessed between.

Resolution is honest on exhaustion: when nothing matches, the
result names every form that was tried, so the caller can answer
in one plain line instead of a generic usage scold.

The title index is a hint store, not an authority: a chat renamed
since its last seen title resolves by its new name as soon as a
message from it is seen again (the runtime records titles on
intake, only when they change).
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from ..core.limits import register_cap

__all__ = [
    "ChatTargetResolution",
    "note_chat_title",
    "chat_title_index",
    "resolve_chat_target",
]

#: Platform tokens a full chat key may start with. A "name" that
#: merely contains a colon (a clock time, a ratio) must not be
#: mistaken for a key — only these prefixes take the key path.
_KEY_PLATFORMS = frozenset({
    "telegram", "telegram-bot", "telegram-personal", "whatsapp",
    "discord", "local", "web", "webhook", "sms",
})

_PHONE_RE = re.compile(r"^\+?[\d][\d\s\-()]{5,}$")
_TELEGRAM_ID_RE = re.compile(r"^-?\d{5,}$")


@dataclass
class ChatTargetResolution:
    """The outcome of resolving one human target reference."""

    #: The resolved chat key, or "" when unresolved.
    key: str = ""
    #: The matched chat's title, when the name path found it.
    title: str = ""
    #: (key, title) pairs when the name matched several chats.
    candidates: list[tuple[str, str]] = field(default_factory=list)
    #: Every form/path tried, in order — the exhaustion report.
    tried: list[str] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return bool(self.key)

    @property
    def ambiguous(self) -> bool:
        return not self.key and len(self.candidates) > 1

    def describe(self, raw: str) -> str:
        """One plain line for the unresolved/ambiguous cases."""
        if self.ambiguous:
            lines = [f"{raw!r} matches more than one chat — "
                     "which one did you mean?"]
            for key, title in self.candidates[:8]:
                lines.append(f"  {title} — {key}" if title else f"  {key}")
            lines.append("use the full key to pick one.")
            return "\n".join(lines)
        tried = "; ".join(self.tried) if self.tried else "nothing"
        return (f"no chat matches {raw!r} — I tried: {tried}. "
                "A full key (platform:chat_id), a phone number, or "
                "the chat's name all work.")


# ── the title index ────────────────────────────────────────────────────────

#: Read-your-writes overlay cap, same reasoning as the card
#: store's: a noted title stays in the overlay until a read
#: confirms the durable row caught up. Registered cap (slice 31);
#: 0 = never evict overlay entries on size.
_TITLE_OVERLAY_CAP = register_cap(
    "NM_PARTNER_TITLE_OVERLAY_CAP", 2048, area="partner",
    what="most pending title notes kept in the partner overlay (0 = unlimited)")


def _title_overlay(db: Any) -> dict[str, tuple[str, float]]:
    """Pending title notes for ``db`` — notes handed to the writer
    actor that reads must see before the durable row lands.
    Stored on the db object so each database carries its own
    overlay and a fresh db starts empty. A db that cannot carry
    attributes yields a throwaway dict (no overlay — the durable
    write still lands via the actor, reads may lag until it does).
    """
    overlay = getattr(db, "_chat_title_overlay", None)
    if isinstance(overlay, dict):
        return overlay
    overlay = {}
    with suppress(Exception):
        db._chat_title_overlay = overlay
    return overlay


def _ensure_index(db: Any) -> None:
    """Ensure the title-index table exists — once per db, off the
    synchronous path.

    The DDL used to run through ``db.execute`` on EVERY titled
    message, so a held DB writer made every inbound message burn
    the full write-lock timeout (30s) here before the reply path
    even started. The table is a best-effort hint store: the DDL
    goes through the write agents's fire-and-forget hand-off
    (``submit``) when one exists, and is only ever enqueued once
    per db — a later read that lands before the DDL applies just
    reads as "no title yet", which the callers already treat as
    "skip this message". Fakes without ``submit`` keep the old
    synchronous DDL.
    """
    if getattr(db, "_chat_title_index_ensured", False) is True:
        return
    ddl = (
        """CREATE TABLE IF NOT EXISTS chat_title_index (
            chat_key TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL DEFAULT 0
        )"""
    )
    submit = getattr(db, "submit", None)
    if submit is not None:
        submit(ddl)
    else:
        db.execute(ddl)
    # fakes may not allow attributes
    with suppress(Exception):
        db._chat_title_index_ensured = True


def note_chat_title(db: Any, chat: Any) -> None:
    """Record one chat's title from live traffic.

    Called on message intake with the message's ChatRef. Writes
    only when the title is non-empty AND differs from the stored
    one (one indexed read per titled message, a write only on
    change). Best-effort: never raises — a title hint must not be
    able to break intake.
    """
    if db is None or chat is None:
        return
    title = str(getattr(chat, "title", "") or "").strip()
    key = str(getattr(chat, "key", "") or "").strip()
    if not title or not key:
        return
    try:
        _ensure_index(db)
        overlay = _title_overlay(db)
        noted = overlay.get(key)
        if noted is not None and noted[0] == title:
            return
        try:
            row = db.query_one(
                "SELECT title FROM chat_title_index WHERE chat_key = ?",
                (key,))
        except Exception:
            # the DDL may still be queued behind the writer
            # actor, so the read cannot answer yet — proceed to
            # the write (queued after the DDL, so it lands) rather
            # than dropping the note
            row = None
        if row is not None and str(row.get("title") or "") == title:
            return
        now = time.time()
        # Fire-and-forget: the title hint needs no result, and a
        # synchronous write here would burn the full write-lock
        # timeout on every title change while the writer is held.
        # The note goes into the read-your-writes overlay so the
        # very next resolution sees it before the durable row
        # lands — a title noted and then named in the same turn
        # must resolve.
        submit = getattr(db, "submit", None)
        if submit is not None:
            submit(
                "INSERT OR REPLACE INTO chat_title_index "
                "(chat_key, title, updated_at) VALUES (?, ?, ?)",
                (key, title, now))
        else:
            db.execute(
                "INSERT OR REPLACE INTO chat_title_index "
                "(chat_key, title, updated_at) VALUES (?, ?, ?)",
                (key, title, now))
        overlay[key] = (title, now)
        if _TITLE_OVERLAY_CAP and len(overlay) > _TITLE_OVERLAY_CAP:
            oldest = min(overlay, key=lambda k: overlay[k][1])
            del overlay[oldest]
    except Exception:  # noqa: BLE001 - a hint store never breaks intake
        pass


def chat_title_index(db: Any) -> list[tuple[str, str]]:
    """Every (chat_key, title) pair the index holds. Never raises.

    Pending notes (handed to the write agents, durable row not
    yet landed) read back through the overlay: the overlay wins
    while its stamp is at-or-newer than the durable row's, and an
    entry is dropped once the durable row carries the same title
    at the same-or-newer stamp, or a newer stamp from another
    writer — so a note is never invisible to the very next
    resolution, and never overrides a newer durable row.
    """
    if db is None:
        return []
    try:
        _ensure_index(db)
        try:
            rows = db.query(
                "SELECT chat_key, title, updated_at "
                "FROM chat_title_index") or []
        except Exception:  # noqa: BLE001
            rows = []
        merged: dict[str, tuple[str, float]] = {}
        for r in rows:
            title = str(r["title"] or "").strip()
            if title:
                merged[str(r["chat_key"])] = (
                    title, float(r.get("updated_at") or 0))
        overlay = _title_overlay(db)
        for key, (title, stamp) in list(overlay.items()):
            cur = merged.get(key)
            if cur is not None and cur[1] > stamp:
                # durable row is newer — another writer moved on
                with suppress(Exception):
                    del overlay[key]
                continue
            if cur is not None and cur[0] == title \
                    and cur[1] >= stamp:
                # the note landed
                with suppress(Exception):
                    del overlay[key]
                continue
            merged[key] = (title, stamp)
        return [(k, t) for k, (t, _s) in merged.items() if t.strip()]
    except Exception:  # noqa: BLE001
        return []


# ── resolution ─────────────────────────────────────────────────────────────

def _adapter_chat_rows(adapter: Any, platform: str) -> list[tuple[str, str]]:
    """(chat_key, title) rows from an adapter that can list chats.

    Duck-typed on purpose: any adapter exposing ``chats()`` (recent
    chats with titles) or ``groups()`` (groups with subjects)
    contributes its names — WhatsApp's bridge backs both today.
    Failures contribute nothing (the caller reports which sources
    were actually consulted via the tried list only when the
    adapter answered).
    """
    rows: list[tuple[str, str]] = []
    chats = getattr(adapter, "chats", None)
    if callable(chats):
        try:
            for entry in chats() or []:
                cid = str(entry.get("id") or "").strip()
                title = str(entry.get("title") or "").strip()
                if cid:
                    rows.append((f"{platform}:{cid}", title))
        except Exception:  # noqa: BLE001 - a listing is a hint source
            pass
    groups = getattr(adapter, "groups", None)
    if callable(groups):
        try:
            for entry in groups() or []:
                cid = str(entry.get("id") or "").strip()
                title = str(entry.get("subject")
                            or entry.get("title") or "").strip()
                if cid:
                    rows.append((f"{platform}:{cid}", title))
        except Exception:  # noqa: BLE001
            pass
    # A Discord DM has no chat row and no group row: the
    # counterpart's name lives in contacts() (a dm_id + a
    # display name), and without it a DM is unresolvable by
    # name.  The title index still deduplicates by key.
    contacts = getattr(adapter, "contacts", None)
    if callable(contacts):
        try:
            for entry in contacts() or []:
                cid = str(entry.get("dm_id")
                          or entry.get("id") or "").strip()
                title = str(entry.get("name")
                            or entry.get("title") or "").strip()
                if cid:
                    rows.append((f"{platform}:{cid}", title))
        except Exception:  # noqa: BLE001 - a listing is a hint source
            pass
    return rows


def resolve_chat_target(
    raw: str,
    *,
    current_key: str,
    current_title: str = "",
    current_platform: str = "",
    db: Any = None,
    adapters: Iterable[Any] = (),
    platform_scope: str = "",
) -> ChatTargetResolution:
    """Resolve one human chat reference to a chat key.

    See the module docstring for the accepted forms and the
    honesty rules. ``adapters`` are duck-typed chat adapters (for
    name sources); ``db`` backs the title index.  ``platform_scope``
    limits the name and bare-number paths to one platform (a wa:/
    tg:/dc: prefix on the caller's side) — a full key still
    resolves verbatim, whatever the scope."""
    res = ChatTargetResolution()
    text = (raw or "").strip()
    if not text or text.lower() in ("this", "here", "self"):
        res.key = current_key
        res.title = current_title
        return res

    # 2. Full key form — verbatim, exactly as before.
    platform, sep, chat_id = text.partition(":")
    if sep and chat_id.strip() \
            and platform.strip().lower() in _KEY_PLATFORMS:
        res.tried.append("full chat key")
        res.key = f"{platform.strip().lower()}:{chat_id.strip()}"
        return res

    # 3. Numbers: a phone number names a WhatsApp DM; from a
    # Telegram-family chat a bare numeric id names a Telegram chat.
    compact = re.sub(r"[\s\-()]", "", text)
    # a leading "-" is the Telegram supergroup/group sign, not
    # punctuation: compact strips it, so keep it for the id —
    # resolving "-100222333444" as telegram:100222333444 would
    # name a different chat entirely.
    tid = ("-" if text.strip().startswith("-") else "") + compact
    if _PHONE_RE.match(text) and compact.lstrip("+").isdigit() \
            and 7 <= len(compact.lstrip("+")) <= 15:
        if (current_platform or "").lower().startswith("telegram") \
                and _TELEGRAM_ID_RE.match(tid) \
                and not compact.startswith("+"):
            res.tried.append("numeric id → Telegram chat")
            res.key = f"telegram:{tid}"
            return res
        res.tried.append("phone number → WhatsApp DM")
        res.key = f"whatsapp:{compact.lstrip('+')}@s.whatsapp.net"
        return res
    if _TELEGRAM_ID_RE.match(tid) \
            and ((current_platform or "").lower().startswith("telegram")
                 or platform_scope == "telegram"):
        res.tried.append("numeric id → Telegram chat")
        res.key = f"telegram:{tid}"
        return res

    # 4. Name — every source, exact first, then unique substring.
    res.tried.append("chat name")
    sources: list[tuple[str, str]] = []
    if current_title:
        sources.append((current_key, current_title))
    sources.extend(chat_title_index(db))
    for adapter in adapters or ():
        plat = str(getattr(adapter, "name", "") or "").strip()
        if plat:
            sources.extend(_adapter_chat_rows(adapter, plat))
    seen: dict[str, str] = {}
    for key, title in sources:
        if title and key not in seen:
            seen[key] = title
    if platform_scope:
        # the caller's prefix picked a platform: a name living
        # on both must not come back ambiguous.
        seen = {k: t for k, t in seen.items()
                if k.startswith(platform_scope + ":")}
    want = text.lower()
    exact = [(k, t) for k, t in seen.items() if t.lower() == want]
    if len(exact) == 1:
        res.key, res.title = exact[0]
        return res
    if len(exact) > 1:
        res.candidates = exact
        return res
    partial = [(k, t) for k, t in seen.items() if want in t.lower()]
    if len(partial) == 1:
        res.key, res.title = partial[0]
        return res
    if len(partial) > 1:
        res.candidates = partial
        return res
    return res
