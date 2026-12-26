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
    # wave 26 expansion (all contrast-verified in tests: text/bg, text/surface,
    # muted/bg and accent/bg each >= 4.5)
    "birthday_candy": {"bg": "#2B0A2E", "surface": "#45124A", "accent": "#FFD166", "text": "#FFF7FB", "muted": "#E8B7D4"},
    "ocean_depth": {"bg": "#041E2E", "surface": "#0A3448", "accent": "#7FDBFF", "text": "#EFFAFF", "muted": "#A8CCE0"},
    "forest_moss": {"bg": "#0E2417", "surface": "#1B3D28", "accent": "#B7E26B", "text": "#F2FBEA", "muted": "#B9D3AC"},
    "crimson_stage": {"bg": "#2A060B", "surface": "#47101A", "accent": "#FFB3A7", "text": "#FFF3F0", "muted": "#E0A9A4"},
    "mono_ink": {"bg": "#FFFFFF", "surface": "#F2F2F2", "accent": "#0B3D91", "text": "#0A0A0A", "muted": "#404040"},
    "sand_dune": {"bg": "#FBF3E4", "surface": "#FFFFFF", "accent": "#9A3412", "text": "#292019", "muted": "#5F4B38"},
    "lavender_mist": {"bg": "#F3F0FF", "surface": "#FFFFFF", "accent": "#5B21B6", "text": "#221640", "muted": "#4C4370"},
    "citrus_pop": {"bg": "#1F2A05", "surface": "#35450D", "accent": "#FDE68A", "text": "#FDFFE8", "muted": "#D3E0A8"},
    "slate_pro": {"bg": "#0F172A", "surface": "#1E293B", "accent": "#93C5FD", "text": "#F1F5F9", "muted": "#B6C2D4"},
    "rose_quartz": {"bg": "#FFF1F2", "surface": "#FFFFFF", "accent": "#9F1239", "text": "#3F0D1E", "muted": "#6B3448"},
}
TYPOGRAPHY = {
    "display_serif": {"family": "Georgia, 'Times New Roman', serif", "amount_weight": 700, "amount_scale": 2.6, "tracking": "-0.02em"},
    "grotesk": {"family": "'Inter', system-ui, sans-serif", "amount_weight": 800, "amount_scale": 2.4, "tracking": "-0.03em"},
    "mono_ticket": {"family": "'JetBrains Mono', monospace", "amount_weight": 700, "amount_scale": 2.0, "tracking": "0"},
    "rounded": {"family": "'Nunito', system-ui, sans-serif", "amount_weight": 900, "amount_scale": 2.5, "tracking": "-0.01em"},
    "condensed_poster": {"family": "'Archivo Narrow', 'Arial Narrow', sans-serif", "amount_weight": 800, "amount_scale": 3.0, "tracking": "0.01em"},
    "editorial": {"family": "'Source Serif 4', Georgia, serif", "amount_weight": 600, "amount_scale": 2.2, "tracking": "0"},
    "handwritten_note": {"family": "'Segoe Print', 'Comic Sans MS', cursive", "amount_weight": 700, "amount_scale": 2.1, "tracking": "0"},
    "techno": {"family": "'Space Grotesk', system-ui, sans-serif", "amount_weight": 700, "amount_scale": 2.7, "tracking": "-0.04em"},
}
LAYOUTS = {
    "hero_amount": {"order": ["label", "amount", "note", "meta", "cta"], "align": "center", "radius_px": 24, "padding_px": 28},
    "ticket": {"order": ["label", "note", "amount", "meta", "cta"], "align": "left", "radius_px": 16, "padding_px": 20, "perforation": True},
    "minimal": {"order": ["amount", "label", "note"], "align": "left", "radius_px": 12, "padding_px": 18},
    "poster": {"order": ["note", "amount", "label", "meta", "cta"], "align": "center", "radius_px": 32, "padding_px": 36},
    "split_header": {"order": ["label", "headline", "body", "items", "cta", "footer"], "align": "left", "radius_px": 20, "padding_px": 24, "split": True},
    "menu_board": {"order": ["headline", "items", "note", "cta", "footer"], "align": "left", "radius_px": 14, "padding_px": 22, "dotted_leaders": True},
    "invoice_sheet": {"order": ["label", "headline", "items", "amount", "meta", "cta"], "align": "left", "radius_px": 8, "padding_px": 24, "ruled": True},
    "poll_bars": {"order": ["headline", "items", "meta", "cta"], "align": "left", "radius_px": 18, "padding_px": 22, "bars": True},
    "sticker_square": {"order": ["headline", "body", "footer"], "align": "center", "radius_px": 28, "padding_px": 20, "aspect": "1:1"},
    "banner_strip": {"order": ["headline", "body", "cta"], "align": "left", "radius_px": 999, "padding_px": 16, "aspect": "wide"},
    "center_stage": {"order": ["label", "headline", "amount", "body", "cta", "footer"], "align": "center", "radius_px": 26, "padding_px": 32},
    "card_stack": {"order": ["headline", "body", "items", "cta"], "align": "left", "radius_px": 22, "padding_px": 24, "stacked": True},
}
MOTIFS = ("confetti", "rings", "grid", "waves", "stars", "none", "balloons", "hearts",
          "sparkles", "laurel", "bauhaus", "topography", "checker", "sunburst")


