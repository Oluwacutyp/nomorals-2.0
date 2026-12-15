"""``nm fedban`` — the Devon-global federation ban from the console.

The console twin of chat ``/fedban``'s read half (``agents/partner/
runtime_group.py``) over the same records — the federation store,
the BanList and the fed event log — through
:mod:`nomorals.community.fedban_global`, so chat, the brain tool
and the console all show the same truth.  The console is the
owner's seat, so scope here is the owner tier: every group/
channel in the automatic federation.

Banning and unbanning stay chat-only and are refused in words,
the way ``nm fed sync`` is: they need the live adapter path,
and the console has none — run /fedban from a chat.  The on/off
switch is the exception: flipping it is a store write, no
adapter needed, so ``nm fedban on|off`` works here.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_fedban"]


def _workspace_dir(context: Any) -> Path:
    settings = getattr(context, "settings", None)
    ws = getattr(settings, "workspace_dir", None) if settings else None
    if not ws:
        raise ValueError("no workspace_dir on context")
    return Path(ws)


def _surface(context: Any) -> Any:
    from ...social.chat.group_surface import default_surface

    return default_surface(_workspace_dir(context))


def _usage() -> str:
    return (
        "nm fedban status — the federation switch, your scope, live bans\n"
        "nm fedban scope — the groups a /fedban would reach\n"
        "nm fedban preview <user> — exactly which groups would receive the ban (dry run, bans nobody)\n"
        "nm fedban on|off — switch the whole federation spread\n"
        "nm fedban ban|unban <user> — refused: banning needs the live chat path, run /fedban from a chat"
    )


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _status_data(surface: Any) -> dict[str, Any]:
    from ...community.fedban import live_fed_bans
    from ...community.fedban_global import TIER_OWNER, resolve_scope
    from ...community.federations import FederationStore

    fed = surface.feds.ensure_auto_fed()
    scope = resolve_scope(surface, "", TIER_OWNER)
    return {
        "id": FederationStore.AUTO_FED_ID,
        "enabled": bool(getattr(fed, "enabled", True)),
        "tier": "owner",
        "groups": list(scope.groups),
        "unknown_owner": list(scope.unknown_owner),
        "notes": list(scope.notes),
        "live_bans": [
            {
                "user_id": str(b.user_id),
                "reason": str(getattr(b, "reason", "") or ""),
                "banned_by": str(getattr(b, "banned_by", "") or ""),
            }
            for b in live_fed_bans(surface.bans, FederationStore.AUTO_FED_ID)
        ],
    }


def _status_text(surface: Any) -> str:
    from ...community.fedban_global import (
        ScopeResolution,
        render_scope,
    )

    data = _status_data(surface)
    lines = [
        f"federation ban ({data['id']}): " + ("ON" if data["enabled"] else "OFF"),
        "your tier: bot owner (console is the owner's seat)",
        f"live federation bans: {len(data['live_bans'])}",
    ]
    lines.append(
        render_scope(
            ScopeResolution(
                tier="owner",
                groups=data["groups"],
                unknown_owner=data["unknown_owner"],
                notes=data["notes"],
            ),
            label="scope",
        )
    )
    return "\n".join(lines)


def _cmd_fedban(args: argparse.Namespace, context: Any) -> int:
    """``nm fedban [status|scope|preview <user>|on|off|ban|unban]``."""
    action = getattr(args, "fedban_action", None)
    rest = list(getattr(args, "fedban_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    verb = str(action).lower() if action is not None else "status"
    if verb in ("help", "?"):
        print(_usage())
        return 0
    if verb in ("ban", "unban"):
        # Chat-only, like nm fed sync: the live adapter path is
        # the only way to apply a platform ban.
        return _usage_error(
            "banning needs a live chat — run /fedban "
            + ("<user> [reason]" if verb == "ban" else "unban <user>")
            + " from a chat, not the console"
        )
    if verb in ("on", "off"):
        try:
            surface = _surface(context)
        except Exception as exc:  # noqa: BLE001 - surface path is the whole command
            return _usage_error(f"fedban unavailable: {exc}")
        fed = surface.feds.ensure_auto_fed()
        fed.enabled = verb == "on"
        surface.feds.log_event(
            fed.id, "auto_enabled" if fed.enabled else "auto_disabled", by="console"
        )
        surface.feds.save()
        if as_json:
            print(json.dumps(_status_data(surface), indent=2, default=str))
            return 0
        print(_status_text(surface))
        return 0
    if verb in ("status", "scope"):
        try:
            surface = _surface(context)
        except Exception as exc:  # noqa: BLE001 - surface path is the whole command
            return _usage_error(f"fedban unavailable: {exc}")
        if as_json:
            print(json.dumps(_status_data(surface), indent=2, default=str))
            return 0
        if verb == "scope":
            from ...community.fedban_global import (
                TIER_OWNER,
                render_scope,
                resolve_scope,
            )

            scope = resolve_scope(surface, "", TIER_OWNER)
            print(render_scope(scope, label="federation scope"))
            return 0
        print(_status_text(surface))
        return 0
    if verb == "preview":
        if not rest:
            return _usage_error(
                "usage: nm fedban preview <user> — a user id, or a name the ledger knows"
            )
        try:
            surface = _surface(context)
        except Exception as exc:  # noqa: BLE001 - surface path is the whole command
            return _usage_error(f"fedban unavailable: {exc}")
        from ...community.fedban_global import (
            TIER_OWNER,
            preview_groups,
            render_preview,
            resolve_scope,
        )

        user_id = " ".join(rest).strip()
        scope = resolve_scope(surface, "", TIER_OWNER)
        rows = preview_groups(surface, scope.groups, user_id)
        if as_json:
            print(
                json.dumps(
                    {"user_id": user_id, "tier": TIER_OWNER, "groups": rows}, indent=2, default=str
                )
            )
            return 0
        print(render_preview(rows, user_id=user_id, tier=TIER_OWNER))
        return 0
    return _usage_error(_usage())
