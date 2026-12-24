"""Motion Cards (Wave 53) — generated animated-card storyboards.

Wave 46 gave one card an animation; wave 50 gave static cards a
generated scene.  This department is the missing third thing: a
card as a *timed composition* — several scenes, kinetic typography
with a reading-time budget, a choreography generated per
tenant/day/event (never a preset picked off a shelf), festival and
arena compositions built from plain data dicts, and an A/B fun
evaluation with real sample-size maths and accessibility
guardrails.

Standards carried from the house mandate:

- **Generated, not presets.**  Beat, stagger pattern, easing curve
  (seeded cubic-bezier inside safe bounds), travel/rotation/scale
  budgets, particle field, motif arrangement, grid proportions and
  decorative copy are all derived deterministically from
  (tenant, day, kind, subject, magnitude).  Same inputs replay
  identically on every surface; different tenants genuinely differ.
  ``generation_diversity`` measures that spread so "generated" is a
  number, not a claim.
- **Three rotating families.**  Neon Empire / Royal Ledger / Lagos
  Pop via ``evolve_identity`` (rotation decides unless pinned);
  typography pairing applied per purpose, plain twin always.
- **WCAG measured, not asserted.**  Every text zone records its
  ground and is contrast-repaired before it enters a scene; the
  audit re-measures the finished storyboard, *samples the luminance
  series* to count flashes (WCAG 2.3.1) instead of trusting a flag,
  scores vestibular load from the actual motion tracks, and checks
  that each scene dwells long enough to read its own words.
- **Reduced motion is a first-class storyboard**, not a dimmer
  switch: zero travel/rotation/particles, scenes become a static
  sequence with the same facts in the same order, and the A/B
  assignment never routes a reduced-motion person into full motion.
- **Honest surface legs.**  Telegram gets a live-edit schedule
  spaced for the edit budget with a complete final frame; WhatsApp
  gets an animated-sticker *spec* plus poster (no live edit on that
  route, named); numbered text always works.  Fake transport only —
  nothing here sends, and a leg that cannot carry motion says so.
- **Facts are never invented.**  A winner, score, lineup or venue
  appears only if the data said it; absence renders as "to be
  announced" / "to play".  Decorative generated copy is labelled
  as decoration and carries no facts.  Names are privacy-scrubbed
  (wave-29 sparks lesson) before any surface.

Designux stands alone: imports only sibling designux modules.
Docs: ``docs/WAVE53_DESIGN.md``.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Sequence

from .accessibility import accessible_text, audit_text
from .card_atelier import scrub_name
from .experiment import Experiment, Variant, evaluate_fun
from .identity import (THEME_NAMES, contrast_ratio, relative_luminance,
                       repair_contrast, theme_family)
from .motion import MAX_FLASH_HZ
from .typography import plain as plain_text
from .typography import readability, style_text, wrap_display
from .wave46_design import best_pairing, evolve_identity, type_scale

__all__ = [
    "MotionCardError", "COMPOSITION_KINDS", "ARENA_MOMENTS",
    "Scene", "Storyboard", "festival_card", "arena_card",
    "generate_choreography", "generation_diversity",
    "kinetic_type_plan", "reading_time_ms", "scene_dwell_ms",
    "analyse_flash", "luminance_series", "vestibular_load",
    "audit_storyboard", "critique_storyboard",
    "build_preview_packet", "FakeMotionTransport",
    "deliver_motion_packet",
    "motion_variants", "required_sample_size", "plan_fun_experiment",
    "FunExperiment", "motion_integrator_bundle",
]

COMPOSITION_KINDS = ("festival", "arena")
ARENA_MOMENTS = ("versus", "champion", "comeback", "streak", "result")

_PHONE_RE = re.compile(r"(?<![\w.])\+?\d[\d\s\-()]{6,}\d(?![\w.])")
# House caps, labelled as house caps (not platform facts): a sticker
# spec longer than this is poster+caption instead, said plainly.
_STICKER_MAX_MS = 10_000
_TG_EDIT_SPACING_MS = 1_000     # live-edit queue drains ~1 edit/s
_WA_BUTTON_CAP = 3
_WA_LIST_CAP = 10
_TG_CALLBACK_MAX_BYTES = 64
_READING_WPM = 200              # comfortable chat reading pace
_NARRATION_WPM = 150            # audio-description pace


class MotionCardError(ValueError):
    """Malformed motion-card call (bad kind/moment, empty card)."""


def _seed(*parts: object) -> bytes:
    return hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).digest()


def _unit(digest: bytes, offset: int) -> float:
    """Deterministic 0..1 from two digest bytes."""
    return int.from_bytes(digest[offset:offset + 2], "big") / 65535


def _scrub(text: Any, cap: int = 160) -> str:
    out = _PHONE_RE.sub("[redacted]", str(text or ""))
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out[:cap].strip()


def _money(value: Any) -> str:
    try:
        return f"{float(value):,.0f}"
    except (TypeError, ValueError):
        return _scrub(value, 40)


# ------------------------------------------------------------------
# 1. Generated choreography (the anti-preset engine)
# ------------------------------------------------------------------

_STAGGERS = ("cascade", "wave", "radial", "spiral", "column", "mirror")
_ENTRANCES = ("rise", "sweep", "unfold", "orbit", "bloom", "slide")


def _bezier(x1: float, y1: float, x2: float, y2: float, t: float) -> float:
    """Cubic-bezier easing sampled honestly (Newton on x, then y)."""
    t = max(0.0, min(1.0, t))
    u = t
    for _ in range(8):
        x = (3 * (1 - u) ** 2 * u * x1 + 3 * (1 - u) * u * u * x2
             + u ** 3)
        dx = (3 * (1 - u) ** 2 * x1 + 6 * (1 - u) * u * (x2 - x1)
              + 3 * u * u * (1 - x2))
        if abs(dx) < 1e-6:
            break
        u = max(0.0, min(1.0, u - (x - t) / dx))
    return (3 * (1 - u) ** 2 * u * y1 + 3 * (1 - u) * u * u * y2
            + u ** 3)


def generate_choreography(*, tenant: str, day: date, kind: str,
                          subject: str, theme: str,
                          magnitude: float = 0.5,
                          reduced_motion: bool = False) -> dict:
    """One tenant's motion grammar for one moment, generated.

    Every parameter is seeded: beat length, stagger pattern,
    entrance, a cubic-bezier easing inside no-overshoot-chaos bounds
    (y in 0..1.15, so at most a whisper of overshoot), travel /
    rotation / scale budgets scaled by magnitude, particle count
    and field, motif arrangement.  Reduced motion zeroes the
    vestibular parameters and keeps the rhythm as scene order only.
    """
    magnitude = max(0.0, min(1.0, float(magnitude)))
    d = _seed("wave53-choreo", tenant, day.isoformat(), kind,
              subject, theme)
    fam = theme_family(theme)
    beat_ms = int(420 + _unit(d, 0) * 360)          # 420..780ms
    bez = (round(0.15 + _unit(d, 2) * 0.55, 3),
           round(_unit(d, 4) * 0.9, 3),
           round(0.3 + _unit(d, 6) * 0.6, 3),
           round(0.85 + _unit(d, 8) * 0.3, 3))     # y2 <= 1.15
    travel = 0 if reduced_motion else round(
        (8 + _unit(d, 10) * 28) * (0.35 + 0.65 * magnitude), 1)
    rotation = 0 if reduced_motion else round(
        (0.5 + _unit(d, 12) * 3.5) * magnitude, 2)
    scale_delta = 0 if reduced_motion else round(
        0.02 + _unit(d, 14) * 0.07 * magnitude, 3)
    layers = 1 if reduced_motion else 2 + d[23] % 3
    # Vestibular budget by construction: if the seeded draw is too
    # lively, scale the moving parameters down proportionally
    # (deterministic, labelled) instead of shipping an audit error.
    raw_load = (travel * 0.9 + rotation * 6 + scale_delta * 220
                + max(0, layers - 1) * 7)
    clamped = False
    if raw_load > 58:
        layer_load = max(0, layers - 1) * 7
        factor = (58 - layer_load) / max(1.0, raw_load - layer_load)
        travel = round(travel * factor, 1)
        rotation = round(rotation * factor, 2)
        scale_delta = round(scale_delta * factor, 3)
        clamped = True
    particles = 0 if reduced_motion else int(
        round((4 + _unit(d, 16) * 20) * magnitude))
    field = []
    for i in range(particles):
        b = _seed(d, "particle", i)
        field.append({
            "shape": fam.motifs[b[0] % len(fam.motifs)],
            "x_pct": round(_unit(b, 1) * 100, 1),
            "y_pct": round(_unit(b, 3) * 55, 1),
            "drift_px": round((_unit(b, 5) - 0.5) * 70, 1),
            "fall_px": round(30 + _unit(b, 7) * 90, 1),
            "delay_ms": int(_unit(b, 9) * beat_ms),
            "size_px": 6 + b[11] % 14,
            "spin_deg": 0 if reduced_motion else int(
                (_unit(b, 12) - 0.5) * 120),
        })
    motif_run = "".join(
        fam.motifs[_seed(d, "motif", i)[0] % len(fam.motifs)]
        for i in range(9))
    choreo = {
        "generated": True,
        "seed_fingerprint": hashlib.sha256(d).hexdigest()[:12],
        "beat_ms": beat_ms,
        "stagger": _STAGGERS[d[18] % len(_STAGGERS)],
        "stagger_step_ms": int(40 + _unit(d, 19) * 110),
        "entrance": _ENTRANCES[d[21] % len(_ENTRANCES)],
        "easing": {"kind": "cubic-bezier", "points": list(bez),
                   "css": f"cubic-bezier({bez[0]},{bez[1]},"
                          f"{bez[2]},{bez[3]})",
                   "samples": [round(_bezier(*bez, t / 8), 4)
                               for t in range(9)]},
        "travel_px": travel, "rotation_deg": rotation,
        "scale_delta": scale_delta,
        "parallax_layers": layers,
        "vestibular_budget_clamped": clamped,
        "particle_count": particles, "particles": field,
        "motif_run": motif_run,
        "magnitude": magnitude, "reduced_motion": bool(reduced_motion),
        "flash_hz_by_construction": 0.0,
        "note": ("seeded per tenant/day/kind/subject/theme; "
                 "no preset was selected"),
    }
    choreo["vestibular"] = vestibular_load(choreo)
    return choreo


def vestibular_load(choreo: dict) -> dict:
    """Motion-sickness-relevant load from the actual parameters:
    travel distance, rotation, scale change, parallax depth.
    0 = static; the house budget keeps generated cards gentle."""
    travel = float(choreo.get("travel_px", 0))
    rotation = float(choreo.get("rotation_deg", 0))
    scale = float(choreo.get("scale_delta", 0))
    layers = int(choreo.get("parallax_layers", 1))
    score = round(min(100.0, travel * 0.9 + rotation * 6
                      + scale * 220 + max(0, layers - 1) * 7), 1)
    band = ("static" if score == 0 else "gentle" if score <= 35
            else "lively" if score <= 65 else "intense")
    return {"score": score, "band": band, "travel_px": travel,
            "rotation_deg": rotation, "scale_delta": scale,
            "parallax_layers": layers,
            "budget_ok": score <= 65}


def generation_diversity(samples: Sequence[dict]) -> dict:
    """Proof of generation: how distinct a set of choreographies
    really is (fingerprints, beats, easings, staggers)."""
    fps = {s["seed_fingerprint"] for s in samples}
    beats = [s["beat_ms"] for s in samples]
    return {
        "samples": len(samples),
        "distinct_fingerprints": len(fps),
        "distinct_ratio": round(len(fps) / len(samples), 3)
        if samples else 0.0,
        "beat_spread_ms": (max(beats) - min(beats)) if beats else 0,
        "staggers_seen": sorted({s["stagger"] for s in samples}),
        "entrances_seen": sorted({s["entrance"] for s in samples}),
        "verdict": ("generated: every sample its own choreography"
                    if samples and len(fps) == len(samples)
                    else "collisions present — inspect seeding"),
    }


# ------------------------------------------------------------------
# 2. Kinetic typography + reading budget
# ------------------------------------------------------------------

def reading_time_ms(text: str, *, wpm: int = _READING_WPM) -> int:
    """Time to actually read the words (floor for a glance)."""
    words = len(str(text or "").split())
    return max(650, int(words / max(60, wpm) * 60_000))


def scene_dwell_ms(headline: str, body: str,
                   rows: Sequence[tuple[str, str]]) -> int:
    """Glance-dwell for big card type (labelled model, not prose
    pace): 650ms to land, 80ms/word of headline+body, 220ms per
    scannable row.  The poster/text twin carries full reading; a
    scene must still never flash past its own words."""
    words = len(f"{headline} {body}".split())
    return int(650 + 80 * words + 220 * len(rows))


def kinetic_type_plan(headline: str, *, font: str, beat_ms: int,
                      stagger_step_ms: int,
                      reduced_motion: bool = False) -> dict:
    """Word-by-word reveal schedule for a headline.

    The reveal must finish with reading time to spare: the plan
    reports reveal_ms + dwell and the audit fails a scene whose
    words arrive faster than they can be read.  Styled headline,
    plain twin, readability of the actual words in the actual font.
    Digits/protected tokens ride ``style_text`` unstyled.
    """
    headline = _scrub(headline, 90) or "Devon"
    words = headline.split()
    reveals = []
    for i, word in enumerate(words):
        reveals.append({
            "word": word,
            "styled": style_text(word, font),
            "at_ms": 0 if reduced_motion else i * stagger_step_ms,
        })
    reveal_ms = 0 if reduced_motion else max(
        0, (len(words) - 1) * stagger_step_ms)
    return {
        "headline_plain": headline,
        "headline_styled": style_text(headline.upper(), font),
        "font": font, "words": reveals, "word_count": len(words),
        "reveal_ms": reveal_ms,
        "reading_ms": reading_time_ms(headline),
        "beat_ms": beat_ms, "reduced_motion": bool(reduced_motion),
        "readability": readability(headline, font),
        "rule": "reveal finishes, then the scene dwells for reading",
    }


# ------------------------------------------------------------------
# 3. Scenes + storyboard (festival / arena compositions)
# ------------------------------------------------------------------

# Decorative copy, generated combinatorially per theme voice.  These
# lines carry no facts and are labelled decoration wherever they
# ship; every fact on a card comes from the caller's data.
_DECOR = {
    "neon": (("The grid is humming", "Signal up, city lit",
              "Voltage in the air"),
             ("every circuit pointed at one night",
              "the night city keeps the score",
              "bright enough to read from orbit")),
    "royal": (("The ledger opens in gold", "Ceremony, on record",
               "Velvet and verdicts"),
              ("entered carefully, remembered properly",
               "the court keeps beautiful accounts",
               "a page worth sealing")),
    "lagos_pop": (("Sun out, drums ready", "Street colour, full volume",
                   "Joy, loud and organised"),
                  ("the whole street is invited",
                   "dancing is a form of record-keeping",
                   "come as you are, shine as you like")),
}


def _decor(theme: str, seed: bytes) -> str:
    openers, closers = _DECOR.get(theme, _DECOR["neon"])
    return (f"{openers[seed[0] % len(openers)]} — "
            f"{closers[seed[1] % len(closers)]}.")


@dataclass(frozen=True)
class Scene:
    index: int
    name: str                 # opening|lineup|detail|verdict|finale
    start_ms: int
    duration_ms: int
    headline: str             # plain
    body: str
    rows: tuple[tuple[str, str], ...]
    zones: tuple[dict, ...]   # composition geometry + text grounds
    kinetic: dict
    motion: dict              # tracks for this scene
    luminance: float          # mean ground luminance (flash audit)
    alt_line: str

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    def to_dict(self) -> dict:
        return {"index": self.index, "name": self.name,
                "start_ms": self.start_ms,
                "duration_ms": self.duration_ms,
                "end_ms": self.end_ms, "headline": self.headline,
                "body": self.body,
                "rows": [list(r) for r in self.rows],
                "zones": [dict(z) for z in self.zones],
                "kinetic": self.kinetic, "motion": self.motion,
                "luminance": self.luminance, "alt_line": self.alt_line}


@dataclass(frozen=True)
class Storyboard:
    kind: str                 # festival|arena
    moment: str               # festival | arena moment name
    title: str
    tenant: str
    day: date
    theme: str
    display: str
    season: str
    scenes: tuple[Scene, ...]
    choreography: dict
    typography: dict
    palette: dict
    swatches: dict
    buttons: tuple[tuple[str, str], ...]   # (id, label)
    decor_line: str
    reduced_motion: bool
    accessible: bool
    fingerprint: str

    @property
    def total_duration_ms(self) -> int:
        return self.scenes[-1].end_ms if self.scenes else 0

    @property
    def alt_text(self) -> str:
        motion = ("static scenes, no motion"
                  if self.reduced_motion else
                  f"{len(self.scenes)} animated scenes over "
                  f"{self.total_duration_ms / 1000:.1f} seconds, "
                  f"{self.choreography['entrance']} entrance, "
                  f"{self.choreography['stagger']} stagger")
        lines = [f"{self.title}. {self.display} theme, "
                 f"{self.season} season, {motion}."]
        lines += [s.alt_line for s in self.scenes]
        if self.buttons:
            lines.append("Actions: " + ", ".join(
                label for _, label in self.buttons) + ".")
        return " ".join(lines)

    def narration_script(self) -> dict:
        """Audio-description script: one timed line per scene, with
        an honest fit check against the storyboard duration."""
        lines, cursor = [], 0
        for scene in self.scenes:
            speech = reading_time_ms(scene.alt_line, wpm=_NARRATION_WPM)
            lines.append({"scene": scene.name,
                          "at_ms": scene.start_ms, "text": scene.alt_line,
                          "speech_ms": speech,
                          "fits_scene": speech <= scene.duration_ms})
            cursor = scene.end_ms
        return {"lines": lines, "total_ms": cursor,
                "wpm": _NARRATION_WPM,
                "fits": all(ln["fits_scene"] for ln in lines),
                "note": "description may run over the finale hold; "
                        "fits=false is named, never trimmed silently"}

    def text_storyboard(self) -> str:
        """Timestamped text twin: every scene, plain words, buttons
        numbered.  Works in any chat, screen reader friendly."""
        out = [f"{self.title} — {self.display} · {self.season}",
               self.decor_line, ""]
        for s in self.scenes:
            out.append(f"[{s.start_ms / 1000:.1f}s {s.name}] "
                       f"{s.kinetic['headline_styled']}")
            out.append(f"  (plain: {s.headline})")
            if s.body:
                out.append("  " + s.body)
            out += [f"  {k}: {v}" for k, v in s.rows]
        out.append("")
        out += [f"{i}. {label}" for i, (_, label)
                in enumerate(self.buttons, 1)]
        if self.buttons:
            out.append("Reply with a number, or tap a button.")
        return "\n".join(out)

    def to_dict(self, include_svg: bool = True) -> dict:
        out = {
            "kind": self.kind, "moment": self.moment,
            "title": self.title, "tenant": self.tenant,
            "date": self.day.isoformat(), "theme": self.theme,
            "display": self.display, "season": self.season,
            "total_duration_ms": self.total_duration_ms,
            "scenes": [s.to_dict() for s in self.scenes],
            "choreography": self.choreography,
            "typography": self.typography,
            "palette": dict(self.palette),
            "swatches": dict(self.swatches),
            "buttons": [{"id": bid, "label": label}
                        for bid, label in self.buttons],
            "decor_line": self.decor_line,
            "decor_is_fact_free": True,
            "reduced_motion": self.reduced_motion,
            "accessible": self.accessible,
            "alt_text": self.alt_text,
            "narration": self.narration_script(),
            "text_storyboard": self.text_storyboard(),
            "fingerprint": self.fingerprint,
        }
        if include_svg:
            out["contact_sheet_svg"] = self.contact_sheet_svg()
            out["poster_svg"] = self.poster_svg()
        return out

    # -- SVG renders ------------------------------------------------
    def _scene_svg(self, scene: Scene, x0: int, y0: int,
                   w: int, h: int, *, poster: bool = False) -> str:
        esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
        pal = self.palette
        ink = repair_contrast(pal["ink"], pal["background"])
        accent = repair_contrast(pal["accent"], pal["background"], 3.0)
        muted = repair_contrast(pal["muted"], pal["background"])
        scale = w / 540
        parts = [
            f"<rect x='{x0}' y='{y0}' width='{w}' height='{h}' "
            f"rx='{int(24 * scale)}' fill='{pal['background']}'/>",
            f"<rect x='{x0}' y='{y0}' width='{w}' "
            f"height='{max(4, int(14 * scale))}' fill='{accent}'/>",
        ]
        # Generated motif field (this scene's slice of the particles).
        if not self.reduced_motion:
            for p in self.choreography["particles"][:18]:
                px = x0 + p["x_pct"] / 100 * w
                py = y0 + 30 * scale + p["y_pct"] / 100 * h * 0.6
                parts.append(
                    f"<text x='{px:.0f}' y='{py:.0f}' "
                    f"font-size='{max(8, int(p['size_px'] * scale))}' "
                    f"fill='{accent}' opacity='0.55'>"
                    f"{esc(p['shape'])}</text>")
        head_size = int((64 if poster else 44) * scale) + 8
        y = y0 + int(110 * scale) + 20
        for line in wrap_display(scene.headline, 18 if poster else 16)[:3]:
            parts.append(
                f"<text x='{x0 + int(36 * scale)}' y='{y}' "
                f"font-size='{head_size}' font-weight='800' "
                f"fill='{ink}'>{esc(line)}</text>")
            y += int(head_size * 1.12)
        body_size = max(11, int(26 * scale))
        for line in wrap_display(scene.body, 34)[:3]:
            parts.append(
                f"<text x='{x0 + int(36 * scale)}' y='{y}' "
                f"font-size='{body_size}' fill='{muted}'>"
                f"{esc(line)}</text>")
            y += int(body_size * 1.35)
        y += int(14 * scale)
        row_chars = 44 if poster else 30
        for key, value in scene.rows[:6]:
            for line in wrap_display(f"{key}: {value}", row_chars)[:2]:
                parts.append(
                    f"<text x='{x0 + int(36 * scale)}' y='{y}' "
                    f"font-size='{body_size}' fill='{ink}'>"
                    f"{esc(line)}</text>")
                y += int(body_size * 1.45)
        parts.append(
            f"<text x='{x0 + int(36 * scale)}' "
            f"y='{y0 + h - int(28 * scale)}' "
            f"font-size='{max(10, int(20 * scale))}' fill='{muted}'>"
            f"{esc(self.display)} · {esc(scene.name)} · "
            f"{scene.start_ms / 1000:.1f}s</text>")
        return "".join(parts)

    def contact_sheet_svg(self) -> str:
        """All scenes side by side — the storyboard as one image."""
        esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
        pw, ph, gap = 420, 560, 24
        width = gap + len(self.scenes) * (pw + gap)
        height = ph + gap * 2
        frames = "".join(
            self._scene_svg(s, gap + i * (pw + gap), gap, pw, ph)
            for i, s in enumerate(self.scenes))
        style = ("<style>@media (prefers-reduced-motion: reduce)"
                 "{*{animation:none!important}}</style>")
        return (f"<svg xmlns='http://www.w3.org/2000/svg' "
                f"width='{width}' height='{height}' "
                f"viewBox='0 0 {width} {height}' role='img' "
                f"aria-label='{esc(self.alt_text)}'>"
                f"<title>{esc(self.title)} storyboard</title>"
                f"<desc>{esc(self.alt_text)}</desc>{style}"
                f"<rect width='{width}' height='{height}' "
                f"fill='{self.palette['surface']}'/>{frames}</svg>")

    def poster_svg(self) -> str:
        """The finale as a static poster (WhatsApp leg, reduced
        motion, anywhere animation cannot ride)."""
        esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
        scene = self.scenes[-1]
        return (f"<svg xmlns='http://www.w3.org/2000/svg' width='1080' "
                f"height='1080' viewBox='0 0 1080 1080' role='img' "
                f"aria-label='{esc(self.alt_text)}'>"
                f"<title>{esc(self.title)}</title>"
                f"<desc>{esc(self.alt_text)}</desc>"
                + self._scene_svg(scene, 0, 0, 1080, 1080, poster=True)
                + "</svg>")


def _zones(palette: dict, seed: bytes, *, focal: float) -> tuple[dict, ...]:
    """Composition geometry: generated grid proportions inside
    hierarchy constraints, each text zone carrying its ground so
    WCAG is measurable on the finished artefact."""
    bg, surface = palette["background"], palette["surface"]
    accent = palette["accent"]
    head_h = round(0.26 + focal * 0.14, 3)
    body_h = round(0.16 + _unit(seed, 3) * 0.08, 3)
    rows_h = round(max(0.18, 0.82 - head_h - body_h), 3)
    zones = (
        {"role": "headline", "x": 0.06, "y": 0.08, "w": 0.88,
         "h": head_h, "ground": bg,
         "ink": repair_contrast(palette["ink"], bg, 3.0),
         "size_px": 56, "weight": round(head_h * 0.88 * 3.2, 3)},
        {"role": "body", "x": 0.06, "y": round(0.10 + head_h, 3),
         "w": 0.88, "h": body_h, "ground": bg,
         "ink": repair_contrast(palette["muted"], bg),
         "size_px": 26, "weight": round(body_h * 0.88 * 1.4, 3)},
        {"role": "rows", "x": 0.06,
         "y": round(0.12 + head_h + body_h, 3), "w": 0.88,
         "h": rows_h, "ground": surface,
         "ink": repair_contrast(palette["ink"], surface),
         "size_px": 26, "weight": round(rows_h * 0.88 * 1.8, 3)},
        {"role": "accent_band", "x": 0.0, "y": 0.0, "w": 1.0,
         "h": 0.03, "ground": accent,
         "ink": repair_contrast(palette["accent_ink"], accent),
         "size_px": 20, "weight": 0.12},
        {"role": "actions", "x": 0.06, "y": 0.90, "w": 0.88,
         "h": 0.07, "ground": accent,
         "ink": repair_contrast(palette["accent_ink"], accent),
         "size_px": 24, "weight": 0.35,
         "min_touch_target_px": 44},
    )
    return zones


def _build(kind: str, moment: str, title: str,
           raw_scenes: list[dict], buttons: tuple[tuple[str, str], ...],
           *, tenant: str, day: date, theme: str | None,
           magnitude: float, reduced_motion: bool,
           accessible: bool, hemisphere: str,
           climate: str) -> Storyboard:
    evolved = evolve_identity(tenant, day, theme=theme,
                              hemisphere=hemisphere, climate=climate)
    purpose = "celebration" if kind == "festival" else "arena_result"
    pairing = best_pairing(evolved.theme, purpose, title,
                           accessible=accessible)
    choreo = generate_choreography(
        tenant=tenant, day=day, kind=kind, subject=title,
        theme=evolved.theme, magnitude=magnitude,
        reduced_motion=reduced_motion)
    seed = _seed("wave53-build", tenant, day.isoformat(), kind, title)
    ratio = round(1.2 + _unit(seed, 0) * 0.3, 3)   # generated scale
    scale = type_scale(16.0, ratio)
    typography = {**pairing.to_dict(), "generated_ratio": ratio,
                  "scale": scale,
                  "kinetic_rule": "headline reveals word by word; "
                                  "body/rows/numbers stay plain"}
    scenes: list[Scene] = []
    cursor = 0
    for i, raw in enumerate(raw_scenes):
        kinetic = kinetic_type_plan(
            raw["headline"], font=pairing.header,
            beat_ms=choreo["beat_ms"],
            stagger_step_ms=choreo["stagger_step_ms"],
            reduced_motion=reduced_motion)
        dwell = scene_dwell_ms(raw["headline"], raw["body"],
                               raw["rows"])
        # Timing is generated from beat + content: a scene lasts at
        # least two beats and at least long enough to read itself.
        duration = max(2 * choreo["beat_ms"],
                       kinetic["reveal_ms"] + dwell)
        if i == len(raw_scenes) - 1:
            duration += choreo["beat_ms"]      # finale hold
        zones = _zones(evolved.palette,
                       _seed(seed, "zone", i),
                       focal=_unit(seed, 5 + i))
        motion = {
            "entrance": choreo["entrance"],
            "stagger": choreo["stagger"],
            "easing": choreo["easing"]["css"],
            "travel_px": choreo["travel_px"],
            "rotation_deg": choreo["rotation_deg"],
            "scale_delta": choreo["scale_delta"],
            "particles": choreo["particle_count"] if i in
            (0, len(raw_scenes) - 1) else choreo["particle_count"] // 3,
            "flash_hz": 0.0,
            "reduced_twin": "static scene, same facts, same order",
        }
        alt_line = raw["alt"]
        scenes.append(Scene(
            index=i, name=raw["name"], start_ms=cursor,
            duration_ms=int(duration), headline=raw["headline"],
            body=raw["body"], rows=tuple(raw["rows"]), zones=zones,
            kinetic=kinetic, motion=motion,
            luminance=round(relative_luminance(
                evolved.palette["background"]), 4),
            alt_line=alt_line))
        cursor += int(duration)
    fingerprint = hashlib.sha256(json.dumps({
        "kind": kind, "moment": moment, "title": title,
        "tenant": tenant, "day": day.isoformat(),
        "theme": evolved.theme, "choreo": choreo["seed_fingerprint"],
        "scenes": [(s.name, s.headline, s.duration_ms) for s in scenes],
        "reduced": reduced_motion,
    }, sort_keys=True).encode()).hexdigest()[:16]
    return Storyboard(
        kind=kind, moment=moment, title=title, tenant=tenant, day=day,
        theme=evolved.theme, display=evolved.display,
        season=evolved.season, scenes=tuple(scenes),
        choreography=choreo, typography=typography,
        palette=dict(evolved.palette), swatches=dict(evolved.swatches),
        buttons=buttons, decor_line=_decor(evolved.theme, seed),
        reduced_motion=reduced_motion, accessible=accessible,
        fingerprint=fingerprint)


def _buttons(raw: Any, defaults: tuple[tuple[str, str], ...],
             prefix: str) -> tuple[tuple[str, str], ...]:
    if not raw:
        return defaults
    out = []
    for item in list(raw)[:_WA_LIST_CAP]:
        if isinstance(item, dict):
            bid = _scrub(item.get("id") or item.get("action"), 200)
            label = _scrub(item.get("label") or item.get("title"), 32)
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            bid, label = _scrub(item[0], 200), _scrub(item[1], 32)
        else:
            bid, label = _scrub(item, 200), _scrub(item, 32)
        if bid and label:
            out.append((bid if ":" in bid else f"{prefix}:{bid}",
                        label))
    return tuple(out) or defaults


def festival_card(data: dict, *, tenant: str = "default",
                  day: date | None = None, theme: str | None = None,
                  magnitude: float = 0.7,
                  reduced_motion: bool = False,
                  accessible: bool = False,
                  hemisphere: str = "north",
                  climate: str = "temperate") -> Storyboard:
    """A festival as a storyboard: opening → lineup → detail →
    finale.  Data: name, tagline?, date_label?, venue?, lineup
    (names or {name, stage, time}), countdown_label?, prize?,
    buttons?.  Missing facts say so; nothing is invented."""
    if not isinstance(data, dict) or not _scrub(data.get("name")):
        raise MotionCardError("festival card needs data with a name")
    day = day or date.today()
    name = _scrub(data["name"], 70)
    date_label = _scrub(data.get("date_label"), 60)
    venue = _scrub(data.get("venue"), 70)
    tagline = _scrub(data.get("tagline"), 110)
    lineup: list[tuple[str, str]] = []
    for act in list(data.get("lineup") or [])[:8]:
        if isinstance(act, dict):
            who = scrub_name(act.get("name"), "Act to be announced")
            detail = " · ".join(x for x in (
                _scrub(act.get("stage"), 30),
                _scrub(act.get("time"), 30)) if x)
        else:
            who, detail = scrub_name(act, "Act to be announced"), ""
        lineup.append((who, detail or "stage to be announced"))
    detail_rows = []
    if date_label:
        detail_rows.append(("When", date_label))
    if venue:
        detail_rows.append(("Where", venue))
    if data.get("countdown_label"):
        detail_rows.append(("Countdown",
                            _scrub(data["countdown_label"], 40)))
    if data.get("prize"):
        detail_rows.append(("Prize", _money(data["prize"])))
    if not detail_rows:
        detail_rows = [("When", "date to be announced"),
                       ("Where", "venue to be announced")]
    lineup_rows = lineup or [("Lineup", "to be announced")]
    scenes = [
        {"name": "opening", "headline": name,
         "body": tagline or "A festival worth showing up for.",
         "rows": detail_rows[:2],
         "alt": f"Opening: {name}."
                + (f" {tagline}" if tagline else "")
                + "".join(f" {k}: {v}." for k, v in detail_rows[:2])},
        {"name": "lineup", "headline": "The lineup",
         "body": (f"{len(lineup)} acts on the bill."
                  if lineup else "The bill is still being written."),
         "rows": lineup_rows,
         "alt": "Lineup: " + "; ".join(
             f"{k} ({v})" for k, v in lineup_rows) + "."},
        {"name": "detail", "headline": "The details",
         "body": "Everything you need before the gates.",
         "rows": detail_rows,
         "alt": "Details: " + "; ".join(
             f"{k}: {v}" for k, v in detail_rows) + "."},
        {"name": "finale", "headline": "See you there",
         "body": "Bring your people. The rest is music.",
         "rows": [("Festival", name)] + detail_rows[:2],
         "alt": f"Finale: see you at {name}."},
    ]
    buttons = _buttons(data.get("buttons"),
                       (("festival:lineup", "Lineup"),
                        ("festival:remind", "Remind me"),
                        ("festival:share", "Share")), "festival")
    return _build("festival", "festival", name, scenes, buttons,
                  tenant=str(tenant or "default"), day=day, theme=theme,
                  magnitude=magnitude, reduced_motion=reduced_motion,
                  accessible=accessible, hemisphere=hemisphere,
                  climate=climate)


def arena_card(data: dict, *, tenant: str = "default",
               day: date | None = None, theme: str | None = None,
               magnitude: float = 0.7,
               reduced_motion: bool = False,
               accessible: bool = False,
               hemisphere: str = "north",
               climate: str = "temperate") -> Storyboard:
    """An arena moment as a storyboard: opening → detail → verdict
    → finale.  Data: moment (versus|champion|comeback|streak|
    result), title?, subject?, a?, b?, winner?, score?, streak?,
    prize_pool?, rows?, buttons?.  No winner in the data = "to
    play"; a winner is never invented."""
    if not isinstance(data, dict):
        raise MotionCardError("arena card needs a data dict")
    moment = str(data.get("moment") or "result").lower()
    if moment not in ARENA_MOMENTS:
        raise MotionCardError(
            f"unknown arena moment {moment!r}; have {list(ARENA_MOMENTS)}")
    day = day or date.today()
    subject = scrub_name(data.get("subject"), "Champion")
    a = scrub_name(data.get("a"), "Challenger")
    b = scrub_name(data.get("b"), "Defender")
    winner = (scrub_name(data["winner"], "")
              if data.get("winner") else "")
    score = _scrub(data.get("score"), 30)
    title = _scrub(data.get("title"), 70) or {
        "versus": f"{a} vs {b}",
        "champion": f"{winner or subject} takes the crown",
        "comeback": f"{subject} comes back",
        "streak": f"{subject} keeps the streak",
        "result": f"{subject}: the result"}[moment]
    rows: list[tuple[str, str]] = []
    for row in list(data.get("rows") or [])[:6]:
        if isinstance(row, dict):
            rows.append((_scrub(row.get("label"), 40),
                         _scrub(row.get("value"), 60)))
        elif isinstance(row, (list, tuple)) and len(row) == 2:
            rows.append((_scrub(row[0], 40), _scrub(row[1], 60)))
    rows = [(k, v) for k, v in rows if k and v]
    if score:
        rows.insert(0, ("Score", score))
    if data.get("streak"):
        rows.append(("Streak", f"{_scrub(data['streak'], 20)} in a row"))
    if data.get("prize_pool"):
        rows.append(("Prize pool", _money(data["prize_pool"])))
    if not rows:
        rows = [("Match", f"{a} vs {b}")] if moment == "versus" \
            else [("Subject", subject)]
    verdict_head = (f"{winner} wins" if winner else "Still to play")
    verdict_body = (f"Final score {score}." if winner and score
                    else "The result is recorded." if winner
                    else "No winner yet — the arena decides.")
    scenes = [
        {"name": "opening", "headline": title,
         "body": {"versus": "Two names, one arena.",
                  "champion": "A crown changes hands tonight.",
                  "comeback": "Down, not out. Watch this.",
                  "streak": "Consistency is its own spectacle.",
                  "result": "The arena has spoken."}[moment],
         "rows": rows[:2],
         "alt": f"Opening: {title}."},
        {"name": "detail", "headline": "The tale of the tape",
         "body": "The numbers behind the noise.",
         "rows": rows,
         "alt": "Details: " + "; ".join(
             f"{k}: {v}" for k, v in rows) + "."},
        {"name": "verdict", "headline": verdict_head,
         "body": verdict_body, "rows": rows[:3],
         "alt": f"Verdict: {verdict_head}. {verdict_body}"},
        {"name": "finale",
         "headline": "Run it back" if winner else "Your move",
         "body": ("Rematch, share, or take the crown yourself."
                  if winner else "Join, watch, or challenge next."),
         "rows": [("Moment", moment), ("Title", title)],
         "alt": "Finale: " + ("run it back." if winner
                              else "your move.")},
    ]
    buttons = _buttons(data.get("buttons"),
                       (("arena:rematch", "Rematch"),
                        ("arena:share", "Share"),
                        ("arena:play", "Play")), "arena")
    return _build("arena", moment, title, scenes, buttons,
                  tenant=str(tenant or "default"), day=day, theme=theme,
                  magnitude=magnitude, reduced_motion=reduced_motion,
                  accessible=accessible, hemisphere=hemisphere,
                  climate=climate)


