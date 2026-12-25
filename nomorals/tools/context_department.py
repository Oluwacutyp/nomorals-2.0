"""context department tool surface (wave 8). Corporation: nomorals.context.department."""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("context_department", description="context department: scope isolation, health, metrics, learning, QA. Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action":"str — health|metrics|learning|qa"})
    def _tool(action: str="health") -> dict[str, Any]:
        from ..context import department as _d
        if action=="health":
            return {"ok":True,"health":_d.health()}
        if action=="metrics":
            return {"ok":True,"metrics":_d.metrics()}
        if action=="learning":
            return {"ok":True,"learning":_d.learning_stats()}
        if action=="qa":
            qa=_d.qa_self_check(); return {"ok":bool(qa.get("ok",True)),"qa":qa}
        return {"ok":False,"error":f"unknown action {action!r}","actions":["health","metrics","learning","qa"]}
    return _tool
