"""hijack_guard — brain tool surface for the owner-sovereignty guard.

Delegates to ``nomorals.core.hijack_guard.register_tool`` (core L1;
this wrapper is tools L4, downward import only). The guard blocks
planted/third-party out-of-scope delegated writes; Devon direct,
owner override, and self-provisioning are always allowed — she is
never caged by this surface.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> None:
    from ..core.hijack_guard import register_tool

    register_tool(registry)
