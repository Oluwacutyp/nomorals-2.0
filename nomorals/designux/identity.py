"""Visual identity per tenant + season (Wave 32).

Deterministic generative identity: the same (tenant, season, version)
always yields the same palette/fonts/motif/voice marks, so a group
recognises itself across restarts and platforms — while different
tenants genuinely differ (public-first multi-tenant: no owner-only
look, no hardcoded locale).  Seasons are hemisphere-aware and a
tenant may pin/override any slot; overrides are validated and
contrast-repaired, never silently accepted into illegibility.
"""
from __future__ import annotations

import colorsys
import hashlib
from dataclasses import dataclass, field, replace
from datetime import date

__all__ = [
    "Palette", "VisualIdentity", "SEASONS", "season_for",
    "identity_for", "contrast_ratio", "relative_luminance",
    "repair_contrast", "hex_to_rgb", "rgb_to_hex", "harmony",
]

SEASONS = ("spring", "summer", "autumn", "winter",
           "rainy", "dry", "festival", "neutral")

# Season = hue anchor + saturation/lightness mood + motif + icon tint.
_SEASON = {
    "spring":   (120, .55, "❀", "bloom"),
    "summer":   (45,  .80, "☀", "solar"),
    "autumn":   (25,  .65, "🍂", "ember"),
    "winter":   (215, .45, "❄", "frost"),
    "rainy":    (200, .50, "🌧", "monsoon"),
    "dry":      (35,  .60, "🌾", "harmattan-gold"),
    "festival": (320, .85, "🎉", "carnival"),
    "neutral":  (260, .55, "✦", "signature"),
}
_HEADER_FONTS = ("serif_bold", "sans_bold", "double_struck",
                 "fraktur_bold", "script_bold", "fullwidth",
                 "sans_bold_italic", "serif_bold_italic")
_BODY_FONTS = ("plain", "sans", "serif_italic", "smallcaps", "sans_italic")
_ACCENT_FONTS = ("script", "circled", "monospace", "sans_bold")
_DIVIDERS = ("✦•┈๑⋅⋯ ⋯⋅๑┈•✦", "─•✦•─", "≋≋ ✦ ≋≋", "·:✦:·",
             "═══ ✦ ═══", "❖ ───── ❖", "•◦✦◦•", "⋆｡°✩°｡⋆")


def season_for(day: date, hemisphere: str = "north",
               climate: str = "temperate") -> str:
    """Season from a date.  Tropical climates get rainy/dry (the
    honest local pair) instead of imported snow; hemisphere flips
    temperate seasons.  Unknown climate -> temperate."""
    m = day.month
    if climate == "tropical":
        return "rainy" if m in (4, 5, 6, 7, 8, 9, 10) else "dry"
    north = ("winter", "winter", "spring", "spring", "spring",
             "summer", "summer", "summer", "autumn", "autumn",
             "autumn", "winter")[m - 1]
    if hemisphere == "south":
        north = {"winter": "summer", "summer": "winter",
                 "spring": "autumn", "autumn": "spring"}[north]
    return north


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(f"bad colour {h!r}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02X}" for c in rgb)


def _hsl_hex(h: float, s: float, light: float) -> str:
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, light, s)
    return rgb_to_hex((r * 255, g * 255, b * 255))


def relative_luminance(hex_colour: str) -> float:
    def lin(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(hex_colour)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 3)


def repair_contrast(fg: str, bg: str, minimum: float = 4.5) -> str:
    """Move fg lightness (hue preserved — identity survives) until it
    meets ``minimum`` against bg; black/white are the honest floor."""
    if contrast_ratio(fg, bg) >= minimum:
        return fg.upper() if fg.startswith("#") else "#" + fg.upper()
    r, g, b = (c / 255 for c in hex_to_rgb(fg))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    dark_bg = relative_luminance(bg) < 0.18
    step = 0.02 if dark_bg else -0.02
    for _ in range(60):
        light = max(0.0, min(1.0, light + step))
        cand = _hsl_hex(h * 360, s, light)
        if contrast_ratio(cand, bg) >= minimum:
            return cand
        if light in (0.0, 1.0):
            break
    return "#FFFFFF" if dark_bg else "#000000"


def harmony(base_hex: str, scheme: str = "analogous") -> list[str]:
    """Colour harmony rotations of a base colour."""
    r, g, b = (c / 255 for c in hex_to_rgb(base_hex))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    offsets = {"analogous": (0, 30, 60), "complementary": (0, 180),
               "triadic": (0, 120, 240), "split": (0, 150, 210),
               "tetradic": (0, 90, 180, 270)}.get(scheme, (0, 30, 60))
    return [_hsl_hex(h * 360 + o, s, light) for o in offsets]


@dataclass(frozen=True)
class Palette:
    background: str
    surface: str
    ink: str          # body text on background (>=4.5 by construction)
    accent: str
    accent_ink: str   # text on accent (>=4.5)
    muted: str
    success: str = "#1B7A43"
    warning: str = "#9A6200"
    danger: str = "#B3261E"

    def audit(self) -> dict[str, float]:
        return {"ink_on_bg": contrast_ratio(self.ink, self.background),
                "ink_on_surface": contrast_ratio(self.ink, self.surface),
                "accent_ink_on_accent": contrast_ratio(self.accent_ink, self.accent),
                "accent_on_bg": contrast_ratio(self.accent, self.background)}


