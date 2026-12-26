"""tui department tool surface (wave 14).

Thin registration wrapper: the corporation is
:mod:`nomorals.tui.department`; this module only puts its
``tui_department`` tool on the registry surface the brain calls.
Actions: health | metrics | learning | qa, plus every wave-274
parity-query read. The interactive terminal itself stays on
``nm tui``; this is the read-only department surface.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    """Register the ``tui_department`` tool."""
    @registry.register(
        "tui_department",
        description=("tui department: health, metrics, learning "
                     "stats and QA self-check. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..tui import department as _d

        if action == "health":
            return {"ok": True, "health": _d.health()}
        if action == "metrics":
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "qa":
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        # Wave 274: parity-query reads delegate (reads only;
        # writes named, never faked on the brain tool).
        from ..tui.query import READS, tui_query
        if isinstance(action, str) and action in READS:
            return tui_query(action, tenant_id="local-tool",
                             owner_id="owner")
        return {"ok": False,
                "error": f"unknown or write action {action!r} "
                         "— brain tool is reads-only",
                "actions": ["health", "metrics", "learning", "qa"]}

    return _tool
