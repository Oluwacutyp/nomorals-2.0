"""training_department tool surface (wave 9; parity wave 292).

Corporation: nomorals.training.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.training.query via run_training_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "training_department",
        description="training department: health, metrics, learning, QA, fairness/speed proofs + parity query (status, specialists, capabilities, modules, golden, gate, wilson, caps, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|fairness|specialists|doctor|parity verbs"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..training.department import run_training_department
        return run_training_department(action, **kwargs)
    return _tool
