"""self_improvement department tool surface (wave 5).

Thin registration wrapper: the corporation is
:mod:`nomorals.self_improvement.department`; this module only puts its
``self_improvement_department`` tool on the registry surface the brain calls.
Actions: health | metrics | learning | qa.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "self_improvement_department",
        description=("self_improvement department: health, metrics, learning "
                     "stats and QA self-check. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="db.read",
        parameters={"action": "str — health|metrics|learning|qa"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..self_improvement import department as _d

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