# ------------------------------------------------------------------
# 4. Flash + WCAG audit + critique (measured on the artefact)
# ------------------------------------------------------------------

def luminance_series(sb: Storyboard, *, sample_ms: int = 50) -> list[dict]:
    """Sampled mean-luminance over the storyboard.  Scene grounds
    are constant and particles fade once, so an honest generated
    card is flat — the audit proves it instead of assuming it."""
    out = []
    t = 0
    while t <= sb.total_duration_ms:
        scene = next((s for s in sb.scenes if s.start_ms <= t < s.end_ms),
                     sb.scenes[-1])
        fade = 0.0
        if scene.motion["particles"] and not sb.reduced_motion:
            progress = (t - scene.start_ms) / max(1, scene.duration_ms)
            fade = 0.03 * math.sin(math.pi * progress)  # one swell
        out.append({"t_ms": t,
                    "luminance": round(min(1.0, scene.luminance + fade), 4)})
        t += sample_ms
    return out


def analyse_flash(samples: Sequence[dict], *,
                  sample_ms: int = 50) -> dict:
    """Count flashes in a luminance series (WCAG 2.3.1, simplified
    and labelled): a flash is a pair of opposing luminance changes
    of >=0.10.  Returns the worst 1-second flash rate."""
    changes: list[tuple[int, int]] = []      # (t_ms, direction)
    for prev, cur in zip(samples, samples[1:]):
        delta = cur["luminance"] - prev["luminance"]
        if abs(delta) >= 0.10:
            changes.append((cur["t_ms"], 1 if delta > 0 else -1))
    flash_times = []
    i = 0
    while i + 1 < len(changes):
        if changes[i][1] != changes[i + 1][1]:
            flash_times.append(changes[i + 1][0])
            i += 2
        else:
            i += 1
    worst = 0
    for t in flash_times:
        worst = max(worst, sum(1 for u in flash_times
                               if t <= u < t + 1000))
    return {"flashes": len(flash_times), "worst_flash_hz": float(worst),
            "cap_hz": MAX_FLASH_HZ, "ok": worst <= MAX_FLASH_HZ,
            "method": "opposing >=0.10 luminance changes, worst 1s "
                      "window (WCAG 2.3.1 simplified)"}


