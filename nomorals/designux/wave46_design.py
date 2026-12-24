"""Design deeper (Wave 46) — generative seasonal identity
evolution, a typography pairing engine, animated card storyboards,
arena-event delight moments, and unified WhatsApp/Telegram preview
packets, on top of the Wave 32/33 design department.

What already existed (inspected, not rebuilt): deterministic tenant/
season identity, the three rotating families Stephanie picked (Neon
Empire / Royal Ledger / Lagos Pop), WCAG palettes + repair, 22
Unicode fonts, rich cards (text/HTML/SVG + hooks), motion presets
with a flash cap, easter-egg delight with budgets, and per-family
theme previews.  What this wave adds is the *living* layer above
them:

* identity that **evolves through a season** — phase-aware accent
  drift, a generated epithet and motif ribbon, pattern density that
  swells mid-season — while the family stays recognisable and every
  text pair stays over its WCAG floor by construction;
* typography chosen by a **scored pairing engine** (readability,
  contrast-of-style, theme affinity, purpose fit, digit coverage,
  screen-reader load) instead of three fixed slots, with a modular
  type scale and an accessible mode that tightens every floor;
* **animated card specs**: a sampled storyboard, seeded particle
  choreography, an animated SVG (reduced-motion safe), and honest
  per-surface legs — Telegram live-edit ticker frames, WhatsApp
  animated-sticker/poster spec, web CSS, plain static twin;
* **delight moments tied to arena events** (comeback, photo finish,
  champion crowned, graceful defeat…), voiced per theme, scaled by
  magnitude, exactly-once per event id, cooldown + daily budget,
  and never fired into critical (payment/moderation/error) moments;
* **preview packets** that assemble all of it per platform with
  parity gaps named, button-tone/style honesty, chunk budgets,
  plain + accessible twins, a computed design critique, and fake
  transport legs only.

Standalone stdlib-only, imports only designux siblings, sends
nothing, persists nothing.  Docs: ``docs/WAVE46_DESIGN.md``.
"""
from __future__ import annotations

import colorsys
import hashlib
import html
import json
import math
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from .accessibility import accessible_text, audit_card, audit_text
from .cards import RichCard, audio_cue_spec
from .delight import CRITICAL_KINDS, seasonal_event
from .formatting import PLATFORMS, Block, Button, Message, render
from .icons import labelled
from .identity import (SEASONS, Palette, THEME_NAMES, VisualIdentity,
                       contrast_ratio, hex_to_rgb, repair_contrast,
                       rgb_to_hex, season_for, theme_family,
                       theme_for_day, theme_palette)
from .motion import MAX_FLASH_HZ, preset, ticker_frames
from .typography import FONTS, coverage, readability, style_text

__all__ = [
    "WAVE46_VERSION", "PURPOSES", "ARENA_EVENTS", "arena_event_names",
    "EvolvedIdentity", "season_phase", "evolve_identity",
    "evolution_timeline", "continuity",
    "TypographyPairing", "pair_typography", "best_pairing",
    "type_scale", "font_family_of",
    "AnimatedCardSpec", "animated_card_spec", "particle_spec",
    "DelightMoment", "delight_moment", "ArenaDelightEngine",
    "PreviewPacket", "preview_packet", "preview_all_themes",
    "critique_design", "FakeDesignTransport",
]

WAVE46_VERSION = 1

# ------------------------------------------------------------------
# small deterministic helpers
# ------------------------------------------------------------------

def _seed(*parts: object) -> bytes:
    return hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).digest()


def _pick(options, digest: bytes, offset: int = 0):
    return options[digest[offset % len(digest)] % len(options)]


def _hue(hex_colour: str) -> float:
    r, g, b = (c / 255 for c in hex_to_rgb(hex_colour))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360


def _shift_hue(hex_colour: str, degrees: float) -> str:
    r, g, b = (c / 255 for c in hex_to_rgb(hex_colour))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    r2, g2, b2 = colorsys.hls_to_rgb((h + degrees / 360) % 1.0, light, s)
    return rgb_to_hex((r2 * 255, g2 * 255, b2 * 255))


def _hue_delta(a: str, b: str) -> float:
    """Shortest-arc hue distance in degrees, 0..180."""
    d = abs(_hue(a) - _hue(b)) % 360
    return round(min(d, 360 - d), 2)


# ------------------------------------------------------------------
# 1. Generative seasonal identity evolution
# ------------------------------------------------------------------

_SEASON_MOTIF = {"spring": "❀", "summer": "☀", "autumn": "🍂",
                 "winter": "❄", "rainy": "🌧", "dry": "🌾",
                 "festival": "🎉", "neutral": "✦"}
_SEASON_NOUN = {"spring": "Bloom", "summer": "Solstice",
                "autumn": "Ember", "winter": "Frost",
                "rainy": "Monsoon", "dry": "Harmattan",
                "festival": "Carnival", "neutral": "Signature"}
_EPITHETS = {
    "neon": ("Circuit", "Voltage", "Midnight", "Signal", "Arcade",
             "Chrome", "Afterglow", "Static"),
    "royal": ("Velvet", "Gilded", "Ceremonial", "Ivory", "Regal",
              "Sealed", "Candlelit", "Heraldic"),
    "lagos_pop": ("Danfo", "Hibiscus", "Palm", "Sunlit", "Market",
                  "Highlife", "Coral", "Golden-Hour"),
}
_NEXT_TEMPERATE = {"winter": "spring", "spring": "summer",
                   "summer": "autumn", "autumn": "winter"}
_NEXT_TROPICAL = {"rainy": "dry", "dry": "rainy"}


def season_phase(day: date, hemisphere: str = "north",
                 climate: str = "temperate") -> tuple[str, float, str]:
    """(season, phase 0..1 through it, next_season) for a date.

    Temperate seasons are calendar quarters (winter crosses the year
    boundary honestly); tropical climates get the rainy/dry pair with
    their real lengths.  Phase is what lets identity *evolve* instead
    of snapping: early season leans in, mid-season swells, late
    season already hints at what is coming."""
    if climate == "tropical":
        season = season_for(day, hemisphere, climate)
        if season == "rainy":            # Apr..Oct
            start, end = date(day.year, 4, 1), date(day.year, 11, 1)
        elif day.month >= 11:            # dry Nov..Mar, started Nov
            start, end = date(day.year, 11, 1), date(day.year + 1, 4, 1)
        else:
            start, end = date(day.year - 1, 11, 1), date(day.year, 4, 1)
        nxt = _NEXT_TROPICAL[season]
    else:
        # Northern block containing the day, then flip the names for
        # the southern hemisphere (the block, hence phase, is shared).
        m = day.month
        if m == 12:
            start, end = date(day.year, 12, 1), date(day.year + 1, 3, 1)
            north = "winter"
        elif m in (1, 2):
            start, end = date(day.year - 1, 12, 1), date(day.year, 3, 1)
            north = "winter"
        elif m in (3, 4, 5):
            start, end = date(day.year, 3, 1), date(day.year, 6, 1)
            north = "spring"
        elif m in (6, 7, 8):
            start, end = date(day.year, 6, 1), date(day.year, 9, 1)
            north = "summer"
        else:
            start, end = date(day.year, 9, 1), date(day.year, 12, 1)
            north = "autumn"
        season = season_for(day, hemisphere, climate)
        nxt_north = _NEXT_TEMPERATE[north]
        nxt = ({"winter": "summer", "summer": "winter",
                "spring": "autumn", "autumn": "spring"}[nxt_north]
               if hemisphere == "south" else nxt_north)
    phase = (day - start).days / max(1, (end - start).days)
    return season, round(max(0.0, min(0.999, phase)), 4), nxt


