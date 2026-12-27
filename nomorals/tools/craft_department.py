"""craft department tool surface (wave 11; parity wave 283).

Corporation: nomorals.craft.department. Legacy verbs keep their
exact shapes; every other parity verb delegates to the one
validated query (nomorals.craft.query) under the local tool
scope.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

_LEGACY = ("health", "qa", "speed", "parallel", "demo",
           "learning", "status", "capabilities", "backends")


def register(registry: Any) -> Any:
    @registry.register(
        "craft_department",
        description="craft department: health, QA, speed, parallel lanes, demo, learning, capabilities, honest backends, plus parity verbs (levels/level/derive/seed_domains/compose/...). Complete corporation, standalone-proven, learns success and failure under true labels.",
        capability="fs.read",
        parameters={"action": "str \u2014 health|qa|speed|parallel|demo|learning|status|capabilities|backends or a craft parity action",
                    "goal": "str \u2014 compose goal",
                    "preset": "str \u2014 composer preset",
                    "limit": "int \u2014 page size"})
    def _tool(action: str = "health", **kw: Any) -> dict[str, Any]:
        from ..craft import department as _d
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        if not kw and action in _LEGACY:
            return _d.run_craft_department(action)
        from ..craft.query import CRAFT_QUERY_ACTIONS, craft_query
        act = action.strip().lower().replace("-", "_")
        if act in CRAFT_QUERY_ACTIONS:
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return craft_query(act, **kw)
        return {"ok": False,
                "error": f"unknown action {action!r}",
                "actions": list(_LEGACY)
                + list(CRAFT_QUERY_ACTIONS)}
    return _tool
