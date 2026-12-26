"""plugins department tool surface (wave 8; parity wave 284).

Corporation: nomorals.plugins.department. Legacy verbs keep
their exact shapes; every other parity verb delegates to the
one validated query (nomorals.plugins.query) under the local
tool scope.
"""
from __future__ import annotations
from typing import Any
__all__ = ["register"]

_LEGACY = ("health", "metrics", "learning", "qa")


def register(registry: Any) -> Any:
    @registry.register(
        "plugins_department",
        description="plugins department: health, metrics, learning, QA, plus parity verbs (manifest_validate/version_check/dependency_order/render_card/...). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str \u2014 health|metrics|learning|qa or a plugins parity action",
                    "manifest": "dict \u2014 manifest object",
                    "version": "str \u2014 version to check",
                    "limit": "int \u2014 page size"})
    def _tool(action: str = "health", **kw: Any) -> dict[str, Any]:
        from ..plugins import department as _d
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        if not kw:
            if action == "health":
                fn = getattr(_d, "health", None) or getattr(
                    _d, "plugins_health", None) or getattr(
                    _d, "department_status")
                return {"ok": True, "health": fn()}
            if action == "metrics":
                return {"ok": True, "metrics": _d.metrics()}
            if action == "learning":
                return {"ok": True, "learning": _d.learning_stats()}
            if action == "qa":
                qa = _d.qa_self_check()
                return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..plugins.query import (PLUGINS_QUERY_ACTIONS,
                                     plugins_query)
        act = action.strip().lower().replace("-", "_")
        if act in PLUGINS_QUERY_ACTIONS:
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return plugins_query(act, **kw)
        return {"ok": False,
                "error": f"unknown action {action!r}",
                "actions": list(_LEGACY)
                + list(PLUGINS_QUERY_ACTIONS)}
    return _tool
