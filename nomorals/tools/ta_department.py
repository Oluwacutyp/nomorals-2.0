"""ta_department tool surface (parity wave 296).

Corporation: nomorals.ta.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.ta.query via run_ta_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "ta_department",
        description="ta department: health, metrics, learning, QA, proofs + parity query (status, specialists, capabilities, modules, caps, sma, ema, rsi, returns, volatility, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — legacy department verbs|parity verbs"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..ta.department import run_ta_department
        return run_ta_department(action, **kwargs)
    return _tool
