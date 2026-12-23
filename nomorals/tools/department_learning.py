"""Department-learning studio tool surface (wave 4).

Thin registration wrapper: the organ is
:mod:`nomorals.core.department_learning`; this module only puts its
``department_learning`` tool on the registry surface the brain calls.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    from ..core.department_learning import register_tool

    return register_tool(registry)
