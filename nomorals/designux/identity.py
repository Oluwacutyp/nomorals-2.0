"""Visual identity per tenant + season (Wave 32) + named theme
families (Wave 33).

Deterministic generative identity: the same (tenant, season, version)
always yields the same palette/fonts/motif/voice marks, so a group
recognises itself across restarts and platforms — while different
tenants genuinely differ (public-first multi-tenant: no owner-only
look, no hardcoded locale).  Seasons are hemisphere-aware and a
tenant may pin/override any slot; overrides are validated and
contrast-repaired, never silently accepted into illegibility.

Wave 33 adds three named, fully-built theme families — Neon Empire,
Royal Ledger, Lagos Pop — each with light+dark WCAG palettes,
fonts, motifs and season affinities, plus a per-tenant/season/day
rotation schedule.  Stephanie's pick: build all three and rotate
them by season/tenant — no single house default, the rotation IS
the identity.  Preview cards live in ``themes.py``.
"""
from __future__ import annotations

import colorsys
import hashlib
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

__all__ = [
    "Palette", "VisualIdentity", "SEASONS", "season_for",
    "identity_for", "contrast_ratio", "relative_luminance",
    "repair_contrast", "hex_to_rgb", "rgb_to_hex", "harmony",
    "ThemeFamily", "THEME_FAMILIES", "THEME_NAMES", "theme_family",
    "theme_palette", "themed_identity", "audit_theme",
    "RotationPolicy", "RotationSlot", "ThemeDecision",
    "rotation_schedule", "theme_for_day", "THEME_PICK",
]

#: Stephanie's pick (Wave 33): all three families, rotating by
#: season/tenant.  Tenant pins/overrides still outrank rotation
#: for that tenant; the house identity is the rotation itself.
THEME_PICK = "picked-rotate-all-three"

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
    theme: str = ""        # Wave 33 named family, "" = generative

    @property
    def fingerprint(self) -> str:
        parts = [self.tenant, self.season, str(self.version),
                 self.palette.background, self.palette.accent,
                 self.header_font, self.divider]
        if self.theme:     # pre-Wave-33 fingerprints stay identical
            parts.append(self.theme)
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]

    def to_dict(self) -> dict:
        return {"tenant": self.tenant, "season": self.season,
                "version": self.version, "dark": self.dark,
                "theme": self.theme or None,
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
    if "background" in ov:      # first: everything else sits on it
        bg = ov["background"]
        hex_to_rgb(bg)
        ink = repair_contrast(pal.ink, bg)
        if ink.upper() != pal.ink.upper():
            applied.append("ink:contrast-repaired")
        pal = replace(pal, background=bg.upper(), ink=ink)
        for key in ("accent", "muted"):   # they sit on the new ground
            fixed = repair_contrast(getattr(pal, key), bg, 3.0)
            if fixed.upper() != getattr(pal, key).upper():
                pal = replace(pal, **{key: fixed})
                applied.append(f"{key}:contrast-repaired")
        applied.append("background")
    if "accent" in ov:
        hex_to_rgb(ov["accent"])  # validate
        # Accent is text/border on the background in real cards, so
        # it carries a graphic floor (3:1) there, and its own ink a
        # text floor (4.5:1) on the accent.
        accent = repair_contrast(ov["accent"], pal.background, 3.0)
        if accent.upper() != str(ov["accent"]).upper():
            applied.append("accent:contrast-repaired")
        pal = replace(pal, accent=accent,
                      accent_ink=repair_contrast("#FFFFFF", accent))
        applied.append("accent")
    # Wave 33: every remaining palette slot is pinnable too, each
    # contrast-repaired against the grounds it sits on (text sits
    # on background AND surface — repairing against one can strand
    # it on the other, so iterate until both floors hold).
    def _repair_grounds(colour: str, floor: float) -> str:
        fixed = colour
        for _ in range(4):
            fixed = repair_contrast(fixed, pal.background, floor)
            fixed = repair_contrast(fixed, pal.surface, floor)
            if (contrast_ratio(fixed, pal.background) >= floor
                    and contrast_ratio(fixed, pal.surface) >= floor):
                break
        return fixed

    for key, floor in (("ink", 4.5), ("muted", 4.5),
                       ("success", 3.0), ("warning", 3.0),
                       ("danger", 3.0)):
        if key in ov:
            hex_to_rgb(ov[key])  # validate
            fixed = (_repair_grounds(ov[key], floor)
                     if key in ("ink", "muted")
                     else repair_contrast(ov[key], pal.background, floor))
            if fixed.upper() != str(ov[key]).upper():
                applied.append(f"{key}:contrast-repaired")
            pal = replace(pal, **{key: fixed})
            applied.append(key)
    if "surface" in ov:
        hex_to_rgb(ov["surface"])
        pal = replace(pal, surface=str(ov["surface"]).upper())
        if contrast_ratio(pal.ink, pal.surface) < 4.5:
            pal = replace(pal, ink=repair_contrast(pal.ink, pal.surface))
            applied.append("ink:contrast-repaired")
        applied.append("surface")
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
                         "motif", "mood", "ink", "muted", "surface",
                         "success", "warning", "danger"}
    if unknown:
        raise ValueError(f"unknown identity overrides: {sorted(unknown)}")
    return replace(ident, overrides=tuple(applied), **changes)


