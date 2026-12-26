"""Chat-theme models, ARGB colours, presets and validation (wave 25).

WhatsApp *shared* chat themes: one ``CHAT_THEME_SETTING`` protocol
message changes the theme/wallpaper for everyone in the chat (as
opposed to the client-only "for me" appearance setting, which this
department deliberately does not implement or silently substitute).

Multi-tenant by construction: state is keyed by (tenant, chat) and
authority is per-chat (group/channel admins, either DM party) -- the
system owner is one actor with a flag, never the only principal.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ThemeError(Exception):
    """Base class for every explicit theme-department failure."""


class ValidationError(ThemeError):
    """A theme/colour/dim/doodle/descriptor value is invalid."""


class PermissionDeniedError(ThemeError):
    """Actor may not change this chat's theme."""


class NotFoundError(ThemeError):
    """No theme state/history exists in this scope."""


class TransportError(ThemeError):
    """Injected transport failed; state is left unchanged."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.retryable = retryable
        super().__init__(message)


class UnsupportedRouteError(ThemeError):
    """The chosen connection route cannot carry chat themes."""


# ---------------------------------------------------------------- ARGB

_NAMED = {
    "black": 0xFF000000, "white": 0xFFFFFFFF, "red": 0xFFFF0000,
    "green": 0xFF008000, "lime": 0xFF00FF00, "blue": 0xFF0000FF,
    "navy": 0xFF000080, "teal": 0xFF008080, "emerald": 0xFF00A884,
    "pink": 0xFFFF69B4, "purple": 0xFF800080, "orange": 0xFFFFA500,
    "yellow": 0xFFFFFF00, "gray": 0xFF808080, "grey": 0xFF808080,
    "brown": 0xFF8B4513, "gold": 0xFFFFD700, "silver": 0xFFC0C0C0,
    "maroon": 0xFF800000, "olive": 0xFF808000, "cyan": 0xFF00FFFF,
    "magenta": 0xFFFF00FF, "indigo": 0xFF4B0082, "violet": 0xFF8F00FF,
    "whatsapp-green": 0xFF25D366,
}


@dataclass(frozen=True)
class Argb:
    """One 32-bit ARGB colour (alpha in the top byte), as on the wire."""

    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            raise ValidationError(f"ARGB must be an int, got {self.value!r}")
        if not 0 <= self.value <= 0xFFFFFFFF:
            raise ValidationError(f"ARGB out of u32 range: {self.value!r}")

    @property
    def alpha(self) -> int:
        return (self.value >> 24) & 0xFF

    @property
    def red(self) -> int:
        return (self.value >> 16) & 0xFF

    @property
    def green(self) -> int:
        return (self.value >> 8) & 0xFF

    @property
    def blue(self) -> int:
        return self.value & 0xFF

    @property
    def hex(self) -> str:
        return f"#{self.value:08X}"

    @property
    def rgb_hex(self) -> str:
        return f"#{self.value & 0xFFFFFF:06X}"

    def darkened(self, factor: float = 0.35) -> "Argb":
        """A dark-mode sibling: same hue, channels scaled down."""
        if isinstance(factor, bool) or not isinstance(factor, (int, float)) \
                or not 0.0 < factor <= 1.0:
            raise ValidationError("darken factor must be in (0, 1]")
        r, g, b = (round(c * factor) for c in (self.red, self.green, self.blue))
        return Argb((self.alpha << 24) | (r << 16) | (g << 8) | b)

    def with_alpha(self, alpha: int) -> "Argb":
        if isinstance(alpha, bool) or not isinstance(alpha, int) \
                or not 0 <= alpha <= 0xFF:
            raise ValidationError("alpha must be 0..255")
        return Argb((alpha << 24) | (self.value & 0xFFFFFF))

    @classmethod
    def parse(cls, raw: Any) -> "Argb":
        """Accept int, ``#RGB``/``#RRGGBB``/``#AARRGGBB`` (``#`` optional,
        ``0x`` allowed) and a small named-colour table.  6-digit forms
        get opaque alpha; nothing is guessed beyond that."""
        if isinstance(raw, Argb):
            return raw
        if isinstance(raw, int) and not isinstance(raw, bool):
            return cls(raw)
        if not isinstance(raw, str):
            raise ValidationError(f"cannot parse colour from {raw!r}")
        s = raw.strip().lower()
        if s in _NAMED:
            return cls(_NAMED[s])
        s = s[1:] if s.startswith("#") else s
        s = s[2:] if s.startswith("0x") else s
        if not re.fullmatch(r"[0-9a-f]+", s):
            raise ValidationError(f"cannot parse colour from {raw!r}")
        if len(s) == 3:  # #RGB -> opaque, nibbles doubled
            s = "ff" + "".join(c * 2 for c in s)
        elif len(s) == 6:
            s = "ff" + s
        elif len(s) != 8:
            raise ValidationError(
                f"colour {raw!r}: want #RGB, #RRGGBB or #AARRGGBB")
        return cls(int(s, 16))


@dataclass(frozen=True)
class LightDarkPair:
    """Background colours for light and dark mode, always both.

    WhatsApp renders per-mode; sending only one side leaves the other
    mode to client defaults, so the pair is the unit here.  Build from
    one colour and the dark side is derived (and labelled derived).
    """

    light: Argb
    dark: Argb
    dark_derived: bool = False

    @classmethod
    def of(cls, light: Any, dark: Any = None) -> "LightDarkPair":
        light_c = Argb.parse(light)
        if dark is None:
            return cls(light_c, light_c.darkened(), dark_derived=True)
        return cls(light_c, Argb.parse(dark))

    def validate_background(self, *, allow_transparent: bool = False) -> None:
        for name, c in (("light", self.light), ("dark", self.dark)):
            if c.alpha == 0 and not allow_transparent:
                raise ValidationError(
                    f"{name} background is fully transparent (alpha=0); "
                    "pass an opaque colour or allow_transparent=True")


def validate_dim(dim: Any) -> float:
    """Dim level: a finite float in [0, 1]; 0 = no dimming.

    Percentages >1 are rejected rather than silently rescaled -- a
    caller passing 30 meaning 30% must say 0.30 (some fork helpers
    accept 0..100 opacity; mixing the two scales is how themes end
    up invisible)."""
    if isinstance(dim, bool) or not isinstance(dim, (int, float)):
        raise ValidationError(f"dim must be a number in [0, 1], got {dim!r}")
    d = float(dim)
    if not math.isfinite(d) or not 0.0 <= d <= 1.0:
        raise ValidationError(f"dim must be in [0, 1], got {dim!r}")
    return d


def validate_doodle(doodle: Any) -> bool:
    if not isinstance(doodle, bool):
        raise ValidationError(f"doodle toggle must be bool, got {doodle!r}")
    return doodle


# -------------------------------------------------------------- presets

@dataclass(frozen=True)
class Preset:
    """A built-in WhatsApp colour scheme.

    ``color_scheme_id`` is what goes on the wire.  The ARGB pair is a
    display approximation for previews/replies only -- it is *not*
    sent, and must not be treated as WhatsApp's exact palette."""

    name: str
    color_scheme_id: str
    approx: LightDarkPair
    aliases: tuple[str, ...] = ()


