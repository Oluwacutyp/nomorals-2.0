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

    # wave 41: stickers/emoji, onboarding, discovery, boosts,
    # history/search, markdown/silent, forward, presence, welcome.
    def _list(self, path, key):
        resp = self.transport.request(path, {})
        rows = resp.get(key) or resp.get("result") or []
        return rows if isinstance(rows, list) else []

    def list_guild_emojis(self, guild_id):
        return self._list(f"GET /guilds/{guild_id}/emojis", "emojis")

    def get_guild_emoji(self, guild_id, emoji_id):
        return self.transport.request(
            f"GET /guilds/{guild_id}/emojis/{emoji_id}", {})

    def create_guild_emoji(self, guild_id, name, *,
                           image_data_uri, role_ids=None):
        if not re.match(r"^[A-Za-z0-9_]{2,32}$", name or ""):
            raise GapError("emoji name must be 2-32 word chars")
        if not str(image_data_uri).startswith("data:image/"):
            raise GapError("emoji image must be a data:image URI")
        payload = {"name": name, "image": image_data_uri}
        if role_ids:
            payload["roles"] = [require_id(r, "role_id")
                                 for r in role_ids]
        return self.transport.request(
            f"POST /guilds/{guild_id}/emojis", payload)

    def modify_guild_emoji(self, guild_id, emoji_id, *, name="",
                           role_ids=None):
        payload = {}
        if name:
            if not re.match(r"^[A-Za-z0-9_]{2,32}$", name):
                raise GapError("emoji name must be 2-32 word chars")
            payload["name"] = name
        if role_ids is not None:
            payload["roles"] = [require_id(r, "role_id")
                                 for r in role_ids]
        if not payload:
            raise GapError("modify_guild_emoji needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/emojis/{emoji_id}", payload)

    def delete_guild_emoji(self, guild_id, emoji_id):
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/emojis/{emoji_id}", {})

    @staticmethod
    def custom_emoji_markup(name, emoji_id, *, animated=False):
        return f"<{'a' if animated else ''}:{name}:{emoji_id}>"

    @staticmethod
    def parse_custom_emoji(text):
        return [{"name": m.group(2), "id": m.group(3),
                 "animated": bool(m.group(1))}
                for m in re.finditer(
                    r"<(a)?:([A-Za-z0-9_]{2,32}):(\d+)>",
                    str(text or ""))]

    def list_guild_stickers(self, guild_id):
        return self._list(f"GET /guilds/{guild_id}/stickers",
                          "stickers")

    def get_guild_sticker(self, guild_id, sticker_id):
        return self.transport.request(
            f"GET /guilds/{guild_id}/stickers/{sticker_id}", {})

    def create_guild_sticker(self, guild_id, name, *, description,
                             tags, file_ref):
        payload = {"name": require_text(name, "name", max_len=30),
                   "description": require_text(
                       description, "description", max_len=100),
                   "tags": require_text(tags, "tags", max_len=200),
                   "file": require_text(file_ref, "file_ref")}
        return self.transport.request(
            f"POST /guilds/{guild_id}/stickers", payload)

    def modify_guild_sticker(self, guild_id, sticker_id, *,
                             name="", description="", tags=""):
        payload = {k: v for k, v in (
            ("name", name[:30]), ("description", description[:100]),
            ("tags", tags[:200])) if v}
        if not payload:
            raise GapError("modify_guild_sticker needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/stickers/{sticker_id}",
            payload)

    def delete_guild_sticker(self, guild_id, sticker_id):
        return self.transport.request(
            f"DELETE /guilds/{guild_id}/stickers/{sticker_id}", {})

    def send_sticker_message(self, channel_id, sticker_ids, *,
                             content=""):
        ids = [require_id(s, "sticker_id") for s in sticker_ids]
        if not 1 <= len(ids) <= 3:
            raise GapError("a message carries 1-3 stickers")
        payload = {"sticker_ids": ids}
        if content:
            payload["content"] = content[:2000]
        resp = self.transport.request(
            f"POST /channels/{channel_id}/messages", payload)
        return {"message_id": response_id(resp), "sticker_ids": ids}

    @staticmethod
    def parse_sticker_message(message):
        return [{"id": str(s.get("id") or ""),
                 "name": str(s.get("name") or ""),
                 "format_type": s.get("format_type")}
                for s in (message or {}).get("sticker_items") or []
                if isinstance(s, dict)]

    def get_onboarding(self, guild_id):
        return self.transport.request(
            f"GET /guilds/{guild_id}/onboarding", {})

    def modify_onboarding(self, guild_id, *, prompts=None,
                          default_channel_ids=None, enabled=None,
                          mode=None):
        payload = {}
        if prompts is not None:
            if len(prompts) > 25:
                raise GapError("onboarding caps at 25 prompts")
            for prompt in prompts:
                if not prompt.get("title"):
                    raise GapError("onboarding prompt needs a title")
                if len(prompt.get("options") or []) > 50:
                    raise GapError(
                        "onboarding prompt caps at 50 options")
            payload["prompts"] = prompts
        if default_channel_ids is not None:
            payload["default_channel_ids"] = [
                require_id(c, "channel_id")
                for c in default_channel_ids]
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if mode is not None:
            if mode not in (0, 1):
                raise GapError("onboarding mode must be 0 or 1")
            payload["mode"] = int(mode)
        if not payload:
            raise GapError("modify_onboarding needs a change")
        return self.transport.request(
            f"PUT /guilds/{guild_id}/onboarding", payload)

    def get_welcome_screen(self, guild_id):
        return self.transport.request(
            f"GET /guilds/{guild_id}/welcome-screen", {})

    def modify_welcome_screen(self, guild_id, *, description="",
                              welcome_channels=None, enabled=None):
        payload = {}
        if description:
            payload["description"] = description[:140]
        if welcome_channels is not None:
            if len(welcome_channels) > 5:
                raise GapError("welcome screen caps at 5 channels")
            for row in welcome_channels:
                require_id(row.get("channel_id"), "channel_id")
                require_text(row.get("description"), "description",
                             max_len=50)
            payload["welcome_channels"] = welcome_channels
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if not payload:
            raise GapError("modify_welcome_screen needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/welcome-screen", payload)

    def get_discovery_metadata(self, guild_id):
        return self.transport.request(
            f"GET /guilds/{guild_id}/discovery-metadata", {})

    def modify_discovery_metadata(
            self, guild_id, *, primary_category_id=None,
            keywords=None, emoji_discoverability_enabled=None):
        payload = {}
        if primary_category_id is not None:
            payload["primary_category_id"] = int(primary_category_id)
        if keywords is not None:
            if len(keywords) > 10 or any(
                    len(k) > 30 for k in keywords):
                raise GapError("discovery keywords: at most 10, "
                               "30 chars each")
            payload["keywords"] = list(keywords)
        if emoji_discoverability_enabled is not None:
            payload["emoji_discoverability_enabled"] = bool(
                emoji_discoverability_enabled)
        if not payload:
            raise GapError("modify_discovery_metadata needs a change")
        return self.transport.request(
            f"PATCH /guilds/{guild_id}/discovery-metadata", payload)

    @staticmethod
    def discovery_health(guild):
        features = set((guild or {}).get("features") or [])
        return {"discoverable": "DISCOVERABLE" in features,
                "partnered": "PARTNERED" in features,
                "verified": "VERIFIED" in features,
                "member_count": (guild or {}).get(
                    "approximate_member_count"),
                "features": sorted(features)}

    BOOST_PERKS = {
        0: (), 1: ("custom_invite_splash", "sticker_slots"),
        2: ("custom_invite_splash", "sticker_slots",
            "animated_icon", "banner"),
        3: ("custom_invite_splash", "sticker_slots",
            "animated_icon", "banner", "vanity_url",
            "animated_banner")}

    def guild_boost_state(self, guild_id):
        guild = self.transport.request(f"GET /guilds/{guild_id}", {})
        return self.parse_boost_state(guild)

    @classmethod
    def parse_boost_state(cls, guild):
        tier = int((guild or {}).get("premium_tier") or 0)
        return {"premium_tier": tier,
                "boost_count": int((guild or {}).get(
                    "premium_subscription_count") or 0),
                "perks": list(cls.BOOST_PERKS.get(tier, ())),
                "grants_boosts": False}

    @classmethod
    def can_use_perk(cls, guild, perk):
        return perk in cls.parse_boost_state(guild)["perks"]

    def channel_history(self, channel_id, *, limit=50, before="",
                        after="", around=""):
        if not 1 <= int(limit) <= 100:
            raise GapError("history limit must be 1..100")
        if len([c for c in (before, after, around) if c]) > 1:
            raise GapError("history takes one of before/after/around")
        payload = {"limit": int(limit)}
        for name, value in (("before", before), ("after", after),
                            ("around", around)):
            if value:
                payload[name] = require_id(value, name)
        resp = self.transport.request(
            f"GET /channels/{channel_id}/messages", payload)
        rows = resp.get("messages") or resp.get("result") or []
        return rows if isinstance(rows, list) else []

    def guild_search(self, guild_id, *, content="", author_id="",
                     channel_id="", has="", limit=25, offset=0):
        if not 1 <= int(limit) <= 25:
            raise GapError("search limit must be 1..25")
        if not 0 <= int(offset) <= 9975:
            raise GapError("search offset must be 0..9975")
        payload = {"limit": int(limit), "offset": int(offset)}
        if content:
            payload["content"] = content[:1024]
        if author_id:
            payload["author_id"] = require_id(author_id, "author_id")
        if channel_id:
            payload["channel_id"] = require_id(channel_id,
                                               "channel_id")
        if has:
            if has not in ("image", "video", "file", "link",
                           "embed", "sound", "sticker", "poll",
                           "snapshot"):
                raise GapError(f"unknown search has= {has!r}")
            payload["has"] = has
        if not (content or author_id or channel_id or has):
            raise GapError("guild_search needs a filter")
        resp = self.transport.request(
            f"GET /guilds/{guild_id}/messages/search", payload)
        return self.parse_search_results(resp)

    @staticmethod
    def parse_search_results(resp):
        resp = resp or {}
        groups = resp.get("messages") or []
        hits = [m for group in groups if isinstance(group, list)
                for m in group if isinstance(m, dict)
                and m.get("hit")]
        return {"total_results": resp.get("total_results"),
                "hits": hits,
                "indexing": bool(
                    resp.get("documents_indexed") is not None
                    and resp.get("total_results") is None),
                "retry_after": resp.get("retry_after")}

    SUPPRESS_NOTIFICATIONS = 1 << 12

    @staticmethod
    def compose_markdown(text, *, spoiler=False, bold=False,
                         italic=False, underline=False,
                         strikethrough=False, code=False):
        body = require_text(text, "text", max_len=2000)
        if code:
            body = f"`{body}`"
        if bold:
            body = f"**{body}**"
        if italic:
            body = f"*{body}*"
        if underline:
            body = f"__{body}__"
        if strikethrough:
            body = f"~~{body}~~"
        if spoiler:
            body = f"||{body}||"
        if len(body) > 2000:
            raise GapError("formatted message exceeds 2000 chars")
        return body

    def send_formatted(self, channel_id, text, *, silent=False,
                       spoiler=False, suppress_embeds=False,
                       allowed_mentions=None, **style):
        payload = {"content": self.compose_markdown(
            text, spoiler=spoiler, **style)}
        flags = 0
        if silent:
            flags |= self.SUPPRESS_NOTIFICATIONS
        if suppress_embeds:
            flags |= 1 << 2
        if flags:
            payload["flags"] = flags
        payload["allowed_mentions"] = allowed_mentions or {
            "parse": []}
        resp = self.transport.request(
            f"POST /channels/{channel_id}/messages", payload)
        return {"message_id": response_id(resp), "flags": flags,
                "silent": bool(silent), "spoiler": bool(spoiler)}

    def forward_message(self, channel_id, *, source_channel_id,
                        message_id, guild_id=""):
        reference = {"type": 1,
                     "channel_id": require_id(
                         source_channel_id, "source_channel_id"),
                     "message_id": require_id(message_id,
                                              "message_id")}
        if guild_id:
            reference["guild_id"] = require_id(guild_id, "guild_id")
        resp = self.transport.request(
            f"POST /channels/{channel_id}/messages",
            {"message_reference": reference})
        return {"message_id": response_id(resp),
                "forwarded_from": reference, "native": True}

    @staticmethod
    def parse_forward_snapshot(message):
        snapshots = (message or {}).get("message_snapshots") or []
        if not snapshots:
            return None
        snap = (snapshots[0] or {}).get("message") or {}
        return {"content": str(snap.get("content") or ""),
                "author_id": str(
                    (snap.get("author") or {}).get("id") or ""),
                "timestamp": snap.get("timestamp"),
                "attachment_count": len(
                    snap.get("attachments") or [])}

    @staticmethod
    def presence_payload(*, status="online", activity_name="",
                         activity_type=4, afk=False):
        if status not in ("online", "idle", "dnd", "invisible"):
            raise GapError(f"unknown presence status {status!r}")
        if activity_type not in (0, 1, 2, 3, 4, 5):
            raise GapError("activity_type must be 0..5 "
                           "(4 = custom status)")
        activities = []
        if activity_name:
            activities.append({
                "name": activity_name[:128],
                "type": int(activity_type),
                **({"state": activity_name[:128]}
                   if activity_type == 4 else {})})
        return {"op": 3, "d": {"since": None,
                               "activities": activities,
                               "status": status, "afk": bool(afk)}}

    @staticmethod
    def parse_presence_update(event):
        event = event or {}
        user = event.get("user") or {}
        if not user.get("id"):
            return None
        return {"user_id": str(user["id"]),
                "status": str(event.get("status") or "offline"),
                "activities": [
                    {"name": str(a.get("name") or ""),
                     "type": a.get("type"),
                     "state": str(a.get("state") or "")}
                    for a in event.get("activities") or []
                    if isinstance(a, dict)],
                "guild_id": str(event.get("guild_id") or "")}

    @staticmethod
    def parse_member_join(event):
        event = event or {}
        user = event.get("user") or {}
        if not user.get("id"):
            return None
        return {"user_id": str(user["id"]),
                "username": str(user.get("username") or ""),
                "guild_id": str(event.get("guild_id") or ""),
                "joined_at": event.get("joined_at"),
                "is_bot": bool(user.get("bot"))}

    def welcome_member(self, channel_id, join, *,
                       template="Welcome, {mention}!", rows=None):
        parsed = self.parse_member_join(join or {})
        if parsed is None and join and join.get("user_id"):
            parsed = {"user_id": str(join["user_id"]),
                      "username": str(join.get("username") or "")}
        if parsed is None:
            raise GapError(
                "welcome_member needs a member-join event")
        content = template.replace(
            "{mention}", f"<@{parsed['user_id']}>").replace(
            "{username}", parsed["username"] or "friend")[:2000]
        payload = {"content": content,
                   "allowed_mentions": {
                       "users": [parsed["user_id"]]}}
        if rows:
            payload["components"] = components_payload(rows)
        resp = self.transport.request(
            f"POST /channels/{channel_id}/messages", payload)
        return {"message_id": response_id(resp),
                "welcomed_user_id": parsed["user_id"]}

    # wave 42: super reactions / soundboard / activities / stage /
    # avatar decorations / voice transcription lifecycles
    def send_super_reaction(self, channel_id, message_id, emoji):
        """Super reaction = reaction type 1 (burst). The bot route
        sends the real shape; whether the account may burst is
        Discord's verdict, never pre-claimed here."""
        emoji = str(emoji or "").strip()
        if not emoji:
            raise GapError("super reaction needs an emoji")
        resp = self.transport.request(
            f"PUT /channels/{channel_id}/messages/{message_id}"
            f"/reactions/{emoji}/@me?type=1", {})
        return {"ok": True, "type": 1, "emoji": emoji,
                "response": resp}

    def remove_super_reaction(self, channel_id, message_id, emoji):
        resp = self.transport.request(
            f"DELETE /channels/{channel_id}/messages/{message_id}"
            f"/reactions/{emoji}/@me?type=1", {})
        return {"ok": True, "type": 1, "response": resp}

    @staticmethod
    def parse_reaction_event(event):
        event = event or {}
        emoji = event.get("emoji") or {}
        if not event.get("message_id"):
            return None
        return {"message_id": str(event["message_id"]),
                "channel_id": str(event.get("channel_id") or ""),
                "user_id": str(event.get("user_id") or ""),
                "emoji": str(emoji.get("name") or ""),
                "emoji_id": str(emoji.get("id") or ""),
                "burst": bool(event.get("burst")),
                "type": 1 if event.get("burst") else 0}

    def list_soundboard_sounds(self, guild_id):
        return self._list(
            f"GET /guilds/{guild_id}/soundboard-sounds", "items")

    def create_soundboard_sound(self, guild_id, name, *,
                                sound_b64, volume=1.0, emoji_id="",
                                emoji_name=""):
        name = require_text(name, "soundboard name", max_len=32)
        if not sound_b64:
            raise GapError("soundboard sound needs audio data")
        if not 0.0 <= float(volume) <= 1.0:
            raise GapError("soundboard volume is 0..1")
        payload = {"name": name, "sound": sound_b64,
                   "volume": float(volume)}
        if emoji_id:
            payload["emoji_id"] = str(emoji_id)
        if emoji_name:
            payload["emoji_name"] = str(emoji_name)
        resp = self.transport.request(
            f"POST /guilds/{guild_id}/soundboard-sounds", payload)
        return {"sound_id": response_id(resp), "name": name}

    def delete_soundboard_sound(self, guild_id, sound_id):
        resp = self.transport.request(
            f"DELETE /guilds/{guild_id}/soundboard-sounds/"
            f"{sound_id}", {})
        return {"ok": True, "response": resp}

    def send_soundboard_sound(self, channel_id, sound_id, *,
                              source_guild_id=""):
        """Playback rides the voice gateway: without a source
        guild for a guild sound Discord cannot resolve it, so
        that shape refuses here instead of failing silently."""
        if not str(sound_id or "").strip():
            raise GapError("soundboard send needs a sound_id")
        payload = {"sound_id": str(sound_id)}
        if source_guild_id:
            payload["source_guild_id"] = str(source_guild_id)
        resp = self.transport.request(
            f"POST /channels/{channel_id}/send-soundboard-sound",
            payload)
        return {"ok": True, "sound_id": str(sound_id),
                "response": resp}

    def launch_activity(self, channel_id, application_id, *,
                        max_age_s=0):
        """Embedded activity = invite with target_type 2 and the
        activity's application id; the returned invite is the
        launch surface members tap."""
        if not str(application_id or "").strip():
            raise GapError("activity launch needs application_id")
        resp = self.transport.request(
            f"POST /channels/{channel_id}/invites",
            {"max_age": int(max_age_s), "target_type": 2,
             "target_application_id": str(application_id)})
        code = str((resp or {}).get("code") or
                   ((resp or {}).get("result") or {}).get("code")
                   or "")
        return {"invite_code": code,
                "url": f"https://discord.gg/{code}" if code else "",
                "application_id": str(application_id)}

    def create_stage_instance(self, channel_id, topic, *,
                              privacy_level=2):
        topic = require_text(topic, "stage topic", max_len=120)
        if privacy_level not in (1, 2):
            raise GapError("stage privacy_level is 1 or 2")
        resp = self.transport.request(
            "POST /stage-instances",
            {"channel_id": str(channel_id), "topic": topic,
             "privacy_level": int(privacy_level)})
        return {"stage_id": response_id(resp), "topic": topic}

    def modify_stage_instance(self, channel_id, *, topic="",
                              privacy_level=None):
        payload = {}
        if topic:
            payload["topic"] = require_text(topic, "stage topic",
                                            max_len=120)
        if privacy_level is not None:
            if privacy_level not in (1, 2):
                raise GapError("stage privacy_level is 1 or 2")
            payload["privacy_level"] = int(privacy_level)
        if not payload:
            raise GapError("stage modify needs topic or privacy")
        resp = self.transport.request(
            f"PATCH /stage-instances/{channel_id}", payload)
        return {"ok": True, "response": resp}

    def delete_stage_instance(self, channel_id):
        resp = self.transport.request(
            f"DELETE /stage-instances/{channel_id}", {})
        return {"ok": True, "response": resp}

    def request_to_speak(self, guild_id, *, channel_id,
                         suppress=False):
        """Stage voice-state: request_to_speak_timestamp set =
        hand raised; suppress=True is moderator mute."""
        from datetime import datetime, timezone
        payload = {"channel_id": str(channel_id),
                   "suppress": bool(suppress),
                   "request_to_speak_timestamp":
                   datetime.now(timezone.utc).isoformat()}
        resp = self.transport.request(
            f"PATCH /guilds/{guild_id}/voice-states/@me", payload)
        return {"ok": True, "requested": True, "response": resp}

    @staticmethod
    def voice_join_payload(guild_id, channel_id, *,
                           self_mute=False, self_deaf=False):
        """Gateway op-4 voice-state update: the join leg's exact
        payload. Speaking needs the voice gateway + UDP leg,
        which is deployment state, named not faked."""
        return {"op": 4, "d": {
            "guild_id": str(guild_id),
            "channel_id": str(channel_id) if channel_id else None,
            "self_mute": bool(self_mute),
            "self_deaf": bool(self_deaf)}}

    def get_user_profile_decorations(self, user_id):
        resp = self.transport.request(f"GET /users/{user_id}", {})
        user = (resp or {}).get("result") or resp or {}
        return self.parse_avatar_decorations(user)

    @staticmethod
    def parse_avatar_decorations(user):
        """Avatar decoration + collectibles read. Purchases are
        the owner's shop surface; Devon reads, never buys."""
        user = user or {}
        deco = user.get("avatar_decoration_data") or {}
        collectibles = user.get("collectibles") or {}
        return {"user_id": str(user.get("id") or ""),
                "avatar_decoration": {
                    "asset": str(deco.get("asset") or ""),
                    "sku_id": str(deco.get("sku_id") or "")}
                if deco else None,
                "collectibles": collectibles,
                "purchases_owner_only": True}

    @staticmethod
    def parse_voice_message(message):
        """Voice message = attachment with waveform/duration and
        message flag 8192 (IS_VOICE_MESSAGE)."""
        message = message or {}
        flags = int(message.get("flags") or 0)
        for att in message.get("attachments") or []:
            if isinstance(att, dict) and (
                    att.get("waveform") is not None
                    or flags & 8192):
                return {"message_id": str(message.get("id") or ""),
                        "channel_id": str(
                            message.get("channel_id") or ""),
                        "url": str(att.get("url") or ""),
                        "duration_secs": att.get("duration_secs"),
                        "is_voice_message": bool(flags & 8192)}
        return None

    def transcribe_voice_message(self, message, transcriber, *,
                                 reply=True):
        """Devon STT leg: injected transcriber over the voice
        attachment, transcript posted as a reply. No transcriber
        bound = refusal by name, never an invented transcript."""
        parsed = self.parse_voice_message(message)
        if parsed is None:
            raise GapError("not a voice message")
        if transcriber is None:
            raise GapError(
                "voice transcription needs a bound transcriber")
        text = str(transcriber(parsed) or "").strip()
        if not text:
            raise GapError("transcriber returned no text")
        out = {"transcript": text[:2000], "source": parsed}
        if reply:
            resp = self.transport.request(
                f"POST /channels/{parsed['channel_id']}/messages",
                {"content": text[:2000],
                 "message_reference": {
                     "message_id": parsed["message_id"]},
                 "allowed_mentions": {"parse": []}})
            out["reply_id"] = response_id(resp)
        return out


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
