"""learn_department tool surface (wave 9; parity wave 291).

Corporation: nomorals.learn.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.learn.query via run_learn_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "learn_department",
        description="learn department: health, metrics, learning, QA, fairness/speed proofs + parity query (status, specialists, capabilities, modules, bands, lessons, grade, diagnose, fsrs, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|fairness|specialists|doctor|parity verbs"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..learn.department import run_learn_department
        return run_learn_department(action, **kwargs)
    return _tool
