"""Empire land card: header imagery, personalized price, scarcity,
auto bank fallback — the screenshot surface, as a department.

Land sells on four things on one surface: an image header card, a
unicode-font headline, a personalized price (``You:`` vs list, stamp
duty escalating against a
district hold), live scarcity (``Left x/y``,
sold out), and a wallet that quietly falls back to the bank.  This
module is that whole card, built to Devon's terms — and the bank
fallback is *never* quiet here: the split is printed on the card,
named on the buy button's hint, and carried in the settlement legs,
because money moving from a second pocket without saying so is how
trust dies.

* **Generated district imagery.**  :func:`district_header_svg` is a
  deterministic SVG header per (tenant, district, tier, season,
  theme): seeded skyline (prime towers, frontier low-rise), lit
  windows, the theme family's pattern (Neon circuit-grid, Royal
  damask-diamond, Lagos Pop ankara-geometry), a season overlay
  (blossom / sun / leaves / snow / rain / harmattan / bunting /
  stars), and a foreground plot map — every plot a cell, sold
  filled, available outlined — so scarcity is visible, not just
  counted.  Same inputs, byte-identical SVG, sha256 fingerprint as
  cache key.  Palettes/fonts come from the designux identity
  department (Neon Empire / Royal Ledger / Lagos Pop, Stephanie's
  rotating three); nothing is re-invented or hardcoded to a locale.
* **Unicode typography.**  The caption headline wears the theme
  family's header font via designux typography; money, counts and
  the ``You:`` line stay plain digits (protected tokens — a styled
  price is a misread price), and a full plain-text twin rides every
  card for screen readers and search.
* **Personalized price.**  Plot prices are land.py's (read-only:
  ``districts`` / ``quote_buy`` / ``myplots`` / ``bank_balance`` —
  this module moves no money and writes no state).  Stamp duty is
  the personal part: base rate for a newcomer (first plot always
  base, however small the district), then escalating quadratically
  with the buyer's holdings share — district share, with city-wide
  share counting at half weight — toward a cap.  Bulk buys price
  each plot at the share *after that plot*, so crossing into baron
  territory costs more on the later plots only.  The card always
  shows ``List:`` (sticker: prices + base duty) against ``You:``
  with the delta named as anti-monopoly duty and the holdings that
  caused it.  No silent surcharge, ever.
* **Scarcity.**  ``Left x/y`` with a unicode bar and band
  (open / low / critical / sold out).  Sold out swaps the buy
  button for listed plots / blackmarket / other districts; asking
  for more than is left quotes what is left and says so in the
  disclosures and on the button ("Buy all 3 left") — never a
  silent quantity change.
* **Auto bank fallback.**  Wallet shortfall is covered from bank
  automatically (tenant/member can disable it, and a bank reserve
  floor is honoured), but the split is disclosed in the caption,
  the payment block, the button hint and the settlement-leg plan,
  and confirmation is required whenever a bank leg exists.  If
  fallback is off but the bank could cover, the card says so and
  offers withdraw instead of a buy that would fail.  If wallet +
  bank still fall short, the exact shortfall is printed and no buy
  button is offered.
* **Packets + buttons + fake legs.**  One card renders WhatsApp
  (image header + buttons/list), Telegram (photo + inline
  keyboard) and numbered text from the one arena menu model, with
  an action map binding short button tokens back to the quote.
  The photo leg is the Card Atelier packet (wave 50/51): a real
  PNG when Pillow is present (``raster_status: png_ready``), an
  explicit ``raster_unavailable`` SVG+text packet when it is not
  — the old ``needs_rasterize`` flag is replaced by an actual
  render or an honest absence, never a pretend photo.  The
  caption stays this card's own, so the duty/bank-split
  disclosure law rides the photo leg unchanged.
  :class:`FakeLandCardTransport` records delivery legs with
  quote-scoped dedupe for tests; real transports and the actual
  purchase (which must charge this card's duty, not land.py's flat
  rate) are the integrator's seam.

Nothing here sends, persists or charges.  Fake legs only in
tests; no network anywhere.  ``arena_land_card`` dispatch lives
in departments (wave 51 card wiring).
"""
from __future__ import annotations

import base64
import hashlib
import html
import math
import random
import re
import time
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Iterable, Sequence

from ..designux.card_atelier import (build_card_packet,
                                      land_card_art)
from ..designux.identity import (SEASONS, repair_contrast, season_for,
                                 theme_family, theme_for_day,
                                 theme_palette)
from ..designux.typography import apply_font, coverage
from .clock import local_date
from .config import format_money
from .land import LAND_DEFAULTS
from .menus import Menu, MenuAction, parse_reply, render_numbered, \
    render_telegram, render_whatsapp

__all__ = [
    "StampDutyPolicy", "DEFAULT_POLICY", "duty_pct_for_share",
    "stamp_duty_quote", "scarcity", "payment_split",
    "district_header_svg", "land_card_quote",
    "quote_from_land_office", "parse_land_card_reply",
    "settlement_legs", "FakeLandCardTransport", "deliver_land_card",
    "audit_land_card",
]

_HEADER_W, _HEADER_H = 1200, 630
_MAX_PLOT_CELLS = 60


# ── stamp duty: anti-monopoly escalation ────────────────────────

@dataclass(frozen=True)
class StampDutyPolicy:
    """Personalized stamp duty.  ``base_pct`` is the sticker rate
    (land.py's tenant rate by default); duty stays at base while
    the buyer's share is within ``free_share`` (or their first
    plot, whichever is larger), then rises quadratically to
    ``max_pct`` at 100% share.  City-wide holdings count at
    ``global_weight`` against the district share, so owning half
    the city cannot dodge the escalator by buying in a fresh
    district.  Tenant admins own these numbers; the defaults are
    a starting map, not law."""
    base_pct: float = float(LAND_DEFAULTS["stamp_duty_pct"])
    free_share: float = 0.10
    max_pct: float = 85.0
    exponent: float = 2.0
    global_weight: float = 0.5

    def __post_init__(self) -> None:
        if not 0.0 <= self.base_pct <= 90.0:
            raise ValueError("base_pct must be 0..90")
        if not 0.0 <= self.free_share < 1.0:
            raise ValueError("free_share must be 0..<1")
        if not self.base_pct <= self.max_pct <= 200.0:
            raise ValueError("max_pct must be base_pct..200")
        if self.exponent <= 0:
            raise ValueError("exponent must be positive")
        if not 0.0 <= self.global_weight <= 1.0:
            raise ValueError("global_weight must be 0..1")


DEFAULT_POLICY = StampDutyPolicy()


def duty_pct_for_share(share: float, supply: int,
                       policy: StampDutyPolicy = DEFAULT_POLICY
                       ) -> float:
    """Duty % for a buyer whose share *after* this plot is
    ``share`` of a ``supply``-plot district.  The free allowance
    is at least one plot, so a first purchase is always base rate
    even in a four-plot district."""
    supply = max(1, int(supply))
    free = max(policy.free_share, 1.0 / supply)
    share = max(0.0, float(share))
    if share <= free:
        return policy.base_pct
    frac = min(1.0, (share - free) / (1.0 - free))
    return round(policy.base_pct + (policy.max_pct
                                    - policy.base_pct)
                 * frac ** policy.exponent, 4)