def _lum(hex_color: str) -> float:
    if not isinstance(hex_color, str) or not re.fullmatch(
            r"#?[0-9a-fA-F]{6}", hex_color.strip()):
        raise RichMsgError("colour must be a #RRGGBB hex string")
    h = hex_color.strip().lstrip("#")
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
    if not isinstance(template, str):
        raise RichMsgError("template must be a string")
    if not isinstance(fields, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in fields.items()):
        raise RichMsgError("fields must map strings to strings")
    def sub(m):
        key = m.group(1)
        return fields[key] if key in fields else m.group(0)
    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", sub, template)


def generative_variant(seed: str) -> dict:
    """Deterministic variant from a seed: same seed -> same card, forever."""
    if not isinstance(seed, str) or not seed:
        raise RichMsgError("seed must be a non-empty string")
    digest = hashlib.sha256(seed.encode()).digest()
    pick = lambda options, i: options[digest[i] % len(options)]  # noqa: E731
    return {"palette": pick(sorted(PALETTES), 0), "typography": pick(sorted(TYPOGRAPHY), 1),
            "layout": pick(sorted(LAYOUTS), 2), "motif": pick(list(MOTIFS), 3),
            "motif_density": 0.2 + (digest[4] % 70) / 100, "seed": seed,
            "gradient_angle_deg": (digest[5] % 24) * 15,
            "motif_scale": 0.75 + (digest[6] % 60) / 100,
            "animation": pick(list(ANIMATIONS), 7)}


def generative_variants(seed: str, count: int) -> list[dict]:
    """``count`` distinct deterministic variants derived from one seed
    (seed, seed#1, seed#2, ... de-duplicated on the design tuple)."""
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 64:
        raise RichMsgError("count must be an int in 1..64")
    out, seen, i = [], set(), 0
    while len(out) < count:
        v = generative_variant(seed if i == 0 else f"{seed}#{i}")
        key = (v["palette"], v["typography"], v["layout"], v["motif"])
        if key not in seen:
            seen.add(key); out.append(v)
        i += 1
        if i > count * 40:  # pragma: no cover - space is huge (16*8*12*14)
            raise RichMsgError("could not derive distinct variants")
    return out


def palette_contrast_report(name: str | None = None) -> dict:
    """WCAG ratios for one palette (or all): text/bg, text/surface,
    muted/bg, accent/bg. ``aa`` = every pair >= 4.5."""
    names = [name] if name else sorted(PALETTES)
    report = {}
    for n in names:
        if n not in PALETTES:
            raise RichMsgError("unknown palette")
        pal = PALETTES[n]
        ratios = {f"{a}_on_{b}": contrast_ratio(pal[a], pal[b])
                  for a, b in (("text", "bg"), ("text", "surface"),
                               ("muted", "bg"), ("accent", "bg"))}
        report[n] = {**ratios, "aa": all(v >= 4.5 for v in ratios.values())}
    return report[name] if name else report


def best_text_on(bg_hex: str) -> str:
    """Black or white, whichever contrasts more on ``bg_hex`` (for
    renderer-chosen foregrounds on accent fills)."""
    return "#000000" if contrast_ratio("#000000", bg_hex) >= contrast_ratio("#FFFFFF", bg_hex) else "#FFFFFF"


ANIMATIONS = ("shimmer", "float", "count_up", "confetti_burst", "bounce_in",
              "typewriter", "marquee", "pulse_ring", "flip_card", "gradient_shift", "none")

