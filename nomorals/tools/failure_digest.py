"""Failure digest tool: the ``failure_digest`` surface over the
failure-learning organ (:mod:`nomorals.cognition.failure_digest`).

Failed tasks teach: this reads the real failure stores back —
living-learning grade slices/lessons (incl. the ``tool_access``
denial slice), ``cog_trajectories`` failure clusters, and the
``tool_calls`` ledger (errored / denied / stale pending) — and
returns ranked evolution targets with evidence (n, rate, bound,
kind), failure shape, suggested lever (brain pass / access route /
code evolution / skill evolution / investigation), and a transparent
priority score.  Read-only; honest "no failures journaled yet" when
nothing has failed.  The organ stands as a complete failure-learning
studio: intake, classification (specialist per failure shape),
direction/ranking, evolution-targets, and QA departments, with the
pipeline inspectable in every result (``departments`` / ``pipeline``
/ ``qa`` sections, JSON and text).  Coordinator CLI wiring:
``nm failures`` ->
:func:`main` (re-exported from the organ).
"""

from __future__ import annotations

from typing import Any

from ..cognition.failure_digest import main

__all__ = ["register", "main"]

_ACTIONS = ("digest", "targets", "access", "stale")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "failure_digest",
        description=(
            "Read the failure-learning digest: ranked evolution "
            "targets from living-learning slices/lessons (incl. "
            "tool_access denials), trajectory failure clusters, and "
            "the tool_calls ledger (errored, denied, stale pending), "
            "each with evidence (n, rate, bound, kind), failure "
            "shape, suggested lever (brain pass / access route / "
            "code evolution / skill evolution / investigation), and "
            "priority with its formula, plus the studio "
            "departments/pipeline/QA sections (intake, "
            "classification specialists per shape, direction/"
            "ranking, evolution targets, QA honesty checks). "
            "action='digest' (default) "
            "the full digest, 'targets' ranked targets only, "
            "'access' blocked-access view, 'stale' stuck/abandoned "
            "pending view; optional limit, db_path. Read-only; "
            "reports 'no failures journaled yet' honestly when "
            "empty."
        ),
        capability=Capability.DB_READ,
        result_protocol="dict_ok",
    )
    def failure_digest(action: str = "digest", *, limit: int = 10,
                       db_path: str = "") -> dict[str, Any]:
        from ..cognition import failure_digest as organ

        action = (action or "digest").strip().lower()
        if action not in _ACTIONS:
            return {"ok": False,
                    "error": f"unknown failure_digest action "
                             f"{action!r}; use one of "
                             f"{', '.join(_ACTIONS)}"}
        db: Any = db_path or None
        if action == "access":
            return organ.access_report(db)
        if action == "stale":
            return organ.stale_report(db)
        result = organ.digest(db, limit=int(limit or 10))
        if action == "targets":
            return {"ok": True, "empty": result["empty"],
                    "text": result["text"],
                    "targets": result["targets"],
                    "departments": result["departments"],
                    "pipeline": result["pipeline"],
                    "qa": result["qa"],
                    "priority_formula": result["priority_formula"],
                    "summary": result["summary"]}
        return result
