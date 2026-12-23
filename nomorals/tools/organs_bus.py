"""organs_bus department tool surface (wave 5, deepened wave 10).

Thin registration wrapper: the corporation is
:mod:`nomorals.organs_bus.department`; this module only puts its
``organs_bus_department`` tool on the registry surface the brain calls.
Actions: health | metrics | learning | targets | qa | status |
capabilities | specialists | doctor | demo | speed-proof | fairness.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "organs_bus_department",
        description=("organs_bus department: health, metrics, learning "
                     "stats, evolution targets, QA self-check, doctor, "
                     "capabilities, specialists, standalone demo and "
                     "speed/fairness proofs. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="db.read",
        parameters={"action": "str — health|metrics|learning|targets|qa|"
                              "status|capabilities|specialists|doctor|"
                              "demo|speed-proof|fairness"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..organs_bus.department import run_organs_bus_department

        return run_organs_bus_department(action)

    return _tool
