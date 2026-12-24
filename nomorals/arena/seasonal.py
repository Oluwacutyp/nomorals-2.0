"""Living seasonal engine: the year itself, alive per tenant.

Wave 55.  The arena already generated a day (``events.py``), a
festival month (``festival.py``) and a walkable carnival
(``carnival.py``), but its calendar knew ten fixed dates, assumed
the northern hemisphere, and never asked which holidays a tenant
actually lives by.  This department is the missing year:

* **All calendars, computed, never a preset date table.**
  Gregorian fixed / nth-weekday / last-weekday rules, Western
  and Orthodox Easter computus, tabular Hijri, arithmetic
  Hebrew (molad + postponement rules), Chinese lunisolar
  anchors from the new moon, Hindu/Buddhist lunar anchors from
  moon phase, solar equinox/solstice anchors, and civic days
  for dozens of regions.  Lunar/sighting calendars are labelled
  ``approx`` with their tolerance, and a tenant override (the
  local authority's announced date) always wins — Devon
  computes, the community decides.
* **Tenant locale, timezone, hemisphere, climate, cultures.**
  A tenant declares locale/region, IANA timezone, hemisphere
  and climate (derived from region when undeclared, never
  hardcoded to one country) and the traditions it celebrates.
  Religious observances are opt-in per tenant; global and
  regional civic days are the default.  Any tenant may also
  declare its own custom observances and disable any catalog
  entry.  Dates resolve in tenant-local time: Christmas Eve
  starts when *their* clock says so.
* **Generated events, not presets.**  An observance is only an
  anchor; the event around it is composed per tenant from
  seeded slots (name novelty-checked against tenant history,
  phases anticipation -> eve -> peak -> afterglow, programme
  activities, quest, finale, greeting in the tenant language,
  clamped economy effects), bent by what the tenant actually
  joined before (learning weights printed in the packet).
  An injectable generator may write the lead; it is validated,
  clamped and novelty-gated, seeded fallback guaranteed.
* **All three themes, rotating.**  Every event wears the
  tenant's theme for the day (Neon Empire / Royal Ledger /
  Lagos Pop rotation from ``designux.identity``), bent to the
  festival identity at peak, with the 21-day rotation preview
  proving all three families take their turn.
* **Random events, hidden achievements, hidden titles,
  stages, title advancement.**  Seeded random happenings roll
  per tenant-local day (rarity tiers, novelty-checked,
  exactly-once claim, cannot be rerolled); hidden achievements
  unlock from real seasonal behaviour and are never listed
  while locked (only a count and, near the line, a silhouette
  hint); they grant hidden titles a member may equip; seasonal
  points climb a stage ladder, and stage + achievement gates
  advance a member's title chain step by step, exactly once.
* **Christmas Eve Carnival, first proof.**  The engine's first
  living proof composes the Dec 24 observance, the generated
  seasonal programme and a real ``CarnivalGrounds`` edition
  (pass bought, game played, act cheered) in tenant-local
  time — southern tenants get a long-day summer eve, tropical
  tenants a dry-season eve, nobody gets imported snow.
* **Surface parity.**  One menu model renders WhatsApp,
  Telegram, Discord (embed + components), web (card) and the
  numbered fallback; every action exists on every surface.
  Live taps are not probed here and parity cells say so.
* **Fake legs.**  This department moves no real money: reward
  legs are pure, labelled ``fake``, for the integrator to post
  through the canonical ledger.  The carnival proof's legs are
  the carnival's own unbound fake legs, conservation-audited.

Wave 57 deepens the living year without touching the wired
surface: generated multi-day festival arcs (chapters + a quest
chain per observance, completed in order, catch-up allowed,
future chapters never), cross-observance combos when holidays
coincide (motifs/effects fused, clamped, cross-tradition
bonus), tenant tradition opt-in/opt-out toggles persisted per
tenant plus personal observances (birthdays/anniversaries,
visibility-scoped, birth year hidden unless opted in), a
seasonal economy packet for the markets/guilds integrator
seams (category price multipliers + guild bonus, clamped,
fake legs), a countdown/anticipation notice schedule fired
exactly once by tick (catch-up collapses to the latest notice
per observance, never a flood), seeded random-event chains
across consecutive days, and a progression proof digest so
stage/title advancement survives snapshot/restore provably.
The seven deep verbs (``SEASONAL_DEEP_COMMAND_INTENTS``) are
wired end-to-end by the wave-57 integrator: sixteen seasonal
primaries in the catalog, the deep doors behind the menu's
``seasonal_deep`` action (WA list cap), dispatch answering
every verb.

Nothing here sends or touches the network; transitions emit
hooks for the integrator to publish.  Member keys and phone
numbers never appear in a public view.
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from ..community.group_economy import canonical_member_key
from ..designux.identity import (THEME_NAMES, rotation_schedule,
                                 season_for, theme_family,
                                 theme_for_day, themed_identity)
from .carnival import CarnivalGrounds
from .clock import local_dt, tzinfo_for
from .empire import redact_phones, safe_name
from .events import EFFECT_RANGES
from .festival import generate_world_map
from .menus import (Menu, MenuAction, render_numbered,
                    render_telegram, render_whatsapp)

__all__ = [
    "SeasonalError", "SEASONAL_COMMAND_INTENTS",
    "declared_seasonal_commands", "TRADITIONS", "SURFACES",
    "resolve_seasonal_profile", "observance_catalog",
    "observances_in_year", "observances_between",
    "next_observances", "observance_on", "seasonal_calendar",
    "easter_sunday", "orthodox_easter", "hijri_to_date",
    "hebrew_to_date", "chinese_new_year",
    "generate_seasonal_event", "christmas_eve_carnival",
    "roll_random_event", "STAGE_LADDER", "TITLE_CHAIN",
    "hidden_achievement_defs", "SeasonalGrounds",
    "render_seasonal_surfaces", "catalog_entries",
    "control_entries", "parity_cells",
    "seasonal_integrator_bundle", "audit_seasonal",
    # wave 57 deeper living year
    "SEASONAL_DEEP_COMMAND_INTENTS",
    "declared_seasonal_deep_commands", "PERSONAL_KINDS",
    "MARKET_CATEGORIES", "COUNTDOWN_OFFSETS",
    "personal_observances", "generate_festival_arc",
    "observance_combos", "combo_on",
    "seasonal_economy_packet", "seasonal_price",
    "countdown_schedule", "roll_random_chain",
]

SURFACES = ("whatsapp", "telegram", "discord", "web", "numbered")

_SEASONAL_BASE_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_seasonal", "aliases": ["seasonal", "today_fest"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Today in your living year: observance, generated "
              "event, theme, random happening"},
    {"name": "arena_seasonal_calendar",
     "aliases": ["seasonal_calendar", "holidays"],
     "args": "[year]", "phase": "any", "menu": "seasonal",
     "blurb": "Your year's holidays across every calendar "
              "your tenant celebrates"},
    {"name": "arena_seasonal_next", "aliases": ["seasonal_next"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "The next celebrations coming to your group"},
    {"name": "arena_seasonal_join", "aliases": ["seasonal_join"],
     "args": "[observance]", "phase": "any", "menu": "seasonal",
     "blurb": "Join today's generated seasonal event"},
    {"name": "arena_seasonal_random",
     "aliases": ["seasonal_random"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Claim today's random seasonal happening"},
    {"name": "arena_seasonal_stage", "aliases": ["seasonal_stage"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Your seasonal stage, points and next stage"},
    {"name": "arena_seasonal_titles",
     "aliases": ["seasonal_titles"],
     "args": "[equip <title>]", "phase": "any", "menu": "seasonal",
     "blurb": "Your titles and achievements (hidden ones stay "
              "hidden until earned)"},
    {"name": "arena_seasonal_board", "aliases": ["seasonal_board"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Seasonal board: stages, equipped titles, "
              "celebrations joined"},
    {"name": "arena_christmas_eve",
     "aliases": ["christmas_eve", "christmas_eve_carnival"],
     "args": "[year]", "phase": "any", "menu": "seasonal",
     "blurb": "The Christmas Eve Carnival in your timezone "
              "and theme"},
)


#: Wave 57 deep verbs, wired end-to-end by the integrator:
#: merged into SEASONAL_COMMAND_INTENTS below so binding /
#: departments / control / parity / WA routes / registry
#: census all derive from this one declaration.
#: SeasonalGrounds.dispatch answers every verb.
SEASONAL_DEEP_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_seasonal_arc", "aliases": ["seasonal_arc"],
     "args": "[observance] [advance]", "phase": "any",
     "menu": "seasonal",
     "blurb": "The generated multi-day festival arc: chapters, "
              "quest chain, your progress; advance completes "
              "today's chapter"},
    {"name": "arena_seasonal_combo",
     "aliases": ["seasonal_combo"],
     "args": "[join]", "phase": "any", "menu": "seasonal",
     "blurb": "When holidays coincide: the fused combo "
              "celebration live today"},
    {"name": "arena_seasonal_personal",
     "aliases": ["seasonal_personal"],
     "args": "[add <kind> <MM-DD> <label>|celebrate|remove <id>]",
     "phase": "any", "menu": "seasonal",
     "blurb": "Personal observances: birthdays and "
              "anniversaries your group keeps"},
    {"name": "arena_seasonal_economy",
     "aliases": ["seasonal_economy"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Seasonal economy: market price bends and "
              "guild bonus for today"},
    {"name": "arena_seasonal_countdown",
     "aliases": ["seasonal_countdown"],
     "args": "", "phase": "any", "menu": "seasonal",
     "blurb": "Countdown and anticipation notices coming "
              "in your living year"},
    {"name": "arena_seasonal_chain",
     "aliases": ["seasonal_chain"],
     "args": "[claim]", "phase": "any", "menu": "seasonal",
     "blurb": "Your random-event chain across consecutive "
              "days; claim today's link"},
    {"name": "arena_seasonal_traditions",
     "aliases": ["seasonal_traditions"],
     "args": "[on|off <tradition>]", "phase": "any",
     "menu": "seasonal", "admin": True,
     "blurb": "Tenant tradition opt-in/opt-out (admins): "
              "which calendars this group lives by"},
)


def declared_seasonal_deep_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in SEASONAL_DEEP_COMMAND_INTENTS]


#: The sixteen wired seasonal primaries: the wave-55/56 nine
#: plus the wave-57 deep seven, one declaration.
SEASONAL_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    _SEASONAL_BASE_COMMAND_INTENTS
    + SEASONAL_DEEP_COMMAND_INTENTS)


def declared_seasonal_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in SEASONAL_COMMAND_INTENTS]


class SeasonalError(ValueError):
    """Refused loudly, never silently defaulted."""


def _rng(*parts: Any) -> random.Random:
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:12]


# ── tenant profile: locale / timezone / hemisphere / cultures ────

TRADITIONS = (
    "global", "civic", "christian", "orthodox", "islamic",
    "jewish", "hindu", "buddhist", "sikh", "east_asian",
    "japanese", "korean", "persian", "ethiopian", "custom",
)
_SOUTHERN = frozenset(
    "AU NZ ZA AR CL PE UY PY BO BR AO MZ ZM ZW BW NA MG MU FJ "
    "PG SB VU NC PF".split())
_TROPICAL = frozenset(
    "NG GH CI CM SN ML BF NE TD KE TZ UG RW BI SS SO ET ER DJ "
    "ID MY SG PH TH VN MM KH LA BN LK BD IN PK NP MV BR CO EC "
    "PE VE GY SR PA CR NI HN GT SV CU DO HT JM TT BS BZ FJ PG "
    "SB VU AO MZ MG MU SC KM ST CV GM GW SL LR TG BJ GA CG CD "
    "CF GQ".split())
_LOCALE_RE = re.compile(r"^([a-z]{2,3})(?:[-_]([A-Za-z]{2}))?")


def resolve_seasonal_profile(
        cfg: dict[str, Any] | None) -> dict[str, Any]:
    """The tenant's seasonal identity, derived never assumed.

    Locale/region/timezone/hemisphere/climate/traditions come
    from tenant config (``cfg["seasonal"]`` over top-level
    arena keys); hemisphere and climate fall back to region
    geography, timezone falls back to UTC *and says so*.
    Traditions default to global + regional civic; religious
    and cultural calendars are the tenant's to opt into.
    """
    cfg = cfg or {}
    raw = cfg.get("seasonal") or {}
    if not isinstance(raw, dict):
        raw = {}

    def pick(key: str, default: Any = None) -> Any:
        if key in raw:
            return raw[key]
        return cfg.get(key, default)

    locale = str(pick("locale", "en") or "en").replace("_", "-")
    m = _LOCALE_RE.match(locale)
    language = m.group(1).lower() if m else "en"
    region = str(pick("region", "") or pick("country", "")
                 or (m.group(2).upper() if m and m.group(2)
                     else "")).upper()
    tz_name = str(pick("timezone", "UTC") or "UTC")
    _tz, tz_fallback = tzinfo_for(tz_name)
    hemisphere = str(pick("hemisphere", "") or "").lower()
    if hemisphere not in ("north", "south"):
        hemisphere = "south" if region in _SOUTHERN else "north"
    climate = str(pick("climate", "") or "").lower()
    if climate not in ("temperate", "tropical", "arid",
                       "continental"):
        climate = "tropical" if region in _TROPICAL else "temperate"
    traditions_raw = pick("traditions", None)
    if traditions_raw is None:
        traditions_raw = pick("cultures", None)
    if traditions_raw is None:
        traditions = ["global", "civic"]
    else:
        traditions = []
        for item in traditions_raw or ():
            name = str(item).strip().lower().replace("-", "_")
            if name in TRADITIONS and name not in traditions:
                traditions.append(name)
        if "global" not in traditions:
            traditions.insert(0, "global")
    # Wave 57: explicit opt-in/opt-out over the declared list.
    # Opt-out is sovereign — even "global" can be switched off
    # by a tenant that wants only its own calendars.  A
    # persisted SeasonalGrounds toggle (set_tradition) wins
    # over cfg at view time; cfg wins over defaults here.
    def _tradition_names(value: Any) -> list[str]:
        out: list[str] = []
        for item in value or ():
            name = str(item).strip().lower().replace("-", "_")
            if name in TRADITIONS and name not in out:
                out.append(name)
        return out

    for name in _tradition_names(pick("traditions_on", None)):
        if name not in traditions:
            traditions.append(name)
    traditions_off = _tradition_names(
        pick("traditions_off", None)
        or pick("traditions_opt_out", None)
        or pick("opt_out_traditions", None))
    traditions = [t for t in traditions
                  if t not in traditions_off]
    overrides = raw.get("overrides") or {}
    custom = raw.get("custom") or []
    personal = raw.get("personal") or []
    return {
        "locale": locale, "language": language, "region": region,
        "timezone": "UTC" if tz_fallback else tz_name,
        "timezone_fallback": tz_fallback,
        "hemisphere": hemisphere, "climate": climate,
        "traditions": traditions,
        "traditions_off": traditions_off,
        "overrides": dict(overrides) if isinstance(
            overrides, dict) else {},
        "custom": list(custom) if isinstance(custom, list) else [],
        "personal": list(personal) if isinstance(
            personal, list) else [],
        "theme_pinned": pick("theme_pinned", None),
    }


def _human_date(day: Any) -> str:
    """Reply-safe date: ISO dates trip phone redaction
    (``2026-12-24`` reads as a number run), so human text
    always spells the month; packets keep ISO."""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    return day.strftime("%d %b %Y")


def _local_day(profile: dict[str, Any], ts: float) -> date:
    return local_dt(profile["timezone"], ts).date()


def _local_ts(profile: dict[str, Any], day: date,
              hour: int = 18, minute: int = 0) -> float:
    tz, _ = tzinfo_for(profile["timezone"])
    return datetime(day.year, day.month, day.day, hour, minute,
                    tzinfo=tz).timestamp()


# ── calendar mathematics (computed, not preset) ──────────────────

def easter_sunday(year: int) -> date:
    """Western Easter by the Gregorian computus."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f, g = (b + 8) // 25, (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def orthodox_easter(year: int) -> date:
    """Orthodox Easter: Julian computus, carried to Gregorian
    by the century offset (13 days through 2099)."""
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = ((d + e + 114) % 31) + 1
    offset = year // 100 - year // 400 - 2
    return date(year, month, day) + timedelta(days=offset)


def _jdn_to_date(jdn: int) -> date:
    # Fliegel–Van Flandern Gregorian conversion.
    l = jdn + 68569
    n = (4 * l) // 146097
    l = l - (146097 * n + 3) // 4
    i = (4000 * (l + 1)) // 1461001
    l = l - (1461 * i) // 4 + 31
    j = (80 * l) // 2447
    day = l - (2447 * j) // 80
    l = j // 11
    month = j + 2 - 12 * l
    year = 100 * (n - 49) + i + l
    return date(year, month, day)


