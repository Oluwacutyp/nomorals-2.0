"""``nm core`` / ``nm context`` — CLI twins of /core and /context.

Settings-only (no DB lock): config truth and context-assembly
inspection work when the bot is down. Note the honest limit: a
settings-only process cannot see the kv-store provider override, so
``nm core explain llm.provider`` shows the env/toml winner and says
so — the live truth including stored overrides is ``/core`` in chat.
"""

from __future__ import annotations

__all__ = [
    "_cmd_core",
    "_cmd_context",
]

import json
from typing import Any


def _emit(args: Any, data: dict[str, Any], text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, default=str))
    else:
        print(text)


def _cmd_core(args: Any, settings: Any) -> int:
    from ...tools.core_surfaces import core_data, format_core_reply

    action = getattr(args, "action", "truth") or "truth"
    key = getattr(args, "key", "") or ""
    data = core_data(action, key, settings=settings)
    if action == "explain" and key == "llm.provider":
        data["note"] = ("settings-only view: a stored /model override "
                        "(kv llm.provider_override) beats this at router "
                        "build; /core explain llm.provider in chat shows "
                        "the live winner")
    if action == "audit":
        try:
            from ...core.command_inventory import inventory
            from ...social.chat.control import (CONTROL_COMMANDS,
                                               GAME_COMMANDS, LIST_GROUPS,
                                               PUBLIC_COMMANDS)
            from ..dispatch import _COMMANDS

            classified = {name for _g, names in LIST_GROUPS for name in names}
            inv = inventory(
                cli_commands=set(_COMMANDS),
                chat_commands=(set(PUBLIC_COMMANDS) | set(GAME_COMMANDS)
                               | set(CONTROL_COMMANDS)),
                classified_chat=classified)
            data.update({"cli_count": len(inv["cli_commands"]),
                         "chat_count": len(inv["chat_commands"]),
                         "overlap_count": len(inv["overlap"]),
                         "unclassified": inv["unclassified"]})
            if inv["unclassified"]:
                data["ok"] = False
        except Exception as exc:  # noqa: BLE001
            data.setdefault("problems", []).append(
                f"command inventory failed: {exc}")
            data["ok"] = False
    _emit(args, data, format_core_reply(data, title=f"core {action}"))
    return 0 if data.get("ok", True) else 1


def _cmd_context(args: Any, settings: Any) -> int:
    from ...tools.core_surfaces import context_data, format_context_reply

    action = getattr(args, "action", "budget") or "budget"
    data = context_data(action, getattr(args, "text", "") or "",
                        budget=int(getattr(args, "budget", 0) or 0),
                        ordering=getattr(args, "ordering", "priority"))
    _emit(args, data, format_context_reply(data, title=f"context {action}"))
    return 0 if data.get("ok", True) else 1