@dataclass(frozen=True)
class VisualIdentity:
    tenant: str
    season: str
    version: int
    palette: Palette
    header_font: str
    body_font: str
    accent_font: str
    divider: str
    motif: str
    mood: str
    dark: bool = False
    overrides: tuple[str, ...] = field(default=())

    @property
    def fingerprint(self) -> str:
        raw = "|".join([self.tenant, self.season, str(self.version),
                        self.palette.background, self.palette.accent,
                        self.header_font, self.divider])
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def to_dict(self) -> dict:
        return {"tenant": self.tenant, "season": self.season,
                "version": self.version, "dark": self.dark,
                "palette": vars(self.palette),
                "fonts": {"header": self.header_font, "body": self.body_font,
                          "accent": self.accent_font},
                "divider": self.divider, "motif": self.motif,
                "mood": self.mood, "fingerprint": self.fingerprint,
                "overrides": list(self.overrides)}


def identity_for(tenant: str, season: str = "neutral", *,
                 version: int = 1, dark: bool = False,
                 overrides: dict | None = None) -> VisualIdentity:
    """Deterministic identity.  Tenant hash rotates the season hue so
    two groups in the same season are cousins, not clones; the season
    keeps them recognisably in the same world."""
    tenant = str(tenant or "default").strip() or "default"
    season = season if season in _SEASON else "neutral"
    digest = hashlib.sha256(f"{tenant}\x00{version}".encode()).digest()
    anchor, sat, motif, mood = _SEASON[season]
    hue = anchor + (digest[0] % 61) - 30          # ±30° tenant rotation
    accent_hue = hue + 40 + digest[1] % 80        # analogous-to-split accent
    if dark:
        bg, surface = _hsl_hex(hue, sat * .35, .10), _hsl_hex(hue, sat * .30, .16)
        ink = repair_contrast(_hsl_hex(hue, .25, .92), bg)
        accent = _hsl_hex(accent_hue, min(1, sat + .1), .62)
    else:
        bg, surface = _hsl_hex(hue, sat * .45, .96), "#FFFFFF"
        ink = repair_contrast(_hsl_hex(hue, .45, .16), bg)
        accent = _hsl_hex(accent_hue, sat, .42)
    palette = Palette(
        background=bg, surface=surface, ink=ink, accent=accent,
        accent_ink=repair_contrast("#FFFFFF", accent),
        muted=repair_contrast(_hsl_hex(hue, .20, .42 if not dark else .68), bg, 3.0))
    ident = VisualIdentity(
        tenant=tenant, season=season, version=int(version), palette=palette,
        header_font=_HEADER_FONTS[digest[2] % len(_HEADER_FONTS)],
        body_font=_BODY_FONTS[digest[3] % len(_BODY_FONTS)],
        accent_font=_ACCENT_FONTS[digest[4] % len(_ACCENT_FONTS)],
        divider=_DIVIDERS[digest[5] % len(_DIVIDERS)],
        motif=motif, mood=mood, dark=dark)
    if overrides:
        ident = _apply_overrides(ident, overrides)
    return ident


def _apply_overrides(ident: VisualIdentity, ov: dict) -> VisualIdentity:
    """Tenant sovereignty with a legibility floor: any slot may be
    pinned, colours are contrast-repaired (and the repair reported
    in ``overrides``), unknown keys/fonts are refused loudly."""
    from .typography import FONTS
    applied: list[str] = []
    changes: dict = {}
    pal = ident.palette
    if "accent" in ov:
        accent = ov["accent"]
        hex_to_rgb(accent)  # validate
        pal = replace(pal, accent=accent.upper(),
                      accent_ink=repair_contrast("#FFFFFF", accent))
        applied.append("accent")
    if "background" in ov:
        bg = ov["background"]
        hex_to_rgb(bg)
        ink = repair_contrast(pal.ink, bg)
        if ink.upper() != pal.ink.upper():
            applied.append("ink:contrast-repaired")
        pal = replace(pal, background=bg.upper(), ink=ink)
        applied.append("background")
    changes["palette"] = pal
    for key in ("header_font", "body_font", "accent_font"):
        if key in ov:
            if ov[key] not in FONTS:
                raise ValueError(f"unknown font {ov[key]!r}")
            changes[key] = ov[key]
            applied.append(key)
    for key in ("divider", "motif", "mood"):
        if key in ov:
            changes[key] = str(ov[key])[:64]
            applied.append(key)
    unknown = set(ov) - {"accent", "background", "header_font",
                         "body_font", "accent_font", "divider",
                         "motif", "mood"}
    if unknown:
        raise ValueError(f"unknown identity overrides: {sorted(unknown)}")
    return replace(ident, overrides=tuple(applied), **changes)
