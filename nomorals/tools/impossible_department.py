"""impossible department tool surface (wave 8). Corporation: nomorals.impossible.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]
def register(registry: Any) -> Any:
    @registry.register("impossible_department", description="impossible department: health, metrics, learning, QA, census. Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action": "str — health|metrics|learning|qa|census|capabilities|demo|speed_proof"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..impossible import department as _d
        if action == "health":
            return {"ok": True, "health": _d.health()}
        if action == "metrics":
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "qa":
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        if action in ("census", "capabilities", "demo", "speed_proof",
                      "department_status"):
            out = _d.run_impossible_department(action)
            return {"ok": bool(out.get("ok", True)), action: out["result"]}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa",
                            "census", "capabilities", "demo",
                            "speed_proof", "department_status"]}
    return _tool
