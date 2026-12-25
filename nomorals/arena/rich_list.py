"""Devon Rich List: generated leaderboard card.

The surface is a *generated image
card* — not a text list wearing a crown: ranked tycoons with
PASS / ARCHITECT / GOV / PRES badges, land counts, net worth in
sparks *and* converted at a stated FX rate, rank movement against
the previous edition, and Slots / Dice / Sportsbook buttons under
the card.  This module is that department, standalone:

* **Card** — :func:`render_rich_list_svg` generates a real leaderboard
  SVG (1080 wide, height by rows) in the three rotating identities
  Stephanie picked — Neon Empire / Royal Ledger / Lagos Pop —
  using the arena theme families (palettes, motifs, patterns),
  never a fourth house look.  Podium medallions, badge pills,
  movement arrows, share-of-wealth bars, land counts, FX line.
  Deterministic: same edition + same clock = same bytes = same
  sha256, so a re-render is provably the same card.
* **Badges** — exactly four, derived, never merely
  asserted: ``PASS`` (an active non-free pass tier), ``ARCHITECT``
  (explicit flag/title, or a builder with >= 3 buildings standing),
  ``GOV`` (governor/minister/council/mayor office), ``PRES``
  (president; a president also carries GOV — the presidency is a
  government office, and the card says so).  Explicit badge lists
  from upstream are honoured and normalised into the same four.
* **FX** — net worth is integer sparks; conversion is Decimal-exact
  at a stated rate (``sparks_per_unit``, default 1 USD = 1,000
  sparks, labelled ``default`` vs ``supplied`` so an invented rate
  is never passed off as a market quote).  ``units_per_spark`` is
  accepted as the inverse spelling.  A previous rate yields the
  FX movement line.  Bad rates (zero/negative/NaN/inf) are refused
  loudly, never silently defaulted.
* **Land** — counts from every spelling the arena already emits
  (``land_count`` / ``plots`` / ``land.plots`` / district maps /
  property lists), max-merged on duplicate rows so a member fed
  twice is one tycoon, not two.
* **Movement** — rank delta and net-worth delta against the
  previous edition (or per-row ``previous_rank`` /
  ``prev_net_worth`` / markets ``movement``), competition ranking
  on ties (1, 2, 2, 4).  No previous edition = ``NEW``, never an
  invented arrow.
* **Buttons** — Slots / Dice / Sportsbook from ONE menu model
  rendered for WhatsApp (3 quick-reply buttons — exactly the WA
  cap), Telegram (inline keyboard, 64-byte callback budget) and
  numbered text.  Targets are declared dispatch specs: Slots ->
  ``arena_casino slots`` (the slots floor, not a stake demand),
  Sportsbook -> ``arena_odds books`` (the existing odds books),
  Dice -> ``arena_dice`` (the dice table leaf; declared here,
  wired in departments/control/parity/WA — see
  :func:`audit_rich_list`).
* **Packets + fake legs** — :func:`build_rich_list_packet` returns the
  whole surface (rows, SVG + fingerprint, caption, WA/TG/numbered
  legs).  :func:`deliver_rich_list_packet` sends through an injected
  transport only; no transport = ``pending`` labelled, a raising
  transport = ``failed`` labelled, an optional ledger claim makes
  redelivery exactly-once.  Nothing is ever faked sent.  The photo
  leg is the Card Atelier packet (wave 50/51): a real PNG when
  Pillow is present (``raster_status: png_ready``), an explicit
  ``raster_unavailable`` when it is not, and ``no_entries_no_card``
  on an empty board — the old ``rasterization_required_for_live``
  flag is replaced by an actual render or an honest absence.
* **Privacy** — display names only.  Phone numbers, JIDs and member
  keys are used internally for dedupe/movement matching and then
  dropped: they never reach the SVG, caption, packets or rows.
  A display name that *is* a phone/JID, or merely contains one,
  is redacted; a member with no safe name is ``Anonymous Tycoon``,
  never a digit-derived label (a phone number exposed in a
  quote is the failure this guards).

``arena_rich_list_card`` dispatch lives in departments (wave 51
card wiring); :func:`rich_list_integrator_bundle` stays the
declared surface for this department.
"""
from __future__ import annotations

import base64
import hashlib
import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Callable
from xml.sax.saxutils import escape as _xml_escape

from ..community.group_economy import canonical_member_key
from ..designux.card_atelier import (build_card_packet,
                                      rich_list_card_art)
from ..designux.identity import theme_family
from .menus import Menu, MenuAction, render_numbered, render_telegram, \
    render_whatsapp

__all__ = [
    "BADGE_CODES", "BADGE_META", "ARCHITECT_BUILDINGS",
    "DEFAULT_FX", "RICH_LIST_ACTIONS", "RichListError",
    "redact_phones", "safe_display_name", "derive_badges",
    "normalize_fx", "convert_net_worth", "format_money",
    "format_sparks", "land_count_of", "normalize_entries",
    "rank_entries", "render_rich_list_svg", "rich_list_caption",
    "rich_list_menu", "rich_list_menu_payloads", "parse_rich_list_reply",
    "handle_rich_list_button", "build_rich_list_packet",
    "deliver_rich_list_packet", "catalog_entries", "control_entries",
    "rich_list_parity_cells", "rich_list_integrator_bundle",
    "audit_rich_list",
]

#: The four badges, in card order.
BADGE_CODES: tuple[str, ...] = ("PASS", "ARCHITECT", "GOV", "PRES")
BADGE_META: dict[str, dict[str, str]] = {
    "PASS": {"label": "PASS", "icon": "🎟",
             "what": "Active non-free arena pass"},
    "ARCHITECT": {"label": "ARCHITECT", "icon": "🏗",
                  "what": "Builder: architect title or 3+ buildings"},
    "GOV": {"label": "GOV", "icon": "🏛",
            "what": "Government office (governor/minister/council)"},
    "PRES": {"label": "PRES", "icon": "👑",
             "what": "President of the world"},
}
#: Buildings standing that earn ARCHITECT without an explicit title.
ARCHITECT_BUILDINGS = 3
#: Default FX, labelled as default wherever it is used.
DEFAULT_FX: dict[str, Any] = {"currency": "USD", "symbol": "$",
                              "sparks_per_unit": 1000}
