"""The peacethefirst music engine card.

A /play download lands WITH the audio in one message — the rendered
cover card travels as the audio's thumbnail/cover inside that same
message (title in the flashy cover face, artist in Montserrat, the
"peacethefirst music engine" brand line, over a gradient backdrop or
the track's own cover art when one is handed in). Every face comes
through the typography policy door — never a hardcoded font file,
never the old DejaVu default — and the record says which families
actually drew, so a miss is visible instead of silent.

``render_music_card`` never raises: a stocked-font miss falls back
to Pillow's bitmap default and is named in the record's note,
because a card in the wrong font still beats a download that never
arrives. ``render_music_thumb`` carries the same contract for the
small JPEG cover that rides the audio message.
"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont, ImageOps

BRAND_LINE = "peacethefirst music engine"
CARD_SIZE = (1000, 1000)
# The cover that rides the audio message: the Bot API's sendAudio
# thumbnail cap (and Telethon's thumb) is 320x320 JPEG, ≤ 200 KB.
THUMB_SIZE = (320, 320)

_TOP = (43, 17, 85)          # deep purple
_BOTTOM = (13, 6, 24)        # near-black
_ACCENT = (255, 46, 136)     # hot pink
_TITLE_FG = (255, 255, 255)
_ARTIST_FG = (255, 209, 102)  # warm gold
_BRAND_FG = (184, 166, 217)   # muted lavender

__all__ = ["BRAND_LINE", "CARD_SIZE", "THUMB_SIZE",
           "render_music_card", "render_music_thumb"]


def _gradient(size: tuple[int, int]) -> Image.Image:
    """A vertical two-stop gradient, drawn line by line."""
    width, height = size
    img = Image.new("RGB", size, _BOTTOM)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line([(0, y), (width, y)],
                  fill=tuple(int(_TOP[i] + (_BOTTOM[i] - _TOP[i]) * t)
                             for i in range(3)))
    return img


def _face(context: str, size: int, *, weight: int = 700):
    """One face through the policy door, with a named fallback."""
    from .typography import get_service, pil_font_for

    try:
        font = pil_font_for(get_service(), context, int(size),
                            weight=weight)
        return font, str(font.getname()[0]), ""
    except Exception as exc:  # noqa: BLE001 - named fallback
        note = (f"{context} font unavailable ({exc}) — Pillow "
                "default carries the card")
        return ImageFont.load_default(), "Pillow default", note


def _wrap(draw: ImageDraw.ImageDraw, text: str, font,
          max_w: int) -> list[str]:
    """Greedy word wrap at the face's real widths."""
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for word in words[1:]:
        trial = f"{cur} {word}"
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


def _fit_lines(draw: ImageDraw.ImageDraw, text: str, context: str,
               start_size: int, min_size: int, max_w: int,
               max_lines: int) -> tuple[list[str], object, str]:
    """Shrink the face until the text wraps into ``max_lines`` —
    returning the lines, the face that drew them, and any
    fallback note from the face that landed."""
    size = start_size
    while size > min_size:
        font, _, note = _face(context, size)
        lines = _wrap(draw, text, font, max_w)
        if len(lines) <= max_lines:
            return lines, font, note
        size -= 8
    font, _, note = _face(context, min_size)
    return _wrap(draw, text, font, max_w), font, note


