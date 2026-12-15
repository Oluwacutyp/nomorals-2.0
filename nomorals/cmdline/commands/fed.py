"""``nm fed`` — the federation board from the console.

The console twin of chat /fedinfo + /myfeds + /fedsync's read
half (``agents/partner/runtime_group.py``) over the same
records — the federation store, the BanList and the fed event
log — through :func:`nomorals.community.fedban.fed_status_data`
and :func:`nomorals.community.fedban.render_fed_status`, so
chat, the brain tool and the console all show the same truth.
The console is the owner's seat, so it shows every federation
— no admin gate (chat's gate proves each sender's adminship
through the platform; the console needs no proof).

Syncing stays chat-only and is refused in words, the way
``nm community sync`` is: it needs the live adapter path, and
the console has none — run /fedsync from a chat.  Banning and
unbanning stay chat-only for the same reason.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_fed"]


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
    return ("nm fed — list every federation with its groups and live bans\n"
            "nm fed status — the same board\n"
            "nm fed info <fed-id|name> — one federation's full per-group ban state\n"
            "nm fed sync <fed-id> — refused: syncing needs the live chat path, run /fedsync from a chat\n"
            "banning and unbanning stay chat-only too — /fban, /funban, /ban, /unban from a chat")


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _resolve(surface: Any, query: str) -> tuple[Any | None, str | None]:
    """One fed by id, exact name, or a unique substring —
    (fed, None), or (None, error)."""
    query = str(query or "").strip()
    if not query:
        return None, "name a federation — nm fed lists them"
    feds = surface.feds.all()
    for fed in feds:
        if str(fed.id) == query or str(fed.name) == query:
            return fed, None
    low = query.lower()
    matches = [f for f in feds
               if low in str(f.id).lower()
               or low in str(f.name).lower()]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        names = ", ".join(f"{f.id} ({f.name})" for f in matches)
        return None, (f"more than one federation matches "
                      f"{query!r}: {names} — name one.")
    return None, f"no federation matches {query!r}."


def _list(surface: Any) -> str:
    from ...community.fedban import live_fed_bans

    rows = []
    for fed in surface.feds.all():
        groups = surface.fed_groups(fed)
        bans = live_fed_bans(surface.bans, fed.id)
        tag = ""
        if getattr(fed, "auto", False):
            tag = (" — automatic, "
                   + ("ON" if getattr(fed, "enabled", True)
                      else "OFF")
                   + ", spread: "
                   + ("any group admin" if getattr(
                       fed, "spread_any_admin", False)
                      else "fed admins + owner"))
        rows.append(
            f"{fed.id} · {fed.name}{tag} · "
            f"{len(groups)} group{'s' if len(groups) != 1 else ''} · "
            f"{len(bans)} live ban{'s' if len(bans) != 1 else ''}")
    if not rows:
        return ("no federations yet — the automatic federation is "
                "created on first boot; see /fedauto in a chat.")
    return "federations:\n" + "\n".join(rows)


def _list_json(surface: Any) -> dict[str, Any]:
    from ...community.fedban import fed_status_data

    return {"federations": [
        fed_status_data(surface, fed)
        for fed in surface.feds.all()]}


def _cmd_fed(args: argparse.Namespace, context: Any) -> int:
    """``nm fed [list|status|info <fed-id|name>|sync <fed-id>]``."""
    action = getattr(args, "fed_action", None)
    rest = list(getattr(args, "fed_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    verb = str(action).lower() if action is not None else "list"
    if verb in ("help", "?"):
        print(_usage())
        return 0
    if verb == "sync":
        # Chat-only, like nm community sync: the live adapter
        # path is the only way to re-apply a platform ban.
        return _usage_error(
            "syncing needs a live chat — run /fedsync <fed-id> "
            "from a chat, not the console")
    if verb in ("list", "ls", "status"):
        try:
            surface = _surface(context)
        except Exception as exc:  # noqa: BLE001 - surface path is the whole command
            return _usage_error(f"fed unavailable: {exc}")
        if as_json:
            print(json.dumps(_list_json(surface), indent=2,
                             default=str))
            return 0
        print(_list(surface))
        return 0
    if verb == "info":
        if not rest:
            return _usage_error(
                "usage: nm fed info <fed-id|name> — nm fed lists "
                "the federations and their ids")
        try:
            surface = _surface(context)
        except Exception as exc:  # noqa: BLE001 - surface path is the whole command
            return _usage_error(f"fed unavailable: {exc}")
        fed, error = _resolve(surface, " ".join(rest))
        if error:
            print(error)
            return 0
        from ...community.fedban import (
            fed_status_data,
            render_fed_status,
        )

        if as_json:
            print(json.dumps(fed_status_data(surface, fed),
                             indent=2, default=str))
            return 0
        print(render_fed_status(surface, fed))
        return 0
    return _usage_error(_usage())
