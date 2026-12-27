"""agency_department tool surface (parity wave 293).

Corporation: nomorals.agency.department. Legacy department
verbs preserved; parity verbs delegate to
nomorals.agency.query via run_agency_department.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "agency_department",
        description="agency department: health, metrics, learning, QA, proofs + parity query (status, specialists, capabilities, modules, lead_states, gig, deal, social, sizing, store, proof). Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — legacy department verbs|parity verbs",
                    "args": "str — parity query text"})
    def _tool(action: str = "health", args: str = "") -> dict[str, Any]:
        from ..agency.department import run_agency_department
        return run_agency_department(action, args)
    return _tool