# ---------------------------------------------------------------------
# Wave 33 — named theme families: Neon Empire / Royal Ledger /
# Lagos Pop.  Stephanie picked all three, rotating.
# All three fully built; Stephanie picked rotation by season/tenant.
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class ThemeFamily:
    """One named identity family: a complete look, not a colour swap.

    Light AND dark palettes (both WCAG-checked), a font trio from the
    typography department, motif/divider/pattern marks, the seasons
    it leans into, and a plain-language description so the look is
    never communicated by colour alone."""
    name: str                 # canonical id: neon|royal|lagos_pop
    display: str              # Neon Empire | Royal Ledger | Lagos Pop
    tagline: str
    description: str
    mood: str
    motif: str
    motifs: tuple[str, ...]   # pattern marks, labelled in previews
    divider: str
    pattern: str              # geometric pattern name for SVG/media
    header_font: str
    body_font: str
    accent_font: str
    light: Palette
    dark_palette: Palette
    secondary_light: str      # supporting swatch (graphic, >=3:1)
    secondary_dark: str
    tertiary_light: str
    tertiary_dark: str
    season_affinity: tuple[str, ...]
    default_dark: bool = False
    status: str = THEME_PICK

    def palette(self, dark: bool | None = None) -> Palette:
        return self.dark_palette if (self.default_dark if dark is None
                                     else dark) else self.light

    def swatches(self, dark: bool | None = None) -> tuple[tuple[str, str], ...]:
        dark = self.default_dark if dark is None else dark
        pal = self.palette(dark)
        return (("background", pal.background), ("surface", pal.surface),
                ("ink", pal.ink), ("accent", pal.accent),
                ("secondary", self.secondary_dark if dark
                 else self.secondary_light),
                ("tertiary", self.tertiary_dark if dark
                 else self.tertiary_light),
                ("muted", pal.muted))

    def to_dict(self, dark: bool | None = None) -> dict:
        dark = self.default_dark if dark is None else dark
        return {"name": self.name, "display": self.display,
                "tagline": self.tagline, "description": self.description,
                "mood": self.mood, "motif": self.motif,
                "motifs": list(self.motifs), "divider": self.divider,
                "pattern": self.pattern, "dark": dark,
                "fonts": {"header": self.header_font,
                          "body": self.body_font,
                          "accent": self.accent_font},
                "palette": vars(self.palette(dark)),
                "swatches": dict(self.swatches(dark)),
                "season_affinity": list(self.season_affinity),
                "status": self.status}


def _pal(bg, surface, ink, accent, accent_ink, muted,
         success, warning, danger) -> Palette:
    return Palette(background=bg, surface=surface, ink=ink,
                   accent=accent, accent_ink=accent_ink, muted=muted,
                   success=success, warning=warning, danger=danger)


