"""community department tool surface (wave 8). Corporation: nomorals.community.department.

Owner surface only — deliberately NOT in the community allowlist
registry (nomorals/community/registry.py), so a community agent
cannot reach department health/metrics/learning/QA.
"""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("community_department", description="community department: health, metrics, learning, QA. Complete corporation, standalone-proven, learns success and failure. Owner surface, not in the community allowlist.", capability="fs.read", parameters={"action":"str — health|metrics|learning|qa|capabilities|department_status|demo|speed_proof"})
    def _tool(action: str="health") -> dict[str, Any]:
        from ..community import department as _d
        if action in ("health","metrics","learning","qa","capabilities","department_status","demo","speed_proof"):
            return _d.run_community_department(action)
        return {"ok":False,"error":f"unknown action {action!r}","actions":["health","metrics","learning","qa","capabilities","department_status","demo","speed_proof"]}
    return _tool