def audit_storyboard(sb: Storyboard) -> dict:
    """Re-measure the finished storyboard: contrast per zone,
    sampled flash, vestibular budget, reading dwell, styled load,
    alt coverage, button caps.  Findings are errors, not garnish."""
    findings: list[dict] = []
    pairs = []
    for scene in sb.scenes:
        for zone in scene.zones:
            ratio = contrast_ratio(zone["ink"], zone["ground"])
            floor = 3.0 if zone["size_px"] >= 34 else 4.5
            pairs.append({"scene": scene.name, "role": zone["role"],
                          "ratio": ratio, "floor": floor})
            if ratio < floor:
                findings.append({
                    "rule": "contrast", "severity": "error",
                    "detail": f"{scene.name}/{zone['role']} "
                              f"{ratio} < {floor}"})
        needed = scene.kinetic["reveal_ms"] + scene_dwell_ms(
            scene.headline, scene.body, scene.rows)
        if scene.duration_ms < needed:
            findings.append({
                "rule": "reading-dwell", "severity": "error",
                "detail": f"{scene.name} dwells {scene.duration_ms}ms, "
                          f"needs {needed}ms to read"})
        if scene.headline.split()[0].lower() not in \
                sb.alt_text.lower():
            findings.append({
                "rule": "alt-coverage", "severity": "error",
                "detail": f"{scene.name} headline missing from alt"})
    flash = analyse_flash(luminance_series(sb))
    if not flash["ok"]:
        findings.append({"rule": "flash", "severity": "error",
                         "detail": f"{flash['worst_flash_hz']}/s > "
                                   f"{MAX_FLASH_HZ}/s (WCAG 2.3.1)"})
    vest = sb.choreography["vestibular"]
    if not vest["budget_ok"] and not sb.reduced_motion:
        findings.append({"rule": "vestibular", "severity": "error",
                         "detail": f"load {vest['score']} over budget"})
    if sb.reduced_motion and (sb.choreography["travel_px"]
                              or sb.choreography["particle_count"]):
        findings.append({"rule": "reduced-motion", "severity": "error",
                         "detail": "reduced storyboard still moves"})
    if len(sb.buttons) > _WA_LIST_CAP:
        findings.append({"rule": "buttons", "severity": "error",
                         "detail": "over the WhatsApp list cap"})
    text_audit = audit_text(sb.text_storyboard(),
                            reduced_motion=sb.reduced_motion)
    score = max(0.0, 100.0 - 25 * len(
        [f for f in findings if f["severity"] == "error"]))
    aaa = all(p["ratio"] >= 7.0 for p in pairs if p["floor"] == 4.5)
    return {"ok": not findings, "score": score,
            "wcag": "AAA" if aaa else "AA",
            "contrast_pairs": len(pairs),
            "min_ratio": min((p["ratio"] for p in pairs), default=None),
            "pairs": pairs, "flash": flash, "vestibular": vest,
            "text_audit": text_audit.to_dict(),
            "alt_chars": len(sb.alt_text),
            "accessible_twin_chars": len(accessible_text(
                sb.text_storyboard())),
            "findings": findings,
            "fingerprint": sb.fingerprint}


