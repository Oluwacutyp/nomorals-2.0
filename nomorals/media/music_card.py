"""The Devon music engine card — TEXT ART, not an image.

A /play download lands WITH the audio in one message, dressed in the
message text itself: the card is cool design art in text and
emoticons/kaomoji — a header, dividers, the title in fullwidth flash,
the artist line, a kaomoji — headed ``Devon music engine 💥``.

(Owner correction 2026-11-30: "card" meant text art in the message,
never an image. The v1/v2 image card — ``render_music_card`` /
``render_music_thumb`` and the thumbnail plumbing — was the wrong
read and is gone; this module is the card now.)

(Owner rename 2026-12-01: the header is "Devon music engine", not
"Peacethefirst music engine". The FOOTER stays "Powered by
peacethefirst" exactly — that mark is the house stamp, unchanged.)

``render_music_text_card`` returns a plain string: no platform-only
markup, so it reads on Telegram and WhatsApp alike. Pure text,
deterministic, never raises.

Two compositions ride on the card:

* ``render_music_caption`` — a delivered song's media caption: the
  card + the caller's extra lines (version hint, source note) + the
  house footer. Media captions are never gateway-stamped, so the
  caption carries the footer itself.
* ``render_music_stage`` — a status message (attempting sources,
  downloading, fetching a version): the card + one stage line, so
  every stage of a play shows the design, never plain text.

The card is one rung of the message design system
(``social.chat.design``): the header is the settled double-struck
header, the title and artist are names in script, the divider is
the house divider. The stage/extra lines stay plain — they are
diagnostics and instructions, and they must read.
"""

from __future__ import annotations

from ..core.branding import BRAND_TEXT
from ..core.limits import register_cap

BRAND_LINE = "Devon music engine"

__all__ = [
    "BRAND_LINE",
    "render_music_text_card",
    "render_music_caption",
    "render_music_stage",
    "to_fullwidth",
]

#: The house divider lives in the design system now
#: (``social.chat.design.divider``) — the card asks for it per
#: render, so the rule has exactly one home.
_KAOMOJI = "(^～^;ゞ"
#: Chars of a music-card title. Registered cap (slice 24);
#: 0 = unlimited (the whole title shown).
_TITLE_MAX = register_cap(
    "NM_MEDIA_MUSIC_CARD_TITLE_MAX", 48, area="media",
    what="most chars of a music-card title (0 = unlimited)",
)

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

    Header, dividers, the title as a name in script with music
    notes, the artist line, a kaomoji, a closing divider. An empty
    title falls back to "audio"; an empty artist drops the artist
    line. The block is short by design (~250 chars) so it fits the
    1024-char media-caption cap with room for the hint and footer
    the send sites append after it.
    """
    from ..social.chat.design import divider, header, name

    card_divider = divider()
    card_name = (title or "").strip() or "audio"
    if _TITLE_MAX and len(card_name) > _TITLE_MAX:
        card_name = card_name[:_TITLE_MAX - 1] + "…"
    # A URL title (a /download ack) is left as-is — styling it
    # would mangle the address into unreadable characters, and a
    # URL is something the reader taps, never a name.
    shown = card_name if card_name.startswith(("http://", "https://")) \
        else name(card_name)
    lines = [
        card_divider,
        f"💥 {header(BRAND_LINE)} 💥",
        card_divider,
        f"♪ {shown} ♫",
    ]
    who = (artist or "").strip()
    if who:
        lines.append(f"🎤 {name(who)}")
    lines.append(f"{_KAOMOJI} ♪")
    lines.append(card_divider)
    return "\n".join(lines)


def render_music_caption(title: str, artist: str, *, extra: str = "") -> str:
    """A delivered song's media caption: the card + extra + footer.

    ``extra`` is the caller's lines under the card (the version
    hint, a source/substitution note) — joined after a blank line
    so the card reads as a card. The house footer
    (``Powered by peacethefirst``) closes it: media captions are
    never gateway-stamped, so the caption carries the mark itself.
    Text replies (lyrics) get the stamp from the gateway instead,
    so they use the bare card, never this.
    """
    text = render_music_text_card(title, artist)
    extra = (extra or "").strip("\n")
    if extra:
        text += "\n\n" + extra
    text += "\n" + BRAND_TEXT
    return text


def render_music_stage(title: str, artist: str, stage: str) -> str:
    """A status message: the text-art card + one stage line.

    Attempting sources, downloading, fetching a version — every
    stage of a play carries the design (header + song + artist),
    never plain text. An empty stage returns the bare card.
    """
    card = render_music_text_card(title, artist)
    line = (stage or "").strip()
    return f"{card}\n{line}" if line else card