THEME_FAMILIES: dict[str, ThemeFamily] = {f.name: f for f in (
    ThemeFamily(
        name="neon", display="Neon Empire",
        tagline="Electric night-city empire",
        description="Deep midnight ground, electric cyan signal, "
                    "magenta and lime sparks; fast, nocturnal, "
                    "arcade-bright without glare.",
        mood="electric", motif="⚡", motifs=("⚡", "◆", "≋", "✦"),
        divider="≋≋ ⚡ ≋≋", pattern="circuit-grid",
        header_font="sans_bold_italic", body_font="sans",
        accent_font="monospace",
        light=_pal("#F4FBFF", "#FFFFFF", "#0A1628", "#007A8C",
                   "#FFFFFF", "#3D526B",
                   "#0E6B34", "#8A5A00", "#B3261E"),
        dark_palette=_pal("#070B14", "#101827", "#F2F7FF", "#00E5FF",
                          "#00131A", "#A8B8CC",
                          "#3DDC84", "#FFC24D", "#FF7A72"),
        secondary_light="#C2188B", secondary_dark="#FF3EC8",
        tertiary_light="#4A7A00", tertiary_dark="#B6FF2E",
        season_affinity=("festival", "winter", "summer"),
        default_dark=True),
    ThemeFamily(
        name="royal", display="Royal Ledger",
        tagline="Velvet, gold leaf, ceremony on record",
        description="Deep violet velvet and warm ivory, antique gold "
                    "accent, serif ceremony with a script flourish; "
                    "regal and calm, never stuffy.",
        mood="regal", motif="♛", motifs=("♛", "❖", "✦", "⚜"),
        divider="❖ ───── ❖", pattern="damask-diamond",
        header_font="serif_bold", body_font="serif_italic",
        accent_font="script",
        light=_pal("#FBF7EE", "#FFFFFF", "#241538", "#6D28A8",
                   "#FFFFFF", "#5A4A6B",
                   "#1B6B3A", "#8A5A00", "#A61C1C"),
        dark_palette=_pal("#140E24", "#211739", "#F7F0DC", "#D4AF37",
                          "#1A1206", "#C9BCDD",
                          "#4ADE80", "#FFC24D", "#FF8A80"),
        secondary_light="#8A6D00", secondary_dark="#B388FF",
        tertiary_light="#7A1F3D", tertiary_dark="#E8B4D8",
        season_affinity=("autumn", "winter", "festival"),
        default_dark=False),
    ThemeFamily(
        name="lagos_pop", display="Lagos Pop",
        tagline="Sun, street colour, celebration",
        description="Warm sunlit ground, danfo-amber signal, palm "
                    "green and hibiscus coral; geometric pop energy "
                    "rooted in Lagos street colour, joyful and loud "
                    "in the best way.",
        mood="sunlit-pop", motif="🌴", motifs=("🌴", "☀", "❀", "◆"),
        divider="◆ ☀ ◆ ☀ ◆", pattern="ankara-geometry",
        header_font="sans_bold", body_font="sans",
        accent_font="smallcaps",
        light=_pal("#FFF8EC", "#FFFFFF", "#1E2A0E", "#B34700",
                   "#FFFFFF", "#4A5A3A",
                   "#14632E", "#8A5A00", "#B3261E"),
        dark_palette=_pal("#101408", "#1C2410", "#FFF6E0", "#FFB800",
                          "#1A1200", "#CBD8B0",
                          "#4ADE80", "#FFD54D", "#FF8A80"),
        secondary_light="#14632E", secondary_dark="#3DDC84",
        tertiary_light="#C2185B", tertiary_dark="#FF6FA5",
        season_affinity=("dry", "summer", "festival", "rainy"),
        default_dark=False),
)}

THEME_NAMES = tuple(THEME_FAMILIES)
_ALIASES = {"lagospop": "lagos_pop", "lagos-pop": "lagos_pop",
            "lagos pop": "lagos_pop", "lagos": "lagos_pop",
            "neon empire": "neon", "empire": "neon",
            "royal ledger": "royal", "ledger": "royal"}


def theme_family(name: str | ThemeFamily) -> ThemeFamily:
    """Resolve a family by id/display/alias; unknown is loud."""
    if isinstance(name, ThemeFamily):
        return name
    key = str(name or "").strip().lower()
    key = _ALIASES.get(key, key)
    for fam in THEME_FAMILIES.values():
        if key in (fam.name, fam.display.lower()):
            return fam
    raise ValueError(f"unknown theme {name!r}; have {list(THEME_NAMES)}")


def _shift_hue(hex_colour: str, degrees: float) -> str:
    r, g, b = (c / 255 for c in hex_to_rgb(hex_colour))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    return _hsl_hex(h * 360 + degrees, s, light)


