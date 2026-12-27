"""cmdline department tool surface (wave 9)."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register("cmdline_department", description="cmdline department: status, surface census, health, QA, speed, learning, capabilities.", capability="fs.read", parameters={"action": "str — status|surface|health|qa|speed|learning|capabilities"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..cmdline import department as _d
        fn = getattr(_d, "run_cmdline_department", None) or getattr(_d, "run_department", None)
        if fn is None:
            table = {"health": _d.health, "status": _d.department_status, "qa": _d.qa_self_check, "speed": _d.speed_proof, "learning": _d.learning_stats, "capabilities": _d.capability_matrix}
            if hasattr(_d, "demo"):
                table["demo"] = _d.demo
            if hasattr(_d, "surface_census"):
                table["surface"] = _d.surface_census
            return {"department": "cmdline", "action": action, "result": table.get(action, _d.health)()}
        return fn(action)
    return _tool
