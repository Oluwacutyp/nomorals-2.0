"""Theme preview cards (Wave 33) — Neon Empire / Royal Ledger /
Lagos Pop.  Stephanie picked all three, rotating by season/tenant;
these previews are each family's shop window in that rotation.

A preview is the honest shop window for a family: text card (any
chat), SVG card (a real generated image artefact with labelled
swatches), alt text, and the WCAG audit — so the pick can be made
from evidence, in any surface, by someone who cannot see colour at
all.  Nothing here sends or persists; ``record_pick`` shapes the
decision record an integrator stores (Stephanie's recorded pick:
rotate all three; a family pin remains possible per tenant).
"""
from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import date

from .identity import (THEME_PICK, RotationPolicy, ThemeFamily,
                       audit_theme, repair_contrast, rotation_schedule,
                       season_for, theme_family, themed_identity)
from .typography import apply_font

__all__ = ["ThemePreview", "preview_theme", "preview_all",
           "record_pick"]


@dataclass(frozen=True)
class ThemePreview:
    theme: str
    display: str
    status: str
    tenant: str
    season: str
    dark: bool
    text: str
    svg: str
    alt_text: str
    audit: dict
    identity: dict

    def to_dict(self, include_svg: bool = True) -> dict:
        out = {"theme": self.theme, "display": self.display,
               "status": self.status, "tenant": self.tenant,
               "season": self.season, "dark": self.dark,
               "text": self.text, "alt_text": self.alt_text,
               "audit": self.audit, "identity": self.identity}
        if include_svg:
            out["svg"] = self.svg
        return out


def _alt(fam: ThemeFamily, season: str, dark: bool, audit: dict) -> str:
    pairs = audit["pairs"]
    return (f"{fam.display} theme preview, {'dark' if dark else 'light'}"
            f" variant, {season} season. {fam.tagline}. "
            f"{fam.description} Motif {fam.motif}, pattern "
            f"{fam.pattern}. Header font {fam.header_font}, body font "
            f"{fam.body_font}. Text contrast {pairs['ink_on_bg']}:1 "
            f"(WCAG {audit['wcag']}). Status: {THEME_PICK}.")


def _text_card(fam: ThemeFamily, ident, audit: dict) -> str:
    from .typography import display_width
    pal = ident.palette
    pairs = audit["pairs"]
    width = 46

    def row(text: str) -> str:
        while display_width(text) > width - 1:
            text = text[:-2].rstrip() + "…"
        return "│ " + text + " " * max(0, width - 1
                                       - display_width(text)) + "│"

    head = apply_font(fam.display.upper(), fam.header_font)
    sample = apply_font("Arena Champion", fam.header_font)
    lines = [f"╭{'─' * width}╮",
             row(f"{fam.motif} {head} — {fam.tagline}"),
             row(ident.divider),
             row(f"{sample}"),
             row("(plain twin: Arena Champion)")]
    for role, hexv in fam.swatches(ident.dark):
        shown = pal.accent if role == "accent" else hexv
        lines.append(row(f"■ {role:<10} {shown}"))
    lines += [
        row(f"fonts: {fam.header_font} / {fam.body_font}"),
        row(f"       accent {fam.accent_font}"),
        row(f"motifs {' '.join(fam.motifs)} · {fam.pattern}"),
        row(f"seasons: {', '.join(fam.season_affinity)}"),
        row(f"WCAG {audit['wcag']}: ink {pairs['ink_on_bg']}:1 · "
            f"muted {pairs['muted_on_bg']}:1"),
        row(f"accent {pairs['accent_on_bg']}:1 · "
            f"accent-ink {pairs['accent_ink_on_accent']}:1"),
        row(f"status: {THEME_PICK}"),
        f"╰{'─' * width}╯",
    ]
    return "\n".join(lines)


