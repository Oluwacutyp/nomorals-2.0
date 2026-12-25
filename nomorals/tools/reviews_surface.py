"""reviews_surface tool surface (wave 12). Corporation: nomorals.reviews.tools."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    from ..reviews.tools import register
    return register(registry)