_CARD_W = 1080
_MAX_ROWS = 25
_GOV_OFFICES = {"gov", "government", "governor", "minister",
                "council", "councillor", "councilor", "senator",
                "mayor", "elder", "flame", "official"}
_PRES_OFFICES = {"pres", "president", "presidency"}
_TIERS = ((1_000_000, "Tycoon 👑"), (250_000, "Magnate 💎"),
          (50_000, "Baron 🏰"), (10_000, "Merchant 🧾"),
          (1_000, "Trader 📈"), (0, "Hustler 🌱"))


class RichListError(ValueError):
    """Malformed Rich List call (bad FX rate, bad entry shape)."""


# ── privacy: display names only, phones never rendered ───────────

# International / JID / long-digit-run phone shapes.  Applied to
# every human-text field before it can reach any surface; generated
# numbers (net worth, FX) are formatted after scrubbing and are
# never passed through here, so wealth is not mistaken for a phone.
_PHONE_RE = re.compile(
    r"(?:\+?\d[\d\s().-]{6,}\d)(?:@[a-z.]+)?"
    r"|\b\d{7,}@[a-z.]+\b"
    r"|[\w.+-]+@[\w-]+\.[\w.]+")
_JID_SUFFIXES = ("@s.whatsapp.net", "@c.us", "@lid",
                 "@g.us", "@broadcast")


def redact_phones(text: Any) -> str:
    """Scrub phone/JID/email shapes out of human text."""
    out = _PHONE_RE.sub("[redacted]", str(text or ""))
    return re.sub(r"\s{2,}", " ", out).strip(" ·,-")


def _looks_like_identity(text: str) -> bool:
    low = text.strip().lower()
    if not low:
        return True
    if low.endswith(_JID_SUFFIXES) or "@" in low:
        return True
    digits = sum(c.isdigit() for c in low)
    return digits >= 7 and digits >= len(low.replace(" ", "")) - 2


def safe_display_name(entry: dict[str, Any]) -> str:
    """The only name a card may show.  Falls back to a member
    spelling only when it is plainly a name, never digits/JID."""
    for field in ("display_name", "name", "nickname", "username"):
        raw = str(entry.get(field) or "").strip()
        if raw and not _looks_like_identity(raw):
            cleaned = redact_phones(raw).replace("[redacted]", "")
            cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ·,-")
            if cleaned:
                return cleaned[:40]
    member = str(entry.get("member") or "").strip()
    if member and not _looks_like_identity(member) \
            and ":" not in member:
        cleaned = redact_phones(member).replace("[redacted]", "")
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ·,-")
        if cleaned:
            return cleaned[:40]
    return "Anonymous Tycoon"


# ── badges ───────────────────────────────────────────────────────

def _tokens(*values: Any) -> set[str]:
    out: set[str] = set()
    for value in values:
        if isinstance(value, dict):
            out |= _tokens(*value.keys(), *value.values())
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                out |= _tokens(item)
        elif value is not None:
            for tok in re.split(r"[^a-z0-9]+", str(value).lower()):
                if tok:
                    out.add(tok)
    return out


def _pass_detail(entry: dict[str, Any], now: float) -> str | None:
    held = entry.get("pass") if isinstance(entry.get("pass"), dict) \
        else {}
    tier = str(entry.get("pass_tier") or held.get("tier")
               or "").strip().lower()
    expires = entry.get("pass_expires_at") or held.get("expires_at")
    if expires:
        try:
            if float(expires) <= now:
                return None  # expired pass earns no badge
        except (TypeError, ValueError):
            pass
    if tier and tier not in ("free", "none", "no"):
        return tier.replace("_", " ").title()
    if entry.get("has_pass") or entry.get("pass_holder"):
        return "Pass"
    return None


def derive_badges(entry: dict[str, Any], *,
                  now: float | None = None) -> list[dict[str, str]]:
    """The benchmark four for one entry, in card order, each with
    the evidence detail the card/packet can show."""
    moment = float(now if now is not None else time.time())
    explicit = _tokens(entry.get("badges"))
    offices = _tokens(entry.get("office"), entry.get("offices"),
                      entry.get("role"), entry.get("roles"))
    titles = _tokens(entry.get("titles"), entry.get("title"))
    buildings = _int(entry.get("buildings")
                     or (entry.get("land") or {}).get("buildings")
                     if isinstance(entry.get("land"), dict)
                     else entry.get("buildings"))
    found: dict[str, str] = {}
    detail = _pass_detail(entry, moment)
    if detail or "pass" in explicit:
        found["PASS"] = detail or "Pass"
    if "architect" in explicit or "architect" in titles \
            or entry.get("is_architect") or entry.get("architect") \
            or buildings >= ARCHITECT_BUILDINGS:
        found["ARCHITECT"] = (f"{buildings} buildings"
                              if buildings >= ARCHITECT_BUILDINGS
                              else "Architect")
    if offices & _PRES_OFFICES or "pres" in explicit \
            or "president" in explicit or entry.get("is_president"):
        found["PRES"] = "President"
        found.setdefault("GOV", "President")  # presidency is gov
    if offices & _GOV_OFFICES or "gov" in explicit \
            or entry.get("is_governor"):
        found.setdefault("GOV", sorted(offices & _GOV_OFFICES)[0]
                         .title() if offices & _GOV_OFFICES
                         else "Government")
    return [{"code": code, "label": BADGE_META[code]["label"],
             "icon": BADGE_META[code]["icon"],
             "detail": found[code]}
            for code in BADGE_CODES if code in found]