def critique_storyboard(sb: Storyboard) -> dict:
    """Computed critique from the artefact's geometry and timing —
    hierarchy, balance, rhythm, typography, motion, accessibility
    (a gate, not a dimension to average away)."""
    audit = audit_storyboard(sb)
    zones = sb.scenes[0].zones
    head = next(z for z in zones if z["role"] == "headline")
    body = next(z for z in zones if z["role"] == "body")
    hierarchy = min(100.0, 40 + (head["size_px"] / body["size_px"]) * 22
                    + head["weight"] * 18)
    weights = [z["weight"] for z in zones]
    balance = max(0.0, 100.0 - (max(weights) - min(weights)) * 55)
    durations = [s.duration_ms for s in sb.scenes]
    rhythm = 100.0 if len(set(durations)) > 1 else 55.0
    dims = {
        "hierarchy": round(hierarchy, 1),
        "balance": round(balance, 1),
        "rhythm": rhythm,
        "typography": round(float(sb.typography["score"]), 1),
        "motion": round(100.0 - sb.choreography["vestibular"]["score"]
                        * 0.5, 1),
        "creativity": round(min(100.0, 45
                                + len(set(sb.choreography["motif_run"])) * 9
                                + sb.choreography["particle_count"]), 1),
        "accessibility": round(float(audit["score"]), 1),
    }
    overall = round(sum(dims.values()) / len(dims), 1)
    return {"dimensions": dims, "overall": overall,
            "accessibility_gate_ok": bool(audit["ok"]),
            "verdict": ("ship-shaped (fake legs; live proof owed)"
                        if audit["ok"] and overall >= 65
                        else "blocked: accessibility gate"
                        if not audit["ok"]
                        else "needs another design pass")}