def _band_for_share(share: float, free: float) -> str:
    if share <= free:
        return "newcomer"
    if share <= 0.25:
        return "resident"
    if share <= 0.40:
        return "landlord"
    if share <= 0.60:
        return "baron"
    if share <= 0.80:
        return "magnate"
    return "monopolist"


def _check_int(name: str, value: Any, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, got {value!r}")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


def stamp_duty_quote(list_prices: Sequence[int], *,
                     holdings_in_district: int, supply: int,
                     holdings_total: int | None = None,
                     total_supply: int | None = None,
                     policy: StampDutyPolicy = DEFAULT_POLICY
                     ) -> dict[str, Any]:
    """Sequential personalized duty for a bulk buy.

    Each plot is charged at the share after that plot lands, so a
    bulk buy crossing into baron territory pays the escalator on
    the later plots only — the early plots were bought as a
    resident and are priced as one.  Duty floors per plot, the
    same convention land.py uses for its flat rate."""
    supply = _check_int("supply", supply, minimum=1)
    holdings_in_district = _check_int(
        "holdings_in_district", holdings_in_district)
    prices = [_check_int("list_price", p, minimum=1)
              for p in list_prices]
    if holdings_total is None:
        holdings_total = holdings_in_district
    holdings_total = _check_int("holdings_total", holdings_total)
    if total_supply is not None:
        total_supply = _check_int("total_supply", total_supply,
                                  minimum=1)
    free = max(policy.free_share, 1.0 / supply)
    lines = []
    for i, price in enumerate(prices):
        district_share = (holdings_in_district + i + 1) / supply
        global_share = ((holdings_total + i + 1) / total_supply
                        if total_supply else 0.0)
        share = max(district_share,
                    policy.global_weight * global_share)
        pct = duty_pct_for_share(share, supply, policy)
        lines.append({
            "index": i + 1, "price": price,
            "district_share_after": round(district_share, 4),
            "global_share_after": round(global_share, 4),
            "share_for_duty": round(share, 4),
            "duty_pct": pct,
            "duty": int(price * pct // 100),
            "list_duty": int(price * policy.base_pct // 100),
            "band": _band_for_share(share, free),
        })
    subtotal = sum(prices)
    duty = sum(line["duty"] for line in lines)
    list_duty = sum(line["list_duty"] for line in lines)
    final_share = lines[-1]["share_for_duty"] if lines else max(
        holdings_in_district / supply,
        policy.global_weight * (holdings_total / total_supply
                                if total_supply else 0.0))
    return {
        "lines": lines, "count": len(prices),
        "subtotal": subtotal,
        "list_duty": list_duty, "list_total": subtotal + list_duty,
        "you_duty": duty, "you_total": subtotal + duty,
        "delta": duty - list_duty,
        "base_pct": policy.base_pct,
        "effective_pct": (round(duty * 100.0 / subtotal, 2)
                          if subtotal else policy.base_pct),
        "holdings_in_district": holdings_in_district,
        "holdings_total": holdings_total,
        "supply": supply, "total_supply": total_supply,
        "share_before": round(holdings_in_district / supply, 4),
        "share_after": round(
            (holdings_in_district + len(prices)) / supply, 4),
        "share_for_duty": round(final_share, 4),
        "band": _band_for_share(final_share, free),
        "escalated": duty > list_duty,
    }


# ── scarcity ────────────────────────────────────────────────────

def scarcity(available: int, supply: int) -> dict[str, Any]:
    """``Left x/y`` as data: band, bar and label from one place so
    caption, SVG badge and buttons can never disagree."""
    supply = _check_int("supply", supply, minimum=1)
    available = _check_int("available", available)
    if available > supply:
        raise ValueError(
            f"available {available} exceeds supply {supply}")
    frac_left = available / supply
    if available == 0:
        band = "sold_out"
    elif available <= 2 or frac_left <= 0.10:
        band = "critical"
    elif frac_left <= 0.25:
        band = "low"
    else:
        band = "open"
    filled = int(round(frac_left * 10))
    return {
        "left": available, "supply": supply,
        "sold": supply - available,
        "label": f"Left {available}/{supply}",
        "sold_out": available == 0, "band": band,
        "pct_left": round(frac_left * 100, 1),
        "bar": "▓" * filled + "░" * (10 - filled),
    }


# ── payment split: auto bank fallback, never silent ─────────────

def payment_split(total: int, wallet: int, bank: int, *,
                  allow_bank_fallback: bool = True,
                  bank_reserve: int = 0,
                  clean_balance: int | None = None
                  ) -> dict[str, Any]:
    """How ``total`` would be paid: wallet first, bank covers the
    shortfall automatically when allowed (honouring a reserve
    floor the fallback may not dip below).  The result always
    names the split, whether fallback triggered and why, and
    whether confirmation is required — a bank leg is never a
    surprise.  ``clean_balance`` (land.py's clean-money rule when
    wired) is checked against wallet-clean + bank, since banked
    money is clean by construction."""
    total = _check_int("total", total)
    wallet = _check_int("wallet", wallet)
    bank = _check_int("bank", bank)
    bank_reserve = _check_int("bank_reserve", bank_reserve)
    if clean_balance is not None:
        clean_balance = _check_int("clean_balance", clean_balance)
    wallet_leg = min(wallet, total)
    shortfall = total - wallet_leg
    bank_usable = max(0, bank - bank_reserve)
    bank_leg = min(shortfall, bank_usable) \
        if allow_bank_fallback else 0
    uncovered = total - wallet_leg - bank_leg
    if uncovered == 0 and bank_leg == 0:
        mode = "wallet_only"
    elif uncovered == 0 and wallet_leg == 0:
        mode = "bank_only"
    elif uncovered == 0:
        mode = "wallet_plus_bank"
    elif not allow_bank_fallback and shortfall <= bank_usable:
        mode = "wallet_short_bank_available"
    else:
        mode = "insufficient"
    clean_short = None
    if clean_balance is not None:
        clean_short = max(0, total - clean_balance - bank_leg)
    return {
        "total": total, "wallet": wallet, "bank": bank,
        "wallet_leg": wallet_leg, "bank_leg": bank_leg,
        "wallet_shortfall": shortfall, "uncovered": uncovered,
        "bank_reserve": bank_reserve,
        "allow_bank_fallback": bool(allow_bank_fallback),
        "fallback_triggered": bank_leg > 0,
        "mode": mode,
        "affordable": uncovered == 0
        and not (clean_short or 0) > 0,
        "clean_balance": clean_balance,
        "clean_shortfall": clean_short,
        "requires_confirmation": bank_leg > 0,
    }


# ── generated district imagery (deterministic SVG header) ───────

def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).digest()
    return random.Random(int.from_bytes(seed[:8], "big"))


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


_TIER_HEIGHT = {  # skyline height range by district tier
    "prime": (190, 330), "standard": (130, 250),
    "emerging": (85, 185), "frontier": (45, 115),
}
_THEME_FONT_STACK = {
    "neon": "ui-monospace, 'SF Mono', Menlo, Consolas, monospace",
    "royal": "Georgia, 'Times New Roman', serif",
    "lagos_pop": "system-ui, 'Segoe UI', Roboto, sans-serif",
}


def _season_overlay(season: str, rng: random.Random,
                    pal: Any, fam: Any) -> list[str]:
    """Season marks in the sky band; shape + count seeded, colour
    from the family palette so every season still wears the theme."""
    out: list[str] = []
    if season == "festival":  # bunting across the top
        for row, y0 in enumerate((26, 58)):
            pts = []
            for i in range(13):
                x = 40 + i * 93
                y = y0 + int(26 * math.sin(i / 12 * math.pi))
                pts.append((x, y))
            path = "M" + " L".join(f"{x} {y}" for x, y in pts)
            out.append(f"<path d='{path}' fill='none' "
                       f"stroke='{pal.muted}' stroke-width='2' "
                       f"opacity='0.55'/>")
            for i, (x, y) in enumerate(pts[:-1]):
                colour = (pal.accent, fam.secondary_dark
                          if fam.default_dark else fam.secondary_light,
                          fam.tertiary_dark if fam.default_dark
                          else fam.tertiary_light)[(i + row) % 3]
                mid_y = y0 + int(26 * math.sin(
                    (i + 0.5) / 12 * math.pi))
                out.append(
                    f"<path d='M{x} {y} L{x + 46} {mid_y} "
                    f"L{x + 23} {mid_y + 34} Z' fill='{colour}' "
                    f"opacity='0.85'/>")
        return out
    if season == "summer":  # sun with rays, top right
        cx, cy, r = 1055, 105, 46
        for i in range(12):
            a = i * math.pi / 6
            out.append(
                f"<line x1='{cx + int((r + 10) * math.cos(a))}' "
                f"y1='{cy + int((r + 10) * math.sin(a))}' "
                f"x2='{cx + int((r + 34) * math.cos(a))}' "
                f"y2='{cy + int((r + 34) * math.sin(a))}' "
                f"stroke='{pal.accent}' stroke-width='5' "
                f"stroke-linecap='round' opacity='0.8'/>")
        out.append(f"<circle cx='{cx}' cy='{cy}' r='{r}' "
                   f"fill='{pal.accent}' opacity='0.9'/>")
        return out
    if season == "dry":  # harmattan haze bands
        for i in range(4):
            y = 70 + i * 52
            out.append(f"<rect x='0' y='{y}' width='{_HEADER_W}' "
                       f"height='26' fill='{pal.accent}' "
                       f"opacity='{0.10 + i * 0.04:.2f}'/>")
        return out
    marks = {  # (glyph, count, size range, colour role)
        "spring": ("❀", 26, (14, 26)),
        "autumn": ("🍂", 22, (16, 28)),
        "winter": ("❄", 34, (13, 24)),
        "rainy": ("", 46, (0, 0)),
        "neutral": ("✦", 30, (11, 20)),
    }.get(season, ("✦", 30, (11, 20)))
    glyph, count, (lo, hi) = marks
    for _ in range(count):
        x, y = rng.randint(24, _HEADER_W - 24), rng.randint(18, 300)
        if season == "rainy":
            out.append(
                f"<line x1='{x}' y1='{y}' x2='{x - 7}' "
                f"y2='{y + 30}' stroke='{pal.accent}' "
                f"stroke-width='3' stroke-linecap='round' "
                f"opacity='0.45'/>")
        else:
            out.append(
                f"<text x='{x}' y='{y}' "
                f"font-size='{rng.randint(lo, hi)}' "
                f"fill='{pal.accent}' opacity='"
                f"{rng.uniform(0.35, 0.85):.2f}'>{glyph}</text>")
    return out


def _pattern_overlay(fam: Any, rng: random.Random,
                     pal: Any) -> list[str]:
    """The family pattern, low-opacity, behind the skyline."""
    out: list[str] = []
    secondary = fam.secondary_dark if fam.default_dark \
        else fam.secondary_light
    tertiary = fam.tertiary_dark if fam.default_dark \
        else fam.tertiary_light
    if fam.pattern == "circuit-grid":
        for _ in range(16):
            x, y = rng.randint(0, 1100), rng.randint(20, 400)
            length = rng.randint(60, 220)
            horiz = rng.random() < 0.6
            x2, y2 = (x + length, y) if horiz else (x, y + length // 2)
            out.append(
                f"<path d='M{x} {y} L{x2} {y2}' stroke='{pal.accent}' "
                f"stroke-width='2' opacity='0.28'/>"
                f"<circle cx='{x2}' cy='{y2}' r='5' "
                f"fill='{secondary}' opacity='0.55'/>")
    elif fam.pattern == "damask-diamond":
        for row in range(5):
            for col in range(12):
                cx = 70 + col * 100 + (50 if row % 2 else 0)
                cy = 60 + row * 82
                out.append(
                    f"<path d='M{cx} {cy - 26} L{cx + 18} {cy} "
                    f"L{cx} {cy + 26} L{cx - 18} {cy} Z' fill='none' "
                    f"stroke='{pal.accent}' stroke-width='2' "
                    f"opacity='0.22'/>"
                    f"<circle cx='{cx}' cy='{cy}' r='3' "
                    f"fill='{secondary}' opacity='0.4'/>")
    else:  # ankara-geometry
        colours = (pal.accent, secondary, tertiary)
        for i in range(30):
            x, y = rng.randint(0, 1150), rng.randint(10, 400)
            s = rng.randint(18, 44)
            out.append(
                f"<path d='M{x} {y + s} L{x + s // 2} {y} "
                f"L{x + s} {y + s} Z' fill='{colours[i % 3]}' "
                f"opacity='0.20'/>")
    return out


def district_header_svg(*, tenant: str, district_id: str,
                        district_name: str, tier: str = "emerging",
                        available: int, supply: int,
                        theme: str = "neon", season: str = "neutral",
                        dark: bool | None = None,
                        zones: Sequence[str] = ()) -> dict[str, Any]:
    """Deterministic generated header card for one district.

    The skyline/pattern/season scene is seeded by (tenant,
    district, season, theme, tier) — cousins across tenants, never
    clones — while the badge, plot map and scarcity bar render the
    live ``available``/``supply``.  Same inputs produce the same
    bytes; the sha256 is the cache key a transport can store
    against.  Text inside the SVG is plain (rasterizers mangle
    unicode display fonts); the styled headline lives in the
    caption, and the alt text carries the whole card in words."""
    fam = theme_family(theme)  # unknown theme is loud
    season = season if season in SEASONS else "neutral"
    dark = fam.default_dark if dark is None else bool(dark)
    pal = theme_palette(fam, season, dark, str(tenant or ""))
    scar = scarcity(available, supply)
    tier = tier if tier in _TIER_HEIGHT else "emerging"
    rng = _rng("land-card", tenant, district_id, season, fam.name,
               tier)
    secondary = fam.secondary_dark if dark else fam.secondary_light
    tertiary = fam.tertiary_dark if dark else fam.tertiary_light
    font = _THEME_FONT_STACK[fam.name]
    baseline = 438
    parts: list[str] = [
        f"<svg xmlns='http://www.w3.org/2000/svg' "
        f"width='{_HEADER_W}' height='{_HEADER_H}' "
        f"viewBox='0 0 {_HEADER_W} {_HEADER_H}' role='img'>",
        "<defs><linearGradient id='sky' x1='0' y1='0' x2='0' "
        f"y2='1'><stop offset='0' stop-color='{pal.background}'/>"
        f"<stop offset='1' stop-color='{pal.surface}'/>"
        "</linearGradient></defs>",
        f"<rect width='{_HEADER_W}' height='{_HEADER_H}' "
        f"fill='url(#sky)'/>",
    ]
    parts += _pattern_overlay(fam, rng, pal)
    parts += _season_overlay(season, rng, pal, fam)
    # skyline
    lo_h, hi_h = _TIER_HEIGHT[tier]
    fills = (pal.surface, secondary, pal.accent, tertiary)
    x = 36
    while x < _HEADER_W - 70:
        width = rng.randint(52, 108)
        height = rng.randint(lo_h, hi_h)
        fill = fills[rng.randrange(len(fills))]
        opacity = rng.uniform(0.55, 0.95)
        parts.append(
            f"<rect x='{x}' y='{baseline - height}' width='{width}' "
            f"height='{height}' rx='6' fill='{fill}' "
            f"opacity='{opacity:.2f}' stroke='{pal.ink}' "
            f"stroke-opacity='0.25'/>")
        cols = max(1, width // 24)
        rows = max(1, height // 34)
        for c in range(cols):
            for r in range(rows):
                if rng.random() < 0.45:
                    parts.append(
                        f"<rect x='{x + 9 + c * 24}' "
                        f"y='{baseline - height + 12 + r * 34}' "
                        f"width='11' height='15' rx='2' "
                        f"fill='{pal.accent}' "
                        f"opacity='{rng.uniform(0.5, 1.0):.2f}'/>")
        x += width + rng.randint(6, 18)
    parts.append(
        f"<rect x='0' y='{baseline}' width='{_HEADER_W}' "
        f"height='{_HEADER_H - baseline}' fill='{pal.surface}'/>"
        f"<rect x='0' y='{baseline}' width='{_HEADER_W}' "
        f"height='4' fill='{pal.accent}'/>")
    # foreground plot map: one cell per plot (aggregated past cap)
    cells = min(supply, _MAX_PLOT_CELLS)
    sold_cells = int(round(cells * scar["sold"] / supply)) \
        if supply else 0
    if scar["sold_out"]:
        sold_cells = cells
    elif available and sold_cells >= cells:
        sold_cells = cells - 1  # never paint sold-out when left > 0
    cell_w = min(34, (1080 // max(1, cells)) - 4)
    total_w = cells * (cell_w + 4) - 4
    start_x = (_HEADER_W - total_w) // 2
    for i in range(cells):
        cx = start_x + i * (cell_w + 4)
        if i < sold_cells:
            parts.append(
                f"<rect x='{cx}' y='462' width='{cell_w}' "
                f"height='44' rx='6' fill='{pal.muted}' "
                f"opacity='0.55'/>")
        else:
            parts.append(
                f"<rect x='{cx}' y='462' width='{cell_w}' "
                f"height='44' rx='6' fill='none' "
                f"stroke='{pal.success}' stroke-width='3'/>")
    if supply > _MAX_PLOT_CELLS:
        parts.append(
            f"<text x='{_HEADER_W // 2}' y='532' font-size='19' "
            f"text-anchor='middle' fill='{pal.muted}' "
            f"font-family=\"{font}\">plot map aggregated: "
            f"{cells} cells for {supply} plots</text>")
    # scarcity bar + label
    bar_x, bar_w, bar_y = 60, 1080, 556
    left_w = int(bar_w * available / supply) if supply else 0
    parts.append(
        f"<rect x='{bar_x}' y='{bar_y}' width='{bar_w}' "
        f"height='18' rx='9' fill='{pal.muted}' opacity='0.35'/>")
    if left_w:
        parts.append(
            f"<rect x='{bar_x}' y='{bar_y}' width='{left_w}' "
            f"height='18' rx='9' fill='{pal.success}'/>")
    badge = "SOLD OUT" if scar["sold_out"] else scar["label"]
    parts.append(
        f"<text x='{bar_x}' y='606' font-size='24' font-weight='700' "
        f"fill='{pal.ink}' font-family=\"{font}\">"
        f"{_esc(badge)} · {scar['pct_left']:.0f}% left · "
        f"{_esc(scar['band'].replace('_', ' '))}</text>")
    # header text + badge pill
    zone_text = " · ".join(str(z) for z in zones) or tier
    parts.append(
        f"<text x='60' y='104' font-size='58' font-weight='800' "
        f"fill='{pal.ink}' font-family=\"{font}\">"
        f"{_esc(fam.motif)} {_esc(district_name)}</text>"
        f"<text x='62' y='146' font-size='26' fill='{pal.muted}' "
        f"font-family=\"{font}\">{_esc(tier)} · {_esc(zone_text)} · "
        f"{_esc(fam.display)} · {_esc(season)}</text>")
    badge_fill = pal.danger if scar["sold_out"] else pal.accent
    badge_ink = repair_contrast("#FFFFFF", badge_fill) \
        if scar["sold_out"] else pal.accent_ink
    badge_w = 56 + 17 * len(badge)
    parts.append(
        f"<rect x='{_HEADER_W - 60 - badge_w}' y='52' "
        f"width='{badge_w}' height='56' rx='28' "
        f"fill='{badge_fill}'/>"
        f"<text x='{_HEADER_W - 60 - badge_w // 2}' y='90' "
        f"font-size='27' font-weight='800' text-anchor='middle' "
        f"fill='{badge_ink}' font-family=\"{font}\">"
        f"{_esc(badge)}</text>")
    if scar["sold_out"]:
        parts.append(
            f"<g transform='rotate(-11 600 330)'>"
            f"<rect x='330' y='282' width='540' height='96' rx='14' "
            f"fill='none' stroke='{pal.danger}' stroke-width='7'/>"
            f"<text x='600' y='348' font-size='58' "
            f"font-weight='900' text-anchor='middle' "
            f"fill='{pal.danger}' font-family=\"{font}\">"
            f"SOLD OUT</text></g>")
    alt = (f"{district_name} land card, {tier} district, "
           f"{fam.display} theme, {season} season. "
           f"{'Sold out' if scar['sold_out'] else scar['label'] + ' plots'} "
           f"of {supply} ({scar['pct_left']:.0f}% left, "
           f"{scar['band'].replace('_', ' ')}). Generated skyline "
           f"and plot map: sold plots filled, available outlined.")
    parts.append(f"<title>{_esc(district_name)} — {_esc(badge)}"
                 f"</title><desc>{_esc(alt)}</desc></svg>")
    svg = "".join(parts)
    digest = hashlib.sha256(svg.encode()).hexdigest()
    return {
        "svg": svg, "alt_text": alt, "sha256": digest,
        "width": _HEADER_W, "height": _HEADER_H,
        "theme": fam.name, "theme_display": fam.display,
        "season": season, "dark": dark,
        "filename": f"land-{_slug(district_id)}-{fam.name}-"
                    f"{season}-{digest[:10]}.svg",
        "mime": "image/svg+xml",
        "format": "svg",
        # The header alone is SVG; the card packet's photo leg
        # is the atelier render (PNG or labelled absence).
        "raster_status": "svg_header_card_packet_rasterizes",
        "data_uri": "data:image/svg+xml;base64,"
                    + base64.b64encode(svg.encode()).decode(),
    }


def _slug(text: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower())
    return slug.strip("-") or "district"


# ── the card: quote + caption + packets + buttons ───────────────

def _money_fn(cfg: dict[str, Any] | None,
              symbol: str | None):
    if cfg:
        return lambda amount: format_money(cfg, amount)
    sym = symbol or "✦"
    return lambda amount: f"{sym}{int(amount):,}"


def land_card_quote(*, tenant: str, member: str,
                    district: dict[str, Any],
                    list_prices: Sequence[int] = (),
                    requested_count: int | None = None,
                    holdings_in_district: int = 0,
                    holdings_total: int | None = None,
                    total_supply: int | None = None,
                    wallet: int = 0, bank: int = 0,
                    allow_bank_fallback: bool = True,
                    bank_reserve: int = 0,
                    clean_balance: int | None = None,
                    theme: str = "neon", season: str = "neutral",
                    dark: bool | None = None,
                    policy: StampDutyPolicy = DEFAULT_POLICY,
                    cfg: dict[str, Any] | None = None,
                    currency_symbol: str | None = None,
                    market_index: float | None = None
                    ) -> dict[str, Any]:
    """Build the whole land card from plain inputs (standalone
    quote engine; :func:`quote_from_land_office` feeds it land.py's
    live prices read-only).

    ``district`` needs ``id``, ``name``, ``supply``, ``available``
    (``tier``/``zones`` optional).  ``list_prices`` are the plot
    prices for the plots being quoted, cheapest-first as land.py
    picks them.  The returned card is JSON-shaped apart from the
    SVG string, and every number on the caption is also in the
    structured blocks — a surface never has to parse text."""
    district_id = str(district.get("id") or _slug(
        district.get("name")))
    district_name = str(district.get("name") or district_id)
    supply = _check_int("district.supply",
                        district.get("supply"), minimum=1)
    available = _check_int("district.available",
                           district.get("available"))
    scar = scarcity(available, supply)
    fam = theme_family(theme)
    season = season if season in SEASONS else "neutral"
    money = _money_fn(cfg, currency_symbol)
    prices = [_check_int("list_price", p, minimum=1)
              for p in list_prices]
    if requested_count is None:
        requested_count = len(prices)
    requested_count = _check_int("requested_count", requested_count)
    disclosures: list[str] = []
    truncated = False
    if len(prices) > available:
        prices = prices[:available]
        truncated = True
    if requested_count > available and available > 0:
        truncated = True
        disclosures.append(
            f"You asked for {requested_count} plots but only "
            f"{scar['label'].lower()} — quoted all {available} "
            f"left, nothing silently changed.")
    pricing = stamp_duty_quote(
        prices, holdings_in_district=holdings_in_district,
        supply=supply, holdings_total=holdings_total,
        total_supply=total_supply, policy=policy) if prices else None
    payment = payment_split(
        pricing["you_total"], wallet, bank,
        allow_bank_fallback=allow_bank_fallback,
        bank_reserve=bank_reserve,
        clean_balance=clean_balance) if pricing else None
    if scar["sold_out"] or not prices:
        status = "sold_out"
    elif payment["clean_shortfall"]:
        status = "clean_money_short"
    elif payment["mode"] == "wallet_short_bank_available":
        status = "wallet_short_bank_available"
    elif not payment["affordable"]:
        status = "insufficient_funds"
    elif truncated:
        status = "quoted_all_left"
    else:
        status = "ok"
    if pricing and pricing["escalated"]:
        disclosures.append(
            f"Anti-monopoly stamp duty: you hold "
            f"{holdings_in_district}/{supply} in {district_name}"
            + (f" ({pricing['holdings_total']}/{total_supply} "
               f"city-wide)" if total_supply else "")
            + f", so duty is {pricing['effective_pct']:.1f}% "
              f"instead of the {policy.base_pct:.1f}% list rate "
              f"(+{money(pricing['delta'])}).")
    if payment and payment["fallback_triggered"] \
            and payment["affordable"]:
        disclosures.append(
            f"Auto bank fallback: wallet covers "
            f"{money(payment['wallet_leg'])}, the remaining "
            f"{money(payment['bank_leg'])} comes from your bank. "
            f"Shown here, confirmed by you — never silent.")
    if payment and payment["mode"] == \
            "wallet_short_bank_available":
        disclosures.append(
            f"Wallet is short {money(payment['wallet_shortfall'])} "
            f"and auto bank fallback is off; your bank could cover "
            f"it — withdraw first or enable fallback.")
    if payment and payment["mode"] == "insufficient":
        disclosures.append(
            f"Wallet + bank still fall short "
            f"{money(payment['uncovered'])}"
            + (f" (bank reserve {money(bank_reserve)} kept back)"
               if bank_reserve else "") + ".")
    if payment and payment["clean_shortfall"]:
        disclosures.append(
            f"Land needs clean money: clean balance + bank leg "
            f"fall short {money(payment['clean_shortfall'])} — "
            f"launder or earn clean first.")
    if scar["band"] == "critical":
        disclosures.append(
            f"Critical scarcity: {scar['label'].lower()} plots "
            f"in {district_name}.")
    header = district_header_svg(
        tenant=tenant, district_id=district_id,
        district_name=district_name,
        tier=str(district.get("tier") or "emerging"),
        available=available, supply=supply, theme=fam.name,
        season=season, dark=dark,
        zones=district.get("zones") or ())
    fingerprint = hashlib.sha256("\x00".join(str(p) for p in (
        tenant, member, district_id, len(prices), requested_count,
        pricing["you_total"] if pricing else 0, available, supply,
        fam.name, season)).encode()).hexdigest()
    quote_id = f"lc-{fingerprint[:16]}"
    caption, plain = _caption(
        fam=fam, season=season, district_name=district_name,
        district=district, scar=scar, pricing=pricing,
        payment=payment, money=money, status=status,
        requested_count=requested_count,
        market_index=market_index, disclosures=disclosures)
    actions, action_map = _actions(
        quote_id=quote_id, district_id=district_id,
        district_name=district_name, status=status,
        count=len(prices), truncated=truncated, payment=payment,
        money=money)
    menu = Menu(id=f"land_card_{quote_id}", title=caption,
                actions=actions)
    # Card Atelier photo leg (wave 51): same district/scarcity/
    # price facts as the caption, rendered PNG when Pillow is
    # present.  Buttons are this card's own action ids, so a tap
    # on the photo resolves against the quote session.
    duty_note = ""
    if pricing:
        duty_note = (f"{pricing['effective_pct']:.1f}% stamp duty"
                     + (" (anti-monopoly)" if pricing["escalated"]
                        else " (list rate)"))
    card_art = build_card_packet(land_card_art(
        {"name": district_name,
         "tier": str(district.get("tier") or "emerging"),
         "plots_total": supply,
         "plots_sold": supply - available,
         "list_price": pricing["list_total"] if pricing else None,
         "your_price": pricing["you_total"] if pricing else None,
         "duty_note": duty_note,
         "owner_note": (f"you hold {holdings_in_district}/"
                        f"{supply} here")},
        tenant=tenant, theme=fam.name, season=season, dark=dark,
        buttons=[(a.id, a.label) for a in actions]))
    image_spec = dict(card_art["image"])
    image_spec.update({
        "mime": "image/png" if image_spec["format"] == "png"
                else "image/svg+xml",
        "filename": f"land-{_slug(district_id)}-{fam.name}-"
                    f"{season}-{image_spec['sha256'][:10]}."
                    f"{image_spec['format']}",
        "raster_status": card_art["raster_status"],
        "fingerprint": card_art["fingerprint"],
        "data_uri": f"data:{'image/png' if image_spec['format'] == 'png' else 'image/svg+xml'};base64,"
                    + image_spec["b64"],
    })
    numbered = caption + "\n" + "\n".join(
        [f"{i}. {a.label}" for i, a in enumerate(actions, 1)]
        + ["Reply with a number, or tap a button."])
    card: dict[str, Any] = {
        "ok": True, "status": status, "quote_id": quote_id,
        "tenant": tenant, "member": member,
        "district": {"id": district_id, "name": district_name,
                     "tier": district.get("tier") or "emerging",
                     "zones": list(district.get("zones") or ()),
                     "supply": supply, "available": available},
        "theme": fam.name, "theme_display": fam.display,
        "season": season, "market_index": market_index,
        "requested_count": requested_count,
        "quoted_count": len(prices),
        "scarcity": scar, "pricing": pricing, "payment": payment,
        "disclosures": disclosures,
        "header": header, "caption": caption, "plain_text": plain,
        "card_art": card_art,
        "raster_status": card_art["raster_status"],
        "image": image_spec,
        "buttons": [{"id": a.id, "label": a.label,
                     "command": a.command, "hint": a.hint}
                    for a in actions],
        "action_map": action_map,
        "packets": {
            "whatsapp": {
                "surface": "whatsapp", "kind": "image_buttons",
                "quote_id": quote_id, "image": image_spec,
                "caption": caption,
                "buttons": render_whatsapp(menu),
                "numbered_fallback": numbered},
            "telegram": {
                "surface": "telegram",
                "kind": "photo_inline_keyboard",
                "quote_id": quote_id, "photo": image_spec,
                "caption": caption,
                "reply_markup": render_telegram(menu)["keyboard"],
                "numbered_fallback": numbered},
            "numbered": {
                "surface": "numbered", "kind": "numbered_text",
                "quote_id": quote_id, "text": numbered,
                "alt_text": header["alt_text"]},
        },
    }
    card["settlement_legs"] = settlement_legs(card)
    return card


def _caption(*, fam: Any, season: str, district_name: str,
             district: dict[str, Any], scar: dict[str, Any],
             pricing: dict[str, Any] | None,
             payment: dict[str, Any] | None, money: Any,
             status: str, requested_count: int,
             market_index: float | None,
             disclosures: list[str]) -> tuple[str, str]:
    styled = apply_font(district_name.upper(), fam.header_font)
    if coverage(district_name, fam.header_font) < 0.8:
        styled = district_name.upper()
    tier = str(district.get("tier") or "emerging")
    head = (f"{fam.motif} {styled}\n"
            f"{district_name} · {tier} · {fam.display} · {season}")
    plain_head = (f"{district_name} · {tier} · {fam.display} · "
                  f"{season}")
    lines = [head, fam.divider]
    plain_lines = [plain_head]
    if scar["sold_out"]:
        lines.append(f"🚫 SOLD OUT — Left 0/{scar['supply']}")
        plain_lines.append(f"SOLD OUT — Left 0/{scar['supply']}")
    else:
        scarce = (f"{scar['label']} {scar['bar']} "
                  f"({scar['pct_left']:.0f}% left, "
                  f"{scar['band']})")
        lines.append(scarce)
        plain_lines.append(scarce)
    if market_index is not None:
        lines.append(f"Market index ×{market_index:.2f} today")
        plain_lines.append(lines[-1])
    if pricing:
        count = pricing["count"]
        plot_word = "plot" if count == 1 else f"{count} plots"
        lines.append(f"List: {money(pricing['list_total'])} "
                     f"({plot_word} {money(pricing['subtotal'])} "
                     f"+ {pricing['base_pct']:.1f}% stamp duty)")
        lines.append(f"You: {money(pricing['you_total'])}"
                     + (f"  (+{money(pricing['delta'])} "
                        f"anti-monopoly duty)"
                        if pricing["escalated"] else
                        "  (list rate — no surcharge)"))
        lines.append(
            f"  stamp duty {pricing['effective_pct']:.1f}% = "
            f"{money(pricing['you_duty'])} · you hold "
            f"{pricing['holdings_in_district']}/"
            f"{pricing['supply']} here ({pricing['band']})")
        plain_lines += lines[-3:]
    if payment:
        if payment["mode"] == "wallet_short_bank_available":
            pay = (f"Pay: wallet {money(payment['wallet'])} is "
                   f"short {money(payment['wallet_shortfall'])}; "
                   f"bank fallback is off (bank "
                   f"{money(payment['bank'])} could cover)")
        elif payment["uncovered"]:
            pay = (f"Pay: wallet {money(payment['wallet'])} + "
                   f"bank {money(payment['bank'])} still short "
                   f"{money(payment['uncovered'])}")
        elif payment["mode"] == "wallet_only":
            pay = (f"Pay: {money(payment['wallet_leg'])} from "
                   f"wallet (bank untouched)")
        else:  # wallet_plus_bank / bank_only, fully covered
            pay = (f"Pay: {money(payment['wallet_leg'])} wallet "
                   f"+ {money(payment['bank_leg'])} bank "
                   f"(auto bank fallback — wallet short "
                   f"{money(payment['wallet_shortfall'])})")
        lines.append(pay)
        plain_lines.append(pay)
    for note in disclosures:
        lines.append(f"• {note}")
        plain_lines.append(f"• {note}")
    return "\n".join(lines), "\n".join(plain_lines)


def _actions(*, quote_id: str, district_id: str,
             district_name: str, status: str, count: int,
             truncated: bool, payment: dict[str, Any] | None,
             money: Any) -> tuple[list[MenuAction], dict[str, Any]]:
    token = quote_id.removeprefix("lc-")[:8]
    specs: list[tuple[str, str, str, str, dict[str, Any]]] = []
    if status in ("ok", "quoted_all_left"):
        if payment and payment["fallback_triggered"]:
            label = "✅ Buy wallet+bank"
            hint = (f"{money(payment['wallet_leg'])} wallet + "
                    f"{money(payment['bank_leg'])} bank — "
                    f"confirm the split")
        elif truncated:
            label = f"✅ Buy all {count} left"
            hint = f"all {count} remaining plots in {district_name}"
        elif count > 1:
            label = f"✅ Buy {count} plots"
            hint = f"{count} plots in {district_name}"
        else:
            label = "✅ Buy plot"
            hint = f"one plot in {district_name}"
        specs.append(("buy", label, "arena_buyland", hint,
                      {"intent": "buy", "district": district_id,
                       "count": count, "quote_id": quote_id,
                       "requires_confirmation": bool(
                           payment
                           and payment["requires_confirmation"])}))
    elif status == "sold_out":
        specs.append(("listed", "🏷️ Listed plots",
                      "arena_buylisted",
                      "member listings in sold-out districts",
                      {"intent": "listings",
                       "district": district_id}))
        specs.append(("blackmarket", "🕵️ Blackmarket",
                      "arena_blackmarket",
                      "off-books deeds (heat risk)",
                      {"intent": "blackmarket",
                       "district": district_id}))
    elif status in ("wallet_short_bank_available",
                    "insufficient_funds", "clean_money_short"):
        specs.append(("withdraw", "🏦 Withdraw bank",
                      "arena_withdraw",
                      "move bank money to wallet, then buy",
                      {"intent": "withdraw",
                       "district": district_id, "count": count,
                       "quote_id": quote_id}))
    specs.append(("districts", "🗺️ Districts", "arena_districts",
                  "all districts, scarcity and prices",
                  {"intent": "districts"}))
    if status != "sold_out":
        specs.append(("myplots", "📜 My plots", "arena_myplots",
                      "your plots, valuation and rent due",
                      {"intent": "myplots"}))
    actions, action_map = [], {}
    for verb, label, command, hint, intent in specs[:3]:
        action_id = f"lc_{verb}_{token}"
        actions.append(MenuAction(action_id, label, command,
                                  "24/7", hint))
        action_map[action_id] = intent
    return actions, action_map


def parse_land_card_reply(text: Any,
                          card: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve a tap / bare number / label against this card.
    ``None`` means "not ours" — ordinary chat is never eaten.
    The returned intent is what the integrator executes (with
    tenant/member session binding, which lives in the shared
    menu machinery, not here)."""
    menu = Menu(id="land_card", title="",
                actions=[MenuAction(b["id"], b["label"],
                                    b["command"], "24/7", b["hint"])
                         for b in card.get("buttons") or []])
    action_id = parse_reply(text, menu)
    if action_id is None:
        return None
    intent = dict((card.get("action_map") or {}).get(action_id)
                  or {})
    intent.update({"action_id": action_id,
                   "quote_id": card.get("quote_id")})
    return intent


def settlement_legs(card: dict[str, Any]) -> list[dict[str, Any]]:
    """The money legs a confirmed buy must run, as a plan — this
    module executes none of them.  Bank fallback is its own leg
    (withdraw, then pay from wallet) so the ledger tells the same
    story the caption did.  Op ids derive from the quote id, so a
    retried confirmation replays instead of double-charging."""
    pricing, payment = card.get("pricing"), card.get("payment")
    if not pricing or not payment or not payment["affordable"]:
        return []
    quote_id = card["quote_id"]
    legs = []
    if payment["bank_leg"]:
        legs.append({"leg": "bank_withdraw",
                     "amount": payment["bank_leg"],
                     "op_id": f"{quote_id}:bank",
                     "disclosed": True})
    legs.append({"leg": "wallet_debit_plot_price",
                 "amount": pricing["subtotal"],
                 "op_id": f"{quote_id}:price"})
    if pricing["you_duty"]:
        legs.append({"leg": "stamp_duty_treasury",
                     "amount": pricing["you_duty"],
                     "op_id": f"{quote_id}:duty",
                     "duty_pct": pricing["effective_pct"],
                     "band": pricing["band"]})
    return legs


# ── read-only land.py integration ───────────────────────────────

def quote_from_land_office(office: Any, tenant: str, member: str,
                           district_token: Any, count: Any = 1, *,
                           theme: str | None = None,
                           season: str | None = None,
                           now: float | None = None,
                           allow_bank_fallback: bool = True,
                           bank_reserve: int = 0,
                           clean_balance: int | None = None,
                           dark: bool | None = None,
                           policy: StampDutyPolicy | None = None
                           ) -> dict[str, Any]:
    """Land card priced by a live :class:`~.land.LandOffice`,
    read-only: ``districts`` / ``quote_buy`` / ``myplots`` /
    ``bank_balance`` / ``config`` are all reads — no state file is
    written, no balance moves.  Theme defaults to the tenant's
    rotation for the tenant-local day, season to that day's
    season; the stamp-duty base rate is the tenant's land rate.

    Unknown district / bad member return the office's refusal
    shape (``{ok: False, reason, ...}``) with no card; sold out
    and quoted-all-left still return a full card, because the
    screenshot surface owes the member a picture and a next step,
    not an error string."""
    moment = float(now if now is not None else time.time())
    districts = office.districts(tenant, now=moment)
    if not districts.get("ok"):
        return {"ok": False, "reason": districts.get("reason",
                                                     "refused"),
                "card": None}
    mine = office.myplots(tenant, member, now=moment)
    if not mine.get("ok"):
        return {"ok": False, "reason": mine.get("reason",
                                                "bad_member"),
                "card": None}
    rows = districts["districts"]
    needle = _slug(district_token)
    row = next((r for r in rows
                if needle in (r["id"], _slug(r["name"]))), None) \
        or next((r for r in rows if needle and needle in r["id"]),
                None)
    quote = office.quote_buy(tenant, member, district_token, count,
                             now=moment)
    if row is None:
        return {"ok": False,
                "reason": quote.get("reason", "unknown_district"),
                "districts": [r["id"] for r in rows], "card": None}
    cfg = {}
    try:
        cfg = office.config(tenant, now=moment).get("config") or {}
    except Exception:  # noqa: BLE001 - display config is optional
        cfg = {}
    day = date.fromisoformat(local_date(
        cfg.get("timezone") or "UTC", moment))
    if theme is None:
        theme = theme_for_day(tenant, day).theme
    if season is None:
        season = season_for(day)
    if policy is None:
        policy = replace(DEFAULT_POLICY,
                         base_pct=float(
                             districts["stamp_duty_pct"]))
    holdings_here = sum(1 for p in mine["plots"]
                        if p["district_id"] == row["id"])
    economy = getattr(office, "economy", None)
    bank = int(economy.bank_balance(tenant, mine["member"])) \
        if economy is not None and hasattr(economy, "bank_balance") \
        else 0
    district = {"id": row["id"], "name": row["name"],
                "tier": row["tier"], "zones": row["zones"],
                "supply": int(row["plots"]),
                "available": int(row["available"])}
    requested = count if isinstance(count, int) else None
    if quote.get("ok"):
        prices = [int(p["price"]) for p in quote["plots"]]
        if requested is None:
            requested = len(prices)
    elif quote.get("reason") == "sold_out" \
            and int(row["available"]) > 0 \
            and isinstance(count, int) \
            and count > int(row["available"]):
        retry = office.quote_buy(tenant, member, district_token,
                                 int(row["available"]), now=moment)
        prices = [int(p["price"]) for p in retry["plots"]] \
            if retry.get("ok") else []
        requested = count
    elif quote.get("reason") == "sold_out":
        prices = []
        requested = requested if requested is not None else 1
    else:
        return {"ok": False, "reason": quote.get("reason"),
                "detail": quote.get("detail"), "card": None}
    card = land_card_quote(
        tenant=tenant, member=mine["member"], district=district,
        list_prices=prices, requested_count=requested,
        holdings_in_district=holdings_here,
        holdings_total=int(mine["count"]),
        total_supply=sum(int(r["plots"]) for r in rows),
        wallet=int(mine["wallet"]), bank=bank,
        allow_bank_fallback=allow_bank_fallback,
        bank_reserve=bank_reserve, clean_balance=clean_balance,
        theme=theme, season=season, dark=dark, policy=policy,
        cfg=cfg or None, market_index=row.get("market_index"))
    card["source"] = "land_office_read_only"
    card["list_quote"] = {k: quote.get(k) for k in (
        "subtotal", "stamp_duty", "stamp_duty_pct", "total",
        "count")} if quote.get("ok") else None
    return card


# ── fake delivery legs (tests / integrator rehearsal) ───────────

class FakeLandCardTransport:
    """Records packet deliveries instead of sending.  Dedupe is
    scoped to (surface, member, quote_id) — re-delivering the same
    quote to the same member on the same surface replays the
    receipt and records no second leg; a re-priced quote (new
    quote_id) or another surface/member is a new leg."""

    def __init__(self) -> None:
        self.legs: list[dict[str, Any]] = []
        self._seen: dict[tuple[str, str, str], dict[str, Any]] = {}

    def send(self, surface: str, packet: dict[str, Any], *,
             member: str) -> dict[str, Any]:
        key = (surface, str(member), str(packet.get("quote_id")))
        if key in self._seen:
            return {**self._seen[key], "duplicate": True}
        receipt = {"ok": True, "surface": surface,
                   "member": str(member),
                   "quote_id": packet.get("quote_id"),
                   "kind": packet.get("kind"),
                   "duplicate": False,
                   "leg_index": len(self.legs)}
        self.legs.append({**receipt, "packet": packet})
        self._seen[key] = receipt
        return receipt


def deliver_land_card(card: dict[str, Any],
                      transport: FakeLandCardTransport, *,
                      surfaces: Iterable[str] = (
                          "whatsapp", "telegram", "numbered")
                      ) -> list[dict[str, Any]]:
    """Deliver a card's packets through a (fake) transport, one
    leg per surface, in the order asked."""
    receipts = []
    for surface in surfaces:
        packet = (card.get("packets") or {}).get(surface)
        if packet is None:
            receipts.append({"ok": False, "surface": surface,
                             "reason": "unknown_surface"})
            continue
        receipts.append(transport.send(
            surface, packet, member=card.get("member") or ""))
    return receipts


def audit_land_card(card: dict[str, Any]) -> dict[str, Any]:
    """Self-audit a built card against the screenshot laws:
    You-vs-list present when buyable, bank split disclosed
    whenever a bank leg exists, scarcity label consistent across
    caption/SVG/buttons, no buy button when sold out or
    unaffordable, settlement legs sum to the You total."""
    checks: dict[str, bool] = {}
    scar, pricing, payment = (card.get("scarcity") or {},
                              card.get("pricing"),
                              card.get("payment"))
    caption = card.get("caption") or ""
    checks["scarcity_label_in_caption"] = (
        scar.get("label", "") in caption
        or "SOLD OUT" in caption)
    checks["scarcity_label_in_svg"] = (
        scar.get("label", "") in (card.get("header") or {})
        .get("svg", "") or "SOLD OUT" in
        (card.get("header") or {}).get("svg", ""))
    checks["you_vs_list"] = bool(
        not pricing or ("List:" in caption and "You:" in caption
                        and pricing["you_total"]
                        >= pricing["list_total"]))
    checks["bank_split_disclosed"] = bool(
        not payment or not payment["bank_leg"]
        or ("bank" in caption.lower()
            and any("bank" in d.lower()
                    for d in card.get("disclosures") or [])))
    intents = [v.get("intent")
               for v in (card.get("action_map") or {}).values()]
    checks["no_buy_when_unbuyable"] = bool(
        card.get("status") in ("ok", "quoted_all_left")
        or "buy" not in intents)
    legs = card.get("settlement_legs") or []
    paid = sum(leg["amount"] for leg in legs
               if leg["leg"] != "bank_withdraw")
    checks["legs_sum_to_you_total"] = bool(
        not legs or (pricing and paid == pricing["you_total"]))
    checks["plain_twin_present"] = bool(card.get("plain_text"))
    checks["packets_all_surfaces"] = set(
        (card.get("packets") or {})) == {
            "whatsapp", "telegram", "numbered"}
    # honest raster: png_ready only with a real PNG image spec,
    # otherwise the absence is labelled — never needs_rasterize
    image = card.get("image") or {}
    checks["raster_honest"] = bool(
        "needs_rasterize" not in image
        and "needs_rasterize" not in (card.get("header") or {})
        and ((card.get("raster_status") == "png_ready"
              and image.get("format") == "png")
             or str(card.get("raster_status") or "")
             .startswith("raster_unavailable")))
    return {"ok": all(checks.values()), "checks": checks,
            "quote_id": card.get("quote_id"),
            "status": card.get("status")}


# -- wave-50 naming: legacy import alias (hidden) -----------------
import sys as _sys

_sys.modules.setdefault(__package__ + ".wave47_land_card",
                        _sys.modules[__name__])
