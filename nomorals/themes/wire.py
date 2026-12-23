"""Pure-Python protobuf wire codec for WhatsApp chat themes (wave 25).

Upstream Baileys' vendored WAProto does not carry ``chatThemeSetting``
(forks add it), so the bytes are hand-encoded here.  That makes field
numbers the whole ballgame: every number is a named constant with a
provenance note, and the confidence of each is stated honestly.

Provenance / confidence
-----------------------
* ``ProtocolMessage.Type.CHAT_THEME_SETTING = 34`` and
  ``ProtocolMessage.chatThemeSetting = 30`` -- given in the task spec
  (from the third-party snippet Stephanie pasted) and corroborated by
  public fork READMEs (``type: 34``) and the waproto Rust crate, whose
  ``ProtocolMessage`` struct lists ``chat_theme_setting`` among its
  fields.  Confidence: high for the enum value, medium-high for 30.
* ``ProtocolMessage.type = 2`` (``key = 1``) and
  ``Message.protocolMessage = 12`` -- long-stable WAProto layout from
  memory.  Confidence: high.
* ``ChatThemeSetting`` inner fields and the wallpaper oneof arms --
  field *names, types and order* verified against waproto's generated
  structs (``ChatThemeSetting{setting_timestamp_ms i64, clear_theme
  bool, color_scheme_id string, wallpaper oneof{default, solid, stock,
  custom, animated}}``; ``ChatSolidColorWallpaper{background_light_argb
  u32, background_dark_argb u32, is_doodle_enabled bool,
  doodle_light_argb u32, doodle_dark_argb u32, color_light string,
  color_dark string}``; ``ChatCustomImageWallpaper{direct_path string,
  media_key bytes, file_enc_sha256 bytes, file_sha256 bytes, dim_level
  f32}``; stock/animated ``{id string, dim_level f32}``; default
  ``{is_doodle_enabled bool}``).  Field *numbers* are assigned
  sequentially in that documented order -- the usual WAProto layout,
  but **unverified against a captured payload**.  If a live capture
  disagrees, only the constants below change; encoder, decoder, store
  and commands are number-agnostic.  Nothing here has been sent to
  WhatsApp; live acceptance is still owed (see docs/WAVE25_THEMES.md).

Presence semantics: optional fields that are set -- including
``dim_level=0.0`` and ``clear_theme=False`` -- are encoded explicitly;
``None`` means absent.  Unknown fields survive a decode/re-encode
round trip so a newer client's setting is not mangled by relaying it.
"""
from __future__ import annotations

import struct
from typing import Any, Iterable

from .models import (Argb, CustomImage, LightDarkPair, ThemeError,
                     ThemeSetting, WallpaperKind)