# ------------------------------------------------------------------
# 5. Preview packets + honest WA/TG legs (fake transport only)
# ------------------------------------------------------------------

def build_preview_packet(sb: Storyboard, *,
                         channels: Iterable[str] = ("whatsapp",
                                                    "telegram",
                                                    "numbered")) -> dict:
    """Text + contact-sheet SVG + poster + alt, with per-channel
    legs that name their gaps.  Nothing is sent from here."""
    contact = sb.contact_sheet_svg()
    poster = sb.poster_svg()
    text = sb.text_storyboard()
    caption = (f"{sb.scenes[0].kinetic['headline_styled']}\n"
               f"(plain: {sb.title})\n{sb.decor_line}")
    legs: dict[str, Any] = {}
    for channel in channels:
        if channel == "telegram":
            # Live-edit schedule: one frame per scene, spaced for
            # the edit budget; the final frame is complete even if
            # every earlier edit is dropped by the route.
            frames, at = [], 0
            for scene in sb.scenes:
                frames.append({
                    "at_ms": at, "scene": scene.name,
                    "text": f"{scene.kinetic['headline_styled']}\n"
                            f"{scene.body}"})
                at += max(_TG_EDIT_SPACING_MS, scene.duration_ms)
            keyboard, row, omitted = [], [], []
            for bid, label in sb.buttons:
                if len(bid.encode()) > _TG_CALLBACK_MAX_BYTES:
                    omitted.append(bid)     # omitted, never truncated
                    continue
                row.append({"text": label, "callback_data": bid})
                if len(row) == 2:
                    keyboard.append(row)
                    row = []
            if row:
                keyboard.append(row)
            legs[channel] = {
                "channel": channel, "kind": "live_edit_storyboard",
                "frames": frames, "edit_budget": len(frames),
                "edit_spacing_ms": _TG_EDIT_SPACING_MS,
                "final_frame_is_complete": True,
                "poster_svg": poster, "caption": caption,
                "reply_markup": {"inline_keyboard": keyboard},
                "omitted_buttons": omitted,
                "fallback_text": text,
                "gaps": [] if not omitted else
                        ["over-budget callbacks omitted, listed"],
            }
        elif channel == "whatsapp":
            sticker_ok = (not sb.reduced_motion
                          and sb.total_duration_ms <= _STICKER_MAX_MS)
            leg: dict[str, Any] = {
                "channel": channel,
                "kind": "animated_sticker_plus_poster"
                        if sticker_ok else "poster_plus_caption",
                "poster_svg": poster, "caption": caption,
                "fallback_text": text, "live_edit": False,
                "gaps": ["no live edit on WhatsApp route; motion "
                         "rides the sticker spec, text arrives "
                         "complete"],
            }
            if sticker_ok:
                leg["sticker"] = {
                    "format": "webp-spec", "size_px": 512, "fps": 12,
                    "duration_ms": sb.total_duration_ms,
                    "loops": 1, "alt_text": sb.alt_text,
                    "status": "spec only — no sticker bytes rendered "
                              "in this wave, labelled not faked"}
            else:
                leg["gaps"].append(
                    "reduced motion" if sb.reduced_motion else
                    f"storyboard {sb.total_duration_ms}ms over the "
                    f"house sticker cap {_STICKER_MAX_MS}ms; poster "
                    "carries it, nothing truncated silently")
            if len(sb.buttons) <= _WA_BUTTON_CAP:
                leg["buttons"] = [{"id": bid, "title": label[:20]}
                                  for bid, label in sb.buttons]
            else:
                leg["kind"] = "poster_plus_list"
                leg["rows"] = [{"id": bid, "title": label[:24]}
                               for bid, label
                               in sb.buttons[:_WA_LIST_CAP]]
                leg["gaps"].append(
                    "reply buttons cap at 3; list rows carry the rest")
            legs[channel] = leg
        elif channel == "numbered":
            legs[channel] = {"channel": channel, "kind": "text",
                             "text": text, "alt_text": sb.alt_text}
        else:
            raise MotionCardError(f"unknown channel {channel!r}")
    packet = {
        "kind": sb.kind, "moment": sb.moment, "title": sb.title,
        "theme": sb.theme, "display": sb.display,
        "storyboard": sb.to_dict(include_svg=False),
        "contact_sheet_svg": contact, "poster_svg": poster,
        "text": text, "plain_text": plain_text(text),
        "accessible_text": accessible_text(text),
        "alt_text": sb.alt_text, "caption": caption,
        "legs": legs, "audit": audit_storyboard(sb),
        "critique": critique_storyboard(sb),
        "fingerprint": sb.fingerprint,
        "fake_transport_only": True,
        "live_proof": "owed — no real WA/TG send from here",
    }
    json.dumps(packet)          # serialisable or it is a bug
    return packet


