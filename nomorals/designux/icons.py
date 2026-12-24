"""Emoji / icon system (Wave 32): one semantic registry, never a
fresh emoji invented per surface.  Every icon carries a text label
so meaning never rides on colour/emoji alone (accessibility), a
plain-text fallback for surfaces that strip emoji, and a density
budget so delight never becomes noise."""
from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = ["Icon", "ICONS", "icon", "labelled", "strip_emoji",
           "emoji_count", "density_ok", "KAOMOJI", "kaomoji_for"]

# semantic -> (emoji, label, ascii fallback)
_RAW = {
    "success": ("✅", "done", "[ok]"), "error": ("❌", "error", "[x]"),
    "warning": ("⚠️", "warning", "[!]"), "info": ("ℹ️", "info", "[i]"),
    "live": ("🟢", "live", "[live]"), "down": ("🔴", "down", "[down]"),
    "working": ("⏳", "working", "[...]"), "locked": ("🔒", "locked", "[locked]"),
    "new": ("✨", "new", "[new]"), "tip": ("💡", "tip", "[tip]"),
    "win": ("🏆", "win", "[win]"), "loss": ("💀", "defeat", "[defeat]"),
    "draw": ("🤝", "draw", "[draw]"), "fire": ("🔥", "hot streak", "[hot]"),
    "star": ("⭐", "star", "[*]"), "heart": ("❤️", "love", "[love]"),
    "music": ("🎵", "music", "[music]"), "game": ("🎮", "game", "[game]"),
    "money": ("💰", "money", "[money]"), "gift": ("🎁", "gift", "[gift]"),
    "party": ("🎉", "celebration", "[party]"), "sparkle": ("✦", "sparkle", "*"),
    "moon": ("🌙", "night", "[night]"), "sun": ("☀️", "day", "[day]"),
    "rain": ("🌧️", "rain", "[rain]"), "leaf": ("🍃", "leaf", "[leaf]"),
    "shield": ("🛡️", "protected", "[shield]"), "bolt": ("⚡", "fast", "[fast]"),
    "crown": ("👑", "champion", "[crown]"), "gem": ("💎", "gem", "[gem]"),
    "dice": ("🎲", "chance", "[dice]"), "target": ("🎯", "goal", "[goal]"),
    "clock": ("🕐", "time", "[time]"), "pin": ("📌", "pinned", "[pin]"),
    "search": ("🔎", "search", "[search]"), "chat": ("💬", "chat", "[chat]"),
    "camera": ("📸", "photo", "[photo]"), "sticker": ("🏷️", "sticker", "[sticker]"),
    "audio": ("🔊", "audio", "[audio]"), "mute": ("🔇", "muted", "[muted]"),
    "ban": ("🔨", "banned", "[banned]"), "kick": ("👢", "kicked", "[kicked]"),
    "welcome": ("👋", "welcome", "[welcome]"), "birthday": ("🎂", "birthday", "[birthday]"),
    "streak": ("📈", "streak", "[streak]"), "quest": ("🗺️", "quest", "[quest]"),
    "shop": ("🛍️", "shop", "[shop]"), "home": ("🏠", "home", "[home]"),
}


@dataclass(frozen=True)
class Icon:
    semantic: str
    emoji: str
    label: str
    fallback: str


ICONS: dict[str, Icon] = {k: Icon(k, *v) for k, v in _RAW.items()}


def icon(semantic: str, *, plain: bool = False) -> str:
    """Emoji (or ascii fallback); unknown semantic -> '' (never guess)."""
    spec = ICONS.get(str(semantic or "").lower())
    if spec is None:
        return ""
    return spec.fallback if plain else spec.emoji


def labelled(semantic: str, text: str = "", *, plain: bool = False) -> str:
    """Icon + words: the accessible form (meaning survives emoji
    stripping, screen readers, and colour blindness)."""
    spec = ICONS.get(str(semantic or "").lower())
    if spec is None:
        return text
    glyph = spec.fallback if plain else spec.emoji
    body = text or spec.label
    return f"{glyph} {body}"


_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")


def emoji_count(text: str) -> int:
    return len(_EMOJI_RE.findall(str(text or "")))


def strip_emoji(text: str) -> str:
    """Plain fallback: known emoji become their labels in brackets,
    unknown emoji are dropped, whitespace tidied.  Meaning kept."""
    out = str(text or "")
    for spec in ICONS.values():
        out = out.replace(spec.emoji, spec.fallback)
    out = _EMOJI_RE.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def density_ok(text: str, *, max_per_100: float = 6.0,
               hard_max: int = 12) -> tuple[bool, float]:
    """(ok, emoji per 100 chars).  A celebration may sparkle; a
    report may not drown."""
    text = str(text or "")
    n = emoji_count(text)
    per = round(n * 100 / max(1, len(text)), 2)
    return (n <= hard_max and per <= max_per_100), per


KAOMOJI: dict[str, tuple[str, ...]] = {
    "happy": ("(◕‿◕)", "＼(＾▽＾)／", "(≧▽≦)"),
    "love": ("(♥ω♥*)", "(´▽`ʃ♡ƪ)"),
    "shrug": ("¯\\_(ツ)_/¯", "┐(´～｀)┌"),
    "sleepy": ("(－ω－) zzZ", "(￣o￣) . z Z"),
    "fight": ("(ง'̀-'́)ง", "ᕦ(ò_óˇ)ᕤ"),
    "celebrate": ("ヽ(>∀<☆)ノ", "♪(┌・。・)┌"),
    "thinking": ("(¬_¬)", "(・_・ヾ"),
    "wave": ("(・ω・)ノ", "ヾ(＾∇＾)"),
}


def kaomoji_for(mood: str, seed: int = 0) -> str:
    options = KAOMOJI.get(str(mood or "").lower(), ())
    return options[seed % len(options)] if options else ""
