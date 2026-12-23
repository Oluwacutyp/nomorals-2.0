"""Route capability notes + Telegram parity mapping (wave 25).

Honest cells, same law as the WA route layer: ``supported`` /
``partial`` / ``unsupported`` / ``unverified``, each with evidence.
Nothing here has been proven against live WhatsApp from this repo;
``unverified`` is never silently promoted.

Integration rule (Stephanie's snippet, integrated properly): the
third-party approach patched ``node_modules`` on disk and restarted
the process to pick it up.  That is rejected here.  The supported
path is a *vendored, pinned* Baileys fork/proto extension in the
bridge image (proto regenerated at build time, version pinned,
diff reviewed), or a route whose proto already carries the types.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteCapability:
    route: str
    support: str           # supported | partial | unsupported | unverified
    evidence: str
    plan: str


ROUTE_CAPABILITIES: tuple[RouteCapability, ...] = (
    RouteCapability(
        "baileys_upstream", "unsupported",
        "Upstream Baileys' vendored WAProto has no chatThemeSetting / "
        "CHAT_THEME_SETTING (that absence is why forks exist).",
        "Do not patch node_modules at runtime. Either pin a fork "
        "(below) or relay hand-encoded wire bytes (wire.py) through "
        "a raw-relay seam if the bridge exposes one."),
    RouteCapability(
        "baileys_vendored_fork", "unverified",
        "Public forks (e.g. toxic-baileys and derivatives) implement "
        "setChatTheme/setChatThemeColor/setChatWallpaper/"
        "clearChatTheme over CHAT_THEME_SETTING type 34, with the "
        "chat-wallpaper-image media type and a chat_theme/media "
        "stanza envelope; in groups WhatsApp silently discards "
        "the theme unless the sender can edit group info (bot "
        "admin or edit-info=all-members); 1:1 unaffected "
        "(preflight.py).",
        "Vendor the fork (or just its WAProto delta) at a pinned "
        "commit in the bridge build; regenerate proto at build time; "
        "feed it wire.setting_to_spec(); prove live on a test group "
        "before claiming supported. No on-disk patching, no "
        "process.exit restart hack."),
    RouteCapability(
        "whatsmeow", "unverified",
        "The waproto Rust crate (generated from current WA proto) "
        "carries ChatThemeSetting + all five wallpaper arms, so the "
        "schema exists upstream of whatsmeow; whether the pinned "
        "whatsmeow Go proto in our bridge has caught up is unchecked.",
        "Check the pinned whatsmeow proto for ChatThemeSetting; if "
        "present, send via its ProtocolMessage; if absent, bump the "
        "pin or relay wire.py bytes. Verify live before supported."),
    RouteCapability(
        "whatsapp_cloud_api", "unsupported",
        "The official Cloud API exposes template/text/media message "
        "types only; there is no chat-theme/wallpaper message type.",
        "No route. Reply honestly that themes need a linked-device "
        "route; never fake success."),
    RouteCapability(
        "official_client", "supported",
        "WhatsApp's own apps set shared chat themes/wallpapers "
        "(group admins; DM parties). Capability reference only -- "
        "not a programmable route for Devon.",
        "Use as the behaviour reference for authority + rendering."),
)


def route_capability(route: str) -> RouteCapability | None:
    for cap in ROUTE_CAPABILITIES:
        if cap.route == route:
            return cap
    return None


# Telegram parity: same user intent, platform-shaped mechanism.
# Statuses are for a bot/userbot route as known from memory of the
# Bot API / MTProto surface -- UNVERIFIED in this repo, hence the
# notes rather than bare claims.
@dataclass(frozen=True)
class ParityRow:
    intent: str
    whatsapp: str
    telegram: str
    telegram_support: str   # supported | partial | unsupported | unverified
    note: str


TG_PARITY: tuple[ParityRow, ...] = (
    ParityRow(
        "preset colour scheme (.theme emerald)",
        "colorSchemeId in CHAT_THEME_SETTING",
        "chat theme / accent colour (MTProto theme + peer colour)",
        "partial",
        "TG themes are richer (full theme files, accent colours) but "
        "per-account/per-chat semantics differ; a preset maps to an "
        "accent/theme choice, not an identical shared scheme."),
    ParityRow(
        "bubble colour (.bubblecolor)",
        "colorSchemeId (scheme colours the bubbles)",
        "peer colour / message bubble accent in theme",
        "partial",
        "Closest TG analogue is the chat accent colour; exact bubble "
        "recolour needs a custom theme."),
    ParityRow(
        "solid background + doodle (.theme #hex doodle)",
        "solidColor ARGB light/dark + isDoodleEnabled",
        "wallpaper with background colour + pattern intensity",
        "partial",
        "TG wallpapers carry bg colours and a pattern (doodle "
        "analogue) with intensity ~ dim; light/dark pairs map to "
        "theme variants."),
    ParityRow(
        "custom image wallpaper (.wallpaper)",
        "customImage descriptor (encrypted upload, dimLevel)",
        "setChatWallpaper with uploaded wallpaper document",
        "unverified",
        "MTProto messages.setChatWallpaper exists from memory; bot "
        "route support and group-admin semantics need live proof."),
    ParityRow(
        "stock / animated wallpaper",
        "stockImage / animatedWallpaper id + dimLevel",
        "built-in wallpaper catalogue / animated pattern wallpapers",
        "partial",
        "Catalogues do not correspond 1:1; map by intent, ship TG-"
        "native ids."),
    ParityRow(
        "clear / undo (.theme clear|undo)",
        "clearTheme; undo re-sends previous setting",
        "remove wallpaper / restore previous theme",
        "partial",
        "Undo is our department's history layer on both platforms; "
        "TG clear semantics per chat need verification."),
    ParityRow(
        "check (.themecheck)",
        "our per-chat state + route capability (no WA query verb)",
        "our per-chat state + route capability",
        "supported",
        "Department-local on both platforms; never claims to read "
        "the platform's live theme."),
)
