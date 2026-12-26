"""system_profile_department tool surface (wave 10, parity 268).

Thin registration wrapper: the corporation is
:mod:`nomorals.system_profile.department` and the validated parity
composition is :mod:`nomorals.system_profile.query`; this module
only puts its ``system_profile_department`` tool on the registry
surface the brain calls. Legacy department actions keep their
shapes (reshaped from the parity query, so a corrupt ledger is
refused by name and never emptied); every other read delegates to
the parity query (scoped reads need tenant_id + owner_id,
fail-closed). Write-class actions (refresh/invalidate/command/
dispatch) are refused by name here; they stay on the owner
surface (CLI/endpoint). Legacy qa/demo/doctor keep working.
"""
from __future__ import annotations

from typing import Any

__all__ = ["department_result", "register"]

_LEGACY = ("health", "status", "metrics", "learning", "stats",
           "targets", "audit", "history", "snapshots", "qa",
           "demo", "doctor", "speed_proof", "specialists",
           "pipeline", "capabilities")
_SCOPE = {"tenant_id": "local", "owner_id": "owner"}


def department_result(action: Any, **fields: Any) -> dict[str, Any]:
    """Legacy department shapes, delegated to the parity query."""
    from ..system_profile.query import system_profile_query

    if not isinstance(action, str) or not action.strip():
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a non-empty string"}
    act = action.strip().lower().replace("-", "_")
    if act not in _LEGACY:
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown system_profile department action"}

    def q(name: str, **extra: Any) -> dict[str, Any]:
        return system_profile_query(
            name, **{**_SCOPE, **fields, **extra})

    if act in ("health", "status"):
        out = q("health")
        return {"ok": True, **out["health"]} if out.get("ok") \
            else out
    if act == "metrics":
        out = q("metrics")
        return {"ok": True, "metrics": out["metrics"]} \
            if out.get("ok") else out
    if act in ("learning", "stats", "targets"):
        out = q("learning")
        return {"ok": True, **out["learning"]} if out.get("ok") \
            else out
    if act == "qa":
        out = q("qa", limit=100000)
        if not out.get("ok"):
            return out
        return {"ok": out["qa_ok"],
                "qa": {"department": "system_profile",
                       "ok": out["qa_ok"], "checks": out["items"]}}
    if act in ("demo", "doctor", "speed_proof"):
        out = q("proof")
        return {"ok": out["proof"]["ok"], "proof": out["proof"]} \
            if out.get("ok") else out
    if act in ("specialists", "pipeline", "capabilities"):
        specialists = q("specialists", limit=100000)
        pipeline = q("pipeline", limit=100000)
        if not specialists.get("ok"):
            return specialists
        if not pipeline.get("ok"):
            return pipeline
        return {"ok": True,
                "specialists": {
                    row["specialist"]: {
                        k: v for k, v in row.items()
                        if k != "specialist"}
                    for row in specialists["items"]},
                "pipeline": pipeline["items"]}
    if act == "audit":
        out = q("audit", limit=100000)
        return {"ok": True, "audit": out["audit"]} \
            if out.get("ok") else out
    out = q("history", limit=100000)
    return {"ok": True, "snapshot_history": out["snapshot_history"]} \
        if out.get("ok") else out


def register(registry: Any) -> Any:
    @registry.register(
        "system_profile_department",
        description=(
            "system_profile department: health, metrics (durable "
            "ledger), learning + evolution targets, audit/snapshot "
            "history, QA, parallel-probe/owner-read speed proofs, "
            "pipeline specialists and parity query reads (status/"
            "apps/gaps/store/...). Complete corporation, "
            "standalone-proven; refresh/invalidate writes are "
            "owner-surface only. (The machine profile itself is "
            "the system_profile tool.)"),
        capability="fs.read",
        parameters={
            "action": "str — health|status|metrics|learning|"
                      "targets|audit|history|qa|demo|doctor|"
                      "speed-proof|specialists|pipeline or a "
                      "parity query read",
            "contains": "str — rows filter",
            "tenant_id": "str — scoped-read tenant",
            "owner_id": "str — scoped-read owner",
            "limit": "int — page size",
            "offset": "int — page offset",
        })
    def _tool(action: str = "health", **fields: Any) -> dict[str, Any]:
        from ..system_profile.query import (
            system_profile_is_write, system_profile_query)

        if isinstance(action, str) and action.strip().lower() \
                .replace("-", "_") in _LEGACY and not fields:
            return department_result(action)
        if system_profile_is_write(action) and not (
                isinstance(action, str) and action.strip().lower()
                .replace("-", "_") in ("qa", "demo", "doctor",
                                       "speed_proof")):
            return {"ok": False, "error_kind": "refused",
                    "error": "system_profile writes are "
                             "owner-surface only; the department "
                             "tool is read-only"}
        if isinstance(action, str) and action.strip().lower() \
                .replace("-", "_") in _LEGACY:
            return department_result(action, **fields)
        return system_profile_query(action, **fields)

    return _tool