@dataclass(frozen=True)
class EvolvedIdentity:
    """One tenant's look on one day, evolved within its season.

    The family (Neon Empire / Royal Ledger / Lagos Pop, rotating) is
    the surname; the epithet + season noun is the given name for this
    season; phase bends the accent, swells the motif ribbon and the
    pattern density.  Background/ink/muted never drift — legibility
    is the floor evolution stands on, not a variable it trades."""
    tenant: str
    theme: str
    display: str
    season: str
    next_season: str
    day: date
    phase: float
    generation: int
    epithet: str
    name: str
    dark: bool
    palette: dict
    swatches: dict
    fonts: dict
    motif: str
    ribbon: str
    divider: str
    pattern: str
    pattern_density: float
    hue_shift_deg: float
    fingerprint: str
    audit: dict
    reasons: tuple[str, ...] = ()

    def visual_identity(self) -> VisualIdentity:
        """The evolved look as a renderable Wave 32/33 identity."""
        return VisualIdentity(
            tenant=self.tenant, season=self.season,
            version=self.generation, palette=Palette(**self.palette),
            header_font=self.fonts["header"],
            body_font=self.fonts["body"],
            accent_font=self.fonts["accent"], divider=self.divider,
            motif=self.motif, mood=theme_family(self.theme).mood,
            dark=self.dark, theme=self.theme)

    def alt_text(self) -> str:
        pairs = self.audit["pairs"]
        return (f"{self.name}: {self.display} in {self.season}, "
                f"{int(self.phase * 100)}% through the season, "
                f"{'dark' if self.dark else 'light'} variant. "
                f"Motif ribbon {self.ribbon}. Pattern {self.pattern} "
                f"at {self.pattern_density:.0%} density. Fonts "
                f"{self.fonts['header']} / {self.fonts['body']} / "
                f"{self.fonts['accent']}. Text contrast "
                f"{pairs['ink_on_bg']}:1 (WCAG {self.audit['wcag']}).")

    def to_dict(self) -> dict:
        return {"tenant": self.tenant, "theme": self.theme,
                "display": self.display, "season": self.season,
                "next_season": self.next_season,
                "date": self.day.isoformat(), "phase": self.phase,
                "generation": self.generation,
                "epithet": self.epithet, "name": self.name,
                "dark": self.dark, "palette": dict(self.palette),
                "swatches": dict(self.swatches),
                "fonts": dict(self.fonts), "motif": self.motif,
                "ribbon": self.ribbon, "divider": self.divider,
                "pattern": self.pattern,
                "pattern_density": self.pattern_density,
                "hue_shift_deg": self.hue_shift_deg,
                "fingerprint": self.fingerprint,
                "audit": self.audit, "alt_text": self.alt_text(),
                "reasons": list(self.reasons)}


def _evolved_audit(palette: dict, swatches: dict) -> dict:
    pairs = {
        "ink_on_bg": (contrast_ratio(palette["ink"],
                                     palette["background"]), 4.5),
        "ink_on_surface": (contrast_ratio(palette["ink"],
                                          palette["surface"]), 4.5),
        "muted_on_bg": (contrast_ratio(palette["muted"],
                                       palette["background"]), 4.5),
        "accent_ink_on_accent": (
            contrast_ratio(palette["accent_ink"], palette["accent"]),
            4.5),
        "accent_on_bg": (contrast_ratio(palette["accent"],
                                        palette["background"]), 3.0),
        "secondary_on_bg": (contrast_ratio(swatches["secondary"],
                                           palette["background"]), 3.0),
        "tertiary_on_bg": (contrast_ratio(swatches["tertiary"],
                                          palette["background"]), 3.0),
    }
    findings = [{"rule": "contrast", "severity": "error",
                 "detail": f"{k} {v[0]} < {v[1]}"}
                for k, v in pairs.items() if v[0] < v[1]]
    aaa = all(pairs[p][0] >= 7.0 for p in
              ("ink_on_bg", "ink_on_surface", "muted_on_bg"))
    return {"ok": not findings, "wcag": "AAA" if aaa else "AA",
            "pairs": {k: v[0] for k, v in pairs.items()},
            "floors": {k: v[1] for k, v in pairs.items()},
            "labelled_not_colour_only": True, "findings": findings}


def evolve_identity(tenant: str, day: date | None = None, *,
                    theme: str | None = None,
                    season: str | None = None,
                    phase: float | None = None,
                    dark: bool | None = None,
                    hemisphere: str = "north",
                    climate: str = "temperate",
                    pinned: str | None = None) -> EvolvedIdentity:
    """The tenant's evolved identity for a day.

    Theme comes from the standing rotation (all three families,
    Stephanie's pick) unless pinned/explicit; season + phase come
    from the calendar unless overridden.  Deterministic: same inputs,
    same look, across restarts and surfaces."""
    tenant = str(tenant or "default").strip() or "default"
    day = day or date.today()
    derived_season, derived_phase, next_season = season_phase(
        day, hemisphere, climate)
    season = season if season in SEASONS else derived_season
    if season != derived_season:
        next_season = (_NEXT_TROPICAL.get(season)
                       or _NEXT_TEMPERATE.get(season, "neutral"))
    phase = derived_phase if phase is None else max(
        0.0, min(0.999, float(phase)))
    if theme is not None or pinned is not None:
        fam = theme_family(theme or pinned)
        source = "pinned" if pinned else "explicit theme"
    else:
        decision = theme_for_day(tenant, day, season=season,
                                 hemisphere=hemisphere,
                                 climate=climate)
        fam = theme_family(decision.theme)
        source = f"rotation ({decision.source})"
    dark = fam.default_dark if dark is None else bool(dark)

    # Season-instance year: winter/dry cross New Year, and the
    # epithet must not change mid-season just because the calendar
    # flipped — the season that started in December keeps its name
    # through February.
    season_year = day.year - 1 if (
        (season == "winter" and day.month in (1, 2))
        or (season == "dry" and day.month in (1, 2, 3))) else day.year
    digest = _seed("wave46-evolve", tenant, fam.name, season,
                   season_year)
    epithet = _pick(_EPITHETS[fam.name], digest, 0)
    generation = (season_year - 2026) * 4 + SEASONS.index(season) + 1

    # Accent drift: ±5° across the season plus a tenant-seeded ±3°,
    # so the look visibly travels without ever leaving the family.
    hue_shift = round((phase - 0.5) * 10 + (digest[1] % 7) - 3, 2)
    base = theme_palette(fam, season, dark, tenant)
    accent = repair_contrast(_shift_hue(base.accent, hue_shift),
                             base.background, 3.5)
    palette = {
        "background": base.background, "surface": base.surface,
        "ink": repair_contrast(base.ink, base.background),
        "accent": accent,
        "accent_ink": repair_contrast(base.accent_ink, accent),
        "muted": repair_contrast(base.muted, base.background),
        "success": base.success, "warning": base.warning,
        "danger": base.danger,
    }
    sw = dict(fam.swatches(dark))
    swatches = {
        "background": palette["background"],
        "surface": palette["surface"], "ink": palette["ink"],
        "accent": accent,
        "secondary": repair_contrast(
            _shift_hue(sw["secondary"], -hue_shift / 2),
            base.background, 3.0),
        "tertiary": repair_contrast(
            _shift_hue(sw["tertiary"], hue_shift / 2),
            base.background, 3.0),
        "muted": palette["muted"],
    }

    # Motif ribbon: generated, seeded, density swells mid-season.
    density = round(0.35 + 0.5 * math.sin(math.pi * phase), 3)
    length = 7 + round(density * 8)                # 10..15 marks
    marks = fam.motifs + (_SEASON_MOTIF[season],)
    ribbon = "".join(marks[digest[2 + i % 30] % len(marks)]
                     for i in range(length))
    if fam.motif not in ribbon:                    # family mark present
        ribbon = fam.motif + ribbon[1:]
    divider = f"{ribbon[:3]} {fam.motif} {ribbon[-3:]}"
    name = f"{fam.display} · {epithet} {_SEASON_NOUN[season]}"
    fingerprint = hashlib.sha256("|".join([
        tenant, fam.name, season, day.isoformat(), f"{phase:.2f}",
        accent, ribbon, epithet]).encode()).hexdigest()[:16]
    reasons = (
        f"{source}: {fam.display} ({fam.tagline})",
        f"{season} at {int(phase * 100)}% — {epithet} "
        f"{_SEASON_NOUN[season]} generation {generation}",
        f"accent drift {hue_shift:+.1f}° within family, "
        "contrast-repaired to WCAG floors",
        f"next season {next_season} already hinted in the ribbon",
    )
    return EvolvedIdentity(
        tenant=tenant, theme=fam.name, display=fam.display,
        season=season, next_season=next_season, day=day, phase=phase,
        generation=generation, epithet=epithet, name=name, dark=dark,
        palette=palette, swatches=swatches,
        fonts={"header": fam.header_font, "body": fam.body_font,
               "accent": fam.accent_font},
        motif=fam.motif, ribbon=ribbon, divider=divider,
        pattern=fam.pattern, pattern_density=density,
        hue_shift_deg=hue_shift, fingerprint=fingerprint,
        audit=_evolved_audit(palette, swatches), reasons=reasons)


