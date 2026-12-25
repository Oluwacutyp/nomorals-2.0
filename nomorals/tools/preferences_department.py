"""preferences department tool surface (wave 7). Corporation: nomorals.preferences.department."""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("preferences_department", description="preferences department: health, metrics, learning, QA. Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action":"str — health|metrics|learning|qa"})
    def _tool(action: str="health") -> dict[str, Any]:
        from ..preferences import department as _d
        if action=="health":
            fn=getattr(_d,"health",None) or getattr(_d,"preferences_health",None) or getattr(_d,"department_status")
            return {"ok":True,"health":fn()}
        if action=="metrics":
            return {"ok":True,"metrics":_d.metrics()}
        if action=="learning":
            return {"ok":True,"learning":_d.learning_stats()}
        if action=="qa":
            qa=_d.qa_self_check(); return {"ok":bool(qa.get("ok",True)),"qa":qa}
        return {"ok":False,"error":f"unknown action {action!r}","actions":["health","metrics","learning","qa"]}
    return _tool