def _preset(name: str, scheme: str, light: int, dark: int,
            aliases: tuple[str, ...] = ()) -> Preset:
    return Preset(name, scheme, LightDarkPair(Argb(light), Argb(dark)), aliases)


# Scheme IDs as published by the Baileys forks that implement this
# feature (see git history provenance); the set is data, so a
# scheme WhatsApp adds later is a catalog entry, not a code change.
PRESETS: tuple[Preset, ...] = (
    _preset("Default Blue", "Default-Blue@Minimal",
            0xFFDCE9F7, 0xFF16232E, ("default-blue", "blue")),
    _preset("Default Blue Tonal", "Default-Blue@Tonal@Minimal",
            0xFFCFE0F2, 0xFF1B2A38, ("default-blue-tonal",)),
    _preset("Emerald", "Emerald@Minimal",
            0xFFD9F2E6, 0xFF0E2A22, ("emerald", "green")),
    _preset("Emerald Tonal", "Emerald@Tonal@Minimal",
            0xFFC8EBD9, 0xFF12362B, ("emerald-tonal",)),
    _preset("Pink", "Pink@Minimal",
            0xFFFBE3EE, 0xFF33182A, ("pink",)),
    _preset("Red", "Red@Minimal",
            0xFFFBE0DE, 0xFF331816, ("red",)),
    _preset("Royal Blue", "Royal-Blue@Minimal",
            0xFFDDE4FB, 0xFF171E3A, ("royal-blue", "royal")),
    _preset("Tyrian Purple", "Tyrian-Purple@Minimal",
            0xFFF0DFF2, 0xFF2A1230, ("tyrian-purple", "purple", "tyrian")),
    _preset("WhatsApp Green", "WhatsApp-Green@Minimal",
            0xFFDCF8C6, 0xFF0B141A, ("whatsapp-green", "wa-green")),
)

