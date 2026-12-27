"""autonomy department tool surface (wave 8). Corporation: nomorals.autonomy.department."""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("autonomy_department", description="autonomy department: health, metrics, learning, QA. Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action":"str — health|metrics|learning|qa|status|ladder|why_last|why_list|preemptions|usage|usage_rate|rhythm|store (reads only; writes via CLI/endpoint)"})
    def _tool(action: str="health") -> dict[str, Any]:
        from ..autonomy import department as _d
        if action=="health":
            fn=getattr(_d,"health",None) or getattr(_d,"autonomy_health",None) or getattr(_d,"department_status")
            return {"ok":True,"health":fn()}
        if action=="metrics":
            return {"ok":True,"metrics":_d.metrics()}
        if action=="learning":
            return {"ok":True,"learning":_d.learning_stats()}
        if action=="qa":
            qa=_d.qa_self_check(); return {"ok":bool(qa.get("ok",True)),"qa":qa}
        # Wave 271: parity-query reads delegate (owner-sovereign
        # brain surface supplies local scope); writes stay off the
        # brain tool and are named, never faked.
        from ..autonomy.query import READS, autonomy_query
        if not isinstance(action, str):
            return {"ok":False,"error":"action must be a string"}
        if action in READS:
            out = autonomy_query(action, tenant_id="local-tool",
                                 owner_id="owner")
            return out if out.get("ok") else {
                "ok": False, "error": out.get("error"),
                "error_kind": out.get("error_kind")}
        return {"ok":False,"error":f"unknown or write action {action!r} — brain tool is reads-only","actions":["health","metrics","learning","qa",*READS]}
    return _tool
