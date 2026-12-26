"""TUI themes department: colour registry + validation.

Named themes map row kinds to colour names; the owner registers
their own without limit (owner sovereignty — a theme is never
gated). Resolution to curses colour numbers happens here, with
bounds checked against the terminal's actual colour count so a
theme can never crash the driver on a small-colour terminal.
An explicitly empty owner theme is respected (no colours), not
silently replaced by defaults.
"""

from __future__ import annotations

import threading
from typing import Any

__all__ = [
    "COLOR_NAMES", "KINDS", "available_themes", "register_theme",
    "resolve_theme", "theme_colors", "unregister_theme",
    "validate_theme",
]

KINDS = ("status", "input", "error", "tool", "assistant", "user",
         "help", "code", "md_head", "md_quote", "search",
         "search_match", "palette", "palette_sel", "info", "blank")

COLOR_NAMES = ("black", "red", "green", "yellow", "blue",
               "magenta", "cyan", "white", "default")

_DEFAULT = {
    "status": "white", "input": "green", "error": "red",
    "tool": "yellow", "assistant": "cyan", "user": "magenta",
    "help": "white", "code": "yellow", "md_head": "cyan",
    "md_quote": "blue", "search": "black",
    "search_match": "yellow", "palette": "white",
    "palette_sel": "black", "info": "white", "blank": "default",
}

_THEMES: dict[str, dict[str, str]] = {
    "default": dict(_DEFAULT),
    "mono": {kind: "white" for kind in KINDS},
    "high-contrast": {
        **_DEFAULT, "error": "red", "assistant": "white",
        "tool": "yellow", "search_match": "white",
        "palette_sel": "white", "md_quote": "cyan"},
    "solar": {
        **_DEFAULT, "assistant": "yellow", "user": "cyan",
        "tool": "magenta", "md_head": "yellow",
        "input": "cyan"},
}
_lock = threading.Lock()


def validate_theme(theme: Any) -> dict[str, str]:
    """Validate a kind->colour-name mapping; named errors."""
    if not isinstance(theme, dict):
        raise ValueError(f"theme must be a dict, got {theme!r}")
    out: dict[str, str] = {}
    for kind, color in theme.items():
        if not isinstance(kind, str) or not isinstance(color, str):
            raise ValueError("theme kinds and colours must be strings")
        if kind not in KINDS:
            raise ValueError(f"unknown row kind {kind!r} "
                             f"(one of {', '.join(KINDS)})")
        name = str(color).lower()
        if name not in COLOR_NAMES:
            raise ValueError(f"unknown colour {color!r} for "
                             f"{kind!r} (one of "
                             f"{', '.join(COLOR_NAMES)})")
        out[str(kind)] = name
    return out


def register_theme(name: str, theme: dict[str, str]) -> dict[str, Any]:
    """Register (or replace) an owner theme. Unlimited."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("theme name must be a non-empty string")
    validated = validate_theme(theme)
    with _lock:
        _THEMES[str(name)] = validated
    return {"name": str(name), "kinds": sorted(validated)}


def unregister_theme(name: str) -> bool:
    """Remove a theme (the built-in default always remains)."""
    if name == "default":
        return False
    with _lock:
        return _THEMES.pop(name, None) is not None


def available_themes() -> list[str]:
    """Registered theme names, sorted."""
    with _lock:
        return sorted(_THEMES)


def theme_colors(name: str = "default") -> dict[str, str]:
    """Colour-name map for a theme (copy; unknown = named error)."""
    with _lock:
        theme = _THEMES.get(name)
    if theme is None:
        raise ValueError(f"unknown theme {name!r} (have: "
                         f"{', '.join(available_themes())})")
    return dict(theme)


def resolve_theme(theme: dict[str, Any] | None = None, *,
                  name: str = "default",
                  curses_module: Any = None) -> dict[str, int]:
    """Resolve a theme to kind -> curses colour number.

    ``theme`` (owner dict of kind -> colour name or number) wins
    over the named theme; an explicitly empty dict means no
    colour overrides at all. Numbers are bounds-checked against
    the terminal colour count when curses is available.
    """
    if theme is not None:
        colors: dict[str, Any] = dict(theme)
    else:
        colors = theme_colors(name)
    resolved: dict[str, int] = {}
    for kind, color in colors.items():
        if kind not in KINDS:
            continue
        if isinstance(color, int) and not isinstance(color, bool):
            number = color
        else:
            color_name = str(color).lower()
            if color_name not in COLOR_NAMES:
                continue
            if curses_module is None:
                number = COLOR_NAMES.index(color_name)
                if color_name == "default":
                    number = -1
            elif color_name == "default":
                number = -1
            else:
                number = getattr(
                    curses_module,
                    f"COLOR_{color_name.upper()}", -1)
        if curses_module is not None and number >= 0:
            limit = getattr(curses_module, "COLORS", 0) or 0
            if limit and number >= limit:
                number = limit - 1
        resolved[str(kind)] = int(number)
    return resolved