class FakeMotionTransport:
    """Records legs; dedupes on (fingerprint, channel, recipient).
    ``fail`` names channels that raise, for failure-path tests."""

    def __init__(self, fail: Iterable[str] = ()):
        self.legs: list[dict] = []
        self._seen: set = set()
        self.fail = set(fail)

    def send(self, channel: str, leg: dict, *, recipient: str,
             fingerprint: str) -> dict:
        key = (fingerprint, channel, recipient)
        if key in self._seen:
            return {"channel": channel, "status": "deduped",
                    "recipient": recipient}
        if channel in self.fail:
            raise RuntimeError(f"fake transport failure: {channel}")
        self._seen.add(key)
        record = {"channel": channel, "status": "sent",
                  "recipient": recipient, "kind": leg.get("kind"),
                  "fingerprint": fingerprint, "fake": True}
        self.legs.append(record)
        return record


def deliver_motion_packet(packet: dict, transport=None, *,
                          recipient: str = "group") -> list[dict]:
    """Injected transport only.  No transport = pending (labelled);
    a raising leg = failed (labelled); other legs still go."""
    out = []
    for channel, leg in packet["legs"].items():
        if transport is None:
            out.append({"channel": channel, "status": "pending",
                        "recipient": recipient,
                        "reason": "no transport injected"})
            continue
        try:
            out.append(transport.send(
                channel, leg, recipient=recipient,
                fingerprint=packet["fingerprint"]))
        except Exception as exc:  # noqa: BLE001
            out.append({"channel": channel, "status": "failed",
                        "recipient": recipient,
                        "reason": f"{type(exc).__name__}: {exc}"})
    return out


