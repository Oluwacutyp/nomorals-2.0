"""Discord gap department, wave 32: the remaining feasible rows.

Super reactions, soundboard, embedded activities, onboarding /
welcome screen, server discovery, boosts/Nitro perk gating, avatar
decoration / profile-effect recognition, and clips/remix — the
bot-account route beside the user client, REST-shaped over the
shared fake-able transport.

Guard laws, named in the code:

* Soundboard *send* requires an explicit voice-connected state:
  the voice gateway leg is still owed, so without it the call
  refuses instead of pretending audio played.  Listing/creating
  sounds is plain REST and rides the bot route.
* Avatar decorations / profile effects and clips are read-only
  recognition; purchases are owner-surface only and refuse.
* Boost perks are a capability table for gating (emoji slots,
  audio quality, ...), read from the guild's real
  ``premium_tier`` / ``premium_subscription_count`` fields — Devon
  never grants Nitro/boosts.

Nothing is live-proofed and no bot account is provisioned here;
catalog rows stay ``partial``.
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import quote

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = ["DiscordExtendedGapService", "BOOST_PERKS",
           "parse_boost_state", "parse_super_reaction",
           "parse_profile_decorations", "parse_clip", "FakeTransport"]

_SNOWFLAKE = re.compile(r"^\d{5,25}$")

#: Guild boost tier -> capability table (Discord's published perks,
#: used for gating only; values are ceilings, not entitlements Devon
#: can grant).
BOOST_PERKS: dict[int, dict[str, Any]] = {
    0: {"emoji_slots": 50, "sticker_slots": 5, "audio_bitrate_kbps": 96,
        "upload_mb": 25, "animated_icon": False, "banner": False,
        "vanity_url": False},
    1: {"emoji_slots": 100, "sticker_slots": 15,
        "audio_bitrate_kbps": 128, "upload_mb": 25,
        "animated_icon": True, "banner": False, "vanity_url": False},
    2: {"emoji_slots": 150, "sticker_slots": 30,
        "audio_bitrate_kbps": 256, "upload_mb": 50,
        "animated_icon": True, "banner": True, "vanity_url": False},
    3: {"emoji_slots": 250, "sticker_slots": 60,
        "audio_bitrate_kbps": 384, "upload_mb": 100,
        "animated_icon": True, "banner": True, "vanity_url": True},
}


def _snowflake(value: Any, name: str) -> str:
    text = require_id(value, name)
    if not _SNOWFLAKE.match(text):
        raise GapError(f"{name} must be a Discord snowflake id")
    return text


def parse_boost_state(guild: dict[str, Any]) -> dict[str, Any]:
    """Boost tier/perks from a guild object (boosts_nitro row)."""
    if not isinstance(guild, dict):
        raise GapError("guild must be an object")
    tier = guild.get("premium_tier", 0)
    if isinstance(tier, bool) or not isinstance(tier, int) \
            or tier not in BOOST_PERKS:
        raise GapError(f"premium_tier must be 0..3, got {tier!r}")
    return {"guild_id": str(guild.get("id") or ""),
            "premium_tier": tier,
            "premium_subscription_count":
                int(guild.get("premium_subscription_count") or 0),
            "perks": dict(BOOST_PERKS[tier]),
            "features": list(guild.get("features") or [])}


def parse_super_reaction(event: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Recognize a burst (super) reaction gateway event.

    ``MESSAGE_REACTION_ADD`` carries ``burst`` + ``burst_colors``
    for super reactions.  A normal reaction returns None — Devon
    never upgrades a plain reaction into a super one.
    """
    if not isinstance(event, dict):
        return None
    data = event.get("d") if isinstance(event.get("d"), dict) else event
    if not data.get("burst"):
        return None
    emoji = data.get("emoji") or {}
    return {"channel_id": str(data.get("channel_id") or ""),
            "message_id": str(data.get("message_id") or ""),
            "user_id": str(data.get("user_id") or ""),
            "emoji": emoji.get("name") if isinstance(emoji, dict)
            else str(emoji),
            "burst_colors": list(data.get("burst_colors") or []),
            "super_reaction": True}


