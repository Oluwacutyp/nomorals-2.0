"""tier0_rollback department tool surface (wave 14).

Thin registration wrapper: the corporation is
:mod:`nomorals.tier0_rollback.corporation`; this module only puts its
``tier0_rollback_department`` tool on the registry surface the brain
calls. Actions: health | metrics | learning | qa. Read-only: rollback
execution stays on the department's own owner surface, never a brain
tool side effect.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    """Register the ``tier0_rollback_department`` tool."""
    @registry.register(
        "tier0_rollback_department",
        description=("tier0 rollback department: health, metrics, "
                     "learning stats and QA self-check. Complete "
                     "corporation, standalone-proven, learns success "
                     "and failure."),
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..tier0_rollback import corporation as _d

        if action == "health":
            return {"ok": True, "health": _d.health()}
        if action == "metrics":
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "qa":
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa"]}

    return _tool
