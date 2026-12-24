"""Human-in-the-loop checkpoints for account and signup flows.

When Devon's automation reaches a step only a human can do — a CAPTCHA
the solver could not clear, an email-verification click, a 2FA code,
accepting terms — it does NOT try to bypass it. It persists a
checkpoint, pings the owner through the owner-only delivery channel,
pauses, and resumes after the owner personally completes the step. A
human solving the check IS the check being satisfied; nothing is
bypassed.

CAPTCHA policy: the CAPTCHA solver (``nomorals.tools.captcha``, wired
through ``nomorals.accounts.creator``) is tried FIRST and is ON by
default. These checkpoints are the fallback path — reached only when
the solver is disabled by configuration or a solve fails.

Structural rule (enforced by the test suite): the connectors package
itself contains no CAPTCHA-solving code — solving lives in the tools
layer and is injected into account flows, never implemented here.

Design rules for account flows:
* multiple accounts per service by default — additional accounts
  connect beside existing ones; the only count limit is the owner's
  own cap (``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE``, unlimited by
  default);
* identity shape is the owner's choice (wave 58: supplied, realistic
  generated, or disposable-labelled personas);
* credentials are handed to the owner and vault-saved on completion.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..core.checkpoints import (
    CheckpointKind,
    CheckpointState,
    DatabaseCheckpointStore,
)
from ..core.errors import NotFound
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..storage.db import Database
from .base import ConnectorError

__all__ = [
    "CheckpointKind",
    "CheckpointState",
    "CheckpointStore",
    "HumanCheckpoint",
    "HumanCheckpointPending",
    "request_human_action",
]

_log = get_logger(__name__)


# Canonical home is nomorals.core.checkpoints (slice 8, census #7);
# re-exported at the top of this module so existing imports keep working.


# Canonical home is nomorals.core.checkpoints (slice 8, census #7);
# re-exported at the top of this module so existing imports keep working.


@dataclass
class HumanCheckpoint:
    """A paused-for-human step. ``resume_state`` carries the flow's
    pick-up state so a later process can continue after the owner acts."""

    id: str
    connector_id: str
    kind: CheckpointKind
    title: str
    instructions: str
    state: CheckpointState = CheckpointState.PENDING
    created_at: float = 0.0
    updated_at: float = 0.0
    resolved_at: float | None = None
    resume_state: dict[str, Any] = field(default_factory=dict)
    result_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "connector_id": self.connector_id,
            "kind": self.kind.value,
            "title": self.title,
            "instructions": self.instructions,
            "state": self.state.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "resolved_at": self.resolved_at,
            "resume_state": dict(self.resume_state),
            "result_note": self.result_note,
        }


class HumanCheckpointPending(ConnectorError):
    """Raised to pause a flow at a human checkpoint (non-interactive mode).

    A ConnectorError so provision/connect flows surface it as a clean,
    actionable message. Carries the checkpoint id so the operator (or a
    later run) can resume with
    ``nm connectors checkpoint resolve --id <id>``.
    """

    def __init__(self, checkpoint: HumanCheckpoint) -> None:
        self.checkpoint = checkpoint
        super().__init__(
            f"paused for human action [{checkpoint.id}]: {checkpoint.title} — "
            f"resolve with `nm connectors checkpoint resolve --id {checkpoint.id}` "
            "after completing the step"
        )


class CheckpointStore(DatabaseCheckpointStore):
    """Persisted checkpoints, backed by the app database.

    Thin subclass of :class:`nomorals.core.checkpoints.DatabaseCheckpointStore`:
    same table, same row type, same public signatures as before the
    slice-8 unification — the shared SQL/lifecycle lives in the base.
    """

    TABLE = "connector_checkpoints"
    INDEX_NAME = "idx_checkpoints_state"
    SCOPE_COLUMN = "connector_id"
    SCOPE_COLUMN_DEF = "connector_id TEXT NOT NULL"
    ROW_CLASS = HumanCheckpoint
    ERROR_CLASS = ConnectorError
    ID_PREFIX = "chk"
    LOG_LABEL = "checkpoint"
    MISSING_MESSAGE = "no checkpoint {checkpoint_id!r}"

    def create(
        self,
        connector_id: str,
        kind: CheckpointKind,
        title: str,
        instructions: str,
        *,
        resume_state: dict[str, Any] | None = None,
        ttl_seconds: float = 86400.0,
    ) -> HumanCheckpoint:
        cp = self._insert(
            connector_id, kind, title, instructions,
            resume_state=resume_state, ttl_seconds=ttl_seconds,
        )
        _log.info("checkpoint %s created for %s: %s", cp.id, connector_id, title)
        return cp

    def list_pending(self, connector_id: str | None = None) -> list[HumanCheckpoint]:
        """Pending checkpoints (original signature: ``connector_id``)."""
        return self._list_pending(connector_id)

    def history(
        self, connector_id: str | None = None, *, limit: int | None = 50
    ) -> list[HumanCheckpoint]:
        """Resolved/cancelled/expired checkpoints, newest first.

        The audit trail for human-in-the-loop flows — what the owner was
        asked, what they did, and when. Pairs with :meth:`list_pending`
        (the queue) for dashboard views.

        ``limit`` caps how many rows are returned (default 50);
        ``None`` means no cap. There is no silent ceiling: the old
        ``min(limit, 500)`` clamp is gone (slice 8, no-hard-caps rule).
        """
        self.expire_stale()
        where = "WHERE state != 'pending'"
        params: list[Any] = []
        if connector_id:
            where += f" AND {self.SCOPE_COLUMN} = ?"
            params.append(connector_id)
        sql = (
            f"SELECT * FROM {self.TABLE} {where} "
            "ORDER BY updated_at DESC"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, limit))
        rows = self.db.query(sql, tuple(params))
        return [self._from_row(r) for r in rows]


def request_human_action(
    connector_id: str,
    kind: CheckpointKind,
    title: str,
    instructions: str,
    *,
    db: Database,
    context: Any = None,
    resume_state: dict[str, Any] | None = None,
    ttl_seconds: float = 86400.0,
) -> HumanCheckpoint:
    """Pause for a human-only step: persist, ping the owner, then wait or stop.

    * The checkpoint is persisted first — a later process can always resume.
    * The owner is pinged through the owner-only delivery channel
      (``critical=True``: like an alarm, it bypasses quiet hours).
    * Interactive TTY: the instructions print and we wait for Enter — the
      owner is present, so Enter means "done", and we resolve.
    * Otherwise: raise :class:`HumanCheckpointPending` so the flow pauses
      cleanly instead of hanging. Resume with
      ``nm connectors checkpoint resolve --id <id>``.
    """
    store = CheckpointStore(db)
    cp = store.create(
        connector_id, kind, title, instructions,
        resume_state=resume_state, ttl_seconds=ttl_seconds,
    )
    if context is not None:
        from ..agents.notifier import notify

        notify(
            context,
            "checkpoint",
            f"Action needed: {title}",
            f"{instructions}\n\nResolve with: "
            f"nm connectors checkpoint resolve --id {cp.id}",
            critical=True,
            alert_hints={"actionable": True,
                         "subject": f"connector checkpoint {connector_id}"},
        )
    if sys.stdin.isatty():
        print(f"\n{title}\n{instructions}\n")
        try:
            input("Press Enter when you have completed this step...")
        except EOFError:
            raise HumanCheckpointPending(cp) from None
        return store.resolve(cp.id, note="confirmed interactively")
    raise HumanCheckpointPending(cp)