def theme_palette(name: str | ThemeFamily, season: str = "neutral",
                  dark: bool | None = None,
                  tenant: str = "") -> Palette:
    """Family palette bent gently toward the season (accent hue
    pulled at most 10° toward the season anchor, tenant nudges it
    ±6° so groups are cousins not clones), then every text pair
    contrast-repaired back over its WCAG floor.  The family stays
    recognisable in every season; legibility never negotiates."""
    fam = theme_family(name)
    pal = fam.palette(dark)
    season = season if season in _SEASON else "neutral"
    r, g, b = (c / 255 for c in hex_to_rgb(pal.accent))
    hue = colorsys.rgb_to_hls(r, g, b)[0] * 360
    delta = ((_SEASON[season][0] - hue + 180) % 360) - 180
    shift = max(-10.0, min(10.0, delta * 0.18))
    if tenant:
        digest = hashlib.sha256(
            f"theme\x00{fam.name}\x00{tenant}".encode()).digest()
        shift += (digest[0] % 13) - 6
    # Total bend capped: Lagos Pop amber must stay amber-ish in
    # winter, Royal Ledger violet stay violet in summer — season tints
    # the family, it never rebrands it.
    shift = max(-14.0, min(14.0, shift))
    if not shift:
        return pal
    accent = repair_contrast(_shift_hue(pal.accent, shift),
                             pal.background, 3.5)
    return replace(pal, accent=accent,
                   accent_ink=repair_contrast(pal.accent_ink, accent))


def themed_identity(tenant: str, theme: str | ThemeFamily,
                    season: str = "neutral", *,
                    dark: bool | None = None, version: int = 1,
                    overrides: dict | None = None) -> VisualIdentity:
    """A tenant wearing a named family in a season.  Tenant overrides
    (any palette/font/motif slot) apply on top with the same
    contrast-repair floor as generative identity."""
    fam = theme_family(theme)
    tenant = str(tenant or "default").strip() or "default"
    season = season if season in _SEASON else "neutral"
    dark = fam.default_dark if dark is None else dark
    ident = VisualIdentity(
        tenant=tenant, season=season, version=int(version),
        palette=theme_palette(fam, season, dark, tenant),
        header_font=fam.header_font, body_font=fam.body_font,
        accent_font=fam.accent_font, divider=fam.divider,
        motif=fam.motif, mood=fam.mood, dark=dark, theme=fam.name)
    if overrides:
        ident = _apply_overrides(ident, overrides)
    return ident


def audit_theme(name: str | ThemeFamily, season: str = "neutral",
                dark: bool | None = None,
                tenant: str = "") -> dict:
    """WCAG audit of a family in a season: every text pair against
    AA (4.5) with AAA (7) reported, graphic/status colours against
    3:1 (they always ship with a text label, never colour alone),
    and font readability floors (body is never a display alphabet)."""
    from .typography import FONTS
    fam = theme_family(name)
    dark = fam.default_dark if dark is None else dark
    pal = theme_palette(fam, season, dark, tenant)
    sw = dict(fam.swatches(dark))
    pairs = {
        "ink_on_bg": (contrast_ratio(pal.ink, pal.background), 4.5),
        "ink_on_surface": (contrast_ratio(pal.ink, pal.surface), 4.5),
        "muted_on_bg": (contrast_ratio(pal.muted, pal.background), 4.5),
        "accent_ink_on_accent": (
            contrast_ratio(pal.accent_ink, pal.accent), 4.5),
        "accent_on_bg": (contrast_ratio(pal.accent, pal.background), 3.0),
        "secondary_on_bg": (
            contrast_ratio(sw["secondary"], pal.background), 3.0),
        "tertiary_on_bg": (
            contrast_ratio(sw["tertiary"], pal.background), 3.0),
        "success_on_bg": (contrast_ratio(pal.success, pal.background), 3.0),
        "warning_on_bg": (contrast_ratio(pal.warning, pal.background), 3.0),
        "danger_on_bg": (contrast_ratio(pal.danger, pal.background), 3.0),
    }
    findings = []
    for pair, (ratio, floor) in pairs.items():
        if ratio < floor:
            findings.append({"rule": "contrast", "severity": "error",
                             "detail": f"{pair} {ratio} < {floor}"})
    body = FONTS[fam.body_font]
    if body.readability < 0.85 or body.screen_reader == "poor":
        findings.append({"rule": "body-font", "severity": "error",
                         "detail": f"body font {fam.body_font} "
                                   f"readability {body.readability}"})
    aaa = all(pairs[p][0] >= 7.0 for p in
              ("ink_on_bg", "ink_on_surface", "muted_on_bg"))
    return {"theme": fam.name, "display": fam.display, "season": season,
            "dark": dark, "ok": not findings, "wcag": "AAA" if aaa else "AA",
            "pairs": {k: v[0] for k, v in pairs.items()},
            "floors": {k: v[1] for k, v in pairs.items()},
            "fonts": {"header": fam.header_font, "body": fam.body_font,
                      "accent": fam.accent_font,
                      "body_readability": body.readability},
            "labelled_not_colour_only": True,
            "findings": findings}


