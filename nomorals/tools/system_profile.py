"""System profile — the live machine profile, as a brain tool.

A thin surface over :mod:`nomorals.system_profile`: the assembled
view of the machine Devon runs on (detected kind vs config pin, OS /
distro, CPU model, RAM, disks + SMART, uptime, hostname + interfaces
+ public IP + resolvers, battery/thermal, GPU, antivirus). Gaps are
reported honestly ("WMI unavailable here", "no STUN route") — never
faked.

Actions: show=<full profile dict + one-screen text>;
line=<the one-line summary>; refresh=<fresh detect + what changed
since the last live snapshot>; gaps=<only the honest gaps>;
live=<the background-watched live snapshot + change history>;
cached=<fast stale-while-revalidate snapshot, never blocks behind
a scan>; health=<department health/metrics/learning, no scan>;
stats=<metrics + learning ledger>; apps=<installed-app inventory
stats + count, stale-while-revalidate>; targets=<evolution targets
consumed from department learning>; audit/history=<durable ledger
audit trail / snapshot history>; pipeline=<pipeline departments>;
qa/demo=<QA gate / standalone proof>.
"""
from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..system_profile import (
    apps_inventory,
    cached_system_profile,
    detect_system_profile,
    format_system_profile,
    learning_stats,
    live_profile,
    metrics,
    system_profile_health,
)

__all__ = ["register", "system_profile", "system_profile_sync"]

_ACTIONS = ("show", "line", "refresh", "gaps", "live",
            "cached", "health", "stats", "apps", "targets",
            "audit", "history", "pipeline", "specialists", "qa",
            "demo", "doctor")


def system_profile(action: str = "show", **kwargs: Any) -> dict[str, Any]:
    """The system-profile family, as a plain function (sync)."""
    action = (action or "show").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown system_profile action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    if action == "line":
        prof = cached_system_profile(include_public_ip=False)
        return {"ok": True, "line": prof.line,
                "detected_kind": prof.detected_kind}
    if action == "gaps":
        prof = cached_system_profile(include_public_ip=False)
        gaps = prof.gaps()
        return {"ok": True, "gaps": gaps, "count": len(gaps)}
    if action == "refresh":
        live = live_profile()
        live.snapshot()  # ensure a baseline exists to diff against
        changed = live.refresh()
        prof = live.snapshot()
        return {"ok": True, "profile": prof.to_dict(),
                "text": format_system_profile(prof),
                "changed": {k: {"was": v[0], "now": v[1]}
                            for k, v in changed.items()},
                "changed_keys": sorted(changed)}
    if action == "cached":
        prof = cached_system_profile(
            max_age_s=float(kwargs.get("max_age_s") or 60.0),
            include_public_ip=False)
        return {"ok": True, "profile": prof.to_dict(),
                "text": format_system_profile(prof),
                "line": prof.line, "detected_at": prof.detected_at}
    if action == "health":
        health = system_profile_health()
        return {"ok": health["status"] != "degraded",
                "health": health}
    if action == "stats":
        return {"ok": True, "metrics": metrics(),
                "learning": learning_stats()}
    if action in ("targets", "audit", "history", "pipeline",
                  "specialists", "qa", "demo", "doctor"):
        from ..system_profile import run_system_profile_department

        return run_system_profile_department(action)
    if action == "apps":
        result = apps_inventory(
            query=str(kwargs.get("query") or ""),
            limit=int(kwargs.get("limit") or 0))
        return {"ok": True, **result}
    if action == "live":
        live = live_profile()
        data = live.snapshot_dict()
        data["ok"] = True
        data["text"] = format_system_profile(live.snapshot())
        data["changes"] = live.changes
        return data
    # show — fresh detect; the live watcher is the "live" action.
    prof = detect_system_profile(
        configured_kind=str(kwargs.get("configured_kind") or ""),
        include_public_ip=bool(kwargs.get("public_ip", True)))
    return {"ok": True, "profile": prof.to_dict(),
            "text": format_system_profile(prof),
            "line": prof.line}


def system_profile_sync(action: str = "show", **kwargs: Any
                        ) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return system_profile(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the system-profile family to a registry."""
    @registry.register(
        "system_profile",
        description=(
            "Live system profile — what Devon sees when she looks at "
            "the machine she runs on: detected kind vs config pin, "
            "OS/distro, CPU model/vendor/flags, RAM, disks + SMART, "
            "host uptime, hostname + interfaces + public IP + DNS "
            "resolvers, battery/thermal/degradation, GPU, antivirus. "
            "Gaps are named honestly (\"WMI unavailable here\", \"no "
            "STUN route\"), never faked. Actions: show=<full profile + "
            "one-screen text>; line=<one-line summary>; refresh=<fresh "
            "detect + what changed>; gaps=<only the honest gaps>; "
            "live=<background-watched snapshot + change history>; "
            "cached=<fast stale-while-revalidate snapshot>; "
            "health/stats=<department metrics + learning, no scan>; "
            "targets=<evolution targets>; audit/history=<durable "
            "ledger>; pipeline/qa/demo=<corporation surface>; "
            "apps=<installed-app inventory>. "
            "(/sysprofile chat and `nm sysprofile` drive the same "
            "profile.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def system_profile_tool(action: str = "show",
                            configured_kind: str = "",
                            public_ip: bool = True) -> dict[str, Any]:
        return system_profile_sync(action,
                                   configured_kind=configured_kind,
                                   public_ip=public_ip)
