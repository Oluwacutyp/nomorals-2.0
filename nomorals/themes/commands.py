"""Command layer: parse chat commands into declared intents + replies.

Declared actions only -- the parser can only ever produce one of
``DECLARED_ACTIONS``; unknown commands produce no intent at all.
Parsing never executes anything and never touches a transport or the
store; the service layer executes intents (and re-validates there --
the parser's checks are for good reply text, not the security gate).

Commands (optional ``.``/``/``/``!`` prefix):
  theme [list]                     list presets
  theme <preset>                   e.g. .theme emerald
  theme <#light> [#dark] [doodle|no-doodle]
  theme clear | undo | check
  bubblecolor <preset|#hex>        colour-scheme (bubble) colour
  wallpaper                        (with an attached/quoted image)
  wallpaper dim <0..1> | stock <id> [dim] | animated <id> [dim] | clear
  themecheck                       current theme + route capability
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any

from .models import Argb, ThemeError, find_preset, preset_names, validate_dim

DECLARED_ACTIONS = frozenset({
    "list_presets", "set_preset", "set_solid", "set_bubble_color",
    "set_wallpaper_image", "set_wallpaper_stock",
    "set_wallpaper_animated", "set_wallpaper_dim",
    "clear_theme", "undo_theme", "check_theme",
})

_PREFIX_RE = re.compile(r"^[./!]?([A-Za-z]+)\b\s*(.*)$", re.DOTALL)
_COMMANDS = {"theme", "bubblecolor", "wallpaper", "themecheck"}


@dataclass
class ThemeIntent:
    action: str
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.action not in DECLARED_ACTIONS:
            raise ThemeError(f"undeclared action: {self.action!r}")


@dataclass
class CommandResult:
    ok: bool
    intent: ThemeIntent | None
    reply: str


def _fail(reply: str) -> CommandResult:
    return CommandResult(False, None, reply)


def _preset_list_reply() -> str:
    return ("chat themes: " + ", ".join(preset_names())
            + "\nusage: .theme <name> · .theme #RRGGBB [#RRGGBB] [doodle] "
              "· .theme clear · .theme undo · .themecheck")


def _parse_dim_token(token: str) -> float:
    """Accept 0..1 or a trailing-% form (30% -> 0.30), nothing else."""
    if token.endswith("%"):
        return validate_dim(float(token[:-1]) / 100.0)
    return validate_dim(float(token))


def _doodle_flag(args: list[str]) -> tuple[bool | None, list[str]]:
    doodle, rest = None, []
    for arg in args:
        low = arg.lower()
        if low in ("doodle", "doodles"):
            doodle = True
        elif low in ("nodoodle", "no-doodle", "doodle-off"):
            doodle = False
        else:
            rest.append(arg)
    return doodle, rest


def parse_command(text: str) -> CommandResult:
    if not isinstance(text, str):
        return _fail("theme command must be text")
    m = _PREFIX_RE.match(text.strip())
    if not m:
        return CommandResult(False, None, "")
    word, rest = m.group(1).lower(), m.group(2).strip()
    if word not in _COMMANDS:
        return _fail(f"unknown theme command: {word}")
    try:
        args = shlex.split(rest)
    except ValueError:
        args = rest.split()
    try:
        return _dispatch(word, args)
    except (ThemeError, ValueError) as exc:
        return _fail(f"⛔ {exc}")


def _dispatch(word: str, args: list[str]) -> CommandResult:
    if word == "themecheck":
        return CommandResult(True, ThemeIntent("check_theme"), "")

    if word == "bubblecolor":
        if not args:
            return _fail("usage: .bubblecolor <preset|#RRGGBB>\n"
                         + _preset_list_reply())
        preset = find_preset(" ".join(args)) or find_preset(args[0])
        if preset:
            return CommandResult(
                True, ThemeIntent("set_bubble_color",
                             {"color_scheme_id": preset.color_scheme_id}),
                f"setting bubble colour to {preset.name}…")
        colour = Argb.parse(args[0])  # raises with a clear message
        return CommandResult(
            True, ThemeIntent("set_bubble_color", {"argb": colour.value}),
            f"setting bubble colour to {colour.rgb_hex}…")

    if word == "wallpaper":
        if not args:
            return CommandResult(
                True, ThemeIntent("set_wallpaper_image",
                             {"requires_attachment": True, "dim": None}),
                "setting wallpaper from the attached image…")
        head, tail = args[0].lower(), args[1:]
        if head in ("clear", "reset", "default"):
            return CommandResult(True, ThemeIntent("clear_theme"),
                                 "clearing the chat theme…")
        if head == "dim":
            if not tail:
                return _fail("usage: .wallpaper dim <0..1|NN%>")
            dim = _parse_dim_token(tail[0])
            return CommandResult(
                True, ThemeIntent("set_wallpaper_dim", {"dim": dim}),
                f"setting wallpaper dim to {dim:.0%}…")
        if head in ("stock", "animated"):
            if not tail:
                return _fail(f"usage: .wallpaper {head} <id> [dim]")
            dim = _parse_dim_token(tail[1]) if len(tail) > 1 else None
            action = ("set_wallpaper_stock" if head == "stock"
                      else "set_wallpaper_animated")
            return CommandResult(
                True, ThemeIntent(action, {"id": tail[0], "dim": dim}),
                f"setting {head} wallpaper {tail[0]}…")
        return _fail("usage: .wallpaper [dim <0..1>] [stock <id>] "
                     "[animated <id>] [clear]  (attach an image to set it)")

    # word == "theme"
    if not args or args[0].lower() == "list":
        return CommandResult(True, ThemeIntent("list_presets"),
                             _preset_list_reply())
    head = args[0].lower()
    if head in ("clear", "reset", "default"):
        return CommandResult(True, ThemeIntent("clear_theme"),
                             "clearing the chat theme…")
    if head == "undo":
        return CommandResult(True, ThemeIntent("undo_theme"),
                             "undoing the last theme change…")
    if head in ("check", "status", "current"):
        return CommandResult(True, ThemeIntent("check_theme"), "")
    doodle, rest_args = _doodle_flag(args)
    preset = find_preset(" ".join(rest_args))
    if preset and len(rest_args) <= 3:
        return CommandResult(
            True, ThemeIntent("set_preset",
                         {"color_scheme_id": preset.color_scheme_id,
                          "doodle": doodle}),
            f"setting theme to {preset.name}…")
    colours = [a for a in rest_args if a.startswith("#")
               or re.fullmatch(r"0x[0-9a-fA-F]{6,8}", a)]
    if colours and len(colours) == len(rest_args) and len(colours) <= 2:
        light = Argb.parse(colours[0])
        dark = Argb.parse(colours[1]) if len(colours) == 2 else None
        return CommandResult(
            True, ThemeIntent("set_solid",
                         {"light": light.value,
                          "dark": dark.value if dark else None,
                          "doodle": doodle}),
            f"setting solid background {light.rgb_hex}…")
    return _fail(f"unknown theme {args[0]!r}\n" + _preset_list_reply())


#: Compatibility alias (slice-8 duplicate-name guard).
Intent = ThemeIntent
