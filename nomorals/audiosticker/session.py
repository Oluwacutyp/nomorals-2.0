"""Durable audio-sticker session state machine (sqlite).

Flows (from the snippet's UX, made durable + multi-tenant):
* photo flow:  ``audiosticker`` -> send a photo -> send audio within 60 s
  -> combined sticker is built exactly once.
* video flow:  ``audiosticker`` + a video (or video sent while armed)
  -> auto path: video frames become the sticker, its own audio track
  becomes the sound.  No second input needed.
* cancel anytime; expiry is a real state, not a vanished dict entry.

Sessions are keyed per (tenant, user, chat): a group is its own tenant
surface, strangers never share a pending session, and completion is
exactly-once via a compare-and-swap state transition inside one sqlite
transaction (duplicate audio deliveries cannot double-build).
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

PENDING_AUDIO_WINDOW_S = 60.0
ARMED_WINDOW_S = 120.0


class SessionState(Enum):
    ARMED = "armed"                    # waiting for photo or video
    AWAITING_AUDIO = "awaiting_audio"  # photo stored, 60 s to send audio
    READY = "ready"                    # both inputs present, build claimed
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    FAILED = "failed"


TERMINAL = {SessionState.COMPLETED, SessionState.CANCELLED,
            SessionState.EXPIRED, SessionState.FAILED}


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    user_id: str
    chat_id: str

    def __post_init__(self) -> None:
        for name in ("tenant_id", "user_id", "chat_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() \
                    or len(value) > 256 or any(
                        c in value for c in "\x00/\\ \t\r\n"):
                raise SessionError(f"{name} is not valid")

    def key(self) -> tuple[str, str, str]:
        return (self.tenant_id, self.user_id, self.chat_id)


@dataclass
class AudioStickerSession:
    id: str
    principal: Principal
    state: SessionState
    created_at: float
    deadline: float
    image_ref: str = ""
    audio_ref: str = ""
    video_ref: str = ""
    pack_name: str = ""
    pack_author: str = ""
    result_ref: str = ""
    error: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL


class SessionError(RuntimeError):
    pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS audiosticker_sessions (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  chat_id TEXT NOT NULL, state TEXT NOT NULL, created_at REAL NOT NULL,
  deadline REAL NOT NULL, image_ref TEXT NOT NULL DEFAULT '',
  audio_ref TEXT NOT NULL DEFAULT '', video_ref TEXT NOT NULL DEFAULT '',
  pack_name TEXT NOT NULL DEFAULT '', pack_author TEXT NOT NULL DEFAULT '',
  result_ref TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_as_principal
  ON audiosticker_sessions(tenant_id, user_id, chat_id, state);
CREATE TABLE IF NOT EXISTS audiosticker_pack_config (
  tenant_id TEXT PRIMARY KEY, pack_name TEXT NOT NULL,
  pack_author TEXT NOT NULL, updated_at REAL NOT NULL);
"""


