"""partner department tool surfaces.

``partner_department`` (wave 9): the talking runtime corporation,
``nomorals.agents.partner.department``.
``partner_core_department`` (wave 10): the cognition-core
corporation, ``nomorals.partner.department`` — persona/mood/
relationship/style. Two departments, two tools, one own file.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "partner_department",
        description="partner department: health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|fairness|specialists|doctor"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..agents.partner.department import run_partner_department
        return run_partner_department(action)

    @registry.register(
        "partner_core_department",
        description="partner core department (nomorals/partner): health, metrics, learning, QA, fairness/speed proofs. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|fairness|specialists|doctor|self-test"})
    def _core_tool(action: str = "health") -> dict[str, Any]:
        from ..partner.department import run_partner_department
        return run_partner_department(action)
    return _tool
