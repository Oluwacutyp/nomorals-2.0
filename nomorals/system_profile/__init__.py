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

from .live import LiveSystemProfile, live_profile
from .profile import (
    SystemProfile,
    detect_system_profile,
    format_system_profile,
    system_profile_line,
)

__all__ = [
    "apps",
    "SystemProfile",
    "LiveSystemProfile",
    "detect_system_profile",
    "format_system_profile",
    "system_profile_line",
    "live_profile",
]
