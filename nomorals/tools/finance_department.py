"""finance department tool surface (wave 11B). Corporation: nomorals.finance.department."""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("finance_department", description="finance department: health, metrics, learning, QA, proof, ledger audit. Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action":"str — health|metrics|learning|qa|proof|audit"})
    def _tool(action: str="health") -> dict[str, Any]:
        from ..finance import department as _d
        if action=="health":
            return {"ok":True,"health":_d.health()}
        if action=="metrics":
            return {"ok":True,"metrics":_d.metrics()}
        if action=="learning":
            return {"ok":True,"learning":_d.learning_stats()}
        if action=="qa":
            qa=_d.qa_self_check(); return {"ok":bool(qa.get("ok",True)),"qa":qa}
        if action=="proof":
            proof=_d.self_proof(); return {"ok":bool(proof.get("ok",True)),"proof":proof}
        if action=="audit":
            from ..finance.budgets import finance_paths
            from ..finance.ledger import Ledger
            ledger_path,_=finance_paths(None)
            return {"ok":True,"audit":_d.audit_ledger(Ledger(ledger_path))}
        return {"ok":False,"error":f"unknown action {action!r}","actions":["health","metrics","learning","qa","proof","audit"]}
    return _tool
