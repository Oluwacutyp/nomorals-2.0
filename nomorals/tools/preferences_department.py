"""preferences department tool surface (wave 7).

Corporation: nomorals.preferences.department.  Wave 229: delegates
to the one composed ``preferences_query``; legacy shapes kept,
garbage actions refused by name without echoing caller text.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "preferences_department",
        description="preferences department: health, metrics, "
                    "learning, QA. Complete corporation, "
                    "standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..preferences.query import preferences_query

        if action is not None and not isinstance(action, str):
            return {"ok": False,
                    "error": "action must be a string",
                    "actions": ["health", "metrics", "learning",
                                "qa"]}
        verb = (action or "health").strip().lower()
        if verb not in ("health", "metrics", "learning", "qa"):
            return {"ok": False,
                    "error": "unknown action",
                    "actions": ["health", "metrics", "learning",
                                "qa"]}
        out = preferences_query(verb)
        if not out.get("ok"):
            return {"ok": False,
                    "error": out.get("error")
                    or "preferences failed",
                    "actions": ["health", "metrics", "learning",
                                "qa"]}
        if verb == "health":
            return {"ok": True, "health": out["health"]}
        if verb == "metrics":
            return {"ok": True, "metrics": out["metrics"]}
        if verb == "learning":
            return {"ok": True, "learning": out["learning"]}
        qa = out["qa"]
        return {"ok": bool(qa.get("ok", True)), "qa": qa}

    return _tool