# ── numbers / FX ─────────────────────────────────────────────────

def _int(value: Any) -> int:
    try:
        return int(float(value)) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def _decimal(value: Any, what: str) -> Decimal:
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise RichListError(f"{what} is not a number: {value!r}")
    if not out.is_finite() or out <= 0:
        raise RichListError(f"{what} must be positive and finite, "
                          f"got {value!r}")
    return out


def normalize_fx(fx: dict[str, Any] | None = None, *,
                 previous: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
    """One FX shape out of every spelling in.  ``rate`` means
    sparks per unit (the card's stated direction); the inverse
    spelling must say so (``units_per_spark``)."""
    supplied = fx is not None
    raw = dict(fx or DEFAULT_FX)
    if "sparks_per_unit" in raw:
        rate = _decimal(raw["sparks_per_unit"], "sparks_per_unit")
    elif "rate" in raw:
        rate = _decimal(raw["rate"], "fx rate")
    elif "units_per_spark" in raw:
        rate = Decimal(1) / _decimal(raw["units_per_spark"],
                                      "units_per_spark")
    else:
        raise RichListError("fx needs sparks_per_unit, rate or "
                          "units_per_spark")
    currency = redact_phones(raw.get("currency") or "USD")[:8] or "USD"
    symbol = str(raw.get("symbol") or "$")[:3]
    out: dict[str, Any] = {
        "currency": currency, "symbol": symbol,
        "sparks_per_unit": float(rate),
        "units_per_spark": float(Decimal(1) / rate),
        "source": "supplied" if supplied else "default",
        "label": f"1 {currency} = {format_sparks(int(rate))} sparks"
        if rate == int(rate) else
        f"1 {currency} = {float(rate):,.4g} sparks",
    }
    if previous is not None:
        prev = normalize_fx(previous)
        out["previous_sparks_per_unit"] = prev["sparks_per_unit"]
        # Sparks strengthening = fewer sparks per unit.
        out["movement_pct"] = round(
            (prev["sparks_per_unit"] - out["sparks_per_unit"])
            / prev["sparks_per_unit"] * 100, 2)
    return out


def convert_net_worth(net_worth: int, fx: dict[str, Any]) -> Decimal:
    """Decimal-exact sparks -> FX units, cents, half-up."""
    rate = _decimal(fx.get("sparks_per_unit"), "sparks_per_unit")
    return (Decimal(int(net_worth)) / rate).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_sparks(amount: int) -> str:
    return f"{int(amount):,}"


def format_money(value: Decimal | float, symbol: str = "$",
                 *, compact: bool = False) -> str:
    amount = Decimal(str(value))
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    if compact:
        for floor, suffix in ((Decimal(10) ** 9, "B"),
                              (Decimal(10) ** 6, "M"),
                              (Decimal(10) ** 3, "K")):
            if amount >= floor:
                return (f"{sign}{symbol}"
                        f"{amount / floor:.2f}".rstrip("0")
                        .rstrip(".") + suffix)
    if compact and amount == int(amount):
        return f"{sign}{symbol}{int(amount):,}"
    return f"{sign}{symbol}{amount:,.2f}"


# ── entry normalisation / ranking ────────────────────────────────

def land_count_of(entry: dict[str, Any]) -> int:
    """Land/plot count from every arena spelling; district maps
    sum, property lists count, explicit counts win by max so a
    partial feed never shrinks a known estate."""
    counts: list[int] = []
    for field in ("land_count", "lands", "plots", "plot_count",
                  "properties_count"):
        if entry.get(field) is not None:
            counts.append(_int(entry[field]))
    land = entry.get("land")
    if isinstance(land, dict):
        for field in ("count", "plots", "land_count", "total"):
            if land.get(field) is not None:
                counts.append(_int(land[field]))
        districts = land.get("districts")
        if isinstance(districts, dict):
            counts.append(sum(_int(v) for v in districts.values()))
        elif isinstance(districts, list):
            counts.append(sum(
                _int(d.get("plots") or d.get("count") or 1)
                if isinstance(d, dict) else 1 for d in districts))
        plots = land.get("plots_list") or land.get("owned")
        if isinstance(plots, list):
            counts.append(len(plots))
    elif isinstance(land, (int, float)):
        counts.append(_int(land))
    for field in ("properties", "owned_plots", "my_plots"):
        if isinstance(entry.get(field), list):
            counts.append(len(entry[field]))
    return max([0, *counts])


def _net_worth_of(entry: dict[str, Any]) -> int:
    for field in ("net_worth", "networth", "wealth", "balance"):
        if entry.get(field) is not None:
            return _int(entry[field])
    parts = entry.get("parts") if isinstance(entry.get("parts"), dict) \
        else entry
    keys = ("cash", "bank", "wallet", "portfolio", "property",
            "land_value", "casino")
    total = sum(_int(parts.get(k)) for k in keys)
    return total - abs(_int(parts.get("debt")))


def _identity_key(entry: dict[str, Any]) -> str:
    member = str(entry.get("member") or entry.get("member_id")
                 or entry.get("id") or "").strip()
    if member:
        return canonical_member_key(member) or member.lower()
    return "name:" + safe_display_name(entry).lower()


def _rows_of(source: Any) -> list[dict[str, Any]]:
    """Accept a bare list, markets ``publish_lists`` output, or a
    world ``kingmakers`` payload — the shapes that already exist."""
    if source is None:
        return []
    if isinstance(source, dict):
        # "forbes" is the pre-rename payload key (hidden compat)
        for field in ("rich_list", "forbes", "rows", "entries",
                      "leaderboard"):
            if isinstance(source.get(field), list):
                return [dict(r) for r in source[field]
                        if isinstance(r, dict)]
        return [dict(source)]
    return [dict(r) for r in source if isinstance(r, dict)]


def normalize_entries(source: Any, *, fx: dict[str, Any],
                      previous: Any = None,
                      now: float | None = None) -> list[dict[str, Any]]:
    """Public rows only: no member key, no phone, ever.  Duplicate
    identities merge (richest net worth, max land, union badges)."""
    moment = float(now if now is not None else time.time())
    prev_by_key: dict[str, dict[str, Any]] = {}
    for i, row in enumerate(_rows_of(previous)):
        prev_by_key[_identity_key(row)] = {
            "rank": _int(row.get("rank")) or i + 1,
            "net_worth": _net_worth_of(row)}
    merged: dict[str, dict[str, Any]] = {}
    for raw in _rows_of(source):
        key = _identity_key(raw)
        row = {
            "_key": key,
            "display_name": safe_display_name(raw),
            "net_worth": _net_worth_of(raw),
            "land_count": land_count_of(raw),
            "buildings": _int(raw.get("buildings")
                              or (raw.get("land") or {}).get(
                                  "buildings")
                              if isinstance(raw.get("land"), dict)
                              else raw.get("buildings")),
            "land_value": _int(raw.get("land_value")
                               or (raw.get("land") or {}).get("value")
                               if isinstance(raw.get("land"), dict)
                               else raw.get("land_value")),
            "badges": derive_badges(raw, now=moment),
            "tier": redact_phones(raw.get("tier") or "") or None,
            "main_source": redact_phones(raw.get("main_source")
                                         or "") or None,
            "_prev_rank": _int(raw.get("previous_rank")
                               or raw.get("prev_rank")) or None,
            "_prev_net": (raw.get("prev_net_worth")
                          if raw.get("prev_net_worth") is not None
                          else None),
            "_movement": raw.get("movement"),
        }
        prior = merged.get(key)
        if prior is None:
            merged[key] = row
            continue
        richer = row if row["net_worth"] > prior["net_worth"] else prior
        codes = {b["code"]: b for b in prior["badges"]}
        codes.update({b["code"]: b for b in row["badges"]})
        richer["badges"] = [codes[c] for c in BADGE_CODES
                            if c in codes]
        richer["land_count"] = max(prior["land_count"],
                                   row["land_count"])
        richer["buildings"] = max(prior["buildings"],
                                  row["buildings"])
        merged[key] = richer
    rows = list(merged.values())
    total = sum(max(0, r["net_worth"]) for r in rows) or 1
    for row in rows:
        prev = prev_by_key.get(row["_key"]) or {}
        prev_rank = row.pop("_prev_rank") or prev.get("rank")
        if prev_rank is not None and prev_rank <= 0:
            prev_rank = None
        prev_net = row.pop("_prev_net")
        movement = row.pop("_movement")
        if prev_net is None and prev.get("net_worth") is not None:
            prev_net = prev["net_worth"]
        if prev_net is None and movement is not None:
            prev_net = row["net_worth"] - _int(movement)
        row["previous_rank"] = prev_rank
        row["net_worth_delta"] = (row["net_worth"] - _int(prev_net)
                                  if prev_net is not None else None)
        row["net_worth_delta_pct"] = (
            round(row["net_worth_delta"] / abs(_int(prev_net)) * 100, 2)
            if prev_net else None)
        converted = convert_net_worth(row["net_worth"], fx)
        row["fx_value"] = float(converted)
        row["fx_label"] = format_money(converted, fx["symbol"],
                                       compact=True)
        row["fx_label_full"] = format_money(converted, fx["symbol"])
        row["share_pct"] = round(max(0, row["net_worth"]) / total
                                 * 100, 2)
        row["tier"] = row["tier"] or next(
            (label for floor, label in _TIERS
             if row["net_worth"] >= floor), _TIERS[-1][1])
        row.pop("_key")
    return rows


def rank_entries(source: Any, *, fx: dict[str, Any] | None = None,
                 previous: Any = None, limit: int = 10,
                 now: float | None = None) -> list[dict[str, Any]]:
    """Ranked public rows: net worth desc, land then name break
    display order, equal net worth shares a competition rank."""
    fx_norm = fx if fx and "sparks_per_unit" in fx \
        and "label" in fx else normalize_fx(fx)
    rows = normalize_entries(source, fx=fx_norm, previous=previous,
                             now=now)
    rows.sort(key=lambda r: (-r["net_worth"], -r["land_count"],
                             r["display_name"].lower()))
    rank, last_worth = 0, None
    for i, row in enumerate(rows):
        if row["net_worth"] != last_worth:
            rank, last_worth = i + 1, row["net_worth"]
        row["rank"] = rank
        prev = row["previous_rank"]
        row["rank_delta"] = (prev - rank) if prev else None
        row["movement_label"] = (
            "NEW" if not prev else
            f"▲{row['rank_delta']}" if row["rank_delta"] > 0 else
            f"▼{-row['rank_delta']}" if row["rank_delta"] < 0 else "—")
    return rows[:max(1, min(_MAX_ROWS, int(limit or 10)))]


# ── the generated card ───────────────────────────────────────────

def _esc(text: Any) -> str:
    return _xml_escape(str(text), {'"': "&quot;"})


def _badge_pills(badges: list[dict[str, str]], x: float, y: float,
                 colours: dict[str, str], ink: str) -> str:
    parts, cursor = [], x
    for badge in badges:
        label = badge["label"]
        width = 30 + len(label) * 11
        if cursor + width > _CARD_W - 48:
            break
        parts.append(
            f'<g><rect x="{cursor:.0f}" y="{y:.0f}" width="{width}" '
            f'height="30" rx="15" fill="{colours[badge["code"]]}"/>'
            f'<text x="{cursor + width / 2:.0f}" y="{y + 20:.0f}" '
            f'text-anchor="middle" font-size="15" font-weight="700" '
            f'letter-spacing="1" fill="{ink}">{_esc(label)}</text></g>')
        cursor += width + 10
    return "".join(parts)


def render_rich_list_svg(rows: list[dict[str, Any]], *,
                      theme: str = "neon", fx: dict[str, Any],
                      edition: int | str = 1,
                      world_name: str = "Arena",
                      now: float | None = None) -> str:
    """Generate the leaderboard card.  ``rows`` are ranked public
    rows from :func:`rank_entries` (already phone-free; text is
    scrubbed again here so a hand-built row cannot leak either)."""
    fam = theme_family(theme)
    pal = fam.palette()
    dark = fam.default_dark
    secondary = fam.secondary_dark if dark else fam.secondary_light
    tertiary = fam.tertiary_dark if dark else fam.tertiary_light
    badge_colours = {"PASS": pal.accent, "ARCHITECT": tertiary,
                     "GOV": secondary, "PRES": pal.warning}
    badge_ink = pal.accent_ink
    moment = float(now if now is not None else time.time())
    stamp = datetime.fromtimestamp(moment, timezone.utc) \
        .strftime("%Y-%m-%d %H:%M UTC")
    world = redact_phones(world_name) or "Arena"
    edition = redact_phones(edition) or "1"
    row_h, header_h, footer_h = 140, 196, 96
    shown = rows[:_MAX_ROWS]
    height = header_h + max(1, len(shown)) * row_h + footer_h
    top_worth = max([1, *[r["net_worth"] for r in shown]])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_CARD_W}" '
        f'height="{height}" viewBox="0 0 {_CARD_W} {height}" '
        f'role="img" data-theme="{fam.name}" '
        f'data-edition="{_esc(edition)}">',
        f"<title>{_esc(world)} Rich List leaderboard, edition "
        f"{_esc(edition)}, {fam.display}</title>",
        f"<desc>Generated net-worth leaderboard. Display names "
        f"only; { _esc(fx['label'])}.</desc>",
        "<defs>"
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{pal.background}"/>'
        f'<stop offset="1" stop-color="{pal.surface}"/></linearGradient>'
        f'<linearGradient id="bar" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{secondary}"/>'
        f'<stop offset="1" stop-color="{pal.accent}"/></linearGradient>'
        f'<pattern id="motif" width="72" height="72" '
        f'patternUnits="userSpaceOnUse">'
        f'<text x="8" y="34" font-size="26" fill="{pal.accent}" '
        f'opacity="0.14">{_esc(fam.motif)}</text>'
        f'<circle cx="54" cy="56" r="3" fill="{secondary}" '
        f'opacity="0.25"/></pattern></defs>',
        f'<rect width="{_CARD_W}" height="{height}" fill="url(#bg)"/>',
        f'<rect width="{_CARD_W}" height="{height}" '
        f'fill="url(#motif)"/>',
        f'<rect x="24" y="24" width="{_CARD_W - 48}" '
        f'height="{height - 48}" rx="28" fill="none" '
        f'stroke="{pal.accent}" stroke-width="3"/>',
        f'<text x="56" y="86" font-family="Georgia,serif" '
        f'font-size="58" font-weight="800" fill="{pal.ink}">'
        f'💰 RICH LIST</text>',
        f'<text x="58" y="128" font-size="27" fill="{pal.muted}">'
        f'{_esc(world)} · Edition {_esc(edition)} · '
        f'{_esc(fam.display)}</text>',
        f'<text x="{_CARD_W - 56}" y="82" text-anchor="end" '
        f'font-size="25" font-weight="700" fill="{pal.accent}">'
        f'FX {_esc(fx["label"])}</text>',
        f'<text x="{_CARD_W - 56}" y="120" text-anchor="end" '
        f'font-size="21" fill="{pal.muted}">{_esc(stamp)}</text>',
        f'<line x1="56" y1="156" x2="{_CARD_W - 56}" y2="156" '
        f'stroke="{secondary}" stroke-width="3"/>',
    ]
    if not shown:
        parts.append(
            f'<text x="{_CARD_W // 2}" y="{header_h + 62}" '
            f'text-anchor="middle" font-size="30" fill="{pal.muted}">'
            f'No tycoons ranked yet — the first fortune writes '
            f'the list.</text>')
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for i, row in enumerate(shown):
        y = header_h + i * row_h
        name = redact_phones(row.get("display_name")) \
            .replace("[redacted]", "").strip() \
            or "Anonymous Tycoon"
        if _looks_like_identity(name):
            name = "Anonymous Tycoon"
        move = str(row.get("movement_label") or "NEW")
        move_colour = (pal.success if move.startswith("▲")
                       else pal.danger if move.startswith("▼")
                       else pal.muted)
        bar_w = max(8.0, 520 * max(0, row["net_worth"]) / top_worth)
        delta = row.get("net_worth_delta")
        delta_label = (f" ({delta:+,} sparks)" if delta is not None
                       else "")
        parts += [
            f'<rect x="48" y="{y + 8}" width="{_CARD_W - 96}" '
            f'height="{row_h - 16}" rx="18" fill="{pal.surface}" '
            f'opacity="0.92" stroke="{pal.muted}" '
            f'stroke-opacity="0.35"/>',
            f'<circle cx="104" cy="{y + 62}" r="34" '
            f'fill="{pal.accent if row["rank"] <= 3 else pal.surface}" '
            f'stroke="{secondary}" stroke-width="3"/>',
            f'<text x="104" y="{y + 73}" text-anchor="middle" '
            f'font-size="30" font-weight="800" '
            f'fill="{badge_ink if row["rank"] <= 3 else pal.ink}">'
            f'{row["rank"]}</text>',
            f'<text x="158" y="{y + 44}" font-size="32" '
            f'font-weight="750" fill="{pal.ink}">'
            f'{medals.get(row["rank"], "")} {_esc(name[:24])}</text>',
            _badge_pills(row.get("badges") or [], 158, y + 58,
                         badge_colours, badge_ink),
            f'<text x="238" y="{y + 116}" font-size="21" '
            f'fill="{pal.muted}">{_esc(row.get("tier") or "")} · '
            f'🏝 {row["land_count"]} land'
            f'{"s" if row["land_count"] != 1 else ""} · '
            f'{row["share_pct"]}% of wealth</text>',
            f'<text x="{_CARD_W - 64}" y="{y + 44}" '
            f'text-anchor="end" font-size="30" font-weight="800" '
            f'fill="{pal.ink}">{format_sparks(row["net_worth"])} '
            f'sparks</text>',
            f'<text x="{_CARD_W - 64}" y="{y + 80}" '
            f'text-anchor="end" font-size="22" fill="{pal.muted}">'
            f'≈ {_esc(row["fx_label_full"])}{_esc(delta_label)}</text>',
            f'<text x="158" y="{y + 116}" font-size="19" '
            f'font-weight="700" fill="{move_colour}">'
            f'{_esc(move)}</text>',
            f'<rect x="238" y="{y + 124}" width="{bar_w:.0f}" '
            f'height="8" rx="4" fill="url(#bar)"/>',
        ]
    fy = height - footer_h + 34
    fx_move = (f" · sparks {fx['movement_pct']:+.2f}% vs last edition"
               if fx.get("movement_pct") is not None else "")
    parts += [
        f'<text x="56" y="{fy}" font-size="21" fill="{pal.muted}">'
        f'{_esc(fx["label"])}{_esc(fx_move)} · rate source: '
        f'{_esc(fx["source"])}</text>',
        f'<text x="56" y="{fy + 34}" font-size="21" '
        f'fill="{pal.muted}">🎰 Slots · 🎲 Dice · 🏟 Sportsbook '
        f'— tap a button below</text>',
        f'<text x="{_CARD_W - 56}" y="{fy + 34}" text-anchor="end" '
        f'font-size="19" fill="{pal.muted}">{_esc(fam.tagline)}'
        f'</text>',
        "</svg>",
    ]
    return "".join(parts)