# --- rotation: per tenant, per season, per day -----------------------

@dataclass(frozen=True)
class RotationPolicy:
    """How the three families take turns for one tenant.

    ``cadence_days`` is how long each family holds the stage (1 =
    daily, 7 = weekly default, 30 = monthly).  Within each full
    cycle the order leans toward the season at the cycle's start
    (affinity families first) and is rotated by a tenant hash, so
    groups are not all wearing the same look on the same day —
    unless ``tenant_offset=False`` syncs them deliberately.  Every
    family in ``order`` appears exactly once per cycle: rotation is
    a promise, not a lottery."""
    cadence_days: int = 7
    order: tuple[str, ...] = THEME_NAMES
    anchor: date = date(2026, 1, 5)     # a Monday; cycle zero starts
    season_aware: bool = True
    tenant_offset: bool = True

    def __post_init__(self):
        if int(self.cadence_days) < 1:
            raise ValueError("cadence_days must be >= 1")
        names = tuple(dict.fromkeys(theme_family(n).name
                                    for n in self.order))
        if not names:
            raise ValueError("rotation order must name a theme")
        object.__setattr__(self, "order", names)
        object.__setattr__(self, "cadence_days", int(self.cadence_days))


@dataclass(frozen=True)
class RotationSlot:
    day: date
    theme: str
    display: str
    season: str
    reason: str

    def to_dict(self) -> dict:
        return {"date": self.day.isoformat(), "theme": self.theme,
                "display": self.display, "season": self.season,
                "reason": self.reason}


@dataclass(frozen=True)
class ThemeDecision:
    """What a tenant wears on a day, and why — auditable, so a group
    admin (or Stephanie) can always ask 'why this look today?'."""
    tenant: str
    day: date
    season: str
    theme: str
    source: str        # pinned|tenant-override|rotation
    identity: VisualIdentity
    next_change: date | None
    reasons: tuple[str, ...] = ()
    status: str = THEME_PICK

    def to_dict(self) -> dict:
        return {"tenant": self.tenant, "date": self.day.isoformat(),
                "season": self.season, "theme": self.theme,
                "display": theme_family(self.theme).display,
                "source": self.source, "status": self.status,
                "next_change": (self.next_change.isoformat()
                                if self.next_change else None),
                "reasons": list(self.reasons),
                "identity": self.identity.to_dict()}


def _cycle_order(tenant: str, cycle_start: date, season: str,
                 policy: RotationPolicy) -> list[str]:
    order = list(policy.order)
    if policy.season_aware:
        # Stable: affinity families lead this cycle, house order
        # breaks ties — the season bends rotation, never breaks it.
        order.sort(key=lambda n: season not in
                   THEME_FAMILIES[n].season_affinity)
    if policy.tenant_offset and len(order) > 1:
        digest = hashlib.sha256(
            f"rotate\x00{tenant}".encode()).digest()
        k = digest[0] % len(order)
        order = order[k:] + order[:k]
    return order


def _rotation_theme(tenant: str, day: date, policy: RotationPolicy,
                    hemisphere: str, climate: str) -> tuple[str, date]:
    """(theme, next_change) for a day under pure rotation."""
    span = policy.cadence_days * len(policy.order)
    elapsed = (day - policy.anchor).days
    cycle, within = divmod(elapsed, span)
    cycle_start = policy.anchor + timedelta(days=cycle * span)
    season = season_for(cycle_start, hemisphere, climate)
    order = _cycle_order(tenant, cycle_start, season, policy)
    if len(order) > 1:
        # Season change must not make a family repeat across the
        # cycle boundary: if this cycle would open with the family
        # the previous cycle closed on, swap the opening pair
        # (a rotation here would collapse two tenant offsets onto
        # the same look; a swap keeps tenants spread).
        prev_start = cycle_start - timedelta(days=span)
        prev = _cycle_order(tenant, prev_start,
                            season_for(prev_start, hemisphere, climate),
                            policy)
        if order[0] == prev[-1]:
            order = [order[1], order[0]] + order[2:]
    block = within // policy.cadence_days
    next_change = cycle_start + timedelta(
        days=(block + 1) * policy.cadence_days)
    return order[block], next_change


