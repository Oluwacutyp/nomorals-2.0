"""The api department: every surface of the system, one corporation.

Specialists: the stdlib HTTP server with principals/capability
grants (``server``), the MCP mount (``mcp_server``), the ACP mount
(``acp``), control-plane routes (``control_routes``), vision routes
(``vision_routes``) and Devon's standalone ``/v1`` endpoints
(``devon_endpoints``).  The corporation around them — catalog,
OpenAPI, route-table QA, principal audit, parallel batch dispatch
on priority lanes, durable ledger, metrics, department learning
(success AND failure, true labels), health/doctor, tool spec and
standalone proof — lives in :mod:`nomorals.api.department`.

Imports are lazy: ``import nomorals.api`` stays cheap and never
drags the server (and its LLM brain) into a process that only
wants the department surface.  Standalone:
``python -m nomorals.api demo|doctor|health|json``.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "TOOL_SPEC",
    "ApiLedger",
    "api_health",
    "catalog",
    "dispatch_batch",
    "doctor",
    "learning_stats",
    "metrics",
    "openapi_document",
    "qa_self_check",
    "record_outcome",
    "register_tool",
    "self_proof",
    "docs_qa",
    "public_route_audit",
    "render_markdown_docs",
    "docs_drift",
    "department_health",
    "health_many",
    "register_department_routes",
]

_SURFACE_EXPORTS = frozenset(
    {"docs_qa", "public_route_audit", "render_markdown_docs",
     "docs_drift"})
_DEPARTMENT_ROUTE_EXPORTS = frozenset(
    {"department_health", "health_many", "register_department_routes"})

_DEPARTMENT_EXPORTS = frozenset(__all__)


def __getattr__(name: str) -> Any:
    if name in _SURFACE_EXPORTS:
        from . import surface

        return getattr(surface, name)
    if name in _DEPARTMENT_ROUTE_EXPORTS:
        from . import department_routes

        return getattr(department_routes, name)
    if name in _DEPARTMENT_EXPORTS:
        from . import department

        return getattr(department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
