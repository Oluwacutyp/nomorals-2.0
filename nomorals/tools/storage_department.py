"""storage_department tool surface (parity wave 295).

Corporation: nomorals.storage.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.storage.query via run_storage_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "storage_department",
        description="storage department: health, metrics, learning, QA, proofs + parity query (status, specialists, capabilities, modules, caps, digest, canonical, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — legacy department verbs|parity verbs"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..storage.department import run_storage_department
        return run_storage_department(action, **kwargs)
    return _tool
