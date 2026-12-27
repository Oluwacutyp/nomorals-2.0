"""Workspace department brain tool — file only; the coordinator
registers it (registry/cmdline are outside this worker's scope).

Actions: status | health | qa | speed | demo | learning |
capabilities.  Direct-callable handler plus a ``register(registry)``
in the established tools pattern.
"""
from __future__ import annotations

from typing import Any

from . import department as _dept

__all__ = ["register", "workspace_department_tool", "ACTIONS"]

ACTIONS = ("status", "health", "qa", "speed", "demo", "learning",
           "capabilities",
           # Wave 298 parity verbs delegate to workspace.query.
           "home", "actions", "specialists", "catalog", "modules",
           "caps", "department", "metrics", "doctor", "sizing",
           "store", "profile", "aging", "farm",
           "outcome_record", "proof", "command", "dispatch")
_PARITY = ("home", "actions", "specialists", "catalog", "modules",
           "caps", "department", "metrics", "doctor", "sizing",
           "store", "profile", "aging", "farm",
           "outcome_record", "proof", "command", "dispatch")


def workspace_department_tool(action: str = "status",
                              params: dict | None = None,
                              context: Any = None,
                              **kw: Any) -> dict[str, Any]:
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    action = (action or "status").strip().lower().replace("-", "_")
    if action in _PARITY:
        from .query import workspace_query
        fields = dict(params or {})
        fields.update({k: v for k, v in kw.items()
                       if v not in (None, "")})
        fields.setdefault("tenant_id", "local-tool")
        fields.setdefault("owner_id", "owner")
        return workspace_query(action, context=context, **fields)
    if action not in ACTIONS:
        raise ValueError(f"unknown workspace_department action "
                         f"{action!r}; use one of {', '.join(ACTIONS)}")
    verbs = {"status": _dept.department_status, "health": _dept.health,
             "qa": _dept.qa_self_check, "speed": _dept.speed_proof,
             "demo": _dept.demo, "learning": _dept.learning_stats,
             "capabilities": _dept.capability_matrix}
    return {"ok": True, **verbs[action]()}


def register(registry: Any) -> None:
    """Attach to a tool registry (coordinator calls this)."""
    try:
        from ..core.policy import Capability
        capability = Capability.DB_WRITE
    except Exception:  # noqa: BLE001 - registry shape is coordinator's
        capability = None
    kwargs: dict[str, Any] = {}
    if capability is not None:
        kwargs["capability"] = capability

    @registry.register(
        "workspace_department",
        description=(
            "Workspace execution-spine department: VCPU farm, "
            "conversation lanes, process pools, remote farm, rooms, "
            "inbox. Actions: status, health, qa, speed (owner-reserve "
            "saturation proof), demo, learning, capabilities."),
        parameters={"action": "str — " + " | ".join(ACTIONS),
                    "params": "JSON object — parity verb fields"},
        **kwargs)
    def _tool(action: str = "status",
              params: dict | None = None) -> dict[str, Any]:
        if params is not None and not isinstance(params, dict):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "params must be a JSON object"}
        return workspace_department_tool(
            action, params, context=getattr(registry, "context", None))