# ------------------------------------------------------------------
# 6. A/B fun evaluation (powered, guardrailed)
# ------------------------------------------------------------------

def motion_variants(sb: Storyboard) -> tuple[Variant, ...]:
    """The three honest contenders for one storyboard: full kinetic,
    gentle kinetic, static poster.  A11y scores come from the audit
    and vestibular load, so the guardrail input is measured."""
    audit = audit_storyboard(sb)
    vest = sb.choreography["vestibular"]["score"]
    return (
        Variant("kinetic_full", 1.0,
                a11y_score=max(0.0, audit["score"] - vest * 0.15),
                params=(("magnitude", str(
                    sb.choreography["magnitude"])),
                        ("reduced_motion", "false"))),
        Variant("kinetic_gentle", 1.0,
                a11y_score=max(0.0, audit["score"] - vest * 0.05),
                params=(("magnitude", "0.3"),
                        ("reduced_motion", "false"))),
        Variant("static_poster", 1.0, a11y_score=audit["score"],
                params=(("magnitude", "0"),
                        ("reduced_motion", "true"))),
    )


_Z = {0.80: 0.842, 0.90: 1.282, 0.95: 1.645, 0.975: 1.960,
      0.99: 2.326}


def required_sample_size(*, baseline_rate: float, mde: float,
                         power: float = 0.80,
                         alpha: float = 0.05) -> int:
    """Per-variant exposures to detect an absolute lift of ``mde``
    over ``baseline_rate`` (two-proportion normal approximation).
    An under-powered experiment is a coin flip wearing a lab coat;
    this number is the price of a real answer."""
    if not 0 < baseline_rate < 1:
        raise MotionCardError("baseline_rate must be in (0, 1)")
    if mde <= 0 or baseline_rate + mde >= 1:
        raise MotionCardError("mde must be positive and reachable")
    z_alpha = _Z.get(round(1 - alpha / 2, 3))
    z_power = _Z.get(round(power, 2))
    if z_alpha is None or z_power is None:
        raise MotionCardError(
            f"unsupported power/alpha; power in "
            f"{sorted(k for k in _Z if k <= 0.9)}, alpha 0.05/0.10")
    p1, p2 = baseline_rate, baseline_rate + mde
    pooled = (p1 + p2) / 2
    n = ((z_alpha * math.sqrt(2 * pooled * (1 - pooled))
          + z_power * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2)))
         / mde) ** 2
    return int(math.ceil(n))


