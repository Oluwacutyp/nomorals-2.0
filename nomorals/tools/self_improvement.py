"""self_improvement department tool surface (wave 5, parity 264).

Thin registration wrapper: the corporation is
:mod:`nomorals.self_improvement.department` and the validated
parity composition is :mod:`nomorals.self_improvement.query`;
this module only puts its ``self_improvement_department`` tool
on the registry surface the brain calls. Legacy actions
health | metrics | learning | brief | targets | qa | proof keep
their shapes; every other read action delegates to the parity
query (scoped reads need tenant_id + owner_id, fail-closed).
Write actions (record/search_demo/command; proof keeps its
legacy light shape) are refused by name here — recording
outcomes stays on the owner surface.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "self_improvement_department",
        description=("self_improvement department: health, "
                     "metrics, learning stats, evolution brief, "
                     "targets, QA and parity query reads "
                     "(status/pipeline/deep_eval/verification/"
                     "experiments/store/workers/...). Complete "
                     "corporation, standalone-proven, honest "
                     "verified/unverified evidence."),
        capability="db.read",
        parameters={
            "action": "str — health|metrics|learning|brief|"
                      "targets|qa|proof or a parity query read",
            "contains": "str — pipeline/targets filter",
            "tenant_id": "str — scoped-read tenant",
            "owner_id": "str — scoped-read owner",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def _tool(action: str = "health", **fields: Any) -> dict[str, Any]:
        from ..self_improvement import department as _d

        if action == "health" and not fields:
            return {"ok": True, "health": _d.health()}
        if action == "metrics" and not fields:
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning" and not fields:
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "brief" and not fields:
            return {"ok": True, "brief": _d.evolution_brief(limit=10)}
        if action == "targets" and not fields:
            return {"ok": True, "targets": _d.evolution_targets(10)}
        if action == "proof" and not fields:
            return {"ok": True, "proof": _d.self_proof(full=False)}
        if action == "qa" and not fields:
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..self_improvement.query import (
            self_improvement_is_write, self_improvement_query)

        if self_improvement_is_write(action):
            return {"ok": False, "error_kind": "refused",
                    "error": "self_improvement writes are "
                             "owner-surface only; the "
                             "department tool is read-only"}
        return self_improvement_query(action, **fields)

    return _tool
