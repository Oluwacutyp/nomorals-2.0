"""craftlibs department tool surface (wave 7, full surface wave 13).

Corporation: ``nomorals.craftlibs.department``. Wave-13 expands
the thin 4-action surface (health|metrics|learning|qa) to the
department's full dispatch: health, metrics, learning, qa,
status, capabilities, demo, speed-proof, specialists, doctor,
self-test, batch. Unknown actions return ``ok: False`` naming
the real actions (never a silent no-op).
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

ACTIONS = ("health", "metrics", "learning", "qa", "status",
           "capabilities", "demo", "speed-proof", "specialists",
           "doctor", "self-test", "batch")


def register(registry: Any) -> Any:
    @registry.register(
        "craftlibs_department",
        description="craftlibs department: health, metrics, learning, QA, status, capabilities, demo, speed-proof, specialists, doctor, self-test, batch. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|specialists|doctor|self-test|batch",
                    "args": "str (optional) — JSON job list for batch"})
    def _tool(action: str = "health",
              args: str = "") -> dict[str, Any]:
        from ..craftlibs.department import run_craftlibs_department
        try:
            return run_craftlibs_department(action, args)
        except ValueError as exc:
            return {"ok": False, "error": str(exc),
                    "actions": list(ACTIONS)}
    return _tool
