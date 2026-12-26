"""The live system profile — what Devon sees when she looks at the
machine she runs on.

Single source of truth (see :mod:`nomorals.system_profile`):
detection is :func:`nomorals.core.profile.detect_profile`, tuning
values are :mod:`nomorals.core.profiles`, and this package assembles
them with the existing sensors (GPU, antivirus, resource sampling,
battery/thermal, disk, network identity) plus the new detectors in
:mod:`nomorals.system_profile.detect`. No third profile system.

Exports: :func:`detect_system_profile`, :func:`format_system_profile`,
:func:`system_profile_line`, :class:`SystemProfile`,
:class:`~nomorals.system_profile.live.LiveSystemProfile`.
"""
from __future__ import annotations

from .department import (
    PIPELINE,
    SPECIALISTS,
    audit_trail,
    learning_stats,
    metrics,
    probe_lanes,
    qa_self_check,
    resolve_workers,
    run_system_profile_department,
    self_proof,
    snapshot_history,
    system_profile_health,
)
from .live import LiveSystemProfile, live_profile
from .profile import (
    SystemProfile,
    cached_profile_info,
    cached_system_profile,
    detect_system_profile,
    format_system_profile,
    invalidate_cached_profile,
    system_profile_line,
)
from .state import state_info


def apps_inventory(query: str = "", limit: int = 0) -> dict:
    """Installed-app inventory (stale-while-revalidate), package surface."""
    from .apps import default_inventory
    inventory = default_inventory()
    rows, info = inventory.list_apps(query=query, limit=limit, stale_ok=True)
    return {"count": len(rows), "apps": [a.to_dict() for a in rows],
            "cache": info, "stats": inventory.stats()}


__all__ = [
    "apps",
    "apps_inventory",
    "PIPELINE",
    "SPECIALISTS",
    "audit_trail",
    "run_system_profile_department",
    "snapshot_history",
    "state_info",
    "SystemProfile",
    "LiveSystemProfile",
    "detect_system_profile",
    "format_system_profile",
    "system_profile_line",
    "live_profile",
    "cached_profile_info",
    "cached_system_profile",
    "invalidate_cached_profile",
    "learning_stats",
    "metrics",
    "probe_lanes",
    "qa_self_check",
    "resolve_workers",
    "self_proof",
    "system_profile_health",
]
