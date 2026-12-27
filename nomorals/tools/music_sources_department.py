"""music_sources department tool surface (wave 8, parity wave 302).
Corporation: nomorals.music_sources.department."""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    @registry.register(
        "music_sources_department",
        description="music_sources department: health, metrics, learning, QA, census, source registry/mix/radio parity. Complete corporation, standalone-proven, learns success and failure.",
        capability="fs.read",
        parameters={"action": "str — health|metrics|learning|qa|census|capabilities|demo|speed_proof + parity status|home|actions|help|specialists|catalog|modules|caps|department|store|doctor|sizing|registry|mix|radio|outcome_record|proof|command|dispatch",
                    "params": "dict — parity fields (sources/tracks/stations/target_minutes/tenant_id/owner_id/limit/offset)"})
    def _tool(action: str = "health",
              params: dict | None = None,
              **kw: Any) -> dict[str, Any]:
        from ..music_sources import department as _d
        fields = dict(params or {})
        fields.update({k: v for k, v in kw.items()
                       if v not in (None, "")})
        try:
            out = _d.run_music_sources_department(action, **fields)
        except ValueError:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "unknown music_sources action"}
        if isinstance(out, dict) and "result" in out \
                and isinstance(action, str):
            out = dict(out)
            out.setdefault(action.strip().lower(), out["result"])
        return out
    return _tool
