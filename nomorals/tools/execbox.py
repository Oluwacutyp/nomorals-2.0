"""execbox department tool surface (wave 5, parity wave 263).

Thin registration wrapper: the corporation is
:mod:`nomorals.execbox.department` and the validated parity
composition is :mod:`nomorals.execbox.query`; this module only
puts its ``execbox_department`` tool on the registry surface the
brain calls. Legacy actions health | metrics | learning | qa |
languages keep their shapes; every other read action delegates
to the parity query (scoped reads need tenant_id + owner_id,
fail-closed). Read-only: code execution stays on the
department's own owner surface (endpoint/CLI/plain command and
the ``run_code`` tool), never a department-tool side effect —
write actions are refused by name here.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> Any:
    """Register the ``execbox_department`` tool."""
    @registry.register(
        "execbox_department",
        description=("execbox department: health, metrics, "
                     "learning stats, QA self-check and parity "
                     "query reads (status/languages/language/"
                     "detect/version/workers/caps/...). Complete "
                     "corporation, standalone-proven, learns "
                     "success and failure. Code execution is "
                     "owner-surface only."),
        capability="fs.read",
        parameters={
            "action": "str — health|metrics|learning|qa|languages "
                      "or an execbox parity query read",
            "lang": "str — language name/alias",
            "code": "str — detect input",
            "filename": "str — detect filename",
            "contains": "str — languages name filter",
            "status": "str — available|unavailable filter",
            "tenant_id": "str — scoped-read tenant",
            "owner_id": "str — scoped-read owner",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def _tool(action: str = "health", **fields: Any) -> dict[str, Any]:
        from ..execbox import department as _d

        if action == "health" and not fields:
            return {"ok": True, "health": _d.execbox_health()}
        if action == "metrics" and not fields:
            return {"ok": True, "metrics": _d.metrics()}
        if action == "learning" and not fields:
            return {"ok": True, "learning": _d.learning_stats()}
        if action == "languages" and not fields:
            from ..execbox import CodeRunner

            langs = CodeRunner(None).languages()
            return {"ok": True, "registered": len(langs),
                    "available": sorted(
                        n for n, info in langs.items() if info.available),
                    "languages": [info.to_dict()
                                  for info in langs.values()]}
        if action == "qa" and not fields:
            qa = _d.qa_self_check()
            return {"ok": bool(qa.get("ok", True)), "qa": qa}
        from ..execbox.query import execbox_is_write, execbox_query

        if execbox_is_write(action):
            return {"ok": False, "error_kind": "refused",
                    "error": "execbox execution is owner-surface "
                             "only; the department tool is "
                             "read-only"}
        return execbox_query(action, **fields)

    return _tool
