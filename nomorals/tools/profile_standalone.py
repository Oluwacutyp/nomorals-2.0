"""Brain tool ``profile`` — the switchable per-person profile.

The brain front door over ``nomorals.profiles.service.ProfileService``
(the same service chat ``/profile`` and ``nm profile`` use). The
active profile is per chat: ``switch`` changes which profile a chat
runs as, ``status`` names the active one. Owner-context only — a
``params.actor`` naming anyone else is refused, never honoured.

Actions: list | show | switch | create | delete | status.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..profiles.service import (
    ProfileService,
    profile_buttons,
    render_profile,
    render_profiles,
)

__all__ = ["handle_profile", "register"]

_ACTIONS = ("list", "show", "switch", "create", "delete", "status")


def handle_profile(context: Any = None, *, service: Any = None,
                   **kwargs: Any) -> dict[str, Any]:
    """One ``profile`` tool call. Never raises."""
    action = str(kwargs.get("action", "status") or "status").strip().lower()
    actor = str(kwargs.get("actor") or "").strip()
    if actor and actor != "owner":
        return {"ok": False,
                "error": "profile brain tool is owner-context only; "
                         f"actor {actor!r} refused"}
    own = service is None
    if own:
        service = ProfileService.from_context(context)
    try:
        if action not in _ACTIONS:
            return {"ok": False,
                    "error": "unknown action — " + " | ".join(_ACTIONS)}
        chat_key = str(kwargs.get("chat_key") or "")
        active_id = service.active_profile_id(chat_key)
        if action == "status":
            profile = service.active_profile(chat_key)
            return {"ok": True, "active_profile_id": profile.id,
                    "profile": profile.to_dict(),
                    "count": len(service.list_profiles()),
                    "reply": render_profile(profile, active=True)}
        if action == "list":
            profiles = service.list_profiles()
            return {"ok": True, "profiles": [p.to_dict() for p in profiles],
                    "active_profile_id": active_id,
                    "count": len(profiles),
                    "buttons": profile_buttons(profiles),
                    "reply": render_profiles(profiles, active_id=active_id)}
        if action == "show":
            ref = str(kwargs.get("profile_id") or kwargs.get("name")
                      or kwargs.get("id") or "").strip()
            profile = (service.get_profile(ref) if ref
                       else service.active_profile(chat_key))
            if profile is None:
                return {"ok": False,
                        "error": f"no profile {ref!r} — /profile list"}
            return {"ok": True, "profile": profile.to_dict(),
                    "buttons": profile_buttons([profile]),
                    "reply": render_profile(
                        profile, active=profile.id == active_id)}
        if action == "switch":
            pid = str(kwargs.get("profile_id") or kwargs.get("id")
                      or "").strip()
            if not pid:
                return {"ok": False,
                        "error": "switch needs profile_id=<id>"}
            if not chat_key:
                return {"ok": False,
                        "error": "switch needs chat_key=<chat>"}
            profile = service.switch(chat_key, pid)
            return {"ok": True, "profile": profile.to_dict(),
                    "active_profile_id": profile.id,
                    "buttons": profile_buttons([profile]),
                    "reply": render_profile(profile, active=True)}
        if action == "create":
            name = str(kwargs.get("name") or "").strip()
            if not name:
                return {"ok": False,
                        "error": "create needs name=<name>"}
            fallback = kwargs.get("fallback_chain") or kwargs.get("fallback")
            if isinstance(fallback, str):
                fallback = [c.strip() for c in fallback.split(",")
                            if c.strip()]
            profile = service.create_profile(
                name,
                kind=str(kwargs.get("kind") or "custom"),
                person_id=str(kwargs.get("person_id") or ""),
                locale=str(kwargs.get("locale") or ""),
                timezone=str(kwargs.get("timezone") or ""),
                provider=str(kwargs.get("provider") or ""),
                fallback_chain=list(fallback or []),
                verbosity=str(kwargs.get("verbosity") or ""))
            return {"ok": True, "profile": profile.to_dict(),
                    "buttons": profile_buttons([profile]),
                    "reply": render_profile(profile)}
        if action == "delete":
            pid = str(kwargs.get("profile_id") or kwargs.get("id")
                      or "").strip()
            if not pid:
                return {"ok": False,
                        "error": "delete needs profile_id=<id>"}
            if service.delete_profile(pid):
                return {"ok": True, "deleted": pid,
                        "reply": f"deleted profile {pid}."}
            return {"ok": False,
                    "error": f"no profile {pid!r} — /profile list"}
        return {"ok": False, "error": "unknown action"}
    except (ValueError, TypeError, PermissionError, KeyError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if own and hasattr(service, "close"):
            service.close()


def register(registry: Any) -> None:
    """Attach the ``profile`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "profile",
        description=(
            "The switchable per-person profile — which person a chat "
            "runs as (owner, a household member, Devon, or a custom "
            "profile). action=list|show|switch|create|delete|status. "
            "show/switch take profile_id (switch also needs chat_key); "
            "create takes name plus kind=custom|member, person_id "
            "(member), locale, timezone, provider, verbosity, "
            "fallback_chain; delete takes profile_id (custom only). "
            "Owner-context only."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list | show | switch | create | delete | status",
            "profile_id": "str — profile id (show/switch/delete)",
            "chat_key": "str — chat the switch applies to (switch)",
            "name": "str — display name (create)",
            "kind": "str — custom | member (create)",
            "person_id": "str — household member id (create kind=member)",
            "locale": "str — e.g. en-GB (create)",
            "timezone": "str — IANA zone (create)",
            "provider": "str — model provider override (create)",
            "verbosity": "str — terse | normal | verbose (create)",
            "fallback_chain": "str — comma-separated providers (create)",
        },
    )
    def _profile_tool(**kwargs: Any) -> dict[str, Any]:
        return handle_profile(context, **kwargs)
