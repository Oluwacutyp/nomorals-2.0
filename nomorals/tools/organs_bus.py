"""organs_bus department tool surface (wave 5, parity query wave 250).

Thin registration wrapper: the corporation is
:mod:`nomorals.organs_bus.department`; this module only puts its
``organs_bus_department`` tool on the registry surface the brain
calls. Legacy actions health | metrics | learning | targets | qa |
status | capabilities | specialists | doctor | demo | speed-proof |
fairness | audit | triage | retention keep their exact return
shapes via the department dispatcher; every parity-query action
(pending/dead/topics/event/publish/drain/dispatch/replay/compact/
release/command/…) delegates to
:func:`nomorals.organs_bus.query.organs_bus_query` — the same
composition CLI and the HTTP endpoint use.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

_LEGACY = {"health", "metrics", "learning", "targets", "qa",
           "status", "capabilities", "specialists", "doctor",
           "demo", "proof", "speed-proof", "speed_proof",
           "fairness", "audit", "triage", "retention"}
_ACTIONS = ["health", "metrics", "learning", "targets", "qa",
            "status", "home", "actions", "help", "specialists",
            "topics", "pending", "dead", "event", "audit",
            "triage", "retention", "replay_plan", "capabilities",
            "doctor", "demo", "speed-proof", "fairness",
            "publish", "publish_many", "drain", "dispatch",
            "dead_letter", "replay", "compact", "release",
            "command"]


def register(registry: Any) -> Any:
    @registry.register(
        "organs_bus_department",
        description=("organs_bus department: durable organ event "
                     "bus — publish, pending depths, drain, dead "
                     "letters and replay, compaction, audit, "
                     "health, metrics, learning stats, QA, "
                     "standalone demo and speed/fairness proofs. "
                     "Complete corporation, standalone-proven, "
                     "learns success and failure."),
        capability="db.read",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "text": "str — plain-words command or filter (optional)",
            "kind": "str — event kind (optional)",
            "dst": "str — destination topic (optional)",
            "event_id": "str — event id (optional)",
            "reason": "str — dead-letter reason (optional)",
            "limit": "int — page size (optional)",
            "offset": "int — page offset (optional)",
        },
    )
    def _tool(action: str = "health", text: str = "",
              kind: str = "", dst: str = "", event_id: str = "",
              reason: str = "", limit: int = 20,
              offset: int = 0) -> dict[str, Any]:
        verb = action.strip().lower() if isinstance(action, str) \
            else ""
        if verb in _LEGACY and not (text or kind or dst
                                    or event_id or reason):
            from ..organs_bus.department import \
                run_organs_bus_department

            return run_organs_bus_department(
                action, limit=10 if verb == "targets"
                and limit == 20 else limit)
        from ..organs_bus.query import organs_bus_query

        fields: dict[str, Any] = {"limit": limit, "offset": offset}
        for key, value in (("text", text), ("kind", kind),
                           ("dst", dst), ("event_id", event_id),
                           ("reason", reason)):
            if value:
                fields[key] = value
        out = organs_bus_query(action, **fields)
        if not out.get("ok") and out.get("error") == \
                "unknown organs_bus action":
            return {"ok": False, "error": "unknown action",
                    "error_kind": "bad_input", "actions": _ACTIONS}
        return out

    return _tool
