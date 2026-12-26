"""context department tool surface (wave 8; parity wave 277).

Corporation: nomorals.context.department. Legacy verbs
health/metrics/learning/qa keep their exact shapes; every
other parity verb delegates to the one validated query
(nomorals.context.query) under the local tool scope.
"""
from __future__ import annotations
from typing import Any
__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register("context_department", description="context department: scope isolation, health, metrics, learning, QA, plus parity verbs (status/snapshots/build/compress/tokens/scope_check/...). Complete corporation, standalone-proven, learns success and failure.", capability="fs.read", parameters={"action": "str — health|metrics|learning|qa or a context parity action", "text": "str — content/plain words", "name": "str — snapshot/outcome name", "sections": "list — section objects", "records": "list — tagged records", "chat_key": "str — room scope", "limit": "int — page size"})
    def _tool(action: str = "health", **kw: Any) -> dict[str, Any]:
        from ..context import department as _d
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        if not kw:
            if action == "health":
                return {"ok": True, "health": _d.health()}
            if action == "metrics":
                return {"ok": True, "metrics": _d.metrics()}
            if action == "learning":
                return {"ok": True, "learning": _d.learning_stats()}
            if action == "qa":
                qa = _d.qa_self_check()
                return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..context.query import CONTEXT_QUERY_ACTIONS
        from ..context.query import context_query

        act = action.strip().lower().replace("-", "_")
        if act in CONTEXT_QUERY_ACTIONS:
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return context_query(act, **kw)
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning", "qa"]
                + list(CONTEXT_QUERY_ACTIONS)}
    return _tool
