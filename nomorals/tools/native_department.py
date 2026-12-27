"""native_department tool surface (wave 12; parity wave 287). Corporation: nomorals.native.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    from ..native.department import register_tool
    return register_tool(registry)
