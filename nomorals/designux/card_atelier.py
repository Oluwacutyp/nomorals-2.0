"""Devon Card Atelier: generated card art, SVG spec -> real PNG.

Wave 50 (design builder).  Stephanie: beyond in every aspect —
architecture, fun, attractiveness, creativity, fonts — with the
three picked identities (Neon Empire / Royal Ledger / Lagos Pop)
rotating by season/tenant.  The wave-47 land and rich-list cards
are honest SVG, but both packets carry ``needs_rasterize`` /
``rasterization_required_for_live``: WhatsApp and Telegram photo
routes want raster, and no tournament card exists at all.  This
department closes that gap as one pipeline, not three one-offs:

* **One scene spec, two renders.**  A card is a deterministic scene
  (gradient ground, seeded family pattern, panels, bars, bracket
  lines, plot cells, text with roles) built once.  The same scene
  serializes to SVG (``role=img``, title/desc = alt text) and
  rasterizes to PNG through Pillow when available — never by
  parsing the SVG back, so the two renders cannot drift apart.
  Same inputs = byte-identical SVG and PNG = same sha256, which is
  the cache key and the delivery dedupe key.  No Pillow = the
  packet says ``raster_unavailable`` plainly and ships SVG + text;
  it never pretends a photo leg exists.
* **Three arena surfaces.**  Land (district plot map, scarcity bar,
  list-vs-you price rows), rich list (podium medallions for the top
  three, share-of-wealth bars, badges, movement), tournament
  (bracket columns with connector lines, champion medallion,
  prize pool).  Inputs are plain dicts the arena already emits;
  this module imports nothing from arena (designux stands alone)
  and moves no money, writes no state, sends nothing.
* **Typography pairing applied, not just scored.**  The wave-46
  pairing engine picks header/body/accent for theme+purpose; the
  atelier applies it everywhere it counts: caption headline wears
  the header alphabet, subtitle the accent, money/counts/scores
  stay plain protected digits, the SVG/PNG text carries the paired
  font stacks (serif ceremony vs sans signal vs mono ledger), and
  a plain-text twin + full alt text ride every card.  Accessible
  mode raises the pairing floors.
* **WCAG by construction.**  Every text primitive records the
  ground it sits on; ink is contrast-repaired to AA (4.5:1, 3:1
  for large display) before it enters the scene, and
  :func:`audit_card_art` re-measures the finished scene so the
  claim is checked, not asserted.  Colour never carries meaning
  alone: scarcity, movement and wins are labelled in words.
* **Packets + fake legs.**  One packet renders WhatsApp (image
  header + caption + <=3 buttons or a list), Telegram (photo +
  caption + inline keyboard inside the 64-byte callback budget)
  and numbered text.  :class:`FakeCardArtTransport` records legs
  with fingerprint dedupe; no transport = ``pending``, a raising
  transport = ``failed`` — nothing is ever faked sent.
* **Privacy.**  Display names are scrubbed of phone/JID/email
  shapes before they can reach any surface (the wave-29 sparks
  lesson); a name that is only an identity becomes a neutral
  label, never a digit-derived one.

Domain naming throughout: this is the Card Atelier, its surfaces
are land / rich-list / tournament cards.  Benchmarks are credited
in docs/WAVE50_DESIGN.md only.
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import math
import random
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Sequence

from .identity import (contrast_ratio, repair_contrast, season_for,
                       theme_family, theme_for_day, themed_identity)
from .typography import apply_font, coverage, plain, readability
from .wave46_design import best_pairing

__all__ = [
    "CARD_KINDS", "CardArtError", "CardArtSpec", "scrub_name",
    "land_card_art", "rich_list_card_art", "tournament_card_art",
    "card_art_for_day", "render_svg", "render_png", "pillow_status",
    "build_card_packet", "FakeCardArtTransport", "deliver_card_art",
    "audit_card_art", "cache_stats", "clear_cache",
    "atelier_integrator_bundle",
]

CARD_KINDS = ("land", "rich_list", "tournament")
_PURPOSE = {"land": "ledger", "rich_list": "ledger",
            "tournament": "arena_result"}
_W = 1080
_MARGIN = 64
_PHONE_RE = re.compile(
    r"(?:\+?\d[\d\s().-]{6,}\d)(?:@[a-z.]+)?"
    r"|\b\d{7,}@[a-z.]+\b|[\w.+-]+@[\w-]+(\.[\w.]+)+")
_JID_SUFFIXES = ("@s.whatsapp.net", "@c.us", "@lid", "@g.us",
                 "@broadcast")


class CardArtError(ValueError):
    """Malformed card-art call (bad kind, empty card, bad rows)."""


def scrub_name(text: Any, fallback: str = "Anonymous") -> str:
    """A display name safe for any surface: phone/JID/email shapes
    redacted; an identity-only name becomes ``fallback``."""
    raw = str(text or "").strip()
    low = raw.lower()
    if not raw or low.endswith(_JID_SUFFIXES) or "@" in low:
        return fallback
    digits = sum(c.isdigit() for c in raw)
    if digits >= 7 and digits >= len(raw.replace(" ", "")) - 2:
        return fallback
    out = re.sub(r"\s{2,}", " ", _PHONE_RE.sub("[redacted]", raw))
    out = out.strip(" ·,-")
    return out or fallback


def _scrub_text(text: Any) -> str:
    out = _PHONE_RE.sub("[redacted]", str(text or ""))
    return re.sub(r"\s{2,}", " ", out).strip()


# ── typography: pairing -> stacks, sizes, caption styling ───────

_STACKS = (
    ("serif", "Georgia,'Times New Roman',serif"),
    ("sans", "'Segoe UI',Helvetica,Arial,sans-serif"),
    ("script", "'Segoe Script','Brush Script MT',cursive"),
    ("fraktur", "'Old English Text MT',Georgia,serif"),
    ("monospace", "'Consolas','DejaVu Sans Mono',monospace"),
    ("double_struck", "Georgia,serif"),
    ("smallcaps", "'Segoe UI',Helvetica,Arial,sans-serif"),
    ("circled", "'Segoe UI',Helvetica,Arial,sans-serif"),
    ("squared", "'Segoe UI',Helvetica,Arial,sans-serif"),
    ("fullwidth", "'Segoe UI',Helvetica,Arial,sans-serif"),
    ("plain", "'Segoe UI',Helvetica,Arial,sans-serif"),
)


def _stack(font: str) -> str:
    for prefix, stack in _STACKS:
        if font.startswith(prefix):
            return stack
    return _STACKS[1][1]


def _weight(font: str) -> int:
    return 800 if "bold" in font else 600 if font == "smallcaps" else 400


def _italic(font: str) -> bool:
    return "italic" in font or font.startswith(("script", "serif_i"))


@dataclass(frozen=True)
class _Type:
    """The applied pairing: unicode alphabets for chat captions,
    font stacks + weights for SVG/PNG, modular sizes for the card."""
    header: str
    body: str
    accent: str
    score: float
    accessible: bool

    def stack(self, role: str) -> str:
        return _stack({"header": self.header, "body": self.body,
                       "accent": self.accent,
                       "numeric": "monospace"}[role])

    def font_name(self, role: str) -> str:
        return {"header": self.header, "body": self.body,
                "accent": self.accent, "numeric": "monospace"}[role]

    def to_dict(self) -> dict:
        return {"header": self.header, "body": self.body,
                "accent": self.accent, "numeric": "monospace",
                "score": self.score, "accessible": self.accessible,
                "stacks": {r: self.stack(r) for r in
                           ("header", "body", "accent", "numeric")},
                "caption_rule": "headline styled, money/counts plain",
                "plain_twin": True}


def _pairing(theme: str, kind: str, title: str,
             accessible: bool) -> _Type:
    p = best_pairing(theme, _PURPOSE[kind], title or "Arena",
                     accessible=accessible)
    return _Type(p.header, p.body, p.accent, p.score, accessible)


# ── scene primitives ─────────────────────────────────────────────
# A primitive is a plain dict so the spec serializes, fingerprints
# and audits without custom encoders.  Text primitives carry `bg`
# (the ground beneath them) so WCAG is measurable after the fact.

def _text(x, y, s, size, fill, bg, role="body", anchor="start",
          spacing=0.0):
    return {"kind": "text", "x": round(x, 1), "y": round(y, 1),
            "text": str(s), "size": size, "fill": fill, "bg": bg,
            "role": role, "anchor": anchor, "spacing": spacing}


def _rect(x, y, w, h, fill, rx=0, opacity=1.0, stroke=None, sw=0):
    return {"kind": "rect", "x": round(x, 1), "y": round(y, 1),
            "w": round(w, 1), "h": round(h, 1), "fill": fill,
            "rx": rx, "opacity": opacity, "stroke": stroke, "sw": sw}


def _circle(cx, cy, r, fill, opacity=1.0, stroke=None, sw=0):
    return {"kind": "circle", "cx": round(cx, 1), "cy": round(cy, 1),
            "r": round(r, 1), "fill": fill, "opacity": opacity,
            "stroke": stroke, "sw": sw}


def _line(x1, y1, x2, y2, stroke, sw=3, opacity=1.0):
    return {"kind": "line", "x1": round(x1, 1), "y1": round(y1, 1),
            "x2": round(x2, 1), "y2": round(y2, 1), "stroke": stroke,
            "sw": sw, "opacity": opacity}


def _poly(points, fill, opacity=1.0):
    return {"kind": "polygon",
            "points": [[round(x, 1), round(y, 1)] for x, y in points],
            "fill": fill, "opacity": opacity}


_CHAR_W = {"header": 0.62, "body": 0.52, "accent": 0.55,
           "numeric": 0.60}


def _fit(s: str, size: float, role: str, max_w: float) -> str:
    """Truncate to the panel with an ellipsis; the full string
    always survives in alt text / plain twin."""
    s = str(s)
    cw = size * _CHAR_W.get(role, 0.55)
    if len(s) * cw <= max_w:
        return s
    keep = max(1, int(max_w / cw) - 1)
    return s[:keep].rstrip() + "…"


def _wrap(s: str, size: float, role: str, max_w: float,
          max_lines: int = 2) -> list[str]:
    words, lines, cur = str(s).split(), [], ""
    for word in words:
        cand = f"{cur} {word}".strip()
        if cur and len(cand) * size * _CHAR_W[role] > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit(lines[-1] + " …", size, role, max_w)
    return lines or [""]


# ── seeded family pattern (the art, not a colour swap) ──────────

def _pattern(fam, pal, seed: str, w: int, h: int) -> list[dict]:
    rng = random.Random(hashlib.sha256(seed.encode()).hexdigest())
    sw = dict(fam.swatches(pal_dark(fam, pal)))
    colours = [pal.accent, sw["secondary"], sw["tertiary"]]
    out: list[dict] = []
    if fam.pattern == "circuit-grid":          # Neon Empire traces
        for _ in range(26):
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            pts = [(x, y)]
            for _ in range(rng.randint(2, 4)):
                if rng.random() < 0.5:
                    x += rng.choice([-1, 1]) * rng.uniform(60, 220)
                else:
                    y += rng.choice([-1, 1]) * rng.uniform(40, 140)
                pts.append((x, y))
            c = rng.choice(colours)
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                out.append(_line(x1, y1, x2, y2, c, 3, 0.20))
            out.append(_circle(pts[-1][0], pts[-1][1], 7, c, 0.45))
    elif fam.pattern == "damask-diamond":      # Royal Ledger diamonds
        step = 150
        for row, yy in enumerate(range(-step, h + step, step)):
            off = step // 2 if row % 2 else 0
            for xx in range(-step + off, w + step, step):
                r = 46
                out.append(_poly([(xx, yy - r), (xx + r, yy),
                                  (xx, yy + r), (xx - r, yy)],
                                 rng.choice(colours), 0.10))
                out.append(_circle(xx, yy, 6, pal.accent, 0.35))
    else:                                      # Lagos Pop ankara
        for _ in range(34):
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            r = rng.uniform(26, 78)
            c = rng.choice(colours)
            shape = rng.random()
            if shape < 0.4:
                out.append(_poly([(x, y - r), (x + r, y + r),
                                  (x - r, y + r)], c, 0.16))
            elif shape < 0.75:
                out.append(_circle(x, y, r * 0.7, c, 0.14))
            else:
                out.append(_poly([(x, y - r), (x + r, y), (x, y + r),
                                  (x - r, y)], c, 0.18))
    return out


def pal_dark(fam, pal) -> bool:
    return pal.background == fam.dark_palette.background


# ── the spec ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class CardArtSpec:
    kind: str
    title: str
    subtitle: str
    theme: str
    display: str
    tenant: str
    season: str
    dark: bool
    width: int
    height: int
    palette: dict
    typography: dict
    primitives: tuple
    rows: tuple            # (label, value) plain pairs, full text
    alt_text: str
    caption: str           # styled headline + plain facts
    plain_caption: str     # the screen-reader / search twin
    buttons: tuple         # ((id, label), ...)
    fingerprint: str = field(default="")

    def to_dict(self, include_primitives: bool = False) -> dict:
        out = {"kind": self.kind, "title": self.title,
               "subtitle": self.subtitle, "theme": self.theme,
               "display": self.display, "tenant": self.tenant,
               "season": self.season, "dark": self.dark,
               "width": self.width, "height": self.height,
               "palette": dict(self.palette),
               "typography": self.typography,
               "rows": [list(r) for r in self.rows],
               "alt_text": self.alt_text, "caption": self.caption,
               "plain_caption": self.plain_caption,
               "buttons": [list(b) for b in self.buttons],
               "fingerprint": self.fingerprint}
        if include_primitives:
            out["primitives"] = [dict(p) for p in self.primitives]
        return out


class _Canvas:
    """Layout helper: themed ground, header, panels, rows.  Every
    ink colour is contrast-repaired against its ground on entry."""

    def __init__(self, fam, ident, typ: _Type):
        self.fam, self.pal, self.typ = fam, ident.palette, typ
        self.prims: list[dict] = []
        self.ink = repair_contrast(self.pal.ink, self.pal.background)
        self.muted = repair_contrast(self.pal.muted,
                                     self.pal.background)
        self.accent_ink = repair_contrast(self.pal.accent_ink,
                                          self.pal.accent)

    def text(self, x, y, s, size, fill, bg, role="body",
             anchor="start", max_w=None, spacing=0.0):
        floor = 3.0 if size >= 34 else 4.5   # WCAG large-text rule
        fill = repair_contrast(fill, bg, floor)
        if max_w:
            s = _fit(s, size, role, max_w)
        self.prims.append(_text(x, y, s, size, fill, bg, role,
                                anchor, spacing))
        return y

    def header(self, title: str, subtitle: str, kicker: str) -> float:
        pal = self.pal
        self.prims.append(_rect(0, 0, _W, 18, pal.accent))
        self.text(_MARGIN, 86, kicker.upper(), 27, pal.accent,
                  pal.background, "accent",
                  max_w=_W - 2 * _MARGIN, spacing=3.0)
        y = 86
        for line in _wrap(title, 64, "header", _W - 2 * _MARGIN):
            y += 74
            self.text(_MARGIN, y, line, 64, self.ink,
                      pal.background, "header")
        if subtitle:
            y += 52
            self.text(_MARGIN, y, subtitle, 34, self.muted,
                      pal.background, "accent",
                      max_w=_W - 2 * _MARGIN)
        y += 40
        self.prims.append(_rect(_MARGIN, y, 180, 8, pal.accent, rx=4))
        self.text(_W - _MARGIN, y + 8,
                  f"{self.fam.motif} {self.fam.display}", 26,
                  self.muted, pal.background, "accent", anchor="end")
        return y + 44

    def panel(self, y: float, h: float) -> float:
        self.prims.append(_rect(_MARGIN, y, _W - 2 * _MARGIN, h,
                                self.pal.surface, rx=24, opacity=0.92,
                                stroke=self.pal.accent, sw=2))
        return y

    def row(self, y: float, label: str, value: str,
            value_role: str = "numeric") -> float:
        bg = self.pal.surface
        self.text(_MARGIN + 36, y, label, 32, self.ink, bg, "body",
                  max_w=560)
        self.text(_W - _MARGIN - 36, y, value, 34, self.ink, bg,
                  value_role, anchor="end", max_w=340)
        return y + 58

    def bar(self, x, y, w, frac, fill, label, bg=None):
        bg = bg or self.pal.surface
        frac = max(0.0, min(1.0, float(frac)))
        self.prims.append(_rect(x, y, w, 26, self.muted, rx=13,
                                opacity=0.35))
        if frac > 0:
            self.prims.append(_rect(x, y, max(26, w * frac), 26,
                                    fill, rx=13))
        self.text(x, y - 14, label, 27, self.ink, bg, "body",
                  max_w=w)

    def footer(self, y: float, note: str) -> float:
        self.text(_MARGIN, y, note, 26, self.muted,
                  self.pal.background, "body",
                  max_w=_W - 2 * _MARGIN)
        return y + 48


def _finish(kind, title, subtitle, fam, ident, typ, canvas: _Canvas,
            rows, alt_parts, buttons, footer_note) -> CardArtSpec:
    height = int(canvas.prims and max(
        [p.get("y", 0) + p.get("h", 0) for p in canvas.prims]
        + [p.get("cy", 0) + p.get("r", 0) for p in canvas.prims]
        + [p.get("y", 0) for p in canvas.prims
           if p["kind"] == "text"]) + 56)
    pal = ident.palette
    ground = [{"kind": "gradient", "from": pal.background,
               "to": pal.surface, "w": _W, "h": height}]
    seed = f"{ident.tenant}|{kind}|{fam.name}|{ident.season}|{title}"
    prims = tuple(ground + _pattern(fam, pal, seed, _W, height)
                  + canvas.prims)
    alt = " ".join(p for p in alt_parts if p).strip()
    plain_lines = [title] + ([subtitle] if subtitle else []) \
        + [f"{k}: {v}" for k, v in rows] + [footer_note]
    plain_caption = "\n".join(plain_lines)
    head = apply_font(title.upper(), typ.header) \
        if coverage(title, typ.header) >= 0.8 else title.upper()
    sub = apply_font(subtitle, typ.accent) if subtitle and \
        coverage(subtitle, typ.accent) >= 0.8 else subtitle
    caption = "\n".join([f"{fam.motif} {head}"]
                        + ([sub] if sub else [])
                        + [f"{k}: {v}" for k, v in rows]
                        + [footer_note])
    spec = CardArtSpec(
        kind=kind, title=title, subtitle=subtitle, theme=fam.name,
        display=fam.display, tenant=ident.tenant,
        season=ident.season, dark=ident.dark, width=_W,
        height=height, palette={**vars(pal),
                                "ink_repaired": canvas.ink},
        typography=typ.to_dict(), primitives=prims,
        rows=tuple(rows), alt_text=alt, caption=caption,
        plain_caption=plain_caption, buttons=tuple(buttons))
    canon = json.dumps(spec.to_dict(include_primitives=True),
                       sort_keys=True, ensure_ascii=False)
    fp = hashlib.sha256(canon.encode()).hexdigest()
    object.__setattr__(spec, "fingerprint", fp)
    return spec


def _setup(kind, title, theme, tenant, season, dark, accessible,
           day):
    fam = theme_family(theme) if theme else None
    if fam is None:      # rotation decides (Stephanie: rotate all)
        decision = theme_for_day(tenant, day, season=season,
                                 dark=dark)
        fam = theme_family(decision.theme)
        ident = decision.identity
        season = ident.season
    else:
        season = season or season_for(day or date.today())
        ident = themed_identity(tenant, fam, season, dark=dark)
    typ = _pairing(fam.name, kind, title, accessible)
    return fam, ident, typ, _Canvas(fam, ident, typ)


def _buttons(raw, default):
    out = []
    for item in (raw if raw is not None else default):
        bid, label = item[0], item[1]
        bid = re.sub(r"[^a-z0-9_:-]", "_", str(bid).lower())[:40]
        label = _scrub_text(label)[:24]
        if bid and label:
            out.append((bid, label))
    return out[:10]


def _money(v: Any) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return _scrub_text(v)


# ── surface 1: land ──────────────────────────────────────────────

def land_card_art(district: Any, *, tenant: str = "default",
                  theme: str | None = None, season: str | None = None,
                  dark: bool | None = None, accessible: bool = False,
                  day: date | None = None,
                  buttons: Sequence | None = None) -> CardArtSpec:
    """Generated land card: plot map + scarcity + price rows.

    ``district`` dict: name, tier, plots_total, plots_sold,
    list_price, your_price, duty_note, owner_note (all optional
    except name; missing numbers are labelled, never invented)."""
    d = dict(district or {})
    name = scrub_name(d.get("name"), "Unnamed District")
    title = f"{name} Land"
    fam, ident, typ, cv = _setup("land", title, theme, tenant,
                                 season, dark, accessible, day)
    total = max(0, int(d.get("plots_total") or 0))
    sold = min(total, max(0, int(d.get("plots_sold") or 0)))
    left = total - sold
    tier = _scrub_text(d.get("tier") or "district")
    subtitle = f"{tier} · {left} of {total} plots left" if total \
        else tier
    y = cv.header(title, subtitle, "Devon Arena · Land Office")
    # plot map panel
    cols = 10
    rows_n = min(6, math.ceil(total / cols)) if total else 1
    cell, gap = 72, 14
    map_h = rows_n * (cell + gap) + 110
    cv.panel(y, map_h)
    cv.text(_MARGIN + 36, y + 52, "Plot map — filled = sold, "
            "outlined = available", 27, cv.muted, cv.pal.surface,
            "body", max_w=_W - 2 * _MARGIN - 72)
    shown = min(total, cols * rows_n)
    for i in range(shown):
        cx = _MARGIN + 36 + (i % cols) * (cell + gap)
        cy = y + 76 + (i // cols) * (cell + gap)
        if i < sold:
            cv.prims.append(_rect(cx, cy, cell, cell, cv.pal.accent,
                                  rx=12))
        else:
            cv.prims.append(_rect(cx, cy, cell, cell,
                                  cv.pal.background, rx=12,
                                  stroke=cv.pal.accent, sw=3))
    y += map_h + 36
    band = ("sold out" if total and not left else
            "critical" if total and left / total <= 0.1 else
            "low" if total and left / total <= 0.3 else "open")
    cv.panel(y, 150)
    cv.bar(_MARGIN + 36, y + 88, _W - 2 * _MARGIN - 72,
           (left / total if total else 0), cv.pal.accent,
           f"Scarcity: {band} — left {left}/{total}",
           bg=cv.pal.surface)
    y += 186
    rows = []
    if d.get("list_price") is not None:
        rows.append(("List price", f"{_money(d['list_price'])} sparks"))
    if d.get("your_price") is not None:
        rows.append(("Your price", f"{_money(d['your_price'])} sparks"))
    if d.get("duty_note"):
        rows.append(("Stamp duty", _scrub_text(d["duty_note"])))
    if d.get("owner_note"):
        rows.append(("Ownership", _scrub_text(d["owner_note"])))
    rows.append(("Plots left", f"{left} of {total} ({band})"))
    cv.panel(y, 40 + 58 * len(rows))
    ry = y + 72
    for label, value in rows:
        ry = cv.row(ry, label, value)
    y += 40 + 58 * len(rows) + 36
    note = f"{fam.display} · {ident.season} · prices in sparks"
    cv.footer(y, note)
    alt = [f"Land card for {name}, a {tier} district, in the "
           f"{fam.display} theme.",
           f"Plot map: {sold} of {total} plots sold, {left} left "
           f"({band})."] \
        + [f"{k}: {v}." for k, v in rows]
    btns = _buttons(buttons, [("arena_land_buy", "Buy a plot"),
                              ("arena_land_map", "All districts"),
                              ("arena_land_mine", "My plots")]
                    if left else
                    [("arena_land_map", "All districts"),
                     ("arena_land_mine", "My plots")])
    return _finish("land", title, subtitle, fam, ident, typ, cv,
                   rows, alt, btns, note)


# ── surface 2: rich list ─────────────────────────────────────────

_MEDALS = ("1st", "2nd", "3rd")


def rich_list_card_art(entries: Sequence, *, title: str = "Rich List",
                       tenant: str = "default",
                       theme: str | None = None,
                       season: str | None = None,
                       dark: bool | None = None,
                       accessible: bool = False,
                       day: date | None = None, fx_note: str = "",
                       buttons: Sequence | None = None
                       ) -> CardArtSpec:
    """Generated rich-list card: podium, badges, wealth bars.

    Entries: dicts with name, net_worth, land_count, badges,
    movement (int rank delta; None = new).  Sorted here by net
    worth desc, competition ranking on ties, capped at 10 rows —
    the cap is stated on the card, never silent."""
    clean = []
    for e in entries or []:
        e = dict(e)
        clean.append({
            "name": scrub_name(e.get("name"), "Anonymous Tycoon"),
            "net_worth": int(e.get("net_worth") or 0),
            "land": int(e.get("land_count") or e.get("plots") or 0),
            "badges": [_scrub_text(b)[:12] for b in
                       (e.get("badges") or [])][:4],
            "movement": e.get("movement")})
    if not clean:
        raise CardArtError("rich list needs at least one entry")
    clean.sort(key=lambda e: -e["net_worth"])
    total_entries = len(clean)
    clean = clean[:10]
    rank, prev = 0, None
    for i, e in enumerate(clean):
        if e["net_worth"] != prev:
            rank, prev = i + 1, e["net_worth"]
        e["rank"] = rank
    title = _scrub_text(title) or "Rich List"
    fam, ident, typ, cv = _setup("rich_list", title, theme, tenant,
                                 season, dark, accessible, day)
    subtitle = f"Top {len(clean)} of {total_entries} tycoons" + \
        (f" · {_scrub_text(fx_note)}" if fx_note else "")
    y = cv.header(title, subtitle, "Devon Arena · Empire Ledger")
    # podium: top three medallions, 1st raised in the middle
    top = clean[:3]
    order = [top[1], top[0], top[2]] if len(top) == 3 else top
    heights = {1: 190, 2: 140, 3: 110}
    cv.panel(y, 330)
    slot_w = (_W - 2 * _MARGIN) / max(1, len(order))
    for i, e in enumerate(order):
        cx = _MARGIN + slot_w * i + slot_w / 2
        base = y + 300
        h = heights.get(e["rank"], 110)
        cv.prims.append(_rect(cx - 110, base - h, 220, h,
                              cv.pal.accent, rx=16, opacity=0.9))
        cv.text(cx, base - h / 2 + 16, _MEDALS[e["rank"] - 1]
                if e["rank"] <= 3 else str(e["rank"]), 44,
                cv.accent_ink, cv.pal.accent, "header",
                anchor="middle")
        cv.text(cx, y + 58, e["name"], 30, cv.ink, cv.pal.surface,
                "body", anchor="middle", max_w=slot_w - 24)
        cv.text(cx, y + 96, f"{_money(e['net_worth'])}", 28,
                cv.muted, cv.pal.surface, "numeric", anchor="middle")
    y += 366
    richest = max(1, clean[0]["net_worth"])
    rows = []
    cv.panel(y, 56 + 92 * len(clean))
    ry = y + 64
    for e in clean:
        move = e["movement"]
        move_txt = ("NEW" if move is None else
                    f"up {move}" if move > 0 else
                    f"down {-move}" if move < 0 else "steady")
        badge_txt = " ".join(e["badges"])
        label = f"#{e['rank']} {e['name']}" + \
            (f" [{badge_txt}]" if badge_txt else "")
        value = f"{_money(e['net_worth'])} · {e['land']} plots"
        cv.text(_MARGIN + 36, ry, label, 31, cv.ink, cv.pal.surface,
                "body", max_w=560)
        cv.text(_W - _MARGIN - 36, ry, value, 31, cv.ink,
                cv.pal.surface, "numeric", anchor="end", max_w=360)
        cv.bar(_MARGIN + 36, ry + 34, _W - 2 * _MARGIN - 260,
               e["net_worth"] / richest, cv.pal.accent, "",
               bg=cv.pal.surface)
        cv.text(_W - _MARGIN - 36, ry + 56, move_txt, 26, cv.muted,
                cv.pal.surface, "body", anchor="end")
        rows.append((label, f"{value} · {move_txt}"))
        ry += 92
    y += 56 + 92 * len(clean) + 36
    note = f"{fam.display} · {ident.season} · net worth in sparks"
    if total_entries > len(clean):
        note += f" · showing top {len(clean)} of {total_entries}"
    cv.footer(y, note)
    alt = [f"{title} rich-list card in the {fam.display} theme. "
           f"Podium: " + ", ".join(
               f"{_MEDALS[e['rank']-1]} {e['name']}" for e in top
               if e["rank"] <= 3) + "."] \
        + [f"{k}: {v}." for k, v in rows]
    btns = _buttons(buttons, [("arena_casino_slots", "Slots"),
                              ("arena_dice", "Dice"),
                              ("arena_odds_books", "Sportsbook")])
    return _finish("rich_list", title, subtitle, fam, ident, typ,
                   cv, rows, alt, btns, note)


# ── surface 3: tournament ────────────────────────────────────────

def tournament_card_art(bracket: Any, *, tenant: str = "default",
                        theme: str | None = None,
                        season: str | None = None,
                        dark: bool | None = None,
                        accessible: bool = False,
                        day: date | None = None,
                        buttons: Sequence | None = None
                        ) -> CardArtSpec:
    """Generated tournament card: bracket columns + champion.

    ``bracket`` dict: name, prize_pool, rounds = [{name, matches:
    [{a, b, winner, score}]}], champion (optional).  Undecided
    matches say "to play" — a winner is never invented."""
    b = dict(bracket or {})
    name = scrub_name(b.get("name"), "Arena Tournament")
    rounds = []
    for r in (b.get("rounds") or [])[:4]:
        matches = []
        for m in (dict(r).get("matches") or [])[:8]:
            m = dict(m)
            matches.append({
                "a": scrub_name(m.get("a"), "TBD"),
                "b": scrub_name(m.get("b"), "TBD"),
                "winner": scrub_name(m["winner"], "")
                if m.get("winner") else "",
                "score": _scrub_text(m.get("score") or "")})
        rounds.append({"name": _scrub_text(dict(r).get("name")
                                           or "Round"),
                       "matches": matches})
    if not rounds or not any(r["matches"] for r in rounds):
        raise CardArtError("tournament needs at least one match")
    champion = scrub_name(b["champion"], "") if b.get("champion") \
        else ""
    fam, ident, typ, cv = _setup("tournament", name, theme, tenant,
                                 season, dark, accessible, day)
    prize = b.get("prize_pool")
    subtitle = (f"Prize pool {_money(prize)} sparks · "
                if prize is not None else "") + \
        (f"Champion: {champion}" if champion else "In play")
    y = cv.header(name, subtitle, "Devon Arena · Tournament")
    rows = []
    col_w = (_W - 2 * _MARGIN) / len(rounds)
    max_matches = max(len(r["matches"]) for r in rounds)
    slot_h = 118
    bracket_h = 90 + max_matches * slot_h
    cv.panel(y, bracket_h)
    centres: list[list[float]] = []
    for ci, r in enumerate(rounds):
        x = _MARGIN + ci * col_w
        cv.text(x + col_w / 2, y + 54, r["name"], 28, cv.muted,
                cv.pal.surface, "accent", anchor="middle",
                max_w=col_w - 20)
        # centre each column's slots against the tallest column
        span = max_matches * slot_h
        own = len(r["matches"]) * slot_h
        top = y + 78 + (span - own) / 2
        col_centres = []
        for mi, m in enumerate(r["matches"]):
            my = top + mi * slot_h
            col_centres.append(my + 44)
            cv.prims.append(_rect(x + 14, my, col_w - 28, 88,
                                  cv.pal.background, rx=16,
                                  stroke=cv.pal.accent, sw=2))
            for j, side in enumerate(("a", "b")):
                won = m["winner"] and m["winner"] == m[side]
                cv.text(x + 32, my + 38 + j * 36,
                        ("★ " if won else "") + m[side], 27,
                        cv.ink if won or not m["winner"] else cv.muted,
                        cv.pal.background, "body",
                        max_w=col_w - 120)
            tail = m["score"] or ("won" if m["winner"] else "to play")
            cv.text(x + col_w - 30, my + 56, tail, 24, cv.muted,
                    cv.pal.background, "numeric", anchor="end",
                    max_w=110)
            rows.append((f"{r['name']}: {m['a']} vs {m['b']}",
                         f"{m['winner']} won {m['score']}".strip()
                         if m["winner"] else "to play"))
        centres.append(col_centres)
    # connector lines between rounds (elbow joins)
    for ci in range(len(rounds) - 1):
        x1 = _MARGIN + (ci + 1) * col_w - 14
        x2 = _MARGIN + (ci + 1) * col_w + 14
        for cy in centres[ci + 1]:
            cv.prims.append(_line(x1, cy, x2, cy, cv.pal.accent, 3,
                                  0.7))
        for cy in centres[ci]:
            cv.prims.append(_line(x1, cy, x1 + 14, cy,
                                  cv.pal.accent, 3, 0.45))
    y += bracket_h + 36
    if champion:
        cv.panel(y, 170)
        cx = _MARGIN + 110
        cv.prims.append(_circle(cx, y + 85, 62, cv.pal.accent))
        cv.text(cx, y + 102, "★", 56, cv.accent_ink, cv.pal.accent,
                "header", anchor="middle")
        cv.text(_MARGIN + 210, y + 78, "Champion", 28, cv.muted,
                cv.pal.surface, "accent")
        cv.text(_MARGIN + 210, y + 130, champion, 46, cv.ink,
                cv.pal.surface, "header",
                max_w=_W - _MARGIN - 260)
        rows.append(("Champion", champion))
        y += 206
    if prize is not None:
        rows.append(("Prize pool", f"{_money(prize)} sparks"))
    note = f"{fam.display} · {ident.season} · ★ = match winner"
    cv.footer(y, note)
    alt = [f"Tournament bracket card for {name} in the "
           f"{fam.display} theme."] \
        + [f"{k}: {v}." for k, v in rows]
    btns = _buttons(buttons, [("arena_tournament_join", "Join next"),
                              ("arena_tournament_bracket", "Bracket"),
                              ("arena_tournament_prizes", "Prizes")])
    return _finish("tournament", name, subtitle, fam, ident, typ,
                   cv, rows, alt, btns, note)


def card_art_for_day(kind: str, data: Any, *, tenant: str = "default",
                     day: date | None = None, **kw) -> CardArtSpec:
    """The rotating entry point: theme=None means the tenant's
    rotation for that day decides (Neon/Royal/Lagos Pop)."""
    builders = {"land": land_card_art,
                "rich_list": rich_list_card_art,
                "tournament": tournament_card_art}
    if kind not in builders:
        raise CardArtError(f"unknown card kind {kind!r}; "
                           f"have {list(CARD_KINDS)}")
    return builders[kind](data, tenant=tenant, day=day, **kw)


# ── renders: SVG serialization + Pillow raster, one scene ───────

_CACHE: dict[str, Any] = {}
_CACHE_STATS = {"hits": 0, "misses": 0}
_CACHE_MAX = 64


def cache_stats() -> dict:
    return {**_CACHE_STATS, "entries": len(_CACHE),
            "max_entries": _CACHE_MAX}


def clear_cache() -> None:
    _CACHE.clear()
    _CACHE_STATS.update(hits=0, misses=0)


def _cached(key: str, make):
    if key in _CACHE:
        _CACHE_STATS["hits"] += 1
        return _CACHE[key]
    _CACHE_STATS["misses"] += 1
    value = make()
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = value
    return value


def render_svg(spec: CardArtSpec) -> str:
    """Serialize the scene to a self-contained SVG image artefact
    (escaped, alt text as title/desc/aria-label, paired stacks)."""
    return _cached(f"svg:{spec.fingerprint}",
                   lambda: _render_svg(spec))


def _render_svg(spec: CardArtSpec) -> str:
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    typ = spec.typography
    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' "
        f"width='{spec.width}' height='{spec.height}' "
        f"viewBox='0 0 {spec.width} {spec.height}' role='img' "
        f"aria-label='{esc(spec.alt_text)}'>"
        f"<title>{esc(spec.title)}</title>"
        f"<desc>{esc(spec.alt_text)}</desc>"]
    for p in spec.primitives:
        k = p["kind"]
        if k == "gradient":
            parts.append(
                f"<defs><linearGradient id='g' x1='0' y1='0' "
                f"x2='1' y2='1'><stop offset='0' "
                f"stop-color='{p['from']}'/><stop offset='1' "
                f"stop-color='{p['to']}'/></linearGradient></defs>"
                f"<rect width='{p['w']}' height='{p['h']}' "
                f"fill='url(#g)'/>")
        elif k == "rect":
            stroke = (f" stroke='{p['stroke']}' "
                      f"stroke-width='{p['sw']}'" if p["stroke"] else "")
            parts.append(
                f"<rect x='{p['x']}' y='{p['y']}' width='{p['w']}' "
                f"height='{p['h']}' rx='{p['rx']}' "
                f"fill='{p['fill']}' fill-opacity='{p['opacity']}'"
                f"{stroke}/>")
        elif k == "circle":
            stroke = (f" stroke='{p['stroke']}' "
                      f"stroke-width='{p['sw']}'" if p["stroke"] else "")
            parts.append(
                f"<circle cx='{p['cx']}' cy='{p['cy']}' r='{p['r']}' "
                f"fill='{p['fill']}' fill-opacity='{p['opacity']}'"
                f"{stroke}/>")
        elif k == "line":
            parts.append(
                f"<line x1='{p['x1']}' y1='{p['y1']}' x2='{p['x2']}' "
                f"y2='{p['y2']}' stroke='{p['stroke']}' "
                f"stroke-width='{p['sw']}' "
                f"stroke-opacity='{p['opacity']}'/>")
        elif k == "polygon":
            pts = " ".join(f"{x},{y}" for x, y in p["points"])
            parts.append(
                f"<polygon points='{pts}' fill='{p['fill']}' "
                f"fill-opacity='{p['opacity']}'/>")
        elif k == "text" and p["text"]:
            role = p["role"]
            font = typ[role]
            anchor = {"start": "start", "middle": "middle",
                      "end": "end"}[p["anchor"]]
            spacing = (f" letter-spacing='{p['spacing']}'"
                       if p["spacing"] else "")
            style = " font-style='italic'" if _italic(font) else ""
            parts.append(
                f"<text x='{p['x']}' y='{p['y']}' "
                f"font-family=\"{esc(typ['stacks'][role])}\" "
                f"font-size='{p['size']}' "
                f"font-weight='{_weight(font)}'{style}{spacing} "
                f"text-anchor='{anchor}' fill='{p['fill']}'>"
                f"{esc(p['text'])}</text>")
    parts.append("</svg>")
    return "".join(parts)


def pillow_status() -> dict:
    try:
        import PIL
        return {"available": True, "version": PIL.__version__}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}"}


_FONT_FILES = {
    ("serif", True, False): "DejaVuSerif-Bold.ttf",
    ("serif", False, False): "DejaVuSerif.ttf",
    ("serif", True, True): "DejaVuSerif-Bold.ttf",
    ("serif", False, True): "DejaVuSerif.ttf",
    ("sans", True, False): "DejaVuSans-Bold.ttf",
    ("sans", False, False): "DejaVuSans.ttf",
    ("sans", True, True): "DejaVuSans-Bold.ttf",
    ("sans", False, True): "DejaVuSans.ttf",
    ("mono", True, False): "DejaVuSansMono-Bold.ttf",
    ("mono", False, False): "DejaVuSansMono.ttf",
    ("mono", True, True): "DejaVuSansMono-BoldOblique.ttf",
    ("mono", False, True): "DejaVuSansMono-Oblique.ttf",
}
_FONT_DIRS = ("/usr/share/fonts/truetype/dejavu/",
              "/usr/share/fonts/truetype/liberation/", "")


def _pil_font(ImageFont, font_name: str, size: int):
    family = ("mono" if font_name == "monospace" else
              "serif" if font_name.startswith(
                  ("serif", "script", "fraktur", "double")) else "sans")
    fname = _FONT_FILES[(family, _weight(font_name) >= 700,
                         _italic(font_name))]
    for d in _FONT_DIRS:
        try:
            return ImageFont.truetype(d + fname, size)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _rgb(hexv: str, alpha: float = 1.0):
    h = hexv.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16),
            int(255 * alpha))


def render_png(spec: CardArtSpec, scale: float = 1.0) -> bytes | None:
    """Rasterize the same scene via Pillow.  ``None`` when Pillow
    is unavailable — callers must label that, never fake a photo.
    Deterministic: same spec + scale = same bytes."""
    if not pillow_status()["available"]:
        return None
    return _cached(f"png:{spec.fingerprint}:{scale}",
                   lambda: _render_png(spec, scale))


def _render_png(spec: CardArtSpec, scale: float) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    s = float(scale)
    w, h = int(spec.width * s), int(spec.height * s)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    draw = ImageDraw.Draw(img, "RGBA")
    for p in spec.primitives:
        if p.get("opacity", 1.0) < 1.0 and p["kind"] != "gradient":
            # Pillow replaces alpha instead of blending on an opaque
            # base, so translucent art composites via an overlay.
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            _draw_prim(ImageDraw.Draw(overlay, "RGBA"), spec, p, s,
                       ImageFont, w, h)
            img.alpha_composite(overlay)
            draw = ImageDraw.Draw(img, "RGBA")
            continue
        _draw_prim(draw, spec, p, s, ImageFont, w, h)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _draw_prim(draw, spec, p, s, ImageFont, w, h):
    if True:
        k = p["kind"]
        if k == "gradient":
            top, bot = _rgb(p["from"]), _rgb(p["to"])
            for yy in range(h):
                t = yy / max(1, h - 1)
                draw.line([(0, yy), (w, yy)], fill=tuple(
                    int(top[i] + (bot[i] - top[i]) * t)
                    for i in range(3)) + (255,))
        elif k == "rect":
            box = [p["x"] * s, p["y"] * s, (p["x"] + p["w"]) * s,
                   (p["y"] + p["h"]) * s]
            draw.rounded_rectangle(
                box, radius=p["rx"] * s,
                fill=_rgb(p["fill"], p["opacity"]),
                outline=_rgb(p["stroke"]) if p["stroke"] else None,
                width=max(1, int(p["sw"] * s)) if p["stroke"] else 1)
        elif k == "circle":
            r = p["r"] * s
            draw.ellipse([p["cx"] * s - r, p["cy"] * s - r,
                          p["cx"] * s + r, p["cy"] * s + r],
                         fill=_rgb(p["fill"], p["opacity"]),
                         outline=_rgb(p["stroke"])
                         if p["stroke"] else None,
                         width=max(1, int(p["sw"] * s))
                         if p["stroke"] else 1)
        elif k == "line":
            draw.line([p["x1"] * s, p["y1"] * s, p["x2"] * s,
                       p["y2"] * s],
                      fill=_rgb(p["stroke"], p["opacity"]),
                      width=max(1, int(p["sw"] * s)))
        elif k == "polygon":
            draw.polygon([(x * s, y * s) for x, y in p["points"]],
                         fill=_rgb(p["fill"], p["opacity"]))
        elif k == "text" and p["text"]:
            font = _pil_font(ImageFont,
                             spec.typography[p["role"]],
                             max(8, int(p["size"] * s)))
            anchor = {"start": "ls", "middle": "ms",
                      "end": "rs"}[p["anchor"]]
            png_text = "".join(
                "◆" if ord(c) > 0xFFFF or 0x2600 <= ord(c) <= 0x27BF
                and c not in "★◆" else c for c in p["text"])
            try:
                draw.text((p["x"] * s, p["y"] * s), png_text,
                          font=font, fill=_rgb(p["fill"]),
                          anchor=anchor)
            except Exception:  # noqa: BLE001 - glyph gaps never crash
                safe = png_text.encode("ascii", "replace").decode()
                draw.text((p["x"] * s, p["y"] * s), safe, font=font,
                          fill=_rgb(p["fill"]), anchor=anchor)


# ── packets + fake legs ──────────────────────────────────────────

def build_card_packet(spec: CardArtSpec, *,
                      channels: Iterable[str] = ("whatsapp",
                                                 "telegram",
                                                 "numbered"),
                      png_scale: float = 1.0) -> dict:
    """The whole surface: spec, SVG, PNG (or honest absence),
    caption + plain twin + alt, WA/TG/numbered legs, audit."""
    svg = render_svg(spec)
    png = render_png(spec, png_scale)
    image = {"format": "png" if png else "svg",
             "width": int(spec.width * png_scale) if png
             else spec.width,
             "height": int(spec.height * png_scale) if png
             else spec.height,
             "alt_text": spec.alt_text,
             "sha256": hashlib.sha256(
                 png if png else svg.encode()).hexdigest(),
             "bytes": len(png) if png else len(svg.encode()),
             "b64": base64.b64encode(
                 png if png else svg.encode()).decode()}
    raster = ("png_ready" if png else
              "raster_unavailable: Pillow missing, SVG + text only")
    numbered = spec.plain_caption + "\n" + "\n".join(
        f"{i}. {label}" for i, (_, label) in
        enumerate(spec.buttons, 1)) + \
        "\nReply with a number, or tap a button."
    legs: dict[str, Any] = {}
    for ch in channels:
        if ch == "whatsapp":
            leg = {"channel": "whatsapp", "kind": "image",
                   "image": image, "caption": spec.caption,
                   "fallback_text": numbered}
            if len(spec.buttons) <= 3:
                leg["buttons"] = [{"id": f"arena:{bid}",
                                   "title": label[:20]}
                                  for bid, label in spec.buttons]
            else:
                leg["kind"] = "image_list"
                leg["rows"] = [{"id": f"arena:{bid}",
                                "title": label[:24]}
                               for bid, label in spec.buttons[:10]]
            legs[ch] = leg
        elif ch == "telegram":
            keyboard, row = [], []
            for bid, label in spec.buttons:
                data = f"arena:{bid}"
                if len(data.encode()) > 64:
                    continue    # omitted, never truncated
                row.append({"text": label, "callback_data": data})
                if len(row) == 2:
                    keyboard.append(row)
                    row = []
            if row:
                keyboard.append(row)
            legs[ch] = {"channel": "telegram", "kind": "photo",
                        "photo": image, "caption": spec.caption,
                        "reply_markup": {"inline_keyboard": keyboard},
                        "fallback_text": numbered}
        elif ch == "numbered":
            legs[ch] = {"channel": "numbered", "kind": "text",
                        "text": numbered}
        else:
            raise CardArtError(f"unknown channel {ch!r}")
    return {"kind": spec.kind, "spec": spec.to_dict(),
            "svg": svg, "image": image, "raster_status": raster,
            "caption": spec.caption,
            "plain_caption": spec.plain_caption,
            "alt_text": spec.alt_text,
            "typography": spec.typography,
            "fingerprint": spec.fingerprint, "legs": legs,
            "audit": audit_card_art(spec, png=png)}


class FakeCardArtTransport:
    """Records delivery legs; dedupes on (fingerprint, channel,
    recipient) so a re-render never double-sends.  ``fail`` names
    channels that raise, for failure-path tests."""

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
                  "fingerprint": fingerprint}
        self.legs.append(record)
        return record


def deliver_card_art(packet: dict, transport=None, *,
                     recipient: str = "group") -> list[dict]:
    """Send each leg through an injected transport only.  No
    transport = pending (labelled); a raising leg = failed
    (labelled); other legs still go.  Nothing faked sent."""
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


# ── audit + integrator bundle ────────────────────────────────────

def audit_card_art(spec: CardArtSpec, png: bytes | None = None
                   ) -> dict:
    """Re-measure the finished scene: every text primitive's
    contrast against its ground, alt/caption completeness, button
    caps, PNG validity.  Findings are errors, not decoration."""
    findings, pairs = [], []
    for p in spec.primitives:
        if p["kind"] != "text" or not p["text"]:
            continue
        ratio = contrast_ratio(p["fill"], p["bg"])
        floor = 3.0 if p["size"] >= 34 else 4.5
        pairs.append({"text": p["text"][:40], "ratio": ratio,
                      "floor": floor, "size": p["size"]})
        if ratio < floor:
            findings.append({"rule": "contrast", "severity": "error",
                             "detail": f"{p['text'][:30]!r} "
                                       f"{ratio} < {floor}"})
    if not spec.alt_text.strip():
        findings.append({"rule": "alt-text", "severity": "error",
                         "detail": "alt text missing"})
    for label, value in spec.rows:
        if value.split("·")[0].strip() not in spec.alt_text and \
                label not in spec.alt_text:
            findings.append({"rule": "alt-coverage",
                             "severity": "error",
                             "detail": f"row {label!r} not in alt"})
    if plain(spec.caption.split("\n")[0]).strip(" ★") and \
            spec.title.split()[0].lower() not in \
            plain(spec.caption).lower():
        findings.append({"rule": "caption-twin", "severity": "error",
                         "detail": "styled caption lost the title"})
    if len(spec.buttons) > 10:
        findings.append({"rule": "buttons", "severity": "error",
                         "detail": "more than the WA list cap"})
    png_info = None
    if png is not None:
        ok = png[:8] == b"\x89PNG\r\n\x1a\n"
        png_info = {"valid_magic": ok, "bytes": len(png),
                    "sha256": hashlib.sha256(png).hexdigest()}
        if not ok:
            findings.append({"rule": "png", "severity": "error",
                             "detail": "PNG magic bytes wrong"})
    head_read = readability(spec.title, spec.typography["header"])
    return {"ok": not findings, "kind": spec.kind,
            "theme": spec.theme, "display": spec.display,
            "wcag": "AA", "text_pairs": len(pairs),
            "min_ratio": min((p["ratio"] for p in pairs),
                             default=None),
            "pairs": pairs, "alt_chars": len(spec.alt_text),
            "header_readability": head_read,
            "typography": spec.typography, "png": png_info,
            "pillow": pillow_status(),
            "fingerprint": spec.fingerprint, "findings": findings}


def atelier_integrator_bundle() -> dict:
    """Declared surface (data only here; wave 51 wired the three
    commands through arena.card_delivery + departments/binding/
    control/parity/WA, packets into land/rich-list/tournament
    delivery)."""
    return {
        "department": "designux.card_atelier",
        "kinds": list(CARD_KINDS),
        "themes": ["neon", "royal", "lagos_pop"],
        "rotation": "theme=None -> tenant rotation for the day",
        "renders": ["svg", "png (Pillow, labelled if unavailable)",
                    "caption", "plain_caption", "alt_text"],
        "channels": ["whatsapp", "telegram", "numbered"],
        "replaces": ["land card needs_rasterize flag",
                     "rich-list rasterization_required_for_live"],
        "commands": [
            {"name": "arena_land_card", "kind": "land",
             "wired": True},
            {"name": "arena_rich_list_card", "kind": "rich_list",
             "wired": True},
            {"name": "arena_tournament_card", "kind": "tournament",
             "wired": True}],
        "delivery": "arena.card_delivery + DepartmentHub; "
                    "fake legs pending until live photo proof",
        "cache": cache_stats(),
        "pillow": pillow_status(),
    }