_PRESET_INDEX: dict[str, Preset] = {}
for _p in PRESETS:
    for _key in (_p.name, _p.color_scheme_id, *_p.aliases):
        _PRESET_INDEX[_key.lower()] = _p
        _PRESET_INDEX[_key.lower().replace(" ", "-")] = _p
        _PRESET_INDEX[_key.lower().replace("@minimal", "")] = _p


def find_preset(name: str) -> Preset | None:
    if not isinstance(name, str):
        return None
    return _PRESET_INDEX.get(name.strip().lower().replace("_", "-"))


def preset_names() -> list[str]:
    return [p.name for p in PRESETS]


# ------------------------------------------------------- theme setting

class WallpaperKind(str, Enum):
    DEFAULT = "default"      # default wallpaper, doodle toggle only
    SOLID = "solid"          # solid ARGB background (+ doodle)
    STOCK = "stock"          # WhatsApp stock image id
    CUSTOM = "custom"        # uploaded custom image descriptor
    ANIMATED = "animated"    # animated wallpaper id


@dataclass(frozen=True)
class CustomImage:
    """Uploaded-wallpaper descriptor (the customImage oneof arm).

    ``media_key`` is secret material: it decrypts the wallpaper.
    It is stored (undo needs to re-send it) but never logged or put
    in reply text; ``repr``/``describe`` redact it."""

    direct_path: str
    media_key: bytes
    file_enc_sha256: bytes
    file_sha256: bytes
    dim_level: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.direct_path, str) or not self.direct_path.strip():
            raise ValidationError("custom image directPath must be non-empty")
        if "://" in self.direct_path or ".." in self.direct_path.split("/"):
            raise ValidationError(
                "directPath is a CDN path (e.g. /v/t62...), not a URL")
        for name, blob, want in (
                ("mediaKey", self.media_key, 32),
                ("fileEncSha256", self.file_enc_sha256, 32),
                ("fileSha256", self.file_sha256, 32)):
            if not isinstance(blob, (bytes, bytearray)) or len(blob) != want:
                raise ValidationError(
                    f"{name} must be {want} bytes, got "
                    f"{len(blob) if hasattr(blob, '__len__') else type(blob)}")
            object.__setattr__(self, {
                "mediaKey": "media_key", "fileEncSha256": "file_enc_sha256",
                "fileSha256": "file_sha256"}[name], bytes(blob))
        if self.dim_level is not None:
            object.__setattr__(self, "dim_level", validate_dim(self.dim_level))

    def __repr__(self) -> str:  # never leak the media key
        return (f"CustomImage(direct_path={self.direct_path!r}, "
                f"media_key=<{len(self.media_key)}B redacted>, "
                f"file_sha256={self.file_sha256.hex()[:12]}…, "
                f"dim_level={self.dim_level!r})")


