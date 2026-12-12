"""Offline: the offline-fallback substrate, as a brain tool.

A thin surface over :mod:`nomorals.offline` and
:mod:`nomorals.agents.offline_host` — the organ owns the persisted
action queue, the FIFO sync with conflict flagging, and the
degraded-capability matrix; the tool only routes arguments and shapes
the reply. The package is inert while online by design: ``status``
reads the durable state (queue rows, the 5-minute sync job, the
BrainGate episodes, the matrix) and says plainly that it cannot see
whether this process is offline *right now* — connectivity is
observed in memory by the live runtime, a durable read sees only the
aftermath.

Actions: status=<queue + sync job + BrainGate + matrix>;
queue=<the queued actions, identity only — never payloads>;
matrix=<the degraded-capability matrix>; sync=<drain the queue now
through the sync engine (the same drain the 5-minute tick runs)>.
"""

from __future__ import annotations

from typing import Any

from ..agents.offline_host import OfflineHost, summarize_offline_state
from ..core.policy import Capability
from ..offline import OfflineQueue, matrix_table

__all__ = ["register", "offline", "offline_sync"]

_ACTIONS = ("status", "queue", "matrix", "sync")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def offline(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The offline family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown offline action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    queue = OfflineQueue()
    if action == "status":
        summary = summarize_offline_state(queue=queue)
        summary["ok"] = True
        summary["live_connectivity"] = (
            "unknown from here — connectivity is observed in memory "
            "by the live runtime; a non-empty queue means a send "
            "failed and the action is still waiting")
        return summary
    if action == "queue":
        summary = summarize_offline_state(queue=queue)
        return {"ok": True, "rows": summary["queue"]["rows"],
                "pending": summary["queue"]["pending"],
                "failed": summary["queue"]["failed"],
                "synced": summary["queue"]["synced"],
                "total": summary["queue"]["total"]}
    if action == "matrix":
        return {"ok": True, "matrix": matrix_table()}
    # sync: drain now through the host (same drain the tick runs).
    host = OfflineHost(queue=queue)
    result = host.drain()
    result["ok"] = bool(result.get("ok", True))
    return result


def offline_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return offline(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the offline family to a registry."""
    @registry.register(
        "offline",
        description=(
            "The offline fallback — persisted action queue, FIFO "
            "sync with conflict flagging, degraded-capability "
            "matrix. Actions: status=<queue + sync job + BrainGate "
            "+ matrix>; queue=<the queued actions, identity only>; "
            "matrix=<the degraded-capability matrix>; sync=<drain "
            "the queue now, the same drain the 5-minute tick runs>. "
            "Inert while online by design; status says plainly it "
            "cannot see live connectivity from a durable read. (The "
            "/offline chat command and `nm offline` CLI drive the "
            "same state.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def offline_tool(action: str = "status",
                     params: dict | None = None) -> dict[str, Any]:
        return offline_sync(action, params=params)
