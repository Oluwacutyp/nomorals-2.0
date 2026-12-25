"""assets_department tool surface (wave 13): registers the department corporation tool."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    from ..assets.surface import register as _register
    return _register(registry)