@dataclass
class ThemeSetting:
    """One ChatThemeSetting, transport-independent.

    Exactly one shape at a time: ``clear_theme`` (reset for everyone),
    a preset ``color_scheme_id``, and/or one wallpaper arm.  A preset
    may combine with a wallpaper arm (scheme colours the bubbles,
    wallpaper paints the background); clear combines with nothing.
    """

    setting_timestamp_ms: int
    clear_theme: bool | None = None
    color_scheme_id: str | None = None
    wallpaper_kind: WallpaperKind | None = None
    # solid arm
    background: LightDarkPair | None = None
    doodle_enabled: bool | None = None
    doodle_colors: LightDarkPair | None = None
    # stock / animated arms
    stock_image_id: str | None = None
    animated_wallpaper_id: str | None = None
    dim_level: float | None = None  # stock/animated (custom carries its own)
    # custom arm
    custom_image: CustomImage | None = None
    # unknown wire fields preserved by the decoder for round-tripping
    unknown_fields: tuple[tuple[int, int, Any], ...] = ()

    def __post_init__(self) -> None:
        self.validate()

    # -- constructors -------------------------------------------------
    @classmethod
    def _now(cls, ts: int | None) -> int:
        return int(time.time() * 1000) if ts is None else int(ts)

    @classmethod
    def clear(cls, ts: int | None = None) -> "ThemeSetting":
        return cls(cls._now(ts), clear_theme=True)

    @classmethod
    def preset(cls, preset_or_id: str, ts: int | None = None,
               **kw: Any) -> "ThemeSetting":
        if not isinstance(preset_or_id, str):
            raise ValidationError("color scheme id must be a string")
        p = find_preset(preset_or_id)
        scheme = p.color_scheme_id if p else preset_or_id.strip()
        if not scheme:
            raise ValidationError("empty color scheme id")
        return cls(cls._now(ts), color_scheme_id=scheme, **kw)

    @classmethod
    def solid(cls, light: Any, dark: Any = None, *, doodle: bool | None = None,
              doodle_light: Any = None, doodle_dark: Any = None,
              color_scheme_id: str | None = None,
              ts: int | None = None) -> "ThemeSetting":
        pair = LightDarkPair.of(light, dark)
        doodle_pair = None
        if doodle_light is not None or doodle_dark is not None:
            if doodle_light is None or doodle_dark is None:
                raise ValidationError(
                    "doodle colours need both light and dark")
            doodle_pair = LightDarkPair.of(doodle_light, doodle_dark)
        return cls(cls._now(ts), color_scheme_id=color_scheme_id,
                   wallpaper_kind=WallpaperKind.SOLID, background=pair,
                   doodle_enabled=doodle, doodle_colors=doodle_pair)

    @classmethod
    def default_wallpaper(cls, *, doodle: bool | None = None,
                          color_scheme_id: str | None = None,
                          ts: int | None = None) -> "ThemeSetting":
        return cls(cls._now(ts), color_scheme_id=color_scheme_id,
                   wallpaper_kind=WallpaperKind.DEFAULT,
                   doodle_enabled=doodle)

    @classmethod
    def stock(cls, stock_image_id: str, *, dim: float | None = None,
              color_scheme_id: str | None = None,
              ts: int | None = None) -> "ThemeSetting":
        return cls(cls._now(ts), color_scheme_id=color_scheme_id,
                   wallpaper_kind=WallpaperKind.STOCK,
                   stock_image_id=stock_image_id, dim_level=dim)

    @classmethod
    def animated(cls, animated_wallpaper_id: str, *, dim: float | None = None,
                 color_scheme_id: str | None = None,
                 ts: int | None = None) -> "ThemeSetting":
        return cls(cls._now(ts), color_scheme_id=color_scheme_id,
                   wallpaper_kind=WallpaperKind.ANIMATED,
                   animated_wallpaper_id=animated_wallpaper_id, dim_level=dim)

    @classmethod
    def custom(cls, image: CustomImage, *,
               color_scheme_id: str | None = None,
               ts: int | None = None) -> "ThemeSetting":
        return cls(cls._now(ts), color_scheme_id=color_scheme_id,
                   wallpaper_kind=WallpaperKind.CUSTOM, custom_image=image)

    # -- validation ---------------------------------------------------
    def validate(self) -> None:
        ts = self.setting_timestamp_ms
        if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
            raise ValidationError(
                f"settingTimestampMs must be a positive int, got {ts!r}")
        if self.clear_theme is not None and not isinstance(self.clear_theme, bool):
            raise ValidationError("clearTheme must be bool")
        if self.color_scheme_id is not None:
            if not isinstance(self.color_scheme_id, str) \
                    or not self.color_scheme_id.strip():
                raise ValidationError("colorSchemeId must be non-empty")
            if len(self.color_scheme_id) > 128:
                raise ValidationError("colorSchemeId implausibly long")
        if self.clear_theme and (self.color_scheme_id or self.wallpaper_kind):
            raise ValidationError(
                "clearTheme resets the theme; it cannot combine with a "
                "colour scheme or wallpaper")
        if self.doodle_enabled is not None:
            validate_doodle(self.doodle_enabled)
        if self.wallpaper_kind is not None and not isinstance(
                self.wallpaper_kind, WallpaperKind):
            raise ValidationError("wallpaper kind must be a WallpaperKind")
        for pair in (self.background, self.doodle_colors):
            if pair is not None and (not isinstance(pair, LightDarkPair)
                    or not isinstance(pair.light, Argb)
                    or not isinstance(pair.dark, Argb)):
                raise ValidationError(
                    "background colours must be a light/dark ARGB pair")
        if self.custom_image is not None and not isinstance(
                self.custom_image, CustomImage):
            raise ValidationError(
                "custom wallpaper needs an image descriptor")
        if self.dim_level is not None:
            self.dim_level = validate_dim(self.dim_level)
        kind = self.wallpaper_kind
        if kind is None:
            if not self.clear_theme and not self.color_scheme_id:
                raise ValidationError(
                    "empty theme setting: want clear, a colour scheme, "
                    "or a wallpaper")
            if any(v is not None for v in (
                    self.background, self.stock_image_id,
                    self.animated_wallpaper_id, self.custom_image,
                    self.dim_level)):
                raise ValidationError("wallpaper fields without a wallpaper kind")
        elif kind is WallpaperKind.SOLID:
            if self.background is None:
                raise ValidationError("solid wallpaper needs light/dark colours")
            self.background.validate_background()
            if self.doodle_colors is not None and self.doodle_enabled is False:
                raise ValidationError(
                    "doodle colours given but doodle is disabled")
        elif kind is WallpaperKind.DEFAULT:
            pass  # doodle toggle only
        elif kind is WallpaperKind.STOCK:
            if not isinstance(self.stock_image_id, str) \
                    or not self.stock_image_id.strip():
                raise ValidationError("stock wallpaper needs a stock image id")
        elif kind is WallpaperKind.ANIMATED:
            if not isinstance(self.animated_wallpaper_id, str) \
                    or not self.animated_wallpaper_id.strip():
                raise ValidationError("animated wallpaper needs an id")
        elif kind is WallpaperKind.CUSTOM:
            if self.custom_image is None:
                raise ValidationError("custom wallpaper needs an image descriptor")
            if self.dim_level is not None:
                raise ValidationError(
                    "custom image dim lives on the descriptor, not the setting")

    def describe(self) -> str:
        """Human reply text; never includes key material."""
        if self.clear_theme:
            return "theme cleared (back to WhatsApp default for everyone)"
        parts: list[str] = []
        if self.color_scheme_id:
            p = find_preset(self.color_scheme_id)
            parts.append(f"theme {p.name if p else self.color_scheme_id}")
        kind = self.wallpaper_kind
        if kind is WallpaperKind.SOLID and self.background:
            parts.append(
                f"solid background {self.background.light.rgb_hex} light / "
                f"{self.background.dark.rgb_hex} dark"
                + (" (dark derived)" if self.background.dark_derived else "")
                + (", doodle on" if self.doodle_enabled else
                   ", doodle off" if self.doodle_enabled is False else ""))
        elif kind is WallpaperKind.DEFAULT:
            parts.append("default wallpaper"
                         + (", doodle on" if self.doodle_enabled else
                            ", doodle off" if self.doodle_enabled is False
                            else ""))
        elif kind is WallpaperKind.STOCK:
            parts.append(f"stock wallpaper {self.stock_image_id}"
                         + (f", dim {self.dim_level:.0%}"
                            if self.dim_level is not None else ""))
        elif kind is WallpaperKind.ANIMATED:
            parts.append(f"animated wallpaper {self.animated_wallpaper_id}"
                         + (f", dim {self.dim_level:.0%}"
                            if self.dim_level is not None else ""))
        elif kind is WallpaperKind.CUSTOM and self.custom_image:
            dim = self.custom_image.dim_level
            parts.append("custom wallpaper image"
                         + (f", dim {dim:.0%}" if dim is not None else ""))
        return "; ".join(parts) or "no theme set"

    def to_dict(self) -> dict[str, Any]:
        """JSON-able form for the store (media key base64; see store)."""
        import base64
        d: dict[str, Any] = {
            "setting_timestamp_ms": self.setting_timestamp_ms,
            "clear_theme": self.clear_theme,
            "color_scheme_id": self.color_scheme_id,
            "wallpaper_kind": self.wallpaper_kind.value
            if self.wallpaper_kind else None,
            "doodle_enabled": self.doodle_enabled,
            "dim_level": self.dim_level,
            "stock_image_id": self.stock_image_id,
            "animated_wallpaper_id": self.animated_wallpaper_id,
        }
        if self.background:
            d["background"] = [self.background.light.value,
                               self.background.dark.value,
                               self.background.dark_derived]
        if self.doodle_colors:
            d["doodle_colors"] = [self.doodle_colors.light.value,
                                  self.doodle_colors.dark.value]
        if self.custom_image:
            ci = self.custom_image
            d["custom_image"] = {
                "direct_path": ci.direct_path,
                "media_key_b64": base64.b64encode(ci.media_key).decode(),
                "file_enc_sha256_hex": ci.file_enc_sha256.hex(),
                "file_sha256_hex": ci.file_sha256.hex(),
                "dim_level": ci.dim_level,
            }
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ThemeSetting":
        import base64
        kw: dict[str, Any] = {}
        if d.get("background"):
            light, dark, derived = d["background"]
            kw["background"] = LightDarkPair(Argb(light), Argb(dark), derived)
        if d.get("doodle_colors"):
            light, dark = d["doodle_colors"]
            kw["doodle_colors"] = LightDarkPair(Argb(light), Argb(dark))
        if d.get("custom_image"):
            ci = d["custom_image"]
            kw["custom_image"] = CustomImage(
                ci["direct_path"], base64.b64decode(ci["media_key_b64"]),
                bytes.fromhex(ci["file_enc_sha256_hex"]),
                bytes.fromhex(ci["file_sha256_hex"]), ci.get("dim_level"))
        return cls(
            setting_timestamp_ms=d["setting_timestamp_ms"],
            clear_theme=d.get("clear_theme"),
            color_scheme_id=d.get("color_scheme_id"),
            wallpaper_kind=WallpaperKind(d["wallpaper_kind"])
            if d.get("wallpaper_kind") else None,
            doodle_enabled=d.get("doodle_enabled"),
            dim_level=d.get("dim_level"),
            stock_image_id=d.get("stock_image_id"),
            animated_wallpaper_id=d.get("animated_wallpaper_id"),
            **kw)


