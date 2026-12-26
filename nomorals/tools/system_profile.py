"""System profile — the live machine profile, as a brain tool.

Parity wave 268: delegates to
:func:`nomorals.system_profile.query.system_profile_query` (the
validated composition over the department) and reshapes to the
legacy tool shapes, so the ``/sysprofile`` chat surface and the
brain keep their keys. Identity/path content (hostname, IPs,
resolvers, serials, app paths) is stripped by the query and never
echoed here. Passing tenant_id/owner_id (or parity paging fields)
returns the parity result directly; scoped reads fail closed
without tenant + owner. Strict types: ``"false"`` is never truthy,
``max_age_s=0`` always revalidates, apps ``limit=0`` is unlimited,
garbage types are named, never coerced or char-split.

Actions: show, line, refresh, gaps, live, cached, health, stats,
apps, targets, audit, history, pipeline, specialists, qa, demo,
doctor — plus parity reads when scoped.
"""
from __future__ import annotations

import math
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "system_profile", "system_profile_sync"]

_ACTIONS = ("show", "line", "refresh", "gaps", "live",
            "cached", "health", "stats", "apps", "targets",
            "audit", "history", "pipeline", "specialists", "qa",
            "demo", "doctor")
_LEGACY_FIELDS = {"configured_kind", "public_ip", "max_age_s",
                  "query", "limit"}
_PARITY_FIELDS = {"tenant_id", "owner_id", "actor_id", "offset",
                  "contains", "text", "args", "full", "workers",
                  "probe_timeout_s", "root", "path"}
_SCOPE = {"tenant_id": "local", "owner_id": "owner"}


def _strict(kwargs: dict[str, Any]) -> None:
    if "public_ip" in kwargs and not isinstance(
            kwargs["public_ip"], bool):
        raise ValueError("public_ip must be a boolean")
    if "configured_kind" in kwargs and not isinstance(
            kwargs["configured_kind"], str):
        raise ValueError("configured_kind must be a string")
    if "query" in kwargs and not isinstance(kwargs["query"], str):
        raise ValueError("query must be a string")
    if "max_age_s" in kwargs:
        value = kwargs["max_age_s"]
        if isinstance(value, bool) or not isinstance(
                value, (int, float)) \
                or not math.isfinite(float(value)) or value < 0:
            raise ValueError(
                "max_age_s must be a number at least 0 "
                "(0 = always revalidate)")
    if "limit" in kwargs:
        value = kwargs["limit"]
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0:
            raise ValueError(
                "limit must be an integer at least 0 "
                "(0 = unlimited for apps)")


def system_profile(action: str = "show",
                   **kwargs: Any) -> dict[str, Any]:
    """The system-profile family, as a plain function (sync)."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    action = action.strip().lower().replace("-", "_")
    unknown = sorted(set(kwargs) - _LEGACY_FIELDS - _PARITY_FIELDS)
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    _strict(kwargs)
    from ..system_profile.query import system_profile_query

    if set(kwargs) & _PARITY_FIELDS or action not in _ACTIONS:
        fields = dict(kwargs)
        if fields.get("limit") == 0:
            fields["limit"] = 100000  # legacy apps 0 = unlimited
        return system_profile_query(action, **fields)

    def q(act: str, **fields: Any) -> dict[str, Any]:
        out = system_profile_query(act, **{**_SCOPE, **fields})
        if not out.get("ok"):
            raise RuntimeError(out.get("error") or "failed")
        return out

    if action == "line":
        out = q("line")
        return {"ok": True, "line": out["line"],
                "detected_kind": out["detected_kind"]}
    if action == "gaps":
        out = q("gaps", limit=100000)
        return {"ok": True, "gaps": out["gaps"],
                "count": out["count"]}
    if action == "refresh":
        out = q("refresh", full=True, limit=100000)
        return {"ok": True, "profile": out["profile"],
                "text": out["text"], "changed": out["changed"],
                "changed_keys": out["changed_keys"]}
    if action == "cached":
        out = q("cached", full=True,
                max_age_s=kwargs.get("max_age_s", 60.0))
        return {"ok": True, "profile": out["profile"],
                "text": out["text"], "line": out["line"],
                "detected_at": out["profile"].get("detected_at")}
    if action == "health":
        out = q("health")
        return {"ok": out["health"]["status"] != "degraded",
                "health": out["health"]}
    if action == "stats":
        out = q("stats")
        return {"ok": True, "metrics": out["metrics"],
                "learning": out["learning"]}
    if action in ("targets", "audit", "history", "pipeline",
                  "specialists", "qa", "demo", "doctor"):
        from .system_profile_department import department_result
        return department_result(action)
    if action == "apps":
        limit = kwargs.get("limit", 0)
        out = q("apps", query=kwargs.get("query", ""),
                limit=limit or 100000)
        return {"ok": True, "count": out["total"],
                "apps": out["items"], "cache": out["cache"],
                "stats": out["stats"]}
    if action == "live":
        out = q("live", full=True, limit=100000)
        data = dict(out["profile"])
        data["ok"] = True
        data["text"] = out["text"]
        data["changes"] = out.get("changes") or []
        data["live"] = out["live_status"]
        return data
    # show — fresh detect. Legacy default public_ip=True is passed
    # through explicitly; the parity query itself is offline by
    # default and only probes on an explicit boolean true.
    out = q("show", full=True,
            configured_kind=kwargs.get("configured_kind", ""),
            public_ip=kwargs.get("public_ip", True))
    return {"ok": True, "profile": out["profile"],
            "text": out["text"], "line": out["line"]}


def system_profile_sync(action: str = "show", **kwargs: Any
                        ) -> dict[str, Any]:
    """Sync entry — registry, chat handler and CLI call this."""
    try:
        return system_profile(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the system-profile family to a registry."""
    @registry.register(
        "system_profile",
        description=(
            "Live system profile — what Devon sees when she looks "
            "at the machine she runs on: detected kind vs config "
            "pin, OS/distro, CPU model/vendor/flags, RAM, disks + "
            "SMART, uptime, network, battery/thermal/degradation, "
            "GPU, antivirus. Gaps are named honestly, never faked; "
            "hostname/IP/serial/path identity is stripped. "
            "Actions: show=<full profile + one-screen text>; "
            "line=<one-line summary>; refresh=<fresh detect + "
            "what changed>; gaps=<only the honest gaps>; live="
            "<background-watched snapshot + change history>; "
            "cached=<fast stale-while-revalidate snapshot>; "
            "health/stats=<department metrics + learning, no "
            "scan>; targets=<evolution targets>; audit/history="
            "<durable ledger>; pipeline/qa/demo=<corporation "
            "surface>; apps=<installed-app inventory>. Parity "
            "reads delegate to the validated query when "
            "tenant_id+owner_id are given. (/sysprofile chat and "
            "`nm sysprofile` drive the same profile.)"),
        capability=Capability.SYS_CONFIG,
    )
    def system_profile_tool(action: str = "show",
                            configured_kind: str = "",
                            public_ip: bool = True) -> dict[str, Any]:
        return system_profile_sync(action,
                                   configured_kind=configured_kind,
                                   public_ip=public_ip)