# ------------------------------------------------------- field numbers
# ProtocolMessage envelope
F_PM_KEY = 1                # MessageKey (not encoded here)
F_PM_TYPE = 2               # enum; CHAT_THEME_SETTING below
F_PM_CHAT_THEME_SETTING = 30
PROTOCOL_TYPE_CHAT_THEME_SETTING = 34
# Message envelope
F_MSG_PROTOCOL_MESSAGE = 12
# ChatThemeSetting (sequential in documented order; UNVERIFIED numbers)
F_CTS_SETTING_TIMESTAMP_MS = 1   # int64 varint
F_CTS_CLEAR_THEME = 2            # bool varint
F_CTS_COLOR_SCHEME_ID = 3        # string
F_CTS_DEFAULT_WALLPAPER = 4      # oneof arm: ChatDefaultWallpaper
F_CTS_SOLID_COLOR = 5            # oneof arm: ChatSolidColorWallpaper
F_CTS_STOCK_IMAGE = 6            # oneof arm: ChatStockImageWallpaper
F_CTS_CUSTOM_IMAGE = 7           # oneof arm: ChatCustomImageWallpaper
F_CTS_ANIMATED_WALLPAPER = 8     # oneof arm: ChatAnimatedWallpaper
# ChatDefaultWallpaper
F_DEF_IS_DOODLE_ENABLED = 1      # bool
# ChatSolidColorWallpaper
F_SOLID_BACKGROUND_LIGHT_ARGB = 1  # uint32 varint
F_SOLID_BACKGROUND_DARK_ARGB = 2   # uint32 varint
F_SOLID_IS_DOODLE_ENABLED = 3      # bool
F_SOLID_DOODLE_LIGHT_ARGB = 4      # uint32 varint
F_SOLID_DOODLE_DARK_ARGB = 5       # uint32 varint
F_SOLID_COLOR_LIGHT = 6            # string (legacy hex form)
F_SOLID_COLOR_DARK = 7             # string (legacy hex form)
# ChatStockImageWallpaper / ChatAnimatedWallpaper
F_STOCK_IMAGE_ID = 1               # string
F_STOCK_DIM_LEVEL = 2              # float (fixed32)
F_ANIMATED_WALLPAPER_ID = 1        # string
F_ANIMATED_DIM_LEVEL = 2           # float (fixed32)
# ChatCustomImageWallpaper
F_CUSTOM_DIRECT_PATH = 1           # string
F_CUSTOM_MEDIA_KEY = 2             # bytes
F_CUSTOM_FILE_ENC_SHA256 = 3       # bytes
F_CUSTOM_FILE_SHA256 = 4           # bytes
F_CUSTOM_DIM_LEVEL = 5             # float (fixed32)

FIELD_PROVENANCE: dict[str, tuple[int, str]] = {
    "ProtocolMessage.type": (F_PM_TYPE, "stable WAProto layout, from memory"),
    "ProtocolMessage.chatThemeSetting": (
        F_PM_CHAT_THEME_SETTING, "task spec snippet; waproto struct corroborates existence"),
    "ProtocolMessage.Type.CHAT_THEME_SETTING": (
        PROTOCOL_TYPE_CHAT_THEME_SETTING, "task spec + public fork READMEs (type: 34)"),
    "Message.protocolMessage": (F_MSG_PROTOCOL_MESSAGE, "stable WAProto layout, from memory"),
    "ChatThemeSetting.*": (F_CTS_SETTING_TIMESTAMP_MS,
                           "names/types/order from waproto; numbers sequential, UNVERIFIED"),
    "ChatSolidColorWallpaper.*": (F_SOLID_BACKGROUND_LIGHT_ARGB,
                                  "names/types/order from waproto; numbers sequential, UNVERIFIED"),
    "ChatCustomImageWallpaper.*": (F_CUSTOM_DIRECT_PATH,
                                   "names/types/order from waproto; numbers sequential, UNVERIFIED"),
}

WT_VARINT, WT_FIXED64, WT_LEN, WT_FIXED32 = 0, 1, 2, 5


class WireError(ThemeError):
    """Malformed protobuf bytes or an unencodable value."""


# ------------------------------------------------------------ primitives

def encode_varint(value: int) -> bytes:
    if value < 0:  # int64 two's complement, as protobuf encodes it
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _tag(field_no: int, wire_type: int) -> bytes:
    return encode_varint((field_no << 3) | wire_type)


def _varint_field(field_no: int, value: int) -> bytes:
    return _tag(field_no, WT_VARINT) + encode_varint(value)


def _len_field(field_no: int, payload: bytes) -> bytes:
    return _tag(field_no, WT_LEN) + encode_varint(len(payload)) + payload


def _str_field(field_no: int, value: str) -> bytes:
    return _len_field(field_no, value.encode("utf-8"))


def _float_field(field_no: int, value: float) -> bytes:
    return _tag(field_no, WT_FIXED32) + struct.pack("<f", value)


