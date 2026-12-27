"""stream department tool surface (wave 8, parity wave 301).
Corporation: nomorals.stream.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "stream_department",
        description="stream department: health, metrics, learning, QA, hub fanout/SSE framing parity. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa + parity status|home|actions|help|specialists|capabilities|catalog|modules|caps|department|store|doctor|sizing|profile|events|frame|outcome_record|proof|command|dispatch",
                    "params": "dict — parity fields (events/text/kind/tenant_id/owner_id/limit/offset)"})
    def _tool(action: str = "health",
              params: dict | None = None,
              **kw: Any) -> dict[str, Any]:
        from ..stream import department as _d
        fields = dict(params or {})
        fields.update({k: v for k, v in kw.items()
                       if v not in (None, "")})
        try:
            return _d.run_stream_department(action, **fields)
        except ValueError:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "unknown stream action"}
    return _tool
