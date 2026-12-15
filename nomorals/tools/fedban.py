"""Federation-ban tool: ``fedban`` — the brain's answer to
"are my bans actually enforced everywhere?", "which groups is
<user> banned in?" and "is the automatic federation on?"

Read-only: the tool reports the same honest status chat
``/fedinfo`` shows, over the same records — the federation
store, the BanList and the fed event log — through
:func:`nomorals.community.fedban.render_fed_status`, and the
same dry-run preview chat ``/fedban preview`` shows, through
:mod:`nomorals.community.fedban_global`.  It never bans,
unbans or syncs: enforcement needs the live adapter path, so
``action=ban``, ``action=unban`` and ``action=sync`` are
refused in words and point at ``/fedban`` / ``/fedsync`` in a
chat.

``action=status`` (default) boards every federation: the
automatic fed (on/off, spread mode, groups covered) and each
manual fed with its group count and live-ban count; a
``fed=<id or name>`` narrows it to one fed's full per-group
ban state.  ``action=info`` is the same, single-fed view.
``action=scope`` lists the groups a ``/fedban`` from the owner
would reach.  ``action=preview`` with ``user=<id>`` lists
exactly which groups would receive the ban — a dry run that
bans nobody.  A fed no event ever named a group for reads as
"unknown — run /fedsync", never as enforced.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = [
    "register",
]


def _surface(context: Any) -> Any:
    from ..social.chat.group_surface import default_surface

    settings = getattr(context, "settings", None)
    ws_dir = getattr(settings, "workspace_dir", ".") or "."
    return default_surface(ws_dir)


def _resolve_fed(surface: Any, needle: str) -> Any | None:
    """One fed by id, exact name, or a unique substring of
    either — None when nothing matches, the fed itself when
    exactly one does.  Ambiguity is the caller's to resolve:
    this returns a list marker instead, via ``_resolve_fed``
    callers checking the type."""
    needle = str(needle or "").strip()
    if not needle:
        return None
    feds = surface.feds.all()
    for fed in feds:
        if str(fed.id) == needle or str(fed.name) == needle:
            return fed
    low = needle.lower()
    matches = [f for f in feds
               if low in str(f.id).lower()
               or low in str(f.name).lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return matches
    return None


def _overview(surface: Any) -> str:
    from ..community.fedban import live_fed_bans

    lines = ["federations:"]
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
        lines.append(
            f"{fed.id} · {fed.name}{tag} · "
            f"{len(groups)} group{'s' if len(groups) != 1 else ''} · "
            f"{len(bans)} live ban{'s' if len(bans) != 1 else ''}")
    if len(lines) == 1:
        lines.append("none — the automatic federation is created "
                     "on first boot; see /fedauto in a chat.")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the ``fedban`` tool."""
    context = registry.context

    @registry.register(
        "fedban",
        description=(
            "Federation ban status: are bans actually enforced "
            "in every group/channel, or only on paper? "
            "action=status boards every federation (the "
            "automatic fed's on/off + spread mode, each fed's "
            "groups and live bans); fed=<id or name> narrows it "
            "to one fed's full per-group ban state — enforced, "
            "refused with the reason, or unknown. action=info "
            "is the single-fed view. action=scope lists the "
            "groups a /fedban from the owner would reach; "
            "action=preview with user=<id> lists exactly which "
            "groups would receive the ban, a dry run that bans "
            "nobody. Read-only: banning, unbanning and syncing "
            "need the live chat path, so action=ban, "
            "action=unban and action=sync are refused and point "
            "at /fedban / /fedsync."
        ),
        capability=Capability.MEM_READ,
    )
    def fedban_tool(
        action: str = "status",
        fed: str = "",
        user: str = "",
    ) -> dict[str, Any]:
        from ..community.fedban import render_fed_status

        action = str(action or "status").strip().lower()
        if action == "sync":
            return {"ok": True,
                    "text": ("syncing needs the live chat path — "
                             "run /fedsync <fed-id> from a chat, "
                             "not the brain tool.")}
        if action in ("ban", "unban"):
            return {"ok": True,
                    "text": ("banning needs the live chat path — "
                             "run /fedban "
                             + ("<user> [reason]" if action == "ban"
                                else "unban <user>")
                             + " from a chat, not the brain tool.")}
        if action not in ("status", "info", "scope", "preview"):
            return {"ok": False,
                    "error": f"unknown action {action!r}"}
        surface = _surface(context)
        if action == "scope":
            from ..community.fedban_global import (
                TIER_OWNER,
                render_scope,
                resolve_scope,
            )

            scope = resolve_scope(surface, "", TIER_OWNER)
            return {"ok": True,
                    "text": render_scope(
                        scope, label="federation scope")}
        if action == "preview":
            user_id = str(user or "").strip()
            if not user_id:
                return {"ok": False,
                        "error": "preview needs user=<id>"}
            from ..community.fedban_global import (
                TIER_OWNER,
                preview_groups,
                render_preview,
                resolve_scope,
            )

            scope = resolve_scope(surface, "", TIER_OWNER)
            rows = preview_groups(surface, scope.groups, user_id)
            return {"ok": True,
                    "text": render_preview(
                        rows, user_id=user_id, tier=TIER_OWNER)}
        if str(fed or "").strip():
            found = _resolve_fed(surface, fed)
            if isinstance(found, list):
                names = ", ".join(
                    f"{f.id} ({f.name})" for f in found)
                return {"ok": True,
                        "text": (f"more than one federation "
                                 f"matches {fed!r}: {names} — "
                                 f"name one.")}
            if found is None:
                return {"ok": True,
                        "text": f"no federation matches {fed!r}."}
            return {"ok": True,
                    "text": render_fed_status(surface, found)}
        if action == "info":
            return {"ok": True,
                    "text": ("name one federation: "
                             "fed=<id or name>. "
                             + _overview(surface))}
        return {"ok": True, "text": _overview(surface)}
