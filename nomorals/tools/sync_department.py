"""sync_department tool surface (wave 10). Corporation: nomorals.sync.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "sync_department",
        description="sync department: health, metrics, learning + evolution targets, QA, parallel-peer/owner-lane speed proofs, pipeline specialists, audit. Complete corporation, standalone-proven, learns success and failure. (Replication itself is the sync tool.)",
        capability="fs.read",
        parameters={"action": "str — health|status|metrics|learning|targets|qa|demo|doctor|speed-proof|specialists|pipeline|audit"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..sync.department import run_sync_department
        return run_sync_department(action)
    return _tool