def rich_list_caption(rows: list[dict[str, Any]], *,
                   fx: dict[str, Any], edition: int | str = 1,
                   world_name: str = "Arena") -> str:
    world = redact_phones(world_name) or "Arena"
    edition = redact_phones(edition) or "1"
    lines = [f"💰 *{world} Rich List — Edition {edition}*",
             f"FX: {fx['label']}"]
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for row in rows:
        badges = " ".join(f"[{b['code']}]" for b in row["badges"])
        medal = medals.get(row["rank"], "#" + str(row["rank"]))
        lines.append(
            f"{medal} {row['display_name']} {badges}".rstrip()
            + f" — {format_sparks(row['net_worth'])} sparks "
              f"(≈{row['fx_label']}) · 🏝{row['land_count']} · "
              f"{row['movement_label']}")
    if not rows:
        lines.append("No tycoons ranked yet.")
    return "\n".join(lines)


# ── buttons: slots / dice / sportsbook ───────────────────────────

#: Declared dispatch specs.  Dice lands on the dice table
#: leaf; slots/sportsbook land on existing casino surfaces.
RICH_LIST_ACTIONS: tuple[dict[str, Any], ...] = (
    {"id": "rich_list_slots", "label": "🎰 Slots",
     "command": "arena_casino", "args": ["slots"],
     "hint": "Slots floor", "target_status": "existing"},
    {"id": "rich_list_dice", "label": "🎲 Dice",
     "command": "arena_dice", "args": [],
     "hint": "Dice game", "target_status": "existing"},
    {"id": "rich_list_sportsbook", "label": "🏟 Sportsbook",
     "command": "arena_odds", "args": ["books"],
     "hint": "Odds books", "target_status": "existing"},
)


