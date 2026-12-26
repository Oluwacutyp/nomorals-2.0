"""Command layer: parse chat commands into declared intents + replies.

Declared actions only -- the parser can only ever produce one of
``DECLARED_ACTIONS``; unknown commands produce no intent at all.
Parsing never executes anything and never touches a transport; the
service layer executes intents.  Sequence caps are pre-checked here
with the same config the engine enforces (both paths capped).

Commands (optional ``.``/``/``/``!`` prefix):
  setsticker [name] [#tag ...] [pack:<pack>]   (alias: salvarfig)
  liststickers [pack|query]                    (alias: listarfig)
  delsticker <id|name>
  stickreact [count] [pack:<pack>|name]        (quoted target)
  reactmsg [count] <emoji...>                  (quoted target)
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any

from .models import CapExceededError, StickerConfig, StickerError

DECLARED_ACTIONS = frozenset({
    "save_sticker", "list_stickers", "delete_sticker",
    "sticker_react_sequence", "emoji_react_sequence",
})

_ALIASES = {
    "setsticker": "save_sticker",
    "salvarfig": "save_sticker",
    "liststickers": "list_stickers",
    "listarfig": "list_stickers",
    "delsticker": "delete_sticker",
    "stickreact": "sticker_react_sequence",
    "reactmsg": "emoji_react_sequence",
}
_PT = {"salvarfig", "listarfig"}
_PREFIX_RE = re.compile(r"^[./!]?([A-Za-z]+)\b\s*(.*)$", re.DOTALL)


@dataclass
class StickerIntent:
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    lang: str = "en"

    def __post_init__(self) -> None:
        if self.action not in DECLARED_ACTIONS:
            raise StickerError(f"undeclared action: {self.action!r}")


@dataclass
class CommandResult:
    ok: bool
    intent: StickerIntent | None
    reply: str


def _reply(lang: str, en: str, pt: str) -> str:
    return pt if lang == "pt" else en


def parse_command(text: str, config: StickerConfig | None = None) -> CommandResult:
    """Parse one command line.  ``ok=False, intent=None`` for unknown
    commands and validation failures; reply text is user-facing."""
    config = config or StickerConfig()
    if not isinstance(text, str):
        return CommandResult(False, None, "sticker command must be text")
    m = _PREFIX_RE.match(text.strip())
    if not m:
        return CommandResult(False, None, "")
    word, rest = m.group(1).lower(), m.group(2).strip()
    action = _ALIASES.get(word)
    lang = "pt" if word in _PT else "en"
    if action is None:
        return CommandResult(False, None, _reply(
            lang, f"unknown sticker command: {word}",
            f"comando de figurinha desconhecido: {word}"))
    try:
        args = shlex.split(rest)
    except ValueError:
        args = rest.split()

    if action == "save_sticker":
        name, pack, tags = "", None, []
        for arg in args:
            if arg.startswith("#"):
                tags.append(arg[1:])
            elif arg.lower().startswith("pack:"):
                pack = arg[5:]
            elif not name:
                name = arg
            else:
                tags.append(arg)
        return CommandResult(True, StickerIntent(action, {
            "name": name, "pack": pack, "tags": tags}, lang),
            _reply(lang, "saving sticker…", "salvando figurinha…"))

    if action == "list_stickers":
        query = " ".join(args) or None
        pack = None
        if query and query.lower().startswith("pack:"):
            pack, query = query[5:], None
        return CommandResult(True, StickerIntent(action, {
            "pack": pack, "query": query}, lang), "")

    if action == "delete_sticker":
        if not args:
            return CommandResult(False, None, _reply(
                lang, "usage: delsticker <id|name>",
                "uso: delsticker <id|nome>"))
        return CommandResult(True, StickerIntent(action, {"ref": args[0]}, lang),
                             _reply(lang, "deleting sticker…",
                                    "apagando figurinha…"))

    # sequence actions: optional leading count, cap pre-checked here
    count = 1
    if args and args[0].isdigit():
        count = int(args[0])
        args = args[1:]
    if count < 1:
        return CommandResult(False, None, _reply(
            lang, "count must be at least 1", "a quantidade deve ser ≥ 1"))
    capped = False
    if count > config.max_sequence:
        if config.on_cap_exceed == "reject":
            err = CapExceededError(count, config.max_sequence)
            return CommandResult(False, None, _reply(
                lang, f"⛔ {err}",
                f"⛔ sequência de {count} excede o limite "
                f"{config.max_sequence}"))
        count, capped = config.max_sequence, True

    if action == "sticker_react_sequence":
        pack, name = None, None
        for arg in args:
            if arg.lower().startswith("pack:"):
                pack = arg[5:]
            elif name is None:
                name = arg
        return CommandResult(True, StickerIntent(action, {
            "count": count, "pack": pack, "name": name,
            "capped": capped}, lang),
            _reply(lang, f"reacting with {count} sticker(s)…",
                   f"reagindo com {count} figurinha(s)…"))

    # emoji_react_sequence
    emojis = [a for a in args if a]
    if not emojis:
        return CommandResult(False, None, _reply(
            lang, "usage: reactmsg [count] <emoji...>",
            "uso: reactmsg [quantidade] <emoji...>"))
    return CommandResult(True, StickerIntent(action, {
        "count": count, "emojis": emojis, "capped": capped}, lang),
        _reply(lang, f"reacting {count}×…", f"reagindo {count}×…"))


#: Compatibility alias (slice-8 duplicate-name guard).
Intent = StickerIntent
