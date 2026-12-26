"""console department tool surface (wave 6; parity wave 278).

Corporation: nomorals.console.department. Legacy verbs
health/metrics/learning/qa keep their exact shapes; every
other parity verb delegates to the one validated query
(nomorals.console.query) under the local tool scope.
"""
from __future__ import annotations
from typing import Any
__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register("console_department", description="console department: health, metrics, learning, QA, plus parity verbs (status/themes/search/run/dashboard/widgets/transcript/failures/...). Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action": "str — health|metrics|learning|qa or a console parity action", "text": "str — command/plain words", "name": "str — theme/recording/export/outcome name", "snapshot": "dict — dashboard snapshot", "events": "list — transcript/recording events", "limit": "int — page size"})
    def _tool(action: str = "health", **kw: Any) -> dict[str, Any]:
        from ..console import department as _d
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        if not kw:
            if action == "health":
                fn = getattr(_d, "health", None) or getattr(_d, "console_health", None) or getattr(_d, "department_status")
                return {"ok": True, "health": fn()}
            if action == "metrics":
                return {"ok": True, "metrics": _d.metrics()}
            if action == "learning":
                return {"ok": True, "learning": _d.learning_stats()}
            if action == "qa":
                qa = _d.qa_self_check()
                return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..console.query import CONSOLE_QUERY_ACTIONS
        from ..console.query import console_query

        act = action.strip().lower().replace("-", "_")
        if act in CONSOLE_QUERY_ACTIONS:
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return console_query(act, **kw)
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa"]
                + list(CONSOLE_QUERY_ACTIONS)}
    return _tool
