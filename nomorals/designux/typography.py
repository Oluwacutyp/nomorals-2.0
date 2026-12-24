"""Unicode typography engine (Wave 32, design/UX department).

Standalone, stdlib-only.  Presentation only: anything a reader must
type back (commands, URLs, mentions, code, pick tokens) is protected
by :func:`style_text` and never styled.  Every alphabet is generated
from its Unicode block bases and checked with ``unicodedata`` so
reserved holes are skipped (exception glyphs from Letterlike Symbols
are recorded explicitly), mirroring the house rule in
``social/chat/text_styles.py`` without importing it (this department
stands alone and can be lifted out whole).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

__all__ = [
    "FontSpec", "FONTS", "font_names", "apply_font", "plain",
    "coverage", "readability", "style_text", "display_width",
    "wrap_display", "styled_ratio", "PROTECTED_RE",
]


def _assigned(cp: int) -> bool:
    return bool(unicodedata.name(chr(cp), ""))


def _math(upper: int, lower: int, digits: int = 0,
          exc: dict[str, str] | None = None) -> dict[str, str]:
    t = dict(exc or {})
    for i in range(26):
        for src, base in ((chr(65 + i), upper), (chr(97 + i), lower)):
            if src not in t and _assigned(base + i):
                t[src] = chr(base + i)
    if digits:
        for i in range(10):
            t[str(i)] = chr(digits + i)
    return t


def _enclosed(upper: int, lower: int | None,
              digits: dict[str, str]) -> dict[str, str]:
    t: dict[str, str] = {}
    for i in range(26):
        t[chr(65 + i)] = chr(upper + i)
        t[chr(97 + i)] = chr((lower if lower is not None else upper) + i)
    t.update(digits)
    return t


_SMALLCAPS = dict(zip("abcdefghijklmnopqrstuvwxyz",
                      "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))
_SUPER = {**dict(zip("abcdefghijklmnopqrstuvwxyz",
                     "ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖ𐞥ʳˢᵗᵘᵛʷˣʸᶻ")),
          **{str(i): c for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")}}
_SUB = {**{c: s for c, s in zip("aeoxhklmnpst", "ₐₑₒₓₕₖₗₘₙₚₛₜ")},
        **{str(i): c for i, c in enumerate("₀₁₂₃₄₅₆₇₈₉")}}
_FULL = {chr(c): chr(0xFF01 + c - 0x21) for c in range(0x21, 0x7F)}
_FULL[" "] = "　"


@dataclass(frozen=True)
class FontSpec:
    name: str
    table: dict[str, str]
    role: str            # display|body|accent|numeric|playful
    readability: float   # 0..1 prior; measured factors adjust it
    screen_reader: str   # good|mixed|poor — styled maths is often read letterwise

    @property
    def has_digits(self) -> bool:
        return all(str(i) in self.table for i in range(10))


def _spec(name, table, role, read, sr="mixed"):
    return FontSpec(name, table, role, read, sr)


FONTS: dict[str, FontSpec] = {s.name: s for s in [
    _spec("serif_bold", _math(0x1D400, 0x1D41A, 0x1D7CE), "display", .92),
    _spec("serif_italic", _math(0x1D434, 0x1D44E, 0, {"h": "ℎ"}), "body", .88),
    _spec("serif_bold_italic", _math(0x1D468, 0x1D482), "display", .85),
    _spec("sans", _math(0x1D5A0, 0x1D5BA, 0x1D7E2), "body", .95),
    _spec("sans_bold", _math(0x1D5D4, 0x1D5EE, 0x1D7EC), "display", .93),
    _spec("sans_italic", _math(0x1D608, 0x1D622), "body", .90),
    _spec("sans_bold_italic", _math(0x1D63C, 0x1D656), "display", .87),
    _spec("monospace", _math(0x1D670, 0x1D68A, 0x1D7F6), "numeric", .90),
    _spec("double_struck", _math(0x1D538, 0x1D552, 0x1D7D8,
          {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}),
          "display", .80),
    _spec("script", _math(0x1D49C, 0x1D4B6, 0,
          {"B": "ℬ", "E": "ℰ", "F": "ℱ", "H": "ℋ", "I": "ℐ", "L": "ℒ",
           "M": "ℳ", "R": "ℛ", "e": "ℯ", "g": "ℊ", "o": "ℴ"}), "accent", .68),
    _spec("script_bold", _math(0x1D4D0, 0x1D4EA), "accent", .70),
    _spec("fraktur", _math(0x1D504, 0x1D51E, 0,
          {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"}), "accent", .62),
    _spec("fraktur_bold", _math(0x1D56C, 0x1D586), "display", .60),
    _spec("circled", _enclosed(0x24B6, 0x24D0,
          {"0": "⓪", **{str(i): chr(0x2460 + i - 1) for i in range(1, 10)}}),
          "playful", .78),
    _spec("negative_circled", _enclosed(0x1F150, None,
          {str(i): chr(0x2776 + i - 1) if i else "⓿" for i in range(10)}),
          "playful", .72),
    _spec("squared", _enclosed(0x1F130, None, {}), "playful", .70),
    _spec("negative_squared", _enclosed(0x1F170, None, {}), "playful", .66),
    _spec("fullwidth", _FULL, "display", .84),
    _spec("smallcaps", {**_SMALLCAPS,
          **{c.upper(): v for c, v in _SMALLCAPS.items()}}, "body", .86),
    _spec("superscript", _SUPER, "accent", .55, "poor"),
    _spec("subscript", _SUB, "accent", .50, "poor"),
    _spec("plain", {}, "body", 1.0, "good"),
]}


def font_names(role: str | None = None) -> list[str]:
    return sorted(n for n, s in FONTS.items()
                  if role is None or s.role == role)


def apply_font(text: str, font: str) -> str:
    """Style ``text``; unknown font / any failure returns it unchanged
    (styling never eats a message)."""
    try:
        table = FONTS[font].table
        return "".join(table.get(ch, ch) for ch in str(text or ""))
    except Exception:  # noqa: BLE001
        return str(text or "")


_REVERSE: dict[str, str] | None = None


def plain(text: str) -> str:
    """Invert any font here back to ASCII (NFKC first, then tables).
    ASCII-valued glyphs are never inversion entries, so plain text
    is never corrupted."""
    global _REVERSE
    if _REVERSE is None:
        rev: dict[str, str] = {}
        for spec in FONTS.values():
            for src, dst in spec.table.items():
                if not dst.isascii():
                    rev.setdefault(dst, src)
        _REVERSE = rev
    norm = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(_REVERSE.get(ch, ch) for ch in norm)


def coverage(text: str, font: str) -> float:
    """Fraction of alphanumeric chars the font can actually render."""
    chars = [c for c in str(text or "") if c.isalnum()]
    if not chars or font not in FONTS:
        return 1.0 if not chars else 0.0
    table = FONTS[font].table
    return sum(c in table for c in chars) / len(chars)


def readability(text: str, font: str) -> float:
    """0..1: font prior x coverage, penalised for long styled runs
    (a styled header is delight; a styled paragraph is a wall)."""
    spec = FONTS.get(font)
    if spec is None:
        return 0.0
    words = len(str(text or "").split())
    length_penalty = 1.0 if words <= 6 else max(0.45, 1.0 - (words - 6) * 0.02)
    return round(spec.readability * (0.5 + 0.5 * coverage(text, font))
                 * length_penalty, 4)


#: Tokens that must stay byte-identical: URLs, commands, mentions,
#: hashtags, code spans, emails, ids/numbers-with-units typed back.
PROTECTED_RE = re.compile(
    r"(https?://\S+|www\.\S+|`[^`]+`|[/.][A-Za-z][\w-]*|@[\w.]+|#\w+"
    r"|[\w.+-]+@[\w-]+\.[\w.]+|\b[A-Z]{2,}-\d+\b)")


def style_text(text: str, font: str, *, protect: bool = True) -> str:
    """Style prose, leave protected tokens untouched."""
    text = str(text or "")
    if not protect or font == "plain":
        return apply_font(text, font)
    out, pos = [], 0
    for m in PROTECTED_RE.finditer(text):
        out.append(apply_font(text[pos:m.start()], font))
        out.append(m.group(0))
        pos = m.end()
    out.append(apply_font(text[pos:], font))
    return "".join(out)


def display_width(text: str) -> int:
    """Terminal/chat column width: wide=2, combining/ZWJ=0, else 1."""
    w = 0
    for ch in str(text or ""):
        if unicodedata.combining(ch) or ch in "‍️":
            continue
        w += 2 if unicodedata.east_asian_width(ch) in "WF" else 1
    return w


def wrap_display(text: str, width: int = 36) -> list[str]:
    """Word-wrap by display width; a word longer than width is kept
    whole (never truncated — truncation loses meaning)."""
    width = max(4, int(width))
    lines: list[str] = []
    for para in str(text or "").split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}".strip()
            if cur and display_width(cand) > width:
                lines.append(cur)
                cur = word
            else:
                cur = cand
        lines.append(cur)
    return lines


def styled_ratio(text: str) -> float:
    """Fraction of letters that are styled (non-ASCII alphabetic)."""
    letters = [c for c in str(text or "") if c.isalpha()]
    if not letters:
        return 0.0
    return sum(not c.isascii() for c in letters) / len(letters)
