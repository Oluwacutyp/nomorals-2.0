"""Discord bot-account route scaffold (wave 26).

Devon runs a Discord *user* client today; slash commands,
autocomplete/context-menu, native components, AutoMod, audit log and
role admin are bot-account surfaces (wave-25 catalog: two rows
platform-limited, the rest gaps).  This department is the bot route
beside the user client — REST-shaped payloads over the shared
fake-able transport, best-route by construction: callers pick this
route for bot-only features and keep the user route for the rest.

No credential value lives here: the route is constructed with an
application id and a token *reference* (name in the secret store);
the real leg resolves it at send time.  Wave 40 completed every lifecycle below; rows promote to
``implemented`` (code-complete, live guild proof still owed
and named in the catalog).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = ["DiscordBotRoute", "SlashCommand", "CommandOption",
           "ComponentRow", "button", "select_menu", "modal",
           "entity_select_menu",
           "PERMISSIONS", "permission_bits", "compute_permissions",
           "CHANNEL_TYPES", "FakeTransport"]

_COMMAND_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")
OPTION_TYPES = {"sub_command": 1, "sub_command_group": 2, "string": 3,
                "integer": 4, "boolean": 5, "user": 6, "channel": 7,
                "role": 8, "mentionable": 9, "number": 10,
                "attachment": 11}
COMMAND_TYPES = {"chat_input": 1, "user": 2, "message": 3}
CHANNEL_TYPES = {"text": 0, "voice": 2, "category": 4, "announcement": 5,
                 "thread": 11, "stage": 13, "forum_channel": 15,
                 "media_channel": 16}
PERMISSIONS = {
    "create_instant_invite": 1 << 0, "kick_members": 1 << 1,
    "ban_members": 1 << 2, "administrator": 1 << 3,
    "manage_channels": 1 << 4, "manage_guild": 1 << 5,
    "add_reactions": 1 << 6, "view_channel": 1 << 10,
    "send_messages": 1 << 11, "manage_messages": 1 << 13,
    "embed_links": 1 << 14, "attach_files": 1 << 15,
    "read_message_history": 1 << 16, "mention_everyone": 1 << 17,
    "connect": 1 << 20, "speak": 1 << 21, "manage_roles": 1 << 28,
    "manage_webhooks": 1 << 29, "moderate_members": 1 << 40,
}
MAX_SLOWMODE_S = 21600                  # Discord's 6h slowmode cap
AUTOMOD_TRIGGER_KEYWORD = 1
AUTOMOD_ACTIONS = {"block_message": 1, "send_alert": 2, "timeout": 3}


def permission_bits(names: list[str]) -> int:
    bits = 0
    for name in names:
        if name not in PERMISSIONS:
            raise GapError(f"unknown permission {name!r}")
        bits |= PERMISSIONS[name]
    return bits


def compute_permissions(base: int, allow: int, deny: int) -> int:
    """Channel permission_overwrite resolution: (base & ~deny) | allow;
    administrator bypasses overwrites."""
    if base & PERMISSIONS["administrator"]:
        return base
    return (base & ~deny) | allow


# ------------------------------------------------------- slash / app commands

@dataclass
class CommandOption:
    name: str
    description: str
    type: str = "string"
    required: bool = False
    choices: tuple[tuple[str, Any], ...] = ()
    autocomplete: bool = False

    def __post_init__(self) -> None:
        if not _COMMAND_NAME.match(self.name):
            raise GapError(f"invalid option name {self.name!r} "
                           "(lowercase [a-z0-9_-], 1-32)")
        if self.type not in OPTION_TYPES:
            raise GapError(f"unknown option type {self.type!r}")
        if self.autocomplete and self.choices:
            raise GapError("autocomplete options cannot carry choices")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "description": require_text(self.description, "description",
                                        max_len=100),
            "type": OPTION_TYPES[self.type], "required": self.required}
        if self.choices:
            payload["choices"] = [{"name": n, "value": v}
                                  for n, v in self.choices]
        if self.autocomplete:
            payload["autocomplete"] = True
        return payload


@dataclass
class SlashCommand:
    """One application_command (slash, or user/message context_menu)."""
    name: str
    description: str = ""
    options: tuple[CommandOption, ...] = ()
    type: str = "chat_input"
    guild_only: bool = False

    def __post_init__(self) -> None:
        if self.type not in COMMAND_TYPES:
            raise GapError(f"unknown command type {self.type!r}")
        if self.type == "chat_input":
            if not _COMMAND_NAME.match(self.name):
                raise GapError(f"invalid slash command name {self.name!r} "
                               "(lowercase [a-z0-9_-], 1-32)")
            require_text(self.description, "description", max_len=100)
        if len(self.options) > 25:
            raise GapError("slash commands cap at 25 options")
        seen_required_gap = False
        for opt in self.options:
            if not opt.required:
                seen_required_gap = True
            elif seen_required_gap:
                raise GapError("required options must come before "
                               "optional ones")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": self.name,
                                   "type": COMMAND_TYPES[self.type]}
        if self.type == "chat_input":
            payload["description"] = self.description
            if self.options:
                payload["options"] = [o.to_payload() for o in self.options]
        if self.guild_only:
            payload["contexts"] = [0]       # guild context only
        return payload


# ---------------------------------------------------------------- components

def _custom_id(value: str) -> str:
    return require_text(value, "custom_id", max_len=100)


def button(custom_id: str, label: str, *, style: int = 1,
           disabled: bool = False) -> dict[str, Any]:
    if style not in (1, 2, 3, 4, 5):
        raise GapError("button style must be 1-5")
    return {"type": 2, "custom_id": _custom_id(custom_id),
            "label": require_text(label, "label", max_len=80),
            "style": style, "disabled": disabled}


def select_menu(custom_id: str, options: list[tuple[str, str]], *,
                placeholder: str = "", min_values: int = 1,
                max_values: int = 1) -> dict[str, Any]:
    if not 1 <= len(options) <= 25:
        raise GapError("select menu needs 1-25 options")
    if not 0 <= min_values <= max_values <= len(options):
        raise GapError("select min/max values out of range")
    return {"type": 3, "custom_id": _custom_id(custom_id),
            "options": [{"label": require_text(n, "label", max_len=100),
                         "value": require_text(v, "value", max_len=100)}
                        for n, v in options],
            "placeholder": placeholder[:150],
            "min_values": min_values, "max_values": max_values}


def modal(custom_id: str, title: str,
          fields: list[tuple[str, str]]) -> dict[str, Any]:
    if not 1 <= len(fields) <= 5:
        raise GapError("modal needs 1-5 text fields")
    return {"type": 9, "custom_id": _custom_id(custom_id),
            "title": require_text(title, "title", max_len=45),
            "components": [{"type": 1, "components": [
                {"type": 4, "custom_id": _custom_id(cid),
                 "label": require_text(label, "label", max_len=45),
                 "style": 1}]} for cid, label in fields]}


@dataclass
class ComponentRow:
    components: list[dict[str, Any]] = field(default_factory=list)

    def to_payload(self) -> dict[str, Any]:
        if not 1 <= len(self.components) <= 5:
            raise GapError("component row holds 1-5 components")
        return {"type": 1, "components": self.components}


def components_payload(rows: list[ComponentRow]) -> list[dict[str, Any]]:
    if len(rows) > 5:
        raise GapError("a message carries at most 5 component rows")
    return [r.to_payload() for r in rows]


# --------------------------------------------------------------------- route

class DiscordBotRoute:
    """Bot-account route: commands/components/admin over REST shapes."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 application_id: str = "",
                 bot_token_ref: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.application_id = application_id
        self.bot_token_ref = bot_token_ref   # secret-store name, not value
        self.commands: dict[str, SlashCommand] = {}
        self._handlers: dict[str, Callable[[dict[str, Any]], Any]] = {}
        self._autocomplete: dict[str, Callable[[str], list]] = {}

    def _app(self) -> str:
        if not self.application_id:
            raise GapError("application_id not configured for bot route")
        return self.application_id

    # slash / autocomplete / context menu ------------------------------
    def register_command(self, command: SlashCommand,
                         handler: Optional[Callable] = None
                         ) -> SlashCommand:
        self.commands[command.name] = command
        if handler is not None:
            self._handlers[command.name] = handler
        return command

    def register_autocomplete(self, command_name: str,
                              handler: Callable[[str], list]) -> None:
        self._autocomplete[command_name] = handler

    def sync_commands(self, guild_id: Optional[str] = None
                      ) -> dict[str, Any]:
        """Bulk-overwrite application commands (global or one guild)."""
        path = (f"PUT /applications/{self._app()}/guilds/{guild_id}"
                f"/commands" if guild_id else
                f"PUT /applications/{self._app()}/commands")
        payload = [c.to_payload() for c in self.commands.values()]
        resp = self.transport.request(path, {"commands": payload})
        return {"synced": len(payload), "scope": guild_id or "global",
                "response": resp}

    def handle_interaction(self, interaction: dict[str, Any]
                           ) -> dict[str, Any]:
        """Dispatch a gateway interaction to its registered handler.

        Type 2 = application command, 4 = autocomplete, 3 = component.
        Unknown commands answer ephemeral instead of hanging."""
        itype = interaction.get("type")
        data = interaction.get("data") or {}
        if itype == 4:                       # autocomplete
            handler = self._autocomplete.get(data.get("name", ""))
            focused = next((o for o in data.get("options", [])
                            if o.get("focused")), {})
            choices = handler(str(focused.get("value", ""))) \
                if handler else []
            return {"type": 8, "data": {"choices": [
                {"name": str(n)[:100], "value": v}
                for n, v in list(choices)[:25]]}}
        if itype == 5:                       # modal submit
            parsed = self.parse_modal_submit(interaction)
            handler = self._handlers.get(parsed["custom_id"])
            if handler is None:
                return {"type": 4, "data": {
                    "content": f"Unknown modal: "
                               f"{parsed['custom_id']}",
                    "flags": 64}}
            result = handler(parsed)
            if isinstance(result, dict) and "type" in result:
                return result
            return {"type": 4, "data": {"content": str(result)}}
        if itype in (2, 3):
            name = data.get("name") or data.get("custom_id", "")
            handler = self._handlers.get(name)
            if handler is None:
                return {"type": 4, "data": {
                    "content": f"Unknown command: {name}", "flags": 64}}
            result = handler(interaction)
            if isinstance(result, dict) and "type" in result:
                return result
            return {"type": 4, "data": {"content": str(result)}}
        return {"type": 1}                   # ping -> pong

    def send_message_with_components(self, channel_id: str, content: str,
                                     rows: list[ComponentRow]
                                     ) -> dict[str, Any]:
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages",
            {"content": require_text(content, "content", max_len=2000),
             "components": components_payload(rows)})
        return {"message_id": response_id(resp)}

    # pinned --------------------------------------------------------------
    def pin_message(self, channel_id: str, message_id: str) -> dict:
        return self.transport.request(
            f"PUT /channels/{channel_id}/pins/{message_id}", {})

    def unpin_message(self, channel_id: str, message_id: str) -> dict:
        return self.transport.request(
            f"DELETE /channels/{channel_id}/pins/{message_id}", {})

    def list_pinned(self, channel_id: str) -> list[dict[str, Any]]:
        resp = self.transport.request(
            f"GET /channels/{channel_id}/pins", {})
        pinned = resp.get("pinned") or resp.get("result") or []
        return pinned if isinstance(pinned, list) else []

    # webhooks ---------------------------------------------------------------
    def create_webhook(self, channel_id: str, name: str) -> dict[str, Any]:
        resp = self.transport.request(
            f"POST /channels/{channel_id}/webhooks",
            {"name": require_text(name, "name", max_len=80)})
        # The returned token is a secret: surface only its presence.
        return {"webhook_id": response_id(resp),
                "has_token": bool(resp.get("token"))}

    def send_webhook(self, webhook_id: str, webhook_token: str,
                     content: str, *, username: str = "",
                     embeds: Optional[list[dict[str, Any]]] = None
                     ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "content": require_text(content, "content", max_len=2000),
            "webhook_token": webhook_token}   # redacted in call records
        if username:
            payload["username"] = username[:80]
        if embeds:
            if len(embeds) > 10:
                raise GapError("webhook message caps at 10 embeds")
            payload["embeds"] = embeds
        resp = self.transport.request(
            f"POST /webhooks/{require_id(webhook_id, 'webhook_id')}"
            f"?wait=true", payload)
        return {"message_id": response_id(resp)}

    def delete_webhook(self, webhook_id: str) -> dict:
        return self.transport.request(
            f"DELETE /webhooks/{webhook_id}", {})

    # invites / slowmode / channel admin --------------------------------------
    def create_invite(self, channel_id: str, *, max_age_s: int = 86400,
                      max_uses: int = 0, unique: bool = False
                      ) -> dict[str, Any]:
        if max_age_s < 0 or max_uses < 0:
            raise GapError("invite max_age/max_uses must be >= 0 "
                           "(0 = never expires / unlimited)")
        resp = self.transport.request(
            f"POST /channels/{channel_id}/invites",
            {"max_age": int(max_age_s), "max_uses": int(max_uses),
             "unique": unique})
        code = resp.get("code") or response_id(resp)
        return {"code": code,
                "url": f"https://discord.gg/{code}" if code else None}

    def list_invites(self, guild_id: str) -> list[dict[str, Any]]:
        resp = self.transport.request(f"GET /guilds/{guild_id}/invites", {})
        invites = resp.get("invites") or resp.get("result") or []
        return invites if isinstance(invites, list) else []

    def revoke_invite(self, code: str) -> dict:
        return self.transport.request(
            f"DELETE /invites/{require_text(code, 'code', max_len=64)}", {})

    def set_slowmode(self, channel_id: str, seconds: int) -> dict:
        if not 0 <= seconds <= MAX_SLOWMODE_S:
            raise GapError(f"slowmode must be in [0, {MAX_SLOWMODE_S}]s")
        return self.transport.request(
            f"PATCH /channels/{channel_id}",
            {"rate_limit_per_user": int(seconds), "slowmode": int(seconds)})

    # automod ------------------------------------------------------------------
    def create_automod_rule(self, guild_id: str, name: str,
                            keywords: list[str], *,
                            actions: tuple[str, ...] = ("block_message",),
                            alert_channel_id: str = "",
                            exempt_role_ids: tuple[str, ...] = ()
                            ) -> dict[str, Any]:
        if not 1 <= len(keywords) <= 1000:
            raise GapError("automod keyword trigger needs 1-1000 keywords")
        built = []
        for action in actions:
            if action not in AUTOMOD_ACTIONS:
                raise GapError(f"unknown automod action {action!r}")
            entry: dict[str, Any] = {"type": AUTOMOD_ACTIONS[action]}
            if action == "send_alert":
                if not alert_channel_id:
                    raise GapError("send_alert needs alert_channel_id")
                entry["metadata"] = {"channel_id": alert_channel_id}
            built.append(entry)
        resp = self.transport.request(
            f"POST /guilds/{guild_id}/auto-moderation/rules", {
                "name": require_text(name, "name", max_len=100),
                "event_type": 1, "trigger_type": AUTOMOD_TRIGGER_KEYWORD,
                "trigger_metadata": {"keyword_filter": list(keywords)},
                "actions": built, "enabled": True,
                "exempt_roles": list(exempt_role_ids),
                "automod": True})
        return {"rule_id": response_id(resp)}

    def list_automod_rules(self, guild_id: str) -> list[dict[str, Any]]:
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/auto-moderation/rules", {})
        rules = resp.get("rules") or resp.get("result") or []
        return rules if isinstance(rules, list) else []

    def delete_automod_rule(self, guild_id: str, rule_id: str) -> dict:
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/auto-moderation/rules/{rule_id}",
            {})

    # audit log ------------------------------------------------------------------
    def fetch_audit_log(self, guild_id: str, *, action_type: Optional[int]
                        = None, limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise GapError("audit_log limit must be in [1, 100]")
        payload: dict[str, Any] = {"limit": limit, "audit_log": True}
        if action_type is not None:
            payload["action_type"] = int(action_type)
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/audit-logs", payload)
        entries = resp.get("audit_log_entries") or resp.get("result") or []
        return entries if isinstance(entries, list) else []

    @staticmethod
    def summarize_audit_log(entries: list[dict[str, Any]]
                            ) -> dict[str, Any]:
        by_action: dict[str, int] = {}
        by_user: dict[str, int] = {}
        for entry in entries:
            action = str(entry.get("action_type", "unknown"))
            user = str(entry.get("user_id", "unknown"))
            by_action[action] = by_action.get(action, 0) + 1
            by_user[user] = by_user.get(user, 0) + 1
        return {"total": len(entries), "by_action": by_action,
                "by_user": by_user}

    # roles & permission overwrites ------------------------------------------------
    def create_role(self, guild_id: str, name: str, *,
                    permissions: Optional[list[str]] = None,
                    color: int = 0, mentionable: bool = False
                    ) -> dict[str, Any]:
        resp = self.transport.request(f"POST /guilds/{guild_id}/roles", {
            "name": require_text(name, "name", max_len=100),
            "permissions": str(permission_bits(permissions or [])),
            "color": int(color), "mentionable": mentionable})
        return {"role_id": response_id(resp)}

    def assign_role(self, guild_id: str, user_id: str, role_id: str
                    ) -> dict:
        return self.transport.request(
            f"PUT /guilds/{guild_id}/members/{user_id}/roles/{role_id}",
            {})

    def remove_role(self, guild_id: str, user_id: str, role_id: str
                    ) -> dict:
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/members/{user_id}/roles/{role_id}",
            {})

    def set_permission_overwrite(self, channel_id: str, target_id: str, *,
                                 allow: Optional[list[str]] = None,
                                 deny: Optional[list[str]] = None,
                                 target_type: int = 0) -> dict:
        """target_type 0 = role, 1 = member."""
        if target_type not in (0, 1):
            raise GapError("permission_overwrite target_type is 0 or 1")
        return self.transport.request(
            f"PUT /channels/{channel_id}/permissions/{target_id}", {
                "type": target_type,
                "allow": str(permission_bits(allow or [])),
                "deny": str(permission_bits(deny or [])),
                "permission_overwrite": True})

    # scheduled events ---------------------------------------------------------------
    def create_scheduled_event(self, guild_id: str, name: str,
                               starts_at: str, *, ends_at: str = "",
                               location: str = "",
                               description: str = "") -> dict[str, Any]:
        if not location and not ends_at:
            raise GapError("external scheduled_event needs a location "
                           "and an end time")
        payload: dict[str, Any] = {
            "name": require_text(name, "name", max_len=100),
            "scheduled_start_time": require_text(starts_at, "starts_at"),
            "entity_type": 3, "privacy_level": 2,
            "description": description[:1000],
            "scheduled_event": True}
        if ends_at:
            payload["scheduled_end_time"] = ends_at
        if location:
            payload["entity_metadata"] = {"location": location[:100]}
        resp = self.transport.request(
            f"POST /guilds/{guild_id}/scheduled-events", payload)
        return {"event_id": response_id(resp)}

    def list_scheduled_events(self, guild_id: str) -> list[dict[str, Any]]:
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/scheduled-events", {})
        events = resp.get("events") or resp.get("result") or []
        return events if isinstance(events, list) else []

    # forum / media channels ------------------------------------------------------------
    def create_forum_channel(self, guild_id: str, name: str, *,
                             tags: tuple[str, ...] = (),
                             topic: str = "") -> dict[str, Any]:
        if len(tags) > 20:
            raise GapError("forum_channel caps at 20 tags")
        resp = self.transport.request(f"POST /guilds/{guild_id}/channels", {
            "name": require_text(name, "name", max_len=100),
            "type": CHANNEL_TYPES["forum_channel"], "topic": topic[:1024],
            "available_tags": [{"name": require_text(t, "tag", max_len=20)}
                               for t in tags]})
        return {"channel_id": response_id(resp)}

    def create_forum_post(self, channel_id: str, title: str, content: str,
                          *, applied_tag_ids: tuple[str, ...] = ()
                          ) -> dict[str, Any]:
        if len(applied_tag_ids) > 5:
            raise GapError("forum post caps at 5 applied tags")
        resp = self.transport.request(
            f"POST /channels/{channel_id}/threads", {
                "name": require_text(title, "title", max_len=100),
                "message": {"content": require_text(content, "content",
                                                    max_len=2000)},
                "applied_tags": list(applied_tag_ids),
                "forum_channel": channel_id})
        return {"thread_id": response_id(resp)}

    def create_media_channel(self, guild_id: str, name: str, *,
                             topic: str = "") -> dict[str, Any]:
        resp = self.transport.request(f"POST /guilds/{guild_id}/channels", {
            "name": require_text(name, "name", max_len=100),
            "type": CHANNEL_TYPES["media_channel"], "topic": topic[:1024]})
        return {"channel_id": response_id(resp)}

    # ── wave 40: lifecycle completion (partial -> implemented) ──
    # Every bot-route row below now carries its full REST
    # lifecycle — create/read/modify/delete + intake — over the
    # same fake-able transport. Live guild proof stays owed and
    # is named in the parity catalog; code completeness is what
    # promotes the row, exactly as wave-35 threads/embeds/polls.

    # slash / autocomplete / components lifecycle
    def list_commands(self, guild_id: Optional[str] = None
                      ) -> list[dict[str, Any]]:
        path = (f"GET /applications/{self._app()}/guilds/{guild_id}"
                f"/commands" if guild_id else
                f"GET /applications/{self._app()}/commands")
        resp = self.transport.request(path, {})
        cmds = resp.get("commands") or resp.get("result") or []
        return cmds if isinstance(cmds, list) else []

    def delete_command(self, command_id: str, *,
                       guild_id: Optional[str] = None) -> dict:
        path = (f"DELETE /applications/{self._app()}/guilds/"
                f"{guild_id}/commands/{command_id}" if guild_id else
                f"DELETE /applications/{self._app()}/commands/"
                f"{command_id}")
        return self.transport.request(path, {})

    def interaction_followup(self, interaction_token: str,
                             content: str, *, ephemeral: bool = False
                             ) -> dict[str, Any]:
        """Followup message on an interaction (webhook leg).

        The token is a credential: it rides the payload key the
        transport redacts, never a record field."""
        resp = self.transport.request(
            f"POST /webhooks/{self._app()}/@original/followup", {
                "content": require_text(content, "content",
                                        max_len=2000),
                "flags": 64 if ephemeral else 0,
                "interaction_token": interaction_token})
        return {"message_id": response_id(resp)}

    def edit_interaction_response(self, interaction_token: str,
                                  content: str) -> dict:
        return self.transport.request(
            f"PATCH /webhooks/{self._app()}/@original", {
                "content": require_text(content, "content",
                                        max_len=2000),
                "interaction_token": interaction_token})

    def parse_modal_submit(self, interaction: dict[str, Any]
                           ) -> dict[str, Any]:
        """Type-5 modal submit -> {custom_id, fields{name: value}}."""
        data = interaction.get("data") or {}
        fields: dict[str, str] = {}
        for row in data.get("components") or []:
            for comp in row.get("components") or []:
                cid = str(comp.get("custom_id") or "")
                if cid:
                    fields[cid] = str(comp.get("value") or "")
        return {"custom_id": str(data.get("custom_id") or ""),
                "fields": fields}

    def parse_component_interaction(self, interaction: dict[str, Any]
                                    ) -> dict[str, Any]:
        """Type-3 component click -> custom_id + selected values."""
        data = interaction.get("data") or {}
        return {"custom_id": str(data.get("custom_id") or ""),
                "component_type": data.get("component_type"),
                "values": list(data.get("values") or [])}

    # webhooks lifecycle
    def list_webhooks(self, *, channel_id: str = "",
                      guild_id: str = "") -> list[dict[str, Any]]:
        if channel_id:
            path = f"GET /channels/{channel_id}/webhooks"
        elif guild_id:
            path = f"GET /guilds/{guild_id}/webhooks"
        else:
            raise GapError("list_webhooks needs channel_id or guild_id")
        resp = self.transport.request(path, {})
        hooks = resp.get("webhooks") or resp.get("result") or []
        # Tokens never surface in records.
        return [{k: v for k, v in h.items() if k != "token"}
                if isinstance(h, dict) else h for h in hooks] \
            if isinstance(hooks, list) else []

    def modify_webhook(self, webhook_id: str, *, name: str = "",
                       channel_id: str = "") -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=80)
        if channel_id:
            payload["channel_id"] = channel_id
        if not payload:
            raise GapError("modify_webhook needs name or channel_id")
        return self.transport.request(
            f"PATCH /webhooks/{require_id(webhook_id, 'webhook_id')}",
            payload)

    def edit_webhook_message(self, webhook_id: str,
                             webhook_token: str, message_id: str,
                             content: str) -> dict:
        return self.transport.request(
            f"PATCH /webhooks/{webhook_id}/messages/{message_id}", {
                "content": require_text(content, "content",
                                        max_len=2000),
                "webhook_token": webhook_token})

    def delete_webhook_message(self, webhook_id: str,
                               webhook_token: str,
                               message_id: str) -> dict:
        return self.transport.request(
            f"DELETE /webhooks/{webhook_id}/messages/{message_id}",
            {"webhook_token": webhook_token})

    # automod lifecycle
    def get_automod_rule(self, guild_id: str, rule_id: str) -> dict:
        return self.transport.request(
            f"GET /guilds/{guild_id}/auto-moderation/rules/{rule_id}",
            {})

    def modify_automod_rule(self, guild_id: str, rule_id: str, *,
                            name: str = "",
                            enabled: Optional[bool] = None,
                            keywords: Optional[list[str]] = None
                            ) -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=100)
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if keywords is not None:
            if not 1 <= len(keywords) <= 1000:
                raise GapError(
                    "automod keyword trigger needs 1-1000 keywords")
            payload["trigger_metadata"] = {
                "keyword_filter": list(keywords)}
        if not payload:
            raise GapError("modify_automod_rule needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/auto-moderation/rules/"
            f"{rule_id}", payload)

    # audit log paging/filter
    def fetch_audit_log_page(self, guild_id: str, *,
                             before: str = "", after: str = "",
                             user_id: str = "",
                             action_type: Optional[int] = None,
                             limit: int = 50) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise GapError("audit_log limit must be in [1, 100]")
        payload: dict[str, Any] = {"limit": limit,
                                   "audit_log": True}
        if before:
            payload["before"] = before
        if after:
            payload["after"] = after
        if user_id:
            payload["user_id"] = user_id
        if action_type is not None:
            payload["action_type"] = int(action_type)
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/audit-logs", payload)
        entries = resp.get("audit_log_entries") \
            or resp.get("result") or []
        entries = entries if isinstance(entries, list) else []
        return {"entries": entries,
                "summary": self.summarize_audit_log(entries),
                "next_before": (str(entries[-1].get("id"))
                                if entries and isinstance(
                                    entries[-1], dict)
                                and entries[-1].get("id")
                                else None)}

    # roles lifecycle
    def list_roles(self, guild_id: str) -> list[dict[str, Any]]:
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/roles", {})
        roles = resp.get("roles") or resp.get("result") or []
        return roles if isinstance(roles, list) else []

    def modify_role(self, guild_id: str, role_id: str, *,
                    name: str = "",
                    permissions: Optional[list[str]] = None,
                    color: Optional[int] = None,
                    mentionable: Optional[bool] = None) -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=100)
        if permissions is not None:
            payload["permissions"] = str(permission_bits(permissions))
        if color is not None:
            payload["color"] = int(color)
        if mentionable is not None:
            payload["mentionable"] = bool(mentionable)
        if not payload:
            raise GapError("modify_role needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/roles/{role_id}", payload)

    def delete_role(self, guild_id: str, role_id: str) -> dict:
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/roles/{role_id}", {})

    def delete_permission_overwrite(self, channel_id: str,
                                    target_id: str) -> dict:
        return self.transport.request(
            f"DELETE /channels/{channel_id}/permissions/{target_id}",
            {})

    def member_roles(self, guild_id: str, user_id: str
                     ) -> list[str]:
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/members/{user_id}", {})
        roles = resp.get("roles") or []
        return [str(r) for r in roles] if isinstance(roles, list) \
            else []

    # scheduled events lifecycle + RSVP intake
    def get_scheduled_event(self, guild_id: str, event_id: str
                            ) -> dict:
        return self.transport.request(
            f"GET /guilds/{guild_id}/scheduled-events/{event_id}", {})

    def modify_scheduled_event(self, guild_id: str, event_id: str,
                               *, name: str = "",
                               starts_at: str = "",
                               ends_at: str = "",
                               status: Optional[int] = None) -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=100)
        if starts_at:
            payload["scheduled_start_time"] = starts_at
        if ends_at:
            payload["scheduled_end_time"] = ends_at
        if status is not None:
            if status not in (1, 2, 3, 4):
                raise GapError(
                    "scheduled event status 1=scheduled 2=active "
                    "3=completed 4=canceled")
            payload["status"] = int(status)
        if not payload:
            raise GapError("modify_scheduled_event needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/scheduled-events/{event_id}",
            payload)

    def delete_scheduled_event(self, guild_id: str, event_id: str
                               ) -> dict:
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/scheduled-events/{event_id}",
            {})

    def list_event_users(self, guild_id: str, event_id: str, *,
                         limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise GapError("event users limit must be in [1, 100]")
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/scheduled-events/{event_id}"
            f"/users", {"limit": limit})
        users = resp.get("users") or resp.get("result") or []
        return users if isinstance(users, list) else []

    @staticmethod
    def parse_event_rsvp(payload: dict[str, Any]) -> dict[str, Any]:
        """GuildScheduledEventUserAdd/Remove intake."""
        return {"event_id": str(
                    payload.get("guild_scheduled_event_id") or ""),
                "user_id": str(payload.get("user_id") or ""),
                "guild_id": str(payload.get("guild_id") or "")}

    # forum / media lifecycle
    def modify_forum_channel(self, channel_id: str, *,
                             name: str = "", topic: str = "",
                             tags: Optional[tuple[str, ...]] = None,
                             default_sort_order: Optional[int] = None
                             ) -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=100)
        if topic:
            payload["topic"] = topic[:1024]
        if tags is not None:
            if len(tags) > 20:
                raise GapError("forum_channel caps at 20 tags")
            payload["available_tags"] = [
                {"name": require_text(t, "tag", max_len=20)}
                for t in tags]
        if default_sort_order is not None:
            if default_sort_order not in (0, 1):
                raise GapError("default_sort_order 0=activity "
                               "1=creation")
            payload["default_sort_order"] = int(default_sort_order)
        if not payload:
            raise GapError("modify_forum_channel needs a change")
        return self.transport.request(
            f"PATCH /channels/{channel_id}", payload)

    def list_archived_posts(self, channel_id: str, *,
                            limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise GapError("archived posts limit must be in [1, 100]")
        resp = self.transport.request(
            f"GET /channels/{channel_id}/threads/archived/public",
            {"limit": limit})
        threads = resp.get("threads") or resp.get("result") or []
        return threads if isinstance(threads, list) else []

    def modify_post(self, thread_id: str, *, archived: bool = False,
                    locked: bool = False,
                    applied_tag_ids: Optional[tuple[str, ...]] = None
                    ) -> dict:
        payload: dict[str, Any] = {"archived": bool(archived),
                                   "locked": bool(locked)}
        if applied_tag_ids is not None:
            if len(applied_tag_ids) > 5:
                raise GapError("forum post caps at 5 applied tags")
            payload["applied_tags"] = list(applied_tag_ids)
        return self.transport.request(
            f"PATCH /channels/{thread_id}", payload)

    def create_media_post(self, channel_id: str, title: str,
                          content: str, *,
                          applied_tag_ids: tuple[str, ...] = ()
                          ) -> dict[str, Any]:
        """Media-channel post = thread with a media message."""
        return self.create_forum_post(
            channel_id, title, content,
            applied_tag_ids=applied_tag_ids)

    def modify_media_channel(self, channel_id: str, *,
                             name: str = "", topic: str = ""
                             ) -> dict:
        return self.modify_forum_channel(
            channel_id, name=name, topic=topic)

    # invites / slowmode / channel admin completion
    def get_invite(self, code: str) -> dict:
        return self.transport.request(
            f"GET /invites/{require_text(code, 'code', max_len=64)}",
            {})

    def list_channel_invites(self, channel_id: str
                             ) -> list[dict[str, Any]]:
        resp = self.transport.request(
            f"GET /channels/{channel_id}/invites", {})
        invites = resp.get("invites") or resp.get("result") or []
        return invites if isinstance(invites, list) else []

    def modify_channel(self, channel_id: str, *, name: str = "",
                       topic: str = "",
                       nsfw: Optional[bool] = None,
                       slowmode_s: Optional[int] = None) -> dict:
        payload: dict[str, Any] = {}
        if name:
            payload["name"] = require_text(name, "name", max_len=100)
        if topic:
            payload["topic"] = topic[:1024]
        if nsfw is not None:
            payload["nsfw"] = bool(nsfw)
        if slowmode_s is not None:
            if not 0 <= slowmode_s <= MAX_SLOWMODE_S:
                raise GapError(
                    f"slowmode must be in [0, {MAX_SLOWMODE_S}]s")
            payload["rate_limit_per_user"] = int(slowmode_s)
        if not payload:
            raise GapError("modify_channel needs a change")
        return self.transport.request(
            f"PATCH /channels/{channel_id}", payload)


def entity_select_menu(custom_id: str, kind: str, *,
                       placeholder: str = "",
                       min_values: int = 1,
                       max_values: int = 1) -> dict[str, Any]:
    """User/role/channel/mentionable select (component types
    5/6/7/8) — the component kinds the string select cannot
    express."""
    types = {"user": 5, "role": 6, "mentionable": 7, "channel": 8}
    if kind not in types:
        raise GapError(f"entity select kind must be one of "
                       f"{sorted(types)}")
    if not 0 <= min_values <= max_values <= 25:
        raise GapError("select min/max values out of range")
    return {"type": types[kind], "custom_id": _custom_id(custom_id),
            "placeholder": placeholder[:150],
            "min_values": min_values, "max_values": max_values}