def rotation_schedule(tenant: str, start: date, days: int = 21, *,
                      policy: RotationPolicy | None = None,
                      hemisphere: str = "north",
                      climate: str = "temperate",
                      pinned: str | None = None,
                      tenant_override: dict | None = None
                      ) -> list[RotationSlot]:
    """Day-by-day schedule: one slot per day, each naming its theme,
    season and reason.  A pin/override flattens the schedule to that
    family (until its expiry), which is the tenant's right."""
    policy = policy or RotationPolicy()
    slots = []
    for i in range(max(0, int(days))):
        day = start + timedelta(days=i)
        season = season_for(day, hemisphere, climate)
        theme, source, _ = _resolve_theme(
            tenant, day, policy, hemisphere, climate,
            pinned, tenant_override)
        slots.append(RotationSlot(
            day=day, theme=theme,
            display=theme_family(theme).display, season=season,
            reason=f"{source}; {season}"))
    return slots


def _resolve_theme(tenant, day, policy, hemisphere, climate,
                   pinned, tenant_override):
    """Precedence: explicit pin > live tenant override > rotation.
    An expired override falls back to rotation and says so."""
    if pinned:
        return theme_family(pinned).name, "pinned", None
    if tenant_override and tenant_override.get("theme"):
        until = tenant_override.get("pinned_until")
        if isinstance(until, str):
            until = date.fromisoformat(until)
        if until is None or day <= until:
            return (theme_family(tenant_override["theme"]).name,
                    "tenant-override",
                    until + timedelta(days=1) if until else None)
        theme, nxt = _rotation_theme(tenant, day, policy,
                                     hemisphere, climate)
        return theme, "rotation (tenant override expired)", nxt
    theme, nxt = _rotation_theme(tenant, day, policy,
                                 hemisphere, climate)
    return theme, "rotation", nxt


_SLOT_KEYS = {"accent", "background", "header_font", "body_font",
              "accent_font", "divider", "motif", "mood", "ink",
              "muted", "surface", "success", "warning", "danger"}


def theme_for_day(tenant: str, day: date | None = None, *,
                  season: str | None = None,
                  hemisphere: str = "north",
                  climate: str = "temperate",
                  policy: RotationPolicy | None = None,
                  pinned: str | None = None,
                  tenant_override: dict | None = None,
                  dark: bool | None = None,
                  overrides: dict | None = None) -> ThemeDecision:
    """The full decision for one tenant on one day: family (pin >
    tenant override > rotation), season (explicit or derived from
    date/hemisphere/climate), the themed identity with any tenant
    slot overrides contrast-repaired, and when it next changes."""
    tenant = str(tenant or "default").strip() or "default"
    day = day or date.today()
    policy = policy or RotationPolicy()
    season = season if season in SEASONS else season_for(
        day, hemisphere, climate)
    theme, source, next_change = _resolve_theme(
        tenant, day, policy, hemisphere, climate,
        pinned, tenant_override)
    slots: dict = {}
    if tenant_override:
        slots.update({k: v for k, v in tenant_override.items()
                      if k in _SLOT_KEYS})
        slots.update(tenant_override.get("slots") or {})
        if dark is None and "dark" in tenant_override:
            dark = bool(tenant_override["dark"])
    if overrides:
        slots.update(overrides)
    ident = themed_identity(tenant, theme, season, dark=dark,
                            overrides=slots or None)
    fam = theme_family(theme)
    reasons = [f"{source}: {fam.display} ({fam.tagline})",
               f"season {season}"
               + (" (affinity)" if season in fam.season_affinity
                  else ""),
               f"status {THEME_PICK}: Stephanie picked all three rotating"]
    if ident.overrides:
        reasons.append(f"tenant slots: {', '.join(ident.overrides)}")
    return ThemeDecision(tenant=tenant, day=day, season=season,
                         theme=theme, source=source.split(" (")[0],
                         identity=ident, next_change=next_change,
                         reasons=tuple(reasons))
