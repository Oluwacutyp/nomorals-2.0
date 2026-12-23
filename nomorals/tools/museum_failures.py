"""museum_failures department tool surface (wave 14).

Thin registration wrapper: the corporation is
:mod:`nomorals.museum_failures.corporation`; this module only puts
its ``museum_failures_department`` tool on the registry surface the
brain calls. Actions: health | metrics | learning | qa.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    """Register the ``museum_failures_department`` tool."""
    @registry.register(
        "museum_failures_department",
        description=("museum failures department: health, metrics, "
                     "learning stats and QA self-check. Complete "
                     "corporation, standalone-proven, learns success "
                     "and failure."),
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..museum_failures import corporation as _d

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