def parse_profile_decorations(user: dict[str, Any]) -> dict[str, Any]:
    """Read-only avatar-decoration / profile-effect recognition."""
    if not isinstance(user, dict):
        raise GapError("user must be an object")
    deco = user.get("avatar_decoration_data") or {}
    if not isinstance(deco, dict):
        deco = {}
    collectibles = user.get("collectibles") or {}
    if not isinstance(collectibles, dict):
        collectibles = {}
    asset = str(deco.get("asset") or "")
    return {
        "user_id": str(user.get("id") or ""),
        "avatar_decoration": {
            "asset": asset, "sku_id": str(deco.get("sku_id") or ""),
            "cdn_url": (f"https://cdn.discordapp.com/"
                        f"avatar-decoration-presets/{asset}.png"
                        if asset else "")},
        "collectibles": sorted(collectibles),
        "has_decoration": bool(asset),
        "purchase_surface": "owner-only; Devon never buys decorations"}


def parse_clip(message: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Recognize clip/remix media on a message, if present."""
    if not isinstance(message, dict):
        return None
    clip = message.get("clip") or {}
    attachments = message.get("attachments") or []
    clip_attachments = [
        a for a in attachments if isinstance(a, dict) and (
            a.get("is_clip") or "clip" in str(a.get("filename") or "")
            .lower())]
    if not clip and not clip_attachments:
        return None
    return {"message_id": str(message.get("id") or ""),
            "clip": clip if isinstance(clip, dict) else {},
            "attachments": [{"id": str(a.get("id") or ""),
                             "filename": str(a.get("filename") or ""),
                             "url": str(a.get("url") or "")}
                            for a in clip_attachments],
            "native_clip": True}


class DiscordExtendedGapService:
    """Wave-32 Discord rows over the bot-route transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 application_id: str = "",
                 bot_token_ref: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.application_id = application_id
        # Reference only (secret-store name); never a token value.
        self.bot_token_ref = bot_token_ref
        self.super_reactions: list[dict[str, Any]] = []

    def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.transport.request(method, payload)

    # -------------------------------------------------- super reactions
    def record_super_reaction(self, event: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
        parsed = parse_super_reaction(event)
        if parsed is None:
            return None
        self.super_reactions.append(parsed)
        return parsed

    def send_super_reaction(self, channel_id: Any, message_id: Any,
                            emoji: str) -> dict[str, Any]:
        """Burst reaction send (``type=1``); live shape proof owed."""
        channel = _snowflake(channel_id, "channel_id")
        message = _snowflake(message_id, "message_id")
        emoji = require_text(emoji, "emoji", max_len=64)
        resp = self._call(
            f"PUT /channels/{channel}/messages/{message}/reactions/"
            f"{quote(emoji, safe='')}/@me?type=1", {"type": 1})
        return {"ok": True, "message_id": response_id(resp) or message,
                "super_reaction": True,
                "label": "burst send shape; gateway proof owed"}

    # ------------------------------------------------------- soundboard
    def list_soundboard_sounds(self, guild_id: Any
                               ) -> list[dict[str, Any]]:
        guild = _snowflake(guild_id, "guild_id")
        resp = self._call(f"GET /guilds/{guild}/soundboard-sounds", {})
        items = resp.get("items") or resp.get("result") or []
        return items if isinstance(items, list) else []

    def default_soundboard_sounds(self) -> list[dict[str, Any]]:
        resp = self._call("GET /soundboard-default-sounds", {})
        items = resp.get("result") or resp.get("items") or []
        return items if isinstance(items, list) else []

    def create_soundboard_sound(self, guild_id: Any, name: str, *,
                                sound_ref: str, volume: float = 1.0,
                                emoji_name: str = "") -> dict[str, Any]:
        """Create from a media *reference*; the adapter leg
        materializes the base64 ``sound`` field at send time, so no
        audio bytes ride this seam."""
        guild = _snowflake(guild_id, "guild_id")
        if not 0.0 <= volume <= 1.0:
            raise GapError("soundboard volume must be in [0, 1]")
        body: dict[str, Any] = {
            "name": require_text(name, "sound name", max_len=32),
            "sound_ref": require_text(sound_ref, "sound_ref",
                                      max_len=512),
            "volume": volume}
        if emoji_name:
            body["emoji_name"] = emoji_name
        resp = self._call(f"POST /guilds/{guild}/soundboard-sounds",
                          body)
        return {"ok": True, "sound_id": response_id(resp),
                "name": body["name"]}

    def send_soundboard_sound(self, channel_id: Any, sound_id: Any, *,
                              source_guild_id: Any = None,
                              voice_connected: bool = False
                              ) -> dict[str, Any]:
        if not voice_connected:
            raise GapError(
                "soundboard send needs the voice gateway leg "
                "(voice_connected state); refusing to pretend audio "
                "played — list/create ride REST, playback is owed")
        channel = _snowflake(channel_id, "channel_id")
        body: dict[str, Any] = {
            "sound_id": _snowflake(sound_id, "sound_id")}
        if source_guild_id is not None:
            body["source_guild_id"] = _snowflake(source_guild_id,
                                                 "source_guild_id")
        resp = self._call(
            f"POST /channels/{channel}/send-soundboard-sound", body)
        return {"ok": True, "message_id": response_id(resp),
                "sound_id": body["sound_id"]}

    # ------------------------------------------------------- activities
    def launch_activity(self, channel_id: Any, application_id: Any, *,
                        max_age_s: int = 3600, max_uses: int = 0
                        ) -> dict[str, Any]:
        """Embedded-activity invite (target_type=2)."""
        channel = _snowflake(channel_id, "channel_id")
        app = _snowflake(application_id, "application_id")
        if not 0 <= max_age_s <= 604800:
            raise GapError("max_age_s must be in [0, 604800]")
        if not 0 <= max_uses <= 100:
            raise GapError("max_uses must be in [0, 100]")
        resp = self._call(f"POST /channels/{channel}/invites", {
            "target_type": 2, "target_application_id": app,
            "max_age": max_age_s, "max_uses": max_uses})
        code = str(resp.get("code") or
                   (resp.get("result") or {}).get("code") or "")
        return {"ok": True, "code": code,
                "invite_url": f"https://discord.gg/{code}" if code
                else "",
                "application_id": app}

    # ------------------------------------------- onboarding / welcome
    def get_onboarding(self, guild_id: Any) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        return self._call(f"GET /guilds/{guild}/onboarding", {})

    def modify_onboarding(self, guild_id: Any, *,
                          prompts: list[dict[str, Any]],
                          default_channel_ids: list[Any],
                          enabled: bool = True,
                          mode: int = 0) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        if mode not in (0, 1):
            raise GapError("onboarding mode must be 0 (default) or "
                           "1 (advanced)")
        if enabled and len(default_channel_ids) < 7:
            raise GapError("enabled onboarding needs >=7 default "
                           "channels (platform rule)")
        checked_prompts = []
        for prompt in prompts:
            options = prompt.get("options") or []
            if not options:
                raise GapError("onboarding prompt needs options")
            checked_prompts.append({
                "title": require_text(prompt.get("title"),
                                      "prompt title", max_len=100),
                "single_select": bool(prompt.get("single_select")),
                "required": bool(prompt.get("required")),
                "in_onboarding": bool(prompt.get("in_onboarding",
                                                 True)),
                "options": [{
                    "title": require_text(o.get("title"),
                                          "option title", max_len=50),
                    "description": str(o.get("description") or "")[:100],
                    "role_ids": [_snowflake(r, "role_id")
                                 for r in o.get("role_ids") or []],
                    "channel_ids": [_snowflake(c, "channel_id")
                                    for c in o.get("channel_ids")
                                    or []]}
                    for o in options]})
        resp = self._call(f"PUT /guilds/{guild}/onboarding", {
            "prompts": checked_prompts,
            "default_channel_ids": [
                _snowflake(c, "channel_id")
                for c in default_channel_ids],
            "enabled": enabled, "mode": mode})
        return {"ok": True, "guild_id": guild, "enabled": enabled,
                "prompts": len(checked_prompts),
                "message_id": response_id(resp)}

    def get_welcome_screen(self, guild_id: Any) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        return self._call(f"GET /guilds/{guild}/welcome-screen", {})

    def modify_welcome_screen(self, guild_id: Any, *,
                              description: str,
                              welcome_channels: list[dict[str, Any]],
                              enabled: bool = True) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        if len(welcome_channels) > 5:
            raise GapError("welcome screen caps at 5 channels")
        channels = [{
            "channel_id": _snowflake(c.get("channel_id"), "channel_id"),
            "description": require_text(c.get("description"),
                                        "channel description",
                                        max_len=50),
            **({"emoji_name": c["emoji_name"]}
               if c.get("emoji_name") else {})}
            for c in welcome_channels]
        resp = self._call(f"PATCH /guilds/{guild}/welcome-screen", {
            "description": require_text(description, "description",
                                        max_len=140),
            "welcome_channels": channels, "enabled": enabled})
        return {"ok": True, "guild_id": guild, "enabled": enabled,
                "channels": len(channels),
                "message_id": response_id(resp)}

    # -------------------------------------------------------- discovery
    def get_discovery_metadata(self, guild_id: Any) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        return self._call(f"GET /guilds/{guild}/discovery-metadata", {})

    def modify_discovery_metadata(self, guild_id: Any, *,
                                  primary_category_id: Any,
                                  keywords: list[str],
                                  emoji_discoverability_enabled: bool
                                  = True) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        if len(keywords) > 10:
            raise GapError("discovery keywords cap at 10")
        checked = [require_text(k, "keyword", max_len=30)
                   for k in keywords]
        resp = self._call(f"PATCH /guilds/{guild}/discovery-metadata", {
            "primary_category_id": _snowflake(primary_category_id,
                                              "primary_category_id"),
            "keywords": checked,
            "emoji_discoverability_enabled":
                emoji_discoverability_enabled})
        return {"ok": True, "guild_id": guild, "keywords": checked,
                "message_id": response_id(resp)}

    @staticmethod
    def discovery_health(guild: dict[str, Any]) -> dict[str, Any]:
        """Listing-health checklist from a guild snapshot (pure)."""
        if not isinstance(guild, dict):
            raise GapError("guild must be an object")
        features = set(guild.get("features") or [])
        checks = {
            "discoverable_feature": "DISCOVERABLE" in features,
            "community_enabled": "COMMUNITY" in features,
            "has_description": bool(str(guild.get("description")
                                        or "").strip()),
            "has_icon": bool(guild.get("icon")),
            "member_count_known": guild.get(
                "approximate_member_count") is not None,
        }
        return {"guild_id": str(guild.get("id") or ""),
                "checks": checks,
                "healthy": all(checks.values()),
                "failing": [k for k, v in checks.items() if not v]}

    # --------------------------------------------------- boosts / Nitro
    def boost_state(self, guild_id: Any) -> dict[str, Any]:
        guild = _snowflake(guild_id, "guild_id")
        resp = self._call(f"GET /guilds/{guild}", {})
        payload = resp.get("result") if isinstance(
            resp.get("result"), dict) else resp
        return parse_boost_state({**payload, "id": guild})

    @staticmethod
    def can_use_perk(guild: dict[str, Any], perk: str) -> bool:
        perks = parse_boost_state(guild)["perks"]
        if perk not in perks:
            raise GapError(f"unknown perk {perk!r} "
                           f"(have: {', '.join(sorted(perks))})")
        return bool(perks[perk])

    # ------------------------------------- decorations / clips (read)
    def profile_decorations(self, user: dict[str, Any]) -> dict[str, Any]:
        return parse_profile_decorations(user)

    def purchase_decoration(self, *args: Any, **kwargs: Any) -> None:
        raise GapError("avatar decorations/profile effects are "
                       "owner-surface purchases; Devon recognizes, "
                       "never buys")

    def clip_plan(self, media_path: str, output_path: str, *,
                  start_s: float, duration_s: float) -> dict[str, Any]:
        """Devon clip pipeline plan (argv only), labelled equivalent."""
        if start_s < 0 or not 0 < duration_s <= 120:
            raise GapError("clip needs start_s>=0 and duration in "
                           "(0, 120]s")
        for name, path in (("media_path", media_path),
                           ("output_path", output_path)):
            require_text(path, name, max_len=512)
            if path.startswith("-"):
                raise GapError(f"{name} must be a plain file path")
        return {"argv": ["ffmpeg", "-y", "-ss", f"{start_s:g}",
                         "-i", media_path, "-t", f"{duration_s:g}",
                         "-c", "copy", output_path],
                "output_path": output_path, "native_clip": False,
                "label": "Devon clip pipeline; native clips/remix "
                         "recognition is parse_clip"}

    def snapshot(self) -> dict[str, Any]:
        return {"application_id": self.application_id,
                "super_reactions": list(self.super_reactions)}
