"""``nm cognition`` — CLI face of the cognition inspection surface
(agents+cognition round). Thin shell over
:func:`nomorals.cognition.surfaces.cognition_action`, the same
dispatch the brain tool and ``/cognition`` chat verb call.
(``nm agency`` lives in commands/agency.py.)
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from ..emit import _emit


def _cmd_cognition(args: argparse.Namespace, context: Any) -> int:
    """``nm cognition [failures|calibration|thresholds|trajectories|
    thinking|abstention|lessons|proposals] [--approve N]``."""
    from ...cognition.surfaces import cognition_action

    action = (getattr(args, "action", "") or "overview").lower()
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
    result = cognition_action(action, context=context, **kw)
    text = result.get("text") or result.get("error") or ""
    commands = result.get("commands") or []
    if commands and not getattr(args, "json", False):
        text += "\n" + "\n".join(f"  `{cmd}`" for cmd in commands)
    _emit(args, result, text)
    return 0 if result.get("ok", True) else 1