def evolution_timeline(tenant: str, start: date, days: int = 28, *,
                       step_days: int = 7, **kw) -> list[EvolvedIdentity]:
    """The look travelling: sampled evolved identities across a span
    (rotation turns, seasons turn, phase drifts — all visible)."""
    step = max(1, int(step_days))
    return [evolve_identity(tenant, start + timedelta(days=i), **kw)
            for i in range(0, max(0, int(days)), step)]


def continuity(a: EvolvedIdentity, b: EvolvedIdentity) -> dict:
    """How recognisably the same tenant b is after a: same family and
    small accent travel = continuity; a rotation turn is a costume
    change, named as such, not a new stranger."""
    delta = _hue_delta(a.palette["accent"], b.palette["accent"])
    same_theme = a.theme == b.theme
    score = round(max(0.0, min(1.0,
                      (0.55 if same_theme else 0.15)
                      + 0.45 * max(0.0, 1 - delta / 90))), 3)
    verdict = ("same family, gentle drift" if same_theme and delta <= 20
               else "same family, bold drift" if same_theme
               else "rotation turn — new family, same tenant")
    return {"score": score, "same_theme": same_theme,
            "accent_hue_delta_deg": delta,
            "season_changed": a.season != b.season, "verdict": verdict}


# ------------------------------------------------------------------
# 2. Typography pairing engine
# ------------------------------------------------------------------

PURPOSES = ("announcement", "arena_result", "celebration", "ledger",
            "quest", "welcome", "profile")

# purpose -> (favoured header families, favoured accent families,
#             numeric weight, playfulness weight)
_PURPOSE_PROFILE = {
    "announcement": ({"sans", "serif"}, {"sans", "smallcaps"}, 0.2, 0.2),
    "arena_result": ({"sans", "mono"}, {"mono", "sans"}, 1.0, 0.4),
    "celebration": ({"enclosed", "script", "sans"}, {"enclosed", "script"}, 0.3, 1.0),
    "ledger": ({"serif", "mono"}, {"mono", "serif"}, 1.0, 0.0),
    "quest": ({"fraktur", "serif"}, {"script", "serif"}, 0.2, 0.6),
    "welcome": ({"script", "serif", "sans"}, {"script", "smallcaps"}, 0.0, 0.5),
    "profile": ({"serif", "sans", "double"}, {"smallcaps", "sans"}, 0.4, 0.3),
}


def font_family_of(font: str) -> str:
    """Coarse type family of a Unicode font in the registry."""
    name = str(font or "")
    if name.startswith("serif"):
        return "serif"
    if name.startswith("sans"):
        return "sans"
    if name.startswith("script"):
        return "script"
    if name.startswith("fraktur"):
        return "fraktur"
    if name in ("circled", "negative_circled", "squared",
                "negative_squared"):
        return "enclosed"
    if name == "monospace":
        return "mono"
    if name == "double_struck":
        return "double"
    if name == "smallcaps":
        return "smallcaps"
    if name == "fullwidth":
        return "fullwidth"
    if name in ("superscript", "subscript"):
        return "script-position"
    return "plain"


def type_scale(base_px: float = 16.0, ratio: float = 1.25) -> dict:
    """Modular type scale with WCAG-conscious floors: body never
    under 16px-equivalent by default, body line-height 1.5 (WCAG
    1.4.12 text-spacing headroom), measure capped for chat columns,
    touch targets at the house 44px."""
    base, ratio = float(base_px), float(ratio)
    if base < 14:
        raise ValueError("base_px under 14 breaks the legibility floor")
    if not 1.125 <= ratio <= 1.618:
        raise ValueError("ratio must be a sane modular step 1.125..1.618")
    roles = {}
    for role, step, lh, ls in (
            ("caption", -1, 1.45, "0.01em"), ("body", 0, 1.5, "0"),
            ("subhead", 1, 1.3, "0"), ("headline", 2, 1.15, "-0.01em"),
            ("display", 3, 1.05, "-0.02em")):
        size = round(base * ratio ** step, 1)
        roles[role] = {"size_px": size,
                       "line_height": lh,
                       "line_height_px": round(size * lh, 1),
                       "letter_spacing": ls}
    return {"base_px": base, "ratio": ratio, "roles": roles,
            "measure_ch": 66, "min_touch_target_px": 44,
            "wcag": {"body_min_px": 16, "line_height_min": 1.5,
                     "text_spacing": "1.4.12 headroom kept"}}


@dataclass(frozen=True)
class TypographyPairing:
    """A scored header/body/accent trio for a theme + purpose, with
    the score broken down so the choice is auditable, a live sample
    (plain twin always attached), the modular scale it ships at, and
    the fallback chain when a surface cannot render styled alphabets."""
    header: str
    body: str
    accent: str
    theme: str
    purpose: str
    score: float
    breakdown: dict
    reasons: tuple[str, ...]
    sample: dict
    scale: dict
    fallbacks: dict
    accessible: bool = False

    def to_dict(self) -> dict:
        return {"header": self.header, "body": self.body,
                "accent": self.accent, "theme": self.theme,
                "purpose": self.purpose, "score": self.score,
                "breakdown": dict(self.breakdown),
                "reasons": list(self.reasons),
                "sample": dict(self.sample), "scale": self.scale,
                "fallbacks": dict(self.fallbacks),
                "accessible": self.accessible}


def _pairing_candidates(accessible: bool):
    headers, bodies, accents = [], [], []
    for name, spec in FONTS.items():
        if spec.screen_reader == "poor":
            continue                    # super/sub: never load-bearing
        if spec.role in ("display", "playful", "accent") \
                and spec.readability >= (0.85 if accessible else 0.60):
            headers.append(name)
        if spec.readability >= 0.85 and spec.role in (
                "body", "numeric") and (
                not accessible or name in ("plain", "sans")):
            bodies.append(name)
        if spec.readability >= (0.85 if accessible else 0.55) \
                and spec.role in ("accent", "playful", "body",
                                  "numeric", "display"):
            accents.append(name)
    return headers, bodies, accents


