"""system_profile_department tool surface (wave 10). Corporation: nomorals.system_profile.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "system_profile_department",
        description="system_profile department: health, metrics (durable ledger), learning + evolution targets, audit/snapshot history, QA, parallel-probe/owner-read speed proofs, pipeline specialists. Complete corporation, standalone-proven, learns success and failure. (The machine profile itself is the system_profile tool.)",
        capability="fs.read",
        parameters={"action": "str — health|status|metrics|learning|targets|audit|history|qa|demo|doctor|speed-proof|specialists|pipeline"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..system_profile.department import run_system_profile_department
        return run_system_profile_department(action)
    return _tool
