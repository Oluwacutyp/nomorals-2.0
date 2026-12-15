"""``nm commitments`` — the obligation layer from the console.

Thin CLI over :class:`nomorals.commitments.service.CommitmentService`
(the same service the ``/commitments`` chat handler and the
``commitments`` brain tool drive). Text mode reuses the designed chat
rendering verbatim; ``--json`` returns the brain-tool dicts.

Census #20: commitments had chat + weekly-review only — no CLI twin.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_commitments", "run_commitments_cli"]


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def run_commitments_cli(argv: list[str], home: Any = None) -> tuple[int, str]:
    """(exit_code, text) — argv-based for testability."""
    from ...commitments.service import (
        CommitmentService,
        handle_commitments_command,
    )

    svc = CommitmentService(home=home)
    return 0, handle_commitments_command(" ".join(argv), svc)


def _cmd_commitments(args: argparse.Namespace, context: Any) -> int:
    argv = list(getattr(args, "commitments_rest", None) or [])
    action = (getattr(args, "commitments_action", None) or "").lower()
    if action:
        argv = [action] + argv
    home = _home_path(context)
    if home is None:
        print("commitments unavailable: no home path on context",
              file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        from ...tools.commitments_standalone import commitments_tool

        verb = argv[0].lower() if argv else "list"
        params: dict[str, Any] = {"home": str(home)}
        if verb == "add":
            params["what"] = " ".join(argv[1:])
        elif verb in ("kept", "broken", "cancel"):
            params["id"] = argv[1] if len(argv) > 1 else ""
            params["evidence"] = " ".join(argv[2:])
        elif verb == "extract":
            params["text"] = " ".join(argv[1:])
        elif verb == "reliability" and len(argv) > 1:
            params["promisee"] = " ".join(argv[1:])
        elif verb == "audit" and len(argv) > 1:
            try:
                params["limit"] = int(argv[1])
            except ValueError:
                pass
        elif verb == "remind":
            if len(argv) > 1:
                try:
                    params["hours"] = float(argv[1])
                except ValueError:
                    pass
            if "--arm" in argv:
                params["arm"] = True
                from .schedule import _scheduler as _cli_scheduler

                try:
                    params["scheduler"] = _cli_scheduler(context)
                except Exception:  # noqa: BLE001 — tool reports it
                    pass
        try:
            obj = commitments_tool(verb, params)
        except (ValueError, KeyError, PermissionError, LookupError) as exc:
            print(f"commitments: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(obj, indent=2, default=str))
        return 0
    code, text = run_commitments_cli(argv, home)
    print(text)
    return code