class FunExperiment:
    """A/B fun eval for one storyboard, with guardrails that bite:

    - assignment is deterministic per (tenant, user);
    - a reduced-motion person is *never* assigned full/gentle
      kinetic — they get the static poster, and their outcomes are
      counted in that variant honestly;
    - the winner needs the powered sample, statistical separation,
      the accessibility floor, and no complaint doubling (the
      wave-32 experiment rules, reused not reinvented);
    - fun itself is scored from return/completion/delight/
      complaints evidence, never vibes.
    """

    def __init__(self, sb: Storyboard, *, baseline_rate: float = 0.20,
                 mde: float = 0.03, power: float = 0.80):
        self.storyboard = sb
        self.required = required_sample_size(
            baseline_rate=baseline_rate, mde=mde, power=power)
        self.experiment = Experiment(
            name=f"motion-{sb.kind}-{sb.fingerprint}",
            variants=motion_variants(sb),
            min_sample_per_variant=self.required,
            a11y_floor=80.0)
        self._fun: dict[str, dict[str, int]] = {
            v.name: {"participants": 0, "returned": 0,
                     "completed": 0, "delight_hits": 0,
                     "complaints": 0}
            for v in self.experiment.variants}

    def assign(self, tenant: str, user: str, *,
               reduced_motion: bool = False) -> Variant:
        if reduced_motion:
            return next(v for v in self.experiment.variants
                        if v.name == "static_poster")
        return self.experiment.assign(tenant, user)

    def record(self, variant: str, event: str, n: int = 1) -> None:
        if event in ("exposures", "conversions", "complaints"):
            self.experiment.record(variant, event, n)
        if variant not in self._fun:
            raise MotionCardError(f"unknown variant {variant!r}")
        key = {"exposures": "participants",
               "returned_next_day": "returned",
               "completed": "completed",
               "delight_hits": "delight_hits",
               "complaints": "complaints"}.get(event)
        if key:
            self._fun[variant][key] += int(n)
        elif event != "conversions":
            raise MotionCardError(f"unknown event {event!r}")

    def report(self) -> dict:
        base = self.experiment.report()
        fun = {name: evaluate_fun(
            participants=f["participants"],
            returned_next_day=f["returned"], completed=f["completed"],
            delight_hits=f["delight_hits"],
            complaints=f["complaints"])
            for name, f in self._fun.items()}
        return {
            "experiment": base["experiment"],
            "required_sample_per_variant": self.required,
            "variants": base["variants"], "fun": fun,
            "winner": base["winner"], "reason": base["reason"],
            "guardrails": {
                "a11y_floor": self.experiment.a11y_floor,
                "reduced_motion_never_kinetic": True,
                "complaint_brake": True,
                "powered_sample_required": True},
            "verdict": (f"ship {base['winner']}" if base["winner"]
                        else f"no winner yet: {base['reason']}"),
        }


def plan_fun_experiment(sb: Storyboard, **kw) -> dict:
    """The plan before anyone is exposed: variants, required sample,
    guardrails — so the cost of a real answer is known up front."""
    exp = FunExperiment(sb, **kw)
    return {"storyboard_fingerprint": sb.fingerprint,
            "variants": [{"name": v.name,
                          "a11y_score": round(v.a11y_score, 1),
                          "params": dict(v.params)}
                         for v in exp.experiment.variants],
            "required_sample_per_variant": exp.required,
            "total_exposures_needed": exp.required * 3,
            "guardrails": exp.report()["guardrails"],
            "note": "fake evaluation only; live exposure is an "
                    "integrator decision with live proof owed"}


def motion_integrator_bundle() -> dict:
    """Declared surface (data only; no shared registry edited)."""
    return {
        "department": "designux.motion_cards",
        "kinds": list(COMPOSITION_KINDS),
        "arena_moments": list(ARENA_MOMENTS),
        "themes": list(THEME_NAMES),
        "rotation": "theme=None -> tenant rotation for the day",
        "renders": ["text_storyboard", "contact_sheet_svg",
                    "poster_svg", "alt_text", "narration_script"],
        "channels": ["whatsapp", "telegram", "numbered"],
        "generated": ["choreography", "easing", "kinetic_type",
                      "composition_zones", "decor_copy",
                      "type_scale_ratio"],
        "commands_proposed": [
            {"name": "festival_card", "kind": "festival",
             "wired": False},
            {"name": "arena_moment_card", "kind": "arena",
             "wired": False}],
        "delivery": "fake legs only; integrator wires packets into "
                    "the card photo lane / live-edit lane, live "
                    "proof with Stephanie owed",
    }
