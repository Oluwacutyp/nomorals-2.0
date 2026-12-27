"""Brain tool ``profile`` — the switchable per-person profile.

The brain front door over the one composed ``profiles_query``
(wave 230; the same query chat ``/profile``, ``nm profile`` and
``GET/POST /v1/devon/profiles`` delegate to).  The active
profile is per chat: ``switch`` changes which profile a chat
runs as, ``status`` names the active one.  Owner-context only —
a ``params.actor`` naming anyone else (or blank) is refused,
never honoured or folded into the owner.  Capability is
identical across profiles; preferences and sizing only.

Actions: status | home | actions | list | search | show |
active | export | capabilities | doctor | health | metrics |
learning | lanes | department | qa | create | update | set |
delete | switch | switch_many | import.  Legacy result shapes
for status/list/show/switch/create/delete are rebuilt here.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["handle_profile", "register"]

_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "active", "export", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa",
    "create", "update", "set", "delete", "switch",
    "switch_many", "import")

_FIELDS = {
    "action", "actor", "query", "ref", "profile_id", "id",
    "name", "kind", "person_id", "locale", "timezone",
    "provider", "verbosity", "fallback_chain", "fallback",
    "field", "value", "chat_key", "switches", "rows",
    "profiles", "replace", "confirm", "limit", "offset",
}


def handle_profile(context: Any = None, *, service: Any = None,
                   **kwargs: Any) -> dict[str, Any]:
    """One ``profile`` tool call. Never raises."""
    from ..profiles.query import profiles_query

    raw_action = kwargs.get("action", "status")
    if raw_action is not None and not isinstance(raw_action, str):
        return {"ok": False, "error": "action must be a string"}
    action = str(raw_action or "status").strip().lower() \
        .replace("-", "_")
    unknown = sorted(set(kwargs) - _FIELDS)
    if unknown:
        return {"ok": False,
                "error": "unknown field(s): " + ", ".join(unknown)}
    if action not in _ACTIONS:
        return {"ok": False,
                "error": "unknown action — " + " | ".join(_ACTIONS)}
    fields: dict[str, Any] = {}
    if "actor" in kwargs:
        fields["actor"] = kwargs["actor"]
    for name in ("query", "kind", "person_id", "locale",
                 "timezone", "provider", "verbosity", "field",
                 "value", "chat_key", "switches", "replace",
                 "limit", "offset"):
        if name in kwargs:
            fields[name] = kwargs[name]
    if action in ("create", "update") and "name" in kwargs:
        fields["name"] = kwargs["name"]
    ref = kwargs.get("ref", kwargs.get("profile_id",
                                       kwargs.get("id")))
    if ref is None and action == "show":
        ref = kwargs.get("name")
    if ref is not None:
        fields["ref"] = ref
    if "fallback_chain" in kwargs:
        fields["fallback_chain"] = kwargs["fallback_chain"]
    elif "fallback" in kwargs:
        fallback = kwargs["fallback"]
        if isinstance(fallback, str):
            fallback = [c.strip() for c in fallback.split(",")
                        if c.strip()]
        fields["fallback_chain"] = fallback
    if action == "delete":
        fields["confirm"] = kwargs.get("confirm", True)
    elif "confirm" in kwargs:
        fields["confirm"] = kwargs["confirm"]
    if action == "import":
        fields["rows"] = kwargs.get("rows", kwargs.get("profiles"))
    if action in ("list", "search", "export", "actions",
                  "capabilities", "department", "switch_many",
                  "import"):
        fields.setdefault("limit", 1_000_000)
    try:
        out = profiles_query(action, context=context,
                             service=service, **fields)
    except Exception as exc:  # noqa: BLE001 — never raises
        return {"ok": False,
                "error": f"profile failed ({type(exc).__name__})"}
    if not out.get("ok"):
        result = {"ok": False, "error": out.get("error"),
                  "error_kind": out.get("error_kind")}
        if out.get("ambiguous"):
            result["ambiguous"] = True
            result["candidates"] = out.get("candidates", [])
        return result
    # Legacy shapes rebuilt at this surface.
    if action == "status":
        from ..profiles.service import render_profile
        from ..profiles.store import Profile

        row = out["profile"]
        profile = Profile.from_dict({
            key: row.get(key) for key in (
                "id", "name", "kind", "locale", "timezone",
                "provider", "fallback_chain", "verbosity",
                "person_id", "created_ts", "updated_ts")})
        return {"ok": True,
                "active_profile_id": out["active_profile_id"],
                "profile": row, "count": out["profiles_total"],
                "reply": render_profile(profile, active=True)}
    if action in ("list", "search"):
        return {"ok": True, "profiles": out["profiles"],
                "active_profile_id": out["active_profile_id"],
                "count": out["total"], "buttons": out["buttons"],
                "reply": out["reply"]}
    if action in ("show", "active", "switch", "create",
                  "update", "set"):
        result = {"ok": True, "profile": out["profile"],
                  "buttons": out["buttons"], "reply": out["reply"]}
        if "active_profile_id" in out:
            result["active_profile_id"] = out["active_profile_id"]
        return result
    if action == "delete":
        return {"ok": True, "deleted": out["deleted"],
                "reply": out["reply"]}
    return out


def register(registry: Any) -> None:
    """Attach the ``profile`` tool."""
    context = getattr(registry, "context", None)

    @registry.register(
        "profile",
        description=(
            "The switchable per-person profile — which person a chat "
            "runs as (owner, a household member, Devon, or a custom "
            "profile). action=status|home|actions|list|search|show|"
            "active|export|capabilities|doctor|health|metrics|"
            "learning|lanes|department|qa|create|update|set|delete|"
            "switch|switch_many|import. show/update/set/delete/"
            "switch take ref (id, unique prefix or name part; "
            "switch also needs chat_key); create takes name plus "
            "kind=custom|member, person_id (member), locale, "
            "timezone, provider, verbosity, fallback_chain; set "
            "takes field+value; delete is custom-only. Capability "
            "is identical across profiles — preferences and sizing "
            "only. Owner-context only."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — " + " | ".join(_ACTIONS),
            "ref": "str — profile id/prefix/name (show/update/set/delete/switch)",
            "chat_key": "str — chat the switch applies to (switch)",
            "name": "str — display name (create/update)",
            "kind": "str — custom | member (create); kind filter (list/search)",
            "person_id": "str — household member id (create kind=member)",
            "locale": "str — e.g. en-GB (create/update)",
            "timezone": "str — IANA zone (create/update)",
            "provider": "str — model provider override (create/update)",
            "verbosity": "str — terse | normal | verbose (create/update)",
            "fallback_chain": "list — fallback providers (create/update)",
            "field": "str — setting to set (set)",
            "value": "str — setting value, \"\" clears (set)",
            "query": "str — search words (search)",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def _profile_tool(action: Any = None, ref: Any = None, chat_key: Any = None,
            name: Any = None, kind: Any = None, person_id: Any = None,
            locale: Any = None, timezone: Any = None, provider: Any = None,
            verbosity: Any = None, fallback_chain: Any = None, field: Any = None,
            value: Any = None, query: Any = None, limit: Any = None,
            offset: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"action": action, "ref": ref, "chat_key": chat_key, "name": name, "kind": kind, "person_id": person_id, "locale": locale, "timezone": timezone, "provider": provider, "verbosity": verbosity, "fallback_chain": fallback_chain, "field": field, "value": value, "query": query, "limit": limit, "offset": offset}.items()
               if v is not None}
        return handle_profile(context, **_kw)
