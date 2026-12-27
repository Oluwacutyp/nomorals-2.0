"""health_department tool surface (wave 9; parity wave 290).

Corporation: nomorals.health.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.health.query via run_health_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "health_department",
        description="health department: health, metrics, "
                    "learning, QA, fairness/speed proofs + "
                    "parity query (status, specialists, "
                    "capabilities, limits, sleep, readiness, "
                    "measurement, parse_note, sparkline, "
                    "joint_angle, plan, exercise_groups, "
                    "sizing, store, proof). Complete "
                    "corporation, standalone-proven, learns "
                    "success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|"
                              "qa|status|capabilities|demo|"
                              "speed-proof|fairness|"
                              "specialists|doctor|parity verbs"})
    def _tool(action: str = "health",
              **kwargs: Any) -> dict[str, Any]:
        from ..health.department import run_health_department
        return run_health_department(action, **kwargs)
    return _tool
