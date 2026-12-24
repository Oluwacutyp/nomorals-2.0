"""Arena world department: geography, travel, passes, council.

Wave 29 (builder G).  Empire's complete surface (video frames
v1-v7) shows systems waves 26-28 named but never built: citizens
*assigned to one of 6 Nigerian states* on registration, a Council
of Six Flames whose elders survive the season restart and issue
executive jail decrees under a quota (Ascended Sovereign =
unlimited) recorded in a public council ledger with bail and
governor pardon, Kingmakers/Rich List wealth graduation with singular
titles (The Warden of Eko, The Herald, The Broker, The Architect),
and a pass economy (free tier = 35 shifts/day + level cap 10;
``.pass buy`` = 700 shifts, +50 per extra pass, executive jobs).
Passport/visa existed only as daytime stamps: nobody could
actually *travel*, live anywhere, overstay, or be exiled.

This module is that department, standalone and global:

* **Geography as data.**  Countries -> states/regions -> districts,
  with epithets, capitals, modifiers (work/rent/tax/danger), entry
  rules and aliases.  The Empire six-state Nigeria is ONE preset
  (``empire_six``); ``global`` ships the frame's land countries
  (UK/USA/Dubai/Ghana/Kenya/...); a tenant may define its own
  places wholesale.  Nothing is hardcoded to Nigeria.
* **Residence + travel.**  Balanced state assignment on register
  (least-populated, deterministic tiebreak), chosen home,
  relocation with cooldown/fee, passport issue/renew/expedite,
  visas (tourist/work/residence, single/multiple entry, overstay
  fines), travel between regions (free movement at home) and
  countries (passport + visa + fare, pass discounts), travel bans,
  jail gates, full travel history.
* **Pass tiers.**  free/plus/executive/overlord/ascended_sovereign
  with shift limits, level caps, pay/rent bonuses, fee discounts,
  club/visa/travel perks, stacking (+50 shifts per extra pass,
  frame-accurate), upgrade/renew/gift/expiry, and pure gate helpers
  (``shift_gate``/``level_cap``) the work engine consults.
* **Council of Flames.**  Elder pool -> six flame seats ->
  ascended sovereign; singular + stackable titles with hierarchy
  ranks; decree quotas per rank per local day (sovereign
  unlimited); decrees (jail/fine/travel-ban/visa-revoke/exile/
  pardon/amnesty/title) applied to real member state, bail paid
  by self or ally in flames or sparks, governor/council pardon,
  public council ledger.  Kingmaker graduation at a configurable
  net-worth threshold + Rich List ranking.  Season reset that keeps
  elders/flames/kingmakers active (frame rule) and re-registers
  everyone else.
* **Multi-tenant buttons, exactly once.**  Menu sessions are bound
  to (tenant, member, expiry); a tap payload names the session, so
  a button minted in one room/member cannot fire in another, each
  action fires once per session, and a redelivered tap (same
  ``op_id`` = platform message id) replays the receipt.  WA
  buttons/list, TG keyboard and numbered fallback render from one
  model, like ``menus.py``.
* **Money stays canonical.**  Fares/fees/passes/bail debit through
  an injected callable; :func:`economy_hooks` adapts the canonical
  ``GroupEconomy`` (treasury contribution / wager credit, op_id
  deduped).  With no hooks, an internal purse keeps the department
  operable standalone (tests, DM tenants) — never a second ledger
  when the integrator wires the real one.  Flames are prestige
  points (decree/bail currency in the frames), not money.

State is one file per tenant (``world.json`` beside ``arena.json``),
flock-serialized, receipt-idempotent.  No network.  See
docs/WAVE29_AUDIT.md for the infrastructure gap audit.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..community.department import safe_group_stem
from ..community.group_economy import canonical_member_key
from ..community.tenancy import tenant_id_of

__all__ = [
    "World", "WorldError", "PLACES_PRESETS", "PASS_TIERS",
    "TITLE_CATALOG", "RANKS", "WORLD_COMMANDS", "INFRA_AUDIT",
    "build_places", "pass_perks", "shift_gate", "level_cap",
    "economy_hooks", "dispatch_text",
]

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host
    fcntl = None  # type: ignore[assignment]

_DATA_DIR = Path.home() / ".devon" / "arena"
_DAY = 86400.0


class WorldError(RuntimeError):
    """Malformed world call (bad tenant/preset/places)."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason, self.extra = reason, extra


