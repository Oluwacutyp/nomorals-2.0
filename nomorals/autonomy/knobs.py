"""Config-knob resolution for the agency/autonomy cluster.

One resolver so every cap in the cluster is user-configurable with an
unlimited option, without this chunk depending on config fields that
land in a sibling chunk: a knob is read from
``settings.autonomy.<name>`` / ``settings.agency.<name>`` /
``settings.partner.<name>`` / ``settings.<name>`` (whichever exists
first, via ``getattr``), then from the environment
(``NM_AUTONOMY_<NAME>`` / ``NM_<NAME>``), then the caller's default.

Convention across the cluster: ``0`` means unlimited / no cap.
"""

from __future__ import annotations

import math
import os
from typing import Any

__all__ = ["knob", "knob_int", "knob_float", "knob_str", "settings_of"]

_SECTIONS = ("autonomy", "agency", "partner")


def settings_of(context_or_settings: Any) -> Any:
    """Accept a context (``.settings``) or a settings object itself."""
    if context_or_settings is None:
        return None
    settings = getattr(context_or_settings, "settings", None)
    return settings if settings is not None else context_or_settings


def knob(context_or_settings: Any, name: str, default: Any = None) -> Any:
    """Resolve one knob: settings sections -> env -> default."""
    settings = settings_of(context_or_settings)
    if settings is not None:
        for section_name in _SECTIONS:
            section = getattr(settings, section_name, None)
            if section is not None and hasattr(section, name):
                value = getattr(section, name)
                if value is not None:
                    return value
        if hasattr(settings, name):
            value = getattr(settings, name)
            if value is not None:
                return value
    for env_name in (f"NM_AUTONOMY_{name.upper()}", f"NM_{name.upper()}"):
        raw = os.environ.get(env_name)
        if raw is not None and raw != "":
            return raw
    return default


def knob_int(context_or_settings: Any, name: str, default: int) -> int:
    try:
        value = float(knob(context_or_settings, name, default))
    except (TypeError, ValueError):
        return int(default)
    # NaN/inf knobs poison every comparison downstream; fall back.
    return int(value) if math.isfinite(value) else int(default)


def knob_float(context_or_settings: Any, name: str,
               default: float) -> float:
    try:
        value = float(knob(context_or_settings, name, default))
    except (TypeError, ValueError):
        return float(default)
    return value if math.isfinite(value) else float(default)


def knob_str(context_or_settings: Any, name: str, default: str) -> str:
    value = knob(context_or_settings, name, default)
    return str(value if value is not None else default)