def rich_list_menu(caption: str = "") -> Menu:
    return Menu(id="rich_list", title="💰 Rich List",
                body=caption,
                actions=[MenuAction(a["id"], a["label"],
                                    a["command"], "24/7", a["hint"])
                         for a in RICH_LIST_ACTIONS])


def rich_list_menu_payloads(caption: str = "") -> dict[str, Any]:
    menu = rich_list_menu(caption)
    return {"menu": menu.id, "numbered": render_numbered(menu),
            "whatsapp": render_whatsapp(menu),
            "telegram": render_telegram(menu),
            "actions": [dict(a) for a in RICH_LIST_ACTIONS]}


def parse_rich_list_reply(text: Any, *, menu_open: bool = False
                       ) -> str | None:
    """Resolve a tap/reply to a Rich List action id.  Bare numbers
    resolve only when the caller knows this menu is the live one —
    ordinary chat numbers are never eaten.  ``None`` = not ours."""
    raw = str(text or "").strip()
    if raw.startswith("ix:"):
        from ..social.chat.interactive import (
            resolve_wire_action_id)
        raw = resolve_wire_action_id(raw)
    elif raw.startswith("arena:"):
        raw = raw.split(":", 1)[1]
    ids = [a["id"] for a in RICH_LIST_ACTIONS]
    # Wave-50 naming: pre-rename button ids on delivered cards
    raw = {"forbes_slots": "rich_list_slots",
           "forbes_dice": "rich_list_dice",
           "forbes_sportsbook": "rich_list_sportsbook"}.get(raw, raw)
    if raw in ids:
        return raw
    labels = {a["label"].lower(): a["id"] for a in RICH_LIST_ACTIONS}
    labels.update({a["label"].split(" ", 1)[-1].lower(): a["id"]
                   for a in RICH_LIST_ACTIONS})
    if raw.lower() in labels:
        return labels[raw.lower()]
    if menu_open and raw.isdigit() and 1 <= int(raw) <= len(ids):
        return ids[int(raw) - 1]
    return None