# --------------------------------------------------------- chat / actor

class ChatKind(str, Enum):
    DM = "dm"
    GROUP = "group"
    CHANNEL = "channel"
    UNKNOWN = "unknown"


class Role(str, Enum):
    MEMBER = "member"
    ADMIN = "admin"
    OWNER = "owner"          # group creator / channel owner
    SUPERADMIN = "superadmin"


@dataclass(frozen=True)
class ChatRef:
    """A chat in a tenant.  ``participants`` names the DM parties."""

    tenant_id: str
    chat_id: str             # JID (group/newsletter/user) or platform id
    kind: ChatKind
    participants: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for value in (self.tenant_id, self.chat_id):
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("chat ref needs tenant_id and chat_id")
        if not isinstance(self.kind, ChatKind):
            raise ValidationError("chat kind must be a ChatKind")
        if isinstance(self.participants, str) or not isinstance(
                self.participants, (tuple, list)) or any(
                not isinstance(p, str) or not p.strip()
                for p in self.participants):
            raise ValidationError(
                "participants must be a list of non-empty strings")
        object.__setattr__(self, "participants", tuple(self.participants))

    @classmethod
    def from_jid(cls, tenant_id: str, jid: str,
                 participants: tuple[str, ...] = ()) -> "ChatRef":
        kind = (ChatKind.GROUP if jid.endswith("@g.us")
                else ChatKind.CHANNEL if jid.endswith("@newsletter")
                else ChatKind.DM if jid.endswith(
                    ("@s.whatsapp.net", "@c.us", "@lid"))
                else ChatKind.UNKNOWN)
        return cls(tenant_id, jid, kind, participants)