_KEYFRAMES = {
    "shimmer": [{"at": 0, "opacity": 0, "translate_y_px": 12},
                {"at": 0.6, "opacity": 1, "translate_y_px": 0},
                {"at": 1, "opacity": 1, "translate_y_px": 0}],
    "float": [{"at": 0, "translate_y_px": 0}, {"at": 0.5, "translate_y_px": -8},
              {"at": 1, "translate_y_px": 0}],
    "count_up": [{"at": 0, "amount_fraction": 0}, {"at": 1, "amount_fraction": 1}],
    "confetti_burst": [{"at": 0, "motif_density": 0, "scale": 0.9},
                       {"at": 0.4, "motif_density": 1, "scale": 1.02},
                       {"at": 1, "motif_density": 0.4, "scale": 1}],
    "bounce_in": [{"at": 0, "scale": 0.8, "opacity": 0},
                  {"at": 0.6, "scale": 1.05, "opacity": 1},
                  {"at": 0.8, "scale": 0.98}, {"at": 1, "scale": 1}],
    "typewriter": [{"at": 0, "chars_fraction": 0}, {"at": 1, "chars_fraction": 1}],
    "marquee": [{"at": 0, "translate_x_pct": 100}, {"at": 1, "translate_x_pct": -100}],
    "pulse_ring": [{"at": 0, "ring_scale": 1, "ring_opacity": 0.6},
                   {"at": 1, "ring_scale": 1.6, "ring_opacity": 0}],
    "flip_card": [{"at": 0, "rotate_y_deg": 90, "opacity": 0},
                  {"at": 1, "rotate_y_deg": 0, "opacity": 1}],
    "gradient_shift": [{"at": 0, "gradient_angle_deg": 0},
                       {"at": 1, "gradient_angle_deg": 360}],
    "none": [],
}
_LOOPING = {"shimmer", "float", "marquee", "pulse_ring", "gradient_shift"}


def animated_variant(kind: str = "shimmer") -> dict:
    if kind not in ANIMATIONS:
        raise RichMsgError("unknown animation")
    return {"kind": kind, "duration_ms": 1800 if kind != "none" else 0, "easing": "ease-out",
            "loop": kind in _LOOPING,
            "keyframes": [dict(k) for k in _KEYFRAMES[kind]],
            "reduced_motion_fallback": "static final frame, no motion"}


def design_card(spec: dict, *, palette: str | None = None, typography: str | None = None,
                layout: str | None = None, seed: str | None = None,
                personal: dict | None = None, headline: str = "{name}, this one's for you",
                animation: str | None = None, motif: str | None = None,
                occasion: str | None = None) -> dict:
    """Attach a creative design to a built spec (returns a new dict)."""
    if not isinstance(spec, dict) or not isinstance(spec.get("fields"), dict) \
            or not isinstance(spec.get("kind"), str):
        raise RichMsgError("spec must be a richmsg spec object")
    if personal is not None and not isinstance(personal, dict):
        raise RichMsgError("personal must be an object")
    if not isinstance(headline, str):
        raise RichMsgError("headline must be a string")
    variant = generative_variant(seed) if seed else {}
    palette = palette or variant.get("palette", "midnight_gold")
    typography = typography or variant.get("typography", "grotesk")
    layout = layout or variant.get("layout", "hero_amount")
    for name, table in ((palette, PALETTES), (typography, TYPOGRAPHY), (layout, LAYOUTS)):
        if name not in table:
            raise RichMsgError("unknown design token")
    motif = motif or variant.get("motif", "rings")
    if motif not in MOTIFS:
        raise RichMsgError("unknown motif")
    pal = PALETTES[palette]
    report = palette_contrast_report(palette)
    ratio = report["text_on_bg"]
    if not report["aa"]:
        raise RichMsgError("palette fails WCAG AA contrast")
    guard = (spec.get("meta") or {}).get("guard") or {}
    design = {"palette_name": palette, "palette": pal, "typography_name": typography,
              "typography": TYPOGRAPHY[typography], "layout_name": layout, "layout": LAYOUTS[layout],
              "motif": motif, "motif_density": variant.get("motif_density", 0.4),
              "motif_scale": variant.get("motif_scale", 1.0),
              "gradient_angle_deg": variant.get("gradient_angle_deg", 135),
              "occasion": occasion,
              "headline": personalize(headline, personal or {}),
              "animation": animated_variant(animation or variant.get("animation", "shimmer")),
              "contrast_text_bg": ratio, "contrast": report,
              "label": guard.get("label"), "watermark": guard.get("watermark")}
    out = {**spec, "meta": {**(spec.get("meta") or {}), "design": design}}
    # background claim field mirrors the palette for route adapters that support it
    if spec["kind"] == "request_payment":
        out["fields"] = {**spec["fields"], "background": {"palette": palette, "accent": pal["accent"],
                                                          "provenance": "unverified claim field"}}
    return out


def escape(s) -> str:
    return html.escape(str(s), quote=True)
