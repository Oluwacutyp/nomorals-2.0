"""commerce_department tool surface (wave 9). Corporation: nomorals.commerce.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "commerce_department",
        description="commerce department: health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|fairness|specialists|doctor"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..commerce.department import run_commerce_department
        return run_commerce_department(action)
    return _tool
