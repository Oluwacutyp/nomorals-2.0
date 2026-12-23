"""Proposal approval helpers shared by the runtime and the CLI path."""

from __future__ import annotations

import time
from typing import Any, Callable
__all__ = ["_key_set", "_direct_approve", "_direct_deny"]

from .failures import record_failure

def _key_set(raw: str) -> set[str]:
    from ...social.chat.gateway import parse_chat_keys

    return parse_chat_keys(raw or "")


def _direct_approve(context: Any, gateway: Any, proposal_id: str) -> dict[str, Any]:
    """Approve a held proposal without a running autonomy agent (CLI path)."""
    row = context.db.query_one("SELECT * FROM proactive_log WHERE id = ?", (proposal_id,))
    if row is None:
        return {"ok": False, "error": f"no proposal {proposal_id!r}"}
    if row["status"] != "pending":
        return {"ok": False, "error": f"proposal is {row['status']}, not pending"}
    from ...social.chat.base import ChatRef

    chat = ChatRef(
        platform=row["platform"], chat_id=row["chat_id"],
        kind="group" if row["kind"] == "group" else "dm",
    )
    from .department import record_partner_outcome
    # Permission granted grades only the access path (never success
    # by itself); the send below grades the actual work.
    record_partner_outcome("proposal_approve", True,
                           status="permission",
                           detail=f"proposal {proposal_id} approved")
    result = gateway.send(chat.platform, chat, row["content"])
    status = "sent" if result.ok else "failed"
    try:
        context.db.execute(
            "UPDATE proactive_log SET status = ?, acted_at = ? WHERE id = ?",
            (status, time.time(), proposal_id),
        )
    except Exception as exc:  # noqa: BLE001
        record_failure("approvals._direct_approve", exc)
    from .department import record_partner_outcome
    record_partner_outcome(
        "proposal_send", bool(result.ok),
        status=None if result.ok else "errored",
        detail=str(getattr(result, "error", "") or "")[:200])
    return {"ok": result.ok, "status": status, "error": result.error}


def _direct_deny(context: Any, proposal_id: str) -> dict[str, Any]:
    row = context.db.query_one("SELECT status FROM proactive_log WHERE id = ?", (proposal_id,))
    if row is None:
        return {"ok": False, "error": f"no proposal {proposal_id!r}"}
    if row["status"] != "pending":
        return {"ok": False, "error": f"proposal is {row['status']}, not pending"}
    context.db.execute(
        "UPDATE proactive_log SET status = 'denied', acted_at = ? WHERE id = ?",
        (time.time(), proposal_id),
    )
    from .department import record_partner_outcome
    # Owner denial is an access-path outcome: never success, never
    # department incompetence.
    record_partner_outcome("proposal_deny", False, status="denied",
                           detail=f"proposal {proposal_id} denied")
    return {"ok": True, "status": "denied"}