@dataclass(frozen=True)
class Actor:
    id: str
    role: Role = Role.MEMBER
    is_system_owner: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValidationError("actor id must be a non-empty string")
        if isinstance(self.role, str) and self.role in (
                r.value for r in Role):
            object.__setattr__(self, "role", Role(self.role))
        if not isinstance(self.role, Role):
            raise ValidationError("actor role must be a Role")
        if not isinstance(self.is_system_owner, bool):
            raise ValidationError("is_system_owner must be a boolean")


def authorize(chat: ChatRef, actor: Actor) -> None:
    """Per-chat authority; raises PermissionDeniedError.

    Groups/channels: any admin (not owner-only -- WhatsApp lets group
    admins change the shared theme, and public groups are run by their
    own admins, not by Stephanie).  DMs: either party.  The system
    owner may act anywhere (operator), but is never required.
    Unknown chat kinds fail closed."""
    if actor.is_system_owner:
        return
    if chat.kind in (ChatKind.GROUP, ChatKind.CHANNEL):
        if actor.role in (Role.ADMIN, Role.OWNER, Role.SUPERADMIN):
            return
        raise PermissionDeniedError(
            f"actor is not an admin of this {chat.kind.value}; "
            "only admins can change its shared theme")
    if chat.kind is ChatKind.DM:
        if actor.id in chat.participants or actor.id == chat.chat_id:
            return
        raise PermissionDeniedError(
            "actor is not a party to this DM; only either party "
            "can change its shared theme")
    raise PermissionDeniedError(
        "cannot authorize theme change for unknown chat kind; "
        "failing closed")
