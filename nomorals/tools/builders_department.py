"""builders_department tool surface (parity wave 294).

Corporation: nomorals.builders.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.builders.query via run_builders_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "builders_department",
        description="builders department: health, metrics, learning, QA, proofs + parity query (status, specialists, capabilities, modules, templates, describe, banner, spinner, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — legacy department verbs|parity verbs"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..builders.department import run_builders_department
        return run_builders_department(action, **kwargs)
    return _tool
