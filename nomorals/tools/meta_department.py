"""meta_department tool surface (wave 13, parity 267).

Thin registration wrapper: the corporation is
:mod:`nomorals.meta.department` and the validated parity
composition is :mod:`nomorals.meta.query`; this module only puts
its ``meta_department`` tool on the registry surface the brain
calls. Legacy dispatch reads health | metrics | learning |
catalogue | verify | diff | qa keep their shapes; every other
read action delegates to the parity query (scoped reads need
tenant_id + owner_id, fail-closed). Write-class actions
(scan/reconcile/snapshot/proof/command/dispatch — the expensive
full-tree scan and snapshot writes) are refused by name here;
they stay on the owner surface (CLI/endpoint).
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

_LEGACY_READS = ("health", "metrics", "learning", "catalogue",
                 "verify", "diff", "qa")
_LEGACY_FIELDS = {"root", "path", "status", "keyword", "full",
                  "limit", "workers"}


def register(registry: Any) -> Any:
    @registry.register(
        "meta_department",
        description=(
            "Meta department: verified organ catalogue "
            "(wired/dormant/partial), catalogue verify, health, "
            "metrics, learning, snapshot drift, QA and parity "
            "query reads (status/entries/find/status_counts/"
            "store/...). Complete corporation, standalone-proven; "
            "full-tree scan and snapshot writes are owner-surface "
            "only."),
        capability="db.read",
        parameters={
            "action": "str — health|metrics|learning|catalogue|"
                      "verify|diff|qa or a parity query read",
            "keyword": "str — catalogue search",
            "status": "str — wired|dormant|partial filter",
            "contains": "str — entries filter",
            "tenant_id": "str — scoped-read tenant",
            "owner_id": "str — scoped-read owner",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def _tool(action: str = "health", **fields: Any) -> dict[str, Any]:
        from ..meta.query import meta_is_write, meta_query

        if meta_is_write(action):
            return {"ok": False, "error_kind": "refused",
                    "error": "meta writes and the full-tree scan "
                             "are owner-surface only; the "
                             "department tool is read-only"}
        if isinstance(action, str) \
                and action.strip().lower() in _LEGACY_READS \
                and set(fields) <= _LEGACY_FIELDS \
                and "path" not in fields:
            from ..meta.department import dispatch

            return dispatch(action.strip().lower(), **fields)
        return meta_query(action, **fields)

    return _tool
