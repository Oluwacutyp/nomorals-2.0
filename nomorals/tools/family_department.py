"""family_department tool surface: delegates to family_query (wave 234)."""
from __future__ import annotations

from typing import Any

__all__=["register"]
def register(registry: Any) -> Any:
    @registry.register("family_department", description="family department: status/list/search/show/items/board/audit/policy/safety/locales/digests/health/metrics/learning/lanes/qa reads + add/revoke/role/item_add/item_share/item_delete/check/safety_set/export writes via the one family_query (GET/POST /v1/devon/family, nm family, /family parity). Private household, roster authority, owner-configured safety only.", capability="fs.read", parameters={"action":"str — family_query action"})
    def _tool(action: str="health", **kwargs: Any) -> dict[str, Any]:
        from ..family.query import family_query
        return family_query(action, **kwargs)
    return _tool