def handle_rich_list_button(payload: Any, *,
                         menu_open: bool = False) -> dict[str, Any]:
    """A tap becomes a declared dispatch spec for the integrator;
    this department moves no money and rolls no dice itself."""
    action_id = parse_rich_list_reply(payload, menu_open=menu_open)
    if action_id is None:
        return {"ok": False, "reason": "not_rich_list_button"}
    action = next(a for a in RICH_LIST_ACTIONS if a["id"] == action_id)
    return {"ok": True, "action": action_id,
            "dispatch": {"command": action["command"],
                         "args": list(action["args"])},
            "target_status": action["target_status"]}


# ── packet + delivery (fake legs only) ───────────────────────────

def build_rich_list_packet(source: Any, *, tenant: str = "",
                        theme: str = "neon",
                        fx: dict[str, Any] | None = None,
                        previous_fx: dict[str, Any] | None = None,
                        previous: Any = None,
                        edition: int | str = 1,
                        world_name: str = "Arena", limit: int = 10,
                        now: float | None = None,
                        include_data_uri: bool = True
                        ) -> dict[str, Any]:
    """The complete Rich List surface as one packet: ranked public
    rows, generated SVG card + fingerprint, caption, and the
    WA / TG / numbered legs with Slots/Dice/Sportsbook buttons."""
    moment = float(now if now is not None else time.time())
    edition = redact_phones(edition) or "1"
    fam = theme_family(theme)
    fx_norm = normalize_fx(fx, previous=previous_fx)
    rows = rank_entries(source, fx=fx_norm, previous=previous,
                        limit=limit, now=moment)
    svg = render_rich_list_svg(rows, theme=fam.name, fx=fx_norm,
                            edition=edition, world_name=world_name,
                            now=moment)
    digest = hashlib.sha256(svg.encode()).hexdigest()
    height = int(re.search(r'height="(\d+)"', svg).group(1))
    caption = rich_list_caption(rows, fx=fx_norm, edition=edition,
                             world_name=world_name)
    payloads = rich_list_menu_payloads(caption)
    # Card Atelier photo leg (wave 51): podium/badges/wealth bars
    # from the same ranked public rows; movement is the rank
    # delta (None = NEW, never an invented arrow).  An empty
    # board has no card to render — labelled, not faked.
    card_art = None
    if rows:
        card_art = build_card_packet(rich_list_card_art(
            [{"name": r["display_name"],
              "net_worth": r["net_worth"],
              "land_count": r["land_count"],
              "badges": [b["code"] for b in r["badges"]],
              "movement": r["rank_delta"]} for r in rows],
            title=f"{world_name} Rich List",
            tenant=tenant or "default", theme=fam.name,
            fx_note=fx_norm["label"],
            buttons=[(a["id"], a["label"])
                     for a in RICH_LIST_ACTIONS]))
    if card_art is not None:
        image = {"kind": "image", **card_art["image"],
                 "mime": "image/png"
                         if card_art["image"]["format"] == "png"
                         else "image/svg+xml",
                 "filename": f"rich_list-{fam.name}-edition-"
                             f"{edition}."
                             f"{card_art['image']['format']}",
                 "raster_status": card_art["raster_status"],
                 "fingerprint": card_art["fingerprint"],
                 "svg_sha256": digest}
        if include_data_uri:
            image["data_uri"] = (
                f"data:{image['mime']};base64," + image["b64"])
    else:
        image = {"kind": "image", "format": "svg",
                 "mime": "image/svg+xml",
                 "filename": f"rich_list-{fam.name}-edition-"
                             f"{edition}.svg",
                 "width": _CARD_W, "height": height,
                 "sha256": digest, "bytes": len(svg.encode()),
                 "raster_status": "no_entries_no_card: empty "
                                  "board, SVG + text only"}
        if include_data_uri:
            image["data_uri"] = ("data:image/svg+xml;base64,"
                                 + base64.b64encode(
                                     svg.encode()).decode())
    packet_id = hashlib.sha256(
        f"{tenant}|{edition}|{digest}".encode()).hexdigest()[:24]
    return {
        "ok": True, "kind": "arena_rich_list_card",
        "packet_id": packet_id, "tenant": tenant,
        "edition": edition, "theme": fam.name,
        "theme_display": fam.display, "fx": fx_norm,
        "rows": rows, "svg": svg, "image": image,
        "card_art": card_art,
        "raster_status": image["raster_status"],
        "caption": caption, "plain": caption,
        "totals": {
            "ranked": len(rows),
            "net_worth_sparks": sum(r["net_worth"] for r in rows),
            "land_count": sum(r["land_count"] for r in rows),
            "badge_counts": {code: sum(
                1 for r in rows
                if code in {b["code"] for b in r["badges"]})
                for code in BADGE_CODES}},
        "actions": payloads["actions"],
        "whatsapp": {"kind": "image_buttons", "image": image,
                     "caption": caption,
                     "buttons": payloads["whatsapp"]},
        "telegram": {"kind": "photo_keyboard", "image": image,
                     "caption": caption,
                     "keyboard": payloads["telegram"]},
        "numbered": payloads["numbered"],
        "privacy": {"display_names_only": True,
                    "phone_numbers_rendered": False,
                    "member_keys_rendered": False},
        "generated_at": moment,
    }