def pair_typography(theme: str = "neon", purpose: str = "announcement",
                    sample: str = "Arena Champion 2026", *,
                    accessible: bool = False,
                    top: int = 5) -> list[TypographyPairing]:
    """Rank header/body/accent trios for a theme + purpose.

    Scoring (0..100, broken down per pairing): readability of the
    trio (body weighted heaviest — a styled paragraph is a wall),
    contrast-of-style (different families, or same family with a
    weight step), theme affinity (the family's own trio earns its
    slots, it is not handed them), purpose fit (numeric legibility
    for results/ledgers, playfulness for celebrations, ceremony for
    quests), coverage of the actual sample text incl. digits, and a
    screen-reader load penalty.  Accessible mode raises every floor:
    headers must read at 0.85+, body is plain/sans only."""
    fam = theme_family(theme)
    if purpose not in _PURPOSE_PROFILE:
        raise ValueError(f"unknown purpose {purpose!r}; "
                         f"have {list(PURPOSES)}")
    sample = str(sample or "Arena Champion")[:80]
    fav_head, fav_acc, numeric_w, play_w = _PURPOSE_PROFILE[purpose]
    has_digits = any(c.isdigit() for c in sample)
    headers, bodies, accents = _pairing_candidates(accessible)
    scored: list[tuple[float, str, str, str, dict]] = []
    for header in headers:
        hs = FONTS[header]
        for body in bodies:
            bs = FONTS[body]
            for accent in accents:
                acs = FONTS[accent]
                read = (0.30 * hs.readability + 0.50 * bs.readability
                        + 0.20 * acs.readability) * 34
                hf, bf, af = (font_family_of(header),
                              font_family_of(body),
                              font_family_of(accent))
                if hf != bf and af not in (hf, bf):
                    contrast = 16.0     # three voices, clear hierarchy
                elif hf != bf:
                    contrast = 13.0
                elif "bold" in header and "bold" not in body:
                    contrast = 11.0     # same family, weight step
                else:
                    contrast = 5.0      # mush: everything one voice
                affinity = (6.0 * (header == fam.header_font)
                            + 6.0 * (body == fam.body_font)
                            + 4.0 * (accent == fam.accent_font))
                purpose_fit = (
                    7.0 * (hf in fav_head) + 5.0 * (af in fav_acc)
                    + numeric_w * 6.0 * (hs.has_digits
                                         and bs.has_digits)
                    + play_w * 4.0 * (hs.role == "playful"
                                      or acs.role == "playful"))
                cover = 8.0 * (coverage(sample, header)
                               + coverage(sample, body)) / 2
                if has_digits and not bs.has_digits:
                    cover -= 4.0        # scores must render as scores
                sr = (4.0 if bs.screen_reader == "good" else 1.5) \
                    - (3.0 if body not in ("plain", "sans") else 0.0)
                breakdown = {
                    "readability": round(read, 2),
                    "contrast_of_style": contrast,
                    "theme_affinity": affinity,
                    "purpose_fit": round(purpose_fit, 2),
                    "coverage": round(cover, 2),
                    "screen_reader": sr,
                }
                total = round(sum(breakdown.values()), 2)
                scored.append((total, header, body, accent, breakdown))
    scored.sort(key=lambda row: (-row[0], row[1], row[2], row[3]))
    scale = type_scale()
    out: list[TypographyPairing] = []
    for total, header, body, accent, breakdown in scored[:max(1, int(top))]:
        reasons = []
        if header == fam.header_font:
            reasons.append(f"header is {fam.display}'s own voice")
        if body in ("plain", "sans"):
            reasons.append("body stays near-plain: paragraphs read, "
                           "headers perform")
        if FONTS[body].has_digits and has_digits:
            reasons.append("digits render in body font (scores stay "
                           "scores)")
        if font_family_of(header) != font_family_of(body):
            reasons.append("header/body family contrast gives hierarchy "
                           "without size alone")
        if accessible:
            reasons.append("accessible floors: header font prior "
                           ">=0.85, body plain/sans")
        out.append(TypographyPairing(
            header=header, body=body, accent=accent, theme=fam.name,
            purpose=purpose, score=total, breakdown=breakdown,
            reasons=tuple(reasons),
            sample={
                "header": style_text(sample.upper(), header),
                "body": style_text(
                    "The final round goes to the wire at 540 points.",
                    body),
                "accent": style_text("Season final", accent),
                "plain_twin": sample,
                "header_readability": readability(sample, header),
                "body_readability": readability(sample, body),
            },
            scale=scale,
            fallbacks={"header": [header, "plain"],
                       "body": [body, "plain"],
                       "accent": [accent, "plain"],
                       "note": "styled alphabets always ship with a "
                               "plain twin; surfaces that strip them "
                               "lose decoration, never meaning"},
            accessible=accessible))
    return out


def best_pairing(theme: str = "neon", purpose: str = "announcement",
                 sample: str = "Arena Champion 2026", *,
                 accessible: bool = False) -> TypographyPairing:
    return pair_typography(theme, purpose, sample,
                           accessible=accessible, top=1)[0]


# ------------------------------------------------------------------
# 3. Animated card specs (storyboard + particles + surface legs)
# ------------------------------------------------------------------

def particle_spec(evolved: EvolvedIdentity, *, intensity: float = 0.5,
                  seed_text: str = "",
                  reduced_motion: bool = False) -> dict:
    """Seeded confetti choreography in the evolved palette.

    Deterministic per (tenant, theme, day, seed_text) so the same
    celebration replays identically on every surface; colours are
    contrast-repaired graphic swatches; shapes are the family's own
    motifs.  Reduced motion = zero particles, said plainly — the
    information was never in the confetti.  Opacity fades once over
    the full duration: no strobe, flash rate 0 by construction."""
    intensity = max(0.0, min(1.0, float(intensity)))
    if reduced_motion or intensity == 0:
        return {"count": 0, "particles": [], "flash_hz": 0.0,
                "reduced_motion": bool(reduced_motion),
                "note": "no particles; static poster carries the card"}
    count = min(48, 6 + round(42 * intensity))
    digest = _seed("wave46-particles", evolved.tenant, evolved.theme,
                   evolved.day.isoformat(), seed_text)
    colours = [evolved.swatches[k]
               for k in ("accent", "secondary", "tertiary")]
    fam = theme_family(evolved.theme)
    particles = []
    for i in range(count):
        b = _seed(digest, i)
        particles.append({
            "shape": fam.motifs[b[0] % len(fam.motifs)],
            "colour": colours[b[1] % len(colours)],
            "x_pct": round(b[2] / 255 * 100, 1),
            "y_pct": round(b[3] / 255 * 40, 1),
            "vx": round((b[4] / 255 - 0.5) * 60, 1),
            "vy": round(40 + b[5] / 255 * 80, 1),
            "delay_ms": int(b[6] / 255 * 300),
            "size_px": 6 + b[7] % 14,
            "rotation_deg": int(b[8] / 255 * 360),
        })
    return {"count": count, "particles": particles, "flash_hz": 0.0,
            "reduced_motion": False,
            "note": "single fade over duration; no strobe "
                    f"(cap {MAX_FLASH_HZ}/s, WCAG 2.3.1)"}


