"""backup_department tool surface (wave 10). Corporation: nomorals.backup.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "backup_department",
        description="backup department: health, metrics, learning + evolution targets, generation/outbox inventory, QA, parallel-drain speed proofs, pipeline specialists, audit. Complete corporation, standalone-proven, learns success and failure. (Generations themselves are backup_now/list/verify.)",
        capability="fs.read",
        parameters={"action": "str — health|status|metrics|learning|targets|inventory|generations|qa|demo|doctor|speed-proof|specialists|pipeline|audit"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..backup.department import run_backup_department
        return run_backup_department(action)
    return _tool