def _f32(value: float) -> float:
    """The float32 rounding the wire applies (for exact round trips)."""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def parse_fields(data: bytes) -> list[tuple[int, int, Any]]:
    """Generic protobuf field parse: [(field_no, wire_type, value)].

    Varints decode as unsigned ints; length-delimited as bytes;
    fixed32/64 as raw bytes.  Truncation and bad wire types raise
    WireError -- never a partial/guessed parse."""
    fields: list[tuple[int, int, Any]] = []
    pos, end = 0, len(data)

    def read_varint() -> int:
        nonlocal pos
        result = shift = 0
        while True:
            if pos >= end:
                raise WireError("truncated varint")
            byte = data[pos]
            pos += 1
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
            if shift >= 70:
                raise WireError("varint too long")

    while pos < end:
        tag = read_varint()
        field_no, wire_type = tag >> 3, tag & 7
        if field_no == 0:
            raise WireError("field number 0 is invalid")
        if wire_type == WT_VARINT:
            value: Any = read_varint()
        elif wire_type == WT_LEN:
            length = read_varint()
            if pos + length > end:
                raise WireError("truncated length-delimited field")
            value = data[pos:pos + length]
            pos += length
        elif wire_type == WT_FIXED64:
            if pos + 8 > end:
                raise WireError("truncated fixed64 field")
            value = data[pos:pos + 8]
            pos += 8
        elif wire_type == WT_FIXED32:
            if pos + 4 > end:
                raise WireError("truncated fixed32 field")
            value = data[pos:pos + 4]
            pos += 4
        else:
            raise WireError(f"unsupported wire type {wire_type}")
        fields.append((field_no, wire_type, value))
    return fields


def _encode_unknown(fields: Iterable[tuple[int, int, Any]]) -> bytes:
    out = bytearray()
    for field_no, wire_type, value in fields:
        if wire_type == WT_VARINT:
            out += _varint_field(field_no, value)
        elif wire_type == WT_LEN:
            out += _len_field(field_no, value)
        elif wire_type in (WT_FIXED32, WT_FIXED64):
            out += _tag(field_no, wire_type) + value
        else:
            raise WireError(f"cannot re-encode wire type {wire_type}")
    return bytes(out)


def _as_str(value: Any, what: str) -> str:
    if not isinstance(value, (bytes, bytearray)):
        raise WireError(f"{what}: expected length-delimited, got varint")
    try:
        return bytes(value).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WireError(f"{what}: invalid UTF-8") from exc


def _as_float(value: Any, what: str) -> float:
    if not isinstance(value, (bytes, bytearray)) or len(value) != 4:
        raise WireError(f"{what}: expected fixed32 float")
    return struct.unpack("<f", bytes(value))[0]


# ------------------------------------------------------------ submessages

def _encode_solid(setting: ThemeSetting) -> bytes:
    assert setting.background is not None
    out = bytearray()
    out += _varint_field(F_SOLID_BACKGROUND_LIGHT_ARGB,
                         setting.background.light.value)
    out += _varint_field(F_SOLID_BACKGROUND_DARK_ARGB,
                         setting.background.dark.value)
    if setting.doodle_enabled is not None:
        out += _varint_field(F_SOLID_IS_DOODLE_ENABLED,
                             1 if setting.doodle_enabled else 0)
    if setting.doodle_colors is not None:
        out += _varint_field(F_SOLID_DOODLE_LIGHT_ARGB,
                             setting.doodle_colors.light.value)
        out += _varint_field(F_SOLID_DOODLE_DARK_ARGB,
                             setting.doodle_colors.dark.value)
    # Legacy string colours mirror the ARGB pair for older clients
    # that read colorLight/colorDark instead of the ARGB fields.
    out += _str_field(F_SOLID_COLOR_LIGHT, setting.background.light.hex[1:])
    out += _str_field(F_SOLID_COLOR_DARK, setting.background.dark.hex[1:])
    return bytes(out)