@dataclass(frozen=True)
class AnimatedCardSpec:
    """A card as a timed storyboard every surface can honour at its
    own fidelity — and degrade honestly where it cannot."""
    name: str
    card_kind: str
    title: str
    theme: str
    season: str
    duration_ms: int
    loops_effective: int
    frames: tuple[dict, ...]
    animation: dict
    reduced_animation: dict
    particles: dict
    svg: str
    poster_svg: str
    alt_text: str
    surfaces: dict
    flash_hz: float = 0.0

    def to_dict(self, include_svg: bool = True) -> dict:
        out = {"name": self.name, "card_kind": self.card_kind,
               "title": self.title, "theme": self.theme,
               "season": self.season,
               "duration_ms": self.duration_ms,
               "loops_effective": self.loops_effective,
               "flash_hz": self.flash_hz,
               "frames": [dict(f) for f in self.frames],
               "animation": self.animation,
               "reduced_animation": self.reduced_animation,
               "particles": self.particles,
               "alt_text": self.alt_text, "surfaces": self.surfaces}
        if include_svg:
            out["svg"] = self.svg
            out["poster_svg"] = self.poster_svg
        return out


def _animated_svg(card: RichCard, evolved: EvolvedIdentity,
                  particles: dict, duration_ms: int) -> str:
    poster = card.render_svg(evolved.visual_identity())
    if not particles["particles"]:
        return poster
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    bits = ["<style>@media (prefers-reduced-motion: reduce)"
            "{.w46-p{display:none}}</style>"]
    for p in particles["particles"][:24]:   # SVG leg caps the cast
        x, y = p["x_pct"] * 8, p["y_pct"] * 4.5
        bits.append(
            f"<text class='w46-p' x='{x:.0f}' y='{y:.0f}' "
            f"font-size='{p['size_px'] + 8}' fill='{p['colour']}' "
            f"opacity='0'>{esc(p['shape'])}"
            f"<animate attributeName='opacity' values='0;1;0' "
            f"dur='{duration_ms}ms' begin='{p['delay_ms']}ms' "
            f"fill='freeze'/>"
            f"<animateTransform attributeName='transform' "
            f"type='translate' from='0 0' "
            f"to='{p['vx']:.0f} {p['vy'] * 2:.0f}' "
            f"dur='{duration_ms}ms' begin='{p['delay_ms']}ms' "
            f"fill='freeze'/></text>")
    return poster.replace("</svg>", "".join(bits) + "</svg>")


def animated_card_spec(card: RichCard, evolved: EvolvedIdentity, *,
                       intensity: float = 0.5,
                       reduced_motion: bool = False,
                       seed_text: str = "") -> AnimatedCardSpec:
    """Storyboard + particles + per-surface legs for a rich card.

    Telegram gets live-edit ticker frames (edit-budget capped),
    WhatsApp gets an animated-sticker spec plus the static poster
    (no live edit on that route — named, not faked), web gets CSS
    with the reduced-motion media query, plain gets the static twin.
    Ambient presets that loop forever are capped at 3 loops here:
    delight ends, information stays."""
    spec = preset(card.animation, reduced_motion=reduced_motion)
    full = preset(card.animation)
    loops = 1 if reduced_motion else (3 if full.loops == 0
                                      else full.loops)
    particles = particle_spec(evolved, intensity=intensity,
                              seed_text=seed_text or card.title,
                              reduced_motion=reduced_motion)
    ticker = ticker_frames(card.title, spec, frames=6)
    frame_count = 1 if reduced_motion else 8
    frames = []
    for i in range(frame_count):
        progress = 1.0 if frame_count == 1 else i / (frame_count - 1)
        phase = ("enter" if progress < 0.35 else
                 "hold" if progress < 0.85 else "settle")
        ribbon = evolved.ribbon
        shift = i % max(1, len(ribbon))
        frames.append({
            "index": i, "t_ms": int(progress * spec.duration_ms),
            "progress": round(progress, 3), "phase": phase,
            "props": spec.sample(progress),
            "text_frame": ticker[min(i, len(ticker) - 1)]
            if not reduced_motion else card.title,
            "motif_frame": ribbon[shift:] + ribbon[:shift],
        })
    poster = card.render_svg(evolved.visual_identity())
    surfaces = {
        "telegram": {
            "mode": "live_edit_ticker" if not reduced_motion
                    else "static_final_frame",
            "frames": ticker if not reduced_motion else [card.title],
            "edit_budget": len(ticker) if not reduced_motion else 0,
            "final_frame_is_complete": True,
            "buttons": [b.to_dict("telegram") for b in card.buttons],
        },
        "whatsapp": {
            "mode": "animated_sticker_plus_poster"
                    if not reduced_motion else "poster_only",
            "sticker": {"format": "webp-spec", "size_px": 512,
                        "fps": 12, "duration_ms": spec.duration_ms,
                        "loops": loops,
                        "alt_text": card.alt_text()},
            "poster_fallback": True, "live_edit": False,
            "gap": "no live edit on WhatsApp route; animation rides "
                   "the sticker, text arrives complete",
            "buttons": [b.to_dict("whatsapp")
                        for b in card.buttons[:3]],
            "overflow_actions": [b.action for b in card.buttons[3:]],
        },
        "web": {"mode": "css", "css": full.css(),
                "reduced_motion_media_query": True},
        "plain": {"mode": "static_text",
                  "text": card.render_text(evolved.visual_identity()),
                  "alt_text": card.alt_text()},
    }
    return AnimatedCardSpec(
        name=f"{card.kind}-{card.animation}-{evolved.theme}",
        card_kind=card.kind, title=card.title, theme=evolved.theme,
        season=evolved.season, duration_ms=spec.duration_ms,
        loops_effective=loops, frames=tuple(frames),
        animation=spec.to_dict(),
        reduced_animation=full.reduced().to_dict(),
        particles=particles,
        svg=_animated_svg(card, evolved, particles, spec.duration_ms),
        poster_svg=poster, alt_text=card.alt_text(),
        surfaces=surfaces, flash_hz=spec.flash_hz)


# ------------------------------------------------------------------
# 4. Delight moments tied to arena events
# ------------------------------------------------------------------

def _ev(icon, animation, intensity, cooldown_s, audio, card_kind,
        buttons, neon, royal, lagos_pop):
    return {"icon": icon, "animation": animation,
            "base_intensity": intensity, "cooldown_s": cooldown_s,
            "audio": audio, "card_kind": card_kind,
            "buttons": buttons,
            "copy": {"neon": neon, "royal": royal,
                     "lagos_pop": lagos_pop}}


