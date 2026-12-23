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
        """Run one scorecard action and return a dict result."""
        from ..godtier import scorecard as sc

        if action == "health":
            from ..godtier import departments as dept

            return {"ok": True, "action": action,
                    "health": sc.health(),
                    "departments_health": dept.health()}
        try:
            card = sc.build_scorecard(root or None,
                                      use_cache=not refresh)
        except (FileNotFoundError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        limit = max(1, min(int(limit or 20), 500))
        try:
            if action == "summary":
                return {"ok": True, "action": action,
                        "text": sc.render_summary(card, limit),
                        "scorecard": card.summary_dict(limit)}
            if action == "weakest":
                return {"ok": True, "action": action,
                        "text": sc.render_weakest(card, limit),
                        "weakest": [m.to_dict() for m in
                                    card.weakest_modules(limit)]}
            if action == "package":
                if not name:
                    return {"ok": False,
                            "error": "package action needs name=..."}
                pkg = card.find_package(name)
                if pkg is None:
                    return {"ok": False,
                            "error": f"no package matches {name!r}"}
                return {"ok": True, "action": action,
                        "text": sc.render_package(card, name, limit),
                        "package": pkg.to_dict()}
            if action == "module":
                if not name:
                    return {"ok": False,
                            "error": "module action needs name=..."}
                mod = card.find_module(name)
                if mod is None:
                    return {"ok": False,
                            "error": f"no module matches {name!r}"}
                return {"ok": True, "action": action,
                        "text": sc.render_module(card, name),
                        "module": mod.to_dict()}
            if action == "departments":
                # Department-contract studio over the same inventory:
                # every package graded on covering its whole domain
                # (surface/state/pipeline/QA/metrics/recovery/
                # learning/docs/standalone/speed), profile-runtime
                # checklist included. Same tool, no census change.
                from ..godtier import departments as dept

                report = dept.build_departments(root or None, card=card)
                if name:
                    return {"ok": True, "action": action,
                            "text": dept.render_department(report, name),
                            "department": report.find(name).to_dict()
                            if report.find(name) else None}
                return {"ok": True, "action": action,
                        "text": dept.render_departments(report, limit),
                        "departments": report.to_dict(limit)}
            if action == "json":
                payload = card.to_dict(limit) if full \
                    else card.summary_dict(limit)
                return {"ok": True, "action": action,
                        "scorecard": payload}
        except LookupError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False,
                "error": f"unknown godtier_scorecard action {action!r}"}
