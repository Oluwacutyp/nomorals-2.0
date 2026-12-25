"""agency department tool surface (wave 8). Corporation: nomorals.agency.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "agency_department",
        description="agency department: health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed_proof|fairness"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..agency import department as _d
        return _d.run_agency_department(action)
    return _tool