def deliver_rich_list_packet(packet: dict[str, Any], *,
                          surface: str = "whatsapp",
                          transport: Callable | None = None,
                          ledger: Any = None,
                          now: float | None = None) -> dict[str, Any]:
    """Send one leg through an injected transport (fake in tests).
    No transport = pending, raising transport = failed, ledger
    claim = exactly-once; a send is never faked."""
    if surface not in ("whatsapp", "telegram", "numbered"):
        return {"ok": False, "reason": "unknown_surface",
                "surface": surface}
    leg = packet[surface]
    base = {"surface": surface, "packet_id": packet["packet_id"]}
    if transport is None:
        return {**base, "ok": False, "status": "pending",
                "reason": "no_transport", "leg": leg}
    if ledger is not None:
        claim = ledger.claim(
            person=packet.get("tenant") or surface,
            event_key=f"rich_list:{packet['packet_id']}:{surface}",
            notification_class="arena_rich_list", surface=surface,
            now=now)
        if not getattr(claim, "claimed", False):
            return {**base, "ok": True, "status": "duplicate",
                    "reason": getattr(claim, "reason", "duplicate")}
    try:
        message_id = transport(surface, leg)
    except Exception as exc:  # labelled, retryable, never hidden
        return {**base, "ok": False, "status": "failed",
                "reason": f"{type(exc).__name__}: {exc}",
                "retryable": True}
    return {**base, "ok": True, "status": "sent",
            "message_id": message_id}


