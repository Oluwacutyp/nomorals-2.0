"""media_edit department tool surface (wave 11). Corporation: nomorals.media_edit.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "media_edit_department",
        description="media_edit department: health, QA, speed, parallel lanes, demo, learning, capabilities, honest backends. Complete corporation, standalone-proven, learns success and failure under true labels.",
        capability="fs.read",
        parameters={"action": "str — health|qa|speed|parallel|demo|learning|status|capabilities|backends + parity home|actions|help|specialists|catalog|modules|caps|department|metrics|doctor|sizing|store|ops|intent|outcome_record|proof|command|dispatch", "params": "dict — parity fields (ops/text/kind/home/limit/offset)"})
    def _tool(action: str = "health",
              params: dict | None = None,
              **kw: Any) -> dict[str, Any]:
        from ..media_edit import department as _d
        fields = dict(params or {})
        fields.update({k: v for k, v in kw.items()
                       if v not in (None, "")})
        return _d.run_media_edit_department(action, **fields)
    return _tool
