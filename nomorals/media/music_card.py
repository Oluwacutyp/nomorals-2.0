"""The peacethefirst music engine card — TEXT ART, not an image.

A /play download lands WITH the audio in one message, dressed in the
message text itself: the card is cool design art in text and
emoticons/kaomoji — a header, dividers, the title in fullwidth flash,
the artist line, a kaomoji — headed ``Peacethefirst music engine 💥``.

(Owner correction 2026-11-30: "card" meant text art in the message,
never an image. The v1/v2 image card — ``render_music_card`` /
``render_music_thumb`` and the thumbnail plumbing — was the wrong
read and is gone; this module is the card now.)

``render_music_text_card`` returns a plain string: no platform-only
markup, so it reads on Telegram and WhatsApp alike. Pure text,
deterministic, never raises.
"""

from __future__ import annotations

BRAND_LINE = "Peacethefirst music engine"

__all__ = ["BRAND_LINE", "render_music_text_card", "to_fullwidth"]

_DIVIDER = "✦•┈๑⋅⋯ ⋯⋅๑┈•✦"
_KAOMOJI = "(^～^;ゞ"
_TITLE_MAX = 48

_FULLWIDTH_OFFSETS = (
    ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0xFF21),
    ("abcdefghijklmnopqrstuvwxyz", 0xFF41),
    ("0123456789", 0xFF10),
)
_FULLWIDTH_PUNCT = {
    "!": "！", "?": "？", "'": "＇", "-": "－", "&": "＆",
    ".": "．", ",": "，", ":": "：", "(": "（", ")": "）",
}


def to_fullwidth(text: str) -> str:
    """ASCII letters/digits/punctuation → their fullwidth forms.

    Spaces and everything already non-ASCII pass through untouched,
    so a title keeps its shape and only its Latin core goes flash.
    """
    out: list[str] = []
    for ch in text or "":
        if ch in _FULLWIDTH_PUNCT:
            out.append(_FULLWIDTH_PUNCT[ch])
            continue
        mapped = False
        for chars, base in _FULLWIDTH_OFFSETS:
            if ch in chars:
                out.append(chr(base + chars.index(ch)))
                mapped = True
                break
        if not mapped:
            out.append(ch)
    return "".join(out)


def render_music_text_card(title: str, artist: str) -> str:
    """The text-art card for one delivered song → the dressed text.

    Header, dividers, the title in fullwidth flash, the artist line,
    a kaomoji. An empty title falls back to "audio"; an empty artist
    drops the artist line. The block is short by design (~200 chars)
    so it fits the 1024-char media-caption cap with room for the
    source/licence lines the send sites append after it.
    """
    name = (title or "").strip() or "audio"
    if len(name) > _TITLE_MAX:
        name = name[:_TITLE_MAX - 1] + "…"
    lines = [
        _DIVIDER,
        f"💥 {BRAND_LINE} 💥",
        _DIVIDER,
        f"♪ {to_fullwidth(name)}",
    ]
    who = (artist or "").strip()
    if who:
        lines.append(f"✧ {who}")
    lines.append(f"{_KAOMOJI} ♪")
    return "\n".join(lines)
