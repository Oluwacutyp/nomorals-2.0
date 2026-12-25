"""profile-runtime department tool surface (wave 9)."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register("profile_runtime", description="profile-runtime department: runtime, meanings, gaps, doctor, capability invariants, health, QA, speed, learning.", capability="fs.read", parameters={"action": "str — runtime|meanings|gaps|doctor|capability|health|qa|speed|learning"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..core import runtune as _r
        if action in ("health", "status", "runtime"):
            return _r.health()
        if action == "qa":
            return _r.qa_self_check()
        fn = getattr(_r, "run_profile_runtime", None)
        if fn is not None:
            return fn(action)
        return {"department": "profile_runtime", "action": action, "status": _r.profile_department_status()}
    return _tool