def _decode_solid(data: bytes, setting: ThemeSetting) -> None:
    light = dark = doodle_light = doodle_dark = None
    color_light = color_dark = None
    for no, _wt, value in parse_fields(data):
        if no == F_SOLID_BACKGROUND_LIGHT_ARGB:
            light = Argb(value)
        elif no == F_SOLID_BACKGROUND_DARK_ARGB:
            dark = Argb(value)
        elif no == F_SOLID_IS_DOODLE_ENABLED:
            setting.doodle_enabled = bool(value)
        elif no == F_SOLID_DOODLE_LIGHT_ARGB:
            doodle_light = Argb(value)
        elif no == F_SOLID_DOODLE_DARK_ARGB:
            doodle_dark = Argb(value)
        elif no == F_SOLID_COLOR_LIGHT:
            color_light = _as_str(value, "colorLight")
        elif no == F_SOLID_COLOR_DARK:
            color_dark = _as_str(value, "colorDark")
    if light is None and color_light:  # older client: strings only
        light = Argb.parse(color_light)
    if dark is None and color_dark:
        dark = Argb.parse(color_dark)
    if light is None or dark is None:
        raise WireError("solid wallpaper missing light/dark colour")
    setting.background = LightDarkPair(light, dark)
    if doodle_light is not None and doodle_dark is not None:
        setting.doodle_colors = LightDarkPair(doodle_light, doodle_dark)


def _encode_custom(image: CustomImage) -> bytes:
    out = bytearray()
    out += _str_field(F_CUSTOM_DIRECT_PATH, image.direct_path)
    out += _len_field(F_CUSTOM_MEDIA_KEY, image.media_key)
    out += _len_field(F_CUSTOM_FILE_ENC_SHA256, image.file_enc_sha256)
    out += _len_field(F_CUSTOM_FILE_SHA256, image.file_sha256)
    if image.dim_level is not None:
        out += _float_field(F_CUSTOM_DIM_LEVEL, image.dim_level)
    return bytes(out)


def _decode_custom(data: bytes) -> CustomImage:
    vals: dict[int, Any] = {}
    for no, _wt, value in parse_fields(data):
        vals[no] = value
    try:
        return CustomImage(
            direct_path=_as_str(vals[F_CUSTOM_DIRECT_PATH], "directPath"),
            media_key=bytes(vals[F_CUSTOM_MEDIA_KEY]),
            file_enc_sha256=bytes(vals[F_CUSTOM_FILE_ENC_SHA256]),
            file_sha256=bytes(vals[F_CUSTOM_FILE_SHA256]),
            dim_level=_as_float(vals[F_CUSTOM_DIM_LEVEL], "dimLevel")
            if F_CUSTOM_DIM_LEVEL in vals else None)
    except KeyError as exc:
        raise WireError(f"custom image missing field {exc}") from exc


def _encode_id_dim(field_id: int, field_dim: int, ident: str,
                   dim: float | None) -> bytes:
    out = bytearray(_str_field(field_id, ident))
    if dim is not None:
        out += _float_field(field_dim, dim)
    return bytes(out)


def _decode_id_dim(data: bytes, field_id: int, field_dim: int,
                   what: str) -> tuple[str, float | None]:
    ident, dim = None, None
    for no, _wt, value in parse_fields(data):
        if no == field_id:
            ident = _as_str(value, what)
        elif no == field_dim:
            dim = _as_float(value, "dimLevel")
    if not ident:
        raise WireError(f"{what} missing id")
    return ident, dim


# ------------------------------------------------------------ ChatThemeSetting

