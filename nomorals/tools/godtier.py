"""God-tier scorecard tool: the ``godtier_scorecard`` surface.

Grades every ``nomorals`` module/package for completeness signals by
AST inspection only — target code is never imported, nothing is
written, and the result is deterministic for a given tree. Signals
are proxies, not proof (see ``nomorals.godtier.scorecard``): this is
a work queue for strengthening the system toward universal god tier,
never a gate on the owner.

Actions: summary | weakest | package | module | json | departments |
health. ``name`` is the package/module target; ``limit`` bounds
rankings; ``full=1`` on the json action includes every module,
package, and class; ``refresh=1`` bypasses the whole-card cache (the
incremental per-file cache still re-parses only changed files, and
parsing fans out over parallel lanes with identical results).
"""

from __future__ import annotations

from typing import Any


def register(registry: Any) -> None:
    """Register the read-only ``godtier_scorecard`` tool."""
    from ..core.policy import Capability

    @registry.register(
        "godtier_scorecard",
        description=(
            "God-tier completeness scorecard over the nomorals tree, "
            "by AST inspection without importing target code. "
            "action='summary' whole-system totals, layers, weakest "
            "packages/modules; 'weakest' ranked work queue with next "
            "actions; 'package'/'module' drill into name=...; 'departments' department-contract completeness + speed/starvation grading with ranked gap work queue (name=... for one department); 'json' "
            "machine-readable dict (full=1 for every module/class); "
            "'health' studio metrics/cache/learning. "
            "Signals are proxies, not proof. Read-only; deterministic "
            "for a given tree; refresh=1 re-parses changed files."
        ),
        capability=Capability.FS_READ,
        annotations={"read_only": True, "idempotent": True},
        result_protocol="dict_ok",
    )
    def godtier_scorecard(action: str = "summary", *, root: str = "",
                          name: str = "", limit: int = 20,
                          full: bool = False,
                          refresh: bool = False) -> dict[str, Any]:
        """Run one scorecard action and return a dict result.

        Wave 270: delegates to the godtier parity query (the
        owner-sovereign brain surface supplies the local scope);
        legacy result shapes are preserved, garbage types are
        named instead of laundered ("false" is never truthy,
        bool is never a limit)."""
        from ..godtier.query import godtier_query

        if not isinstance(action, str) or action not in (
                "summary", "weakest", "package", "module",
                "json", "departments", "health"):
            return {"ok": False,
                    "error": "unknown godtier_scorecard action"}
        if not isinstance(root, str) or not isinstance(name, str):
            return {"ok": False,
                    "error": "root and name must be strings"}
        out = godtier_query(
            "department" if action == "departments" and name
            else action,
            root=root or None, name=name or None, limit=limit,
            full=full, refresh=refresh,
            tenant_id="local-tool", owner_id="owner")
        if not out.get("ok"):
            return {"ok": False,
                    "error": out.get("error", "godtier failed"),
                    "error_kind": out.get("error_kind")}
        if action == "health":
            return {"ok": True, "action": action,
                    "health": out["health"],
                    "departments_health":
                        out["departments_health"]}
        if action == "summary":
            return {"ok": True, "action": action,
                    "text": out["text"],
                    "scorecard": out["scorecard"]}
        if action == "weakest":
            return {"ok": True, "action": action,
                    "text": out["text"],
                    "weakest": out["weakest"]}
        if action == "package":
            return {"ok": True, "action": action,
                    "text": out["text"],
                    "package": out["package_detail"]}
        if action == "module":
            return {"ok": True, "action": action,
                    "text": out["text"],
                    "module": out["module_detail"]}
        if action == "departments":
            if name:
                return {"ok": True, "action": action,
                        "text": out["text"],
                        "department": out["department_detail"]}
            return {"ok": True, "action": action,
                    "text": out["text"],
                    "departments": out["departments_report"]}
        return {"ok": True, "action": action,
                "scorecard": out["scorecard"]}
