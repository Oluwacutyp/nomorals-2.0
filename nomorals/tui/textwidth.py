"""TUI textwidth department: terminal cell measurement.

Display-width-correct layout primitives: wide CJK/emoji = 2
cells, combining marks / variation selectors / ZWJ sequences
add no extra cells, ANSI escape sequences and control characters
measure zero, tabs advance to the next tab stop. Every wrap,
truncate and cursor computation in the model goes through here,
so the text owners paste most (CJK, emoji, coloured output)
never breaks the frame.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = [
    "char_width", "display_width", "strip_ansi", "truncate_display",
    "wrap_paragraph",
]

_ANSI_RE = re.compile(
    r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|[@-Z\\-_])")
_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d", "\ufeff"}


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences (colour, hyperlinks, modes)."""
    return _ANSI_RE.sub("", text or "")


def char_width(char: str, column: int = 0) -> int:
    """Terminal cells for one character at ``column``.

    Control characters and zero-width joiners/selectors are 0;
    tab advances to the next multiple-of-8 stop; wide/fullwidth
    is 2; everything else printable is 1.
    """
    if not char:
        return 0
    if char == "\t":
        return 8 - (column % 8)
    if char in _ZERO_WIDTH or unicodedata.combining(char):
        return 0
    if unicodedata.category(char) in ("Cc", "Cf", "Mn", "Me"):
        return 0
    if unicodedata.east_asian_width(char) in ("W", "F"):
        return 2
    return 1


def display_width(text: str) -> int:
    """Terminal cell width of ``text`` (ANSI/control aware).

    A ZWJ emoji sequence (``👨‍👩‍👧``) renders as one glyph: the
    joiner and every codepoint it joins add no cells beyond the
    first. ``len()`` layout breaks on exactly this text.
    """
    plain = strip_ansi(text or "")
    width = 0
    joined = False
    for char in plain:
        if char == "\u200d":
            joined = True
            continue
        if joined:
            # Part of the previous glyph (emoji ZWJ sequence);
            # variation selectors after it are zero-width anyway.
            if unicodedata.category(char) not in ("Mn", "Me") \
                    and char not in _ZERO_WIDTH:
                joined = False
            continue
        width += char_width(char, width)
    return width


def truncate_display(text: str, width: int) -> str:
    """Truncate to at most ``width`` terminal cells.

    Never splits a wide char across the boundary; ANSI sequences
    ride along without consuming cells.
    """
    if width <= 0:
        return ""
    if display_width(text) <= width:
        return text
    out: list[str] = []
    used = 0
    pos = 0
    plain = text
    while pos < len(plain):
        match = _ANSI_RE.match(plain, pos)
        if match:
            out.append(match.group(0))
            pos = match.end()
            continue
        char = plain[pos]
        cells = char_width(char, used)
        if used + cells > width:
            break
        out.append(char)
        used += cells
        pos += 1
    return "".join(out)


def wrap_paragraph(paragraph: str, width: int) -> list[str]:
    """Wrap one paragraph to ``width`` cells, preferring word breaks."""
    width = max(1, int(width))
    rows: list[str] = []
    rest = paragraph
    while display_width(rest) > width:
        cut, used = 0, 0
        for index, char in enumerate(rest):
            cells = char_width(char, used)
            if used + cells > width:
                break
            used += cells
            cut = index + 1
        if cut <= 0:
            cut = 1
        space = rest.rfind(" ", 0, cut)
        if space > 0:
            rows.append(rest[:space])
            rest = rest[space:].lstrip()
        else:
            rows.append(rest[:cut])
            rest = rest[cut:].lstrip()
    rows.append(rest)
    return rows


# Back-compat private name the model historically used.
_wrap_paragraph = wrap_paragraph