# ── integrator surface ───────────────────────────────────────────

def catalog_entries() -> list[dict[str, Any]]:
    """Declared intents: the enriched Rich List card plus the dice
    target its button needs.  Shared registries stay untouched."""
    return [
        {"name": "arena_rich_list", "aliases": ["rich_list"],
         "args": "[neon|royal|lagos_pop]", "phase": "24/7",
         "menu": "rich_list", "mutating": False,
         "blurb": "Rich List generated leaderboard card (badges, "
                  "land, FX, movement) + Slots/Dice/Sportsbook",
         "department": "arena-rich-list", "handler": "rich_list"},
        {"name": "arena_dice", "aliases": ["dice"],
         "args": "[high|low|seven|doubles <stake>|"
                 "total <2-12> <stake>|rules|audit]",
         "phase": "24/7", "menu": "dice_home",
         "mutating": True,
         "blurb": "Dice table: two-dice picks (high/low/seven/"
                  "doubles/exact total) at disclosed-edge "
                  "prices, fair-RNG audit, stake buttons",
         "department": "arena-casino",
         "handler": "nomorals.arena.departments."
                    "DepartmentHub.dispatch",
         "target_status": "existing"},
    ]


def control_entries() -> list[dict[str, Any]]:
    return [{
        "kind": e["name"], "control_arity": (0, None),
        "help": {
            "what": e["blurb"], "usage": f"/{e['name']} {e['args']}",
            "example": f"/{e['name']}",
            "related": "/arena_rich_list · /arena_casino · /arena_odds"},
        "short": f"{e['blurb']} — /{e['name']}"}
        for e in catalog_entries()]


def rich_list_parity_cells() -> list[dict[str, Any]]:
    """Kind x surface, no live-proof claims: buttons/card are
    code-rendered (``degraded``) until a real tap/photo is probed,
    numbered text works everywhere."""
    cells = []
    for surface in ("whatsapp", "telegram", "numbered"):
        cells.append({
            "kind": "arena_rich_list", "surface": surface,
            "status": "works" if surface == "numbered" else "degraded",
            "note": ("numbered leaderboard + picks"
                     if surface == "numbered" else
                     "atelier PNG card + buttons rendered; "
                     "live tap/photo not yet probed")})
    return cells


def rich_list_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": rich_list_parity_cells(),
            "actions": [dict(a) for a in RICH_LIST_ACTIONS],
            "build_packet": "build_rich_list_packet",
            "handle_button": "handle_rich_list_button",
            "shared_registries_edited": False}


def audit_rich_list() -> dict[str, Any]:
    """Self-audit of the card surface, honestly."""
    packet = build_rich_list_packet(
        [{"display_name": "Audit Tycoon", "member": "10000000000",
          "net_worth": 1_000_000, "land_count": 3, "buildings": 3,
          "office": "president", "pass_tier": "executive"}],
        now=0, include_data_uri=False)
    blob = packet["svg"] + packet["caption"] + packet["numbered"]
    return {
        "themes": ["neon", "royal", "lagos_pop"],
        "badges": list(BADGE_CODES),
        "buttons": [a["id"] for a in RICH_LIST_ACTIONS],
        "button_targets": {a["id"]: a["target_status"]
                           for a in RICH_LIST_ACTIONS},
        "fx_default_labelled": packet["fx"]["source"] == "default",
        "phone_never_rendered": "10000000000" not in blob,
        "raster_status": packet["raster_status"],
        "card_art_wired": packet["card_art"] is not None,
        "live_proof": "owed: card photo + button taps "
                      "on WA/TG with Stephanie",
        "shared_registries_edited": False,
    }


# -- wave-50 naming: legacy aliases (hidden, not catalogued) ------
# Old import/name spellings resolve to the same objects; nothing
# here is user-facing or in any catalog (git history).
import sys as _sys

_sys.modules.setdefault(__package__ + ".wave47_forbes",
                        _sys.modules[__name__])
_LEGACY_NAMES = {"ForbesError": RichListError,
                 "FORBES_ACTIONS": RICH_LIST_ACTIONS,
                 "render_forbes_svg": render_rich_list_svg,
                 "forbes_caption": rich_list_caption,
                 "forbes_menu": rich_list_menu,
                 "forbes_menu_payloads": rich_list_menu_payloads,
                 "parse_forbes_reply": parse_rich_list_reply,
                 "handle_forbes_button": handle_rich_list_button,
                 "build_forbes_packet": build_rich_list_packet,
                 "deliver_forbes_packet": deliver_rich_list_packet,
                 "forbes_parity_cells": rich_list_parity_cells,
                 "forbes_integrator_bundle":
                     rich_list_integrator_bundle,
                 "audit_forbes": audit_rich_list}


def __getattr__(name: str):  # PEP 562 legacy name aliases
    if name in _LEGACY_NAMES:
        return _LEGACY_NAMES[name]
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")
