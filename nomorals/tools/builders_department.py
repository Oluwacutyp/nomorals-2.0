"""builders_department tool surface (wave 10). Corporation: nomorals.builders.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "builders_department",
        description="builders department: health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|specialists|doctor|snapshot|self-test"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..builders.department import run_builders_department
        return run_builders_department(action)
    return _tool