def encode_chat_theme_setting(setting: ThemeSetting) -> bytes:
    setting.validate()
    out = bytearray()
    out += _varint_field(F_CTS_SETTING_TIMESTAMP_MS,
                         setting.setting_timestamp_ms)
    if setting.clear_theme is not None:
        out += _varint_field(F_CTS_CLEAR_THEME,
                             1 if setting.clear_theme else 0)
    if setting.color_scheme_id is not None:
        out += _str_field(F_CTS_COLOR_SCHEME_ID, setting.color_scheme_id)
    kind = setting.wallpaper_kind
    if kind is WallpaperKind.DEFAULT:
        body = b""
        if setting.doodle_enabled is not None:
            body = _varint_field(F_DEF_IS_DOODLE_ENABLED,
                                 1 if setting.doodle_enabled else 0)
        out += _len_field(F_CTS_DEFAULT_WALLPAPER, body)
    elif kind is WallpaperKind.SOLID:
        out += _len_field(F_CTS_SOLID_COLOR, _encode_solid(setting))
    elif kind is WallpaperKind.STOCK:
        out += _len_field(F_CTS_STOCK_IMAGE, _encode_id_dim(
            F_STOCK_IMAGE_ID, F_STOCK_DIM_LEVEL,
            setting.stock_image_id or "", setting.dim_level))
    elif kind is WallpaperKind.ANIMATED:
        out += _len_field(F_CTS_ANIMATED_WALLPAPER, _encode_id_dim(
            F_ANIMATED_WALLPAPER_ID, F_ANIMATED_DIM_LEVEL,
            setting.animated_wallpaper_id or "", setting.dim_level))
    elif kind is WallpaperKind.CUSTOM:
        assert setting.custom_image is not None
        out += _len_field(F_CTS_CUSTOM_IMAGE,
                          _encode_custom(setting.custom_image))
    out += _encode_unknown(setting.unknown_fields)
    return bytes(out)


def decode_chat_theme_setting(data: bytes) -> ThemeSetting:
    setting = ThemeSetting.__new__(ThemeSetting)
    setting.setting_timestamp_ms = 0
    setting.clear_theme = None
    setting.color_scheme_id = None
    setting.wallpaper_kind = None
    setting.background = None
    setting.doodle_enabled = None
    setting.doodle_colors = None
    setting.stock_image_id = None
    setting.animated_wallpaper_id = None
    setting.dim_level = None
    setting.custom_image = None
    unknown: list[tuple[int, int, Any]] = []
    for no, wt, value in parse_fields(data):
        if no == F_CTS_SETTING_TIMESTAMP_MS:
            setting.setting_timestamp_ms = value
        elif no == F_CTS_CLEAR_THEME:
            setting.clear_theme = bool(value)
        elif no == F_CTS_COLOR_SCHEME_ID:
            setting.color_scheme_id = _as_str(value, "colorSchemeId")
        elif no == F_CTS_DEFAULT_WALLPAPER:
            setting.wallpaper_kind = WallpaperKind.DEFAULT
            for sub_no, _wt, sub in parse_fields(value):
                if sub_no == F_DEF_IS_DOODLE_ENABLED:
                    setting.doodle_enabled = bool(sub)
        elif no == F_CTS_SOLID_COLOR:
            setting.wallpaper_kind = WallpaperKind.SOLID
            _decode_solid(value, setting)
        elif no == F_CTS_STOCK_IMAGE:
            setting.wallpaper_kind = WallpaperKind.STOCK
            setting.stock_image_id, setting.dim_level = _decode_id_dim(
                value, F_STOCK_IMAGE_ID, F_STOCK_DIM_LEVEL, "stockImageId")
        elif no == F_CTS_CUSTOM_IMAGE:
            setting.wallpaper_kind = WallpaperKind.CUSTOM
            setting.custom_image = _decode_custom(value)
        elif no == F_CTS_ANIMATED_WALLPAPER:
            setting.wallpaper_kind = WallpaperKind.ANIMATED
            setting.animated_wallpaper_id, setting.dim_level = \
                _decode_id_dim(value, F_ANIMATED_WALLPAPER_ID,
                               F_ANIMATED_DIM_LEVEL, "animatedWallpaperId")
        else:
            unknown.append((no, wt, value))
    setting.unknown_fields = tuple(unknown)
    if setting.dim_level is not None:
        setting.dim_level = _f32(setting.dim_level)
    setting.validate()
    return setting


# ------------------------------------------------------------ envelopes

def encode_protocol_message(setting: ThemeSetting) -> bytes:
    """ProtocolMessage{type=34, chatThemeSetting=...}."""
    out = bytearray()
    out += _varint_field(F_PM_TYPE, PROTOCOL_TYPE_CHAT_THEME_SETTING)
    out += _len_field(F_PM_CHAT_THEME_SETTING,
                      encode_chat_theme_setting(setting))
    return bytes(out)