def _svg_card(fam: ThemeFamily, ident, audit: dict, alt: str,
              width: int = 900, height: int = 560) -> str:
    pal = ident.palette
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    ink = repair_contrast(pal.ink, pal.background)
    chips = []
    x = 60
    for role, hexv in fam.swatches(ident.dark):
        shown = pal.accent if role == "accent" else hexv
        chip_ink = repair_contrast(ink, shown)
        chips.append(
            f"<g><rect x='{x}' y='330' width='104' height='104' "
            f"rx='16' fill='{shown}' stroke='{ink}' "
            f"stroke-opacity='0.35'/>"
            f"<text x='{x + 52}' y='382' font-size='17' "
            f"font-weight='700' text-anchor='middle' "
            f"fill='{chip_ink}'>{esc(role)}</text>"
            f"<text x='{x + 52}' y='462' font-size='16' "
            f"text-anchor='middle' fill='{ink}'>{esc(shown)}</text></g>")
        x += 116
    pattern = " ".join(fam.motifs * 6)
    pairs = audit["pairs"]
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' "
        f"height='{height}' viewBox='0 0 {width} {height}' role='img' "
        f"aria-label='{esc(alt)}'><title>{esc(fam.display)} theme"
        f"</title><desc>{esc(alt)}</desc>"
        f"<rect width='{width}' height='{height}' rx='36' "
        f"fill='{pal.background}'/>"
        f"<rect width='{width}' height='16' fill='{pal.accent}'/>"
        f"<text x='60' y='92' font-size='30' fill='{pal.accent}'>"
        f"{esc(pattern)}</text>"
        f"<text x='60' y='168' font-size='72' font-weight='800' "
        f"fill='{ink}'>{esc(fam.motif)} {esc(fam.display)}</text>"
        f"<text x='60' y='216' font-size='32' fill='{ink}'>"
        f"{esc(fam.tagline)}</text>"
        f"<text x='60' y='262' font-size='24' fill='{pal.muted}'>"
        f"{esc(fam.description[:96])}</text>"
        f"<text x='60' y='300' font-size='22' fill='{ink}'>"
        f"fonts {esc(fam.header_font)} / {esc(fam.body_font)} / "
        f"{esc(fam.accent_font)} · {esc(fam.pattern)} · "
        f"{esc(ident.season)}</text>"
        + "".join(chips)
        + f"<text x='60' y='512' font-size='22' fill='{ink}'>"
          f"WCAG {audit['wcag']} · ink {pairs['ink_on_bg']}:1 · "
          f"muted {pairs['muted_on_bg']}:1 · accent "
          f"{pairs['accent_on_bg']}:1</text>"
          f"<text x='{width - 60}' y='512' font-size='22' "
          f"text-anchor='end' fill='{pal.muted}'>"
          f"{esc(ident.tenant)} · {THEME_PICK}</text></svg>")


def preview_theme(name: str | ThemeFamily, tenant: str = "preview",
                  day: date | None = None, *,
                  season: str | None = None,
                  hemisphere: str = "north",
                  climate: str = "temperate",
                  dark: bool | None = None) -> ThemePreview:
    """One family's preview card (text + SVG + alt + audit) as a
    tenant would wear it in the given season."""
    fam = theme_family(name)
    season = season or season_for(day or date.today(),
                                  hemisphere, climate)
    ident = themed_identity(tenant, fam, season, dark=dark)
    audit = audit_theme(fam, season, ident.dark, tenant)
    alt = _alt(fam, season, ident.dark, audit)
    return ThemePreview(
        theme=fam.name, display=fam.display, status=THEME_PICK,
        tenant=ident.tenant, season=season, dark=ident.dark,
        text=_text_card(fam, ident, audit),
        svg=_svg_card(fam, ident, audit, alt), alt_text=alt,
        audit=audit, identity=ident.to_dict())


def preview_all(tenant: str = "preview", day: date | None = None, *,
                season: str | None = None,
                hemisphere: str = "north",
                climate: str = "temperate",
                policy: RotationPolicy | None = None,
                schedule_days: int = 21) -> dict:
    """All three previews side by side plus the rotation they live
    under.  Stephanie's pick is recorded in the packet itself:
    ``pick="rotate"`` — all three, by season/tenant."""
    day = day or date.today()
    previews = [preview_theme(name, tenant, day, season=season,
                              hemisphere=hemisphere, climate=climate)
                for name in ("neon", "royal", "lagos_pop")]
    return {"status": THEME_PICK, "pick": "rotate", "tenant": tenant,
            "date": day.isoformat(),
            "previews": [p.to_dict() for p in previews],
            "rotation": [s.to_dict() for s in rotation_schedule(
                tenant, day, schedule_days, policy=policy,
                hemisphere=hemisphere, climate=climate)],
            "choices": ["neon", "royal", "lagos_pop", "rotate"]}


def record_pick(choice: str, *, picked_by: str = "Stephanie",
                day: date | None = None,
                cadence_days: int = 7) -> dict:
    """Shape the decision record for a pick (a family, or 'rotate'
    to keep all three turning).  Pure data — persistence and wiring
    are the integrator's; a tenant pin/override still outranks the
    house pick for that tenant."""
    day = day or date.today()
    if str(choice).strip().lower() in ("rotate", "rotation", "all"):
        return {"pick": "rotate", "picked_by": picked_by,
                "date": day.isoformat(), "status": "picked",
                "policy": {"cadence_days": int(cadence_days),
                           "order": ["neon", "royal", "lagos_pop"]}}
    fam = theme_family(choice)
    return {"pick": fam.name, "display": fam.display,
            "picked_by": picked_by, "date": day.isoformat(),
            "status": "picked",
            "policy": {"pinned": fam.name,
                       "rotation_still_available": True}}
