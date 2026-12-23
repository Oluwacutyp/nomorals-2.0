"""Total recall: Devon remembers literally everything, everywhere.

Before this module (measured 2026-12-11, seeded multi-surface harness):
1/10 retrieval hit@5. The conversation log existed and the brain
persisted turns it processed (own-message echoes, channel posts,
quiet group messages included), but:

* ``messages_fts`` was created by a migration and never populated or
  searched — the log was write-only;
* memory extraction mined only owner turns that reached generation,
  so group/channel/userbot/other-people content never became memory;
* runtime early-return paths (commands, games, muted chats) skipped
  brain persistence entirely;
* no surface could search conversations across chats.

Total recall fixes ingestion at the one choke point every surface
shares — ``ChatGateway._on_inbound`` (Telegram bot, Telegram userbot
on the owner's own account, WhatsApp, Discord, … all start their
adapters with it) — writing each message into the canonical
ConversationLog plus a ``message_index`` side table (platform, kind,
sender, platform message id for dedupe, sharing scope) and the
``messages_fts`` index. The brain's own persist dedupes against the
gateway stamp, so nothing double-writes.

Retrieval is unified: memories + conversation messages, per-chat
context models (extending ``partner.chat_profile``) plus cross-chat
drawing that is natural by default — provenance is recorded always
and narrated only when ``total_recall_provenance_mode="always"`` or
asked for explicitly.

All controls are user-configurable options (MemorySettings):
ingest mode everything|owner-only|no-channels|no-groups|
addressed-only|off, cross-chat unified|per-chat-only, provenance
silent|always|never, per-chat exclude + unshared lists, retention
days (0 = unlimited, the default).
"""

from __future__ import annotations

import re
import time
from typing import Any

from ..core.ids import new_id
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

INGEST_MODES = ("everything", "owner-only", "no-channels", "no-groups",
                "addressed-only", "off")
CROSS_CHAT_MODES = ("unified", "per-chat-only")
PROVENANCE_MODES = ("silent", "always", "never")

_TOKEN = re.compile(r"[A-Za-z0-9_]+")


def _setting(settings: Any, name: str, default: Any) -> Any:
    mem = getattr(settings, "memory", settings) if settings else None
    return getattr(mem, name, default) if mem is not None else default


def _mode(settings: Any, name: str, default: str, allowed: tuple) -> str:
    val = str(_setting(settings, name, default) or default).strip().lower()
    return val if val in allowed else default


def _chat_list(settings: Any, name: str) -> set[str]:
    raw = _setting(settings, name, []) or []
    if isinstance(raw, str):
        raw = [p.strip() for p in raw.split(",")]
    return {str(x).strip() for x in raw if str(x).strip()}


TELEGRAM_FAMILY = ("telegram", "telegram-bot", "telegram-personal")


def canonical_conversation_id(chat: Any) -> str:
    """One conversation identity for the same Telegram group/channel
    seen via bot, personal bot, or userbot (same marked chat id).
    DMs are never unified: bot DM and userbot DM are different
    people/contexts. Other platforms keep their chat key."""
    platform = str(getattr(chat, "platform", "") or "")
    chat_id = str(getattr(chat, "chat_id", "") or "")
    kind = str(getattr(chat, "kind", "") or "")
    thread = str(getattr(chat, "thread_id", "") or "")
    if platform in TELEGRAM_FAMILY and kind in ("group", "channel") \
            and chat_id.startswith("-"):
        base = f"telegram:{chat_id}"
        return f"{base}:{thread}" if thread else base
    return str(getattr(chat, "key", "") or f"{platform}:{chat_id}")


def conversation_keys_for(chat_key: str) -> list[str]:
    """Canonical + legacy family keys for a Telegram group/channel,
    so pre-unification history still reads as one room."""
    platform, _, rest = str(chat_key or "").partition(":")
    if platform not in TELEGRAM_FAMILY or not rest.startswith("-"):
        return [chat_key]
    return [f"{p}:{rest}" for p in TELEGRAM_FAMILY]


