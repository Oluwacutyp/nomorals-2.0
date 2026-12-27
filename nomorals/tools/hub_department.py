"""hub_department tool surface: delegates to hub_query (wave 233)."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]

def register(registry: Any) -> Any:
    @registry.register(
        "hub_department",
        description=("Hub department: device-hub status/routes/config/"
                     "discover/describe/receipts/verify_chain/gateway/"
                     "openapi/health/metrics/learning/lanes/qa reads + "
                     "route/gateway_call/openapi_import/serve/stop writes "
                     "via the one hub_query (GET/POST /v1/devon/hub, "
                     "nm hubserver, /hubserver parity)."),
        capability="db.read",
        parameters={"action": "str — hub_query action",
                    "doc": "object — OpenAPI doc (openapi_import)"})
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        from ..hub.query import hub_query
        # Legacy department action name kept.
        act = {"openapi_convert": "openapi_import"}.get(action, action)
        return hub_query(act, **kwargs)
    return _tool