def decode_protocol_message(data: bytes) -> ThemeSetting:
    type_seen, body = None, None
    for no, _wt, value in parse_fields(data):
        if no == F_PM_TYPE:
            type_seen = value
        elif no == F_PM_CHAT_THEME_SETTING:
            body = value
    if type_seen != PROTOCOL_TYPE_CHAT_THEME_SETTING:
        raise WireError(
            f"protocol message type {type_seen!r} is not "
            f"CHAT_THEME_SETTING ({PROTOCOL_TYPE_CHAT_THEME_SETTING})")
    if body is None:
        raise WireError("protocol message has no chatThemeSetting")
    return decode_chat_theme_setting(body)


def encode_message(setting: ThemeSetting) -> bytes:
    """Message{protocolMessage=...} -- the full E2E plaintext body."""
    return _len_field(F_MSG_PROTOCOL_MESSAGE,
                      encode_protocol_message(setting))


def decode_message(data: bytes) -> ThemeSetting:
    for no, _wt, value in parse_fields(data):
        if no == F_MSG_PROTOCOL_MESSAGE:
            return decode_protocol_message(value)
    raise WireError("message has no protocolMessage")


def setting_to_spec(setting: ThemeSetting) -> dict[str, Any]:
    """Bridge payload spec (plain dict) for a Baileys-route relay.

    Mirrors the fork helpers' shape so a vendored/pinned proto
    extension can consume it unchanged; ``wire_hex`` carries the
    hand-encoded bytes for routes that relay raw.  The stanza needs
    the media/chat_theme envelope attribute -- forks differ on the
    exact attribute (``mediatype="chat_theme"`` vs ``type="media"``),
    so both are named and the bridge picks per its pinned fork; this
    is UNVERIFIED live (see docs)."""
    cts: dict[str, Any] = {"settingTimestampMs": setting.setting_timestamp_ms}
    if setting.clear_theme is not None:
        cts["clearTheme"] = setting.clear_theme
    if setting.color_scheme_id is not None:
        cts["colorSchemeId"] = setting.color_scheme_id
    kind = setting.wallpaper_kind
    if kind is WallpaperKind.DEFAULT:
        cts["defaultWallpaper"] = {
            "isDoodleEnabled": setting.doodle_enabled}
    elif kind is WallpaperKind.SOLID and setting.background:
        solid: dict[str, Any] = {
            "backgroundLightArgb": setting.background.light.value,
            "backgroundDarkArgb": setting.background.dark.value,
            "isDoodleEnabled": setting.doodle_enabled,
            "colorLight": setting.background.light.hex[1:],
            "colorDark": setting.background.dark.hex[1:],
        }
        if setting.doodle_colors:
            solid["doodleLightArgb"] = setting.doodle_colors.light.value
            solid["doodleDarkArgb"] = setting.doodle_colors.dark.value
        cts["solidColor"] = solid
    elif kind is WallpaperKind.STOCK:
        cts["stockImage"] = {"stockImageId": setting.stock_image_id,
                             "dimLevel": setting.dim_level}
    elif kind is WallpaperKind.ANIMATED:
        cts["animatedWallpaper"] = {
            "animatedWallpaperId": setting.animated_wallpaper_id,
            "dimLevel": setting.dim_level}
    elif kind is WallpaperKind.CUSTOM and setting.custom_image:
        ci = setting.custom_image
        cts["customImage"] = {
            "directPath": ci.direct_path,
            "mediaKey": ci.media_key,
            "fileEncSha256": ci.file_enc_sha256,
            "fileSha256": ci.file_sha256,
            "dimLevel": ci.dim_level,
        }
    return {
        "protocolMessage": {
            "type": PROTOCOL_TYPE_CHAT_THEME_SETTING,
            "chatThemeSetting": cts,
        },
        "additionalAttributes": {"mediatype": "chat_theme"},
        "additionalAttributesAlt": {"type": "media"},
        "wire_hex": encode_message(setting).hex(),
    }
