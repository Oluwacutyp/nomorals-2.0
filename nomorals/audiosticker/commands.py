"""Command parsing -> declared intents, plus Telegram parity mapping.

Commands (aliases from the snippet): ``audiosticker`` / ``saudio``.
Parsing only declares intent; execution lives in service.py and registry /
command-surface wiring is the integrator's (untouched here).
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from enum import Enum

ALIASES = ("audiosticker", "saudio", "audio-sticker")


class IntentKind(Enum):
    ARM = "arm"                  # start: next photo/video begins a build
    ARM_VIDEO = "arm_video"      # command captioned on a video: auto path
    CANCEL = "cancel"
    STATUS = "status"
    SET_PACK = "set_pack"        # per-tenant pack name/author
    HELP = "help"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class DeclaredIntent:
    kind: IntentKind
    pack_name: str = ""
    pack_author: str = ""
    raw: str = ""
    reply_hint: str = ""


HELP_TEXT = (
    "Audio sticker: send `audiosticker`, then a photo, then audio within "
    "60 seconds -- or send `audiosticker` as a video caption and it builds "
    "from the video automatically. `audiosticker cancel` stops, "
    "`audiosticker pack \"Name\" \"Author\"` sets this chat's pack identity."
)

_CMD = re.compile(r"^[./!#]?(?P<cmd>audiosticker|saudio|audio-sticker)\b"
                  r"(?:@\w+)?\s*(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)


def parse_command(text: str, *, has_video_attachment: bool = False,
                  has_photo_attachment: bool = False) -> DeclaredIntent | None:
    """None if the text is not one of our commands at all."""
    if not isinstance(text, str):
        return None
    for flag in (has_video_attachment, has_photo_attachment):
        if not isinstance(flag, bool):
            raise ValueError("attachment flags must be booleans")
    m = _CMD.match(text.strip())
    if not m:
        return None
    rest = (m.group("rest") or "").strip()
    low = rest.lower()
    if has_video_attachment and not rest:
        return DeclaredIntent(IntentKind.ARM_VIDEO, raw=text,
                              reply_hint="Building audio sticker from video…")
    if low in ("", "start", "go"):
        hint = ("Send a photo, then audio within 60 seconds -- or send a "
                "video and it builds automatically.")
        return DeclaredIntent(IntentKind.ARM, raw=text, reply_hint=hint)
    if low in ("cancel", "stop", "abort"):
        return DeclaredIntent(IntentKind.CANCEL, raw=text)
    if low in ("status", "state"):
        return DeclaredIntent(IntentKind.STATUS, raw=text)
    if low in ("help", "?", "--help"):
        return DeclaredIntent(IntentKind.HELP, raw=text, reply_hint=HELP_TEXT)
    if low.startswith("pack"):
        try:
            parts = shlex.split(rest[4:].strip())
        except ValueError:
            parts = []
        if len(parts) >= 2:
            return DeclaredIntent(IntentKind.SET_PACK, pack_name=parts[0],
                                  pack_author=" ".join(parts[1:]), raw=text)
        if len(parts) == 1:
            return DeclaredIntent(IntentKind.SET_PACK, pack_name=parts[0],
                                  raw=text)
        return DeclaredIntent(IntentKind.UNKNOWN, raw=text,
                              reply_hint='Usage: audiosticker pack "Name" "Author"')
    return DeclaredIntent(IntentKind.UNKNOWN, raw=text, reply_hint=HELP_TEXT)


# --- Telegram parity -----------------------------------------------------------
# TG has no combined sticker+audio message.  Parity is honest degradation,
# declared per capability, never a silent drop:
#   * animated sticker  -> video sticker (WEBM/VP9 512px, <=3s, <=256KB) or
#     custom emoji (same media, in a custom-emoji set) when the surface
#     supports it;
#   * the audio        -> a paired voice message sent immediately after,
#     reply-linked to the sticker where the route supports replies;
#   * pack identity    -> TG sticker-set title/name instead of EXIF.
TG_VIDEO_STICKER = {"format": "webm/vp9", "size_px": 512, "max_seconds": 3,
                    "max_bytes": 256 * 1024, "fps_max": 30}
TG_CUSTOM_EMOJI = {"format": "webm/vp9 or tgs", "size_px": 100,
                   "max_seconds": 3, "max_bytes": 64 * 1024}


@dataclass(frozen=True)
class ParityPlan:
    platform: str
    sticker_route: str
    audio_route: str
    pack_identity_route: str
    degraded: tuple[str, ...] = ()


def parity_plan(platform: str) -> ParityPlan:
    if not isinstance(platform, str) or not platform.strip():
        raise ValueError("platform must be a non-empty string")
    p = platform.strip().lower()
    if p not in ("whatsapp", "wa", "telegram", "tg"):
        p = "other"  # never echo a caller-supplied platform name
    if p in ("whatsapp", "wa"):
        return ParityPlan(p, "webp 512 animated <=500KB + EXIF pack metadata",
                          "ogg/opus ptt <=25s inside audioStickerMessage "
                          "(claimed field 134, unverified)",
                          "EXIF sticker-pack-name/publisher per tenant")
    if p in ("telegram", "tg"):
        return ParityPlan(
            p, "video sticker webm/vp9 512 <=3s <=256KB (or custom emoji "
               "100px set when surface supports it)",
            "paired voice message (ogg/opus ptt) reply-linked to sticker",
            "sticker-set title/name",
            degraded=("no single combined sticker+audio message on TG",
                      "audio capped by voice-note rules, not 25s sticker rule",
                      "custom emoji needs a set + Premium surface to render"))
    return ParityPlan(p, "static/animated image attachment",
                      "paired audio attachment", "caption text",
                      degraded=("no sticker surface known for platform",))
