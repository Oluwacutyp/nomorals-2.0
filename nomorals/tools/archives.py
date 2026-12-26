"""archives department tool surface (wave 5; parity wave 280).

Thin registration wrapper: the corporation is
:mod:`nomorals.archives.department`; this module only puts its
``archives_department`` tool on the registry surface the brain
calls. Legacy verbs health/metrics/learning/qa keep their exact
shapes; every other parity verb delegates to the one validated
query (nomorals.archives.query) under the local tool scope.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "archives_department",
        description=("archives department: health, metrics, "
                     "learning stats and QA self-check, plus "
                     "parity verbs (status/bundles/bundle_create/"
                     "bundle_verify/index_search/...). Complete "
                     "corporation, standalone-proven, learns "
                     "success and failure."),
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa "
                              "or an archives parity action",
                    "name": "str — bundle name",
                    "members": "list — {name, text} members",
                    "limit": "int — page size"},
    )
    def _tool(action: str = "health", **kw: Any) -> dict[str, Any]:
        from ..archives import department as _d

        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        if not kw:
            if action == "health":
                return {"ok": True,
                        "health": _d.archives_health()}
            if action == "metrics":
                return {"ok": True, "metrics": _d.metrics()}
            if action == "learning":
                return {"ok": True,
                        "learning": _d.learning_stats()}
            if action == "qa":
                qa = _d.qa_self_check()
                return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..archives.query import ARCHIVES_QUERY_ACTIONS
        from ..archives.query import archives_query

        act = action.strip().lower().replace("-", "_")
        if act in ARCHIVES_QUERY_ACTIONS:
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return archives_query(act, **kw)
        return {"ok": False,
                "error": f"unknown action {action!r}",
                "actions": ["health", "metrics", "learning",
                            "qa"]
                + list(ARCHIVES_QUERY_ACTIONS)}

    return _tool
