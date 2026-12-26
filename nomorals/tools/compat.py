"""compat department tool surface (wave 5, parity query wave 249).

Thin registration wrapper: the corporation is
:mod:`nomorals.compat.department`; this module only puts its
``compat_department`` tool on the registry surface the brain calls.
Every action delegates to the parity query
(:func:`nomorals.compat.query.compat_query`) — the same composition
CLI and the HTTP endpoint use. Legacy actions health | metrics |
learning | qa keep their exact return shapes; the full query
surface (status/features/binaries/feature/binary/report/
environment/readiness/plan/history/diff/capture/prune/refresh/
register/unregister/load/command) returns the query dict.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

_ACTIONS = ["health", "metrics", "learning", "qa", "status", "home",
            "actions", "help", "features", "binaries", "specialists",
            "feature", "binary", "report", "environment", "readiness",
            "plan", "history", "diff", "capture", "prune", "refresh",
            "register_feature", "register_binary",
            "unregister_feature", "unregister_binary", "load",
            "command"]


def register(registry: Any) -> Any:
    @registry.register(
        "compat_department",
        description=("compat department: optional-dependency and "
                     "binary census, health, metrics, learning "
                     "stats, QA, environment/readiness/plan, "
                     "snapshot history. Complete corporation, "
                     "standalone-proven, learns success and failure."),
        capability="fs.read",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "name": "str — feature/binary name (optional)",
            "text": "str — plain-words command or filter (optional)",
            "label": "str — snapshot label (optional)",
            "limit": "int — page size (optional)",
            "offset": "int — page offset (optional)",
        },
    )
    def _tool(action: str = "health", name: str = "", text: str = "",
              label: str = "", limit: int = 20,
              offset: int = 0) -> dict[str, Any]:
        from ..compat.query import compat_query

        fields: dict[str, Any] = {"limit": limit, "offset": offset}
        if name:
            fields["name"] = name
        if text:
            fields["text"] = text
        if label:
            fields["label"] = label
        out = compat_query(action, **fields)
        if action == "health" and out.get("ok"):
            return {"ok": True, "health": out["health"]}
        if action == "metrics" and out.get("ok"):
            return {"ok": True, "metrics": out["metrics"]}
        if action == "learning" and out.get("ok"):
            return {"ok": True, "learning": out["learning"]}
        if action == "qa":
            qa = out.get("qa") or {}
            return {"ok": bool(qa.get("ok", out.get("ok"))), "qa": qa}
        if not out.get("ok") and out.get("error") == \
                "unknown compat action":
            return {"ok": False, "error": "unknown action",
                    "error_kind": "bad_input", "actions": _ACTIONS}
        return out

    return _tool