#: Arena moments worth a designed beat.  Copy is voiced per family:
#: the same comeback is a voltage surge in Neon Empire, a ledger
#: entry rewritten in Royal Ledger, and a street celebration in
#: Lagos Pop.  Defeat and draws get honour, never mockery — fun
#: rewards showing up, it never punishes absence or loss.
ARENA_EVENTS: dict[str, dict] = {
    "match_start": _ev(
        "game", "enter", 0.35, 300, "quest", "event",
        (("Watch", "arena watch"), ("Join", "arena join")),
        ("{subject} plugs in", "The grid hums. First move is live."),
        ("{subject} takes the floor", "The ledger opens a fresh page."),
        ("{subject} don enter", "Sun out, drums ready. Game on.")),
    "opening_move": _ev(
        "target", "pop", 0.4, 600, "quest", "event",
        (("Watch", "arena watch"),),
        ("{subject} strikes first", "Opening signal sent, loud and clean."),
        ("{subject} opens the account", "First entry, elegantly placed."),
        ("{subject} starts the dance", "First step lands right on beat.")),
    "comeback": _ev(
        "fire", "celebrate", 0.9, 900, "celebration", "celebration",
        (("Rematch", "arena rematch"), ("Share", "arena share")),
        ("{subject} surges back", "Down, not out. Voltage restored."),
        ("{subject} rewrites the ledger", "The balance tips, in ink."),
        ("{subject} no gree fall", "From behind to front — street magic.")),
    "upset": _ev(
        "star", "celebrate", 0.85, 900, "celebration", "celebration",
        (("Rematch", "arena rematch"), ("Share", "arena share")),
        ("{subject} breaks the bracket", "Nobody's model saw that coming."),
        ("{subject} unseats the favourite", "The court records a surprise."),
        ("{subject} scatter prediction", "Underdog today, headline tonight.")),
    "photo_finish": _ev(
        "clock", "ticker", 0.7, 600, "result", "result",
        (("Replay", "arena replay"), ("Rematch", "arena rematch")),
        ("{subject} by a pixel", "Photo finish. The frame does not lie."),
        ("{subject} by a hair", "Measured twice, sealed once."),
        ("{subject} by one breath", "So close the crowd felt it.")),
    "champion_crowned": _ev(
        "crown", "celebrate", 1.0, 1800, "celebration", "celebration",
        (("Rematch", "arena rematch"), ("Profile", "arena profile"),
         ("Share", "arena share")),
        ("{subject} owns the night city", "Champion. The empire lights up."),
        ("{subject} is crowned", "Entered in gold leaf, for the record."),
        ("{subject} na champion", "Crown on, sun out, whole street dancing.")),
    "streak_milestone": _ev(
        "streak", "pop", 0.65, 3600, "result", "profile",
        (("Profile", "arena profile"), ("Play", "arena play")),
        ("{subject} keeps the current", "The streak lives because you showed up."),
        ("{subject} keeps the seal", "Consistency, recorded with respect."),
        ("{subject} still dey shine", "Day after day — that is the flex.")),
    "personal_best": _ev(
        "gem", "pop", 0.7, 900, "result", "result",
        (("Share", "arena share"), ("Play", "arena play")),
        ("{subject} beats their own ghost", "New personal best on the board."),
        ("{subject} sets a new mark", "A personal best, entered in the ledger."),
        ("{subject} don pass yesterday", "New best. Growth looks good on you.")),
    "rivalry_rematch": _ev(
        "dice", "enter", 0.55, 600, "quest", "event",
        (("Join", "arena join"), ("Watch", "arena watch")),
        ("{subject} calls the rematch", "The rivalry reboots. Scores pending."),
        ("{subject} requests satisfaction", "Honour demands another sitting."),
        ("{subject} say run am again", "Rivalry no dey finish for one match.")),
    "quiet_hero": _ev(
        "heart", "shimmer", 0.5, 3600, "welcome", "profile",
        (("Profile", "arena profile"),),
        ("{subject}, the quiet signal", "No noise, all impact. Noted."),
        ("{subject}, unsung and recorded", "The ledger sees quiet work too."),
        ("{subject}, silent engine", "You carried more than the score showed.")),
    "honourable_draw": _ev(
        "draw", "enter", 0.45, 600, "result", "result",
        (("Rematch", "arena rematch"),),
        ("{subject} splits the signal", "Dead even. Both circuits intact."),
        ("{subject} shares the honours", "A draw, entered without shame."),
        ("{subject} share the sun", "Nobody lost the light today.")),
    "graceful_defeat": _ev(
        "shield", "enter", 0.3, 600, "welcome", "result",
        (("Rematch", "arena rematch"), ("Rest", "arena rest")),
        ("{subject} powers down with style", "A loss is data, not a verdict."),
        ("{subject} bows, unbroken", "The ledger keeps the lesson, not the shame."),
        ("{subject} go rise again", "Today no be final. Rest, then return.")),
    "season_rollover": _ev(
        "party", "celebrate", 0.8, 86400, "celebration", "announcement",
        (("Explore", "arena explore"), ("Play", "arena play")),
        ("{subject}: new season online", "Fresh grid, fresh legends to make."),
        ("{subject}: a new volume opens", "Last season sealed; the next begins."),
        ("{subject}: new season don land", "New colours, same fire. Enter.")),
    "level_up": _ev(
        "sparkle", "pop", 0.6, 900, "quest", "profile",
        (("Profile", "arena profile"), ("Play", "arena play")),
        ("{subject} levels up", "New tier unlocked. Signal stronger."),
        ("{subject} ascends a rank", "Promotion recorded in the ledger."),
        ("{subject} don level up", "New level, new respect. Keep going.")),
}


def arena_event_names() -> list[str]:
    return sorted(ARENA_EVENTS)


@dataclass(frozen=True)
class DelightMoment:
    """One designed beat for one arena event, in the tenant's
    current evolved voice.  Headline performs (styled), body reads
    (plain), alt/accessible twins carry the whole meaning."""
    event: str
    theme: str
    display: str
    season: str
    subject: str
    headline: str
    headline_plain: str
    body: str
    icon: str
    icon_labelled: str
    intensity: float
    animation: str
    particles: dict
    audio_cue: dict
    buttons: tuple[dict, ...]
    alt_text: str
    accessible: str
    cooldown_s: int
    budget_cost: int
    fingerprint: str
    seasonal: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"event": self.event, "theme": self.theme,
                "display": self.display, "season": self.season,
                "subject": self.subject, "headline": self.headline,
                "headline_plain": self.headline_plain,
                "body": self.body, "icon": self.icon,
                "icon_labelled": self.icon_labelled,
                "intensity": self.intensity,
                "animation": self.animation,
                "particles": self.particles,
                "audio_cue": self.audio_cue,
                "buttons": [dict(b) for b in self.buttons],
                "alt_text": self.alt_text,
                "accessible_text": self.accessible,
                "cooldown_s": self.cooldown_s,
                "budget_cost": self.budget_cost,
                "fingerprint": self.fingerprint,
                "seasonal": self.seasonal}


def _clean_subject(subject: str) -> str:
    cleaned = " ".join(str(subject or "").split())[:40].strip()
    return cleaned or "Champion"


def delight_moment(event: str, tenant: str = "default",
                   day: date | None = None, *,
                   theme: str | None = None,
                   evolved: EvolvedIdentity | None = None,
                   subject: str = "Champion",
                   magnitude: float = 0.5,
                   context_kind: str = "arena",
                   reduced_motion: bool = False,
                   hemisphere: str = "north",
                   climate: str = "temperate") -> DelightMoment | None:
    """Build the moment, or None when the context forbids delight.

    Critical kinds (error/moderation/payment/security/refusal) are
    never interrupted — the Wave 32 rule, kept.  Magnitude (how big
    the win/comeback actually was, 0..1) scales intensity and
    particles, capped: a friendly win does not get a coronation.
    Unknown events are loud, never guessed."""
    if event not in ARENA_EVENTS:
        raise ValueError(f"unknown arena event {event!r}; "
                         f"have {arena_event_names()}")
    if context_kind in CRITICAL_KINDS:
        return None
    day = day or date.today()
    evolved = evolved or evolve_identity(
        tenant, day, theme=theme, hemisphere=hemisphere,
        climate=climate)
    spec = ARENA_EVENTS[event]
    subject = _clean_subject(subject)
    magnitude = max(0.0, min(1.0, float(magnitude)))
    intensity = round(min(1.0, spec["base_intensity"]
                          * (0.6 + 0.8 * magnitude)), 3)
    headline_t, body_t = spec["copy"][evolved.theme]
    headline_plain = headline_t.format(subject=subject)
    body = body_t.format(subject=subject)
    fam = theme_family(evolved.theme)
    headline = style_text(headline_plain, fam.header_font)
    buttons = tuple(Button(label, action).to_dict("telegram")
                    for label, action in spec["buttons"])
    fingerprint = hashlib.sha256("|".join([
        evolved.tenant, event, evolved.theme, day.isoformat(),
        subject, f"{magnitude:.2f}"]).encode()).hexdigest()[:16]
    alt = (f"{labelled(spec['icon'], headline_plain)}. {body} "
           f"{evolved.display} theme, {evolved.season} season.")
    return DelightMoment(
        event=event, theme=evolved.theme, display=evolved.display,
        season=evolved.season, subject=subject, headline=headline,
        headline_plain=headline_plain, body=body, icon=spec["icon"],
        icon_labelled=labelled(spec["icon"], headline_plain),
        intensity=intensity, animation=spec["animation"],
        particles=particle_spec(evolved, intensity=intensity,
                                seed_text=event,
                                reduced_motion=reduced_motion),
        audio_cue=audio_cue_spec(spec["audio"],
                                 evolved.visual_identity()),
        buttons=buttons, alt_text=alt,
        accessible=accessible_text(f"{headline_plain}. {body}"),
        cooldown_s=spec["cooldown_s"], budget_cost=1,
        fingerprint=fingerprint,
        seasonal=seasonal_event(evolved.season, evolved.tenant, day))


