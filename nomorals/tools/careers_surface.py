"""careers_surface tool surface (wave 12). Corporation: nomorals.careers.tools."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    from ..careers.tools import register
    return register(registry)
