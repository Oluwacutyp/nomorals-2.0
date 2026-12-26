"""Per-chat theme state + history in sqlite (wave 25).

Keyed by (tenant_id, chat_id): tenants cannot see or undo each
other's themes.  Every applied change appends a history row; undo
re-applies the previous setting as a *new* history entry (history is
never rewritten), and clear is itself a recorded setting.

Attempts (sent / refused / failed, with the preflight
checklist) are recorded separately so .themecheck can
report the last outcome honestly without phantom state.

The stored JSON includes the custom-image mediaKey (base64) because
undo must re-send the descriptor.  That makes the DB file secret
material: it is created 0600 where the OS allows, and the key never
appears in logs/replies/describe() output.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any
from pathlib import Path

from .models import ChatRef, NotFoundError, ThemeError, ThemeSetting

_SCHEMA = """
CREATE TABLE IF NOT EXISTS theme_state (
    tenant_id TEXT NOT NULL,
    chat_id   TEXT NOT NULL,
    kind      TEXT NOT NULL,
    setting   TEXT NOT NULL,
    actor_id  TEXT NOT NULL,
    updated_ms INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, chat_id)
);
CREATE TABLE IF NOT EXISTS theme_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    chat_id   TEXT NOT NULL,
    action    TEXT NOT NULL,
    setting   TEXT NOT NULL,
    actor_id  TEXT NOT NULL,
    receipt   TEXT,
    created_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS theme_history_chat
    ON theme_history (tenant_id, chat_id, id);
CREATE TABLE IF NOT EXISTS theme_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    chat_id   TEXT NOT NULL,
    action    TEXT NOT NULL,
    outcome   TEXT NOT NULL,
    verification_state TEXT,
    route     TEXT,
    actor_id  TEXT,
    sender_id TEXT,
    detail    TEXT NOT NULL DEFAULT '',
    checklist TEXT NOT NULL DEFAULT '{}',
    created_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS theme_attempts_chat
    ON theme_attempts (tenant_id, chat_id, id);
"""


@dataclass
class AttemptEntry:
    """One apply attempt, whatever its outcome.  Attempts are the
    honest record behind .themecheck: a refused or discard-risk send
    shows up here even though it never touches state/history."""

    id: int
    action: str
    outcome: str   # sent | refused-discard-predicted | refused-route |
                   # refused-actor | transport-failed
    verification_state: str | None  # sent-unverified[/discarded-risk]
    route: str | None
    actor_id: str | None
    sender_id: str | None
    detail: str
    checklist: dict[str, Any]
    created_ms: int


@dataclass
class HistoryEntry:
    id: int
    action: str            # set | clear | undo
    setting: ThemeSetting
    actor_id: str
    receipt: str | None
    created_ms: int


class ThemeStore:
    def __init__(self, home: str | Path | None = None) -> None:
        raw = str(home).strip() if home is not None else (
            (os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip())
        base = Path(raw).expanduser() if raw else Path.home() / ".nomorals"
        self.dir = base / "themes"
        if base.is_symlink() or self.dir.is_symlink() or (
                self.dir / "themes.db").is_symlink():
            raise ThemeError("themes store must not be a symlink")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "themes.db"
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def current(self, chat: ChatRef) -> ThemeSetting | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT setting FROM theme_state "
                "WHERE tenant_id=? AND chat_id=?",
                (chat.tenant_id, chat.chat_id)).fetchone()
        if not row:
            return None
        try:
            return ThemeSetting.from_dict(json.loads(row[0]))
        except (ValueError, KeyError, TypeError, ThemeError) as exc:
            raise ThemeError(
                "themes record for this chat is damaged; quarantined "
                "by name, refusing to empty it") from exc

    def record(self, chat: ChatRef, setting: ThemeSetting, *,
               action: str, actor_id: str,
               receipt: str | None = None) -> HistoryEntry:
        """Append history + replace current state, atomically."""
        now = int(time.time() * 1000)
        blob = json.dumps(setting.to_dict())
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO theme_history "
                "(tenant_id, chat_id, action, setting, actor_id, receipt,"
                " created_ms) VALUES (?,?,?,?,?,?,?)",
                (chat.tenant_id, chat.chat_id, action, blob, actor_id,
                 receipt, now))
            self._conn.execute(
                "INSERT INTO theme_state "
                "(tenant_id, chat_id, kind, setting, actor_id, updated_ms) "
                "VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(tenant_id, chat_id) DO UPDATE SET "
                "kind=excluded.kind, setting=excluded.setting, "
                "actor_id=excluded.actor_id, updated_ms=excluded.updated_ms",
                (chat.tenant_id, chat.chat_id, chat.kind.value, blob,
                 actor_id, now))
            entry_id = cur.lastrowid
        return HistoryEntry(entry_id, action, setting, actor_id, receipt, now)

    def history(self, chat: ChatRef, limit: int = 20) -> list[HistoryEntry]:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ThemeError("history limit must be an integer")
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, action, setting, actor_id, receipt, created_ms "
                "FROM theme_history WHERE tenant_id=? AND chat_id=? "
                "ORDER BY id DESC LIMIT ?",
                (chat.tenant_id, chat.chat_id, max(1, limit))).fetchall()
        try:
            return [HistoryEntry(r[0], r[1],
                                 ThemeSetting.from_dict(json.loads(r[2])),
                                 r[3], r[4], r[5]) for r in rows]
        except (ValueError, KeyError, TypeError, ThemeError) as exc:
            raise ThemeError(
                "themes record for this chat is damaged; quarantined "
                "by name, refusing to empty it") from exc

    def record_attempt(self, chat: ChatRef, *, action: str,
                       outcome: str,
                       verification_state: str | None = None,
                       route: str | None = None,
                       actor_id: str | None = None,
                       sender_id: str | None = None,
                       detail: str = "",
                       checklist: dict[str, Any] | None = None,
                       ) -> AttemptEntry:
        now = int(time.time() * 1000)
        blob = json.dumps(checklist or {})
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO theme_attempts (tenant_id, chat_id, "
                "action, outcome, verification_state, route, "
                "actor_id, sender_id, detail, checklist, created_ms) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (chat.tenant_id, chat.chat_id, action, outcome,
                 verification_state, route, actor_id, sender_id,
                 detail, blob, now))
            entry_id = cur.lastrowid
        return AttemptEntry(entry_id, action, outcome,
                            verification_state, route, actor_id,
                            sender_id, detail, checklist or {}, now)

    def last_attempt(self, chat: ChatRef) -> AttemptEntry | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, action, outcome, verification_state, "
                "route, actor_id, sender_id, detail, checklist, "
                "created_ms FROM theme_attempts "
                "WHERE tenant_id=? AND chat_id=? ORDER BY id DESC "
                "LIMIT 1", (chat.tenant_id, chat.chat_id)).fetchone()
        if row is None:
            return None
        return AttemptEntry(row[0], row[1], row[2], row[3], row[4],
                            row[5], row[6], row[7],
                            json.loads(row[8] or "{}"), row[9])

    def previous(self, chat: ChatRef) -> ThemeSetting:
        """The setting before the current one (undo target).

        Undoing the first-ever change means clearing.  With no history
        at all there is nothing to undo."""
        entries = self.history(chat, limit=2)
        if not entries:
            raise NotFoundError(
                "no theme history for this chat; nothing to undo")
        if len(entries) == 1:
            return ThemeSetting.clear()
        return entries[1].setting