class ArenaDelightEngine:
    """Exactly-once, cooldown- and budget-guarded delight delivery.

    The sparks lesson, engineered in: one event id produces at most
    one moment, ever (bounded id memory, oldest evicted); per
    (tenant, event) cooldowns stop a hot streak spamming the group;
    a daily budget keeps wonder from becoming wallpaper; critical
    contexts suppress without burning the event id, so the moment
    can still land when the moment is right.  ``dry_run`` previews
    without consuming anything.  Fake/in-memory only — a store can
    persist the counters, this class owns the rules."""

    def __init__(self, budget_per_day: int = 6, clock=time.time,
                 max_remembered_ids: int = 10_000):
        self.budget_per_day = max(1, int(budget_per_day))
        self.clock = clock
        self.max_remembered_ids = max(16, int(max_remembered_ids))
        self._seen: dict[str, float] = {}
        self._last_fired: dict[tuple[str, str], float] = {}
        self._spent: dict[tuple[str, str], int] = {}
        self.stats = {"offered": 0, "delivered": 0, "duplicate": 0,
                       "cooldown": 0, "budget": 0, "critical": 0}

    def offer(self, event: str, tenant: str = "default", *,
              event_id: str, day: date | None = None,
              dry_run: bool = False, **kw) -> DelightMoment | None:
        if event not in ARENA_EVENTS:
            raise ValueError(f"unknown arena event {event!r}; "
                             f"have {arena_event_names()}")
        if not str(event_id or "").strip():
            raise ValueError("event_id is required: exactly-once "
                             "needs an identity to be once about")
        day = day or date.today()
        self.stats["offered"] += 1
        if kw.get("context_kind", "arena") in CRITICAL_KINDS:
            self.stats["critical"] += 1
            return None
        key_id = f"{tenant}\x00{event_id}"
        if key_id in self._seen:
            self.stats["duplicate"] += 1
            return None
        now = self.clock()
        cooldown = ARENA_EVENTS[event]["cooldown_s"]
        last = self._last_fired.get((tenant, event), -1e18)
        if now - last < cooldown:
            self.stats["cooldown"] += 1
            return None
        spent_key = (tenant, day.isoformat())
        if self._spent.get(spent_key, 0) >= self.budget_per_day:
            self.stats["budget"] += 1
            return None
        moment = delight_moment(event, tenant, day, **kw)
        if moment is None:                  # critical, belt + braces
            self.stats["critical"] += 1
            return None
        if not dry_run:
            self._seen[key_id] = now
            while len(self._seen) > self.max_remembered_ids:
                self._seen.pop(next(iter(self._seen)))
            self._last_fired[(tenant, event)] = now
            self._spent[spent_key] = self._spent.get(spent_key, 0) + 1
            self.stats["delivered"] += 1
        return moment

    def budget_left(self, tenant: str, day: date | None = None) -> int:
        day = day or date.today()
        return max(0, self.budget_per_day
                   - self._spent.get((tenant, day.isoformat()), 0))


# ------------------------------------------------------------------
# 5. Preview packets (WhatsApp / Telegram parity) + critique
# ------------------------------------------------------------------

class FakeDesignTransport:
    """Records packet legs; sends nothing, ever (fake only)."""

    def __init__(self):
        self.recorded: list[dict] = []

    def record(self, leg: dict) -> dict:
        entry = {**leg, "fake": True,
                 "status": "spec-recorded-not-sent"}
        self.recorded.append(entry)
        return entry


def critique_design(evolved: EvolvedIdentity,
                    pairing: TypographyPairing,
                    animated: AnimatedCardSpec,
                    audit: dict, *,
                    delight: DelightMoment | None = None,
                    platforms: tuple[str, ...] = ("telegram",
                                                  "whatsapp")) -> dict:
    """Computed design critique, 0..100 per dimension — measured
    from the artefacts, never asserted.  Accessibility is a gate,
    not a dimension to average away: a packet that fails contrast
    or alt-text is blocked however beautiful it is."""
    others = [theme_palette(n, evolved.season, evolved.dark)
              for n in THEME_NAMES if n != evolved.theme]
    distinct = min(_hue_delta(evolved.palette["accent"], o.accent)
                   for o in others)
    creativity = min(100.0, 35 + abs(evolved.hue_shift_deg) * 4
                     + len(set(evolved.ribbon)) * 6
                     + evolved.pattern_density * 20)
    motion_score = (100.0 if 300 <= animated.duration_ms <= 1200
                    else 70.0 if animated.duration_ms <= 2000 else 45.0)
    if animated.flash_hz > MAX_FLASH_HZ:
        motion_score = 0.0
    dimensions = {
        "identity_distinctiveness": round(min(100.0, distinct * 1.4), 1),
        "typography": round(pairing.score, 1),
        "creativity": round(creativity, 1),
        "coherence": round(55 + pairing.breakdown["theme_affinity"]
                           * 2.5, 1),
        "motion": motion_score,
        "delight": round(40 + 60 * delight.intensity, 1)
                   if delight else 50.0,
        "accessibility": round(float(audit.get("score", 0.0)), 1),
        "platform_parity": 100.0 if len(platforms) >= 2 else 60.0,
    }
    overall = round(sum(dimensions.values()) / len(dimensions), 1)
    gate_ok = bool(audit.get("ok")) and animated.flash_hz <= MAX_FLASH_HZ
    return {"dimensions": dimensions, "overall": overall,
            "accessibility_gate_ok": gate_ok,
            "verdict": ("ship-shaped (fake legs; live proof owed)"
                        if gate_ok and overall >= 65 else
                        "blocked: accessibility gate" if not gate_ok
                        else "needs another design pass")}


@dataclass(frozen=True)
class PreviewPacket:
    """Everything an integrator needs to show one designed moment
    on WhatsApp and Telegram: evolved identity, pairing, animated
    card, delight beat, per-platform renders with gaps named, WCAG
    audit, critique, and fake legs.  JSON-serialisable whole."""
    tenant: str
    day: date
    theme: str
    season: str
    title: str
    evolution: dict
    pairing: dict
    card: dict
    delight: dict | None
    platforms: dict
    audit: dict
    critique: dict
    legs: tuple[dict, ...]
    fingerprint: str

    def to_dict(self, include_svg: bool = True) -> dict:
        card = dict(self.card)
        if not include_svg:
            card.pop("svg", None)
            card.pop("poster_svg", None)
        return {"tenant": self.tenant, "date": self.day.isoformat(),
                "theme": self.theme, "season": self.season,
                "title": self.title, "evolution": self.evolution,
                "pairing": self.pairing, "card": card,
                "delight": self.delight, "platforms": self.platforms,
                "audit": self.audit, "critique": self.critique,
                "legs": [dict(leg) for leg in self.legs],
                "fingerprint": self.fingerprint,
                "fake_transport_only": True,
                "live_proof": "owed — no real WA/TG send from here"}


