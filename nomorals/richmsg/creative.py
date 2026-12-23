"""Creative templates engine: themed generative card specs.

Beats a static screenshot card by making the card a *system*: palettes,
typography, layout, personalization, deterministic generative variants and
an animated-variant spec (with reduced-motion fallback) — all pure data a
renderer/route can consume.  Contrast is computed, not hoped for.
"""
from __future__ import annotations

import hashlib
import html
import re

from .core import RichMsgError

PALETTES = {
    "midnight_gold": {"bg": "#0B0B12", "surface": "#16162A", "accent": "#E8B84B", "text": "#F5EFE0", "muted": "#A79E8A"},
    "pix_green": {"bg": "#06231C", "surface": "#0B3D31", "accent": "#32BCAD", "text": "#EFFFFB", "muted": "#9AD8CE"},
    "sunset": {"bg": "#2A0E1E", "surface": "#471633", "accent": "#FF7A59", "text": "#FFF1E8", "muted": "#D8A7B8"},
    "paper": {"bg": "#FAF6EE", "surface": "#FFFFFF", "accent": "#1D4ED8", "text": "#141414", "muted": "#5B5B5B"},
    "neon_noir": {"bg": "#050505", "surface": "#101018", "accent": "#00E5FF", "text": "#F2F2F2", "muted": "#8A8A9A"},
    "royal": {"bg": "#160A2E", "surface": "#25124D", "accent": "#C084FC", "text": "#F3EFFF", "muted": "#B7A6D9"},
}
TYPOGRAPHY = {
    "display_serif": {"family": "Georgia, 'Times New Roman', serif", "amount_weight": 700, "amount_scale": 2.6, "tracking": "-0.02em"},
    "grotesk": {"family": "'Inter', system-ui, sans-serif", "amount_weight": 800, "amount_scale": 2.4, "tracking": "-0.03em"},
    "mono_ticket": {"family": "'JetBrains Mono', monospace", "amount_weight": 700, "amount_scale": 2.0, "tracking": "0"},
    "rounded": {"family": "'Nunito', system-ui, sans-serif", "amount_weight": 900, "amount_scale": 2.5, "tracking": "-0.01em"},
}
LAYOUTS = {
    "hero_amount": {"order": ["label", "amount", "note", "meta", "cta"], "align": "center", "radius_px": 24, "padding_px": 28},
    "ticket": {"order": ["label", "note", "amount", "meta", "cta"], "align": "left", "radius_px": 16, "padding_px": 20, "perforation": True},
    "minimal": {"order": ["amount", "label", "note"], "align": "left", "radius_px": 12, "padding_px": 18},
    "poster": {"order": ["note", "amount", "label", "meta", "cta"], "align": "center", "radius_px": 32, "padding_px": 36},
}
MOTIFS = ("confetti", "rings", "grid", "waves", "stars", "none")


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


def personalize(template: str, fields: dict) -> str:
    """{name}-style substitution; unknown keys stay visible, values escaped
    by renderers (kept raw here so text preview stays readable)."""
    def sub(m):
        key = m.group(1)
        return str(fields[key]) if key in fields else m.group(0)
    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", sub, template)


def generative_variant(seed: str) -> dict:
    """Deterministic variant from a seed: same seed -> same card, forever."""
    digest = hashlib.sha256(seed.encode()).digest()
    pick = lambda options, i: options[digest[i] % len(options)]  # noqa: E731
    return {"palette": pick(sorted(PALETTES), 0), "typography": pick(sorted(TYPOGRAPHY), 1),
            "layout": pick(sorted(LAYOUTS), 2), "motif": pick(list(MOTIFS), 3),
            "motif_density": 0.2 + (digest[4] % 70) / 100, "seed": seed}


def animated_variant(kind: str = "shimmer") -> dict:
    if kind not in ("shimmer", "float", "count_up", "confetti_burst", "none"):
        raise RichMsgError(f"unknown animation {kind!r}")
    return {"kind": kind, "duration_ms": 1800 if kind != "none" else 0, "easing": "ease-out",
            "loop": kind in ("shimmer", "float"),
            "keyframes": ([{"at": 0, "opacity": 0, "translate_y_px": 12},
                           {"at": 0.6, "opacity": 1, "translate_y_px": 0},
                           {"at": 1, "opacity": 1, "translate_y_px": 0}] if kind != "none" else []),
            "reduced_motion_fallback": "static final frame, no motion"}


def design_card(spec: dict, *, palette: str | None = None, typography: str | None = None,
                layout: str | None = None, seed: str | None = None,
                personal: dict | None = None, headline: str = "{name}, this one's for you",
                animation: str = "shimmer") -> dict:
    """Attach a creative design to a built spec (returns a new dict)."""
    variant = generative_variant(seed) if seed else {}
    palette = palette or variant.get("palette", "midnight_gold")
    typography = typography or variant.get("typography", "grotesk")
    layout = layout or variant.get("layout", "hero_amount")
    for name, table in ((palette, PALETTES), (typography, TYPOGRAPHY), (layout, LAYOUTS)):
        if name not in table:
            raise RichMsgError(f"unknown design token {name!r}")
    pal = PALETTES[palette]
    ratio = contrast_ratio(pal["text"], pal["bg"])
    if ratio < 4.5:
        raise RichMsgError(f"palette {palette} text/bg contrast {ratio} < 4.5 (WCAG AA)")
    guard = (spec.get("meta") or {}).get("guard") or {}
    design = {"palette_name": palette, "palette": pal, "typography_name": typography,
              "typography": TYPOGRAPHY[typography], "layout_name": layout, "layout": LAYOUTS[layout],
              "motif": variant.get("motif", "rings"), "motif_density": variant.get("motif_density", 0.4),
              "headline": personalize(headline, personal or {}),
              "animation": animated_variant(animation),
              "contrast_text_bg": ratio,
              "label": guard.get("label"), "watermark": guard.get("watermark")}
    out = {**spec, "meta": {**(spec.get("meta") or {}), "design": design}}
    # background claim field mirrors the palette for route adapters that support it
    if spec["kind"] == "request_payment":
        out["fields"] = {**spec["fields"], "background": {"palette": palette, "accent": pal["accent"],
                                                          "provenance": "unverified claim field"}}
    return out


def escape(s) -> str:
    return html.escape(str(s), quote=True)
