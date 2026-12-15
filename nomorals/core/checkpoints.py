"""Canonical human-checkpoint types and the shared DB-backed store.

Slice 8 (census item #7): ``CheckpointKind`` / ``CheckpointState`` were
defined twice — once in :mod:`nomorals.connectors.checkpoints` and once
in :mod:`nomorals.accounts.creator` — and the two ``CheckpointStore``
classes were ~250 lines of near-identical SQL differing only by table
name, scope column (``connector_id`` vs ``service``), row type, id
prefix and error class. Both enums and the shared store logic now live
here. ``core`` is the layer both ``accounts`` and ``connectors`` may
import; ``accounts`` may NOT import ``connectors`` (see the layering
note at the top of ``accounts/creator.py``), which is why the canonical
home is ``core`` and not one of the two users.

The two stores stay as thin subclasses — ``CheckpointStore`` in each
home module keeps its exact public signature (``create`` argument
order included), table and row type — so existing callers and
persisted rows are untouched. A ``kind="identity"`` row written by the
accounts store now also parses through the connectors spelling: the
canonical ``CheckpointKind`` is the superset (accounts had the extra
``IDENTITY`` member).

``agents.checkpoints.CheckpointStore`` is a different job (disk/git
coding-session checkpoints, not DB human checkpoints) and is
deliberately NOT part of this hierarchy.
"""
from __future__ import annotations

import json
import time
from enum import StrEnum
from typing import Any

from .errors import NoMoralsError, NotFound
from .ids import new_id
from .logging_setup import get_logger

__all__ = [
    "CheckpointKind",
    "CheckpointState",
    "DatabaseCheckpointStore",
]

_log = get_logger(__name__)


class CheckpointKind(StrEnum):
    """What kind of human-only step a checkpoint waits on."""

    CAPTCHA = "captcha"
    EMAIL_VERIFY = "email_verify"
    PHONE_2FA = "phone_2fa"
    IDENTITY = "identity"  # owner must supply their real identity info
    TOS_ACCEPT = "tos_accept"
    MANUAL_STEP = "manual_step"  # any other human-only step


