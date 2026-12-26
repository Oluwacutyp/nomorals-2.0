"""Message formatting across platforms (Wave 32): one semantic
message, rendered honestly per surface — Telegram HTML, WhatsApp
markup, Discord markdown, plain text, web HTML.  Surface parity is
a gate: the same content, buttons and meaning on every route, with
fallbacks named rather than silently dropped.  The house footer is
stamped exactly as given and never styled."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

from .identity import VisualIdentity
from .typography import apply_font, style_text, wrap_display
from .typography import plain as plain_text

__all__ = ["Platform", "PLATFORMS", "Button", "Block", "Message",
           "render", "chunk", "button_tone", "escape_for"]

FOOTER = "Powered by peacethefirst"


@dataclass(frozen=True)
class Platform:
    name: str
    max_chars: int
    markup: str            # html|whatsapp|markdown|plain
    buttons: str           # inline|reply|none
    button_colours: bool   # real style field (Telegram) vs none
    live_edit: bool
    rich_cards: bool

    def gaps(self) -> list[str]:
        out = []
        if not self.button_colours:
            out.append("no button colours on this route; tone rides the label")
        if not self.live_edit:
            out.append("no live edit; animation renders as final frame")
        if not self.rich_cards:
            out.append("no rich cards; card renders as text + media hook")
        return out


PLATFORMS: dict[str, Platform] = {p.name: p for p in [
    Platform("telegram", 4096, "html", "inline", True, True, True),
    Platform("whatsapp", 65536, "whatsapp", "reply", False, False, True),
    Platform("discord", 2000, "markdown", "inline", True, True, True),
    Platform("web", 20000, "html", "inline", True, True, True),
    Platform("plain", 4000, "plain", "none", False, False, False),
    Platform("sms", 1600, "plain", "none", False, False, False),
]}

_DANGER = {"delete", "ban", "kick", "mute", "cancel", "stop", "remove",
           "reject", "deny", "purge", "attack", "strike"}
_GO = {"confirm", "approve", "join", "start", "play", "claim", "save",
       "send", "accept", "yes", "rematch", "collect", "open"}


def button_tone(action: str) -> str:
    """danger|success|primary from the action verb (last verb wins);
    navigation defaults to primary — every button carries a tone."""
    words = re.findall(r"[a-z]+", str(action or "").lower())
    for w in reversed(words):
        if w in _DANGER:
            return "danger"
        if w in _GO:
            return "success"
    return "primary"


@dataclass(frozen=True)
class Button:
    label: str
    action: str

    @property
    def tone(self) -> str:
        return button_tone(self.action)

    def to_dict(self, platform: str = "telegram") -> dict:
        p = PLATFORMS.get(platform, PLATFORMS["plain"])
        d: dict = {"label": self.label, "action": self.action, "tone": self.tone}
        if p.button_colours:
            d["style"] = self.tone
        return d


@dataclass(frozen=True)
class Block:
    kind: str              # header|section|body|story|kv|list|quote|code|divider|note
    text: str = ""
    rows: tuple[tuple[str, str], ...] = ()
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class Message:
    title: str
    blocks: tuple[Block, ...] = ()
    buttons: tuple[Button, ...] = ()
    footer: bool = True
    system: bool = True    # False = free conversation: never styled

    @staticmethod
    def simple(title: str, body: str, **kw) -> "Message":
        return Message(title, (Block("body", body),), **kw)


def escape_for(text: str, markup: str) -> str:
    text = str(text or "")
    if markup == "html":
        return html.escape(text)
    if markup == "markdown":
        return re.sub(r"([*_`~|\\])", r"\\\1", text)
    if markup == "whatsapp":
        return re.sub(r"([*_~`])", r"\\\1", text)
    return text


def _emph(text: str, markup: str, level: str) -> str:
    esc = escape_for(text, markup)
    if markup == "html":
        tag = "b" if level == "bold" else "i"
        return f"<{tag}>{esc}</{tag}>"
    if markup == "whatsapp":
        mark = "*" if level == "bold" else "_"
        return f"{mark}{esc}{mark}"
    if markup == "markdown":
        mark = "**" if level == "bold" else "*"
        return f"{mark}{esc}{mark}"
    return esc


def render(msg: Message, identity: VisualIdentity | None = None,
           platform: str = "telegram", *, accessible: bool = False) -> dict:
    """Render one message for one platform.

    Returns {text, buttons, platform, gaps, plain} — ``plain`` is
    always the unstyled twin (screen readers, search, copy-paste).
    Accessible mode: no styled alphabets, labels on icons, short lines.
    Non-system (free conversation) messages are never styled."""
    p = PLATFORMS.get(platform, PLATFORMS["plain"])
    styled = bool(msg.system and identity and not accessible
                  and p.markup != "plain")
    lines: list[str] = []
    plain_lines: list[str] = []
    title = msg.title.strip()
    if title:
        shown = (apply_font(title.upper(), identity.header_font)
                 if styled and identity else title)
        lines.append(_emph(shown, p.markup, "bold")
                     if p.markup != "plain" else shown)
        plain_lines.append(title)
        if identity and msg.system and not accessible:
            lines.append(identity.divider)
            plain_lines.append("---")
    for block in msg.blocks:
        if block.kind == "divider":
            lines.append(identity.divider if identity and not accessible else "---")
            plain_lines.append("---")
        elif block.kind == "section":
            shown = (apply_font(block.text.upper(), identity.accent_font)
                     if styled and identity else block.text)
            lines.append(_emph(shown, p.markup, "bold"))
            plain_lines.append(block.text)
        elif block.kind == "kv":
            width = max((len(k) for k, _ in block.rows), default=0)
            for k, v in block.rows:
                lines.append(escape_for(f"{k.ljust(width)}  {v}", p.markup))
                plain_lines.append(f"{k}: {plain_text(v)}")
        elif block.kind == "list":
            for i, item in enumerate(block.items, 1):
                body = style_text(item, identity.body_font) if styled and identity else item
                lines.append(escape_for(f"{i}. {body}", p.markup)
                             if p.markup == "plain" else f"{i}. {escape_for(body, p.markup)}")
                plain_lines.append(f"{i}. {plain_text(item)}")
        elif block.kind == "quote":
            for ln in block.text.splitlines() or [""]:
                prefix = "&gt; " if p.markup == "html" else "> "
                lines.append(prefix + _emph(ln, p.markup, "italic")
                             if p.markup in ("html", "markdown", "whatsapp")
                             else f"> {ln}")
                plain_lines.append(f"> {ln}")
        elif block.kind == "code":
            if p.markup == "html":
                lines.append(f"<pre>{html.escape(block.text)}</pre>")
            elif p.markup in ("markdown", "whatsapp"):
                lines.append(f"```\n{block.text}\n```")
            else:
                lines.append(block.text)
            plain_lines.append(block.text)
        elif block.kind in ("body", "story", "note"):
            body = block.text
            if styled and identity and block.kind == "story":
                body = style_text(body, identity.body_font)
            if accessible:
                body = "\n".join(wrap_display(plain_text(body), 48))
                lines.append(escape_for(body, p.markup))
            elif block.kind == "note":
                lines.append(_emph(body, p.markup, "italic"))
            else:
                lines.append(escape_for(body, p.markup))
            plain_lines.append(plain_text(block.text))
        else:
            raise ValueError(f"unknown block kind {block.kind!r}")
    if msg.footer and msg.system:
        lines.append(FOOTER)          # exact, never styled/escaped away
        plain_lines.append(FOOTER)
    text = "\n".join(lines)
    return {"text": text, "plain": "\n".join(plain_lines),
            "buttons": [b.to_dict(p.name) for b in msg.buttons],
            "platform": p.name, "gaps": p.gaps(),
            "chunks": chunk(text, p.max_chars)}


def chunk(text: str, max_chars: int) -> list[str]:
    """Split on line boundaries under the platform cap; a single
    over-long line is hard-split (never silently truncated)."""
    text = str(text or "")
    if len(text) <= max_chars:
        return [text] if text else []
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > max_chars:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:max_chars])
            line = line[max_chars:]
        cand = f"{cur}\n{line}" if cur else line
        if len(cand) > max_chars:
            out.append(cur)
            cur = line
        else:
            cur = cand
    if cur:
        out.append(cur)
    return out