def _slug(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


# ── geography ────────────────────────────────────────────────────
# Place: id, name, kind country|state|region|district, parent,
# epithet, capital, aliases, visa_required (entry from abroad),
# fare (base sparks from another country / region), modifiers.

def _p(pid, name, kind, parent="", epithet="", capital=False,
       aliases=(), visa=False, fare=0, work=1.0, rent=1.0,
       tax=0.0, danger=0):
    return {"id": pid, "name": name, "kind": kind, "parent": parent,
            "epithet": epithet, "capital": capital,
            "aliases": list(aliases), "visa_required": visa,
            "fare": fare, "work_mult": work, "rent_mult": rent,
            "tax_delta_pct": tax, "danger": danger}


_SIX = [
    _p("nigeria", "Nigeria", "country", fare=0),
    _p("lagos", "Lagos State", "state", "nigeria", "Eko",
       aliases=("eko", "lagos"), fare=120, work=1.2, rent=1.6,
       danger=3),
    _p("mainland", "Mainland", "district", "lagos", fare=20),
    _p("vi", "Victoria Island", "district", "lagos", "VI",
       aliases=("victoria island", "vi"), fare=40, rent=2.2),
    _p("eko_atlantic", "Eko Atlantic", "district", "lagos",
       aliases=("eko",), fare=60, rent=2.6),
    _p("ikeja", "Ikeja GRA", "district", "lagos", fare=25),
    _p("lekki", "Lekki Phase 1", "district", "lagos", fare=35,
       rent=1.9),
    _p("abuja", "Abuja FCT", "state", "nigeria", "Maitama",
       capital=True, aliases=("abuja", "fct"), fare=150, work=1.1,
       rent=1.5, danger=1),
    _p("enugu", "Enugu State", "state", "nigeria",
       "Coal City Highlands", aliases=("enugu",), fare=100,
       danger=1),
    _p("kano", "Kano State", "state", "nigeria", "Centre of Commerce",
       aliases=("kano",), fare=110, work=1.05, danger=2),
    _p("rivers", "Rivers State", "state", "nigeria", "Port Harcourt",
       aliases=("ph", "port harcourt", "rivers"), fare=130,
       work=1.15, danger=3),
    _p("oyo", "Oyo State", "state", "nigeria", "Ibadan",
       aliases=("ibadan", "oyo"), fare=90, danger=1),
]

_GLOBAL_EXTRA = [
    _p("ghana", "Ghana", "country", visa=True, fare=400),
    _p("accra", "Accra", "region", "ghana", capital=True, fare=60),
    _p("kenya", "Kenya", "country", visa=True, fare=700),
    _p("nairobi", "Nairobi", "region", "kenya", capital=True, fare=60),
    _p("south_africa", "South Africa", "country", visa=True, fare=900,
       aliases=("southafrica",)),
    _p("joburg", "Johannesburg", "region", "south_africa",
       aliases=("joburg",), fare=70, work=1.2),
    _p("egypt", "Egypt", "country", visa=True, fare=800),
    _p("cairo", "Cairo", "region", "egypt", capital=True, fare=60),
    _p("morocco", "Morocco", "country", visa=True, fare=850),
    _p("casablanca", "Casablanca", "region", "morocco", fare=60),
    _p("togo", "Togo", "country", visa=True, fare=300),
    _p("lome", "Lome", "region", "togo", capital=True, fare=40),
    _p("gambia", "Gambia", "country", visa=True, fare=450),
    _p("banjul", "Banjul", "region", "gambia", capital=True, fare=40),
    _p("rwanda", "Rwanda", "country", visa=True, fare=650),
    _p("kigali", "Kigali", "region", "rwanda", capital=True, fare=50),
    _p("benin", "Benin Republic", "country", visa=True, fare=280,
       aliases=("benin",)),
    _p("cotonou", "Cotonou", "region", "benin", fare=40),
    _p("uae", "UAE", "country", visa=True, fare=1600,
       aliases=("dubai", "emirates")),
    _p("dubai_marina", "Dubai Marina", "region", "uae",
       aliases=("dubai", "marina"), fare=120, rent=2.4, work=1.3),
    _p("uk", "United Kingdom", "country", visa=True, fare=2200,
       aliases=("uk", "britain")),
    _p("london", "London", "region", "uk", capital=True, fare=100,
       rent=2.5, work=1.35),
    _p("usa", "United States", "country", visa=True, fare=3000,
       aliases=("usa", "america")),
    _p("new_york", "New York", "region", "usa", aliases=("nyc",),
       fare=120, rent=2.8, work=1.4),
    _p("canada", "Canada", "country", visa=True, fare=2800),
    _p("toronto", "Toronto", "region", "canada", fare=100, work=1.3),
    _p("japan", "Japan", "country", visa=True, fare=3200),
    _p("tokyo", "Tokyo", "region", "japan", capital=True, fare=110,
       rent=2.4, work=1.35),
    _p("hong_kong", "Hong Kong", "country", visa=True, fare=2900,
       aliases=("hongkong",)),
    _p("singapore", "Singapore", "country", visa=True, fare=2700),
    _p("monaco", "Monaco", "country", visa=True, fare=2600,
       rent=3.5),
    _p("russia", "Russia", "country", visa=True, fare=2100),
    _p("moscow", "Moscow", "region", "russia", capital=True, fare=90),
]

PLACES_PRESETS: dict[str, list[dict[str, Any]]] = {
    # The frame preset: registration places you in one of 6 states.
    "empire_six": _SIX,
    # Six states + every country the frame land market names.
    "global": _SIX + _GLOBAL_EXTRA,
    "generic": [
        _p("homeland", "Homeland", "country"),
        _p("north", "North", "region", "homeland", fare=50),
        _p("south", "South", "region", "homeland", fare=50),
        _p("east", "East", "region", "homeland", fare=50),
        _p("west", "West", "region", "homeland", fare=50),
        _p("abroad", "Abroad", "country", visa=True, fare=500),
        _p("port_city", "Port City", "region", "abroad", fare=60),
    ],
}


def build_places(preset: str = "global",
                 custom: list[dict[str, Any]] | None = None,
                 ) -> dict[str, dict[str, Any]]:
    """Validate + index a place set.  Custom places replace the
    preset wholesale (tenant sovereignty); parents must exist,
    ids unique, at least one country and one state/region."""
    if preset == "septorch_six":  # pre-rename places preset
        preset = "empire_six"
    raw = custom if custom is not None else PLACES_PRESETS.get(preset)
    if raw is None:
        raise WorldError(f"unknown places preset: {preset!r} "
                         f"(have {sorted(PLACES_PRESETS)})")
    places: dict[str, dict[str, Any]] = {}
    for entry in raw:
        place = {**_p("", "", "region"), **copy.deepcopy(entry)}
        place["id"] = _slug(place.get("id") or place.get("name"))
        if not place["id"] or not str(place.get("name") or "").strip():
            raise WorldError(f"place needs id+name: {entry!r}")
        if place["id"] in places:
            raise WorldError(f"duplicate place id: {place['id']}")
        if place["kind"] not in ("country", "state", "region",
                                 "district"):
            raise WorldError(f"bad place kind: {place['kind']}")
        places[place["id"]] = place
    for place in places.values():
        parent = place.get("parent") or ""
        if place["kind"] == "country":
            if parent:
                raise WorldError(f"country {place['id']} has parent")
        elif parent not in places:
            raise WorldError(f"place {place['id']} parent {parent!r} "
                             "missing")
    if not any(p["kind"] == "country" for p in places.values()) or \
            not any(p["kind"] in ("state", "region")
                    for p in places.values()):
        raise WorldError("places need a country and a state/region")
    return places


def _country_of(places: dict[str, Any], place_id: str) -> str:
    seen = set()
    cur = places.get(place_id) or {}
    while cur and cur.get("kind") != "country" and cur["id"] not in seen:
        seen.add(cur["id"])
        cur = places.get(cur.get("parent") or "") or {}
    return cur.get("id", "")


def _resolve_place(places: dict[str, Any], text: Any) -> str | None:
    want = _slug(text)
    if want in places:
        return want
    for place in places.values():
        names = {_slug(place["name"]), _slug(place.get("epithet"))}
        names |= {_slug(a) for a in place.get("aliases") or []}
        if want in names:
            return place["id"]
    # prefix / substring, unambiguous only
    hits = [p["id"] for p in places.values()
            if _slug(p["name"]).startswith(want) and want]
    return hits[0] if len(hits) == 1 else None


# ── pass tiers ───────────────────────────────────────────────────
# Frame anchors: free = 35 shifts/day, level cap 10; a bought pass
# = 700 shifts (+50 per extra pass), executive jobs (tier 5-6).
PASS_TIERS: dict[str, dict[str, Any]] = {
    "free": {"name": "Free", "price": 0, "days": 0, "rank": 0,
             "shift_limit": 35, "level_cap": 10, "pay_bonus_pct": 0,
             "rent_bonus_pct": 0, "market_fee_discount_pct": 0,
             "visa_fee_discount_pct": 0, "travel_discount_pct": 0,
             "club_free": False, "decree_quota_bonus": 0,
             "job_tier_max": 4, "queue_priority": 0},
    "plus": {"name": "Plus Pass", "price": 2500, "days": 30,
             "rank": 1, "shift_limit": 120, "level_cap": 25,
             "pay_bonus_pct": 10, "rent_bonus_pct": 5,
             "market_fee_discount_pct": 10,
             "visa_fee_discount_pct": 25, "travel_discount_pct": 10,
             "club_free": False, "decree_quota_bonus": 0,
             "job_tier_max": 5, "queue_priority": 1},
    "executive": {"name": "Executive Pass", "price": 9000,
                  "days": 30, "rank": 2, "shift_limit": 350,
                  "level_cap": 50, "pay_bonus_pct": 25,
                  "rent_bonus_pct": 15,
                  "market_fee_discount_pct": 25,
                  "visa_fee_discount_pct": 50,
                  "travel_discount_pct": 25, "club_free": True,
                  "decree_quota_bonus": 1, "job_tier_max": 6,
                  "queue_priority": 2},
    "overlord": {"name": "Overlord Pass", "price": 25000, "days": 30,
                 "rank": 3, "shift_limit": 700, "level_cap": 100,
                 "pay_bonus_pct": 50, "rent_bonus_pct": 30,
                 "market_fee_discount_pct": 50,
                 "visa_fee_discount_pct": 100,
                 "travel_discount_pct": 50, "club_free": True,
                 "decree_quota_bonus": 2, "job_tier_max": 7,
                 "queue_priority": 3},
    "ascended_sovereign": {
        "name": "Ascended Sovereign", "price": 100000, "days": 30,
        "rank": 4, "shift_limit": None, "level_cap": None,
        "pay_bonus_pct": 100, "rent_bonus_pct": 50,
        "market_fee_discount_pct": 75, "visa_fee_discount_pct": 100,
        "travel_discount_pct": 75, "club_free": True,
        "decree_quota_bonus": 0, "job_tier_max": 7,
        "queue_priority": 4},
}
_EXTRA_PASS_SHIFTS = 50        # frame: +50 per extra Pass
_EXTRA_PASS_PAY = 0            # pay bonus comes from tier, not stack


def pass_perks(record: dict[str, Any] | None,
               now: float) -> dict[str, Any]:
    """Effective perks for a member record at ``now`` (pure).
    Expired/absent pass = free tier.  Stacked extra passes add
    +50 shifts each on top of the tier limit."""
    held = (record or {}).get("pass") or {}
    tier = str(held.get("tier") or "free")
    if tier not in PASS_TIERS or \
            float(held.get("expires_at") or 0) <= now:
        tier, held = "free", {}
    perks = dict(PASS_TIERS[tier])
    perks["tier"] = tier
    perks["expires_at"] = float(held.get("expires_at") or 0)
    perks["stacks"] = int(held.get("stacks") or 0)
    if perks["shift_limit"] is not None and perks["stacks"]:
        perks["shift_limit"] += _EXTRA_PASS_SHIFTS * perks["stacks"]
    return perks


def shift_gate(record: dict[str, Any] | None, used_today: int,
               now: float) -> dict[str, Any]:
    """May this member work another shift today?  The work engine
    consults this instead of a hardcoded cap."""
    perks = pass_perks(record, now)
    limit = perks["shift_limit"]
    return {"allowed": limit is None or used_today < limit,
            "used": int(used_today), "limit": limit,
            "left": None if limit is None
            else max(0, limit - int(used_today)),
            "tier": perks["tier"]}


def level_cap(record: dict[str, Any] | None, now: float) -> int | None:
    return pass_perks(record, now)["level_cap"]


# ── titles / hierarchy ───────────────────────────────────────────
RANKS = {"citizen": 0, "titled": 1, "elder": 2, "flame": 3,
         "ascended_sovereign": 4}
#: singular titles have exactly one holder per tenant (frame:
#: The Warden of Eko, The Herald, The Broker, The Architect).
TITLE_CATALOG: dict[str, dict[str, Any]] = {
    "warden": {"name": "The Warden", "singular": True, "rank": 1,
               "scoped": True},   # The Warden of <place>
    "herald": {"name": "The Herald", "singular": True, "rank": 1},
    "broker": {"name": "The Broker", "singular": True, "rank": 1},
    "architect": {"name": "The Architect", "singular": True,
                  "rank": 1, "note": "system oversight"},
    "kingmaker": {"name": "Kingmaker", "singular": False, "rank": 1},
    "elder": {"name": "Elder of the Six Flames", "singular": False,
              "rank": 2},
    "flame": {"name": "Flame of the Council", "singular": False,
              "rank": 3},
    "ascended_sovereign": {"name": "Ascended Sovereign",
                           "singular": True, "rank": 4},
    "overlord": {"name": "Pass Overlord", "singular": False,
                 "rank": 1},
}
#: decrees per local day by council rank; None = unlimited (frame:
#: "Council Quota: Ascended Sovereign (Unlimited)").
DECREE_QUOTAS = {"elder": 1, "flame": 3, "ascended_sovereign": None}
DECREE_KINDS = ("jail", "fine", "travel_ban", "visa_revoke", "exile",
                "pardon", "amnesty", "title")

WORLD_COMMANDS: tuple[dict[str, Any], ...] = tuple(
    {"name": f"arena_{verb}", "verb": verb, "args": args,
     "blurb": blurb, "department": "arena.world"}
    for verb, args, blurb in (
        ("world", "", "Your place, pass, titles, council rank"),
        ("register_world", "[state]", "Register; assigned a state"),
        ("travel", "<place>", "Travel between regions/countries"),
        ("relocate", "<place>", "Move your home region"),
        ("passport2", "", "Passport issue/renew/status"),
        ("visa2", "<country> [type]", "Visa application"),
        ("pass", "buy [tier]|gift <member> [tier]|status",
         "Pass tiers: shifts, level cap, perks"),
        ("council", "ledger|seats", "Council of Six Flames"),
        ("decree", "<kind> <member> [value]", "Council decree"),
        ("bail", "[member]", "Pay bail (self or ally)"),
        ("kingmakers", "", "Kingmakers + Rich List ranking"),
        ("titles", "[member]", "Titles + hierarchy"),
    ))

#: Infrastructure gap audit rows (docs/WAVE29_AUDIT.md mirrors this;
#: evidence = grep over nomorals/ at wave-29 base b99ad77f).
INFRA_AUDIT: tuple[dict[str, str], ...] = tuple(
    {"system": s, "empire": sep, "existing": ex, "verdict": v,
     "evidence": ev}
    for s, sep, ex, v, ev in (
        ("Buttons/menus", "WA quick actions everywhere",
         "menus.py WA/TG/numbered + bound ix: taps, 43 primaries",
         "existing", "arena/menus.py render_whatsapp/telegram"),
        ("Wallet/bank/deposit", "pocket + vault, deposit all",
         "GroupEconomy canonical ledger + arena clean/dirty",
         "existing", "community/group_economy.py (2403 lines)"),
        ("Work/jobs/shifts", "35 free / 700 pass shifts, tiers",
         "7-job ladder, cooldowns, daily caps; NO shift limit",
         "behind->rebuilt", "grep shift.*limit arena=0 files"),
        ("Pass tiers", ".pass buy, free lvl cap 10, executive",
         "club pass_until only; no tiers/perks",
         "missing->rebuilt", "grep pass_buy|executive arena=0"),
        ("States/assignment", "6 Nigerian states on .register",
         "flat cfg regions list, self-chosen citizen region",
         "behind->rebuilt", "config.py regions=[Lagos,Abuja..] x4"),
        ("Passport/visa", "travel papers (implied by forex/land)",
         "daytime stamps + destinations; no travel at all",
         "behind->rebuilt", "grep travel arena=0 (1 theme label)"),
        ("Council/Flames/Elders", "Six Flames, quotas, ledger",
         "president/governors/referendum; council = office holders",
         "behind->rebuilt", "grep kingmaker|flame|decree arena=0"),
        ("Kingmakers/Rich List/titles", "56+ graduates, singular titles",
         "leaderboard scores only",
         "missing->rebuilt", "grep kingmaker|rich_list all=0 files"),
        ("Season restart", "fresh restart, elders exempt",
         "season archive/rewards; no re-registration/exemption",
         "behind->rebuilt", "engine.py _close_season"),
        ("Land/plots/build", "global districts, build types, rent",
         "group_real_estate districts/auctions/mortgages (not arena)",
         "elsewhere-not-composed",
         "community/group_real_estate.py (1724 lines)"),
        ("Clash/bodyguard/militia", "citizen clash, guards, PMC",
         "group_conflict gear/gangs/wars/bunker (not arena)",
         "elsewhere-not-composed",
         "community/group_conflict.py (3524 lines)"),
        ("Bunker/safe/offshore", "fallout bunker, safe, offshore wire",
         "bunker in conflict+runtime; offshore absent",
         "behind", "grep offshore all=0; bunker all=8 files"),
        ("Boss/quest/scamhunt", "boss HP, starter quest, scamhunt",
         "living events/NPCs; no boss/quest chain in arena",
         "behind", "grep scamhunt all=0; quest arena=0"),
        ("Casino odds/slots/crash", ".odds, slots, crash windows",
         "games elsewhere; arena markets only",
         "elsewhere-not-composed", "grep slots arena=1, all=175"),
        ("Support tickets", ".support, ticket ids, AI queue",
         "commerce/support.py business tickets, not arena",
         "elsewhere-not-composed", "commerce/support.py"),
        ("Elections/gov", ".gov governor, .pres president",
         "elections/terms/recall/referendum/pardon/tax",
         "existing", "engine.py governance section"),
        ("Markets/forex/stocks", "TORCH/BTCX/GOLD/NGFX cycles",
         "6 assets, seeded prices, passport forex gate",
         "existing", "engine.py markets; config ASSETS"),
        ("Board/heist/hustle/club", "roll, heists, bottles, spray",
         "full arena implementations waves 26-28",
         "existing", "engine.py + board.py"),
        ("Living world", "traffic/boss/news events",
         "generative events + NPC factions (wave 27)",
         "existing", "arena/living.py, events.py"),
        ("Tick/notify/parity", "always-on bot",
         "tick jobs, ledger notify, WA/TG parity (wave 28)",
         "existing", "arena/binding.py, scheduling.py"),
    ))


def economy_hooks(economy: Any) -> dict[str, Callable[..., Any]]:
    """Adapt canonical GroupEconomy to world debit/credit/balance.
    Debits land in the treasury; credits are wager-credit payouts;
    both carry op_id so the ledger dedupes retries."""
    def debit(tenant, member, amount, op_id, reason):
        if not economy.is_verified(tenant, member):
            economy.verify_member(tenant, member)
        return bool(economy.contribute_treasury(
            tenant, member, int(amount), op_id=op_id))

    def credit(tenant, member, amount, op_id, reason):
        if not economy.is_verified(tenant, member):
            economy.verify_member(tenant, member)
        return economy.wager_credit(
            tenant, member, int(amount), reason, ref="arena:world",
            op_id=op_id) is not None

    return {"debit": debit, "credit": credit,
            "balance": lambda t, m: int(economy.balance(t, m))}


def _member_record() -> dict[str, Any]:
    return {"registered": False, "home": "", "current": "",
            "citizenship": "", "passport": None, "visas": {},
            "pass": None, "titles": [], "flames": 0, "purse": 0,
            "jailed_until": 0.0, "bail": None,
            "travel_ban_until": 0.0, "fine_owed": 0,
            "relocated_at": 0.0, "arrived_at": 0.0,
            "stay_until": 0.0, "travel_history": [],
            "net_worth": 0, "kingmaker_since": 0.0,
            "decrees": {"date": "", "used": 0}, "menu": None}


def _empty_state() -> dict[str, Any]:
    return {"config": {}, "members": {}, "council": {"seats": {},
            "elders": []}, "ledger": [], "receipts": {},
            "audit": [], "season": 1, "counters": {}}


_DEFAULTS = {
    "preset": "global", "places": None, "council_seats": 6,
    "council_name": "Council of Six Flames",
    "welcome_bonus": 2500, "passport_fee": 200,
    "passport_days": 180, "visa_fee": 800, "visa_days": 30,
    "relocate_fee": 300, "relocate_cooldown_days": 7,
    "kingmaker_threshold": 3578129, "bail_flames": 100000,
    "pass_prices": {}, "timezone": "UTC",
}


class World:
    """Geography/travel/pass/council department, per tenant."""

    def __init__(self, data_dir: Path | str | None = None, *,
                 debit: Callable[..., Any] | None = None,
                 credit: Callable[..., Any] | None = None,
                 balance: Callable[..., Any] | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR
        self._debit, self._credit, self._balance = debit, credit, balance
        self._lock = threading.RLock()

    # ── store / exactly-once ─────────────────────────────────────
    def _path(self, tenant: str) -> Path:
        return self.data_dir / safe_group_stem(tenant) / "world.json"

    def _load(self, tenant: str) -> dict[str, Any]:
        path = self._path(tenant)
        if not path.exists():
            return _empty_state()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WorldError(f"world state unreadable {tenant}: {exc}")
        state = _empty_state()
        if isinstance(data, dict):
            state.update(data)
        return state

    def _save(self, tenant: str, state: dict[str, Any]) -> None:
        state["tenant"] = tenant
        path = self._path(tenant)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)

    def _run(self, tenant, op_id, now, fn):
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        base_op = str(op_id or uuid.uuid4().hex)
        with self._lock:
            lock_path = self._path(tenant).parent / "world.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a+", encoding="utf-8") as fh:
                if fcntl is not None:
                    fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    state = self._load(tenant)
                    if op_id and op_id in state["receipts"]:
                        replay = copy.deepcopy(state["receipts"][op_id])
                        replay["duplicate"] = True
                        return replay
                    try:
                        result = fn(state, self._cfg(state), moment,
                                    base_op)
                    except _Refuse as refuse:
                        result = {"ok": False, "reason": refuse.reason,
                                  **refuse.extra}
                    result.setdefault("ok", True)
                    if op_id:
                        state["receipts"][op_id] = copy.deepcopy(result)
                        while len(state["receipts"]) > 2000:
                            state["receipts"].pop(
                                next(iter(state["receipts"])))
                    self._save(tenant, state)
                    return result
                finally:
                    if fcntl is not None:
                        fcntl.flock(fh, fcntl.LOCK_UN)

    def _read(self, tenant, now, fn):
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._load(tenant)
            try:
                return fn(state, self._cfg(state), moment)
            except _Refuse as refuse:
                return {"ok": False, "reason": refuse.reason,
                        **refuse.extra}

    @staticmethod
    def _cfg(state) -> dict[str, Any]:
        cfg = {**_DEFAULTS, **(state.get("config") or {})}
        cfg["_places"] = build_places(cfg["preset"], cfg["places"])
        return cfg

    def configure(self, tenant, patch: dict[str, Any], *,
                  role: str = "group_admin", now=None,
                  op_id="") -> dict[str, Any]:
        """Tenant-admin config: preset/custom places, seats, fees,
        thresholds, pass prices.  System owner is not a tenant
        principal (same law as arena configure)."""
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin"):
                raise _Refuse("not_admin", role=role)
            unknown = set(patch) - set(_DEFAULTS)
            if unknown:
                raise _Refuse("bad_config",
                              detail=f"unknown keys {sorted(unknown)}")
            merged = {**state["config"], **copy.deepcopy(patch)}
            build_places(merged.get("preset", "global"),
                         merged.get("places"))  # validate before save
            state["config"] = merged
            self._audit(state, "configure", "", str(sorted(patch)),
                        moment)
            return {"ok": True, "config": {k: v for k, v in
                    self._cfg(state).items()
                    if not k.startswith("_")}}
        return self._run(tenant, op_id, now, fn)

    # ── helpers ──────────────────────────────────────────────────
    @staticmethod
    def _audit(state, kind, actor, detail, now):
        state["audit"].append({"kind": kind, "actor": actor,
                               "detail": str(detail)[:300],
                               "at": now})
        state["audit"] = state["audit"][-1000:]

    @staticmethod
    def _member(state, member) -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key:
            raise _Refuse("bad_member")
        record = state["members"].setdefault(key, _member_record())
        for field_name, default in _member_record().items():
            record.setdefault(field_name, copy.deepcopy(default))
        return key, record

    def _pay(self, tenant, key, record, amount, op, reason):
        amount = int(amount)
        if amount <= 0:
            return
        if self._debit is not None:
            if not self._debit(tenant, key, amount, op, reason):
                raise _Refuse("funds", amount=amount)
        elif int(record["purse"]) < amount:
            raise _Refuse("funds", amount=amount,
                          purse=int(record["purse"]))
        else:
            record["purse"] -= amount

    def _earn(self, tenant, key, record, amount, op, reason):
        amount = int(amount)
        if amount <= 0:
            return
        if self._credit is not None:
            self._credit(tenant, key, amount, op, reason)
        else:
            record["purse"] += amount

    def grant(self, tenant, member, amount, *, now=None, op_id=""):
        """Seed the standalone purse / credit via hooks (welcome
        bonus, admin grant).  Exactly-once by op_id."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._earn(tenant, key, record, int(amount),
                       base_op + ":grant", "world grant")
            return {"ok": True, "member": key, "amount": int(amount),
                    "purse": record["purse"]}
        return self._run(tenant, op_id, now, fn)

    @staticmethod
    def _require_registered(record):
        if not record.get("registered"):
            raise _Refuse("not_registered",
                          detail="register first (.register)")

    @staticmethod
    def _require_free(record, now):
        if float(record.get("jailed_until") or 0) > now:
            raise _Refuse("jailed",
                          jailed_until=record["jailed_until"],
                          bail=record.get("bail"))

    def _rank(self, state, key, record) -> str:
        titles = {t["id"] for t in record["titles"]}
        if "ascended_sovereign" in titles:
            return "ascended_sovereign"
        if key in (state["council"]["seats"] or {}).values():
            return "flame"
        if key in state["council"]["elders"] or "elder" in titles:
            return "elder"
        return "titled" if titles else "citizen"

    # ── geography / registration ─────────────────────────────────
    def places(self, tenant, *, now=None):
        return self._read(tenant, now, lambda s, c, n: {
            "ok": True, "preset": c["preset"],
            "places": [dict(p) for p in c["_places"].values()]})

    def register(self, tenant, member, place: str = "", *,
                 now=None, op_id=""):
        """Register + home assignment.  No place chosen = balanced
        assignment to the least-populated state/region of the home
        country (frame: 'placed into one of the 6 Nigerian
        States'), deterministic tiebreak by member hash.  Welcome
        bonus credited exactly once."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            if record["registered"]:
                return {"ok": True, "already": True,
                        "home": record["home"],
                        "current": record["current"]}
            places = cfg["_places"]
            if place:
                home = _resolve_place(places, place)
                if not home or places[home]["kind"] == "country":
                    raise _Refuse("unknown_place", place=place,
                                  places=sorted(places))
            else:
                homes = [p for p in places.values()
                         if p["kind"] in ("state", "region")]
                # home country = first country's states/regions
                first_country = next(p["id"] for p in places.values()
                                     if p["kind"] == "country")
                homes = [p for p in homes
                         if _country_of(places, p["id"])
                         == first_country] or homes
                counts = {p["id"]: 0 for p in homes}
                for other in state["members"].values():
                    if other.get("home") in counts:
                        counts[other["home"]] += 1
                least = min(counts.values())
                tied = sorted(pid for pid, n in counts.items()
                              if n == least)
                digest = hashlib.sha256(
                    f"{tenant}|{key}".encode()).hexdigest()
                home = tied[int(digest[:8], 16) % len(tied)]
            record.update(registered=True, home=home, current=home,
                          citizenship=_country_of(places, home),
                          arrived_at=moment)
            bonus = int(cfg["welcome_bonus"])
            self._earn(tenant, key, record, bonus,
                       base_op + ":welcome", "welcome bonus")
            self._audit(state, "register", key, f"home={home}",
                        moment)
            place_row = places[home]
            return {"ok": True, "member": key, "home": home,
                    "home_name": place_row["name"],
                    "epithet": place_row.get("epithet", ""),
                    "citizenship": record["citizenship"],
                    "welcome_bonus": bonus, "season": state["season"],
                    "notify": [{"member": key, "kind": "world_register",
                                "text": f"Welcome! Assigned "
                                        f"{place_row['name']}"
                                        f" ({place_row.get('epithet')})",
                                "event_key":
                                    f"world:register:{base_op}"}]}
        return self._run(tenant, op_id, now, fn)

    def status(self, tenant, member, *, now=None):
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            places = cfg["_places"]
            perks = pass_perks(record, moment)
            return {"ok": True, "member": key,
                    "registered": record["registered"],
                    "home": record["home"], "current": record["current"],
                    "current_name": (places.get(record["current"])
                                     or {}).get("name", ""),
                    "citizenship": record["citizenship"],
                    "passport": record["passport"],
                    "visas": record["visas"], "pass": perks,
                    "titles": record["titles"],
                    "rank": self._rank(state, key, record),
                    "flames": record["flames"],
                    "jailed_until": record["jailed_until"],
                    "travel_ban_until": record["travel_ban_until"],
                    "fine_owed": record["fine_owed"],
                    "kingmaker": bool(record["kingmaker_since"]),
                    "net_worth": record["net_worth"],
                    "season": state["season"]}
        return self._read(tenant, now, fn)

    # ── passport / visa / travel ─────────────────────────────────
    def passport(self, tenant, member, *, expedite=False, now=None,
                 op_id=""):
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_registered(record)
            existing = record.get("passport") or {}
            if float(existing.get("expires_at") or 0) > moment:
                return {"ok": True, "already_valid": True,
                        "passport": existing}
            perks = pass_perks(record, moment)
            fee = int(cfg["passport_fee"])
            if expedite:
                fee *= 2
            fee = int(fee * (100 - perks["visa_fee_discount_pct"])
                      / 100)
            self._pay(tenant, key, record, fee, base_op + ":passport",
                      "passport fee")
            passport = {
                "number": "P-" + hashlib.sha256(
                    f"{tenant}|{key}|{int(moment)}".encode()
                ).hexdigest()[:8].upper(),
                "citizenship": record["citizenship"],
                "issued_at": moment,
                "expires_at": moment + float(cfg["passport_days"])
                * _DAY, "expedited": bool(expedite)}
            record["passport"] = passport
            self._audit(state, "passport", key, passport["number"],
                        moment)
            return {"ok": True, "fee": fee, "passport": passport}
        return self._run(tenant, op_id, now, fn)

    def visa(self, tenant, member, destination, *,
             visa_type="tourist", entries="multiple", heat=0.0,
             now=None, op_id=""):
        """Visa decision is rule-based and stated: jailed/banned/
        high-heat applicants are refused with the reason; everyone
        else is issued.  Pass holders pay less (overlord: free)."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_registered(record)
            places = cfg["_places"]
            dest = _resolve_place(places, destination)
            if not dest:
                raise _Refuse("unknown_place", place=destination)
            country = _country_of(places, dest)
            if country == record["citizenship"]:
                return {"ok": True, "visa_free": True,
                        "country": country,
                        "detail": "citizens need no visa at home"}
            passport = record.get("passport") or {}
            if float(passport.get("expires_at") or 0) <= moment:
                raise _Refuse("passport_required")
            if visa_type not in ("tourist", "work", "residence"):
                raise _Refuse("bad_visa_type", visa_type=visa_type)
            if float(record["jailed_until"]) > moment:
                raise _Refuse("visa_denied", detail="currently jailed")
            if float(record["travel_ban_until"]) > moment:
                raise _Refuse("visa_denied", detail="travel ban")
            if float(heat) >= 80:
                raise _Refuse("visa_denied",
                              detail="enforcement heat too high",
                              heat=heat)
            perks = pass_perks(record, moment)
            fee = int(int(cfg["visa_fee"])
                      * (100 - perks["visa_fee_discount_pct"]) / 100)
            self._pay(tenant, key, record, fee, base_op + ":visa",
                      "visa fee")
            days = {"tourist": cfg["visa_days"],
                    "work": 90, "residence": 365}[visa_type]
            visa = {"country": country, "type": visa_type,
                    "entries": entries, "entries_used": 0,
                    "issued_at": moment,
                    "expires_at": moment + float(days) * _DAY}
            record["visas"][country] = visa
            self._audit(state, "visa", key,
                        f"{country} {visa_type}", moment)
            return {"ok": True, "fee": fee, "visa": visa}
        return self._run(tenant, op_id, now, fn)

    def travel(self, tenant, member, destination, *, now=None,
               op_id=""):
        """Move current location.  Same country = free movement
        (fare only); abroad = passport + valid visa (entry
        consumed for single-entry) + fare with pass discount.
        Overstay of the previous stay is fined on departure."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_registered(record)
            self._require_free(record, moment)
            if float(record["travel_ban_until"]) > moment:
                raise _Refuse("travel_ban",
                              until=record["travel_ban_until"])
            places = cfg["_places"]
            dest = _resolve_place(places, destination)
            if not dest or places[dest]["kind"] == "country":
                # travelling "to UK" lands in its capital region
                if dest and places[dest]["kind"] == "country":
                    caps = [p["id"] for p in places.values()
                            if p.get("parent") == dest
                            and p.get("capital")]
                    dest = caps[0] if caps else dest
                if not dest or places[dest]["kind"] == "country":
                    raise _Refuse("unknown_place", place=destination,
                                  places=sorted(places))
            if dest == record["current"]:
                return {"ok": True, "already_there": True,
                        "current": dest}
            from_country = _country_of(places, record["current"])
            to_country = _country_of(places, dest)
            international = from_country != to_country
            overstay_fine = 0
            if record["stay_until"] and \
                    moment > float(record["stay_until"]) and \
                    from_country != record["citizenship"]:
                days_over = int((moment - record["stay_until"])
                                // _DAY) + 1
                overstay_fine = days_over * 100
            visa_used = None
            if international and to_country != record["citizenship"]:
                passport = record.get("passport") or {}
                if float(passport.get("expires_at") or 0) <= moment:
                    raise _Refuse("passport_required")
                if places[to_country].get("visa_required"):
                    visa = record["visas"].get(to_country) or {}
                    if float(visa.get("expires_at") or 0) <= moment:
                        raise _Refuse("visa_required",
                                      country=to_country)
                    if visa.get("entries") == "single" and \
                            int(visa.get("entries_used") or 0) >= 1:
                        raise _Refuse("visa_exhausted",
                                      country=to_country)
                    visa_used = visa
            perks = pass_perks(record, moment)
            fare = int(places[dest].get("fare") or 0)
            if international:
                fare += int(places[to_country].get("fare") or 0)
            fare = int(fare * (100 - perks["travel_discount_pct"])
                       / 100)
            self._pay(tenant, key, record, fare + overstay_fine,
                      base_op + ":travel", "travel fare")
            if visa_used is not None:
                visa_used["entries_used"] = int(
                    visa_used.get("entries_used") or 0) + 1
                record["stay_until"] = float(visa_used["expires_at"])
            elif to_country == record["citizenship"]:
                record["stay_until"] = 0.0
            origin = record["current"]
            record["current"] = dest
            record["arrived_at"] = moment
            record["travel_history"].append(
                {"from": origin, "to": dest, "at": moment,
                 "fare": fare, "international": international})
            record["travel_history"] = record["travel_history"][-200:]
            self._audit(state, "travel", key, f"{origin}->{dest}",
                        moment)
            return {"ok": True, "from": origin, "to": dest,
                    "to_name": places[dest]["name"],
                    "country": to_country, "fare": fare,
                    "overstay_fine": overstay_fine,
                    "international": international,
                    "modifiers": {k: places[dest][k] for k in
                                  ("work_mult", "rent_mult",
                                   "tax_delta_pct", "danger")}}
        return self._run(tenant, op_id, now, fn)

    def relocate(self, tenant, member, destination, *, now=None,
                 op_id=""):
        """Change home state/region (citizenship follows a move
        abroad only with a residence visa)."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_registered(record)
            self._require_free(record, moment)
            places = cfg["_places"]
            dest = _resolve_place(places, destination)
            if not dest or places[dest]["kind"] == "country":
                raise _Refuse("unknown_place", place=destination)
            cooldown = float(cfg["relocate_cooldown_days"]) * _DAY
            if record["relocated_at"] and \
                    moment - record["relocated_at"] < cooldown:
                raise _Refuse("cooldown", action="relocate",
                              wait_s=int(cooldown - (moment
                                         - record["relocated_at"])))
            country = _country_of(places, dest)
            if country != record["citizenship"]:
                visa = record["visas"].get(country) or {}
                if visa.get("type") != "residence" or \
                        float(visa.get("expires_at") or 0) <= moment:
                    raise _Refuse("residence_visa_required",
                                  country=country)
            self._pay(tenant, key, record, int(cfg["relocate_fee"]),
                      base_op + ":relocate", "relocation fee")
            old = record["home"]
            record.update(home=dest, current=dest,
                          citizenship=country, relocated_at=moment,
                          arrived_at=moment, stay_until=0.0)
            self._audit(state, "relocate", key, f"{old}->{dest}",
                        moment)
            return {"ok": True, "from": old, "home": dest,
                    "citizenship": country,
                    "fee": int(cfg["relocate_fee"])}
        return self._run(tenant, op_id, now, fn)

    # ── passes ───────────────────────────────────────────────────
    def _pass_price(self, cfg, tier):
        return int((cfg.get("pass_prices") or {}).get(
            tier, PASS_TIERS[tier]["price"]))

    def buy_pass(self, tenant, member, tier="executive", *,
                 gift_to="", now=None, op_id=""):
        """Buy/renew/upgrade/stack a pass.  Same tier while active
        = extra pass: extends duration and +50 shifts (frame).
        Higher tier = upgrade (full price, duration resets from
        now, stacks kept).  Lower tier while active is refused —
        never silently downgrade a paid pass.  Gift: payer pays,
        recipient receives."""
        def fn(state, cfg, moment, base_op):
            payer_key, payer = self._member(state, member)
            key, record = (self._member(state, gift_to)
                           if gift_to else (payer_key, payer))
            if tier not in PASS_TIERS or tier == "free":
                raise _Refuse("unknown_tier", tier=tier,
                              tiers=sorted(PASS_TIERS))
            current = pass_perks(record, moment)
            if PASS_TIERS[tier]["rank"] < current["rank"]:
                raise _Refuse("pass_downgrade", current=current["tier"],
                              tier=tier)
            price = self._pass_price(cfg, tier)
            self._pay(tenant, payer_key, payer, price,
                      base_op + ":pass", f"{tier} pass")
            held = record.get("pass") or {}
            active = float(held.get("expires_at") or 0) > moment
            stacks = int(held.get("stacks") or 0) if active else 0
            if active and held.get("tier") == tier:
                stacks += 1
                expires = float(held["expires_at"]) + \
                    PASS_TIERS[tier]["days"] * _DAY
            else:
                expires = moment + PASS_TIERS[tier]["days"] * _DAY
            record["pass"] = {"tier": tier, "expires_at": expires,
                              "stacks": stacks, "bought_at": moment,
                              "gifted_by": payer_key if gift_to else ""}
            if PASS_TIERS[tier]["rank"] >= 3:
                self._grant_title(state, record, "overlord", "",
                                  moment, singular_ok=False)
            self._audit(state, "pass", key,
                        f"{tier} stacks={stacks} payer={payer_key}",
                        moment)
            return {"ok": True, "member": key, "tier": tier,
                    "price": price, "expires_at": expires,
                    "stacks": stacks,
                    "perks": pass_perks(record, moment),
                    "notify": [{"member": key, "kind": "world_pass",
                                "text": f"{PASS_TIERS[tier]['name']} "
                                        "active",
                                "event_key":
                                    f"world:pass:{base_op}"}]}
        return self._run(tenant, op_id, now, fn)

    def pass_status(self, tenant, member, *, used_today=0, now=None):
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            return {"ok": True, "member": key,
                    "perks": pass_perks(record, moment),
                    "shifts": shift_gate(record, used_today, moment),
                    "tiers": {t: {**row, "price":
                                  self._pass_price(cfg, t)}
                              for t, row in PASS_TIERS.items()}}
        return self._read(tenant, now, fn)

    # ── titles / council / decrees ───────────────────────────────
    def _grant_title(self, state, record, title_id, scope, now,
                     singular_ok=True):
        spec = TITLE_CATALOG[title_id]
        for title in record["titles"]:
            if title["id"] == title_id and \
                    title.get("scope", "") == scope:
                return title
        if spec.get("singular") and singular_ok:
            for other in state["members"].values():
                if other is record:
                    continue
                for title in other["titles"]:
                    if title["id"] == title_id and \
                            title.get("scope", "") == scope:
                        raise _Refuse("title_held", title=title_id,
                                      scope=scope)
        name = spec["name"] + (f" of {scope}" if scope else "")
        title = {"id": title_id, "name": name, "scope": scope,
                 "rank": spec["rank"], "since": now}
        record["titles"].append(title)
        return title

    def grant_title(self, tenant, member, title_id, *, scope="",
                    role="group_admin", now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin",
                                         "council"):
                raise _Refuse("not_admin", role=role)
            if title_id not in TITLE_CATALOG:
                raise _Refuse("unknown_title", title=title_id,
                              titles=sorted(TITLE_CATALOG))
            key, record = self._member(state, member)
            use_scope = scope
            if TITLE_CATALOG[title_id].get("scoped") and not use_scope:
                use_scope = (cfg["_places"].get(record["home"])
                             or {}).get("epithet") or record["home"]
            title = self._grant_title(state, record, title_id,
                                      use_scope,
                                      moment)
            self._audit(state, "title", key, title["name"], moment)
            return {"ok": True, "member": key, "title": title,
                    "rank": self._rank(state, key, record)}
        return self._run(tenant, op_id, now, fn)

    def revoke_title(self, tenant, member, title_id, *,
                     role="group_admin", now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin",
                                         "council"):
                raise _Refuse("not_admin", role=role)
            key, record = self._member(state, member)
            before = len(record["titles"])
            record["titles"] = [t for t in record["titles"]
                                if t["id"] != title_id]
            if title_id == "elder":
                state["council"]["elders"] = [
                    e for e in state["council"]["elders"] if e != key]
            return {"ok": True, "member": key,
                    "removed": before - len(record["titles"])}
        return self._run(tenant, op_id, now, fn)

    def council_appoint(self, tenant, member, *, seat=None,
                        role="group_admin", now=None, op_id=""):
        """Seat a flame (default: lowest free of the six).  The
        appointee becomes an elder too, so losing a seat does not
        erase elder standing (season-exempt either way)."""
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin"):
                raise _Refuse("not_admin", role=role)
            key, record = self._member(state, member)
            seats = state["council"]["seats"]
            if key in seats.values():
                return {"ok": True, "already": True,
                        "seat": next(s for s, m in seats.items()
                                     if m == key)}
            total = int(cfg["council_seats"])
            chosen = seat
            if chosen is None:
                free = [i for i in range(1, total + 1)
                        if str(i) not in seats]
                if not free:
                    raise _Refuse("council_full", seats=total)
                chosen = free[0]
            if not 1 <= int(chosen) <= total or \
                    str(chosen) in seats:
                raise _Refuse("seat_taken", seat=chosen, seats=seats)
            seats[str(chosen)] = key
            if key not in state["council"]["elders"]:
                state["council"]["elders"].append(key)
            self._grant_title(state, record, "elder", "", moment,
                              singular_ok=False)
            self._grant_title(state, record, "flame", "", moment,
                              singular_ok=False)
            self._audit(state, "council_appoint", key,
                        f"seat={chosen}", moment)
            return {"ok": True, "member": key, "seat": int(chosen),
                    "council_name": cfg["council_name"],
                    "rank": "flame"}
        return self._run(tenant, op_id, now, fn)

    def council_remove(self, tenant, member, *, role="group_admin",
                       now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin"):
                raise _Refuse("not_admin", role=role)
            key, record = self._member(state, member)
            seats = state["council"]["seats"]
            removed = [s for s, m in seats.items() if m == key]
            for seat in removed:
                seats.pop(seat)
            record["titles"] = [t for t in record["titles"]
                                if t["id"] != "flame"]
            return {"ok": True, "member": key, "seats_removed":
                    removed, "still_elder":
                    key in state["council"]["elders"]}
        return self._run(tenant, op_id, now, fn)

    def make_elder(self, tenant, member, *, role="group_admin",
                   now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin",
                                         "council"):
                raise _Refuse("not_admin", role=role)
            key, record = self._member(state, member)
            if key not in state["council"]["elders"]:
                state["council"]["elders"].append(key)
            self._grant_title(state, record, "elder", "", moment,
                              singular_ok=False)
            return {"ok": True, "member": key, "rank":
                    self._rank(state, key, record)}
        return self._run(tenant, op_id, now, fn)

    def council(self, tenant, *, now=None):
        def fn(state, cfg, moment):
            rows = []
            for seat in range(1, int(cfg["council_seats"]) + 1):
                holder = state["council"]["seats"].get(str(seat))
                record = state["members"].get(holder or "") or {}
                rows.append({"seat": seat, "holder": holder,
                             "titles": record.get("titles", [])})
            return {"ok": True, "council_name": cfg["council_name"],
                    "seats": rows,
                    "elders": list(state["council"]["elders"]),
                    "quotas": DECREE_QUOTAS,
                    "ledger": state["ledger"][-50:]}
        return self._read(tenant, now, fn)

    def decree(self, tenant, actor, kind, target, *, value=0,
               reason="", now=None, op_id=""):
        """Council decree under quota.  Effects are real member
        state (jail/bail, fine owed, travel ban, visa revoked,
        exile home, pardon/amnesty clearing, title granted) and
        every decree lands in the public council ledger."""
        def fn(state, cfg, moment, base_op):
            akey, arecord = self._member(state, actor)
            rank = self._rank(state, akey, arecord)
            if rank not in DECREE_QUOTAS:
                raise _Refuse("not_council", rank=rank,
                              detail="elders/flames/sovereign only")
            if kind not in DECREE_KINDS:
                raise _Refuse("unknown_decree", kind=kind,
                              kinds=list(DECREE_KINDS))
            tkey, trecord = self._member(state, target)
            if tkey == akey and kind in ("jail", "fine", "exile"):
                raise _Refuse("self_decree")
            # hierarchy: a decree cannot jail/exile a higher rank
            trank = self._rank(state, tkey, trecord)
            if kind in ("jail", "exile", "travel_ban") and \
                    RANKS[trank] > RANKS[rank]:
                raise _Refuse("rank_protected", target_rank=trank,
                              actor_rank=rank)
            quota = DECREE_QUOTAS[rank]
            if quota is not None:
                quota += pass_perks(arecord, moment)[
                    "decree_quota_bonus"]
            day = time.strftime("%Y-%m-%d", time.gmtime(moment))
            if arecord["decrees"].get("date") != day:
                arecord["decrees"] = {"date": day, "used": 0}
            if quota is not None and \
                    arecord["decrees"]["used"] >= quota:
                raise _Refuse("decree_quota", quota=quota,
                              used=arecord["decrees"]["used"],
                              rank=rank)
            effect: dict[str, Any] = {}
            if kind == "jail":
                minutes = max(1, int(value or 60))
                trecord["jailed_until"] = moment + minutes * 60
                trecord["bail"] = {"flames": int(cfg["bail_flames"]),
                                   "sparks": int(cfg["bail_flames"]
                                                 // 10),
                                   "decree_by": akey}
                effect = {"jailed_until": trecord["jailed_until"],
                          "minutes": minutes,
                          "bail": trecord["bail"]}
            elif kind == "fine":
                trecord["fine_owed"] += max(0, int(value))
                effect = {"fine_owed": trecord["fine_owed"]}
            elif kind == "travel_ban":
                days = max(1, int(value or 7))
                trecord["travel_ban_until"] = moment + days * _DAY
                effect = {"until": trecord["travel_ban_until"]}
            elif kind == "visa_revoke":
                country = _slug(value) or trecord["citizenship"]
                effect = {"revoked": trecord["visas"].pop(
                    country, None) is not None, "country": country}
            elif kind == "exile":
                trecord["current"] = trecord["home"]
                trecord["travel_ban_until"] = moment + 30 * _DAY
                effect = {"exiled_to": trecord["home"]}
            elif kind in ("pardon", "amnesty"):
                trecord.update(jailed_until=0.0, bail=None,
                               travel_ban_until=0.0, fine_owed=0)
                effect = {"cleared": True}
            elif kind == "title":
                title_id = _slug(value)
                if title_id not in TITLE_CATALOG:
                    raise _Refuse("unknown_title", title=title_id)
                effect = {"title": self._grant_title(
                    state, trecord, title_id, "", moment)}
            arecord["decrees"]["used"] += 1
            entry = {"id": "decree-" + uuid.uuid4().hex[:8],
                     "kind": kind, "actor": akey, "actor_rank": rank,
                     "target": tkey, "value": value,
                     "reason": str(reason)[:200], "at": moment,
                     "effect": effect,
                     "quota": "unlimited" if quota is None else quota,
                     "quota_used": arecord["decrees"]["used"]}
            state["ledger"].append(entry)
            state["ledger"] = state["ledger"][-1000:]
            self._audit(state, "decree", akey,
                        f"{kind} -> {tkey}", moment)
            return {"ok": True, "decree": entry,
                    "notify": [{"member": tkey, "kind": "world_decree",
                                "text": f"{cfg['council_name']} "
                                        f"decree: {kind}",
                                "event_key":
                                    f"world:decree:{entry['id']}"},
                               {"member": "group",
                                "kind": "world_decree",
                                "text": f"🏛 {cfg['council_name']}: "
                                        f"{kind} decree on {tkey} "
                                        f"(ledger {entry['id']})",
                                "event_key":
                                    f"world:decree:{entry['id']}:group"}]}
        return self._run(tenant, op_id, now, fn)

    def bail(self, tenant, payer, target="", *, currency="flames",
             now=None, op_id=""):
        """Pay bail for self or an ally (frame: '.bail @your_number'
        by an ally), in flames (prestige) or sparks (money)."""
        def fn(state, cfg, moment, base_op):
            pkey, precord = self._member(state, payer)
            tkey, trecord = self._member(state, target or payer)
            if float(trecord["jailed_until"]) <= moment or \
                    not trecord.get("bail"):
                raise _Refuse("not_jailed", member=tkey)
            amount = int(trecord["bail"].get(currency) or 0)
            if currency == "flames":
                if int(precord["flames"]) < amount:
                    raise _Refuse("funds", currency="flames",
                                  amount=amount,
                                  flames=precord["flames"])
                precord["flames"] -= amount
            elif currency == "sparks":
                self._pay(tenant, pkey, precord, amount,
                          base_op + ":bail", "bail")
            else:
                raise _Refuse("bad_currency", currency=currency)
            trecord.update(jailed_until=0.0, bail=None)
            entry = {"id": "bail-" + uuid.uuid4().hex[:8],
                     "kind": "bail", "actor": pkey, "target": tkey,
                     "value": amount, "currency": currency,
                     "at": moment}
            state["ledger"].append(entry)
            return {"ok": True, "member": tkey, "paid_by": pkey,
                    "amount": amount, "currency": currency,
                    "freed": True}
        return self._run(tenant, op_id, now, fn)

    def grant_flames(self, tenant, member, amount, *,
                     role="group_admin", now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin",
                                         "council", "system"):
                raise _Refuse("not_admin", role=role)
            key, record = self._member(state, member)
            record["flames"] = max(0, int(record["flames"])
                                   + int(amount))
            return {"ok": True, "member": key,
                    "flames": record["flames"]}
        return self._run(tenant, op_id, now, fn)

    # ── kingmakers / rich_list / season ─────────────────────────────
    def record_net_worth(self, tenant, member, net_worth, *,
                         now=None, op_id=""):
        """Feed a member's net worth (integrator sums wallet+bank+
        trades+property); crossing the threshold graduates them
        to Kingmaker exactly once, with the title."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            record["net_worth"] = int(net_worth)
            graduated = False
            if int(net_worth) >= int(cfg["kingmaker_threshold"]) and \
                    not record["kingmaker_since"]:
                record["kingmaker_since"] = moment
                self._grant_title(state, record, "kingmaker", "",
                                  moment, singular_ok=False)
                graduated = True
                self._audit(state, "kingmaker", key,
                            f"net_worth={net_worth}", moment)
            return {"ok": True, "member": key,
                    "net_worth": record["net_worth"],
                    "kingmaker": bool(record["kingmaker_since"]),
                    "graduated": graduated,
                    "threshold": int(cfg["kingmaker_threshold"])}
        return self._run(tenant, op_id, now, fn)

    def kingmakers(self, tenant, *, limit=50, now=None):
        def fn(state, cfg, moment):
            rows = [{"member": key,
                     "net_worth": int(r["net_worth"]),
                     "titles": [t["name"] for t in r["titles"]],
                     "kingmaker_since": r["kingmaker_since"]}
                    for key, r in state["members"].items()
                    if r.get("net_worth")]
            rows.sort(key=lambda r: -r["net_worth"])
            return {"ok": True,
                    "threshold": int(cfg["kingmaker_threshold"]),
                    "rich_list": rows[:max(1, limit)],
                    "kingmakers": [r for r in rows
                                   if r["kingmaker_since"]][:limit]}
        return self._read(tenant, now, fn)

    def season_reset(self, tenant, *, role="group_admin", now=None,
                     op_id=""):
        """Fresh-restart registration (frame): everyone must
        re-register EXCEPT council elders/flames and kingmakers,
        who stay active with titles/pass/passport intact.
        ``role="system"`` is the arena tick closing a season
        (wave 30); surface dispatch derives roles from the room
        and never mints "system", so members cannot claim it."""
        def fn(state, cfg, moment, base_op):
            if str(role).lower() not in ("group_owner", "group_admin",
                                         "moderator", "admin",
                                         "system"):
                raise _Refuse("not_admin", role=role)
            exempt = set(state["council"]["elders"]) | set(
                state["council"]["seats"].values())
            kept, reset = [], []
            for key, record in state["members"].items():
                if key in exempt or record["kingmaker_since"]:
                    kept.append(key)
                    continue
                if record["registered"]:
                    reset.append(key)
                record.update(registered=False, home="", current="",
                              jailed_until=0.0, bail=None,
                              travel_ban_until=0.0, fine_owed=0)
            state["season"] = int(state["season"]) + 1
            self._audit(state, "season_reset", "",
                        f"season={state['season']} kept={len(kept)} "
                        f"reset={len(reset)}", moment)
            return {"ok": True, "season": state["season"],
                    "exempt_kept": sorted(kept),
                    "must_reregister": sorted(reset)}
        return self._run(tenant, op_id, now, fn)

    # ── buttons: bound sessions, exactly once ────────────────────
    def open_menu(self, tenant, member, actions=None, *, now=None,
                  op_id=""):
        """Mint a button menu bound to (tenant, member).  Each
        action may carry pre-bound params (e.g. travel to London),
        so a tap executes exactly what was rendered.  Renders WA
        buttons/list + TG keyboard + numbered fallback."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            default = [
                {"id": "status", "label": "🌍 My world"},
                {"id": "passport", "label": "🛂 Passport"},
                {"id": "pass", "label": "🎫 Pass tiers"},
                {"id": "council", "label": "🏛 Council"},
                {"id": "kingmakers", "label": "👑 Kingmakers"},
                {"id": "travel_home", "label": "🏠 Travel home"},
            ]
            chosen = actions or default
            token = uuid.uuid4().hex[:12]
            record["menu"] = {
                "token": token, "tenant": tenant, "member": key,
                "expires_at": moment + 900,
                "actions": {a["id"]: {"label": a.get("label", a["id"]),
                                      "params": a.get("params") or {},
                                      "used": False}
                            for a in chosen}}
            return {"ok": True, "menu": self._render_menu(
                record["menu"])}
        return self._run(tenant, op_id, now, fn)

    @staticmethod
    def _render_menu(menu):
        rows = [{"id": aid, "label": a["label"],
                 "payload": f"world:{menu['token']}:{aid}"}
                for aid, a in menu["actions"].items()]
        numbered = "\n".join(f"{i}. {r['label']}"
                             for i, r in enumerate(rows, 1))
        wa = ({"kind": "buttons",
               "buttons": [{"id": r["payload"],
                            "title": r["label"][:20]} for r in rows]}
              if len(rows) <= 3 else
              {"kind": "list", "button_text": "Open world menu",
               "rows": [{"id": r["payload"], "title": r["label"][:24]}
                        for r in rows[:10]]})
        tg_rows, row = [], []
        for r in rows:
            row.append({"text": r["label"],
                        "callback_data": r["payload"]})
            if len(row) == 2:
                tg_rows.append(row); row = []
        if row:
            tg_rows.append(row)
        return {"token": menu["token"], "actions": rows,
                "numbered": numbered, "whatsapp": wa,
                "telegram": {"kind": "inline_keyboard",
                             "keyboard": tg_rows}}

    def tap(self, tenant, member, payload, *, now=None, op_id=""):
        """Fire a button tap.  Binding law: the session token must
        belong to THIS tenant+member (a payload copied to another
        room/person is refused, never executed), be unexpired, and
        each action fires once per session.  Claim (mark used) and
        leaf execution are separate receipts chained by derived
        op_id, so a redelivered tap replays both and moves nothing
        twice; a second tap under a new message id is refused."""
        claim = self._run(tenant, op_id, now,
                          lambda state, cfg, moment, base_op:
                          self._claim_tap(state, tenant, member,
                                          payload, moment, base_op))
        if not claim.get("ok"):
            return claim
        intent = claim["intent"]
        result = self._execute_intent(tenant, member, intent,
                                      now=now)
        return {"ok": bool(result.get("ok", True)),
                "action": claim["action"], "result": result,
                "duplicate": bool(claim.get("duplicate")
                                  or result.get("duplicate"))}

    def _claim_tap(self, state, tenant, member, payload, moment,
                   base_op):
        key, record = self._member(state, member)
        parts = str(payload or "").split(":")
        if len(parts) != 3 or parts[0] != "world":
            raise _Refuse("bad_payload", payload=payload)
        _, token, action_id = parts
        menu = record.get("menu") or {}
        if menu.get("token") != token or \
                menu.get("tenant") != tenant or \
                menu.get("member") != key:
            raise _Refuse("menu_not_bound",
                          detail="button was not minted for "
                                 "this tenant/member")
        if float(menu.get("expires_at") or 0) <= moment:
            raise _Refuse("menu_expired")
        action = (menu.get("actions") or {}).get(action_id)
        if action is None:
            raise _Refuse("unknown_action", action=action_id)
        if action.get("used"):
            raise _Refuse("already_used", action=action_id)
        action["used"] = True
        params = dict(action.get("params") or {})
        if action_id == "travel_home":
            action_id = "travel"
            params = {"destination": record["home"]}
        return {"ok": True, "action": action_id,
                "intent": {"intent": action_id, "member": key,
                           "params": params,
                           "op_id": f"{base_op}:{action_id}"}}

    def _execute_intent(self, tenant, member, intent, *, now=None):
        action, params = intent["intent"], intent["params"]
        op = intent["op_id"]
        if action == "status":
            return self.status(tenant, member, now=now)
        if action == "council":
            return self.council(tenant, now=now)
        if action == "kingmakers":
            return self.kingmakers(tenant, now=now)
        if action == "pass":
            return self.pass_status(tenant, member, now=now)
        if action == "passport":
            return self.passport(tenant, member, now=now, op_id=op)
        if action == "travel":
            return self.travel(tenant, member,
                               params.get("destination", ""),
                               now=now, op_id=op)
        if action == "visa":
            return self.visa(tenant, member,
                             params.get("destination", ""),
                             visa_type=params.get("type", "tourist"),
                             now=now, op_id=op)
        if action == "buy_pass":
            return self.buy_pass(tenant, member,
                                 params.get("tier", "executive"),
                                 now=now, op_id=op)
        if action == "bail":
            return self.bail(tenant, member,
                             params.get("target", ""),
                             currency=params.get("currency", "flames"),
                             now=now, op_id=op)
        if action == "register":
            return self.register(tenant, member,
                                 params.get("place", ""),
                                 now=now, op_id=op)
        return {"ok": False, "reason": "unknown_action",
                "action": action}


def dispatch_text(world: World, tenant: str, member: str, text: str,
                  *, role: str = "member", now=None,
                  op_id: str = "") -> dict[str, Any]:
    """living-world-style text surface: ``.register``, ``.pass buy
    executive``, ``.travel london``, ``.visa uk work``,
    ``.council ledger``, ``.kingmakers``, ``.bail @ally``,
    ``.decree jail @x 60``.  Returns {ok, reply, result}."""
    raw = str(text or "").strip().lstrip(".").lstrip("/")
    parts = raw.split()
    if not parts:
        return {"ok": False, "reason": "empty", "reply": ""}
    verb, args = parts[0].lower(), parts[1:]
    result: dict[str, Any]
    if verb in ("register", "register_world"):
        result = world.register(tenant, member, " ".join(args),
                                now=now, op_id=op_id)
    elif verb == "travel":
        result = world.travel(tenant, member, " ".join(args),
                              now=now, op_id=op_id)
    elif verb == "relocate":
        result = world.relocate(tenant, member, " ".join(args),
                                now=now, op_id=op_id)
    elif verb == "passport":
        result = world.passport(tenant, member, now=now, op_id=op_id)
    elif verb == "visa":
        result = world.visa(tenant, member, args[0] if args else "",
                            visa_type=args[1] if len(args) > 1
                            else "tourist", now=now, op_id=op_id)
    elif verb == "pass":
        if args and args[0] == "buy":
            result = world.buy_pass(
                tenant, member, args[1] if len(args) > 1
                else "executive", now=now, op_id=op_id)
        elif args and args[0] == "gift" and len(args) > 1:
            result = world.buy_pass(
                tenant, member,
                args[2] if len(args) > 2 else "executive",
                gift_to=args[1].lstrip("@"), now=now, op_id=op_id)
        else:
            result = world.pass_status(tenant, member, now=now)
    elif verb == "council":
        result = world.council(tenant, now=now)
    elif verb == "kingmakers":
        result = world.kingmakers(tenant, now=now)
    elif verb == "bail":
        result = world.bail(tenant, member,
                            args[0].lstrip("@") if args else "",
                            now=now, op_id=op_id)
    elif verb == "decree" and len(args) >= 2:
        value: Any = args[2] if len(args) > 2 else 0
        try:
            value = int(value)
        except (TypeError, ValueError):
            pass
        result = world.decree(tenant, member, args[0],
                              args[1].lstrip("@"), value=value,
                              now=now, op_id=op_id)
    elif verb in ("world", "titles", "status"):
        result = world.status(tenant, member, now=now)
    else:
        return {"ok": False, "reason": "unknown_verb", "verb": verb,
                "reply": f"unknown world verb: {verb}"}
    reply = (f"✅ {verb}" if result.get("ok")
             else f"⛔ {verb}: {result.get('reason')}")
    return {"ok": bool(result.get("ok")), "verb": verb,
            "result": result, "reply": reply,
            "notify": result.get("notify", [])}
