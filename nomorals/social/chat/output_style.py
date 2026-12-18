"""One shared styling layer for system outputs — the art layer.

Every pushed/system output (briefing, watcher hit, mission update,
finance alert, game result, …) wears the same product frame on every
surface, instead of each call site inventing its own header or none
at all. Plain brain/chat replies never come here — the layer is for
system outputs only, and it is wired in at the Notifier's one text
funnel (:meth:`nomorals.agents.notifier.Notifier._deliver`), so a
system output cannot bypass it by forgetting to call it.

What a family gets, per output kind:

* a header treatment — the family's emoji + its name in the family's
  own Unicode font (see :mod:`.design`, which owns the per-surface
  alphabets), with the published title on its own line underneath,
  in plain text so the facts in it (symbols, ids, dates) stay
  readable and searchable;
* a divider line / section separator — the house rule on Telegram,
  a plain light rule on WhatsApp, where the heavy rule renders
  unevenly;
* decorative framing — header + divider above the body; the body
  itself is never restyled, so facts are never lost to art.

Platform reality: the layer emits NO markup — no HTML, no
``**bold**`` — only Unicode glyphs and plain text, so the same frame
renders on Telegram and WhatsApp without a parse mode, and a surface
that cannot render a glyph still shows the words. The ``platform``
argument only picks the divider weight (and exists so a future
per-platform variant has somewhere to live); the heading font is
the family's own on every surface, and an unknown kind or platform
falls back to the plain ``title + body`` passthrough — art never
breaks a message or its buttons. Buttons ride a separate channel
entirely; this module never touches them.

Fonts: a small, tasteful set of Unicode font styles for headings —
bold, italic, monospace, script, smallcaps — via
:func:`.design._styled` (which falls back to plain text when a
style cannot render a character, so a heading can never vanish).
Call sites ask this layer for their family's header/divider/frame;
they never hard-code art themselves.
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Any, Iterable, Sequence

from . import design

__all__ = [
    "FONT_STYLES",
    "FAMILY_META",
    "FAMILIES",
    "FAMILY_EMOJI",
    "DIVIDER_STYLES",
    "FRAME_STYLES",
    "divider_for",
    "family_for",
    "format_system_output",
    "frame_push",
    "header_for",
    "is_system_kind",
    "style_text",
    # copyable commands (2026-12-11)
    "copyable_commands_enabled",
    "copyable_command",
    "find_copyable_commands",
    "mark_copyable_commands",
    # dynamic designed rendering (2026-12-11)
    "style_intensity",
    "display_width",
    "render_table",
    "render_table_pages",
    "frame_panel",
    "divider_line",
    "emoji_for",
]

#: The small set of Unicode font styles headings may wear. Bold is
#: the default for family names; italic for subtitles; monospace for
#: ids/codes; script for the reading room; smallcaps for the quiet
#: families. Anything else is decoration, not structure.
FONT_STYLES: tuple[str, ...] = (
    "bold",
    "italic",
    "monospace",
    "script",
    "smallcaps",
)

#: WhatsApp's light rule — plain box-drawing, renders identically in
#: WhatsApp's variable-width view where the heavy house rule
#: (:data:`.design.DIVIDER`) can look uneven.
_WHATSAPP_DIVIDER = "─" * 24

# Family = (emoji, label, design surface, heading font style).
# The design surface is the key :func:`.design.fonts_for` styles the
# heading with — the kind itself wherever the house already maps it
# ("mission", "search", …), an alias where the family's art lives
# under another surface's name.
FAMILY_META: dict[str, tuple[str, str, str, str]] = {
    "briefing": ("🗞", "BRIEFING", "search", "bold"),
    "digest": ("🗞", "BRIEFING", "search", "bold"),
    "news": ("🗞", "BRIEFING", "search", "bold"),
    "pulse": ("🗞", "BRIEFING", "search", "bold"),
    "pulse_stories": ("🗞", "BRIEFING", "search", "bold"),
    "watcher": ("👁", "WATCHER", "search", "bold"),
    "monitor": ("📡", "MONITOR", "providers", "bold"),
    "mission": ("📋", "MISSION", "mission", "bold"),
    "missions": ("📋", "MISSION", "mission", "bold"),
    "task": ("📋", "TASK", "task", "bold"),
    "finance": ("💰", "FINANCE", "search", "bold"),
    "trading": ("📈", "TRADING", "search", "bold"),
    "health": ("❤️", "HEALTH", "search", "bold"),
    "research": ("🔍", "RESEARCH", "search", "bold"),
    "system": ("⚙️", "SYSTEM", "providers", "bold"),
    "update": ("🔄", "UPDATE", "providers", "bold"),
    "workflow": ("🔧", "WORKFLOW", "providers", "bold"),
    "partner": ("🎯", "PARTNER", "search", "bold"),
    "media": ("📚", "MEDIA", "wisdom", "script"),
    "novel": ("📚", "MEDIA", "wisdom", "script"),
    "book": ("📕", "BOOKS", "book", "script"),
    "books": ("📚", "BOOKS", "book", "script"),
    "library": ("🏛", "LIBRARY", "book", "script"),
    "proposal": ("📋", "PROPOSAL", "mission", "bold"),
    "commitment": ("🤝", "COMMITMENT", "task", "bold"),
    "game": ("🎮", "GAME", "game", "bold"),
    "motivation": ("✨", "MOTIVATION", "wisdom", "script"),
    "scheduled": ("🗓", "SCHEDULED", "providers", "bold"),
    "search": ("🔍", "SEARCH", "search", "bold"),
    "memory": ("🧠", "MEMORY", "recall", "bold"),
    "music-ask": ("🎵", "MUSIC", "search", "bold"),
    "travel": ("✈️", "TRAVEL", "search", "bold"),
    "plugin": ("🧩", "PLUGINS", "providers", "bold"),
    "plugins": ("🧩", "PLUGINS", "providers", "bold"),
    "skills": ("🧠", "SKILLS", "recall", "bold"),
    "skill": ("🧠", "SKILLS", "recall", "bold"),
}

#: The kinds this layer styles — the system-output families. A kind
#: outside this set is not a system output (plain chat, a command
#: result, …) and passes through unstyled.
FAMILIES: frozenset[str] = frozenset(FAMILY_META)

#: Fallback family for a system kind with no entry — the generic
#: system frame, never a crash and never another family's art.
_GENERIC: tuple[str, str, str, str] = ("🔔", "NOTICE", "search", "bold")


def style_text(text: str, style: str) -> str:
    """``text`` in one of :data:`FONT_STYLES` — or plain on any failure.

    Unknown styles fall back to plain text: a heading style is a
    request, never a gamble with the message.
    """
    try:
        if (style or "") not in FONT_STYLES:
            return str(text or "")
        return design._styled(str(text or ""), style)
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(text or "")


def family_for(kind: str | None) -> tuple[str, str, str, str] | None:
    """A kind's (emoji, label, surface, font) — None when it is not a
    system-output family (plain chat stays plain)."""
    try:
        key = (kind or "").strip().lower()
        return FAMILY_META.get(key)
    except Exception:  # noqa: BLE001 - styling never eats a message
        return None


def is_system_kind(kind: str | None) -> bool:
    """True when ``kind`` is a system-output family this layer styles."""
    return family_for(kind) is not None


def _platform_family(platform: str | None) -> str:
    """``"telegram"`` / ``"whatsapp"`` / ``"neutral"`` (default).

    Neutral is the shared string path — one text for every target —
    and renders the Telegram-weight frame with no markup, so it is
    safe on both.
    """
    p = (platform or "").strip().lower()
    if p.startswith("whatsapp") or p in ("wa", "baileys"):
        return "whatsapp"
    if p.startswith("telegram"):
        return "telegram"
    return "neutral"


def header_for(kind: str | None, title: str = "",
               platform: str | None = None) -> str:
    """A family's header block: ``emoji + styled family label`` and,
    underneath, the published title in plain text.

    The title stays plain on purpose — it carries the facts (the
    symbol, the mission name, the date) and must stay readable and
    searchable. ``platform`` is accepted for symmetry with
    :func:`divider_for`; the header itself is markup-free on every
    surface. Unknown kinds return the bare title.
    """
    try:
        meta = family_for(kind)
        title = str(title or "").strip()
        if meta is None:
            return title
        emoji, label, surface, _font = meta
        try:
            # The family's own header alphabet from design.py — the
            # house treatment for this surface, never a hand-picked
            # font that drifts from the rest of the product.
            styled = design.surface_header(surface, label)
        except Exception:  # noqa: BLE001 - fall back to the plain label
            styled = label
        head = f"{emoji} {styled}"
        return f"{head}\n{title}" if title else head
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(title or "")


def divider_for(kind: str | None = None,
                platform: str | None = None) -> str:
    """A family's divider line: the house rule on Telegram, a plain
    light rule on WhatsApp. The ``kind`` is accepted so call sites
    ask for their family's divider; every family shares the rule
    today, so the kind does not change the line."""
    try:
        if _platform_family(platform) == "whatsapp":
            return _WHATSAPP_DIVIDER
        return design.divider()
    except Exception:  # noqa: BLE001 - styling never eats a message
        return "─" * 24


def frame_push(kind: str | None, title: str, body: str,
               platform: str | None = None) -> str:
    """A pushed system output, framed: header + title + divider +
    body. The body rides verbatim — art frames facts, never
    rewrites them. Unknown kinds pass through as plain
    ``title + body``; empty input stays empty."""
    try:
        title = str(title or "").strip()
        body = str(body or "")
        if not title and not body.strip():
            return ""
        if family_for(kind) is None or style_intensity() == "plain":
            return f"{title}\n{body}" if title and body else (title or body)
        head = header_for(kind, title, platform)
        if style_intensity() == "light":
            return f"{head}\n{body}" if body.strip() else head
        div = divider_for(kind, platform)
        if body.strip():
            return f"{head}\n{div}\n{body}"
        return f"{head}\n{div}" if title else head
    except Exception:  # noqa: BLE001 - styling never eats a message
        title = str(title or "").strip()
        body = str(body or "")
        return f"{title}\n{body}" if title and body else (title or body)


def format_system_output(kind: str | None, title: str, body: str,
                         platform: str | None = None) -> str:
    """The one entry point for system outputs: the framed push for a
    known family, the plain ``title + body`` passthrough otherwise.

    Call sites pass the output's kind (the Notifier's producer kind
    or the adaptive kind), its title and its body, and the target
    platform when they know it. Never raises; never drops the body.
    """
    try:
        return frame_push(kind, title, body, platform)
    except Exception:  # noqa: BLE001 - styling never eats a message
        title = str(title or "").strip()
        body = str(body or "")
        return f"{title}\n{body}" if title and body else (title or body)

# ── copyable commands ────────────────────────────────────────────────
#
# Owner order 2026-12-11: when a system message tells you to type a
# command, that exact command must be copyable on its own — tap it,
# paste it into the keyboard — never "copy the whole message and
# pick the command out", never memorise-and-retype. Each command in
# a message is its OWN span, arguments and placeholders included
# (paste-then-edit), so a screen listing five commands carries five
# copyable spans.
#
# The markup is the house dialect's code span (`` `/cmd args` `` —
# the same span :func:`.typography.cmd` emits for authored text),
# because the send boundary already transcodes it per platform:
# Telegram bot AND userbot get a ``<code>`` entity (tap-to-copy in
# clients; entities are not bot-only, unlike inline keyboards),
# WhatsApp gets ```mono``` (long-press copy), Discord/web keep the
# markdown code span. Where the text reaching this layer is already
# Telegram HTML (control replies are converted before the gateway),
# the span is emitted as ``<code>`` directly, escaped. Plain
# surfaces (local console, SMS) get no markup at all — honest plain
# text beats backticks nobody can tap.
#
# Producers do NOT hand-mark strings. The gateway's send funnel
# calls :func:`mark_copyable_commands` for system sends (command
# replies, output-kind pushes, buttoned screens); plain Devon chat
# never reaches it. Already-marked spans (`` `…` ``, ```…```,
# ``<code>…</code>``, ``<pre>…</pre>``, links) are protected, so
# marking twice is a no-op.

#: Env opt-outs. Copyable commands default ON; the style intensity
#: defaults to full. (No per-chat settings surface exists for
#: presentation intensity — /style tunes Devon's reply profile, a
#: different thing — so env is the honest home today.)
_COPYABLE_ENV = "NM_COPYABLE_COMMANDS"
_INTENSITY_ENV = "NM_SYSTEM_STYLE"


def copyable_commands_enabled() -> bool:
    """False only when the owner turned copyable markup off
    (``NM_COPYABLE_COMMANDS=off``). Default on."""
    return os.environ.get(_COPYABLE_ENV, "").strip().lower() \
        not in ("0", "off", "false", "no")


def style_intensity() -> str:
    """``"full"`` (default) / ``"light"`` / ``"plain"`` — how much
    design system messages wear (``NM_SYSTEM_STYLE``). Plain drops
    frames/dividers/table fences; copyable commands stay (they are
    function, not decoration) unless separately turned off."""
    v = os.environ.get(_INTENSITY_ENV, "").strip().lower()
    return v if v in ("full", "light", "plain") else "full"


_PLAIN_PLATFORMS = frozenset(
    {"local", "console", "cli", "sms", "twilio", "plain"})

_KNOWN_COMMANDS_CACHE: frozenset[str] | None = None


def _known_commands() -> frozenset[str]:
    """Every registered command name, from the one registry.

    Lazy + cached: ``control`` is a big module and importing it at
    style-layer load would drag the command surface into every
    consumer. On any failure the set is empty and the scanner falls
    back to strong-context rules only — never a crash, never a
    guessed registry."""
    global _KNOWN_COMMANDS_CACHE
    if _KNOWN_COMMANDS_CACHE is None:
        try:
            from .control import CONTROL_COMMANDS, PUBLIC_COMMANDS
            _KNOWN_COMMANDS_CACHE = frozenset(
                {str(k).lower() for k in CONTROL_COMMANDS}
                | {str(k).lower() for k in PUBLIC_COMMANDS})
        except Exception:  # noqa: BLE001 - style never eats a message
            _KNOWN_COMMANDS_CACHE = frozenset()
    return _KNOWN_COMMANDS_CACHE


_PROVISION_WORDS_CACHE: frozenset[str] | None = None


def _provision_words() -> frozenset[str]:
    """Service/bundle words that are part of a ``/provision`` command.

    Lazy + cached, like :func:`_known_commands`: the provision
    registry's ids, aliases and bundle names (``huggingface``,
    ``hf``, ``desk``, …). A bare service word after /provision is
    the command's argument — ``say /provision huggingface`` must
    mark as ONE copyable span, not ``/provision`` with the service
    left outside it (the offer's whole command has to paste). The
    registry is the source of truth, so a new service is covered
    without touching this layer.
    """
    global _PROVISION_WORDS_CACHE
    if _PROVISION_WORDS_CACHE is None:
        try:
            from ...accounts.provisioning import (
                PROVISION_BUNDLES, PROVISION_REGISTRY)
            words: set[str] = set()
            for svc in PROVISION_REGISTRY.values():
                words.add(str(svc.id).lower())
                for alias in getattr(svc, "aliases", ()) or ():
                    words.add(str(alias).lower())
            for bundle in PROVISION_BUNDLES:
                words.add(str(bundle).lower())
            _PROVISION_WORDS_CACHE = frozenset(words)
        except Exception:  # noqa: BLE001 - style never eats a message
            _PROVISION_WORDS_CACHE = frozenset()
    return _PROVISION_WORDS_CACHE


#: Per-command argument vocabularies: command name → words that,
#: right after that command, are its argument rather than the
#: sentence resuming. Only commands whose arguments are bare plain
#: words (no underscore/hyphen/digit/shape to mark them arg-like)
#: need an entry here.
_COMMAND_ARG_WORDS: dict[str, Any] = {
    "provision": _provision_words,
}


#: Words that, right after a command, are almost always part of the
#: command (subcommands/verbs) rather than the sentence resuming.
_SUBCOMMAND_WORDS = frozenset({
    "add", "all", "approve", "balance", "begin", "board", "boards",
    "buy", "cancel", "check", "claim", "clear", "close", "config",
    "create", "daily", "delete", "deny", "edit", "errors", "feature",
    "freeze", "get", "help", "history", "info", "inventory", "join",
    "leaderboard", "leave", "list", "live", "menu", "new", "next",
    "now", "off", "on", "open", "pause", "pick", "play", "profile",
    "queue", "read", "refresh", "register", "remove", "reset",
    "resume", "run", "search", "sell", "send", "set", "settings",
    "shop", "show", "skip", "standings", "start", "stats", "status",
    "stop", "suggest", "themes", "theme", "tick", "top", "use",
    "view", "vote", "weekly",
})

#: Preceding words that mark a following /word as an instruction
#: ("try /menu", "type /game quiz on 9") even when the command is
#: not in this branch's registry (a sibling branch's command).
_INSTRUCTION_WORDS = frozenset({
    "try", "type", "use", "using", "run", "send", "tap", "see",
    "via", "with", "or", "and", "then", "reply", "answer",
})

_CMD_START = re.compile(r"/([a-z0-9][a-z0-9_-]*)(@[A-Za-z0-9_]+)?")

# Regions that must never be re-marked: authored code spans/fences,
# HTML code/pre/link elements, markdown links, bold spans (the
# Telegram converter escapes their content, so a backtick inside
# would print literally), and bare URLs.
_PROTECTED = re.compile(
    r"```.*?```"
    r"|`[^`\n]+`"
    r"|<code\b[^>]*>.*?</code>"
    r"|<pre\b[^>]*>.*?</pre>"
    r"|<a\b[^>]*>.*?</a>"
    r"|\[[^\]\n]+\]\([^)\n]+\)"
    r"|\*\*[^*\n]+\*\*"
    r"|https?://\S+",
    re.S | re.I)


def _protected_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _PROTECTED.finditer(text)]


def _in_spans(pos: int, spans: Sequence[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _line_context(text: str, pos: int) -> tuple[bool, str]:
    """(line-start-ish, preceding word) for a candidate at ``pos``.

    Line-start-ish means only indentation / bullets / frame art /
    a ``label —`` action-line head precede it on its line — the
    shapes usage lines and action lines take, where the rest of
    the line is the command (until a description delimiter)."""
    line_start = text.rfind("\n", 0, pos) + 1
    before = text[line_start:pos]
    stripped = before.strip(" \t•·-*┃│✫✧╭╰─━═")
    lineish = (not stripped
               or before.rstrip().endswith(
                   ("—", "–", ":", "→", ">", "|", "·")))
    words = re.findall(r"[A-Za-z]+", before)
    return lineish, (words[-1].lower() if words else "")


def _arg_like(token: str) -> bool:
    """True when a following token reads as a command argument, not
    as the sentence resuming: placeholders, brackets, @mentions,
    numbers, key=value, flags, underscored/dotted/digit-bearing
    ids, alternations, quoted strings, ellipsis tails."""
    t = token.strip()
    if not t:
        return False
    if t[0] in "<[{\"'“" or t.startswith(("@", "--", "&lt;")):
        return True
    if "=" in t or "|" in t or "_" in t or "…" in t:
        return True
    if any(ch.isdigit() for ch in t):
        return True
    if re.fullmatch(r"[a-z]+(?:-[a-z]+)+", t):  # hyphenated slug
        return True
    if re.fullmatch(r"[a-z]+\.[a-z.]+", t):  # dotted path games.chess
        return True
    if t.isupper() and len(t) > 1:  # ALL-CAPS placeholder-ish
        return True
    return False


def _is_command_arg_word(text: str, start: int, name_end: int,
                         token: str) -> bool:
    """True when ``token`` is a known argument word for the command
    beginning at ``start`` (see :data:`_COMMAND_ARG_WORDS`)."""
    name = text[start + 1:name_end].lower().split("@", 1)[0]
    loader = _COMMAND_ARG_WORDS.get(name)
    if loader is None:
        return False
    try:
        return token.lower() in loader()
    except Exception:  # noqa: BLE001 - marking never eats a message
        return False


def _command_end(text: str, start: int, name_end: int,
                 lineish: bool) -> int:
    """End offset of the command beginning at ``start``.

    The span covers the command AND its arguments/placeholders
    (``/gshop buy custom_sticker <what it should be>`` is one
    paste-then-edit unit) and stops where the description or the
    sentence resumes: a 2+-space column gap, `` — ``, `` | /next``
    alternatives, ``;``, a newline, or sentence punctuation.
    Inline in prose the extent is conservative — argument-shaped
    tokens and known subcommand words only — so "try /menu to go
    home" marks ``/menu``, not half the sentence."""
    i = name_end
    end = name_end
    n = len(text)
    prev_placeholder = False
    while i < n:
        # One gap of spaces (a tab or 2+ spaces is a column gap:
        # the description column in help/usage lines).
        j = i
        while j < n and text[j] == " ":
            j += 1
        if j == i or j >= n or text[j] == "\n":
            break
        if j - i >= 2 or "\t" in text[i:j]:
            break
        # Delimiters that end the command before the next token.
        rest = text[j:]
        if rest.startswith(("— ", "– ", "· ", ";", "(", ")",
                            "│", "┃", "║")):
            break
        if rest.startswith("| ") or rest == "|":
            break
        if rest.startswith("/"):
            break  # the next command in a list is its own span
        # One token; bracketed placeholders may contain spaces.
        k = j
        if text[k] in "<[{":
            close = {"<": ">", "[": "]", "{": "}"}[text[k]]
            depth = 0
            while k < n and text[k] != "\n":
                if text[k] == text[j]:
                    depth += 1
                elif text[k] == close:
                    depth -= 1
                    if depth == 0:
                        k += 1
                        break
                k += 1
            token = text[j:k]
        else:
            while k < n and text[k] not in " \t\n":
                k += 1
            token = text[j:k]
        # Sentence punctuation glued to the token is not part of
        # the command; it also ends the extent.
        trimmed = token.rstrip(".,!?:;\"'”’)]}")
        # A placeholder's own closing bracket is part of it, and
        # an already-escaped placeholder (&lt;thing&gt;) must not
        # lose its entity semicolon to punctuation trimming.
        if (token[:1] in "<[{" or token.endswith("&gt;")) \
                and trimmed != token:
            trimmed = token
        if not trimmed:
            break
        punct_end = trimmed != token
        if prev_placeholder and not _arg_like(trimmed):
            # A placeholder is the terminal argument; the word
            # after it is the sentence resuming ("… <thing> now").
            break
        if lineish:
            include = True
        elif _arg_like(trimmed) or trimmed.lower() in _SUBCOMMAND_WORDS:
            include = True
        elif _is_command_arg_word(text, start, name_end, trimmed):
            # A per-command argument word (a /provision service id:
            # "huggingface" after /provision is the command's
            # argument, not the sentence resuming).
            include = True
        elif trimmed[:1].isupper() and trimmed[1:2].islower():
            # A capitalised argument (a theme/name: /party theme
            # Afrobeats) — one word, then re-judge the next.
            include = True
        else:
            # Plain prose word: include only when what follows it
            # is argument-shaped (buy → custom_sticker <…>) or it
            # closes the line/sentence (… /party themes.).
            after = text[j + len(trimmed):]
            nxt = after.strip().split(" ", 1)[0] if after.strip() else ""
            # A plain word closing the command before a column
            # gap / line end is its last argument (/stop telegram
            # followed by the description column).
            closes = after.startswith(("  ", "\t"))
            include = bool(punct_end or closes or not nxt
                           or _arg_like(nxt.rstrip(".,!?:;\"'”’)]}"))
                           or nxt.lower() in _SUBCOMMAND_WORDS)
            if include and closes:
                pass
            elif include and not punct_end and nxt:
                # It is a bridge word to an argument; keep it, but
                # only one such bridge in a row is judged by the
                # next loop iteration on its own merits.
                pass
            elif include and nxt and not punct_end:
                include = False
        if not include:
            break
        end = j + len(trimmed)
        i = end
        prev_placeholder = trimmed[:1] in "<[{" \
            or trimmed.startswith("&lt;")
        if punct_end:
            break
    return end


def find_copyable_commands(
        text: str) -> list[tuple[int, int, str]]:
    """Every command span in ``text``: ``(start, end, command)``.

    A candidate ``/word`` counts when it is a registered command,
    or sits in an instruction context (line-start usage shape,
    action-line head, "try/type/use …"). File paths (``/home/x``),
    URL paths, dates and fractions never count: a slash glued to a
    word character, or a second slash right after the name, is not
    a command. Already-marked regions are skipped. Pure; never
    raises."""
    try:
        body = str(text or "")
        if "/" not in body:
            return []
        known = _known_commands()
        protected = _protected_spans(body)
        spans: list[tuple[int, int, str]] = []
        pos = 0
        while pos < len(body):
            m = _CMD_START.search(body, pos)
            if m is None:
                break
            start, name_end = m.start(), m.end()
            pos = name_end
            if _in_spans(start, protected):
                continue
            if spans and start < spans[-1][1]:
                continue
            # Glued to a word / another slash / an email-ish local
            # part: a path or URL segment, not a command.
            if start > 0 and (body[start - 1].isalnum()
                              or body[start - 1] in "/@._-"):
                continue
            # /home/user — a second slash makes it a path.
            if name_end < len(body) and body[name_end] == "/":
                continue
            name = m.group(1).lower()
            if not any(ch.isalpha() for ch in name) \
                    and name not in known:
                continue  # a bare number is not a command
            lineish, prev_word = _line_context(body, start)
            if name not in known and not (
                    lineish or prev_word in _INSTRUCTION_WORDS):
                continue
            end = _command_end(body, start, name_end, lineish)
            spans.append((start, end, body[start:end]))
            pos = end
        return spans
    except Exception:  # noqa: BLE001 - marking never eats a message
        return []


def _escape_html_span(span: str) -> str:
    """Escape a command for an HTML ``<code>`` element without
    double-escaping placeholders an upstream layer already escaped
    (``&lt;artist&gt;`` stays exactly that)."""
    out = re.sub(r"&(?!(?:lt|gt|amp|quot|#\d+);)", "&amp;", span)
    return out.replace("<", "&lt;").replace(">", "&gt;")


def copyable_command(command: str, platform: str | None = None,
                     parse_mode: str = "") -> str:
    """One command, marked copyable for ``platform``.

    Telegram (bot or userbot) and any HTML-parse send: ``<code>``.
    WhatsApp / Discord / web / neutral canonical: the house code
    span the send boundary transcodes (WhatsApp ```mono```).
    Local/SMS: the bare command, honestly plain. Idempotent: an
    already-wrapped command stays wrapped once."""
    try:
        cmd = str(command or "").strip()
        if not cmd:
            return ""
        if cmd.startswith("`") and cmd.endswith("`") \
                and len(cmd) > 2:
            return cmd
        if cmd.lower().startswith("<code>") \
                and cmd.lower().endswith("</code>"):
            return cmd
        if not cmd.startswith("/"):
            cmd = "/" + cmd
        p = (platform or "").strip().lower()
        if p in _PLAIN_PLATFORMS:
            return cmd
        if str(parse_mode or "").strip().upper() == "HTML" \
                or p.startswith("telegram") or p in ("tg", "tgbot"):
            return f"<code>{_escape_html_span(cmd)}</code>"
        return f"`{cmd}`"
    except Exception:  # noqa: BLE001
        return str(command or "")


def mark_copyable_commands(text: str, platform: str | None = None,
                           parse_mode: str = "") -> str:
    """``text`` with every command it mentions marked copyable,
    each command its own span. Idempotent, never raises, and a
    no-op on plain surfaces or when the owner turned it off.

    ``parse_mode="HTML"`` (or HTML already in the text on a
    Telegram surface) emits ``<code>`` spans; otherwise the house
    code span, which the send boundary transcodes per platform."""
    try:
        body = str(text or "")
        if not body or "/" not in body \
                or not copyable_commands_enabled():
            return body
        p = (platform or "").strip().lower()
        if p in _PLAIN_PLATFORMS:
            return body
        spans = find_copyable_commands(body)
        if not spans:
            return body
        html = str(parse_mode or "").strip().upper() == "HTML" or (
            (p.startswith("telegram") or p in ("tg", "tgbot"))
            and re.search(r"<(?:b|i|code|pre|a|u|s|blockquote)[\s>]",
                          body, re.I))
        out: list[str] = []
        last = 0
        for start, end, cmd in spans:
            out.append(body[last:start])
            if html:
                out.append(f"<code>{_escape_html_span(cmd)}</code>")
            else:
                out.append(f"`{cmd}`")
            last = end
        out.append(body[last:])
        return "".join(out)
    except Exception:  # noqa: BLE001 - marking never eats a message
        return str(text or "")


# ── dynamic designed rendering ───────────────────────────────────────
#
# The frame above (header + divider + body) is the floor. These are
# the shared primitives system screens compose with: tables whose
# columns size themselves from the data, panels framed to their
# content, divider line-art in several weights, per-family emoji
# sets. Dynamic = layout follows content and platform, never one
# static template stamped everywhere; where a platform cannot hold
# alignment (proportional plain text), the table degrades to
# labelled rows instead of pretending columns line up.

#: Per-family emoji sets — the header glyph plus the supporting
#: cast a screen in that family may draw from.
FAMILY_EMOJI: dict[str, tuple[str, ...]] = {
    "briefing": ("🗞", "☀️", "📌", "🕐"),
    "watcher": ("👁", "🔔", "🎯", "⏰"),
    "mission": ("📋", "🎯", "🚀", "✅"),
    "finance": ("💰", "📈", "📉", "🪙"),
    "trading": ("📈", "📉", "💹", "🎯"),
    "health": ("❤️", "🏃", "😴", "💧"),
    "research": ("🔍", "📚", "🧪", "💡"),
    "system": ("⚙️", "🛠", "📡", "🔋"),
    "workflow": ("🔧", "🔁", "⏳", "✅"),
    "media": ("📚", "🎬", "🎵", "✨"),
    "book": ("📕", "✍️", "📖", "🔖"),
    "books": ("📚", "📖", "🔖", "✨"),
    "library": ("🏛", "📚", "🗂", "🔖"),
    "novel": ("📚", "✍️", "🌙", "🔖"),
    "game": ("🎮", "🏆", "🎲", "⚔️"),
    "music-ask": ("🎵", "🎧", "💿", "🎤"),
    "travel": ("✈️", "🗺", "🧳", "📍"),
    "scheduled": ("🗓", "⏰", "🔁", "📌"),
    "memory": ("🧠", "💭", "🔖", "✨"),
    "motivation": ("✨", "🔥", "🌱", "💪"),
    "partner": ("🎯", "🤝", "💬", "✨"),
    "search": ("🔍", "🌐", "📌", "💡"),
    "update": ("🔄", "🆕", "⚙️", "✅"),
    "proposal": ("📋", "💡", "🗳", "✅"),
    "commitment": ("🤝", "📌", "⏰", "✅"),
    "monitor": ("📡", "👁", "🔔", "📊"),
}

#: Divider line-art, lightest to heaviest. ``sparkle`` is the
#: house menu rhythm; ``ascii`` survives every surface.
DIVIDER_STYLES: dict[str, str] = {
    "light": "─",
    "heavy": "━",
    "double": "═",
    "dotted": "┈",
    "sparkle": "✫",
    "star": "✦",
    "wave": "∿",
    "ascii": "-",
}

#: Frame border sets: (top-left, top, top-right, side,
#: bottom-left, bottom, bottom-right).
FRAME_STYLES: dict[str, tuple[str, str, str, str, str, str, str]] = {
    "rounded": ("╭", "─", "╮", "│", "╰", "─", "╯"),
    "heavy": ("┏", "━", "┓", "┃", "┗", "━", "┛"),
    "double": ("╔", "═", "╗", "║", "╚", "═", "╝"),
    "light": ("┌", "─", "┐", "│", "└", "─", "┘"),
    "ascii": ("+", "-", "+", "|", "+", "-", "+"),
}


def emoji_for(kind: str | None, index: int = 0) -> str:
    """A family's emoji (``index`` picks from its set, wrapping).
    Unknown kinds get the generic notice glyph."""
    try:
        key = (kind or "").strip().lower()
        cast = FAMILY_EMOJI.get(key)
        if cast:
            return cast[index % len(cast)]
        meta = family_for(kind)
        return meta[0] if meta else _GENERIC[0]
    except Exception:  # noqa: BLE001
        return _GENERIC[0]


def divider_line(style: str = "heavy", width: int = 24,
                 platform: str | None = None) -> str:
    """One divider of ``style`` art, ``width`` cells wide. WhatsApp
    gets the light rule whatever was asked (the heavy rule renders
    unevenly there); plain intensity gets the light rule too."""
    try:
        if _platform_family(platform) == "whatsapp" \
                or style_intensity() == "plain":
            style = "light"
        glyph = DIVIDER_STYLES.get(style, DIVIDER_STYLES["heavy"])
        return glyph * max(1, int(width))
    except Exception:  # noqa: BLE001
        return "─" * 24


def display_width(text: Any) -> int:
    """Terminal-cell width of ``text``: East-Asian wide/fullwidth
    and emoji count 2, combining marks and variation selectors 0,
    everything else 1. The classic table breakage is counting
    code points; this counts cells."""
    width = 0
    for ch in str(text or ""):
        if unicodedata.combining(ch) or ch in ("️", "‍"):
            continue
        if unicodedata.east_asian_width(ch) in ("W", "F") \
                or ord(ch) >= 0x1F000 \
                or 0x2600 <= ord(ch) <= 0x27BF:
            width += 2
        else:
            width += 1
    return width


def _pad(text: str, width: int, align: str) -> str:
    gap = max(0, width - display_width(text))
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def _table_lines(headers: Sequence[Any], rows: Sequence[Sequence[Any]],
                 aligns: Sequence[str] | None) -> list[str]:
    heads = [str(h) for h in headers]
    data = [[str(c) for c in row] for row in rows]
    ncols = len(heads)
    widths = [display_width(h) for h in heads]
    for row in data:
        for i in range(min(ncols, len(row))):
            widths[i] = max(widths[i], display_width(row[i]))
    aligns = list(aligns or [])
    while len(aligns) < ncols:
        aligns.append("left")

    def render(cells: Sequence[str]) -> str:
        padded = list(cells) + [""] * (ncols - len(cells))
        return "  ".join(
            _pad(padded[i], widths[i], aligns[i])
            for i in range(ncols)).rstrip()

    lines = [render(heads),
             "  ".join("─" * w for w in widths)]
    lines += [render(row) for row in data]
    return lines


def render_table(headers: Sequence[Any],
                 rows: Sequence[Sequence[Any]], *,
                 platform: str | None = None,
                 aligns: Sequence[str] | None = None,
                 title: str = "") -> str:
    """Tabular data as an aligned table, sized from the data.

    Telegram/WhatsApp/Discord/web: the aligned block rides a
    monospace fence (``<pre>`` / ```mono``` / markdown fence via
    the send boundary) so columns actually hold. A cell carrying a
    command is the exception: fencing would swallow its copy span,
    so such a table renders unfenced with the command marked
    copyable and alignment best-effort — copyability wins over
    perfect columns, and the choice is visible in the output.
    Plain surfaces (local/SMS) and plain intensity: labelled rows
    (``Header: value``), which read correctly in proportional
    text where columns would lie. Never raises."""
    try:
        heads = [str(h) for h in (headers or [])]
        data = [[str(c) for c in row] for row in (rows or [])]
        if not heads:
            return ""
        p = (platform or "").strip().lower()
        head = f"{title}\n" if title else ""
        if p in _PLAIN_PLATFORMS or style_intensity() == "plain":
            blocks = []
            for row in data:
                cells = list(row) + [""] * (len(heads) - len(row))
                blocks.append("\n".join(
                    f"{heads[i]}: {cells[i]}"
                    for i in range(len(heads)) if cells[i] != ""))
            return head + "\n\n".join(b for b in blocks if b)
        lines = _table_lines(heads, data, aligns)
        body = "\n".join(lines)
        if find_copyable_commands(body):
            return head + mark_copyable_commands(body, platform)
        if style_intensity() == "light":
            return head + body
        return head + "```\n" + body + "\n```"
    except Exception:  # noqa: BLE001 - a table never eats its data
        try:
            return "\n".join(
                " · ".join(str(c) for c in row) for row in rows)
        except Exception:  # noqa: BLE001
            return ""


def render_table_pages(headers: Sequence[Any],
                       rows: Sequence[Sequence[Any]], *,
                       platform: str | None = None,
                       aligns: Sequence[str] | None = None,
                       title: str = "",
                       page_rows: int = 20,
                       see_rest: str = "") -> list[str]:
    """A long table as pages of ``page_rows`` data rows, each page
    a complete table (header repeated) with an honest marker —
    ``… 37 more rows · page 1/3`` plus ``see_rest`` (the command
    or button hint that shows the rest) when given. Pagination is
    presentation, not a cap: every row is on some page."""
    try:
        data = [list(row) for row in (rows or [])]
        per = max(1, int(page_rows))
        pages = [data[i:i + per] for i in range(0, len(data), per)] \
            or [[]]
        out: list[str] = []
        for idx, page in enumerate(pages):
            text = render_table(headers, page, platform=platform,
                                aligns=aligns, title=title)
            if len(pages) > 1:
                remaining = len(data) - (idx + 1) * per
                marker = f"page {idx + 1}/{len(pages)}"
                if remaining > 0:
                    marker = f"… {remaining} more rows · {marker}"
                if see_rest:
                    marker += f" · {see_rest}"
                text = text + "\n" + marker
            out.append(text)
        return out
    except Exception:  # noqa: BLE001
        return [render_table(headers, rows, platform=platform,
                             aligns=aligns, title=title)]


def frame_panel(title: str, body: str, *,
                kind: str | None = None,
                platform: str | None = None,
                style: str = "rounded") -> str:
    """A panel framed to its content: border sized from the
    longest line, title riding the top border with the family's
    emoji. Content wider than a chat bubble (~44 cells) or plain
    intensity degrades to header + divider + body — a frame that
    would wrap mid-border is worse than no frame, and the body is
    never truncated to fit the art. Commands inside stay
    individually copyable (marking composes with the frame)."""
    try:
        text = str(body or "")
        title = str(title or "").strip()
        lines = text.splitlines() or [""]
        width = max((display_width(ln) for ln in lines), default=0)
        if style_intensity() == "plain" or width > 44:
            head = header_for(kind, title, platform) if kind \
                else title
            parts = [p for p in (head, divider_line(
                "light" if style_intensity() != "full" else "heavy",
                min(32, max(12, width)), platform), text) if p]
            return mark_copyable_commands("\n".join(parts), platform)
        if _platform_family(platform) == "whatsapp" \
                and style in ("heavy", "double"):
            style = "rounded"
        tl, top, tr, side, bl, bottom, br = FRAME_STYLES.get(
            style, FRAME_STYLES["rounded"])
        label = f" {emoji_for(kind)} {title} " if title else ""
        inner = max(width, display_width(label) + 2)
        top_line = tl + top + label \
            + top * max(0, inner + 1 - display_width(label)) + tr \
            if label else tl + top * (inner + 2) + tr
        framed = [top_line]
        framed += [f"{side} {_pad(ln, inner, 'left')} {side}"
                   for ln in lines]
        framed.append(bl + bottom * (inner + 2) + br)
        return mark_copyable_commands("\n".join(framed), platform)
    except Exception:  # noqa: BLE001 - art never breaks a message
        return str(body or "")