class CheckpointState(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class DatabaseCheckpointStore:
    """Shared DB-backed human-checkpoint store.

    Subclasses fix the table, the scope column (the ``WHERE`` filter
    that scopes a store to one connector / one service), the row
    dataclass, the id prefix and the error class. Everything else —
    schema, insert, read, resolve/cancel, expiry — is shared, so a fix
    to the lifecycle lands in both stores at once.

    ``db`` is duck-typed (``transaction`` / ``execute`` / ``query`` /
    ``query_one``) so this core module never imports ``storage``.
    """

    TABLE: str = ""
    INDEX_NAME: str = ""
    SCOPE_COLUMN: str = ""
    SCOPE_COLUMN_DEF: str = ""
    ROW_CLASS: Any = None
    ERROR_CLASS: type[Exception] = NoMoralsError
    ID_PREFIX: str = "chk"
    LOG_LABEL: str = "checkpoint"
    MISSING_MESSAGE: str = "no checkpoint {checkpoint_id!r}"

    def __init__(self, db: Any) -> None:
        self.db = db
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self.db.transaction():
            self.db.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {self.TABLE} (
                    id TEXT PRIMARY KEY,
                    {self.SCOPE_COLUMN} {self.SCOPE_COLUMN_DEF},
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    instructions TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    resolved_at REAL,
                    resume_state TEXT NOT NULL DEFAULT '{{}}',
                    result_note TEXT NOT NULL DEFAULT ''
                )
                """
            )
            self.db.execute(
                f"""
                CREATE INDEX IF NOT EXISTS {self.INDEX_NAME}
                ON {self.TABLE}(state)
                """
            )

    def _insert(
        self,
        scope: str,
        kind: CheckpointKind,
        title: str,
        instructions: str,
        *,
        resume_state: dict[str, Any] | None = None,
        ttl_seconds: float = 86400.0,
    ) -> Any:
        now = time.time()
        row = self.ROW_CLASS(
            id=new_id(self.ID_PREFIX),
            kind=kind,
            title=title,
            instructions=instructions,
            state=CheckpointState.PENDING,
            created_at=now,
            updated_at=now,
            resume_state=dict(resume_state or {}),
            **{self.SCOPE_COLUMN: scope},
        )
        # ttl rides in resume_state metadata; expiry is evaluated on read.
        row.resume_state.setdefault("_expires_at", now + ttl_seconds)
        with self.db.transaction():
            self.db.execute(
                f"""
                INSERT INTO {self.TABLE}
                (id, {self.SCOPE_COLUMN}, kind, title, instructions, state,
                 created_at, updated_at, resolved_at, resume_state, result_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row.id, scope, row.kind.value, row.title,
                    row.instructions, row.state.value, row.created_at,
                    row.updated_at, row.resolved_at,
                    json.dumps(row.resume_state), row.result_note,
                ),
            )
        return row

    def get(self, checkpoint_id: str) -> Any:
        self.expire_stale()
        row = self.db.query_one(
            f"SELECT * FROM {self.TABLE} WHERE id = ?",
            (checkpoint_id,),
        )
        if not row:
            raise NotFound(
                self.MISSING_MESSAGE.format(checkpoint_id=checkpoint_id)
            )
        return self._from_row(row)

    def _list_pending(self, scope: str | None = None) -> list[Any]:
        """Shared implementation of ``list_pending``.

        ``scope`` is the service (accounts) or connector id
        (connectors); ``None`` returns every pending checkpoint.
        Subclasses expose this under their original parameter name
        (``service`` / ``connector_id``) so keyword callers keep working.
        """
        self.expire_stale()
        if scope:
            rows = self.db.query(
                f"SELECT * FROM {self.TABLE} WHERE state = 'pending' "
                f"AND {self.SCOPE_COLUMN} = ? ORDER BY created_at",
                (scope,),
            )
        else:
            rows = self.db.query(
                f"SELECT * FROM {self.TABLE} WHERE state = 'pending' "
                "ORDER BY created_at"
            )
        return [self._from_row(r) for r in rows]

    def list_pending(self, scope: str | None = None) -> list[Any]:
        """Pending checkpoints; see :meth:`_list_pending`."""
        return self._list_pending(scope)

    def resolve(self, checkpoint_id: str, note: str = "") -> Any:
        cp = self.get(checkpoint_id)
        if cp.state != CheckpointState.PENDING:
            raise self.ERROR_CLASS(
                f"checkpoint {checkpoint_id} is {cp.state.value}, "
                "not pending — nothing to resolve"
            )
        now = time.time()
        with self.db.transaction():
            self.db.execute(
                f"UPDATE {self.TABLE} SET state = 'resolved', "
                "resolved_at = ?, updated_at = ?, result_note = ? "
                "WHERE id = ?",
                (now, now, note, checkpoint_id),
            )
        cp.state = CheckpointState.RESOLVED
        cp.resolved_at = now
        cp.updated_at = now
        cp.result_note = note
        _log.info("%s %s resolved", self.LOG_LABEL, checkpoint_id)
        return cp

    def cancel(self, checkpoint_id: str, note: str = "") -> Any:
        cp = self.get(checkpoint_id)
        if cp.state != CheckpointState.PENDING:
            raise self.ERROR_CLASS(
                f"checkpoint {checkpoint_id} is {cp.state.value}, "
                "not pending — nothing to cancel"
            )
        now = time.time()
        with self.db.transaction():
            self.db.execute(
                f"UPDATE {self.TABLE} SET state = 'cancelled', "
                "updated_at = ?, result_note = ? WHERE id = ?",
                (now, note, checkpoint_id),
            )
        cp.state = CheckpointState.CANCELLED
        cp.updated_at = now
        cp.result_note = note
        return cp

    def expire_stale(self, now: float | None = None) -> int:
        """Mark pending checkpoints past their ttl as expired. Returns count."""
        now = now or time.time()
        rows = self.db.query(
            f"SELECT id, resume_state FROM {self.TABLE} "
            "WHERE state = 'pending'"
        )
        expired = 0
        for row in rows:
            try:
                ttl_at = float(
                    json.loads(row["resume_state"] or "{}").get(
                        "_expires_at", 0
                    )
                )
            except (ValueError, TypeError):
                ttl_at = 0
            if ttl_at and ttl_at < now:
                with self.db.transaction():
                    self.db.execute(
                        f"UPDATE {self.TABLE} SET state = 'expired', "
                        "updated_at = ? WHERE id = ?",
                        (now, row["id"]),
                    )
                expired += 1
        return expired

    @classmethod
    def _from_row(cls, row: dict[str, Any]) -> Any:
        try:
            resume_state = json.loads(row.get("resume_state") or "{}")
        except (ValueError, TypeError):
            resume_state = {}
        return cls.ROW_CLASS(
            id=row["id"],
            kind=CheckpointKind(row["kind"]),
            title=row["title"],
            instructions=row.get("instructions") or "",
            state=CheckpointState(row["state"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            resolved_at=row.get("resolved_at"),
            resume_state=resume_state,
            result_note=row.get("result_note") or "",
            **{cls.SCOPE_COLUMN: row.get(cls.SCOPE_COLUMN) or ""},
        )