class SessionStore:
    def __init__(self, db_path: str | Path,
                 clock: Callable[[], float] = time.time):
        if not isinstance(db_path, (str, Path)) \
                or not str(db_path).strip():
            raise SessionError("db_path must be a non-empty path")
        if not callable(clock):
            raise SessionError("clock must be callable")
        self.clock = clock
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # -- pack config, per tenant -------------------------------------------
    def set_pack_config(self, tenant_id: str, pack_name: str,
                        pack_author: str) -> None:
        if not isinstance(tenant_id, str) or not tenant_id.strip() \
                or len(tenant_id) > 256:
            raise SessionError("tenant_id is not valid")
        if not isinstance(pack_name, str) \
                or not isinstance(pack_author, str) \
                or len(pack_name) > 128 or len(pack_author) > 128:
            raise SessionError("pack name and author must be strings")
        if not pack_name.strip() or not pack_author.strip():
            raise SessionError("pack name and author must be non-empty")
        with self._db:
            self._db.execute(
                "INSERT INTO audiosticker_pack_config VALUES (?,?,?,?) "
                "ON CONFLICT(tenant_id) DO UPDATE SET pack_name=excluded.pack_name,"
                " pack_author=excluded.pack_author, updated_at=excluded.updated_at",
                (tenant_id, pack_name.strip(), pack_author.strip(), self.clock()))

    def pack_config(self, tenant_id: str,
                    default_name: str = "Audio Stickers",
                    default_author: str = "Devon") -> tuple[str, str]:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise SessionError("tenant_id is not valid")
        row = self._db.execute(
            "SELECT pack_name, pack_author FROM audiosticker_pack_config "
            "WHERE tenant_id=?", (tenant_id,)).fetchone()
        return (row["pack_name"], row["pack_author"]) if row else \
            (default_name, default_author)

    # -- lifecycle -----------------------------------------------------------
    def _row_to_session(self, row: sqlite3.Row) -> AudioStickerSession:
        try:
            SessionState(row["state"])
        except ValueError:
            raise SessionError(
                "audiosticker session record is damaged") from None
        return AudioStickerSession(
            id=row["id"],
            principal=Principal(row["tenant_id"], row["user_id"], row["chat_id"]),
            state=SessionState(row["state"]), created_at=row["created_at"],
            deadline=row["deadline"], image_ref=row["image_ref"],
            audio_ref=row["audio_ref"], video_ref=row["video_ref"],
            pack_name=row["pack_name"], pack_author=row["pack_author"],
            result_ref=row["result_ref"], error=row["error"])

    def active(self, principal: Principal) -> AudioStickerSession | None:
        self.expire_due()
        row = self._db.execute(
            "SELECT * FROM audiosticker_sessions WHERE tenant_id=? AND "
            "user_id=? AND chat_id=? AND state IN ('armed','awaiting_audio','ready') "
            "ORDER BY created_at DESC LIMIT 1", principal.key()).fetchone()
        return self._row_to_session(row) if row else None

    def get(self, session_id: str) -> AudioStickerSession | None:
        if not isinstance(session_id, str) or not session_id.strip():
            raise SessionError("session_id is not valid")
        row = self._db.execute("SELECT * FROM audiosticker_sessions WHERE id=?",
                               (session_id,)).fetchone()
        return self._row_to_session(row) if row else None

    def arm(self, principal: Principal, pack_name: str = "",
            pack_author: str = "") -> AudioStickerSession:
        """Start (or restart) a session; any prior active one is cancelled."""
        if not isinstance(pack_name, str) \
                or not isinstance(pack_author, str) \
                or len(pack_name) > 128 or len(pack_author) > 128:
            raise SessionError("pack name and author must be strings")
        now = self.clock()
        name, author = (pack_name, pack_author) if pack_name else \
            self.pack_config(principal.tenant_id)
        if pack_name and not pack_author:
            author = self.pack_config(principal.tenant_id)[1]
        session = AudioStickerSession(id=uuid.uuid4().hex, principal=principal,
                          state=SessionState.ARMED, created_at=now,
                          deadline=now + ARMED_WINDOW_S,
                          pack_name=name, pack_author=author)
        with self._db:
            self._db.execute(
                "UPDATE audiosticker_sessions SET state='cancelled' WHERE "
                "tenant_id=? AND user_id=? AND chat_id=? AND state IN "
                "('armed','awaiting_audio')", principal.key())
            self._db.execute(
                "INSERT INTO audiosticker_sessions (id,tenant_id,user_id,chat_id,"
                "state,created_at,deadline,pack_name,pack_author) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (session.id, *principal.key(), session.state.value, now,
                 session.deadline, name, author))
        return session

    def _transition(self, session_id: str, from_states: tuple[SessionState, ...],
                    to_state: SessionState, **fields) -> AudioStickerSession | None:
        """Compare-and-swap transition; None if someone else won the race."""
        sets = ", ".join(["state=?"] + [f"{k}=?" for k in fields])
        placeholders = ",".join("?" * len(from_states))
        with self._db:
            cur = self._db.execute(
                f"UPDATE audiosticker_sessions SET {sets} WHERE id=? AND "
                f"state IN ({placeholders})",
                (to_state.value, *fields.values(), session_id,
                 *(s.value for s in from_states)))
            if cur.rowcount != 1:
                return None
        return self.get(session_id)

    def submit_photo(self, principal: Principal, image_ref: str) -> AudioStickerSession:
        if not isinstance(image_ref, str) or not image_ref.strip() \
                or len(image_ref) > 4096:
            raise SessionError("image_ref is not valid")
        session = self.active(principal)
        if session is None or session.state is not SessionState.ARMED:
            raise SessionError("no armed audio-sticker session for this "
                               "tenant/user/chat (send `audiosticker` first)")
        updated = self._transition(
            session.id, (SessionState.ARMED,), SessionState.AWAITING_AUDIO,
            image_ref=image_ref, deadline=self.clock() + PENDING_AUDIO_WINDOW_S)
        if updated is None:
            raise SessionError("session changed concurrently; retry")
        return updated

    def submit_audio(self, principal: Principal, audio_ref: str) -> AudioStickerSession:
        """Photo->audio completion claim.  Exactly one caller gets READY."""
        if not isinstance(audio_ref, str) or not audio_ref.strip() \
                or len(audio_ref) > 4096:
            raise SessionError("audio_ref is not valid")
        session = self.active(principal)
        if session is None:
            raise SessionError("no active audio-sticker session (expired, "
                               "cancelled, or never armed)")
        if session.state is SessionState.ARMED:
            raise SessionError("send a photo (or a video) before the audio")
        if session.state is SessionState.READY:
            raise SessionError("already completed exactly once; duplicate "
                               "audio ignored")
        updated = self._transition(
            session.id, (SessionState.AWAITING_AUDIO,), SessionState.READY,
            audio_ref=audio_ref)
        if updated is None:
            raise SessionError("already completed exactly once; duplicate "
                               "audio ignored")
        return updated

    def submit_video(self, principal: Principal, video_ref: str) -> AudioStickerSession:
        """Video auto path: one input, straight to READY (build claimed)."""
        if not isinstance(video_ref, str) or not video_ref.strip() \
                or len(video_ref) > 4096:
            raise SessionError("video_ref is not valid")
        session = self.active(principal)
        if session is None:
            session = self.arm(principal)  # `audiosticker` caption on video
        updated = self._transition(
            session.id, (SessionState.ARMED, SessionState.AWAITING_AUDIO),
            SessionState.READY, video_ref=video_ref)
        if updated is None:
            raise SessionError("already completed exactly once")
        return updated

    def complete(self, session_id: str, result_ref: str) -> AudioStickerSession:
        if not isinstance(result_ref, str) or len(result_ref) > 512:
            raise SessionError("result_ref is not valid")
        updated = self._transition(session_id, (SessionState.READY,),
                                   SessionState.COMPLETED,
                                   result_ref=result_ref)
        if updated is None:
            raise SessionError("session is not in READY state")
        return updated

    def fail(self, session_id: str, error: str) -> AudioStickerSession | None:
        if not isinstance(error, str):
            error = type(error).__name__
        return self._transition(
            session_id,
            (SessionState.ARMED, SessionState.AWAITING_AUDIO, SessionState.READY),
            SessionState.FAILED, error=error[:500])

    def cancel(self, principal: Principal) -> bool:
        session = self.active(principal)
        if session is None:
            return False
        return self._transition(
            session.id, (SessionState.ARMED, SessionState.AWAITING_AUDIO),
            SessionState.CANCELLED) is not None

    def expire_due(self) -> int:
        with self._db:
            cur = self._db.execute(
                "UPDATE audiosticker_sessions SET state='expired' WHERE "
                "state IN ('armed','awaiting_audio') AND deadline < ?",
                (self.clock(),))
            return cur.rowcount


#: Compatibility alias (slice-8 duplicate-name guard).
Session = AudioStickerSession
