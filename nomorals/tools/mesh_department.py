"""mesh department + shard tool surfaces (wave 9)."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register("mesh_department", description="mesh department: status, health, QA, speed, learning, capabilities; multi-box shard forwarding execution.", capability="fs.read", parameters={"action": "str — status|health|qa|speed|demo|learning|capabilities"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..mesh import department as _d
        fn = getattr(_d, "run_mesh_department", None) or getattr(_d, "run_department", None)
        if fn is None:
            table = {"health": _d.health, "status": _d.department_status, "qa": _d.qa_self_check, "speed": _d.speed_proof, "learning": _d.learning_stats, "capabilities": _d.capability_matrix}
            if hasattr(_d, "demo"):
                table["demo"] = _d.demo
            if hasattr(_d, "surface_census"):
                table["surface"] = _d.surface_census
            return {"department": "mesh", "action": action, "result": table.get(action, _d.health)()}
        return fn(action)
    @registry.register("mesh_shard", description="mesh shard forwarding: ownership, membership, health, QA, speed, learning. Multi-box execution with lease fencing, replication, handoff.", capability="fs.read", parameters={"action": "str — health|qa|speed|demo|learning|ownership|membership"})
    def _shard(action: str = "health") -> dict[str, Any]:
        from ..mesh import shard as _s
        fn = getattr(_s, "run_shard", None) or getattr(_s, "run_mesh_shard", None)
        if fn is not None:
            return fn(action)
        return {"department": "mesh_shard", "action": action, "qa": _s.qa_self_check() if hasattr(_s, "qa_self_check") else {}}
    return _tool