def hijri_to_date(year: int, month: int, day: int) -> date:
    """Tabular (arithmetic) Hijri -> Gregorian.  Moon-sighting
    announcements may differ by a day; callers label approx
    and tenant overrides win."""
    jdn = (day + 29 * (month - 1) + month // 2
           + 354 * (year - 1) + (3 + 11 * year) // 30 + 1948439)
    return _jdn_to_date(jdn)


def _hebrew_elapsed(year: int) -> int:
    months = (235 * year - 234) // 19
    parts = 12084 + 13753 * months
    day = 29 * months + parts // 25920
    if (3 * (day + 1)) % 7 < 3:
        day += 1
    return day


def _hebrew_rh_elapsed(year: int) -> int:
    """Rosh Hashanah day count with the postponement rules
    (a 356-day year pushes +2, a 382-day prior year +1)."""
    if _hebrew_elapsed(year + 1) - _hebrew_elapsed(year) == 356:
        return _hebrew_elapsed(year) + 2
    if _hebrew_elapsed(year) - _hebrew_elapsed(year - 1) == 382:
        return _hebrew_elapsed(year) + 1
    return _hebrew_elapsed(year)


_HEBREW_ANCHOR_YEAR = 5787
_HEBREW_ANCHOR_DATE = date(2026, 9, 12)  # 1 Tishrei 5787


def _hebrew_leap(year: int) -> bool:
    return (7 * year + 1) % 19 < 7


def _hebrew_month_lengths(year: int) -> list[tuple[str, int]]:
    span = (_hebrew_rh_elapsed(year + 1)
            - _hebrew_rh_elapsed(year))
    kind = span % 10  # 3 deficient, 4 regular, 5 complete
    heshvan = 30 if kind == 5 else 29
    kislev = 29 if kind == 3 else 30
    months = [("tishrei", 30), ("heshvan", heshvan),
              ("kislev", kislev), ("tevet", 29), ("shevat", 30)]
    if _hebrew_leap(year):
        months += [("adar_i", 30), ("adar_ii", 29)]
    else:
        months += [("adar", 29)]
    months += [("nisan", 30), ("iyar", 29), ("sivan", 30),
               ("tammuz", 29), ("av", 30), ("elul", 29)]
    return months


def hebrew_to_date(year: int, month: str, day: int) -> date:
    """Arithmetic Hebrew date -> Gregorian (exact calendar;
    diaspora second-day observance is a span, not a shift)."""
    offset = day - 1
    for name, length in _hebrew_month_lengths(year):
        if name == month or (month == "adar"
                             and name == "adar_ii"):
            break
        offset += length
    else:
        raise SeasonalError(f"unknown Hebrew month {month!r}")
    rh = _HEBREW_ANCHOR_DATE + timedelta(
        days=_hebrew_rh_elapsed(year)
        - _hebrew_rh_elapsed(_HEBREW_ANCHOR_YEAR))
    return rh + timedelta(days=offset)


_SYNODIC = 29.530588853
_NEW_MOON_EPOCH = datetime(2000, 1, 6, 18, 14,
                           tzinfo=timezone.utc)


def _moon_dates(year: int, phase: float,
                utc_offset_hours: float = 0.0) -> list[date]:
    """New (0) / full (0.5) moon dates in a year, mean-motion
    astronomy, read on the given meridian's clock."""
    out: list[date] = []
    start = (datetime(year, 1, 1, tzinfo=timezone.utc)
             - _NEW_MOON_EPOCH).days
    end = (datetime(year, 12, 31, tzinfo=timezone.utc)
           - _NEW_MOON_EPOCH).days
    for i in range(math.floor(start / _SYNODIC) - 1,
                   math.floor(end / _SYNODIC) + 2):
        moment = (_NEW_MOON_EPOCH
                  + timedelta(days=(i + phase) * _SYNODIC)
                  + timedelta(hours=utc_offset_hours))
        if moment.year == year and moment.date() not in out:
            out.append(moment.date())
    return sorted(out)


def chinese_new_year(year: int) -> date:
    """Lunar new year: the new moon between Jan 21 and Feb 20,
    read on China's clock (UTC+8).  Mean-motion approx."""
    for day in _moon_dates(year, 0.0, 8.0):
        if date(year, 1, 21) <= day <= date(year, 2, 20):
            return day
    raise SeasonalError(f"no lunar new year found for {year}")


def _nth_weekday(year: int, month: int, n: int,
                 weekday: int) -> date:
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7 + 7 * (n - 1)
    return first + timedelta(days=delta)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(
        days=(last.weekday() - weekday) % 7)


# ── observance catalog: anchors only, events are generated ──────
# (id, name, tradition, calendar, rule, regions, span, lead, motifs)
# regions "*" = worldwide; otherwise ISO region codes.  A tenant
# sees an entry when its tradition is opted in (global/civic by
# default) and, for civic entries, its region matches.

def _o(id, name, tradition, calendar, rule, regions="*",
       span=1, lead=3, motifs=()):
    return {"id": id, "name": name, "tradition": tradition,
            "calendar": calendar, "rule": rule,
            "regions": regions, "span_days": span,
            "lead_days": lead, "motifs": tuple(motifs)}


_CATALOG: tuple[dict[str, Any], ...] = (
    # global / astronomical
    _o("new_year", "New Year's Day", "global", "gregorian",
       "fixed:1-1", span=1, lead=7, motifs=("countdown", "fresh page")),
    _o("new_year_eve", "New Year's Eve", "global", "gregorian",
       "fixed:12-31", lead=3, motifs=("countdown", "last dance")),
    _o("valentines", "Valentine's Day", "global", "gregorian",
       "fixed:2-14", motifs=("letters", "roses")),
    _o("womens_day", "International Women's Day", "global",
       "gregorian", "fixed:3-8", motifs=("honour", "flowers")),
    _o("earth_day", "Earth Day", "global", "gregorian",
       "fixed:4-22", motifs=("green", "planting")),
    _o("workers_day", "Workers' Day", "global", "gregorian",
       "fixed:5-1", motifs=("labour", "parade")),
    _o("halloween", "Halloween", "global", "gregorian",
       "fixed:10-31", lead=5, motifs=("masks", "lanterns")),
    _o("mar_equinox", "March Equinox", "global", "solar",
       "solar:mar_equinox", motifs=("balance", "first light")),
    _o("jun_solstice", "June Solstice", "global", "solar",
       "solar:jun_solstice", motifs=("longest light", "bonfire")),
    _o("sep_equinox", "September Equinox", "global", "solar",
       "solar:sep_equinox", motifs=("balance", "harvest")),
    _o("dec_solstice", "December Solstice", "global", "solar",
       "solar:dec_solstice", motifs=("longest night", "candles")),
    # christian (western)
    _o("advent_start", "Advent Begins", "christian", "gregorian",
       "advent", span=28, lead=3, motifs=("candles", "waiting")),
    _o("st_nicholas", "St Nicholas Day", "christian", "gregorian",
       "fixed:12-6", motifs=("gifts", "shoes by the door")),
    _o("christmas_eve", "Christmas Eve", "christian", "gregorian",
       "fixed:12-24", lead=10,
       motifs=("lanterns", "carols", "gift wrap", "midnight bells")),
    _o("christmas_day", "Christmas Day", "christian", "gregorian",
       "fixed:12-25", lead=10, motifs=("feast", "gifts", "carols")),
    _o("boxing_day", "Boxing Day", "christian", "gregorian",
       "fixed:12-26", regions=("GB", "IE", "CA", "AU", "NZ", "NG",
                               "GH", "KE", "ZA"),
       motifs=("leftovers", "giving boxes")),
    _o("epiphany", "Epiphany", "christian", "gregorian",
       "fixed:1-6", motifs=("three travellers", "star")),
    _o("ash_wednesday", "Ash Wednesday", "christian", "computus",
       "easter:-46", span=40, motifs=("ashes", "quiet resolve")),
    _o("palm_sunday", "Palm Sunday", "christian", "computus",
       "easter:-7", motifs=("palms", "procession")),
    _o("good_friday", "Good Friday", "christian", "computus",
       "easter:-2", motifs=("stillness", "vigil")),
    _o("easter_sunday", "Easter Sunday", "christian", "computus",
       "easter:0", lead=7, motifs=("dawn", "eggs", "new life")),
    _o("easter_monday", "Easter Monday", "christian", "computus",
       "easter:1", motifs=("picnics", "egg hunts")),
    _o("pentecost", "Pentecost", "christian", "computus",
       "easter:49", motifs=("wind", "many tongues")),
    _o("all_saints", "All Saints' Day", "christian", "gregorian",
       "fixed:11-1", motifs=("candles", "remembrance")),
    # orthodox
    _o("orthodox_christmas", "Orthodox Christmas", "orthodox",
       "gregorian", "fixed:1-7", lead=7,
       motifs=("feast", "star", "carols")),
    _o("theophany", "Theophany", "orthodox", "gregorian",
       "fixed:1-19", motifs=("blessed water", "winter river")),
    _o("orthodox_easter", "Orthodox Easter", "orthodox",
       "computus", "orth_easter:0", lead=7,
       motifs=("midnight procession", "red eggs", "dawn")),
    _o("orthodox_good_friday", "Orthodox Good Friday", "orthodox",
       "computus", "orth_easter:-2", motifs=("vigil", "stillness")),
    # islamic (tabular Hijri, sighting may shift a day)
    _o("ramadan_start", "Ramadan Begins", "islamic", "hijri",
       "hijri:9-1", span=30, lead=7,
       motifs=("lanterns", "iftar tables", "night prayers")),
    _o("laylat_al_qadr", "Laylat al-Qadr", "islamic", "hijri",
       "hijri:9-27", motifs=("night of decree", "vigil")),
    _o("eid_al_fitr", "Eid al-Fitr", "islamic", "hijri",
       "hijri:10-1", span=3, lead=5,
       motifs=("sweets", "new clothes", "giving")),
    _o("eid_al_adha", "Eid al-Adha", "islamic", "hijri",
       "hijri:12-10", span=4, lead=5,
       motifs=("sharing meat", "pilgrims", "feast")),
    _o("islamic_new_year", "Islamic New Year", "islamic", "hijri",
       "hijri:1-1", motifs=("migration", "fresh page")),
    _o("ashura", "Ashura", "islamic", "hijri", "hijri:1-10",
       motifs=("remembrance", "fasting")),
    _o("mawlid", "Mawlid", "islamic", "hijri", "hijri:3-12",
       motifs=("poetry", "processions", "sweets")),
    # jewish (arithmetic Hebrew)
    _o("rosh_hashanah", "Rosh Hashanah", "jewish", "hebrew",
       "hebrew:tishrei-1", span=2, lead=7,
       motifs=("shofar", "apples and honey")),
    _o("yom_kippur", "Yom Kippur", "jewish", "hebrew",
       "hebrew:tishrei-10", motifs=("fast", "white garments")),
    _o("sukkot", "Sukkot", "jewish", "hebrew",
       "hebrew:tishrei-15", span=7, motifs=("booths", "harvest")),
    _o("hanukkah", "Hanukkah", "jewish", "hebrew",
       "hebrew:kislev-25", span=8, lead=5,
       motifs=("menorah", "oil", "dreidel")),
    _o("purim", "Purim", "jewish", "hebrew", "hebrew:adar-14",
       motifs=("costumes", "gifts of food")),
    _o("passover", "Passover", "jewish", "hebrew",
       "hebrew:nisan-15", span=7, lead=7,
       motifs=("seder", "unleavened bread", "freedom")),
    _o("shavuot", "Shavuot", "jewish", "hebrew",
       "hebrew:sivan-6", span=2, motifs=("first fruits", "study")),
    # hindu / buddhist / sikh (lunar anchors, approx)
    _o("diwali", "Diwali", "hindu", "lunar",
       "newmoonwin:10-15:11-15:-1", span=5, lead=7,
       motifs=("diyas", "light over dark", "sweets")),
    _o("holi", "Holi", "hindu", "lunar", "fullmoon:3:1", lead=5,
       motifs=("colours", "water", "spring")),
    _o("navratri", "Navratri", "hindu", "lunar",
       "newmoonwin:9-20:10-20:1", span=9,
       motifs=("nine nights", "dance", "lamps")),
    _o("raksha_bandhan", "Raksha Bandhan", "hindu", "lunar",
       "fullmoon:8:0", motifs=("thread", "siblings")),
    _o("vesak", "Vesak", "buddhist", "lunar", "fullmoon:5:0",
       lead=5, motifs=("lanterns", "lotus", "compassion")),
    _o("asalha", "Asalha Puja", "buddhist", "lunar",
       "fullmoon:7:0", motifs=("first sermon", "candles")),
    _o("vaisakhi", "Vaisakhi", "sikh", "gregorian", "fixed:4-13",
       motifs=("harvest", "processions", "orange banners")),
    _o("guru_nanak", "Guru Nanak Gurpurab", "sikh", "lunar",
       "fullmoon:11:0", motifs=("hymns", "langar", "lamps")),
    # east asian lunisolar
    _o("lunar_new_year", "Lunar New Year", "east_asian",
       "lunisolar", "cny:0", span=15, lead=10,
       motifs=("red envelopes", "lion dance", "firecrackers")),
    _o("lantern_festival", "Lantern Festival", "east_asian",
       "lunisolar", "cny:14", motifs=("lanterns", "riddles")),
    _o("qingming", "Qingming", "east_asian", "solar",
       "fixed:4-4", motifs=("tomb sweeping", "spring outing")),
    _o("dragon_boat", "Dragon Boat Festival", "east_asian",
       "lunisolar", "cny:122", motifs=("dragon boats", "zongzi")),
    _o("qixi", "Qixi", "east_asian", "lunisolar", "cny:183",
       motifs=("magpie bridge", "stars")),
    _o("mid_autumn", "Mid-Autumn Festival", "east_asian",
       "lunisolar", "cny:220", lead=5,
       motifs=("full moon", "mooncakes", "lanterns")),
    _o("dongzhi", "Dongzhi", "east_asian", "solar",
       "solar:dec_solstice", motifs=("dumplings", "family table")),
    _o("seollal", "Seollal", "korean", "lunisolar", "cny:0",
       span=3, motifs=("bowing", "rice cake soup")),
    _o("chuseok", "Chuseok", "korean", "lunisolar", "cny:220",
       span=3, motifs=("harvest moon", "songpyeon")),
    _o("setsubun", "Setsubun", "japanese", "gregorian",
       "fixed:2-3", motifs=("bean throwing", "demons out")),
    _o("hinamatsuri", "Hinamatsuri", "japanese", "gregorian",
       "fixed:3-3", motifs=("dolls", "peach blossom")),
    _o("tanabata", "Tanabata", "japanese", "gregorian",
       "fixed:7-7", motifs=("wish strips", "bamboo")),
    _o("obon", "Obon", "japanese", "gregorian", "fixed:8-13",
       span=3, motifs=("ancestor lanterns", "bon dance")),
    _o("songkran", "Songkran", "east_asian", "gregorian",
       "fixed:4-13", span=3, regions=("TH",),
       motifs=("water", "new year blessings")),
    _o("nowruz", "Nowruz", "persian", "solar", "solar:mar_equinox",
       span=13, lead=7, motifs=("haft-seen", "spring cleaning")),
    _o("ethiopian_new_year", "Ethiopian New Year", "ethiopian",
       "gregorian", "fixed:9-11", motifs=("yellow daisies",
                                          "coffee ceremony")),
    # civic days by region (tenant region matches)
    _o("ng_independence", "Nigeria Independence Day", "civic",
       "gregorian", "fixed:10-1", regions=("NG",),
       motifs=("green white green", "parade")),
    _o("ng_democracy", "Nigeria Democracy Day", "civic",
       "gregorian", "fixed:6-12", regions=("NG",),
       motifs=("ballot", "speeches")),
    _o("gh_independence", "Ghana Independence Day", "civic",
       "gregorian", "fixed:3-6", regions=("GH",),
       motifs=("black star", "parade")),
    _o("ke_madaraka", "Madaraka Day", "civic", "gregorian",
       "fixed:6-1", regions=("KE",), motifs=("self-rule", "parade")),
    _o("ke_jamhuri", "Jamhuri Day", "civic", "gregorian",
       "fixed:12-12", regions=("KE",), motifs=("republic", "nyama")),
    _o("za_freedom", "Freedom Day", "civic", "gregorian",
       "fixed:4-27", regions=("ZA",), motifs=("ballot queues",)),
    _o("za_heritage", "Heritage Day", "civic", "gregorian",
       "fixed:9-24", regions=("ZA",), motifs=("braai", "heritage")),
    _o("eg_revolution", "Egypt Revolution Day", "civic",
       "gregorian", "fixed:1-25", regions=("EG",), motifs=("flags",)),
    _o("ma_throne", "Throne Day", "civic", "gregorian",
       "fixed:7-30", regions=("MA",), motifs=("flags",)),
    _o("us_independence", "Independence Day", "civic", "gregorian",
       "fixed:7-4", regions=("US",), motifs=("fireworks", "grill")),
    _o("us_thanksgiving", "Thanksgiving", "civic", "gregorian",
       "nth:11:4:3", regions=("US",), lead=5,
       motifs=("feast", "gratitude")),
    _o("us_memorial", "Memorial Day", "civic", "gregorian",
       "last:5:0", regions=("US",), motifs=("remembrance",)),
    _o("ca_day", "Canada Day", "civic", "gregorian", "fixed:7-1",
       regions=("CA",), motifs=("maple", "fireworks")),
    _o("ca_thanksgiving", "Thanksgiving", "civic", "gregorian",
       "nth:10:2:0", regions=("CA",), motifs=("harvest feast",)),
    _o("gb_bonfire", "Bonfire Night", "civic", "gregorian",
       "fixed:11-5", regions=("GB",), motifs=("bonfires",
                                               "fireworks")),
    _o("ie_st_patrick", "St Patrick's Day", "civic", "gregorian",
       "fixed:3-17", regions=("IE",), motifs=("green", "parade")),
    _o("fr_bastille", "Bastille Day", "civic", "gregorian",
       "fixed:7-14", regions=("FR",), motifs=("fireworks", "parade")),
    _o("de_unity", "German Unity Day", "civic", "gregorian",
       "fixed:10-3", regions=("DE",), motifs=("unity",)),
    _o("es_national", "Spain National Day", "civic", "gregorian",
       "fixed:10-12", regions=("ES",), motifs=("parade",)),
    _o("it_republic", "Italy Republic Day", "civic", "gregorian",
       "fixed:6-2", regions=("IT",), motifs=("flypast",)),
    _o("nl_kings", "King's Day", "civic", "gregorian",
       "fixed:4-27", regions=("NL",), motifs=("orange", "markets")),
    _o("se_midsummer", "Midsummer", "civic", "gregorian",
       "nth:6:3:5", regions=("SE",), motifs=("maypole", "flowers")),
    _o("pl_independence", "Poland Independence Day", "civic",
       "gregorian", "fixed:11-11", regions=("PL",), motifs=("flags",)),
    _o("ua_independence", "Ukraine Independence Day", "civic",
       "gregorian", "fixed:8-24", regions=("UA",),
       motifs=("blue and yellow",)),
    _o("tr_republic", "Turkey Republic Day", "civic", "gregorian",
       "fixed:10-29", regions=("TR",), motifs=("flags",)),
    _o("ae_national", "UAE National Day", "civic", "gregorian",
       "fixed:12-2", regions=("AE",), motifs=("flags", "airshow")),
    _o("in_independence", "India Independence Day", "civic",
       "gregorian", "fixed:8-15", regions=("IN",), motifs=("kites",
                                                           "flags")),
    _o("in_republic", "India Republic Day", "civic", "gregorian",
       "fixed:1-26", regions=("IN",), motifs=("parade",)),
    _o("pk_independence", "Pakistan Independence Day", "civic",
       "gregorian", "fixed:8-14", regions=("PK",), motifs=("flags",)),
    _o("bd_victory", "Bangladesh Victory Day", "civic",
       "gregorian", "fixed:12-16", regions=("BD",), motifs=("flags",)),
    _o("id_independence", "Indonesia Independence Day", "civic",
       "gregorian", "fixed:8-17", regions=("ID",),
       motifs=("flag ceremony", "games")),
    _o("my_merdeka", "Merdeka Day", "civic", "gregorian",
       "fixed:8-31", regions=("MY",), motifs=("flags",)),
    _o("sg_national", "Singapore National Day", "civic",
       "gregorian", "fixed:8-9", regions=("SG",),
       motifs=("flypast", "fireworks")),
    _o("ph_independence", "Philippines Independence Day", "civic",
       "gregorian", "fixed:6-12", regions=("PH",), motifs=("flags",)),
    _o("jp_foundation", "Japan Foundation Day", "civic",
       "gregorian", "fixed:2-11", regions=("JP",), motifs=("flags",)),
    _o("kr_liberation", "Korea Liberation Day", "civic",
       "gregorian", "fixed:8-15", regions=("KR",), motifs=("flags",)),
    _o("cn_national", "China National Day", "civic", "gregorian",
       "fixed:10-1", regions=("CN",), span=7,
       motifs=("golden week", "lanterns")),
    _o("au_day", "Australia Day", "civic", "gregorian",
       "fixed:1-26", regions=("AU",), motifs=("summer", "barbecue")),
    _o("nz_waitangi", "Waitangi Day", "civic", "gregorian",
       "fixed:2-6", regions=("NZ",), motifs=("haka", "waka")),
    _o("br_independence", "Brazil Independence Day", "civic",
       "gregorian", "fixed:9-7", regions=("BR",), motifs=("parade",)),
    _o("mx_independence", "Mexico Independence Day", "civic",
       "gregorian", "fixed:9-16", regions=("MX",),
       motifs=("grito", "flags")),
    _o("mx_dead", "Day of the Dead", "civic", "gregorian",
       "fixed:11-2", regions=("MX",), span=2,
       motifs=("ofrendas", "marigolds")),
    _o("ar_independence", "Argentina Independence Day", "civic",
       "gregorian", "fixed:7-9", regions=("AR",), motifs=("flags",)),
    _o("cl_fiestas", "Fiestas Patrias", "civic", "gregorian",
       "fixed:9-18", regions=("CL",), span=2,
       motifs=("cueca", "kites")),
    _o("co_independence", "Colombia Independence Day", "civic",
       "gregorian", "fixed:7-20", regions=("CO",), motifs=("flags",)),
    _o("pe_independence", "Peru Independence Day", "civic",
       "gregorian", "fixed:7-28", regions=("PE",), span=2,
       motifs=("flags", "food")),
)

_APPROX_RULES = ("hijri", "cny", "fullmoon", "newmoonwin", "solar")
_SOLAR_DATES = {"mar_equinox": (3, 20), "jun_solstice": (6, 21),
                "sep_equinox": (9, 22), "dec_solstice": (12, 21)}


def observance_catalog() -> list[dict[str, Any]]:
    """Every anchor Devon can compute, all traditions — the
    worldwide shelf a tenant chooses from."""
    return copy.deepcopy(list(_CATALOG))


def _rule_dates(rule: str, year: int) -> list[date]:
    """All Gregorian dates a rule lands on in ``year`` (a Hijri
    observance can land twice in one Gregorian year)."""
    kind, _, rest = rule.partition(":")
    if kind == "fixed":
        m, d = (int(x) for x in rest.split("-"))
        try:
            return [date(year, m, d)]
        except ValueError:
            return []  # Feb 29 customs sit out common years
    if kind == "nth":
        m, n, wd = (int(x) for x in rest.split(":"))
        return [_nth_weekday(year, m, n, wd)]
    if kind == "last":
        m, wd = (int(x) for x in rest.split(":"))
        return [_last_weekday(year, m, wd)]
    if kind == "easter":
        return [easter_sunday(year) + timedelta(days=int(rest))]
    if kind == "orth_easter":
        return [orthodox_easter(year)
                + timedelta(days=int(rest))]
    if kind == "advent":
        christmas = date(year, 12, 25)
        sunday_before = christmas - timedelta(
            days=(christmas.weekday() + 1) % 7 or 7)
        return [sunday_before - timedelta(days=21)]
    if kind == "solar":
        m, d = _SOLAR_DATES[rest]
        return [date(year, m, d)]
    if kind == "hijri":
        m, d = (int(x) for x in rest.split("-"))
        # Hijri year of Jan 1, then walk forward collecting hits.
        approx = int((year - 622) * 33 / 32)
        out = []
        for hy in range(approx - 1, approx + 3):
            landed = hijri_to_date(hy, m, d)
            if landed.year == year:
                out.append(landed)
        return sorted(set(out))
    if kind == "hebrew":
        month, d = rest.rsplit("-", 1)
        out = []
        for hy in (year + 3760, year + 3761):
            landed = hebrew_to_date(hy, month, int(d))
            if landed.year == year:
                out.append(landed)
        return sorted(set(out))
    if kind == "cny":
        return [chinese_new_year(year)
                + timedelta(days=int(rest))]
    if kind == "fullmoon":
        m, off = (int(x) for x in rest.split(":"))
        moons = [d for d in _moon_dates(year, 0.5) if d.month == m]
        return [moons[0] + timedelta(days=off)] if moons else []
    if kind == "newmoonwin":
        start_s, end_s, off = rest.split(":")
        sm, sd = (int(x) for x in start_s.split("-"))
        em, ed = (int(x) for x in end_s.split("-"))
        moons = [d for d in _moon_dates(year, 0.0)
                 if date(year, sm, sd) <= d <= date(year, em, ed)]
        return ([moons[0] + timedelta(days=int(off))]
                if moons else [])
    raise SeasonalError(f"unknown observance rule {rule!r}")


def _visible(entry: dict[str, Any], profile: dict[str, Any],
             include_all: bool) -> bool:
    if include_all:
        return True
    if entry["tradition"] not in profile["traditions"]:
        return False
    regions = entry["regions"]
    if regions == "*":
        return True
    return profile["region"] in regions


def _instance(entry: dict[str, Any], day: date,
              profile: dict[str, Any],
              source: str = "computed") -> dict[str, Any]:
    approx = entry["rule"].split(":")[0] in _APPROX_RULES
    return {
        "id": entry["id"], "name": entry["name"],
        "tradition": entry["tradition"],
        "calendar": entry["calendar"], "rule": entry["rule"],
        "date": day.isoformat(),
        "end_date": (day + timedelta(
            days=max(1, entry["span_days"]) - 1)).isoformat(),
        "span_days": entry["span_days"],
        "lead_days": entry["lead_days"],
        "lead_start": (day - timedelta(
            days=entry["lead_days"])).isoformat(),
        "regions": entry["regions"], "motifs": list(entry["motifs"]),
        "approx": approx and source == "computed",
        "tolerance_days": 2 if approx else 0,
        "source": source,
        "season": season_for(day, profile["hemisphere"],
                             profile["climate"]),
        "timezone": profile["timezone"],
        "starts_at": _local_ts(profile, day, 0, 0),
    }


def _custom_entries(profile: dict[str, Any]) -> list[dict]:
    out = []
    for raw in profile.get("custom") or ():
        if not isinstance(raw, dict):
            continue
        cid = re.sub(r"[^a-z0-9_]+", "_",
                     str(raw.get("id") or raw.get("name")
                         or "custom").lower()).strip("_")
        rule = str(raw.get("rule") or "")
        if not rule and raw.get("date"):
            parts = str(raw["date"]).split("-")
            if len(parts) == 3:
                rule = f"fixed:{int(parts[1])}-{int(parts[2])}"
            elif len(parts) == 2:
                rule = f"fixed:{int(parts[0])}-{int(parts[1])}"
        if not cid or not rule:
            continue
        try:
            _rule_dates(rule, 2026)
        except (SeasonalError, ValueError, KeyError):
            continue  # a broken custom rule never breaks the year
        out.append(_o(cid, str(raw.get("name") or cid)[:80],
                      "custom", "custom", rule,
                      span=max(1, min(60, int(
                          raw.get("span_days") or 1))),
                      lead=max(0, min(60, int(
                          raw.get("lead_days") or 3))),
                      motifs=tuple(str(x)[:40] for x in
                                   (raw.get("motifs") or ())[:6])))
    return out


def observances_in_year(year: int, profile: dict[str, Any], *,
                        include_all: bool = False
                        ) -> list[dict[str, Any]]:
    """One tenant-local year of observances, sorted.  Tenant
    overrides (announced dates / disabled) always win over
    computation; custom observances ride alongside."""
    year = int(year)
    if not 1970 <= year <= 9999:
        raise SeasonalError("year out of range")
    entries = [e for e in _CATALOG
               if _visible(e, profile, include_all)]
    entries += _custom_entries(profile)
    out: list[dict[str, Any]] = []
    for entry in entries:
        override = profile["overrides"].get(entry["id"])
        if isinstance(override, dict) and override.get("disabled"):
            continue
        dates = _rule_dates(entry["rule"], year)
        source = "computed"
        if override:
            raw_date = (override.get("date")
                        if isinstance(override, dict) else override)
            try:
                pinned = date.fromisoformat(str(raw_date))
            except ValueError:
                pinned = None
            if pinned is not None and pinned.year == year:
                dates, source = [pinned], "tenant_override"
            elif pinned is not None:
                dates = []  # pinned to another year entirely
        for day in dates:
            if day.year == year:
                out.append(_instance(entry, day, profile, source))
    out.sort(key=lambda r: (r["date"], r["name"]))
    return out


def observances_between(start: date, end: date,
                        profile: dict[str, Any], *,
                        include_all: bool = False
                        ) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for year in range(start.year, end.year + 1):
        for row in observances_in_year(
                year, profile, include_all=include_all):
            if start.isoformat() <= row["end_date"] \
                    and row["date"] <= end.isoformat():
                rows.append(row)
    return sorted(rows, key=lambda r: (r["date"], r["name"]))


def observance_on(day: date, profile: dict[str, Any], *,
                  include_all: bool = False
                  ) -> list[dict[str, Any]]:
    return [r for r in observances_between(
        day, day, profile, include_all=include_all)]


def next_observances(profile: dict[str, Any], *,
                     now: float | None = None, count: int = 5,
                     include_all: bool = False
                     ) -> list[dict[str, Any]]:
    """Upcoming observances from the tenant's local today."""
    now = time.time() if now is None else now
    today = _local_day(profile, now)
    rows = observances_between(
        today, today + timedelta(days=400), profile,
        include_all=include_all)
    upcoming = [r for r in rows if r["end_date"] >= today.isoformat()]
    upcoming.sort(key=lambda r: (
        0 if r["date"] <= today.isoformat() else 1,
        r["end_date"] if r["date"] <= today.isoformat()
        else r["date"], r["name"]))
    for row in upcoming:
        row["days_until"] = (date.fromisoformat(row["date"])
                             - today).days
        row["live"] = row["date"] <= today.isoformat() \
            <= row["end_date"]
    return upcoming[:max(1, int(count))]


def seasonal_calendar(year: int, profile: dict[str, Any], *,
                      include_all: bool = False
                      ) -> dict[str, Any]:
    rows = observances_in_year(year, profile,
                               include_all=include_all)
    by_month: dict[str, list[dict]] = {}
    by_tradition: dict[str, int] = {}
    by_calendar: dict[str, int] = {}
    for row in rows:
        by_month.setdefault(row["date"][:7], []).append(row)
        by_tradition[row["tradition"]] = \
            by_tradition.get(row["tradition"], 0) + 1
        by_calendar[row["calendar"]] = \
            by_calendar.get(row["calendar"], 0) + 1
    return {"year": int(year), "profile": {
                k: profile[k] for k in
                ("locale", "region", "timezone", "hemisphere",
                 "climate", "traditions")},
            "count": len(rows), "by_month": by_month,
            "by_tradition": by_tradition,
            "by_calendar": by_calendar, "observances": rows}


# ── generated seasonal event (anchor in, living event out) ──────

_EVENT_ADJ = ("Velvet", "Neon", "Golden", "Midnight", "Crimson",
              "Ivory", "Electric", "Royal", "Solar", "Lunar",
              "Amber", "Emerald", "Scarlet", "Jade", "Crystal")
_EVENT_NOUN = ("Lanterns", "Drums", "Rivers", "Crowns", "Gardens",
               "Signals", "Harvests", "Voyages", "Mirrors",
               "Sparks", "Bells", "Bridges", "Comets", "Tables")
_ACTIVITY_KINDS = {
    "feast_table": ("communal feast table", 120),
    "gift_exchange": ("gift exchange circle", 100),
    "story_circle": ("story circle", 80),
    "music_stage": ("music stage", 110),
    "craft_stall": ("craft stall row", 90),
    "parade_route": ("parade route", 130),
    "lantern_walk": ("lantern walk", 90),
    "charity_drive": ("charity drive", 140),
    "game_tent": ("game tent", 100),
    "photo_wall": ("photo wall", 60),
    "dance_floor": ("dance floor", 110),
    "market_row": ("festival market row", 100),
    "vigil_corner": ("quiet vigil corner", 50),
    "cook_off": ("cook-off", 120),
    "treasure_hunt": ("treasure hunt", 130),
}
_HOST_ROLES = ("elder", "promoter", "chef", "storyteller",
               "drummer", "keeper", "guide", "host")
_CLIMATE_MOTIFS = {
    ("north", "temperate"): ("frost on the rails", "warm cider",
                             "early dark, bright windows"),
    ("south", "temperate"): ("long golden evening",
                             "bare feet on warm stone",
                             "summer fruit"),
    ("north", "tropical"): ("dry-season breeze", "harmattan gold",
                            "drums after dark"),
    ("south", "tropical"): ("wet-season green", "warm rain break",
                            "mangoes"),
}
_GREETINGS = {
    "christmas_eve": {
        "en": "Merry Christmas Eve", "es": "Feliz Nochebuena",
        "fr": "Joyeux réveillon", "pt": "Feliz véspera de Natal",
        "de": "Frohen Heiligabend", "yo": "E ku odun keresimesi",
        "ha": "Barka da Kirsimeti", "ig": "Ezi Ekeresimesi",
        "sw": "Heri ya mkesha wa Krismasi", "ar": "ميلاد مجيد",
        "hi": "क्रिसमस की पूर्व संध्या मुबारक",
        "ja": "メリークリスマスイブ", "ko": "메리 크리스마스이브",
        "zh": "平安夜快乐"},
    "christmas_day": {
        "en": "Merry Christmas", "es": "Feliz Navidad",
        "fr": "Joyeux Noël", "pt": "Feliz Natal",
        "de": "Frohe Weihnachten", "yo": "E ku odun keresimesi",
        "sw": "Heri ya Krismasi", "ar": "ميلاد مجيد",
        "ja": "メリークリスマス", "zh": "圣诞快乐"},
    "new_year": {
        "en": "Happy New Year", "es": "Feliz Año Nuevo",
        "fr": "Bonne année", "pt": "Feliz Ano Novo",
        "de": "Frohes neues Jahr", "ar": "عام سعيد",
        "hi": "नया साल मुबारक", "ja": "あけましておめでとう",
        "ko": "새해 복 많이 받으세요", "zh": "新年快乐",
        "yo": "E ku odun tuntun", "sw": "Heri ya mwaka mpya"},
    "eid_al_fitr": {"en": "Eid Mubarak", "ar": "عيد مبارك",
                    "ha": "Barka da Sallah", "ur": "عید مبارک",
                    "id": "Selamat Idulfitri", "ms": "Selamat Hari Raya"},
    "eid_al_adha": {"en": "Eid Mubarak", "ar": "عيد مبارك",
                    "ha": "Barka da Sallah", "ur": "عید مبارک"},
    "ramadan_start": {"en": "Ramadan Mubarak",
                      "ar": "رمضان مبارك", "ha": "Barka da Ramadan"},
    "diwali": {"en": "Happy Diwali", "hi": "दीपावली मुबारक"},
    "lunar_new_year": {"en": "Happy Lunar New Year",
                       "zh": "新年快乐", "ko": "새해 복 많이 받으세요",
                       "vi": "Chúc mừng năm mới"},
    "hanukkah": {"en": "Happy Hanukkah", "he": "חנוכה שמח"},
    "passover": {"en": "Chag Sameach", "he": "חג שמח"},
    "rosh_hashanah": {"en": "Shanah Tovah", "he": "שנה טובה"},
    "vesak": {"en": "Happy Vesak"},
    "nowruz": {"en": "Nowruz Mubarak", "fa": "نوروز مبارک"},
}
_GENERIC_GREETING = {
    "en": "Happy {name}", "es": "Feliz {name}",
    "fr": "Joyeux {name}", "pt": "Feliz {name}",
    "de": "Frohes {name}", "ar": "{name} مبارك",
    "yo": "E ku {name}", "sw": "Heri ya {name}",
}
_EFFECT_RECIPES = (
    (("checkin_bonus", 1), ("club_entry_mult", -1),
     ("hustle_mult", 1)),
    (("work_pay_mult", 1), ("checkin_bonus", 1),
     ("tax_delta_pct", -1)),
    (("hustle_mult", 1), ("market_vol_mult", 1),
     ("checkin_bonus", 1)),
    (("heat_decay_mult", 1), ("raid_odds_delta_pct", -1),
     ("checkin_bonus", 1)),
)


def _greeting(instance: dict[str, Any],
              profile: dict[str, Any]) -> str:
    lang = profile["language"]
    bank = _GREETINGS.get(instance["id"]) or {}
    if lang in bank:
        return bank[lang]
    if "en" in bank:
        return bank["en"]
    template = _GENERIC_GREETING.get(
        lang, _GENERIC_GREETING["en"])
    return template.format(name=instance["name"])


def _clamp_effects(raw: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, value in (raw or {}).items():
        if key not in EFFECT_RANGES:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number):
            continue
        lo, hi, _mode = EFFECT_RANGES[key]
        out[key] = round(max(lo, min(hi, number)), 3)
    return out


def learning_weights(learning: dict[str, Any] | None
                     ) -> dict[str, Any]:
    """Auditable bend: joined activity kinds and traditions
    weigh up with an exploration floor, never a freeze."""
    learn = learning or {}

    def weights(section: str, keys: Any) -> dict[str, int]:
        rows = learn.get(section) or {}
        return {key: 100 + min(400, int(
            (rows.get(key) or {}).get("joined", 0) or 0) * 10)
            for key in keys}

    return {"activity_weights": weights(
                "activities", _ACTIVITY_KINDS),
            "tradition_weights": weights("traditions", TRADITIONS)}


def _weighted_sample(rng: random.Random, keys: list[str],
                     weights: dict[str, int],
                     count: int) -> list[str]:
    pool, chosen = list(keys), []
    while pool and len(chosen) < count:
        total = sum(max(1, weights.get(k, 100)) for k in pool)
        roll = rng.randrange(total)
        for key in pool:
            roll -= max(1, weights.get(key, 100))
            if roll < 0:
                chosen.append(key)
                pool.remove(key)
                break
    return chosen


def theme_packet(tenant: str, day: date,
                 profile: dict[str, Any]) -> dict[str, Any]:
    """The tenant's rotating theme for a day, festival-bent at
    peak, plus the 21-day preview proving Neon Empire, Royal
    Ledger and Lagos Pop all take their turn."""
    decision = theme_for_day(
        tenant, day, hemisphere=profile["hemisphere"],
        climate=profile["climate"],
        pinned=profile.get("theme_pinned"))
    festival = themed_identity(tenant, decision.theme, "festival")
    schedule = rotation_schedule(
        tenant, day, 21, hemisphere=profile["hemisphere"],
        climate=profile["climate"],
        pinned=profile.get("theme_pinned"))
    return {
        "theme": decision.theme,
        "display": theme_family(decision.theme).display,
        "season": decision.season, "source": decision.source,
        "next_change": (decision.next_change.isoformat()
                        if decision.next_change else None),
        "identity": decision.identity.to_dict(),
        "festival_identity": festival.to_dict(),
        "rotation_preview": [slot.to_dict() for slot in schedule],
        "rotation_displays": sorted(
            {slot.display for slot in schedule}),
        "all_three_rotate": {slot.theme for slot in schedule}
            == set(THEME_NAMES) or bool(
                profile.get("theme_pinned")),
    }


def generate_seasonal_event(
        tenant: str, instance: dict[str, Any],
        profile: dict[str, Any], *,
        history: Any = (),
        learning: dict[str, Any] | None = None,
        generator: Callable[[dict[str, Any]], Any] | None = None,
        ) -> dict[str, Any]:
    """Compose the living event around one observance anchor.

    Pure function of (tenant, observance, local date, profile,
    history, learning): replay reproduces it on every surface;
    another tenant, locale or hemisphere lives a different
    event around the same anchor.  ``generator`` may propose a
    title/body; it is validated, phone-redacted, novelty-gated
    and clamped, with the seeded composition as fallback.
    """
    tenant = str(tenant or "default").strip() or "default"
    day = date.fromisoformat(instance["date"])
    rng = _rng("seasonal-event", tenant, instance["id"],
               instance["date"], profile["locale"],
               profile["hemisphere"], profile["climate"])
    past = {str(x) for x in (history or ())}
    motifs = list(instance.get("motifs") or ("celebration",))
    climate_motifs = _CLIMATE_MOTIFS.get(
        (profile["hemisphere"], profile["climate"]),
        _CLIMATE_MOTIFS[("north", "temperate")])
    name = ""
    for _attempt in range(32):
        name = (f"{instance['name']}: {rng.choice(_EVENT_ADJ)} "
                f"{rng.choice(_EVENT_NOUN)}")
        if name not in past:
            break
    weights = learning_weights(learning)
    districts = generate_world_map(tenant)["districts"]
    programme = []
    kinds = _weighted_sample(
        rng, list(_ACTIVITY_KINDS), weights["activity_weights"],
        rng.randint(4, 6))
    for index, kind in enumerate(kinds):
        label, cap = _ACTIVITY_KINDS[kind]
        venue = rng.choice(districts)
        programme.append({
            "id": "act-" + _fp(tenant, instance["id"],
                               instance["date"], kind),
            "kind": kind, "label": label,
            "title": (f"{rng.choice(_EVENT_ADJ)} "
                      f"{label.title()}"),
            "host_role": rng.choice(_HOST_ROLES),
            "venue": venue["name"], "district_kind": venue["kind"],
            "motif": rng.choice(motifs),
            "slot": index,
            "reward_cap": cap,
            "points": rng.randint(10, 30),
        })
    recipe = rng.choice(_EFFECT_RECIPES)
    effects = {}
    for key, direction in recipe:
        lo, hi, mode = EFFECT_RANGES[key]
        if mode == "mult":
            effects[key] = round(
                1.0 + direction * rng.uniform(0.05, 0.35), 3)
        else:
            span = (hi - lo) / 4
            base = 0.0 if lo <= 0 <= hi else lo
            effects[key] = round(
                base + direction * rng.uniform(0, span), 3)
    effects = _clamp_effects(effects)
    lead = max(0, int(instance.get("lead_days") or 0))
    span = max(1, int(instance.get("span_days") or 1))
    phases = [
        {"phase": "anticipation",
         "starts": (day - timedelta(days=lead)).isoformat(),
         "ends": (day - timedelta(days=1)).isoformat(),
         "line": f"The {motifs[0]} preparations begin."},
        {"phase": "eve",
         "starts": (day - timedelta(days=1)).isoformat(),
         "ends": (day - timedelta(days=1)).isoformat(),
         "line": "The eve gathering opens at dusk, local time."},
        {"phase": "peak", "starts": day.isoformat(),
         "ends": (day + timedelta(days=span - 1)).isoformat(),
         "line": f"{instance['name']} itself — "
                 f"{rng.choice(climate_motifs)}."},
        {"phase": "afterglow",
         "starts": (day + timedelta(days=span)).isoformat(),
         "ends": (day + timedelta(days=span + 1)).isoformat(),
         "line": "Leftovers, stories, and the board settles."},
    ]
    quest = {"title": (f"{rng.choice(_EVENT_ADJ)} "
                       f"{rng.choice(_EVENT_NOUN)} Wanderer"),
             "activities": rng.randint(2, 3),
             "bonus_points": rng.choice((40, 50, 60)),
             "bonus_cap": 600}
    body = (f"{_greeting(instance, profile)}! {name} opens in "
            f"{programme[0]['venue']} — {motifs[0]}, "
            f"{rng.choice(climate_motifs)}, and a programme "
            f"generated for this group, this year, this clock "
            f"({profile['timezone']}).")
    source = "seeded"
    if generator is not None:
        try:
            candidate = generator({
                "tenant": tenant, "instance": instance,
                "profile": profile, "programme": programme})
        except Exception:
            candidate = None
        if isinstance(candidate, dict):
            cand_name = redact_phones(
                str(candidate.get("title") or "")).strip()[:90]
            cand_body = redact_phones(
                str(candidate.get("body") or "")).strip()[:400]
            cand_effects = _clamp_effects(
                candidate.get("effects") or {})
            if cand_name and cand_name not in past:
                name, source = cand_name, "generator"
                if cand_body:
                    body = cand_body
                if cand_effects:
                    effects = cand_effects
    return {
        "id": "seasonal-" + _fp(tenant, instance["id"],
                                instance["date"]),
        "tenant": tenant, "observance": instance,
        "name": name, "body": body, "source": source,
        "greeting": _greeting(instance, profile),
        "motifs": motifs, "climate_motifs": list(climate_motifs),
        "season": instance["season"], "phases": phases,
        "programme": programme, "quest": quest,
        "finale": rng.choice((
            "the crowd picks the closing song",
            "every stall gives a free taste at dusk",
            "the top scorer rings the great bell",
            "lanterns rise over the venue",
            "the hosts parade the programme in costume")),
        "effects": effects,
        "reward_cap_total": sum(p["reward_cap"]
                                for p in programme)
            + quest["bonus_cap"],
        "theme": theme_packet(tenant, day, profile),
        "learning": weights,
        "fingerprint": _fp("seasonal", tenant, instance["id"],
                           instance["date"]),
        "fake_legs": True,
    }


# ── random events: seeded happenings, rarity, novelty ───────────

_RARITIES = (  # (rarity, weight bps, points, reward cap)
    ("common", 7000, 10, 100), ("uncommon", 2000, 20, 250),
    ("rare", 750, 40, 600), ("epic", 200, 80, 1500),
    ("legendary", 50, 160, 4000),
)
_RANDOM_KINDS = {
    "travelling_performer": "a travelling performer takes the square",
    "gift_drop": "an anonymous gift drop lands in the group",
    "secret_stall": "a secret stall opens for one night only",
    "weather_twist": "the weather turns theatrical",
    "lost_and_found": "something lost is found, with a story",
    "market_surge": "festival stalls surge with visitors",
    "surprise_guest": "a surprise guest joins the celebration",
    "blessing": "a quiet blessing settles over the group",
    "parade_detour": "the parade detours past your door",
    "shooting_star": "a shooting star crosses the venue",
    "old_friend": "an old friend of the group returns",
    "hidden_room": "a hidden room opens behind the stage",
}


def roll_random_event(tenant: str, day: date,
                      profile: dict[str, Any], *,
                      member: str = "",
                      instance: dict[str, Any] | None = None,
                      history: Any = (),
                      learning: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
    """Today's random happening, seeded per tenant + local day
    (+ member for a personal roll): replaying the roll always
    returns the same event, so a retry can never reroll a
    common into a legendary.  Novelty-checked against the
    tenant's random-event history; rarity bends reward caps,
    never past them."""
    tenant = str(tenant or "default").strip() or "default"
    scope = canonical_member_key(member) if member else "group"
    rng = _rng("seasonal-random", tenant, day.isoformat(), scope,
               (instance or {}).get("id", ""))
    roll = rng.randrange(10_000)
    rarity, points, cap = "common", 10, 100
    cursor = 0
    for name, weight, pts, reward_cap in _RARITIES:
        cursor += weight
        if roll < cursor:
            rarity, points, cap = name, pts, reward_cap
            break
    past = {str(x) for x in (history or ())}
    kind = rng.choice(sorted(_RANDOM_KINDS))
    title = ""
    for _attempt in range(32):
        title = (f"{rng.choice(_EVENT_ADJ)} "
                 f"{rng.choice(_EVENT_NOUN)}: "
                 f"{kind.replace('_', ' ').title()}")
        if title not in past:
            break
    motif = rng.choice(list((instance or {}).get("motifs")
                            or ("celebration",)))
    recipe = rng.choice(_EFFECT_RECIPES)
    effects = _clamp_effects({
        key: (round(1.0 + direction * rng.uniform(0.03, 0.2), 3)
              if EFFECT_RANGES[key][2] == "mult"
              else round(direction * rng.uniform(
                  0, (EFFECT_RANGES[key][1]
                      - EFFECT_RANGES[key][0]) / 6), 3))
        for key, direction in recipe})
    return {
        "id": "random-" + _fp(tenant, day.isoformat(), scope),
        "tenant": tenant, "date": day.isoformat(),
        "scope": "personal" if member else "group",
        "kind": kind, "title": title,
        "body": (f"{_RANDOM_KINDS[kind].capitalize()} — "
                 f"{motif} in the air, {rarity} and gone by "
                 f"local midnight ({profile['timezone']})."),
        "rarity": rarity, "points": points,
        "reward_cap": cap, "effects": effects,
        "observance": (instance or {}).get("id"),
        "expires_at": _local_ts(profile, day + timedelta(days=1),
                                0, 0),
        "fingerprint": _fp("random", tenant, day.isoformat(),
                           scope, kind),
        "fake_legs": True,
    }


# ── wave 57: personal observances ───────────────────────────────
# Birthdays, anniversaries, memorials and a member's own days.
# Visibility is the contract: "tenant" days are the group's,
# "member"/"private" days are visible only to their owner, and
# a birth year is never shown unless the owner opted into
# show_age (anniversary years show by default — that count is
# the celebration).  Feb 29 days observe on Feb 28 in common
# years unless the owner chose Mar 1 or skip.

PERSONAL_KINDS = ("birthday", "anniversary", "memorial",
                  "custom")
_PERSONAL_VISIBILITY = ("tenant", "member", "private")
_PERSONAL_MOTIFS = {
    "birthday": ("candles", "cake", "wishes"),
    "anniversary": ("rings", "photos", "two names"),
    "memorial": ("candles", "quiet flowers", "stories"),
    "custom": ("celebration",),
}


def _parse_personal_date(raw: dict[str, Any]
                         ) -> tuple[int | None, int, int]:
    """(birth_year|None, month, day) or SeasonalError."""
    value = str(raw.get("date") or raw.get("month_day")
                or raw.get("birthday") or "").strip()
    parts = value.split("-")
    try:
        if len(parts) == 3:
            year, month, day = (int(p) for p in parts)
        elif len(parts) == 2:
            year, month, day = None, int(parts[0]), int(parts[1])
        else:
            raise ValueError(value)
        date(2024, month, day)  # leap year: Feb 29 is legal
    except ValueError:
        raise SeasonalError(
            f"personal date {value!r} is not YYYY-MM-DD "
            f"or MM-DD") from None
    if year is not None and not 1900 <= year <= 9999:
        raise SeasonalError("personal year out of range")
    return year, month, day


def _validate_personal(raw: Any) -> dict[str, Any]:
    """Normalise one personal-observance declaration or raise
    SeasonalError loudly (state registration path).  The cfg
    path catches and skips — a broken cfg row never breaks
    the tenant's year."""
    if not isinstance(raw, dict):
        raise SeasonalError("personal observance must be a map")
    kind = str(raw.get("kind") or "custom").strip().lower()
    if kind not in PERSONAL_KINDS:
        raise SeasonalError(
            f"personal kind {kind!r} not in {PERSONAL_KINDS}")
    year, month, day = _parse_personal_date(raw)
    visibility = str(raw.get("visibility")
                     or "tenant").strip().lower()
    if visibility not in _PERSONAL_VISIBILITY:
        raise SeasonalError(
            f"visibility {visibility!r} not in "
            f"{_PERSONAL_VISIBILITY}")
    label = redact_phones(
        str(raw.get("name") or raw.get("label")
            or kind.title())).strip()[:80]
    if not label:
        raise SeasonalError("personal observance needs a name")
    feb29 = str(raw.get("feb29_policy")
                or "feb28").strip().lower()
    if feb29 not in ("feb28", "mar1", "skip"):
        raise SeasonalError(f"feb29_policy {feb29!r} unknown")
    show_age = raw.get("show_age")
    if show_age is None:
        show_age = kind == "anniversary"
    return {
        "id": str(raw.get("id") or ""),
        "member": canonical_member_key(
            str(raw.get("member") or raw.get("owner") or "")),
        "owner_name": safe_name(
            str(raw.get("owner_name") or ""), ""),
        "name": label, "kind": kind,
        "date": (f"{year:04d}-{month:02d}-{day:02d}"
                 if year else f"{month:02d}-{day:02d}"),
        "visibility": visibility, "show_age": bool(show_age),
        "feb29_policy": feb29,
        "lead_days": max(0, min(30, int(
            raw.get("lead_days") or 7))),
        "motifs": [str(x)[:40] for x in
                   (raw.get("motifs") or ())[:6]],
    }


def _personal_instance(row: dict[str, Any], year: int,
                       profile: dict[str, Any]
                       ) -> dict[str, Any] | None:
    birth_year, month, day = _parse_personal_date(row)
    try:
        observed = date(year, month, day)
    except ValueError:  # Feb 29 in a common year
        if row["feb29_policy"] == "skip":
            return None
        observed = (date(year, 3, 1)
                    if row["feb29_policy"] == "mar1"
                    else date(year, 2, 28))
    turning = (year - birth_year
               if birth_year and row["show_age"] else None)
    slug = re.sub(r"[^a-z0-9]+", "_",
                  row["name"].lower()).strip("_") or row["kind"]
    pid = row["id"] or (
        f"personal:{row['kind']}:{slug}:"
        + _fp(row["member"], row["date"])[:6])
    motifs = row["motifs"] or list(_PERSONAL_MOTIFS[row["kind"]])
    return {
        "id": pid, "name": row["name"], "kind": row["kind"],
        "tradition": "personal", "calendar": "personal",
        "rule": f"personal:{month:02d}-{day:02d}",
        "date": observed.isoformat(),
        "end_date": observed.isoformat(), "span_days": 1,
        "lead_days": row["lead_days"],
        "lead_start": (observed - timedelta(
            days=row["lead_days"])).isoformat(),
        "regions": "*", "motifs": motifs,
        "approx": False, "tolerance_days": 0,
        "source": "personal",
        "season": season_for(observed, profile["hemisphere"],
                             profile["climate"]),
        "timezone": profile["timezone"],
        "starts_at": _local_ts(profile, observed, 0, 0),
        "visibility": row["visibility"],
        "owner_name": row["owner_name"],
        "turning": turning,
        "turning_label": (
            f"{turning} years" if turning
            and row["kind"] == "anniversary" else
            f"turning {turning}" if turning else ""),
        "observed_shifted": (month, day) == (2, 29)
            and (observed.month, observed.day) != (2, 29),
        # owner key is an internal join handle only; public
        # views strip it (see _public_personal).
        "_owner": row["member"],
    }


def _public_personal(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def personal_observances(profile: dict[str, Any], year: int, *,
                         member: str = "",
                         rows: Any = None
                         ) -> list[dict[str, Any]]:
    """One year of personal observances visible to ``member``.

    Tenant-visible days show for everyone; member/private days
    show only to their owner (canonical key match).  Member
    keys never appear in the output.  Broken cfg rows are
    skipped, never fatal."""
    year = int(year)
    if not 1970 <= year <= 9999:
        raise SeasonalError("year out of range")
    viewer = canonical_member_key(member) if member else ""
    out: list[dict[str, Any]] = []
    for raw in (profile.get("personal") or ()
                if rows is None else rows):
        try:
            row = _validate_personal(raw)
        except SeasonalError:
            continue
        if row["visibility"] != "tenant" \
                and (not viewer or viewer != row["member"]):
            continue
        instance = _personal_instance(row, year, profile)
        if instance is not None:
            out.append(_public_personal(instance))
    out.sort(key=lambda r: (r["date"], r["name"]))
    return out


def _personal_between(start: date, end: date,
                      profile: dict[str, Any], *,
                      member: str = ""
                      ) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for year in range(start.year, end.year + 1):
        for row in personal_observances(
                profile, year, member=member):
            if start.isoformat() <= row["date"] <= end.isoformat():
                rows.append(row)
    return sorted(rows, key=lambda r: (r["date"], r["name"]))


# ── wave 57: generated multi-day festival arcs ──────────────────
# An observance anchor becomes a journey: anticipation chapters
# build, the eve gathers, peak chapters celebrate, afterglow
# settles.  Every chapter carries a quest step chained to the
# previous chapter, so the arc is completed in order — catch-up
# after a missed day is allowed, future chapters never are.

_ARC_QUEST_VERBS = ("gather", "prepare", "welcome", "craft",
                    "taste", "sing", "light", "share", "honour",
                    "remember", "parade", "feast")


def _arc_chapter_dates(instance: dict[str, Any]
                       ) -> tuple[date, date, list[date]]:
    peak = date.fromisoformat(instance["date"])
    lead = max(0, min(30, int(instance.get("lead_days") or 0)))
    span = max(1, min(45, int(instance.get("span_days") or 1)))
    start = peak - timedelta(days=lead)
    end = peak + timedelta(days=span - 1 + 2)  # +2 afterglow
    total = (end - start).days + 1
    if total <= 16:
        days = [start + timedelta(days=i) for i in range(total)]
    else:
        # Long observances (Advent, Ramadan, Lent) beat weekly
        # with the eve, peak and finale always present.
        picks = {start, peak - timedelta(days=1), peak,
                 peak + timedelta(days=span - 1), end}
        cursor = start
        while cursor <= end:
            picks.add(cursor)
            cursor += timedelta(days=7)
        days = sorted(picks)[:14]
        if end not in days:
            days[-1] = end
    return start, end, days


def generate_festival_arc(
        tenant: str, instance: dict[str, Any],
        profile: dict[str, Any], *,
        history: Any = (),
        learning: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
    """Compose the multi-day arc around one observance.

    Pure function of (tenant, observance, local date, profile,
    history, learning): every surface replays the same arc,
    another tenant lives a different journey around the same
    anchor.  Chapters wear the rotating theme of their own day,
    so a long arc visibly crosses Neon Empire / Royal Ledger /
    Lagos Pop.  Reward caps are fake-leg ceilings, never money.
    """
    tenant = str(tenant or "default").strip() or "default"
    peak = date.fromisoformat(instance["date"])
    span = max(1, int(instance.get("span_days") or 1))
    start, end, days = _arc_chapter_dates(instance)
    rng = _rng("seasonal-arc", tenant, instance["id"],
               instance["date"], profile["locale"],
               profile["hemisphere"], profile["climate"])
    past = {str(x) for x in (history or ())}
    motifs = list(instance.get("motifs") or ("celebration",))
    name = ""
    for _attempt in range(32):
        name = (f"The {rng.choice(_EVENT_ADJ)} "
                f"{rng.choice(_EVENT_NOUN)} Arc: "
                f"{instance['name']}")
        if name not in past:
            break
    event = generate_seasonal_event(
        tenant, instance, profile, learning=learning)
    programme = event["programme"]
    arc_id = "arc-" + _fp(tenant, instance["id"],
                          instance["date"])
    chapters: list[dict[str, Any]] = []
    for index, day in enumerate(days):
        if day < peak - timedelta(days=1):
            phase = "anticipation"
        elif day == peak - timedelta(days=1):
            phase = "eve"
        elif day <= peak + timedelta(days=span - 1):
            phase = "peak"
        else:
            phase = "afterglow"
        activity = programme[index % len(programme)]
        decision = theme_for_day(
            tenant, day, hemisphere=profile["hemisphere"],
            climate=profile["climate"],
            pinned=profile.get("theme_pinned"))
        base_points = {"anticipation": 15, "eve": 25,
                       "peak": 40, "afterglow": 20}[phase]
        chapters.append({
            "id": f"{arc_id}:ch{index}",
            "index": index, "date": day.isoformat(),
            "phase": phase,
            "title": (f"{rng.choice(_EVENT_ADJ)} "
                      f"{rng.choice(motifs).title()} — "
                      f"{phase.title()}"),
            "motif": rng.choice(motifs),
            "activity": {"kind": activity["kind"],
                         "label": activity["label"],
                         "venue": activity["venue"]},
            "theme": decision.theme,
            "theme_display": theme_family(
                decision.theme).display,
            "quest": {
                "id": f"{arc_id}:q{index}",
                "verb": rng.choice(_ARC_QUEST_VERBS),
                "label": (f"{rng.choice(_ARC_QUEST_VERBS).title()} "
                          f"the {rng.choice(motifs)}"),
                "target": rng.randint(1, 3),
                "points": base_points + rng.randint(0, 10),
                "prerequisite": (chapters[-1]["id"]
                                 if chapters else None),
            },
            "reward_cap": activity["reward_cap"],
            "finale": index == len(days) - 1,
        })
    finale_bonus = 60 + 10 * len(chapters)
    return {
        "id": arc_id, "tenant": tenant, "name": name,
        "observance": instance,
        "starts": start.isoformat(), "peak": peak.isoformat(),
        "ends": end.isoformat(),
        "chapters": chapters,
        "chapter_count": len(chapters),
        "total_points": sum(c["quest"]["points"]
                            for c in chapters) + finale_bonus,
        "finale_bonus_points": finale_bonus,
        "reward_cap_total": sum(c["reward_cap"]
                                for c in chapters) + 600,
        "themes": sorted({c["theme"] for c in chapters}),
        "theme_displays": sorted(
            {c["theme_display"] for c in chapters}),
        "event_name": event["name"],
        "greeting": event["greeting"],
        "effects": event["effects"],
        "fingerprint": _fp("arc", tenant, instance["id"],
                           instance["date"]),
        "fake_legs": True,
    }


# ── wave 57: cross-observance combos ───────────────────────────
# When holidays coincide the year does not pick a winner: the
# observances fuse into one generated combo celebration —
# motifs braided, programme drawn from every tradition present,
# economy effects combined and clamped, a bonus that grows
# with the number of calendars and grows again when the fusion
# crosses traditions.  Personal days can join a combo too.

def _combine_effects(packets: list[dict[str, float]]
                     ) -> dict[str, float]:
    """Fuse effect dicts: multipliers compound their deviation
    from 1.0, deltas add; everything re-clamps to
    EFFECT_RANGES so a combo can never break the economy."""
    combined: dict[str, float] = {}
    for packet in packets:
        for key, value in (packet or {}).items():
            if key not in EFFECT_RANGES:
                continue
            if EFFECT_RANGES[key][2] == "mult":
                current = combined.get(key, 1.0)
                combined[key] = 1.0 + (current - 1.0) \
                    + (float(value) - 1.0)
            else:
                combined[key] = combined.get(key, 0.0) \
                    + float(value)
    return _clamp_effects(combined)


def _combo_packet(tenant: str, rows: list[dict[str, Any]],
                  window_start: date, window_end: date,
                  profile: dict[str, Any],
                  learning: dict[str, Any] | None = None
                  ) -> dict[str, Any]:
    rows = sorted(rows, key=lambda r: (r["date"], r["name"]))
    ids = [r["id"] for r in rows]
    rng = _rng("seasonal-combo", tenant, *ids,
               window_start.isoformat(), profile["locale"])
    traditions = sorted({r["tradition"] for r in rows})
    cross = len([t for t in traditions
                 if t not in ("global", "personal")]) >= 2
    motifs: list[str] = []
    for row in rows:
        for motif in row.get("motifs") or ():
            if motif not in motifs:
                motifs.append(motif)
    names = " × ".join(r["name"] for r in rows[:3])
    if len(rows) > 3:
        names += f" +{len(rows) - 3} more"
    name = (f"{rng.choice(_EVENT_ADJ)} "
            f"{rng.choice(_EVENT_NOUN)}: {names}")
    events = [generate_seasonal_event(
        tenant, row, profile, learning=learning)
        for row in rows[:4]]
    programme: list[dict[str, Any]] = []
    for event in events:
        for activity in event["programme"][:2]:
            programme.append({**activity,
                              "from_observance":
                                  event["observance"]["id"]})
    bonus_bps = min(2000, 500 + 250 * (len(rows) - 1)
                    + (500 if cross else 0))
    decision = theme_for_day(
        tenant, window_start, hemisphere=profile["hemisphere"],
        climate=profile["climate"],
        pinned=profile.get("theme_pinned"))
    return {
        "id": "combo-" + _fp(tenant, *ids,
                             window_start.isoformat()),
        "tenant": tenant, "name": name,
        "observances": rows, "observance_ids": ids,
        "traditions": traditions, "cross_tradition": cross,
        "starts": window_start.isoformat(),
        "ends": window_end.isoformat(),
        "motifs": motifs[:10],
        "programme": programme[:8],
        "effects": _combine_effects(
            [e["effects"] for e in events]),
        "bonus_bps": bonus_bps,
        "points": 40 + 20 * len(rows) + (20 if cross else 0),
        "reward_cap": 400 + 200 * len(rows),
        "theme": decision.theme,
        "theme_display": theme_family(decision.theme).display,
        "greeting": events[0]["greeting"] if events else "",
        "fingerprint": _fp("combo", tenant, *ids,
                           window_start.isoformat()),
        "fake_legs": True,
    }


def observance_combos(profile: dict[str, Any], start: date,
                      end: date, *, tenant: str = "default",
                      member: str = "",
                      learning: dict[str, Any] | None = None
                      ) -> list[dict[str, Any]]:
    """Every coincidence window in [start, end]: consecutive
    days where the same set of >=2 observances is live fuse
    into one combo.  Tenant-visible personal days (and the
    viewer's own) can be part of the fusion."""
    if end < start:
        raise SeasonalError("combo window ends before it starts")
    if (end - start).days > 400:
        raise SeasonalError("combo window too wide (400d max)")
    rows = observances_between(start, end, profile)
    rows += _personal_between(start, end, profile, member=member)
    by_day: dict[date, list[dict[str, Any]]] = {}
    day = start
    while day <= end:
        live = [r for r in rows
                if r["date"] <= day.isoformat() <= r["end_date"]]
        if len(live) >= 2:
            by_day[day] = live
        day += timedelta(days=1)
    combos: list[dict[str, Any]] = []
    run_start: date | None = None
    run_key: tuple[str, ...] = ()
    run_rows: list[dict[str, Any]] = []
    cursor = start
    while cursor <= end + timedelta(days=1):
        live = by_day.get(cursor, [])
        key = tuple(sorted(r["id"] for r in live))
        if key != run_key:
            if run_start is not None and run_key:
                combos.append(_combo_packet(
                    tenant, run_rows, run_start,
                    cursor - timedelta(days=1), profile,
                    learning=learning))
            run_start = cursor if key else None
            run_key = key
            run_rows = live
        cursor += timedelta(days=1)
    return combos


def combo_on(tenant: str, day: date, profile: dict[str, Any],
             *, member: str = "",
             learning: dict[str, Any] | None = None
             ) -> dict[str, Any] | None:
    """The combo live on one tenant-local day, or None."""
    combos = observance_combos(
        profile, day, day, tenant=tenant, member=member,
        learning=learning)
    return combos[0] if combos else None


# ── wave 57: seasonal economy packet (integrator seam) ─────────
# Markets and guilds do not guess what a festival does to
# prices: this packet is the seam.  Category price multipliers
# bend with the live observances' motifs, the combo bonus and
# the phase of the day; guild bonus bps reward playing
# together during a celebration.  Everything is clamped,
# seeded, expires at tenant-local midnight, and moves no
# money itself — legs stay fake until the integrator posts.

MARKET_CATEGORIES = ("food", "gifts", "travel", "craft",
                     "entertainment", "charity")
_CATEGORY_MOTIFS = {
    "food": ("feast", "cake", "iftar", "food", "picnics",
             "cook", "table", "fruit", "sweets"),
    "gifts": ("gifts", "gift", "letters", "roses", "flowers",
              "wishes"),
    "travel": ("parade", "voyage", "pilgrimage", "journey",
               "homecoming"),
    "craft": ("lanterns", "candles", "craft", "masks",
              "decorations", "lights"),
    "entertainment": ("drums", "music", "dance", "carnival",
                      "games", "bells", "song"),
    "charity": ("giving", "charity", "remembrance", "vigil",
                "blessing", "honour"),
}
_PRICE_MULT_RANGE = (0.85, 1.45)


def seasonal_economy_packet(
        tenant: str, day: date, profile: dict[str, Any], *,
        member: str = "",
        learning: dict[str, Any] | None = None,
        combo: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
    """Today's seasonal economy bend for the integrator.

    ``market_price_mult`` is per category (apply with
    ``seasonal_price``), ``guild_bonus_bps`` caps at 1500,
    ``effects`` carries the clamped EFFECT_RANGES keys the
    events integrator already understands.  A quiet day bends
    almost nothing; a cross-tradition combo at peak bends the
    most — and still inside the clamps."""
    tenant = str(tenant or "default").strip() or "default"
    live = observance_on(day, profile)
    live += _personal_between(day, day, profile, member=member)
    if combo is None:
        combo = combo_on(tenant, day, profile, member=member,
                         learning=learning)
    upcoming = next_observances(
        profile, now=_local_ts(profile, day, 12, 0), count=3)
    anticipating = [r for r in upcoming
                    if r["lead_start"] <= day.isoformat()
                    < r["date"]]
    if any(r["date"] == day.isoformat() for r in live):
        phase = "peak"
    elif live:
        phase = "spanning"
    elif anticipating:
        phase = "anticipation"
    else:
        phase = "quiet"
    intensity = {"quiet": 0.1, "anticipation": 0.45,
                 "spanning": 0.7, "peak": 1.0}[phase]
    if combo:
        intensity = min(1.25, intensity
                        + combo["bonus_bps"] / 4000)
    motifs = [m.lower() for r in live + anticipating
              for m in (r.get("motifs") or ())]
    rng = _rng("seasonal-economy", tenant, day.isoformat(),
               profile["locale"])
    price_mult: dict[str, float] = {}
    for category in MARKET_CATEGORIES:
        affinity = sum(
            1 for motif in motifs
            if any(word in motif
                   for word in _CATEGORY_MOTIFS[category]))
        bend = (min(0.30, affinity * 0.06)
                + rng.uniform(-0.02, 0.08)) * intensity
        if category == "charity":
            bend = abs(bend) * 0.5  # giving rises, never taxed
        lo, hi = _PRICE_MULT_RANGE
        price_mult[category] = round(
            max(lo, min(hi, 1.0 + bend)), 3)
    events = [generate_seasonal_event(
        tenant, row, profile, learning=learning)
        for row in live[:4]]
    # A combo's effects already fuse its observances; adding
    # the single events again would double-count the bend.
    effects = (dict(combo["effects"]) if combo else
               _combine_effects([e["effects"] for e in events]))
    guild_bonus_bps = int(min(
        1500, round(600 * intensity)
        + (combo["bonus_bps"] // 2 if combo else 0)))
    return {
        "tenant": tenant, "date": day.isoformat(),
        "phase": phase, "intensity": round(intensity, 3),
        "live": [r["id"] for r in live],
        "anticipating": [r["id"] for r in anticipating],
        "combo_id": combo["id"] if combo else None,
        "cross_tradition": bool(
            combo and combo["cross_tradition"]),
        "market_price_mult": price_mult,
        "guild_bonus_bps": guild_bonus_bps,
        "guild_xp_mult": round(1.0 + guild_bonus_bps / 10_000, 4),
        "effects": effects,
        "expires_at": _local_ts(
            profile, day + timedelta(days=1), 0, 0),
        "timezone": profile["timezone"],
        "seam": {
            "markets": "price = seasonal_price(base, category, "
                       "packet); markets dept clamps final "
                       "price in its own book",
            "guilds": "add guild_bonus_bps to guild rewards "
                      "earned before expires_at",
            "events": "effects keys are EFFECT_RANGES-clamped "
                      "for the events integrator",
            "legs": "no money moves here; reward legs on "
                    "join/arc/combo results are fake until "
                    "the canonical ledger posts them",
        },
        "fingerprint": _fp("economy", tenant, day.isoformat()),
        "fake_legs": True,
    }


def seasonal_price(base_amount: int, category: str,
                   packet: dict[str, Any]) -> int:
    """Apply a packet's category multiplier to a base price.
    Integer sparks, never negative, a priced thing never
    becomes free by season alone."""
    if category not in MARKET_CATEGORIES:
        raise SeasonalError(
            f"market category {category!r} not in "
            f"{MARKET_CATEGORIES}")
    base = int(base_amount)
    if base <= 0:
        return 0
    mult = float((packet.get("market_price_mult") or {})
                 .get(category, 1.0))
    lo, hi = _PRICE_MULT_RANGE
    mult = max(lo, min(hi, mult))
    return max(1, int(round(base * mult)))


# ── wave 57: countdown / anticipation notice schedule ──────────
# The year announces itself: anticipation notices at widening
# offsets for major observances, countdown, eve, peak and
# afterglow — always at 09:00 tenant-local (never a 3am ping),
# each with a dedupe key so tick fires it exactly once.

COUNTDOWN_OFFSETS = (30, 14, 7, 3, 1, 0)
_NOTICE_KINDS = {30: "anticipation", 14: "anticipation",
                 7: "anticipation", 3: "countdown",
                 1: "eve", 0: "peak"}


def countdown_schedule(
        tenant: str, profile: dict[str, Any], *,
        now: float | None = None, horizon_days: int = 60,
        member: str = "", include_personal: bool = True,
        ) -> list[dict[str, Any]]:
    """Future notices in [now, now+horizon], sorted by fire
    time.  Offset depth scales with the observance's lead:
    a 10-day-lead feast earns the full 30/14/7/3/1/0 ladder,
    a small day earns a short one — anticipation without
    spam.  Personal notices follow visibility: tenant days
    announce to the group, private days only to their owner
    (pass ``member``)."""
    now = time.time() if now is None else now
    horizon_days = max(1, min(180, int(horizon_days)))
    today = _local_day(profile, now)
    rows = observances_between(
        today - timedelta(days=45),
        today + timedelta(days=horizon_days + 45), profile)
    if include_personal:
        rows += _personal_between(
            today - timedelta(days=45),
            today + timedelta(days=horizon_days + 45),
            profile, member=member)
    notices: list[dict[str, Any]] = []
    for row in rows:
        peak = date.fromisoformat(row["date"])
        lead = max(0, int(row.get("lead_days") or 0))
        offsets = [o for o in COUNTDOWN_OFFSETS
                   if o <= max(lead * 3, 0)] or [0]
        plan = [(peak - timedelta(days=o), o) for o in offsets]
        if int(row.get("span_days") or 1) > 1 or lead >= 7:
            plan.append((date.fromisoformat(row["end_date"])
                         + timedelta(days=1), -1))
        for fire_day, offset in plan:
            fire_at = _local_ts(profile, fire_day, 9, 0)
            if not now <= fire_at <= now + horizon_days * 86_400:
                continue
            kind = ("afterglow" if offset < 0
                    else _NOTICE_KINDS[offset])
            rng = _rng("seasonal-notice", tenant, row["id"],
                       row["date"], offset)
            motif = rng.choice(list(row.get("motifs")
                                    or ("celebration",)))
            decision = theme_for_day(
                tenant, fire_day,
                hemisphere=profile["hemisphere"],
                climate=profile["climate"],
                pinned=profile.get("theme_pinned"))
            if kind == "peak":
                headline = f"🎉 {row['name']} is today — {motif}"
            elif kind == "eve":
                headline = (f"🌙 Tomorrow: {row['name']} "
                            f"— {motif} tonight")
            elif kind == "afterglow":
                headline = (f"✨ {row['name']} settles into "
                            f"afterglow — stories and leftovers")
            else:
                headline = (f"⏳ {offset} days to {row['name']} "
                            f"— {motif} preparations")
            notices.append({
                "dedupe_key": (f"notice:{tenant}:{row['id']}:"
                               f"{row['date']}:{offset}"),
                "observance_id": row["id"],
                "observance_name": row["name"],
                "tradition": row["tradition"],
                "kind": kind, "offset_days": offset,
                "fire_date": fire_day.isoformat(),
                "fire_at": fire_at,
                "peak_date": row["date"],
                "headline": redact_phones(headline),
                "theme": decision.theme,
                "theme_display": theme_family(
                    decision.theme).display,
                "timezone": profile["timezone"],
            })
    notices.sort(key=lambda n: (n["fire_at"], n["observance_name"]))
    return notices[:120]


# ── wave 57: random-event chains ───────────────────────────────
# A random happening can be the first link of a chain: seeded
# happenings on consecutive days, each claimable only on its
# own day and only after the previous link, escalating to a
# finale bonus.  Miss a day and the chain breaks — the next
# claim starts a fresh chain, honestly labelled.

def roll_random_chain(
        tenant: str, start_day: date, profile: dict[str, Any],
        *, member: str = "",
        instance: dict[str, Any] | None = None,
        history: Any = (),
        ) -> dict[str, Any]:
    """The seeded chain beginning on ``start_day`` (2-4 links).
    Replay always returns the same chain, so a retry can never
    reroll a short chain into a long one."""
    tenant = str(tenant or "default").strip() or "default"
    scope = canonical_member_key(member) if member else "group"
    rng = _rng("seasonal-chain", tenant, start_day.isoformat(),
               scope)
    roll = rng.random()
    length = 2 if roll < 0.5 else 3 if roll < 0.85 else 4
    past = {str(x) for x in (history or ())}
    title = ""
    for _attempt in range(32):
        title = (f"{rng.choice(_EVENT_ADJ)} "
                 f"{rng.choice(_EVENT_NOUN)} Chain")
        if title not in past:
            break
    chain_id = "chain-" + _fp(tenant, start_day.isoformat(),
                              scope)
    links: list[dict[str, Any]] = []
    for index in range(length):
        day = start_day + timedelta(days=index)
        event = roll_random_event(
            tenant, day, profile, member=member,
            instance=instance if index == 0 else None,
            history=history)
        links.append({
            **event,
            "id": f"{chain_id}:link{index}",
            "chain_id": chain_id, "index": index,
            "prerequisite": (links[-1]["id"] if links else None),
            "points": event["points"] + index * 10,
            "finale": index == length - 1,
            "finale_bonus_points": (50 * length
                                    if index == length - 1
                                    else 0),
        })
    return {
        "id": chain_id, "tenant": tenant, "title": title,
        "scope": "personal" if member else "group",
        "starts": start_day.isoformat(),
        "ends": (start_day
                 + timedelta(days=length - 1)).isoformat(),
        "links": links, "length": length,
        "total_points": sum(link["points"] for link in links)
            + links[-1]["finale_bonus_points"],
        "fingerprint": _fp("chain", tenant,
                           start_day.isoformat(), scope),
        "fake_legs": True,
    }


# ── stages, title chain, hidden achievements/titles ─────────────

#: Seasonal journey stages: points climb, perks are capped
#: reward multipliers, every stage carries a badge motif.
STAGE_LADDER: tuple[dict[str, Any], ...] = (
    {"stage": 0, "name": "Newcomer", "points": 0,
     "badge": "seedling", "reward_mult_bps": 10_000},
    {"stage": 1, "name": "Wanderer", "points": 100,
     "badge": "footprints", "reward_mult_bps": 10_250},
    {"stage": 2, "name": "Celebrant", "points": 300,
     "badge": "lantern", "reward_mult_bps": 10_500},
    {"stage": 3, "name": "Host", "points": 700,
     "badge": "open table", "reward_mult_bps": 10_750},
    {"stage": 4, "name": "Keeper of Seasons", "points": 1_500,
     "badge": "calendar wheel", "reward_mult_bps": 11_000},
    {"stage": 5, "name": "Grand Celebrant", "points": 3_000,
     "badge": "crown of lights", "reward_mult_bps": 11_250},
    {"stage": 6, "name": "Living Legend", "points": 6_000,
     "badge": "eternal festival", "reward_mult_bps": 11_500},
)

#: Title advancement chain: each step needs the stage and the
#: achievement count; advancement is exactly-once and recorded.
TITLE_CHAIN: tuple[dict[str, Any], ...] = (
    {"step": 0, "title": "Seasonal Newcomer", "stage": 0,
     "achievements": 0},
    {"step": 1, "title": "Lantern Bearer", "stage": 1,
     "achievements": 1},
    {"step": 2, "title": "Lantern Keeper", "stage": 2,
     "achievements": 3},
    {"step": 3, "title": "Master of Festivals", "stage": 3,
     "achievements": 5},
    {"step": 4, "title": "Keeper of the Living Year", "stage": 4,
     "achievements": 8},
    {"step": 5, "title": "Grand Keeper of Seasons", "stage": 5,
     "achievements": 11},
    {"step": 6, "title": "Eternal Celebrant", "stage": 6,
     "achievements": 14},
)

# Hidden achievements: name/title/hint are internal until
# earned.  Public views expose only the locked count and, when
# a member is within reach, the silhouette hint — never the
# name, title or exact condition of a locked hidden honour.
_HIDDEN_ACHIEVEMENTS: tuple[dict[str, Any], ...] = (
    {"id": "first_light", "name": "First Light",
     "title": "Dawn Witness", "stat": "joined", "threshold": 1,
     "hint": "something begins with a first step",
     "rarity": "common"},
    {"id": "eve_watcher", "name": "Eve Watcher",
     "title": "Keeper of the Eve", "stat": "eve_joins",
     "threshold": 1, "hint": "the night before counts",
     "rarity": "uncommon"},
    {"id": "night_owl", "name": "Night Owl",
     "title": "Midnight Celebrant", "stat": "night_joins",
     "threshold": 3, "hint": "some celebrations start late",
     "rarity": "uncommon"},
    {"id": "globe_trotter", "name": "Globe Trotter",
     "title": "Citizen of Every Calendar",
     "stat": "traditions_count", "threshold": 4,
     "hint": "many calendars, one year", "rarity": "rare"},
    {"id": "theme_chameleon", "name": "Theme Chameleon",
     "title": "Wearer of Three Crowns", "stat": "themes_count",
     "threshold": 3, "hint": "every look, worn well",
     "rarity": "rare"},
    {"id": "lucky_star", "name": "Lucky Star",
     "title": "Star-Touched", "stat": "random_claimed",
     "threshold": 5, "hint": "fortune favours the present",
     "rarity": "uncommon"},
    {"id": "legend_finder", "name": "Legend Finder",
     "title": "Finder of Legends", "stat": "legendary_found",
     "threshold": 1, "hint": "the rarest nights exist",
     "rarity": "legendary"},
    {"id": "carnival_heart", "name": "Carnival Heart",
     "title": "Heart of the Fair", "stat": "carnival_plays",
     "threshold": 10, "hint": "the fair remembers its players",
     "rarity": "rare"},
    {"id": "streak_keeper", "name": "Streak Keeper",
     "title": "Unbroken Flame", "stat": "streak_days",
     "threshold": 7, "hint": "show up, again and again",
     "rarity": "rare"},
    {"id": "generous_host", "name": "Generous Host",
     "title": "Open Table", "stat": "gift_actions",
     "threshold": 5, "hint": "giving is a celebration too",
     "rarity": "uncommon"},
    {"id": "year_walker", "name": "Year Walker",
     "title": "Walker of the Whole Year", "stat": "joined",
     "threshold": 25, "hint": "the year is long; walk it all",
     "rarity": "epic"},
    {"id": "four_seasons", "name": "Four Seasons",
     "title": "Child of Every Season", "stat": "seasons_count",
     "threshold": 4, "hint": "no season left unvisited",
     "rarity": "epic"},
    {"id": "quest_master", "name": "Quest Master",
     "title": "Master of Quests", "stat": "quests_done",
     "threshold": 10, "hint": "every quest, answered",
     "rarity": "rare"},
    {"id": "board_regular", "name": "Board Regular",
     "title": "Name on the Board", "stat": "board_weeks",
     "threshold": 4, "hint": "the board learns your name",
     "rarity": "uncommon"},
    {"id": "christmas_eve_first", "name": "First Christmas Eve",
     "title": "Christmas Eve Founder",
     "stat": "christmas_eve_joins", "threshold": 1,
     "hint": "be there the first time the bells ring",
     "rarity": "rare"},
    # wave 57 deep behaviours
    {"id": "arc_walker", "name": "Arc Walker",
     "title": "Walker of Arcs", "stat": "arc_chapters",
     "threshold": 5, "hint": "some journeys take days",
     "rarity": "rare"},
    {"id": "combo_weaver", "name": "Combo Weaver",
     "title": "Weaver of Two Calendars", "stat": "combo_joins",
     "threshold": 1, "hint": "when holidays meet, join both",
     "rarity": "rare"},
    {"id": "personal_keeper", "name": "Personal Keeper",
     "title": "Keeper of Personal Days",
     "stat": "personal_celebrations", "threshold": 1,
     "hint": "the smallest days matter most",
     "rarity": "uncommon"},
    {"id": "chain_finisher", "name": "Chain Finisher",
     "title": "Finisher of Chains",
     "stat": "chains_completed", "threshold": 1,
     "hint": "fortune, followed day after day",
     "rarity": "epic"},
)


def hidden_achievement_defs() -> list[dict[str, Any]]:
    """Internal definitions for the integrator/evaluator.
    Public surfaces must use the redacted member view, never
    this list."""
    return copy.deepcopy(list(_HIDDEN_ACHIEVEMENTS))


def _stage_for_points(points: int) -> dict[str, Any]:
    current = STAGE_LADDER[0]
    for row in STAGE_LADDER:
        if int(points) >= row["points"]:
            current = row
    nxt = next((r for r in STAGE_LADDER
                if r["stage"] == current["stage"] + 1), None)
    return {**current, "points_total": int(points),
            "next_stage": (dict(nxt) if nxt else None),
            "points_to_next": (nxt["points"] - int(points)
                               if nxt else 0)}


def _title_step_for(stage: int,
                    achievements: int) -> dict[str, Any]:
    current = TITLE_CHAIN[0]
    for row in TITLE_CHAIN:
        if stage >= row["stage"] \
                and achievements >= row["achievements"]:
            current = row
    nxt = next((r for r in TITLE_CHAIN
                if r["step"] == current["step"] + 1), None)
    return {**current, "next_title": (dict(nxt) if nxt else None)}


# ── surface parity: one menu, every surface ─────────────────────

_SEASONAL_ACTIONS = (
    ("seasonal_home", "🎉 Today", "arena_seasonal"),
    ("seasonal_join", "✨ Join event", "arena_seasonal_join"),
    ("seasonal_random", "🎲 Random happening",
     "arena_seasonal_random"),
    ("seasonal_calendar", "🗓 Calendar",
     "arena_seasonal_calendar"),
    ("seasonal_deep", "🌌 Deeper year", "arena_seasonal"),
    ("seasonal_stage", "🏅 My stage", "arena_seasonal_stage"),
    ("seasonal_titles", "👑 My titles", "arena_seasonal_titles"),
    ("seasonal_board", "🏆 Board", "arena_seasonal_board"),
    ("christmas_eve", "🎄 Christmas Eve", "arena_christmas_eve"),
)


def seasonal_menu(title: str, body: str = "") -> Menu:
    return Menu(id="seasonal", title=redact_phones(title)[:120],
                body=redact_phones(body)[:600],
                actions=[MenuAction(aid, label, command)
                         for aid, label, command
                         in _SEASONAL_ACTIONS])


def render_seasonal_surfaces(menu: Menu, *,
                             theme: dict[str, Any] | None = None,
                             ) -> dict[str, Any]:
    """WhatsApp, Telegram, Discord, web and numbered renders of
    the one menu model — same actions everywhere, each surface
    inside its platform limits (Discord: 2000-char content,
    5 buttons/row, 100-char custom ids; web: themed card with
    aria label and plain twin)."""
    numbered = render_numbered(menu)
    discord_rows: list[list[dict[str, Any]]] = []
    for action in menu.actions:
        if not discord_rows or len(discord_rows[-1]) == 5:
            discord_rows.append([])
        if len(discord_rows) > 5:
            break
        discord_rows[-1].append({
            "type": 2, "style": 1,
            "label": action.label[:80],
            "custom_id": f"arena:{action.id}"[:100]})
    identity = (theme or {}).get("festival_identity") or {}
    palette = identity.get("palette") or {}
    return {
        "whatsapp": render_whatsapp(menu),
        "telegram": render_telegram(menu),
        "discord": {
            "kind": "embed_components",
            "content": numbered[:2000],
            "embeds": [{
                "title": menu.title[:256],
                "description": (menu.body or numbered)[:4096],
                "color": palette.get("accent"),
                "footer": {"text": (theme or {}).get(
                    "display", "Devon seasonal")[:2048]},
            }],
            "components": [{"type": 1, "components": row}
                           for row in discord_rows],
        },
        "web": {
            "kind": "card", "title": menu.title, "body": menu.body,
            "theme": (theme or {}).get("theme"),
            "theme_display": (theme or {}).get("display"),
            "palette": palette,
            "header_font": identity.get("header_font"),
            "body_font": identity.get("body_font"),
            "motif": identity.get("motif"),
            "aria_label": f"{menu.title}. {menu.body}".strip(),
            "plain": numbered,
            "actions": [{
                "id": a.id, "label": a.label,
                "command": a.command,
                "href": f"#/arena/seasonal/{a.id}",
            } for a in menu.actions],
        },
        "numbered": numbered,
        "actions": [{"id": a.id, "label": a.label,
                     "command": a.command} for a in menu.actions],
    }


# ── stateful grounds: join, random, achievements, stages ────────

_DAILY_POINTS_CAP = 400
_RECORDABLE = ("carnival_plays", "gift_actions", "quests_done",
               "board_weeks")


def _member_record() -> dict[str, Any]:
    return {"name": "Citizen", "points": 0, "joined": [],
            "stats": {"joined": 0, "eve_joins": 0,
                      "night_joins": 0, "random_claimed": 0,
                      "legendary_found": 0, "carnival_plays": 0,
                      "gift_actions": 0, "quests_done": 0,
                      "board_weeks": 0,
                      "christmas_eve_joins": 0,
                      # wave 57 deep behaviours
                      "arc_chapters": 0, "arcs_completed": 0,
                      "combo_joins": 0,
                      "personal_celebrations": 0,
                      "chain_links": 0, "chains_completed": 0,
                      "chains_broken": 0},
            "traditions": [], "themes": [], "seasons": [],
            "achievements": {}, "titles": [],
            "equipped_title": "", "title_step": 0, "stage": 0,
            "random_claims": [], "daily_points": {},
            "last_join_date": "", "streak_days": 0,
            "advancement_history": [],
            # wave 57: arc progress, combo/personal receipts,
            # the active random-event chain
            "arc_progress": {}, "combo_joins": [],
            "personal_celebrated": [], "chain": None}


class SeasonalGrounds:
    """One living year, many tenants, exactly-once.

    Money never moves here: reward legs are pure and labelled
    ``fake`` for the integrator to post canonically.  Points,
    stages, hidden achievements/titles and title advancement
    are this department's own conserved book."""

    ADMIN_ROLES = ("owner", "admin", "group_owner", "group_admin")

    def __init__(self, state: dict[str, Any] | None = None):
        self.state: dict[str, Any] = state or {}
        self.state.setdefault("version", 1)
        self.state.setdefault("tenants", {})

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> "SeasonalGrounds":
        return cls(copy.deepcopy(snapshot))

    def has_tenant(self, tenant: str) -> bool:
        """Peek without minting: the tick lane skips rooms
        that never entered the living year."""
        return str(tenant) in self.state["tenants"]

    def _tenant(self, tenant: str) -> dict[str, Any]:
        t = self.state["tenants"].setdefault(str(tenant), {
            "members": {}, "receipts": {}, "event_history": [],
            "random_history": [], "hooks": [],
            "learning": {"activities": {}, "traditions": {}},
            "last_tick_date": "", "stats": {"joins": 0,
                                            "random_claims": 0,
                                            "unlocks": 0}})
        # Wave 57 backfill: a pre-wave-57 snapshot restores
        # into the deeper year without losing progression.
        t.setdefault("tradition_toggles", {})
        t.setdefault("personal", [])
        t.setdefault("notices_emitted", [])
        t.setdefault("chain_history", [])
        for key in ("arc_advances", "combo_joins",
                    "personal_celebrations", "chain_claims",
                    "notices_fired"):
            t["stats"].setdefault(key, 0)
        return t

    def _member(self, t: dict, member: str,
                name: str = "") -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key:
            raise SeasonalError("member required")
        record = t["members"].setdefault(key, _member_record())
        fresh = _member_record()
        for field, value in fresh.items():
            record.setdefault(field, value)
        for stat, value in fresh["stats"].items():
            record["stats"].setdefault(stat, value)
        if name:
            record["name"] = safe_name(name, record["name"])
        return key, record

    def _profile_for(self, t: dict,
                     cfg: dict[str, Any] | None
                     ) -> dict[str, Any]:
        """Tenant profile with persisted state merged over cfg:
        tradition toggles set by admins and state-registered
        personal observances win over cfg declarations, cfg
        wins over defaults.  One tenant's toggles/personal
        days never leak into another tenant's profile."""
        profile = resolve_seasonal_profile(cfg)
        traditions = list(profile["traditions"])
        for tradition, enabled in (
                t.get("tradition_toggles") or {}).items():
            if tradition not in TRADITIONS:
                continue
            if enabled and tradition not in traditions:
                traditions.append(tradition)
            elif not enabled and tradition in traditions:
                traditions.remove(tradition)
        profile["traditions"] = traditions
        profile["personal"] = list(profile.get("personal") or ()) \
            + list(t.get("personal") or ())
        return profile

    def _once(self, t: dict, op_id: str) -> dict | None:
        if op_id and op_id in t["receipts"]:
            dup = copy.deepcopy(t["receipts"][op_id])
            dup["duplicate"] = True
            return dup
        return None

    def _record(self, t: dict, op_id: str, result: dict) -> dict:
        result.setdefault("duplicate", False)
        if op_id:
            t["receipts"][op_id] = copy.deepcopy(result)
            if len(t["receipts"]) > 5000:
                for k in list(t["receipts"])[:1000]:
                    del t["receipts"][k]
        return result

    def _hook(self, t: dict, kind: str, headline: str,
              now: float) -> dict[str, Any]:
        hook = {"id": "hook-" + _fp(kind, headline, now),
                "kind": kind, "headline": redact_phones(headline),
                "department": "seasonal", "at": now}
        t["hooks"].append(hook)
        t["hooks"] = t["hooks"][-80:]
        return hook

    def _result(self, t: dict, op_id: str, ok: bool, reply: str,
                *, title: str = "🎉 Living Year",
                theme: dict[str, Any] | None = None,
                legs: list[dict] | None = None,
                hooks: list[dict] | None = None,
                **extra: Any) -> dict[str, Any]:
        menu = seasonal_menu(title)
        surfaces = render_seasonal_surfaces(menu, theme=theme)
        out = {"ok": ok, "reply": redact_phones(reply),
               "plain": redact_phones(reply),
               "alt_text": redact_phones(
                   f"Seasonal update: {reply.splitlines()[0]}"
                   if reply else "Seasonal update"),
               "legs": legs or [], "hooks": hooks or [],
               "fake_legs": True,
               **({"theme": theme} if theme else {}), **extra}
        out.update(surfaces)
        out["menu"] = surfaces
        out["surfaces"] = list(SURFACES)
        return self._record(t, op_id, out)

    # -- progression engine --------------------------------------
    def _award_points(self, record: dict, day: date,
                      points: int) -> int:
        """Daily-capped points: farming a festival is bounded,
        disclosed work."""
        key = day.isoformat()
        used = int(record["daily_points"].get(key, 0))
        granted = max(0, min(int(points),
                             _DAILY_POINTS_CAP - used))
        record["daily_points"][key] = used + granted
        record["points"] += granted
        return granted

    def _evaluate(self, t: dict, record: dict, now: float
                  ) -> list[dict[str, Any]]:
        """Unlock hidden achievements, climb stages, advance
        titles — each exactly once, each announced by hook.
        Locked hidden honours are never named here."""
        hooks: list[dict[str, Any]] = []
        stats = dict(record["stats"])
        stats["traditions_count"] = len(record["traditions"])
        stats["themes_count"] = len(record["themes"])
        stats["seasons_count"] = len(record["seasons"])
        stats["streak_days"] = record["streak_days"]
        for definition in _HIDDEN_ACHIEVEMENTS:
            if definition["id"] in record["achievements"]:
                continue
            if int(stats.get(definition["stat"], 0)) \
                    >= definition["threshold"]:
                record["achievements"][definition["id"]] = {
                    "name": definition["name"],
                    "title": definition["title"],
                    "rarity": definition["rarity"], "at": now}
                if definition["title"] not in record["titles"]:
                    record["titles"].append(definition["title"])
                t["stats"]["unlocks"] += 1
                hooks.append(self._hook(
                    t, "hidden_achievement",
                    f"🏆 {record['name']} unlocked a hidden "
                    f"achievement: {definition['name']} "
                    f"— title earned: {definition['title']}",
                    now))
        stage = _stage_for_points(record["points"])
        if stage["stage"] > record["stage"]:
            record["stage"] = stage["stage"]
            record["advancement_history"].append({
                "kind": "stage", "to": stage["name"], "at": now})
            hooks.append(self._hook(
                t, "stage_advancement",
                f"🏅 {record['name']} reached stage "
                f"{stage['stage']}: {stage['name']}", now))
        title = _title_step_for(
            record["stage"], len(record["achievements"]))
        if title["step"] > record["title_step"]:
            record["title_step"] = title["step"]
            if title["title"] not in record["titles"]:
                record["titles"].append(title["title"])
            record["advancement_history"].append({
                "kind": "title", "to": title["title"], "at": now})
            hooks.append(self._hook(
                t, "title_advancement",
                f"👑 {record['name']} advanced to "
                f"{title['title']}", now))
        if not record["equipped_title"] and record["titles"]:
            record["equipped_title"] = record["titles"][-1]
        return hooks

    def _public_member(self, record: dict) -> dict[str, Any]:
        stage = _stage_for_points(record["points"])
        title = _title_step_for(
            record["stage"], len(record["achievements"]))
        return {"name": record["name"], "points": record["points"],
                "stage": stage, "title_chain": title,
                "equipped_title": record["equipped_title"],
                "titles": list(record["titles"]),
                "achievements_unlocked":
                    len(record["achievements"]),
                "joined": record["stats"]["joined"]}

    # -- views ----------------------------------------------------
    def view(self, tenant: str, member: str = "", *,
             now: float | None = None,
             cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        live = observance_on(today, profile)
        upcoming = next_observances(profile, now=now, count=3)
        theme = theme_packet(tenant, today, profile)
        lines = [f"🎉 {_human_date(today)} · {profile['timezone']} "
                 f"· {theme['display']}"]
        if live:
            for row in live:
                lines.append(f"Today: {row['name']} "
                             f"({row['tradition']})")
        elif upcoming:
            nxt = upcoming[0]
            lines.append(f"Next: {nxt['name']} on "
                         f"{_human_date(nxt['date'])} "
                         f"({nxt['days_until']}d)")
        random_event = roll_random_event(
            tenant, today, profile,
            instance=live[0] if live else None,
            history=t["random_history"])
        lines.append(f"🎲 {random_event['title']} "
                     f"({random_event['rarity']})")
        # wave 57: combo fusion, economy bend and personal
        # days ride the home view; private days only for owner
        combo = combo_on(tenant, today, profile, member=member,
                         learning=t["learning"])
        if combo:
            lines.append(f"✨ Combo: {combo['name']}")
        personal_today = _personal_between(
            today, today, profile, member=member)
        for row in personal_today:
            lines.append(f"🎂 {row['name']}")
        extra: dict[str, Any] = {
            "profile": profile, "today": today.isoformat(),
            "live": live, "upcoming": upcoming,
            "random_event": random_event, "combo": combo,
            "personal_today": personal_today,
            "economy": seasonal_economy_packet(
                tenant, today, profile, member=member,
                learning=t["learning"], combo=combo)}
        if member:
            _key, record = self._member(t, member)
            extra["me"] = self._public_member(record)
        return self._result(t, "", True, "\n".join(lines),
                            theme=theme, **extra)

    def calendar_view(self, tenant: str, member: str = "", *,
                      year: int | None = None,
                      now: float | None = None,
                      cfg: dict[str, Any] | None = None,
                      include_all: bool = False
                      ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        year = int(year or _local_day(profile, now).year)
        calendar = seasonal_calendar(
            year, profile, include_all=include_all)
        lines = [f"🗓 {year}: {calendar['count']} observances "
                 f"({', '.join(profile['traditions'])})"]
        for row in calendar["observances"][:20]:
            approx = " ≈" if row["approx"] else ""
            lines.append(f"{_human_date(row['date'])} "
                         f"{row['name']}{approx}")
        if calendar["count"] > 20:
            lines.append(f"…and {calendar['count'] - 20} more")
        return self._result(t, "", True, "\n".join(lines),
                            calendar=calendar)

    def next_view(self, tenant: str, member: str = "", *,
                  now: float | None = None,
                  cfg: dict[str, Any] | None = None
                  ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        upcoming = next_observances(profile, now=now, count=8)
        lines = ["⏭ Coming up in your living year:"]
        for row in upcoming:
            when = "live now" if row["live"] else \
                f"in {row['days_until']}d"
            lines.append(f"{_human_date(row['date'])} "
                         f"{row['name']} ({when})")
        return self._result(t, "", True, "\n".join(lines),
                            upcoming=upcoming)

    # -- actions --------------------------------------------------
    def join(self, tenant: str, member: str, *,
             observance_id: str = "", name: str = "",
             op_id: str = "", now: float | None = None,
             cfg: dict[str, Any] | None = None
             ) -> dict[str, Any]:
        """Join the live (or named, in-window) generated event.
        Once per member per event; points daily-capped; reward
        leg pure + fake for the integrator."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        window = observances_between(
            today - timedelta(days=40),
            today + timedelta(days=40), profile)
        candidates = [r for r in window
                      if r["lead_start"] <= today.isoformat()
                      <= r["end_date"]]
        if observance_id:
            candidates = [r for r in candidates
                          if r["id"] == observance_id]
        if not candidates:
            return self._result(
                t, op_id, False,
                "No seasonal event is in its window today — "
                "check what's coming up.", reason="no_live_event",
                upcoming=next_observances(profile, now=now,
                                          count=3))
        instance = sorted(
            candidates,
            key=lambda r: (abs((date.fromisoformat(r["date"])
                                - today).days), r["name"]))[0]
        _key, record = self._member(t, member, name)
        event = generate_seasonal_event(
            tenant, instance, profile,
            history=t["event_history"], learning=t["learning"])
        if event["id"] in record["joined"]:
            return self._result(
                t, op_id, False,
                f"You already joined {event['name']} — "
                f"the board remembers.", reason="already_joined",
                event=event, me=self._public_member(record))
        record["joined"].append(event["id"])
        if event["name"] not in t["event_history"]:
            t["event_history"].append(event["name"])
            t["event_history"] = t["event_history"][-200:]
        local = local_dt(profile["timezone"], now)
        stats = record["stats"]
        stats["joined"] += 1
        peak = date.fromisoformat(instance["date"])
        if today == peak - timedelta(days=1):
            stats["eve_joins"] += 1
        if local.hour >= 22 or local.hour < 4:
            stats["night_joins"] += 1
        if instance["id"] == "christmas_eve":
            stats["christmas_eve_joins"] += 1
            stats["eve_joins"] += 1
        for field, value in (("traditions", instance["tradition"]),
                             ("themes", event["theme"]["theme"]),
                             ("seasons", instance["season"])):
            if value not in record[field]:
                record[field].append(value)
        last = record["last_join_date"]
        if last == (today - timedelta(days=1)).isoformat():
            record["streak_days"] += 1
        elif last != today.isoformat():
            record["streak_days"] = 1
        record["last_join_date"] = today.isoformat()
        raw_points = 25 + sum(p["points"]
                              for p in event["programme"])
        granted = self._award_points(record, today, raw_points)
        reward = min(event["reward_cap_total"],
                     100 + granted * 2)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, event["id"], _key),
               "src": "treasury", "dst": "member",
               "amount": reward, "reason": "seasonal join reward",
               "fake": True}
        learn = t["learning"]
        for activity in event["programme"]:
            row = learn["activities"].setdefault(
                activity["kind"], {"joined": 0})
            row["joined"] += 1
        trow = learn["traditions"].setdefault(
            instance["tradition"], {"joined": 0})
        trow["joined"] += 1
        t["stats"]["joins"] += 1
        hooks = [self._hook(
            t, "seasonal_join",
            f"✨ {record['name']} joined {event['name']}", now)]
        hooks += self._evaluate(t, record, now)
        return self._result(
            t, op_id, True,
            f"{event['greeting']}! You joined {event['name']} "
            f"(+{granted} pts, {reward} sparks pending). "
            f"{event['body']}",
            title=f"🎉 {event['name']}", theme=event["theme"],
            legs=[leg], hooks=hooks, event=event,
            points_granted=granted,
            me=self._public_member(record))

    def claim_random(self, tenant: str, member: str, *,
                     name: str = "", op_id: str = "",
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None
                     ) -> dict[str, Any]:
        """Claim today's personal random happening.  The roll
        is seeded, the claim exactly-once per local day."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        _key, record = self._member(t, member, name)
        live = observance_on(today, profile)
        event = roll_random_event(
            tenant, today, profile, member=member,
            instance=live[0] if live else None,
            history=t["random_history"], learning=t["learning"])
        if event["id"] in record["random_claims"]:
            return self._result(
                t, op_id, False,
                "Today's random happening is already claimed — "
                "a new one rolls at local midnight.",
                reason="already_claimed", random_event=event,
                me=self._public_member(record))
        record["random_claims"].append(event["id"])
        if event["title"] not in t["random_history"]:
            t["random_history"].append(event["title"])
            t["random_history"] = t["random_history"][-200:]
        record["stats"]["random_claimed"] += 1
        if event["rarity"] == "legendary":
            record["stats"]["legendary_found"] += 1
        granted = self._award_points(record, today,
                                     event["points"])
        reward = min(event["reward_cap"], 50 + granted * 4)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, event["id"], _key),
               "src": "treasury", "dst": "member",
               "amount": reward, "reason": "random event reward",
               "fake": True}
        t["stats"]["random_claims"] += 1
        hooks = [self._hook(
            t, "random_event",
            f"🎲 {record['name']} found {event['title']} "
            f"({event['rarity']})", now)]
        hooks += self._evaluate(t, record, now)
        return self._result(
            t, op_id, True,
            f"🎲 {event['title']} ({event['rarity']})! "
            f"{event['body']} +{granted} pts, "
            f"{reward} sparks pending.",
            legs=[leg], hooks=hooks, random_event=event,
            points_granted=granted,
            me=self._public_member(record))

    def record_action(self, tenant: str, member: str, kind: str,
                      count: int = 1, *, name: str = "",
                      now: float | None = None
                      ) -> dict[str, Any]:
        """Integrator feed: real behaviour elsewhere in Devon
        (carnival plays, gifts, quests, board weeks) counts
        toward hidden achievements here."""
        now = time.time() if now is None else now
        if kind not in _RECORDABLE:
            raise SeasonalError(
                f"cannot record {kind!r}; have {_RECORDABLE}")
        t = self._tenant(tenant)
        _key, record = self._member(t, member, name)
        record["stats"][kind] += max(0, min(1000, int(count)))
        hooks = self._evaluate(t, record, now)
        return self._result(
            t, "", True,
            f"Recorded {kind} for {record['name']}.",
            hooks=hooks, me=self._public_member(record))

    def titles_view(self, tenant: str, member: str, *,
                    name: str = "", now: float | None = None
                    ) -> dict[str, Any]:
        """Earned honours named; locked hidden honours are a
        count plus silhouette hints near the line — never a
        name, title or exact condition."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        _key, record = self._member(t, member, name)
        stats = dict(record["stats"])
        stats["traditions_count"] = len(record["traditions"])
        stats["themes_count"] = len(record["themes"])
        stats["seasons_count"] = len(record["seasons"])
        stats["streak_days"] = record["streak_days"]
        locked, hints = 0, []
        for definition in _HIDDEN_ACHIEVEMENTS:
            if definition["id"] in record["achievements"]:
                continue
            locked += 1
            progress = int(stats.get(definition["stat"], 0))
            if progress * 2 >= definition["threshold"] \
                    and progress > 0:
                hints.append({"silhouette": "???",
                              "hint": definition["hint"],
                              "rarity": definition["rarity"]})
        me = self._public_member(record)
        lines = [f"👑 {record['name']} — "
                 f"{record['equipped_title'] or 'no title yet'}",
                 f"Stage {me['stage']['stage']}: "
                 f"{me['stage']['name']} "
                 f"({record['points']} pts)",
                 f"Titles: {', '.join(record['titles']) or '—'}",
                 f"Hidden achievements: "
                 f"{len(record['achievements'])} unlocked, "
                 f"{locked} still hidden"]
        for hint in hints:
            lines.append(f"🔒 ??? — {hint['hint']}")
        return self._result(
            t, "", True, "\n".join(lines), me=me,
            unlocked=[dict(v) for v in
                      record["achievements"].values()],
            locked_hidden=locked, silhouette_hints=hints)

    def equip_title(self, tenant: str, member: str, title: str, *,
                    name: str = "", now: float | None = None
                    ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        _key, record = self._member(t, member, name)
        wanted = str(title or "").strip()
        match = next((x for x in record["titles"]
                      if x.lower() == wanted.lower()), None)
        if match is None:
            # Same refusal for unknown and unearned-hidden:
            # guessing a hidden title confirms nothing.
            return self._result(
                t, "", False,
                "That title isn't yours to wear yet.",
                reason="title_not_owned",
                me=self._public_member(record))
        record["equipped_title"] = match
        return self._result(
            t, "", True, f"👑 {record['name']} now wears: {match}",
            me=self._public_member(record))

    def stage_view(self, tenant: str, member: str, *,
                   name: str = "", now: float | None = None
                   ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        _key, record = self._member(t, member, name)
        me = self._public_member(record)
        stage = me["stage"]
        nxt = stage["next_stage"]
        lines = [f"🏅 Stage {stage['stage']}: {stage['name']} "
                 f"({stage['badge']}) — {record['points']} pts"]
        if nxt:
            lines.append(f"Next: {nxt['name']} at "
                         f"{nxt['points']} pts "
                         f"({stage['points_to_next']} to go)")
        else:
            lines.append("Top stage reached. The year is yours.")
        title = me["title_chain"]
        lines.append(f"Title: {record['equipped_title'] or '—'} "
                     f"(chain step {title['step']})")
        if title["next_title"]:
            need = title["next_title"]
            lines.append(
                f"Next title {need['title']}: stage "
                f"{need['stage']} + {need['achievements']} "
                f"hidden achievements")
        return self._result(t, "", True, "\n".join(lines), me=me,
                            stage_ladder=[dict(r)
                                          for r in STAGE_LADDER],
                            title_chain=[dict(r)
                                         for r in TITLE_CHAIN])

    def board(self, tenant: str, member: str = "", *,
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        rows = sorted(t["members"].values(),
                      key=lambda r: (-r["points"], r["name"]))
        board = [{"name": r["name"], "points": r["points"],
                  "stage": _stage_for_points(r["points"])["name"],
                  "equipped_title": r["equipped_title"],
                  "achievements": len(r["achievements"]),
                  "joined": r["stats"]["joined"]}
                 for r in rows[:20]]
        lines = ["🏆 Seasonal board"]
        for i, row in enumerate(board, 1):
            title = f" · {row['equipped_title']}" \
                if row["equipped_title"] else ""
            lines.append(f"{i}. {row['name']} — {row['points']} "
                         f"pts · {row['stage']}{title}")
        if not board:
            lines.append("No celebrants yet — join today's event.")
        return self._result(t, "", True, "\n".join(lines),
                            board=board)

    # -- wave 57 deep behaviours ---------------------------------
    def _note_celebration(self, record: dict,
                          traditions: Any, theme: str,
                          season: str) -> None:
        for tradition in traditions or ():
            if tradition not in record["traditions"]:
                record["traditions"].append(tradition)
        if theme and theme not in record["themes"]:
            record["themes"].append(theme)
        if season and season not in record["seasons"]:
            record["seasons"].append(season)

    def traditions_view(self, tenant: str, member: str = "", *,
                        now: float | None = None,
                        cfg: dict[str, Any] | None = None
                        ) -> dict[str, Any]:
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        on = profile["traditions"]
        off = [x for x in TRADITIONS if x not in on]
        lines = ["🗓 Calendars this group lives by:",
                 "On: " + (", ".join(on) or "—"),
                 "Off: " + (", ".join(off) or "—")]
        if t["tradition_toggles"]:
            lines.append("Admin toggles: " + ", ".join(
                f"{k}={'on' if v else 'off'}" for k, v in
                sorted(t["tradition_toggles"].items())))
        return self._result(
            t, "", True, "\n".join(lines),
            traditions_on=on, traditions_off=off,
            tradition_toggles=dict(t["tradition_toggles"]))

    def set_tradition(self, tenant: str, member: str,
                      tradition: str, enabled: bool, *,
                      role: str = "member", name: str = "",
                      op_id: str = "",
                      now: float | None = None,
                      cfg: dict[str, Any] | None = None
                      ) -> dict[str, Any]:
        """Admin opt-in/opt-out, persisted per tenant and
        winning over cfg.  Members can view, never toggle —
        the group's calendars are the group owner's call."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        wanted = str(tradition or "").strip().lower() \
            .replace("-", "_")
        if wanted not in TRADITIONS:
            return self._result(
                t, op_id, False,
                f"No calendar called {wanted!r}. Have: "
                + ", ".join(TRADITIONS),
                reason="bad_tradition")
        if role not in self.ADMIN_ROLES:
            return self._result(
                t, op_id, False,
                "Only group admins can change which calendars "
                "this group lives by.",
                reason="admin_required")
        t["tradition_toggles"][wanted] = bool(enabled)
        profile = self._profile_for(t, cfg)
        hook = self._hook(
            t, "tradition_toggle",
            f"🗓 {wanted} calendar switched "
            f"{'on' if enabled else 'off'} for this group", now)
        return self._result(
            t, op_id, True,
            f"🗓 {wanted} is now "
            f"{'on' if enabled else 'off'}. This group lives "
            f"by: {', '.join(profile['traditions']) or '—'}.",
            hooks=[hook], traditions_on=profile["traditions"],
            tradition_toggles=dict(t["tradition_toggles"]))

    def register_personal(
            self, tenant: str, member: str, *,
            label: str = "", kind: str = "birthday",
            date_value: str = "", visibility: str = "tenant",
            show_age: bool | None = None, motifs: Any = (),
            lead_days: int = 7, feb29_policy: str = "feb28",
            name: str = "", op_id: str = "",
            now: float | None = None,
            cfg: dict[str, Any] | None = None
            ) -> dict[str, Any]:
        """Register a personal observance for this tenant.
        Exactly-once by op_id and by identity; visibility and
        show_age are the owner's choices, stored with the day."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, record = self._member(t, member, name)
        owner = record["name"]
        try:
            row = _validate_personal({
                "member": key, "owner_name": owner,
                "name": label or f"{owner}'s {kind}",
                "kind": kind, "date": date_value,
                "visibility": visibility, "show_age": show_age,
                "motifs": list(motifs or ()),
                "lead_days": lead_days,
                "feb29_policy": feb29_policy})
        except SeasonalError as exc:
            return self._result(t, op_id, False, str(exc),
                                reason="invalid_personal")
        slug = re.sub(r"[^a-z0-9]+", "_",
                      row["name"].lower()).strip("_") or kind
        row["id"] = (f"personal:{kind}:{slug}:"
                     + _fp(tenant, key, row["date"])[:8])
        existing = next((r for r in t["personal"]
                         if r.get("id") == row["id"]), None)
        if existing is not None:
            return self._result(
                t, op_id, False,
                f"{row['name']} is already on this group's "
                f"personal calendar.",
                reason="already_registered",
                personal={k: v for k, v in existing.items()
                          if k != "member"})
        mine = [r for r in t["personal"]
                if r.get("member") == key]
        if len(mine) >= 12 or len(t["personal"]) >= 500:
            return self._result(
                t, op_id, False,
                "Personal calendar is full for now.",
                reason="personal_cap")
        t["personal"].append(row)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        instance = _personal_instance(row, today.year, profile)
        if instance and instance["date"] < today.isoformat():
            instance = _personal_instance(
                row, today.year + 1, profile)
        hook = self._hook(
            t, "personal_registered",
            f"🎂 {row['name']} joined the personal calendar"
            if row["visibility"] == "tenant" else
            "🎂 A personal day was registered", now)
        return self._result(
            t, op_id, True,
            f"🎂 {row['name']} ({kind}) is on the calendar"
            + (f" — next {_human_date(instance['date'])}"
               if instance else "")
            + f" ({visibility} visibility).",
            hooks=[hook],
            personal=_public_personal(instance) if instance
            else {k: v for k, v in row.items() if k != "member"})

    def remove_personal(self, tenant: str, member: str,
                        personal_id: str, *,
                        role: str = "member", op_id: str = "",
                        now: float | None = None
                        ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, _record = self._member(t, member)
        row = next((r for r in t["personal"]
                    if r.get("id") == personal_id), None)
        if row is None or (row.get("member") != key
                           and role not in self.ADMIN_ROLES):
            # Same refusal for unknown and not-yours: probing
            # personal ids confirms nothing.
            return self._result(
                t, op_id, False,
                "That personal day isn't yours to remove.",
                reason="not_removable")
        t["personal"] = [r for r in t["personal"]
                         if r.get("id") != personal_id]
        return self._result(
            t, op_id, True,
            f"Removed {row['name']} from the personal calendar.",
            personal_id=personal_id)

    def personal_view(self, tenant: str, member: str = "", *,
                      now: float | None = None,
                      cfg: dict[str, Any] | None = None
                      ) -> dict[str, Any]:
        """Upcoming personal days visible to this member —
        tenant days for everyone, private days only their
        owner's.  Birth years never print unless show_age."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        rows = _personal_between(
            today, today + timedelta(days=370), profile,
            member=member)
        lines = ["🎂 Personal days coming up:"]
        for row in rows[:12]:
            turning = (f" ({row['turning_label']})"
                       if row["turning_label"] else "")
            when = ("today!" if row["date"] == today.isoformat()
                    else f"in {(date.fromisoformat(row['date']) - today).days}d")
            lines.append(
                f"{_human_date(row['date'])} {row['name']}"
                f"{turning} — {when}")
        if not rows:
            lines.append("None yet — register a birthday or "
                         "anniversary and the year will keep it.")
        return self._result(t, "", True, "\n".join(lines),
                            personal=rows[:25])

    def celebrate_personal(
            self, tenant: str, member: str, *,
            personal_id: str = "", name: str = "",
            op_id: str = "", now: float | None = None,
            cfg: dict[str, Any] | None = None
            ) -> dict[str, Any]:
        """Celebrate a personal day live today, exactly once
        per member per occurrence, fake leg for the ledger."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        rows = _personal_between(today, today, profile,
                                 member=member)
        if personal_id:
            rows = [r for r in rows if r["id"] == personal_id]
        if not rows:
            return self._result(
                t, op_id, False,
                "No personal day you can see is live today.",
                reason="no_personal_today")
        instance = rows[0]
        key, record = self._member(t, member, name)
        receipt = f"{instance['id']}:{instance['date']}"
        if receipt in record["personal_celebrated"]:
            return self._result(
                t, op_id, False,
                f"You already celebrated {instance['name']} "
                f"today — the year remembers.",
                reason="already_celebrated",
                personal=instance,
                me=self._public_member(record))
        record["personal_celebrated"].append(receipt)
        milestone = bool(instance["turning"]
                         and instance["turning"] % 10 == 0)
        raw_points = 20 + (30 if milestone else 0)
        granted = self._award_points(record, today, raw_points)
        record["stats"]["personal_celebrations"] += 1
        t["stats"]["personal_celebrations"] += 1
        decision = theme_for_day(
            tenant, today, hemisphere=profile["hemisphere"],
            climate=profile["climate"],
            pinned=profile.get("theme_pinned"))
        self._note_celebration(record, ["personal"],
                               decision.theme,
                               instance["season"])
        reward = min(400, 50 + granted * 3)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, receipt, key),
               "src": "treasury", "dst": "member",
               "amount": reward,
               "reason": "personal day celebration",
               "fake": True}
        hooks = [self._hook(
            t, "personal_celebrated",
            f"🎂 {record['name']} celebrated "
            f"{instance['name']}", now)]
        hooks += self._evaluate(t, record, now)
        turning = (f" ({instance['turning_label']})"
                   if instance["turning_label"] else "")
        return self._result(
            t, op_id, True,
            f"🎂 {instance['name']}{turning} — celebrated! "
            f"+{granted} pts, {reward} sparks pending.",
            legs=[leg], hooks=hooks, personal=instance,
            points_granted=granted,
            me=self._public_member(record))

    def _arc_for(self, tenant: str, t: dict, profile: dict,
                 today: date, observance_id: str,
                 member: str) -> dict[str, Any] | None:
        rows = observances_between(
            today - timedelta(days=60),
            today + timedelta(days=60), profile)
        rows += _personal_between(
            today - timedelta(days=60),
            today + timedelta(days=60), profile, member=member)
        if observance_id:
            rows = [r for r in rows if r["id"] == observance_id]
        if not rows:
            return None
        # Rank by arc window cheaply, generate only the winner:
        # an all-traditions tenant has dozens of nearby anchors
        # and generating every arc would tax the message path.
        def rank(row: dict) -> tuple:
            start, end, _days = _arc_chapter_dates(row)
            live = start <= today <= end
            peak = date.fromisoformat(row["date"])
            return (0 if live else 1,
                    abs((peak - today).days), row["name"])

        winner = sorted(rows, key=rank)[0]
        return generate_festival_arc(
            tenant, winner, profile, history=t["event_history"],
            learning=t["learning"])

    def arc_view(self, tenant: str, member: str = "", *,
                 observance_id: str = "",
                 now: float | None = None,
                 cfg: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        arc = self._arc_for(tenant, t, profile, today,
                            observance_id, member)
        if arc is None:
            return self._result(
                t, "", False,
                "No festival arc is near — check what's "
                "coming up.", reason="no_arc",
                upcoming=next_observances(profile, now=now,
                                          count=3))
        done: list[str] = []
        if member:
            _key, record = self._member(t, member)
            done = list(record["arc_progress"].get(arc["id"], []))
        lines = [f"🧭 {arc['name']}",
                 f"{_human_date(arc['starts'])} → "
                 f"{_human_date(arc['ends'])} · "
                 f"{len(done)}/{arc['chapter_count']} chapters"]
        for chapter in arc["chapters"]:
            mark = "✓" if chapter["id"] in done else "○"
            lines.append(
                f"{mark} {_human_date(chapter['date'])} "
                f"{chapter['title']} "
                f"({chapter['theme_display']}) — quest: "
                f"{chapter['quest']['label']} "
                f"+{chapter['quest']['points']} pts")
        nxt = next((c for c in arc["chapters"]
                    if c["id"] not in done), None)
        return self._result(
            t, "", True, "\n".join(lines), arc=arc,
            arc_progress={"completed": done,
                          "next_chapter": nxt,
                          "complete": nxt is None})

    def advance_arc(self, tenant: str, member: str, *,
                    observance_id: str = "",
                    chapter_id: str = "", name: str = "",
                    op_id: str = "",
                    now: float | None = None,
                    cfg: dict[str, Any] | None = None
                    ) -> dict[str, Any]:
        """Complete the next arc chapter.  Chapters chain in
        order: a missed day can be caught up while the arc
        lives, a future chapter can never be taken early, and
        each chapter completes exactly once per member."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        arc = self._arc_for(tenant, t, profile, today,
                            observance_id, member)
        if arc is None or not (arc["starts"]
                               <= today.isoformat()
                               <= arc["ends"]):
            return self._result(
                t, op_id, False,
                "No festival arc is live today — its chapters "
                "open with the anticipation.",
                reason="no_live_arc",
                upcoming=next_observances(profile, now=now,
                                          count=3))
        key, record = self._member(t, member, name)
        done = record["arc_progress"].setdefault(arc["id"], [])
        nxt = next((c for c in arc["chapters"]
                    if c["id"] not in done), None)
        if nxt is None:
            return self._result(
                t, op_id, False,
                f"{arc['name']} is complete — every chapter "
                f"walked.", reason="arc_complete", arc=arc,
                me=self._public_member(record))
        if chapter_id and chapter_id != nxt["id"]:
            return self._result(
                t, op_id, False,
                "Chapters walk in order — the next chapter is "
                f"{nxt['title']}.", reason="out_of_order",
                arc=arc, next_chapter=nxt)
        if nxt["date"] > today.isoformat():
            return self._result(
                t, op_id, False,
                f"The next chapter opens "
                f"{_human_date(nxt['date'])} — anticipation "
                f"is part of the arc.", reason="not_yet",
                arc=arc, next_chapter=nxt)
        done.append(nxt["id"])
        finale = nxt["finale"]
        raw_points = nxt["quest"]["points"] + (
            arc["finale_bonus_points"] if finale else 0)
        granted = self._award_points(record, today, raw_points)
        record["stats"]["arc_chapters"] += 1
        record["stats"]["quests_done"] += 1
        if finale:
            record["stats"]["arcs_completed"] += 1
        t["stats"]["arc_advances"] += 1
        self._note_celebration(
            record, [arc["observance"]["tradition"]],
            nxt["theme"], arc["observance"]["season"])
        reward = min(nxt["reward_cap"] + (600 if finale else 0),
                     50 + granted * 3)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, nxt["id"], key),
               "src": "treasury", "dst": "member",
               "amount": reward, "reason": "festival arc chapter",
               "fake": True}
        hooks = [self._hook(
            t, "arc_chapter",
            f"🧭 {record['name']} completed "
            f"{nxt['title']} ({len(done)}/"
            f"{arc['chapter_count']})", now)]
        hooks += self._evaluate(t, record, now)
        return self._result(
            t, op_id, True,
            f"🧭 {nxt['title']} complete "
            f"({len(done)}/{arc['chapter_count']})"
            + (" — arc finale! " if finale else ". ")
            + f"+{granted} pts, {reward} sparks pending.",
            legs=[leg], hooks=hooks, arc=arc, chapter=nxt,
            points_granted=granted,
            arc_progress={"completed": list(done),
                          "complete": finale},
            me=self._public_member(record))

    def combo_view(self, tenant: str, member: str = "", *,
                   now: float | None = None,
                   cfg: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        combo = combo_on(tenant, today, profile, member=member,
                         learning=t["learning"])
        if combo is None:
            ahead = observance_combos(
                profile, today + timedelta(days=1),
                today + timedelta(days=60), tenant=tenant,
                member=member, learning=t["learning"])
            nxt = ahead[0] if ahead else None
            lines = ["✨ No holidays coincide today."]
            if nxt:
                lines.append(
                    f"Next fusion {_human_date(nxt['starts'])}: "
                    f"{nxt['name']}")
            return self._result(t, "", True, "\n".join(lines),
                                combo=None, next_combo=nxt)
        lines = [f"✨ {combo['name']}",
                 f"{_human_date(combo['starts'])} → "
                 f"{_human_date(combo['ends'])} · "
                 f"{', '.join(combo['traditions'])}"
                 + (" · cross-tradition bonus"
                    if combo["cross_tradition"] else ""),
                 f"Join for +{combo['points']} pts "
                 f"(bonus {combo['bonus_bps']} bps)"]
        for activity in combo["programme"][:4]:
            lines.append(f"• {activity['title']} "
                         f"({activity['venue']})")
        return self._result(t, "", True, "\n".join(lines),
                            combo=combo)

    def join_combo(self, tenant: str, member: str, *,
                   combo_id: str = "", name: str = "",
                   op_id: str = "",
                   now: float | None = None,
                   cfg: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        """Join today's fused combo, exactly once per member
        per coincidence window."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        combo = combo_on(tenant, today, profile, member=member,
                         learning=t["learning"])
        if combo is None:
            return self._result(
                t, op_id, False,
                "No holidays coincide today — no combo to join.",
                reason="no_combo")
        if combo_id and combo_id != combo["id"]:
            return self._result(
                t, op_id, False,
                "That fusion has passed; today's combo is "
                f"{combo['name']}.", reason="combo_changed",
                combo=combo)
        key, record = self._member(t, member, name)
        if combo["id"] in record["combo_joins"]:
            return self._result(
                t, op_id, False,
                f"You already joined {combo['name']}.",
                reason="already_joined", combo=combo,
                me=self._public_member(record))
        record["combo_joins"].append(combo["id"])
        granted = self._award_points(record, today,
                                     combo["points"])
        record["stats"]["combo_joins"] += 1
        t["stats"]["combo_joins"] += 1
        self._note_celebration(
            record, combo["traditions"], combo["theme"],
            combo["observances"][0]["season"])
        reward = min(combo["reward_cap"], 100 + granted * 3)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, combo["id"], key),
               "src": "treasury", "dst": "member",
               "amount": reward, "reason": "combo celebration",
               "fake": True}
        hooks = [self._hook(
            t, "combo_joined",
            f"✨ {record['name']} joined {combo['name']}", now)]
        hooks += self._evaluate(t, record, now)
        return self._result(
            t, op_id, True,
            f"✨ {combo['greeting']} You joined "
            f"{combo['name']} (+{granted} pts, {reward} sparks "
            f"pending).", legs=[leg], hooks=hooks, combo=combo,
            points_granted=granted,
            me=self._public_member(record))

    def economy_view(self, tenant: str, member: str = "", *,
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None
                     ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        packet = seasonal_economy_packet(
            tenant, today, profile, member=member,
            learning=t["learning"])
        lines = [f"📈 Seasonal economy · {packet['phase']} "
                 f"phase ({profile['timezone']})",
                 "Market bends: " + ", ".join(
                     f"{cat} ×{mult}"
                     for cat, mult in
                     packet["market_price_mult"].items()),
                 f"Guild bonus: +{packet['guild_bonus_bps']} bps"
                 + (" · cross-tradition combo"
                    if packet["cross_tradition"] else "")]
        return self._result(t, "", True, "\n".join(lines),
                            economy=packet)

    def countdown_view(self, tenant: str, member: str = "", *,
                       horizon_days: int = 45,
                       now: float | None = None,
                       cfg: dict[str, Any] | None = None
                       ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        notices = countdown_schedule(
            tenant, profile, now=now,
            horizon_days=horizon_days, member=member)
        lines = ["⏳ Countdown notices in your living year:"]
        for notice in notices[:12]:
            lines.append(
                f"{_human_date(notice['fire_date'])} 09:00 "
                f"{notice['timezone']} — {notice['headline']} "
                f"({notice['theme_display']})")
        if not notices:
            lines.append("Nothing on the horizon yet.")
        return self._result(t, "", True, "\n".join(lines),
                            notices=notices)

    def _chain_state(self, tenant: str, t: dict, record: dict,
                     profile: dict, today: date, member: str
                     ) -> tuple[dict[str, Any], bool]:
        """(chain packet, is_preview).  An active chain is the
        stored one; otherwise today's chain is a preview that
        claiming will start."""
        state = record.get("chain")
        if state:
            start = date.fromisoformat(state["starts"])
            chain = roll_random_chain(
                tenant, start, profile, member=member,
                history=t["chain_history"])
            if start <= today <= date.fromisoformat(
                    chain["ends"]):
                return chain, False
        return roll_random_chain(
            tenant, today, profile, member=member,
            history=t["chain_history"]), True

    def chain_view(self, tenant: str, member: str, *,
                   name: str = "", now: float | None = None,
                   cfg: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        _key, record = self._member(t, member, name)
        chain, preview = self._chain_state(
            tenant, t, record, profile, today, member)
        claimed = ([] if preview else
                   list(record["chain"]["claimed"]))
        lines = [f"🔗 {chain['title']} "
                 f"({chain['length']} links"
                 + (", starts when you claim" if preview
                    else "") + ")"]
        for link in chain["links"]:
            mark = "✓" if link["index"] in claimed else "○"
            lines.append(
                f"{mark} {_human_date(link['date'])} "
                f"{link['title']} ({link['rarity']}) "
                f"+{link['points']} pts"
                + (f" + finale {link['finale_bonus_points']}"
                   if link["finale"] else ""))
        return self._result(
            t, "", True, "\n".join(lines), chain=chain,
            chain_progress={"claimed": claimed,
                            "preview": preview})

    def claim_chain_link(self, tenant: str, member: str, *,
                         name: str = "", op_id: str = "",
                         now: float | None = None,
                         cfg: dict[str, Any] | None = None
                         ) -> dict[str, Any]:
        """Claim today's chain link.  Links claim only on
        their own day, in order; a missed day breaks the
        chain and this claim honestly starts a fresh one."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        key, record = self._member(t, member, name)
        broken = False
        state = record.get("chain")
        if state:
            start = date.fromisoformat(state["starts"])
            chain = roll_random_chain(
                tenant, start, profile, member=member,
                history=t["chain_history"])
            index = (today - start).days
            if index < len(state["claimed"]):
                return self._result(
                    t, op_id, False,
                    "Today's chain link is already claimed — "
                    "the next rolls at local midnight.",
                    reason="already_claimed", chain=chain,
                    me=self._public_member(record))
            if index > len(state["claimed"]) \
                    or today > date.fromisoformat(chain["ends"]):
                broken = True
                record["stats"]["chains_broken"] += 1
                record["chain"] = None
                state = None
        if not state:
            chain = roll_random_chain(
                tenant, today, profile, member=member,
                history=t["chain_history"])
            record["chain"] = {"id": chain["id"],
                               "starts": today.isoformat(),
                               "claimed": []}
            state = record["chain"]
        index = len(state["claimed"])
        link = chain["links"][index]
        state["claimed"].append(index)
        finale = link["finale"]
        raw_points = link["points"] + link["finale_bonus_points"]
        granted = self._award_points(record, today, raw_points)
        record["stats"]["chain_links"] += 1
        t["stats"]["chain_claims"] += 1
        if finale:
            record["stats"]["chains_completed"] += 1
            record["chain"] = None
            if chain["title"] not in t["chain_history"]:
                t["chain_history"].append(chain["title"])
                t["chain_history"] = t["chain_history"][-200:]
        reward = min(link["reward_cap"]
                     + (500 if finale else 0),
                     50 + granted * 3)
        leg = {"op_id": "arena:seasonal:"
               + _fp(tenant, link["id"], key),
               "src": "treasury", "dst": "member",
               "amount": reward, "reason": "random chain link",
               "fake": True}
        hooks = [self._hook(
            t, "chain_link",
            f"🔗 {record['name']} claimed link {index + 1}/"
            f"{chain['length']} of {chain['title']}", now)]
        hooks += self._evaluate(t, record, now)
        prefix = ("The old chain broke — a fresh one begins. "
                  if broken else "")
        return self._result(
            t, op_id, True,
            f"{prefix}🔗 {link['title']} ({link['rarity']}) "
            f"claimed ({index + 1}/{chain['length']})"
            + (" — chain complete! " if finale else ". ")
            + f"+{granted} pts, {reward} sparks pending.",
            legs=[leg], hooks=hooks, chain=chain, link=link,
            chain_broken=broken, points_granted=granted,
            me=self._public_member(record))

    def progression_proof(self, tenant: str, member: str, *,
                          name: str = "",
                          now: float | None = None
                          ) -> dict[str, Any]:
        """Auditable digest of stage/title progression: the
        same member restored from a snapshot (JSON round-trip
        included) produces the identical digest, and
        re-evaluation never duplicates an advancement."""
        t = self._tenant(tenant)
        _key, record = self._member(t, member, name)
        me = self._public_member(record)
        payload = {
            "points": record["points"],
            "stage": record["stage"],
            "title_step": record["title_step"],
            "equipped_title": record["equipped_title"],
            "titles": list(record["titles"]),
            "achievements": sorted(record["achievements"]),
            "advancement_history":
                copy.deepcopy(record["advancement_history"]),
        }
        digest = hashlib.sha256(repr(sorted(
            payload.items())).encode()).hexdigest()
        proof = {**payload, "digest": digest,
                 "stage_name": me["stage"]["name"],
                 "title_chain": me["title_chain"]}
        return self._result(
            t, "", True,
            f"🏅 {record['name']}: stage {record['stage']} "
            f"{me['stage']['name']}, title step "
            f"{record['title_step']}, "
            f"{len(record['achievements'])} hidden honours, "
            f"{len(record['advancement_history'])} recorded "
            f"advancements.",
            proof=proof, me=me)

    def tick(self, tenant: str, *, now: float | None = None,
             cfg: dict[str, Any] | None = None
             ) -> dict[str, Any]:
        """Exactly-once per tenant-local day: announce live
        observances and the group random happening; a tenant
        returning after a gap gets ONE catch-up digest naming
        what it missed (bounded), never a flood.  Wave 57:
        countdown/anticipation notices due since the last
        tick fire here exactly once by dedupe key; a gap
        collapses to the latest notice per observance, the
        rest are marked superseded, never replayed."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        profile = self._profile_for(t, cfg)
        today = _local_day(profile, now)
        if t["last_tick_date"] == today.isoformat():
            return self._result(
                t, "", True, "Seasonal tick already ran today.",
                duplicate=True, today=today.isoformat(),
                notices_due=[])
        missed: list[dict[str, Any]] = []
        if t["last_tick_date"]:
            last = date.fromisoformat(t["last_tick_date"])
            gap_start = max(last + timedelta(days=1),
                            today - timedelta(days=14))
            if gap_start < today:
                missed = observances_between(
                    gap_start, today - timedelta(days=1), profile)
            notice_from = _local_ts(profile, last, 0, 0)
        else:
            notice_from = _local_ts(profile, today, 0, 0)
        t["last_tick_date"] = today.isoformat()
        # Group-visible notices only: private personal days
        # never announce to the room (member="" filters them).
        due = [n for n in countdown_schedule(
            tenant, profile, now=notice_from,
            horizon_days=max(2, (today - _local_day(
                profile, notice_from)).days + 2))
            if n["fire_at"] <= now
            and n["dedupe_key"] not in t["notices_emitted"]]
        latest: dict[str, dict[str, Any]] = {}
        for notice in due:  # sorted: later wins per observance
            latest[notice["observance_id"]] = notice
        notices_due = sorted(
            latest.values(), key=lambda n: n["fire_at"])
        superseded = len(due) - len(notices_due)
        for notice in due:
            t["notices_emitted"].append(notice["dedupe_key"])
        t["notices_emitted"] = t["notices_emitted"][-500:]
        t["stats"]["notices_fired"] += len(notices_due)
        live = observance_on(today, profile)
        random_event = roll_random_event(
            tenant, today, profile,
            instance=live[0] if live else None,
            history=t["random_history"])
        hooks = []
        for row in live:
            hooks.append(self._hook(
                t, "observance_live",
                f"🎉 {row['name']} is live today "
                f"({profile['timezone']})", now))
        hooks.append(self._hook(
            t, "random_event_group",
            f"🎲 {random_event['title']} "
            f"({random_event['rarity']})", now))
        for notice in notices_due:
            hooks.append(self._hook(
                t, "countdown_notice", notice["headline"], now))
        lines = [f"🎉 {_human_date(today)} in the living year"]
        for row in live:
            lines.append(f"Live: {row['name']}")
        lines.append(f"🎲 {random_event['title']} "
                     f"({random_event['rarity']})")
        for notice in notices_due[:4]:
            lines.append(notice["headline"])
        if missed:
            lines.append(
                "While you were away: "
                + ", ".join(r["name"] for r in missed[:6]))
        return self._result(
            t, "", True, "\n".join(lines), hooks=hooks,
            today=today.isoformat(), live=live, missed=missed,
            random_event=random_event,
            notices_due=notices_due,
            notices_superseded=superseded)

    def department_brief(self, tenant: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        return {"department": "seasonal",
                "members": len(t["members"]),
                "stats": dict(t["stats"]),
                "tradition_toggles":
                    dict(t["tradition_toggles"]),
                "personal_observances": len(t["personal"]),
                "notices_emitted": len(t["notices_emitted"]),
                "hooks": copy.deepcopy(t["hooks"][-5:])}

    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "", role: str = "member",
                 cfg: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
        args = dict(args or {})
        now = time.time() if now is None else now
        a = str(action or "").strip().lower().lstrip("/")
        a = a.removeprefix("arena:")
        if a.isdigit():
            ids = [x[0] for x in _SEASONAL_ACTIONS]
            idx = int(a) - 1
            if 0 <= idx < len(ids):
                a = ids[idx]
            else:
                t = self._tenant(tenant)
                return self._result(
                    t, "", False,
                    "That number is not on your seasonal menu.",
                    reason="bad_pick")
        for prefix in ("arena_seasonal_", "arena_seasonal",
                       "seasonal_"):
            if a.startswith(prefix):
                a = a[len(prefix):] or "home"
                break
        if a in ("", "home", "status", "seasonal", "today_fest"):
            return self.view(tenant, member, now=now, cfg=cfg)
        if a == "calendar":
            return self.calendar_view(
                tenant, member, year=args.get("year"), now=now,
                cfg=cfg, include_all=bool(args.get("all")))
        if a == "next":
            return self.next_view(tenant, member, now=now, cfg=cfg)
        if a == "join":
            return self.join(
                tenant, member,
                observance_id=str(args.get("observance") or ""),
                name=name, op_id=op_id, now=now, cfg=cfg)
        if a == "random":
            return self.claim_random(
                tenant, member, name=name, op_id=op_id,
                now=now, cfg=cfg)
        if a == "stage":
            return self.stage_view(tenant, member, name=name,
                                   now=now)
        if a == "titles":
            if args.get("equip"):
                return self.equip_title(
                    tenant, member, str(args["equip"]),
                    name=name, now=now)
            return self.titles_view(tenant, member, name=name,
                                    now=now)
        if a == "board":
            return self.board(tenant, member, now=now)
        # wave 57 deep verbs (wired primaries)
        if a == "arc":
            if args.get("advance"):
                return self.advance_arc(
                    tenant, member,
                    observance_id=str(
                        args.get("observance") or ""),
                    chapter_id=str(args.get("chapter") or ""),
                    name=name, op_id=op_id, now=now, cfg=cfg)
            return self.arc_view(
                tenant, member,
                observance_id=str(args.get("observance") or ""),
                now=now, cfg=cfg)
        if a in ("arc_advance", "advance_arc"):
            return self.advance_arc(
                tenant, member,
                observance_id=str(args.get("observance") or ""),
                chapter_id=str(args.get("chapter") or ""),
                name=name, op_id=op_id, now=now, cfg=cfg)
        if a == "combo":
            if args.get("join"):
                return self.join_combo(
                    tenant, member,
                    combo_id=str(args.get("combo") or ""),
                    name=name, op_id=op_id, now=now, cfg=cfg)
            return self.combo_view(tenant, member, now=now,
                                   cfg=cfg)
        if a in ("combo_join", "join_combo"):
            return self.join_combo(
                tenant, member,
                combo_id=str(args.get("combo") or ""),
                name=name, op_id=op_id, now=now, cfg=cfg)
        if a == "personal":
            if args.get("add"):
                return self.register_personal(
                    tenant, member,
                    label=str(args.get("label") or ""),
                    kind=str(args.get("kind") or "birthday"),
                    date_value=str(args.get("date") or ""),
                    visibility=str(
                        args.get("visibility") or "tenant"),
                    show_age=args.get("show_age"),
                    name=name, op_id=op_id, now=now, cfg=cfg)
            if args.get("remove"):
                return self.remove_personal(
                    tenant, member, str(args["remove"]),
                    role=role, op_id=op_id, now=now)
            if args.get("celebrate"):
                return self.celebrate_personal(
                    tenant, member,
                    personal_id=str(
                        args.get("personal") or ""),
                    name=name, op_id=op_id, now=now, cfg=cfg)
            return self.personal_view(tenant, member, now=now,
                                      cfg=cfg)
        if a in ("personal_celebrate", "celebrate_personal"):
            return self.celebrate_personal(
                tenant, member,
                personal_id=str(args.get("personal") or ""),
                name=name, op_id=op_id, now=now, cfg=cfg)
        if a == "economy":
            return self.economy_view(tenant, member, now=now,
                                     cfg=cfg)
        if a == "countdown":
            return self.countdown_view(
                tenant, member,
                horizon_days=int(args.get("horizon") or 45),
                now=now, cfg=cfg)
        if a == "chain":
            if args.get("claim"):
                return self.claim_chain_link(
                    tenant, member, name=name, op_id=op_id,
                    now=now, cfg=cfg)
            return self.chain_view(tenant, member, name=name,
                                   now=now, cfg=cfg)
        if a in ("chain_claim", "claim_chain"):
            return self.claim_chain_link(
                tenant, member, name=name, op_id=op_id,
                now=now, cfg=cfg)
        if a == "traditions":
            if args.get("tradition"):
                return self.set_tradition(
                    tenant, member, str(args["tradition"]),
                    bool(args.get("enabled", True)), role=role,
                    name=name, op_id=op_id, now=now, cfg=cfg)
            return self.traditions_view(tenant, member, now=now,
                                        cfg=cfg)
        if a == "deep":
            view = self.view(tenant, member, now=now, cfg=cfg)
            view["seasonal_deep_menu"] = True
            view["reply"] = (
                "🌌 The deeper living year: festival arc · "
                "combo · personal days · seasonal economy · "
                "countdown · event chain · traditions "
                "(admins toggle).\n" + str(view.get("reply") or ""))
            return view
        if a == "progression":
            return self.progression_proof(
                tenant, member, name=name, now=now)
        if a in ("christmas_eve", "christmas_eve_carnival"):
            proof = christmas_eve_carnival(
                tenant, year=args.get("year"), cfg=cfg, now=now)
            t = self._tenant(tenant)
            return self._result(
                t, "", True, proof["reply"],
                title="🎄 Christmas Eve Carnival",
                theme=proof["event"]["theme"],
                legs=proof["legs"], proof=proof)
        t = self._tenant(tenant)
        return self._result(
            t, "", False,
            "Seasonal verbs: (today) · calendar · next · join · "
            "random · stage · titles · board · christmas_eve · "
            "arc · combo · personal · economy · countdown · "
            "chain · traditions · deep · progression.",
            reason="bad_verb")


# ── Christmas Eve Carnival: the first living proof ──────────────

def christmas_eve_carnival(
        tenant: str, *, year: int | None = None,
        cfg: dict[str, Any] | None = None,
        now: float | None = None,
        grounds: CarnivalGrounds | None = None,
        seasonal: SeasonalGrounds | None = None,
        history: Any = (),
        ) -> dict[str, Any]:
    """Dec 24, tenant-local, as a walkable carnival.

    Composes the Christmas Eve observance (opt-in celebration,
    open to every member), the generated seasonal programme in
    the tenant's hemisphere/climate/theme, and a real carnival
    edition — pass bought, game played, act cheered — on
    unbound fake legs with a conservation audit.  A southern
    tenant gets a long-day summer eve; a tropical tenant a
    dry-season eve; nobody gets imported snow."""
    now = time.time() if now is None else now
    profile = resolve_seasonal_profile(cfg)
    if "christian" not in profile["traditions"]:
        profile = {**profile, "traditions":
                   [*profile["traditions"], "christian"]}
    year = int(year or _local_day(profile, now).year)
    rows = [r for r in observances_in_year(year, profile)
            if r["id"] == "christmas_eve"]
    if not rows:
        raise SeasonalError(
            "Christmas Eve is disabled for this tenant")
    instance = rows[0]
    day = date.fromisoformat(instance["date"])
    event = generate_seasonal_event(
        tenant, instance, profile, history=history)
    opens_at = _local_ts(profile, day, 18, 0)
    carnival_cfg = {"carnival": {"duration_hours": 48,
                                 "slot_hours": 6,
                                 "rest_hours": 24,
                                 "pass_fee": 300,
                                 "sponsor_seed": 8_000,
                                 "base_stake": 100}}
    merged_cfg = {**(cfg or {}), **carnival_cfg}
    grounds = grounds or CarnivalGrounds()
    guest = "christmas-eve-guest"
    legs: list[dict[str, Any]] = []
    grant = grounds.grant(tenant, guest, 100_000,
                          name="Guest Celebrant",
                          op_id=f"christmas-eve-grant-{year}",
                          now=opens_at)
    legs += grant.get("legs") or []
    opened = grounds.open_edition(
        tenant, now=opens_at, cfg=merged_cfg,
        op_id=f"christmas-eve-open-{year}")
    legs += opened.get("legs") or []
    carnival = opened["carnival"]
    bought = grounds.buy_pass(
        tenant, guest, name="Guest Celebrant",
        op_id=f"christmas-eve-pass-{year}", now=opens_at,
        cfg=merged_cfg)
    legs += bought.get("legs") or []
    played = grounds.play_game(
        tenant, guest, carnival["games"][0]["id"], "steady",
        op_id=f"christmas-eve-play-{year}", now=opens_at)
    legs += played.get("legs") or []
    cheered = grounds.cheer(
        tenant, guest, carnival["shows"][0]["id"],
        op_id=f"christmas-eve-cheer-{year}", now=opens_at)
    legs += cheered.get("legs") or []
    seasonal = seasonal or SeasonalGrounds()
    joined = seasonal.join(
        tenant, guest, observance_id="christmas_eve",
        name="Guest Celebrant",
        op_id=f"christmas-eve-join-{year}", now=opens_at,
        cfg={**(cfg or {}),
             "seasonal": {**((cfg or {}).get("seasonal") or {}),
                          "traditions": profile["traditions"]}})
    legs += joined.get("legs") or []
    rng = _rng("christmas-eve-overlay", tenant, year)
    overlay = {
        "stalls": [{**stall, "seasonal_motif":
                    rng.choice(event["motifs"])}
                   for stall in carnival["stalls"]],
        "games": [{**game, "seasonal_motif":
                   rng.choice(event["motifs"])}
                  for game in carnival["games"]],
        "shows": [{**show, "seasonal_motif":
                   rng.choice(event["motifs"])}
                  for show in carnival["shows"]
                  if show["slot"] == carnival.get("slot", 0)],
    }
    menu = seasonal_menu(f"🎄 {event['name']}", event["body"])
    surfaces = render_seasonal_surfaces(menu, theme=event["theme"])
    reply = (
        f"🎄 {event['greeting']}! {event['name']} opens "
        f"{_human_date(day)} at 18:00 {profile['timezone']} "
        f"({instance['season']}, {profile['hemisphere']} "
        f"hemisphere, {event['theme']['display']}). "
        f"Carnival: {event['name']} Carnival at "
        f"{carnival['venue']['district']} — "
        f"{len(carnival['stalls'])} stalls, "
        f"{len(carnival['games'])} games, "
        f"{len(overlay['shows'])} acts this slot. "
        f"Pass bought, game played, act cheered; "
        f"all legs fake until the canonical ledger is bound.")
    return {
        "ok": True, "reply": redact_phones(reply),
        "tenant": tenant, "year": year, "profile": profile,
        "instance": instance, "event": event,
        "opens_at": opens_at, "opens_local":
            f"{day.isoformat()} 18:00 {profile['timezone']}",
        "carnival": carnival, "overlay": overlay,
        "carnival_display_name": f"{event['name']} Carnival",
        "pass": {"ok": bought["ok"]},
        "played": {"ok": played["ok"],
                   "reply": played["reply"]},
        "cheered": {"ok": cheered["ok"],
                    "reply": cheered["reply"]},
        "joined": {"ok": joined["ok"],
                   "points_granted": joined.get("points_granted"),
                   "me": joined.get("me")},
        "legs": legs,
        "all_legs_fake": all(leg.get("fake") for leg in legs)
            and bool(legs),
        "conservation": grounds.audit_conservation(),
        "surfaces": surfaces,
        "carnival_surfaces": {
            "whatsapp": opened.get("whatsapp"),
            "telegram": opened.get("telegram"),
            "numbered": opened.get("numbered")},
        "fake_legs": True,
    }


# ── integrator surface ──────────────────────────────────────────

def catalog_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "what": c["blurb"],
             "usage": f"/{c['name']} {c['args']}".strip(),
             "example": f"/{c['name']}", "group": "seasonal"}
            for c in SEASONAL_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "arity": (0, None),
             # traditions: view is public, the toggle itself
             # is room-admin law inside the grounds
             "admin": bool(c.get("admin")), "public": True,
             "help": {"what": c["blurb"],
                      "usage": f"/{c['name']} {c['args']}".strip(),
                      "example": f"/{c['name']}",
                      "related": ["arena_seasonal"]}}
            for c in SEASONAL_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    cells = []
    for intent in SEASONAL_COMMAND_INTENTS:
        for surface in ("wa-whatsmeow", "wa-cloud", "telegram",
                        "discord", "web", "numbered"):
            cells.append({
                "command": intent["name"], "surface": surface,
                "status": "works" if surface == "numbered"
                else "degraded",
                "note": "rendered from one menu model, live "
                        "tap not probed"
                        if surface != "numbered"
                        else "numbered fallback always works"})
    return cells


def seasonal_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "intents": declared_seasonal_commands(),
            # wave 57 deep layer: wired primaries (also in
            # catalog/control/parity above via the merged
            # SEASONAL_COMMAND_INTENTS); kept named so the
            # deep surface stays auditable as its own set.
            "deep_intents": declared_seasonal_deep_commands(),
            "deep_api": [
                "generate_festival_arc", "observance_combos",
                "combo_on", "personal_observances",
                "seasonal_economy_packet", "seasonal_price",
                "countdown_schedule", "roll_random_chain",
                "SeasonalGrounds.arc_view/advance_arc",
                "SeasonalGrounds.combo_view/join_combo",
                "SeasonalGrounds.register_personal/"
                "remove_personal/personal_view/"
                "celebrate_personal",
                "SeasonalGrounds.traditions_view/set_tradition",
                "SeasonalGrounds.economy_view/countdown_view",
                "SeasonalGrounds.chain_view/claim_chain_link",
                "SeasonalGrounds.progression_proof"],
            "economy_seam": "seasonal_economy_packet(tenant, "
                            "day, profile) -> market_price_mult "
                            "per category (apply via "
                            "seasonal_price), guild_bonus_bps "
                            "(<=1500), clamped effects; expires "
                            "tenant-local midnight; fake legs",
            "grounds_factory": SeasonalGrounds,
            "fake_legs": "seasonal reward legs are pure + fake; "
                         "integrator posts them through the "
                         "canonical group ledger exactly once "
                         "by op_id",
            "note": "Integrator wires: binding/control/parity/"
                    "WA+TG+Discord+web routes arena_seasonal* + "
                    "arena_christmas_eve and arena:seasonal_* / "
                    "arena:christmas_eve buttons, one persisted "
                    "SeasonalGrounds per arena store, tick beside "
                    "department ticks (tenant-local day), tenant "
                    "cfg locale/timezone/traditions/overrides/"
                    "custom observances, record_action feeds "
                    "from carnival/gifts/quests/board, hooks "
                    "into living news, legs[] on every result. "
                    "Wave 57: deep_intents "
                    "(arena_seasonal_arc/combo/personal/economy/"
                    "countdown/chain/traditions) wired through "
                    "binding/departments/control/parity/WA+TG "
                    "routes + registry census, admin role "
                    "passed through for tradition toggles; "
                    "economy packet feeding markets/guilds and "
                    "tick notices_due hook publishing remain "
                    "the named seams."}


def audit_seasonal(grounds: SeasonalGrounds | None = None
                   ) -> dict[str, Any]:
    grounds = grounds or SeasonalGrounds()
    catalog = observance_catalog()
    return {
        "observances": len(catalog),
        "traditions": sorted({r["tradition"] for r in catalog}),
        "calendars": sorted({r["calendar"] for r in catalog}),
        "regions_covered": len({
            region for r in catalog
            if r["regions"] != "*" for region in r["regions"]}),
        "commands": len(SEASONAL_COMMAND_INTENTS),
        "deep_commands": len(SEASONAL_DEEP_COMMAND_INTENTS),
        "personal_kinds": list(PERSONAL_KINDS),
        "market_categories": list(MARKET_CATEGORIES),
        "countdown_offsets": list(COUNTDOWN_OFFSETS),
        "surfaces": list(SURFACES),
        "themes": list(THEME_NAMES),
        "stages": len(STAGE_LADDER),
        "title_steps": len(TITLE_CHAIN),
        "hidden_achievements": len(_HIDDEN_ACHIEVEMENTS),
        "random_kinds": len(_RANDOM_KINDS),
        "rarities": [r[0] for r in _RARITIES],
        "tenants": len(grounds.state["tenants"]),
        "fake_legs": True,
    }
