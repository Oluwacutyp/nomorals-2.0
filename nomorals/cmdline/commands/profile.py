"""``nm profile`` — the switchable per-person profile from the console.

The console twin of chat ``/profile`` and the brain ``profile`` tool:
same verbs over the same service (``nomorals.profiles.service``).
The active profile is per chat — ``switch`` needs a ``--chat`` (or a
positional chat key); with no chat the command reports the owner's
default instead of switching nowhere.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_profile"]

_USAGE = (
    "usage: nm profile [list] [--json]\n"
    "       nm profile show [id]\n"
    "       nm profile switch <id> --chat <chat_key>\n"
    "       nm profile create <name> [kind=custom|member] [person_id=<id>]\n"
    "           [locale=..] [timezone=..] [provider=..] [verbosity=..]\n"
    "           [fallback=a,b]\n"
    "       nm profile delete <id>\n"
    "       nm profile status [--chat <chat_key>]\n"
    "       nm profile runtime [--json]   (environment tune beside "
    "the per-person profile)"
)


def _cmd_profile(args: argparse.Namespace, context: Any) -> int:
    """``nm profile [list|show|switch|create|delete|status]``."""
    from ...tools.profile_standalone import handle_profile

    action = (getattr(args, "profile_action", None) or "list").lower()
    if action in ("runtime", "env", "tune"):
        # The environment/runtime profile beside the per-person
        # one: effective tune + live signals + sizing envelope +
        # provenance (core.profile_visible).  Capability invariants
        # hold across profiles; only scheduling width adapts.
        from ...core.profile_visible import (
            profile_runtime_report, profile_summary)
        settings = getattr(context, "settings", None)
        if bool(getattr(args, "json", False)):
            print(json.dumps(profile_summary(settings=settings),
                             indent=2, default=str))
            return 0
        print(profile_runtime_report(settings=settings))
        try:
            from ...agents.partner.command_lanes import (
                sizing_from_settings)
            sizing = sizing_from_settings(settings)
            print(f"command lanes: fast {sizing.fast_workers} "
                  f"(owner reserve {sizing.fast_reserve}), brain "
                  f"{sizing.brain_workers} (reserve "
                  f"{sizing.brain_reserve}), aging "
                  f"{sizing.aging_s:g}s [{sizing.profile_kind}]")
        except Exception:  # noqa: BLE001 - report never breaks profile
            pass
        return 0
    rest = list(getattr(args, "profile_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    chat_key = str(getattr(args, "chat", None) or "")
    kwargs: dict[str, Any] = {"action": action, "chat_key": chat_key}
    if action in ("show", "switch", "delete"):
        if rest:
            kwargs["profile_id"] = rest[0]
        elif action != "show":
            print(_USAGE, file=sys.stderr)
            return 2
    elif action == "create":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["name"] = rest[0]
        for field in rest[1:]:
            if "=" in field:
                key, _, value = field.partition("=")
                kwargs[key.strip().lower()] = value.strip()
    elif action not in ("list", "status"):
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        payload = handle_profile(context, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"profile unavailable: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return 0 if payload.get("ok", True) else 1
    if not payload.get("ok", True):
        print(payload.get("error") or payload.get("reply")
              or "profile failed", file=sys.stderr)
        return 1
    print(payload.get("reply") or "")
    return 0
