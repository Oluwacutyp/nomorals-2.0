"""execbox department tool surface (wave 5).

Thin registration wrapper: the corporation is
:mod:`nomorals.execbox.department`; this module only puts its
``execbox_department`` tool on the registry surface the brain calls.
Actions: health | metrics | learning | qa | languages.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "execbox_department",
        description=("execbox department: health, metrics, learning "
                     "stats and QA self-check. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|languages"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..execbox import department as _d

        if action == "health":
            return {"ok": True, "health": _d.execbox_health()}
        if action == "metrics":
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "languages":
            from ..execbox import CodeRunner

            langs = CodeRunner(None).languages()
            return {"ok": True, "registered": len(langs),
                    "available": sorted(
                        n for n, info in langs.items() if info.available),
                    "languages": [info.to_dict()
                                  for info in langs.values()]}
        if action == "qa":
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa",
                            "languages"]}

    return _tool
