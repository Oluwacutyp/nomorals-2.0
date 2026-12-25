"""retrieval_surface tool surface (wave 12). Corporation: nomorals.retrieval.tools."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    from ..retrieval.tools import register
    return register(registry)
