"""tier0_rollback department tool surface (wave 14, parity wave 262).

Thin registration wrapper: the corporation is
:mod:`nomorals.tier0_rollback.corporation` and the validated
parity composition is :mod:`nomorals.tier0_rollback.query`;
this module only puts its ``tier0_rollback_department`` tool
on the registry surface the brain calls. Legacy actions
health | metrics | learning | qa keep their shapes; every
other read action delegates to the parity query (scoped reads
need tenant_id + owner_id, fail-closed). Read-only: rollback
execution stays on the department's own owner surface
(endpoint/CLI/plain command), never a brain tool side effect
— write actions are refused by name here.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    """Register the ``tier0_rollback_department`` tool."""
    @registry.register(
        "tier0_rollback_department",
        description=("tier0 rollback department: health, metrics, "
                     "learning stats, QA self-check and parity "
                     "query reads (status/list/promotion/history/"
                     "plan/audit/graph/recover/export/...). "
                     "Complete corporation, standalone-proven, "
                     "learns success and failure. Rollback "
                     "execution is owner-surface only."),
        capability="fs.read",
        parameters={
            "action": "str — health|metrics|learning|qa or a "
                      "tier0_rollback parity query read",
            "name": "str — promotion name (promotion/history)",
            "names": "list[str] — plan selection",
            "status": "str — list status filter",
            "contains": "str — list name/description filter",
            "tenant_id": "str — scoped-read tenant",
            "owner_id": "str — scoped-read owner",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def _tool(action: str = "health", **fields: Any) -> dict[str, Any]:
        from ..tier0_rollback import corporation as _d

        if action == "health" and not fields:
            return {"ok": True, "health": _d.health()}
        if action == "metrics" and not fields:
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning" and not fields:
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "qa" and not fields:
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..tier0_rollback.query import (
            tier0_rollback_is_write, tier0_rollback_query)
        if tier0_rollback_is_write(action):
            return {"ok": False,
                    "error": "rollback execution stays on the "
                             "department owner surface, never a "
                             "brain tool side effect",
                    "error_kind": "refused"}
        return tier0_rollback_query(action, **fields)

    return _tool
