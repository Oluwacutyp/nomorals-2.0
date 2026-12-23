"""``nm sysprofile`` — the live system profile from the CLI.

``--line``/``--gaps`` ride the cached stale-while-revalidate
snapshot (fast, never blocking behind a scan); the full view
detects fresh on parallel probe lanes and its JSON payload carries
department health/metrics/learning alongside the profile.
"""

from __future__ import annotations

__all__ = [
    "_cmd_sysprofile",
]

import argparse
from typing import Any

from ...system_profile import (
    cached_system_profile,
    detect_system_profile,
    format_system_profile,
    live_profile,
    system_profile_health,
)
from ..emit import _emit


def _cmd_sysprofile(args: argparse.Namespace, settings: Any) -> int:
    """Show the system profile Devon sees (detected kind, OS, CPU,
    RAM, disks, uptime, network, battery, GPU, antivirus).

    ``--line`` prints the one-line summary; ``--refresh`` re-detects
    against the live watcher and names what changed; ``--gaps`` prints
    only the honest gaps. ``--json`` (or the global ``nm --json``)
    emits the full profile dict.
    """
    if getattr(args, "health", False):
        health = system_profile_health()
        _emit(args, {"health": health},
              f"system profile department: {health.get('status', 'unknown')}")
        return 0
    configured = str(getattr(settings, "profile", "") or "")
    if getattr(args, "refresh", False):
        live = live_profile()
        live.snapshot()
        changed = live.refresh()
        prof = live.snapshot()
        payload = prof.to_dict()
        payload["changed"] = {k: {"was": v[0], "now": v[1]}
                              for k, v in changed.items()}
        payload["changed_keys"] = sorted(changed)
        text = format_system_profile(prof)
        if changed:
            text += "\n  changed since last snapshot:\n" + "\n".join(
                f"    - {k}: {v[0]!r} -> {v[1]!r}"
                for k, v in sorted(changed.items()))
        else:
            text += "\n  unchanged since last snapshot"
        _emit(args, payload, text)
        return 0
    if getattr(args, "line", False) or getattr(args, "gaps", False):
        prof = cached_system_profile(include_public_ip=False)
    else:
        prof = detect_system_profile(configured_kind=configured,
                                     include_public_ip=True)
    if getattr(args, "line", False):
        _emit(args, {"line": prof.line,
                     "detected_kind": prof.detected_kind}, prof.line)
        return 0
    if getattr(args, "gaps", False):
        gaps = prof.gaps()
        payload = {"gaps": gaps, "count": len(gaps)}
        text = ("system profile gaps:\n" + "\n".join(
            f"  - {g}" for g in gaps)) if gaps else \
            "system profile: no gaps — everything readable"
        _emit(args, payload, text)
        return 0
    payload = prof.to_dict()
    payload["health"] = system_profile_health()
    _emit(args, payload, format_system_profile(prof))
    return 0
