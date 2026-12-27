"""Shared chat themes department (wave 25).

WhatsApp ``CHAT_THEME_SETTING`` (ProtocolMessage type 34) done as a
proper department instead of the third-party snippet's approach
(patch node_modules on disk + restart): hand-encoded pure-Python
protobuf wire codec with provenance-labelled field numbers, ARGB
light/dark pairs, preset catalog, custom-wallpaper media preparation
(HKDF info ``Chat Wallpaper``), per-chat multi-tenant state+history
with undo, per-chat actor authority (group/channel admins, either DM
party), a sender-rights preflight (WhatsApp silently discards a
group theme whose sender cannot edit group info -- bot admin or
edit-info=all-members; 1:1 unaffected), declared-intent commands
(.theme/.bubblecolor/.wallpaper/.themecheck), honest
sent-unverified[/discarded-risk] verification states, route
capabilities and a Telegram parity map.

Fake transport only in this wave -- no traffic, no credentials.
Integrator wiring (registry/census/command surface, real route) is
deliberately not done here; see git history.
"""
from __future__ import annotations

from .commands import DECLARED_ACTIONS, CommandResult, Intent, parse_command
from .media import (
                    HKDF_INFO_CHAT_WALLPAPER,
                    MEDIA_TYPE_CHAT_WALLPAPER,
                    MMS_TYPE_IMAGE,
                    FakeUploadTransport,
                    WallpaperKeys,
                    derive_wallpaper_keys,
                    hkdf_sha256,
                    prepare_custom_image,
)
from .models import (
                    PRESETS,
                    Actor,
                    Argb,
                    ChatKind,
                    ChatRef,
                    CustomImage,
                    LightDarkPair,
                    NotFoundError,
                    PermissionDeniedError,
                    Preset,
                    Role,
                    ThemeError,
                    ThemeSetting,
                    TransportError,
                    UnsupportedRouteError,
                    ValidationError,
                    WallpaperKind,
                    authorize,
                    find_preset,
                    preset_names,
                    validate_dim,
                    validate_doodle,
)
from .preflight import (
                    SENT_UNVERIFIED,
                    SENT_UNVERIFIED_DISCARDED_RISK,
                    ChecklistItem,
                    CheckStatus,
                    DiscardPredictedError,
                    EditInfoSetting,
                    PreflightReport,
                    SenderContext,
                    preflight,
)
from .query import THEMES_QUERY_ACTIONS, format_themes_query, themes_is_write, themes_query
from .routes import ROUTE_CAPABILITIES, TG_PARITY, route_capability
from .service import ApplyResult, FakeThemeTransport, ThemeDepartment
from .store import AttemptEntry, HistoryEntry, ThemeStore
from .wire import (
                    FIELD_PROVENANCE,
                    PROTOCOL_TYPE_CHAT_THEME_SETTING,
                    WireError,
                    decode_chat_theme_setting,
                    decode_message,
                    decode_protocol_message,
                    encode_chat_theme_setting,
                    encode_message,
                    encode_protocol_message,
                    parse_fields,
                    setting_to_spec,
)

__all__ = [
    "DECLARED_ACTIONS", "FIELD_PROVENANCE", "HKDF_INFO_CHAT_WALLPAPER",
    "MEDIA_TYPE_CHAT_WALLPAPER", "MMS_TYPE_IMAGE", "PRESETS",
    "PROTOCOL_TYPE_CHAT_THEME_SETTING", "ROUTE_CAPABILITIES",
    "SENT_UNVERIFIED", "SENT_UNVERIFIED_DISCARDED_RISK", "TG_PARITY",
    "THEMES_QUERY_ACTIONS", "format_themes_query", "themes_is_write",
    "themes_query",
    "Actor", "ApplyResult", "Argb", "AttemptEntry", "ChatKind",
    "ChatRef", "ChecklistItem", "CheckStatus", "CommandResult",
    "CustomImage", "DiscardPredictedError", "EditInfoSetting",
    "FakeThemeTransport", "FakeUploadTransport",
    "HistoryEntry", "Intent", "LightDarkPair", "NotFoundError",
    "PermissionDeniedError", "PreflightReport", "Preset", "Role",
    "SenderContext", "ThemeDepartment",
    "ThemeError", "ThemeSetting", "ThemeStore", "TransportError",
    "UnsupportedRouteError", "ValidationError", "WallpaperKeys",
    "WallpaperKind", "WireError", "authorize",
    "decode_chat_theme_setting", "decode_message",
    "decode_protocol_message", "derive_wallpaper_keys",
    "encode_chat_theme_setting", "encode_message",
    "encode_protocol_message", "find_preset", "hkdf_sha256",
    "parse_command", "parse_fields", "preflight",
    "prepare_custom_image",
    "preset_names", "route_capability", "setting_to_spec",
    "validate_dim", "validate_doodle",
]