def render_music_card(title: str, artist: str, *,
                      cover_path: str | None = None
                      ) -> tuple[bytes, dict]:
    """Render the card → (PNG bytes, drawn record).

    The record carries the brand line, the families that actually
    drew each line, the size, whether a cover image landed, and a
    note naming any font fallback.  Never raises.
    """
    width, height = CARD_SIZE
    img = _gradient(CARD_SIZE)
    draw = ImageDraw.Draw(img)
    record: dict = {"title": title or "", "artist": artist or "",
                    "brand": BRAND_LINE, "size": list(CARD_SIZE),
                    "cover": False, "fonts": {}, "note": ""}
    notes: list[str] = []

    # The track's own cover art, when one is handed in: a
    # centre-cropped band across the top, the text below it.
    text_top = 0
    if cover_path:
        try:
            with Image.open(cover_path) as cover:
                band = ImageOps.fit(cover.convert("RGB"),
                                    (width, 620))
            img.paste(band, (0, 0))
            draw = ImageDraw.Draw(img)
            record["cover"] = True
            text_top = 620
        except Exception as exc:  # noqa: BLE001 - gradient carries it
            notes.append(f"cover art unreadable ({exc}) — "
                         "gradient carries the card")

    # The accent bar: the flashy divider between art and text
    # (or across the top third when there is no cover).
    bar_y = text_top if text_top else 380
    draw.rectangle([(0, bar_y), (width, bar_y + 8)], fill=_ACCENT)

    zone_top = bar_y + 8
    zone_bottom = height - 90
    zone_h = zone_bottom - zone_top
    margin = 64
    max_w = width - 2 * margin

    title_lines, title_font, note = _fit_lines(
        draw, title or "", "cover", 96, 44, max_w, 3)
    title_family = str(title_font.getname()[0])
    if note:
        notes.append(note)
    record["fonts"]["title"] = title_family

    artist_lines, artist_font, note = _fit_lines(
        draw, artist or "", "card_title", 52, 28, max_w, 2)
    artist_family = str(artist_font.getname()[0])
    if note:
        notes.append(note)
    record["fonts"]["artist"] = artist_family

    brand_font, brand_family, note = _face("brandmark", 30)
    if note:
        notes.append(note)
    record["fonts"]["brand"] = brand_family

    # Centre the title + artist block inside its zone.
    def _line_h(font) -> int:
        box = font.getbbox("Ag")
        return box[3] - box[1]

    block_h = (len(title_lines) * _line_h(title_font)
               + (12 if title_lines and artist_lines else 0)
               + len(artist_lines) * _line_h(artist_font))
    y = zone_top + max(0, (zone_h - block_h) // 2)
    for line in title_lines:
        w = draw.textlength(line, font=title_font)
        draw.text(((width - w) / 2, y), line, font=title_font,
                  fill=_TITLE_FG)
        y += _line_h(title_font)
    if title_lines and artist_lines:
        y += 12
    for line in artist_lines:
        w = draw.textlength(line, font=artist_font)
        draw.text(((width - w) / 2, y), line, font=artist_font,
                  fill=_ARTIST_FG)
        y += _line_h(artist_font)

    # The brand line, centred near the bottom, under a thin rule.
    draw.line([(margin, height - 78), (width - margin, height - 78)],
              fill=_BRAND_FG, width=1)
    bw = draw.textlength(BRAND_LINE, font=brand_font)
    draw.text(((width - bw) / 2, height - 62), BRAND_LINE,
              font=brand_font, fill=_BRAND_FG)

    record["note"] = "; ".join(notes)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), record


def render_music_thumb(title: str, artist: str, *,
                       cover_path: str | None = None
                       ) -> tuple[bytes, dict]:
    """Render the card and downscale it to the small JPEG cover that
    rides WITH the audio in the same message — the card art, not a
    second renderer: the bytes come from :func:`render_music_card`
    itself, shrunk to :data:`THUMB_SIZE`. The record is the card's
    own, plus the thumb facts. Never raises: on any failure returns
    empty bytes with the reason named in the record, and the caller
    sends the audio without a cover rather than losing the song.
    """
    try:
        png, record = render_music_card(title, artist,
                                        cover_path=cover_path)
    except Exception as exc:  # noqa: BLE001 - thumb never blocks audio
        return b"", {"title": title or "", "artist": artist or "",
                     "brand": BRAND_LINE, "thumb": False,
                     "note": f"card render failed ({exc}) — no thumb"}
    record = dict(record)
    try:
        with Image.open(io.BytesIO(png)) as img:
            thumb = ImageOps.fit(img.convert("RGB"), THUMB_SIZE)
            buf = io.BytesIO()
            thumb.save(buf, format="JPEG", quality=85)
        record["thumb"] = True
        record["thumb_size"] = list(THUMB_SIZE)
        record["thumb_format"] = "JPEG"
        return buf.getvalue(), record
    except Exception as exc:  # noqa: BLE001 - thumb never blocks audio
        record["thumb"] = False
        note = f"thumb downscale failed ({exc}) — no thumb"
        record["note"] = (f"{record.get('note')}; {note}"
                          if record.get("note") else note)
        return b"", record
