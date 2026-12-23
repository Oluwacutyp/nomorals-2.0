"""builders_proxy department tool surface (wave 5).

Thin registration wrapper: the corporation is
:mod:`nomorals.builders_proxy.department`; this module only puts its
``builders_proxy_department`` tool on the registry surface the brain calls.
Actions: health | metrics | learning | qa.  Also wires the wave-14
``builders_proxy_traffic`` tool from the department register (the
other department verbs already ride other surfaces — filtering
proxy, never double-register).
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "builders_proxy_department",
        description=("builders_proxy department: health, metrics, learning "
                     "stats and QA self-check. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="net.out",
        parameters={"action": "str — health|metrics|learning|qa"},
    )
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..builders_proxy import department as _d

        if action == "health":
            return {"ok": True, "health": _d.builders_proxy_health()}
        if action == "metrics":
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "qa":
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa"]}

    # Wave-14 traffic tool: delegate to the department register
    # through a filtering proxy so exactly one new tool lands.
    class _TrafficOnly:
        context = getattr(registry, "context", None)

        def register(self, name: str, **kwargs: Any) -> Any:
            if name != "builders_proxy_traffic":
                return lambda fn: fn
            return registry.register(name, **kwargs)

    from ..builders_proxy.department import register as _dept_register

    _dept_register(_TrafficOnly())
    return _tool
