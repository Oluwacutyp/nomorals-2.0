"""``nm cognition`` — CLI face of the cognition inspection surface
(agents+cognition round). Thin shell over
:func:`nomorals.cognition.surfaces.cognition_action`, the same
dispatch the brain tool and ``/cognition`` chat verb call.
(``nm agency`` lives in commands/agency.py.)
"""

from __future__ import annotations

__all__ = [
    "_cmd_cognition",
]

import argparse
import sys
from typing import Any

from ..emit import _emit

# Slice 139: the L5 tick providers for one ``nm cognition`` action,
# injected into the L3 engine (the slice-112 ``frame=`` shape) — the
# CLI is L7, so it owns the organs and passes them down instead of
# the engine importing them. The twin of the helper in
# ``agents/partner/runtime_cognition.py``. Only the action that
# needs a tick pays its import; a tick whose import fails stays
# unwired and the engine reports that honestly instead of the CLI
# crashing. Actions that need no tick get ``None``.
_COGNITION_TICK_ACTIONS = (
    "weakness_approve", "golden_run", "mission_health",
    "braineval_feed", "proposal_approve",
)


def _cognition_ticks_for(action: str) -> dict[str, Any] | None:
    """L5 tick providers for one ``nm cognition`` action (slice 139)."""
    if action not in _COGNITION_TICK_ACTIONS:
        return None
    ticks: dict[str, Any] = {}
    if action == "weakness_approve":
        try:
            from ...autonomy.weakness import weakness_approve

            ticks["weakness_approve"] = weakness_approve
        except Exception:  # noqa: BLE001 — unwired tick is honest
            pass
    elif action == "golden_run":
        try:
            from ...missions.golden import run_golden_suite

            ticks["golden_run"] = run_golden_suite
        except Exception:  # noqa: BLE001 — unwired tick is honest
            pass
    elif action == "mission_health":
        try:
            from ...missions.golden import mission_health_tick

            ticks["mission_health"] = mission_health_tick
        except Exception:  # noqa: BLE001 — unwired tick is honest
            pass
    elif action == "braineval_feed":
        try:
            from ...agents.improvement import braineval_feed_tick

            ticks["braineval_feed"] = braineval_feed_tick
        except Exception:  # noqa: BLE001 — unwired tick is honest
            pass
    elif action == "proposal_approve":
        try:
            from ...agents.upgrade_queue import UpgradeQueue

            ticks["upgrade_queue"] = UpgradeQueue
        except Exception:  # noqa: BLE001 — unwired tick is honest
            pass
    return ticks


def _cmd_cognition(args: argparse.Namespace, context: Any) -> int:
    """``nm cognition [failures|calibration|thresholds|trajectories|
    thinking|abstention|lessons|proposals] [--approve N]``."""
    from ...cognition.surfaces import cognition_action

    action = (getattr(args, "action", "") or "overview").lower()
    if action in ("status", "actions", "help", "specialists",
                  "capabilities", "catalog", "clusters", "trend",
                  "rank", "recommend", "strategies", "strategy",
                  "department", "health", "metrics", "learning",
                  "qa", "store", "doctor",
                  "calibration_records"):
        # Wave 272 parity verbs; legacy verbs below keep shapes.
        from ...cognition.query import (cognition_query,
                                        format_cognition_query)
        out = cognition_query(action, context=context,
                              tenant_id="local-cli",
                              owner_id="owner")
        _emit(args, out, format_cognition_query(out))
        return 0 if out.get("ok") else 1
    kw: dict[str, Any] = {}
    if getattr(args, "limit", ""):
        kw["limit"] = args.limit
    if getattr(args, "task_kind", ""):
        kw["task_kind"] = args.task_kind
    if getattr(args, "candidates", ""):
        kw["candidates"] = args.candidates
    approve = str(getattr(args, "approve", "") or "")
    if action == "proposals" and approve:
        action = "proposal_approve"
        if approve.isdigit():
            kw["index"] = int(approve)
        else:
            kw["cluster_key"] = approve
    result = cognition_action(action, context=context,
                              ticks=_cognition_ticks_for(action), **kw)
    text = result.get("text") or result.get("error") or ""
    commands = result.get("commands") or []
    if commands and not getattr(args, "json", False):
        text += "\n" + "\n".join(f"  `{cmd}`" for cmd in commands)
    _emit(args, result, text)
    return 0 if result.get("ok", True) else 1

