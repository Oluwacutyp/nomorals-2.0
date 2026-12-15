"""Lyric video — the production-team pipeline.

Typography department — fonts from the house library,
kinetic word highlighting, layouts.
"""

from __future__ import annotations

from typing import Any

from .common import TimedWord

TYPOGRAPHY_PRESETS: dict[str, dict[str, Any]] = {
    "karaoke": {"font": "", "size_rel": 0.055, "color": "#ffffff",
                "active": "#ffd60a", "stroke": "#000000"},
    "neon": {"font": "", "size_rel": 0.06, "color": "#ffffff",
             "active": "#ff2e88", "stroke": "#12001f"},
    "minimal": {"font": "", "size_rel": 0.045, "color": "#f5f5f5",
                "active": "#38bdf8", "stroke": "#000000"},
    "bold": {"font": "Anton", "size_rel": 0.075, "color": "#ffffff",
             "active": "#ffd60a", "stroke": "#000000"},
}


class TypographyDept:
    """Fonts + kinetic word layout."""

    @staticmethod
    def presets() -> list[str]:
        return sorted(TYPOGRAPHY_PRESETS)

    @staticmethod
    def font(size: int, name: str = ""):
        from ...media.motion_studio._core import find_font
        return find_font(size, name or "")

    @staticmethod
    def draw_words(base: Any, words: list[TimedWord], t: float,
                   w: int, h: int, *, preset: str = "karaoke") -> Any:
        """Draw the active phrase onto ``base`` (PIL Image), karaoke
        style: the current word glows in the active colour, the rest
        sits in the plain colour.  Returns the image."""
        from PIL import ImageDraw

        spec = TYPOGRAPHY_PRESETS.get(preset,
                                      TYPOGRAPHY_PRESETS["karaoke"])
        size = max(18, int(h * float(spec["size_rel"])))
        font = TypographyDept.font(size, str(spec["font"] or ""))
        font_big = TypographyDept.font(int(size * 1.08),
                                       str(spec["font"] or ""))
        d = ImageDraw.Draw(base, "RGBA")
        # The phrase: up to 6 words centred on the active one.
        active_idx = -1
        for i, wd in enumerate(words):
            if wd.start <= t < wd.end:
                active_idx = i
                break
        if active_idx < 0:
            future = [i for i, wd in enumerate(words) if wd.start > t]
            if not future:
                return base
            active_idx = future[0]
        lo = max(0, active_idx - 2)
        hi = min(len(words), active_idx + 4)
        # Carry the GLOBAL index with each word: TimedWord is a
        # dataclass, so words.index(wd) returns the FIRST equal word
        # — a repeated word ("the the", a chorus) highlighted the
        # wrong occurrence and sized the wrong word.  Position, not
        # equality, is the identity here.
        phrase = [(lo + j, wd) for j, wd in enumerate(words[lo:hi])]
        # Wrap by measured width, not a fixed word count: a fixed
        # 4-words-per-line put long lines within 2 px of the frame
        # edge at draft width (a safe-area failure QA now catches).
        # Lines fit 90% of the frame width, centred, so the type
        # stays inside the safe area at every tier.
        max_w = 0.90 * w
        lines: list[list[tuple[int, TimedWord]]] = []
        cur: list[tuple[int, TimedWord]] = []
        cur_w = 0.0
        for item in phrase:
            idx, wd = item
            fnt = font_big if idx == active_idx else font
            ww = d.textlength(wd.text + " ", font=fnt)
            if cur and cur_w + ww > max_w:
                lines.append(cur)
                cur, cur_w = [], 0.0
            cur.append(item)
            cur_w += ww
        if cur:
            lines.append(cur)
        y = int(h * 0.62)
        for line in lines:
            indexed = line
            widths = [d.textlength(wd.text + " ",
                                   font=font_big if idx == active_idx
                                   else font) for idx, wd in indexed]
            total = sum(widths)
            x = (w - total) / 2
            for (idx, wd), wd_w in zip(indexed, widths, strict=True):
                is_active = idx == active_idx
                fnt = font_big if is_active else font
                col = spec["active"] if is_active else spec["color"]
                d.text((x, y), wd.text, font=fnt, fill=col + "ff",
                       stroke_width=2,
                       stroke_fill=spec["stroke"] + "ff")
                x += wd_w
            y += int(size * 1.35)
        return base
