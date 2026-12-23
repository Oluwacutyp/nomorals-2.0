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
           "capabilities")


def workspace_department_tool(action: str = "status",
                              params: dict | None = None,
                              context: Any = None,
                              **kw: Any) -> dict[str, Any]:
    action = (action or "status").strip().lower()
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
        parameters={"action": "str — " + " | ".join(ACTIONS)},
        **kwargs)
    def _tool(action: str = "status", **params: Any) -> dict[str, Any]:
        return workspace_department_tool(
            action, params, context=getattr(registry, "context", None))
