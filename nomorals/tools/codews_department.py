"""codews department tool surface (wave 7; parity wave 289).

Corporation: nomorals.codews.department. Legacy
health|metrics|learning|qa shapes preserved with no kwargs;
parity verbs delegate to nomorals.codews.query.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "codews_department",
        description="codews department: health, metrics, "
                    "learning, QA + parity query (status, "
                    "specialists, capabilities, formats, "
                    "compute, transform, detect, "
                    "explain_parse, patch_review, "
                    "patch_split, sizing, store, proof). "
                    "Complete corporation, standalone-proven, "
                    "learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|"
                              "qa|parity verbs (see "
                              "CODEWS_QUERY_ACTIONS)"})
    def _tool(action: str = "health",
              **kwargs: Any) -> dict[str, Any]:
        from ..codews import department as _d
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        act = action.strip().lower().replace("-", "_")
        if act in ("health", "metrics", "learning", "qa") \
                and not kwargs:
            if act == "health":
                return {"ok": True, "health": _d.health()}
            if act == "metrics":
                return {"ok": True, "metrics": _d.metrics()}
            if act == "learning":
                return {"ok": True,
                        "learning": _d.learning_stats()}
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..codews.query import CODEWS_QUERY_ACTIONS, codews_query
        if act in CODEWS_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            return codews_query(act, **kwargs)
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown codews_department action",
                "actions": ["health", "metrics", "learning",
                            "qa"] + list(CODEWS_QUERY_ACTIONS)}
    return _tool
