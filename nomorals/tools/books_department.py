"""books department tool surface (wave 13).

Corporation: ``nomorals.books.department``. Previously the
department declared a TOOL_SPEC with no registered tool and no
dispatch — a thin surface. This registers the full surface:
health, metrics, learning, QA, status, capabilities, demo,
speed-proof, specialists, doctor. Census/registry note for the
coordinator: add ``"books_department"`` to the tool-module list
in ``nomorals/tools/registry.py`` (wave-13 surfaces) so the tool
count/census picks it up; this file deliberately does not edit
the shared registry.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "books_department",
        description="books department: health, metrics, learning, QA, status, capabilities, demo, speed-proof, specialists, doctor. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|status|capabilities|demo|speed-proof|specialists|doctor"})
    def _tool(action: str = "health") -> dict[str, Any]:
        from ..books.department import run_books_department
        return run_books_department(action)
    return _tool