def ensure_tables(db: Any) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS message_index (
            row_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            platform TEXT NOT NULL DEFAULT '',
            chat_kind TEXT NOT NULL DEFAULT '',
            chat_title TEXT NOT NULL DEFAULT '',
            sender TEXT NOT NULL DEFAULT '',
            sender_id TEXT NOT NULL DEFAULT '',
            platform_message_id TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT 'user',
            shared INTEGER NOT NULL DEFAULT 1,
            reply_to TEXT NOT NULL DEFAULT '',
            sender_username TEXT NOT NULL DEFAULT '',
            mentioned INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL DEFAULT 0
        )""")
    cols = {r["name"] for r in db.query(
        "PRAGMA table_info(message_index)")}
    for col, ddl in (("reply_to", "TEXT NOT NULL DEFAULT ''"),
                     ("sender_username", "TEXT NOT NULL DEFAULT ''"),
                     ("mentioned", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            db.execute(f"ALTER TABLE message_index ADD COLUMN {col} {ddl}")
    db.execute("CREATE INDEX IF NOT EXISTS idx_message_index_conv "
               "ON message_index(conversation_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_message_index_sender "
               "ON message_index(sender, created_at)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_message_index_dedupe "
               "ON message_index(conversation_id, platform_message_id) "
               "WHERE platform_message_id != ''")
    try:
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts "
                   "USING fts5(content, tokenize='porter unicode61')")
    except Exception:  # noqa: BLE001 - FTS5-less build: LIKE fallback
        _log.debug("messages_fts unavailable", exc_info=True)


def _fts_available(db: Any) -> bool:
    try:
        return db.scalar(
            "SELECT COUNT(*) FROM sqlite_master WHERE name='messages_fts'",
            default=0) > 0
    except Exception:  # noqa: BLE001
        return False


def _index_row(db: Any, row_id: str, content: str) -> None:
    if _fts_available(db):
        # messages_fts is keyed by rowid of messages; store mapping via
        # content rowid lookup — use the messages rowid directly.
        row = db.query_one("SELECT rowid AS rid FROM messages WHERE id = ?",
                           (row_id,))
        if row:
            db.execute("DELETE FROM messages_fts WHERE rowid = ?",
                       (row["rid"],))
            db.execute("INSERT INTO messages_fts(rowid, content) VALUES (?, ?)",
                       (row["rid"], content or ""))


def ingest_message(db: Any, message: Any, *, settings: Any = None,
                   is_owner: bool = False) -> dict[str, Any]:
    """Remember one message from any surface. Never raises.

    Returns {stored, row_id, reason}. Dedupe: same conversation +
    platform message id stores once. Stamps
    ``message.meta['total_recall_row_id']`` so the brain's persist
    skips its duplicate write.
    """
    try:
        return _ingest(db, message, settings=settings, is_owner=is_owner)
    except Exception as exc:  # noqa: BLE001 - remembering never breaks chat
        _log.warning("total recall ingest failed: %s", exc)
        return {"stored": False, "row_id": "", "reason": f"error: {exc}"}


def _ingest(db: Any, message: Any, *, settings: Any,
            is_owner: bool) -> dict[str, Any]:
    if db is None:
        return {"stored": False, "row_id": "", "reason": "no db"}
    if not _setting(settings, "total_recall_enabled", True):
        return {"stored": False, "row_id": "", "reason": "disabled"}
    mode = _mode(settings, "total_recall_ingest_mode", "everything",
                 INGEST_MODES)
    if mode in ("off", "addressed-only"):
        return {"stored": False, "row_id": "", "reason": f"mode:{mode}"}
    chat = message.chat
    key = canonical_conversation_id(chat)
    if key in _chat_list(settings, "total_recall_excluded_chats") or chat.key in _chat_list(settings, "total_recall_excluded_chats"):
        return {"stored": False, "row_id": "", "reason": "excluded chat"}
    kind = str(chat.kind or "dm")
    if mode == "no-channels" and kind == "channel":
        return {"stored": False, "row_id": "", "reason": "mode:no-channels"}
    if mode == "no-groups" and kind == "group":
        return {"stored": False, "row_id": "", "reason": "mode:no-groups"}
    meta = getattr(message, "meta", None) or {}
    own = bool(meta.get("own_message")) or not getattr(
        message, "incoming", True)
    if mode == "owner-only" and not (is_owner or own):
        return {"stored": False, "row_id": "", "reason": "mode:owner-only"}
    # Service feed (joins, leaves, deletes, calls) is not conversation
    # content — but peer_post (another bot's post observed on the
    # owner's account) and status_post (WhatsApp status) ARE content
    # the owner saw, so total recall remembers them too.
    if meta.get("service") and meta.get("service") not in (
            "peer_post", "status_post"):
        return {"stored": False, "row_id": "", "reason": "service feed"}
    text = (message.text or "").strip()
    media = getattr(message, "media", None) or []
    if not text and media:
        kinds = ", ".join(str(getattr(m, "kind", "media")) for m in media)
        text = f"[{kinds}]"
    if not text:
        return {"stored": False, "row_id": "", "reason": "empty"}
    ensure_tables(db)
    platform_mid = str(getattr(message, "message_id", "") or "")
    if platform_mid:
        prior = db.query_one(
            "SELECT row_id FROM message_index WHERE conversation_id = ? "
            "AND platform_message_id = ?", (key, platform_mid))
        if prior:
            message.meta["total_recall_row_id"] = prior["row_id"]
            # An edit redelivers the same platform id with new text:
            # remember what it says now, not only what it first said.
            existing = db.query_one(
                "SELECT content FROM messages WHERE id = ?",
                (prior["row_id"],))
            if existing and (existing["content"] or "") != text:
                db.execute("UPDATE messages SET content = ? WHERE id = ?",
                           (text, prior["row_id"]))
                _index_row(db, prior["row_id"], text)
                return {"stored": True, "row_id": prior["row_id"],
                        "reason": "edited"}
            return {"stored": False, "row_id": prior["row_id"],
                    "reason": "duplicate"}
    sender = "__owner__" if meta.get("own_message") else (
        message.sender or "")
    shared = 0 if key in _chat_list(
        settings, "total_recall_unshared_chats") or chat.key in _chat_list(
        settings, "total_recall_unshared_chats") else 1
    now = float(getattr(message, "ts", 0) or time.time())
    row_id = new_id()
    from ..storage.conversations import ConversationLog
    log = ConversationLog(db)
    with log.transaction():
        log.ensure_conversation(
            key, title=chat.title or chat.peer or chat.chat_id,
            agent="partner", channel=chat.platform, now=now)
        log.append_message(row_id=row_id, conversation_id=key, role="user",
                           content=text, name=sender, created_at=now)
        db.execute(
            "INSERT OR IGNORE INTO message_index (row_id, conversation_id,"
            " platform, chat_kind, chat_title, sender, sender_id,"
            " platform_message_id, role, shared, reply_to,"
            " sender_username, mentioned, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'user', ?, ?, ?, ?, ?)",
            (row_id, key, chat.platform, kind,
             chat.title or chat.peer or "", sender,
             str(getattr(message, "sender_id", "") or ""),
             platform_mid, shared,
             str(getattr(message, "reply_to", "") or
                 meta.get("reply_to") or ""),
             str(getattr(message, "sender_username", "") or
                 meta.get("sender_username") or "").lstrip("@"),
             1 if getattr(message, "mentioned", False) or
             meta.get("mentioned") else 0, now))
    _index_row(db, row_id, text)
    message.meta["total_recall_row_id"] = row_id
    message.meta["_inbound_row_id"] = row_id
    return {"stored": True, "row_id": row_id, "reason": ""}


def log_outbound(db: Any, chat: Any, text: str, *,
                 platform_message_id: str = "", reply_to: str = "",
                 settings: Any = None) -> dict[str, Any]:
    """Log a Devon send (non-brain: commands/games/system) into the
    same history the brain reads, deduped by platform message id.
    Never raises."""
    try:
        if db is None or not str(text or "").strip():
            return {"stored": False, "row_id": "", "reason": "empty"}
        if not _setting(settings, "total_recall_enabled", True):
            return {"stored": False, "row_id": "", "reason": "disabled"}
        ensure_tables(db)
        key = canonical_conversation_id(chat)
        mid = str(platform_message_id or "")
        if mid:
            prior = db.query_one(
                "SELECT row_id FROM message_index WHERE "
                "conversation_id = ? AND platform_message_id = ?",
                (key, mid))
            if prior:
                return {"stored": False, "row_id": prior["row_id"],
                        "reason": "duplicate"}
        now = time.time()
        row_id = new_id()
        from ..storage.conversations import ConversationLog
        log = ConversationLog(db)
        with log.transaction():
            log.ensure_conversation(
                key, title=getattr(chat, "title", "") or
                getattr(chat, "peer", "") or getattr(chat, "chat_id", ""),
                agent="partner", channel=getattr(chat, "platform", ""),
                now=now)
            log.append_message(row_id=row_id, conversation_id=key,
                               role="assistant", content=str(text),
                               name="", created_at=now)
            db.execute(
                "INSERT OR IGNORE INTO message_index (row_id,"
                " conversation_id, platform, chat_kind, chat_title,"
                " sender, sender_id, platform_message_id, role, shared,"
                " reply_to, sender_username, mentioned, created_at)"
                " VALUES (?, ?, ?, ?, ?, '', '', ?, 'assistant', 1, ?,"
                " '', 0, ?)",
                (row_id, key, getattr(chat, "platform", ""),
                 str(getattr(chat, "kind", "") or ""),
                 getattr(chat, "title", "") or "", mid,
                 str(reply_to or ""), now))
        _index_row(db, row_id, str(text))
        return {"stored": True, "row_id": row_id, "reason": ""}
    except Exception as exc:  # noqa: BLE001
        _log.warning("total recall outbound log failed: %s", exc)
        return {"stored": False, "row_id": "", "reason": f"error: {exc}"}


def index_conversations(db: Any, *, settings: Any = None,
                        limit: int = 0) -> dict[str, Any]:
    """Backfill message_index + messages_fts from the existing log.

    Idempotent; limit 0 = unlimited (default). This is what makes
    everything Devon already logged searchable.
    """
    ensure_tables(db)
    unshared = _chat_list(settings, "total_recall_unshared_chats")
    rows = db.query(
        "SELECT m.id, m.conversation_id, m.role, m.content, m.name,"
        " m.created_at, c.channel, c.title FROM messages m"
        " LEFT JOIN conversations c ON c.id = m.conversation_id"
        " WHERE m.id NOT IN (SELECT row_id FROM message_index)"
        " ORDER BY m.created_at" + (f" LIMIT {int(limit)}" if limit else ""))
    indexed = 0
    for r in rows:
        conv = r["conversation_id"] or ""
        platform = (r.get("channel") or conv.split(":")[0])
        db.execute(
            "INSERT OR IGNORE INTO message_index (row_id, conversation_id,"
            " platform, chat_kind, chat_title, sender, sender_id,"
            " platform_message_id, role, shared, created_at)"
            " VALUES (?, ?, ?, '', ?, ?, '', '', ?, ?, ?)",
            (r["id"], conv, platform, r.get("title") or "",
             r.get("name") or "", r.get("role") or "user",
             0 if conv in unshared else 1, r.get("created_at") or 0))
        _index_row(db, r["id"], r.get("content") or "")
        indexed += 1
    total = db.scalar("SELECT COUNT(*) FROM message_index", default=0)
    return {"indexed": indexed, "total_indexed": total}


def _fts_query(query: str) -> str:
    tokens = _TOKEN.findall(query or "")
    return " OR ".join(f'"{t}"' for t in tokens)


def search_conversations(db: Any, query: str, *, settings: Any = None,
                         limit: int = 20, chat_key: str = "",
                         person: str = "", platform: str = "",
                         kind: str = "", since: float = 0,
                         until: float = 0, exclude_chat: str = "",
                         cross_chat: bool = True) -> dict[str, Any]:
    """Search every remembered conversation. limit 0 = unlimited.

    Cross-chat sharing rules apply when ``cross_chat`` (drawing from
    other chats): unshared chats only surface for their own chat.
    """
    ensure_tables(db)
    index_conversations(db, settings=settings)
    clauses = ["1=1"]
    params: list[Any] = []
    if chat_key:
        clauses.append("i.conversation_id = ?"); params.append(chat_key)
    if exclude_chat:
        clauses.append("i.conversation_id != ?"); params.append(exclude_chat)
    if person:
        clauses.append("(i.sender LIKE ? OR i.sender_id = ?)")
        params += [f"%{person}%", person]
    if platform:
        clauses.append("i.platform = ?"); params.append(platform)
    if kind:
        clauses.append("i.chat_kind = ?"); params.append(kind)
    if since:
        clauses.append("m.created_at >= ?"); params.append(since)
    if until:
        clauses.append("m.created_at <= ?"); params.append(until)
    if cross_chat and not chat_key:
        # unshared chats are remembered for themselves only
        clauses.append("(i.shared = 1 OR i.conversation_id = ?)")
        params.append(exclude_chat or "")
    where = " AND ".join(clauses)
    lim = f" LIMIT {int(limit)}" if limit else ""
    rows: list[dict[str, Any]] = []
    fts_q = _fts_query(query)
    if fts_q and _fts_available(db):
        try:
            rows = db.query(
                "SELECT m.id, m.conversation_id, m.role, m.content, m.name,"
                " m.created_at, i.platform, i.chat_kind, i.chat_title,"
                " i.sender, i.reply_to, i.sender_username, i.mentioned, bm25(messages_fts) AS rank"
                " FROM messages_fts JOIN messages m"
                " ON m.rowid = messages_fts.rowid"
                " LEFT JOIN message_index i ON i.row_id = m.id"
                f" WHERE messages_fts MATCH ? AND {where}"
                f" ORDER BY rank, m.created_at DESC{lim}",
                [fts_q, *params])
        except Exception:  # noqa: BLE001 - fall through to LIKE
            rows = []
    if not rows and query.strip():
        tokens = _TOKEN.findall(query)
        if tokens:
            like = " OR ".join("m.content LIKE ?" for _ in tokens)
            rows = db.query(
                "SELECT m.id, m.conversation_id, m.role, m.content, m.name,"
                " m.created_at, i.platform, i.chat_kind, i.chat_title,"
                " i.sender, i.reply_to, i.sender_username, i.mentioned, 0 AS rank FROM messages m"
                " LEFT JOIN message_index i ON i.row_id = m.id"
                f" WHERE ({like}) AND {where}"
                f" ORDER BY m.created_at DESC{lim}",
                [*[f"%{t}%" for t in tokens], *params])
    out = []
    for r in rows:
        out.append({
            "id": r["id"], "conversation_id": r["conversation_id"],
            "chat_title": r.get("chat_title") or "",
            "platform": r.get("platform") or "",
            "chat_kind": r.get("chat_kind") or "",
            "sender": r.get("sender") or r.get("name") or "",
            "reply_to": r.get("reply_to") or "",
            "sender_username": r.get("sender_username") or "",
            "mentioned": bool(r.get("mentioned")),
            "role": r.get("role") or "",
            "content": r.get("content") or "",
            "created_at": r.get("created_at") or 0,
            "rank": r.get("rank") or 0,
        })
    return {"query": query, "messages": out, "count": len(out)}


def conversation_thread(db: Any, chat_key: str, *, limit: int = 50,
                        around_id: str = "") -> dict[str, Any]:
    """One chat's thread (its own context), oldest first."""
    ensure_tables(db)
    from ..storage.conversations import ConversationLog
    rows = ConversationLog(db).messages_for(chat_key)
    if around_id:
        idx = next((i for i, r in enumerate(rows)
                    if r["id"] == around_id), None)
        if idx is not None and limit:
            half = max(1, limit // 2)
            rows = rows[max(0, idx - half):idx + half + 1]
    elif limit:
        rows = rows[-limit:]
    conv = ConversationLog(db).get_conversation(chat_key) or {}
    return {"chat_key": chat_key, "title": conv.get("title") or "",
            "platform": conv.get("channel") or "",
            "messages": [{"id": r["id"], "role": r["role"],
                          "sender": r.get("name") or "",
                          "content": r.get("content") or "",
                          "created_at": r.get("created_at") or 0}
                         for r in rows],
            "count": len(rows)}


def chats_overview(db: Any, *, settings: Any = None,
                   limit: int = 0) -> dict[str, Any]:
    """Every chat Devon remembers, with per-chat context summary."""
    ensure_tables(db)
    index_conversations(db, settings=settings)
    rows = db.query(
        "SELECT i.conversation_id, i.platform, i.chat_kind, i.chat_title,"
        " COUNT(*) AS n, MAX(i.created_at) AS last_at,"
        " MIN(i.created_at) AS first_at, MAX(i.shared) AS shared"
        " FROM message_index i GROUP BY i.conversation_id"
        " ORDER BY last_at DESC" + (f" LIMIT {int(limit)}" if limit else ""))
    chats = []
    for r in rows:
        people = db.query(
            "SELECT sender, COUNT(*) AS n FROM message_index"
            " WHERE conversation_id = ? AND sender != ''"
            " GROUP BY sender ORDER BY n DESC LIMIT 8",
            (r["conversation_id"],))
        chats.append({
            "chat_key": r["conversation_id"], "platform": r["platform"],
            "kind": r["chat_kind"], "title": r["chat_title"],
            "messages": r["n"], "first_at": r["first_at"],
            "last_at": r["last_at"], "shared": bool(r["shared"]),
            "people": [{"name": p["sender"], "messages": p["n"]}
                       for p in people],
        })
    return {"chats": chats, "count": len(chats),
            "total_messages": sum(c["messages"] for c in chats)}


def chat_context(db: Any, chat_key: str, *, settings: Any = None) -> dict:
    """Per-chat context model: profile + people + recent + sharing."""
    ensure_tables(db)
    index_conversations(db, settings=settings)
    profile: dict[str, Any] = {}
    try:
        from ..partner.chat_profile import get_profile, refresh_profile
        profile = refresh_profile(db, chat_key) or get_profile(db, chat_key)
    except Exception:  # noqa: BLE001
        profile = {}
    overview = [c for c in chats_overview(db, settings=settings)["chats"]
                if c["chat_key"] == chat_key]
    thread = conversation_thread(db, chat_key, limit=10)
    return {"chat_key": chat_key, "profile": profile,
            "overview": overview[0] if overview else {},
            "recent": thread["messages"]}


def unified_recall(manager: Any, query: str, *, limit: int = 10,
                   current_chat: str = "", settings: Any = None,
                   person: str = "", since: float = 0,
                   scope: str = "") -> dict[str, Any]:
    """Memories + conversations merged — what Devon draws on anywhere.

    Natural by default: ``context_lines`` carry the remembered content
    without narrating provenance unless provenance_mode=always.
    Provenance is always present in the structured result.

    Wave 16 convergence: this is the manager's ``total`` recall
    *strategy*, a scope-checked query mode — not a parallel recall
    truth. ``scope`` gates the memory lane through the manager's own
    scope truth, and a ``chat:<key>`` scope also pins the
    conversation lane to that chat, so a scoped caller can never
    draw another space's memories or messages by default. Empty
    scope preserves the historical unified behaviour exactly.
    """
    settings = settings if settings is not None else getattr(
        manager, "memory_settings", None)
    cross = _mode(settings, "total_recall_cross_chat_mode", "unified",
                  CROSS_CHAT_MODES) == "unified"
    prov = _mode(settings, "total_recall_provenance_mode", "silent",
                 PROVENANCE_MODES)
    scope = (scope or "").strip()
    if scope.startswith("chat:") and not current_chat:
        current_chat = scope[5:].strip()
        cross = False  # a chat scope pins both lanes to that chat
    memories = []
    try:
        result = manager.recall(query, limit=limit or 10, scope=scope,
                                origin=f"chat:{current_chat}" if current_chat
                                else "")
        memories = [{"id": r.id, "content": r.content, "kind": r.kind,
                     "origin": r.origin, "source": r.source,
                     "created_at": r.created_at}
                    for r in result.records]
    except Exception:  # noqa: BLE001
        memories = []
    conv = search_conversations(
        manager.db, query, settings=settings, limit=limit,
        person=person, since=since,
        chat_key="" if cross else current_chat,
        exclude_chat="" if cross else "",
        cross_chat=cross)
    messages = conv["messages"]
    lines: list[str] = []
    for m in memories[:limit or None]:
        # "silent" hides provenance only within the current chat: a
        # memory that came from another chat is attributed, so Devon
        # never presents another chat's memory as if it were said
        # here (profile-runtime Track B, item 7).
        origin = (m.get("origin") or "").strip()
        other_chat = ""
        if origin.startswith("chat:"):
            other_chat = origin[5:].strip()
        if prov == "always" and origin:
            lines.append(f"You remember from {origin}: {m['content']}")
        elif (other_chat and other_chat != current_chat):
            lines.append(f"You remember from {other_chat}: {m['content']}")
        else:
            lines.append(f"You remember: {m['content']}")
    for msg in messages:
        if current_chat and msg["conversation_id"] == current_chat:
            continue  # already in this chat's own history
        who = msg["sender"] or "someone"
        if prov == "always":
            lines.append(
                f"You remember from {msg['chat_title'] or msg['conversation_id']}"
                f" ({msg['platform']}): {who} said: {msg['content']}")
        elif prov == "silent":
            # Every message here is from a different chat (the
            # current chat was skipped above), so silent still
            # attributes — silent only within the same chat.
            lines.append(
                f"You remember from {msg['chat_title'] or msg['conversation_id']}"
                f" ({msg['platform']}): {who} said: {msg['content']}")
    cap = limit if limit else len(lines)
    return {"query": query, "memories": memories, "messages": messages,
            "context_lines": lines[:cap], "cross_chat": cross,
            "provenance_mode": prov, "strategy": "total",
            "scope": scope}


def purge_expired(db: Any, *, settings: Any = None) -> dict[str, Any]:
    """Retention: unlimited by default; only purges when configured."""
    days = float(_setting(settings, "total_recall_retention_days", 0) or 0)
    if days <= 0:
        return {"purged": 0, "retention_days": 0}
    ensure_tables(db)
    cutoff = time.time() - days * 86400
    old = db.query("SELECT id FROM messages WHERE created_at < ?",
                   (cutoff,))
    for r in old:
        if _fts_available(db):
            row = db.query_one(
                "SELECT rowid AS rid FROM messages WHERE id = ?", (r["id"],))
            if row:
                db.execute("DELETE FROM messages_fts WHERE rowid = ?",
                           (row["rid"],))
        db.execute("DELETE FROM message_index WHERE row_id = ?", (r["id"],))
        db.execute("DELETE FROM messages WHERE id = ?", (r["id"],))
    return {"purged": len(old), "retention_days": days}
