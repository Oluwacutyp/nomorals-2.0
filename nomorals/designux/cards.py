"""Rich cards + image/sticker/audio hooks (Wave 32).

A card is a typed spec that renders at every fidelity: text box
(any chat), HTML (web), SVG (a real image artefact, generated —
not a placeholder), plus declared hooks the media/sticker/audio
departments fulfil (image render, sticker pack, audio cue).  Hooks
are specs with fake transport only in this wave; nothing here sends.
Alt text is mandatory for image hooks — a card nobody can perceive
is not a card.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from .formatting import Button
from .identity import VisualIdentity, contrast_ratio, repair_contrast
from .motion import AnimationSpec, preset
from .typography import apply_font, display_width, wrap_display

__all__ = ["MediaHook", "RichCard", "card_kinds", "sticker_pack_spec",
           "audio_cue_spec", "FakeMediaTransport"]

_KINDS = ("profile", "result", "leaderboard", "shop", "quest",
          "welcome", "announcement", "quote", "event", "celebration")


def card_kinds() -> list[str]:
    return list(_KINDS)


@dataclass(frozen=True)
class MediaHook:
    kind: str              # image|sticker|audio|animation
    spec: dict
    alt_text: str = ""
    department: str = ""   # who fulfils it: media|stickers|audiosticker|audio

    def __post_init__(self):
        if self.kind not in ("image", "sticker", "audio", "animation"):
            raise ValueError(f"unknown hook kind {self.kind!r}")
        if self.kind in ("image", "sticker") and not self.alt_text.strip():
            raise ValueError("image/sticker hooks require alt_text")


@dataclass(frozen=True)
class RichCard:
    kind: str
    title: str
    subtitle: str = ""
    rows: tuple[tuple[str, str], ...] = ()
    body: str = ""
    buttons: tuple[Button, ...] = ()
    badge: str = ""        # semantic icon name, e.g. "win"
    animation: str = "enter"

    def __post_init__(self):
        if self.kind not in _KINDS:
            raise ValueError(f"unknown card kind {self.kind!r}; have {list(_KINDS)}")
        if not self.title.strip():
            raise ValueError("card needs a title")
        preset(self.animation)  # validate

    # -- renders -----------------------------------------------------
    def render_text(self, identity: VisualIdentity, width: int = 34) -> str:
        from .icons import icon as icon_glyph
        head = apply_font(self.title.upper(), identity.header_font)
        badge = icon_glyph(self.badge)
        top = f"╭{'─' * width}╮"
        bottom = f"╰{'─' * width}╯"
        lines = [top]
        title_line = f"{identity.motif} {badge + ' ' if badge else ''}{head}"
        lines.append("│ " + title_line[:width - 1].ljust(width - 1) + "│")
        if self.subtitle:
            sub = apply_font(self.subtitle, identity.accent_font)
            lines.append("│ " + sub[:width - 1].ljust(width - 1) + "│")
        lines.append("│ " + identity.divider[:width - 1].center(width - 1) + "│")
        for k, v in self.rows:
            row = f"{k}: {v}"
            lines.append("│ " + row[:width - 1].ljust(width - 1) + "│")
        for ln in wrap_display(self.body, width - 2) if self.body else []:
            lines.append("│ " + ln.ljust(width - 1) + "│")
        lines.append(bottom)
        return "\n".join(lines)

    def render_html(self, identity: VisualIdentity) -> str:
        pal = identity.palette
        rows = "".join(
            f"<div class='row'><span>{html.escape(k)}</span>"
            f"<strong>{html.escape(v)}</strong></div>"
            for k, v in self.rows)
        buttons = "".join(
            f"<button data-action='{html.escape(b.action)}' "
            f"data-tone='{b.tone}'>{html.escape(b.label)}</button>"
            for b in self.buttons)
        anim: AnimationSpec = preset(self.animation)
        return (
            f"<style>{anim.css()}</style>"
            f"<article class='nm-card anim-{self.animation}' "
            f"style='background:{pal.background};color:{pal.ink};"
            f"border:2px solid {pal.accent};border-radius:16px;"
            f"padding:16px;max-width:420px;font-family:system-ui'>"
            f"<header style='color:{pal.accent}'>{html.escape(identity.motif)} "
            f"{html.escape(self.title)}</header>"
            + (f"<p class='sub'>{html.escape(self.subtitle)}</p>"
               if self.subtitle else "")
            + rows
            + (f"<p>{html.escape(self.body)}</p>" if self.body else "")
            + (f"<footer>{buttons}</footer>" if buttons else "")
            + "</article>")

    def render_svg(self, identity: VisualIdentity,
                   width: int = 800, height: int = 450) -> str:
        """A real, self-contained SVG image of the card (escaped,
        contrast-safe ink, identity palette + motif)."""
        pal = identity.palette
        ink = repair_contrast(pal.ink, pal.background)
        esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
        row_svg = []
        y = 210
        for k, v in self.rows[:6]:
            row_svg.append(
                f"<text x='60' y='{y}' font-size='30' fill='{ink}'>"
                f"{esc(k)}</text><text x='{width - 60}' y='{y}' "
                f"font-size='30' font-weight='700' text-anchor='end' "
                f"fill='{ink}'>{esc(v)}</text>")
            y += 52
        title = esc(self.title[:42])
        sub = esc(self.subtitle[:60])
        return (
            f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' "
            f"height='{height}' viewBox='0 0 {width} {height}' "
            f"role='img' aria-label='{esc(self.alt_text())}'>"
            f"<rect width='{width}' height='{height}' rx='36' "
            f"fill='{pal.background}'/>"
            f"<rect width='{width}' height='14' fill='{pal.accent}'/>"
            f"<text x='60' y='105' font-size='54' font-weight='800' "
            f"fill='{ink}'>{esc(identity.motif)} {title}</text>"
            + (f"<text x='60' y='155' font-size='30' fill='{ink}'>{sub}</text>"
               if sub else "")
            + "".join(row_svg)
            + f"<text x='60' y='{height - 36}' font-size='22' "
              f"fill='{ink}'>{esc(identity.tenant)} · {esc(identity.season)}"
              f"</text></svg>")

    def alt_text(self) -> str:
        parts = [self.title]
        if self.subtitle:
            parts.append(self.subtitle)
        parts += [f"{k}: {v}" for k, v in self.rows]
        if self.body:
            parts.append(self.body)
        return ". ".join(parts)

    # -- hooks -------------------------------------------------------
    def hooks(self, identity: VisualIdentity) -> list[MediaHook]:
        return [
            MediaHook("image",
                      {"format": "svg", "width": 800, "height": 450,
                       "palette": vars(identity.palette),
                       "fingerprint": identity.fingerprint},
                      alt_text=self.alt_text(), department="media"),
            MediaHook("sticker",
                      {"pack": f"{identity.tenant}-{identity.season}",
                       "emoji": identity.motif, "animated": True,
                       "animation": preset(self.animation).to_dict()},
                      alt_text=self.alt_text(), department="stickers"),
            MediaHook("audio", audio_cue_spec(self.kind, identity),
                      department="audiosticker"),
            MediaHook("animation", preset(self.animation).to_dict(),
                      department="media"),
        ]

    def contrast(self, identity: VisualIdentity) -> float:
        return contrast_ratio(identity.palette.ink,
                              identity.palette.background)


def sticker_pack_spec(identity: VisualIdentity,
                      moods: tuple[str, ...] = ("happy", "love", "fight",
                                                "celebrate", "wave")) -> dict:
    """A tenant/season sticker pack spec: one sticker per mood,
    identity motif + palette, animated where the route allows."""
    from .icons import kaomoji_for
    return {"pack": f"{identity.tenant}-{identity.season}-v{identity.version}",
            "title": f"{identity.tenant} · {identity.mood}",
            "stickers": [{"mood": m, "kaomoji": kaomoji_for(m),
                          "motif": identity.motif,
                          "accent": identity.palette.accent,
                          "alt_text": f"{m} sticker, {identity.mood} style",
                          "animated": True} for m in moods],
            "department": "stickers"}


_CUES = {  # kind -> (notes, tempo_bpm, waveform) — a cue, not a song
    "celebration": (("C5", "E5", "G5", "C6"), 132, "triangle"),
    "result": (("G4", "C5", "E5"), 120, "sine"),
    "welcome": (("C5", "G4", "A4", "C5"), 108, "sine"),
    "quest": (("A4", "C5", "E5", "A5"), 116, "square-soft"),
    "announcement": (("E5", "E5"), 100, "sine"),
}


def audio_cue_spec(kind: str, identity: VisualIdentity | None = None) -> dict:
    notes, bpm, wave = _CUES.get(kind, (("C5",), 100, "sine"))
    return {"notes": list(notes), "tempo_bpm": bpm, "waveform": wave,
            "duration_ms": int(len(notes) * 60000 / bpm),
            "season_mood": identity.mood if identity else "neutral",
            "department": "audiosticker", "reduced": "silent + visual flash-free"}


class FakeMediaTransport:
    """Records hook fulfilment; sends nothing, ever (fake only)."""

    def __init__(self):
        self.fulfilled: list[dict] = []

    def fulfil(self, hook: MediaHook) -> dict:
        record = {"kind": hook.kind, "department": hook.department,
                  "alt_text": hook.alt_text, "fake": True,
                  "status": "spec-recorded-not-sent"}
        self.fulfilled.append(record)
        return record