def preview_packet(tenant: str = "default", day: date | None = None, *,
                   title: str = "Arena Champion",
                   body: str = "A final worth remembering.",
                   rows: tuple[tuple[str, str], ...] = (),
                   buttons: tuple[Button, ...] = (),
                   event: str | None = None,
                   subject: str = "Champion",
                   magnitude: float = 0.5,
                   theme: str | None = None,
                   purpose: str | None = None,
                   context_kind: str = "arena",
                   reduced_motion: bool = False,
                   accessible: bool = False,
                   hemisphere: str = "north",
                   climate: str = "temperate",
                   platforms: tuple[str, ...] = ("telegram",
                                                 "whatsapp"),
                   transport: FakeDesignTransport | None = None
                   ) -> PreviewPacket:
    """Assemble one preview packet.  Same content, buttons and
    meaning on every platform; where a route cannot do something
    (WhatsApp button colours / live edit, reply-button cap) the gap
    is named in the packet and the overflow is listed, never
    silently dropped."""
    day = day or date.today()
    for name in platforms:
        if name not in PLATFORMS:
            raise ValueError(f"unknown platform {name!r}; "
                             f"have {sorted(PLATFORMS)}")
    evolved = evolve_identity(tenant, day, theme=theme,
                              hemisphere=hemisphere, climate=climate)
    moment = (delight_moment(event, tenant, day, evolved=evolved,
                             subject=subject, magnitude=magnitude,
                             context_kind=context_kind,
                             reduced_motion=reduced_motion)
              if event else None)
    purpose = purpose or ("celebration" if moment
                          and moment.intensity >= 0.7
                          else "arena_result" if event
                          else "announcement")
    pairing = best_pairing(evolved.theme, purpose, title,
                           accessible=accessible)
    card_kind = (ARENA_EVENTS[event]["card_kind"] if event
                 else "announcement")
    animation = (ARENA_EVENTS[event]["animation"] if event else "enter")
    card_buttons = buttons or tuple(
        Button(b["label"], b["action"])
        for b in (moment.buttons if moment else ()))
    card = RichCard(
        kind=card_kind, title=moment.headline_plain if moment else title,
        subtitle=f"{evolved.epithet} "
        f"{_SEASON_NOUN[evolved.season]}",
        rows=tuple(rows), body=moment.body if moment else body,
        buttons=card_buttons,
        badge=ARENA_EVENTS[event]["icon"] if event else "sparkle",
        animation=animation)
    animated = animated_card_spec(
        card, evolved,
        intensity=moment.intensity if moment else 0.4,
        reduced_motion=reduced_motion, seed_text=event or title)
    ident = evolved.visual_identity()
    message = Message(
        title=card.title,
        blocks=tuple(
            [Block("note", f"{evolved.display} · {evolved.season} · "
                           f"{evolved.epithet} "
                           f"{_SEASON_NOUN[evolved.season]}")]
            + ([Block("kv", rows=tuple(rows))] if rows else [])
            + [Block("body", card.body)]),
        buttons=card_buttons)
    transport = transport or FakeDesignTransport()
    platform_packets: dict[str, dict] = {}
    legs: list[dict] = []
    for name in platforms:
        rendered = render(message, ident, name, accessible=accessible)
        gaps = list(rendered["gaps"])
        packet_buttons = rendered["buttons"]
        overflow: list[str] = []
        if name == "whatsapp" and len(packet_buttons) > 3:
            overflow = [b["action"] for b in packet_buttons[3:]]
            packet_buttons = packet_buttons[:3]
            gaps.append("WhatsApp reply buttons cap at 3; overflow "
                        "actions listed, not dropped")
        platform_packets[name] = {
            "text": rendered["text"], "plain": rendered["plain"],
            "accessible_text": accessible_text(rendered["plain"]),
            "buttons": packet_buttons, "overflow_actions": overflow,
            "gaps": gaps, "chunks": rendered["chunks"],
            "chunk_count": len(rendered["chunks"]),
            "max_chars": PLATFORMS[name].max_chars,
            "within_budget": all(
                len(c) <= PLATFORMS[name].max_chars
                for c in rendered["chunks"]),
            "animated_leg": animated.surfaces.get(name, {}).get(
                "mode", "static_text"),
        }
        legs.append(transport.record({
            "platform": name, "kind": "message",
            "chars": len(rendered["text"]),
            "chunks": len(rendered["chunks"])}))
        legs.append(transport.record({
            "platform": name, "kind": "animated_card",
            "mode": platform_packets[name]["animated_leg"],
            "alt_text": animated.alt_text}))
    card_audit = audit_card(card, ident)
    text_audit = audit_text(card.render_text(ident),
                            animation=preset(animation),
                            reduced_motion=reduced_motion)
    audit = {
        "ok": bool(evolved.audit["ok"] and card_audit.ok),
        "wcag": evolved.audit["wcag"],
        "evolved_identity": evolved.audit,
        "card": card_audit.to_dict(),
        "text": text_audit.to_dict(),
        "score": round(min(card_audit.score, text_audit.score), 1),
        "alt_text_present": bool(animated.alt_text.strip()),
        "flash_hz": animated.flash_hz,
        "flash_cap_hz": MAX_FLASH_HZ,
    }
    critique = critique_design(evolved, pairing, animated, audit,
                               delight=moment, platforms=platforms)
    fingerprint = hashlib.sha256("|".join([
        tenant, day.isoformat(), evolved.theme, card.title,
        event or "-", evolved.fingerprint]).encode()).hexdigest()[:16]
    packet = PreviewPacket(
        tenant=evolved.tenant, day=day, theme=evolved.theme,
        season=evolved.season, title=card.title,
        evolution=evolved.to_dict(), pairing=pairing.to_dict(),
        card=animated.to_dict(), delight=moment.to_dict()
        if moment else None,
        platforms=platform_packets, audit=audit, critique=critique,
        legs=tuple(legs), fingerprint=fingerprint)
    json.dumps(packet.to_dict())       # serialisable or it is a bug
    return packet


def preview_all_themes(tenant: str = "default",
                       day: date | None = None, **kw) -> dict:
    """All three rotating families wearing the same moment, side by
    side — Stephanie's pick is the rotation, so the shop window
    shows all three, plus which one the tenant actually wears today
    and when it next turns."""
    day = day or date.today()
    decision = theme_for_day(tenant, day,
                             hemisphere=kw.get("hemisphere", "north"),
                             climate=kw.get("climate", "temperate"))
    packets = {name: preview_packet(tenant, day, theme=name, **kw)
               for name in THEME_NAMES}
    return {
        "tenant": tenant, "date": day.isoformat(),
        "pick": "rotate", "wearing_today": decision.theme,
        "next_change": (decision.next_change.isoformat()
                        if decision.next_change else None),
        "season": decision.season,
        "themes": {name: {
            "display": p.evolution["display"],
            "identity_name": p.evolution["name"],
            "fingerprint": p.fingerprint,
            "wcag": p.audit["wcag"], "audit_ok": p.audit["ok"],
            "pairing": {k: p.pairing[k]
                        for k in ("header", "body", "accent", "score")},
            "critique_overall": p.critique["overall"],
            "verdict": p.critique["verdict"],
        } for name, p in packets.items()},
        "packets": {name: p.to_dict(include_svg=False)
                    for name, p in packets.items()},
        "fake_transport_only": True,
    }
