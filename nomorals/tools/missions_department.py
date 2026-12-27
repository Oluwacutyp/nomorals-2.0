"""missions_department tool surface (wave 9). Corporation: nomorals.missions.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "missions_department",
        description="missions department: health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|list|actions|capabilities|demo|speed-proof|fairness|specialists|doctor"})
    def _tool(action: str = "health") -> dict[str, Any]:
        if isinstance(action, str) and action.strip().lower() in (
                "status", "list", "actions"):
            from ..missions.query import missions_query
            return missions_query(action.strip().lower())
        from ..missions.department import run_missions_department
        return run_missions_department(action)
    return _tool
