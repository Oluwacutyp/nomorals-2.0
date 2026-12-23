"""bench department tool surface (wave 5).

Thin registration wrapper over :mod:`nomorals.bench`.
Actions: status | metrics | learning | doctor | history.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "bench_department",
        description=("Bench department: status, metrics, learning "
                     "stats, doctor and run history. Parallel lanes, "
                     "honest baselines, learns success and failure."),
        capability="fs.read",
        parameters={"action": "str — status|metrics|learning|doctor|history|dept-speed"},
    )
    def _tool(action: str = "status") -> dict[str, Any]:
        from .. import bench as _b

        if action == "status":
            return {"ok": True, "status": _b.department_status()}
        if action == "metrics":
            return {"ok": True, "metrics": _b.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _b.learning_stats()}
        if action == "doctor":
            return {"ok": True, "doctor": _b.doctor()}
        if action in ("dept-speed", "dept_speed", "speed-proof"):
            return {"ok": True, "speed_proofs": _b.department_speed_proofs()}
        if action == "history":
            return {"ok": True, "history": _b.run_history()}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["status", "metrics", "learning", "doctor",
                            "history", "dept-speed"]}

    return _tool
