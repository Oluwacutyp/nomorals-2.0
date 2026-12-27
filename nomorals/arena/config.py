"""Arena config: tenant-owned living-world settings + global presets.

Wave 26 (builder F).  Nothing here is hardcoded to one country.
The competitor's Nigeria/WAT/GTA flavour is ONE preset among many
(countries, cities, fantasy worlds); a tenant admin picks a preset
and then overrides any field — timezone, windows, theme labels,
currency display, locale, jobs, bottles, assets, regions, tax,
caps.  Canonical money stays group-economy *sparks* (game points);
``currency`` is display formatting only, so a Lagos tenant can
show ₦, a London tenant £ and a fantasy tenant ◈ over the same
ledger without a second money supply.

Caps: ``None`` = unlimited, the standing user rule for economy
limits.  Presets may set finite daily caps (the living-world loop);
admins can raise/remove them.  Structural limits (exactly-once
per local day, cooldowns, one vote) are not caps and always bind.
"""
from __future__ import annotations

import copy
from typing import Any

from .clock import parse_hhmm, valid_timezone

__all__ = [
    "DEFAULT_CONFIG", "PRESETS", "JOB_LADDER", "BOTTLES",
    "HEIST_TARGETS", "HEIST_ROLES", "ASSETS", "PROPERTIES",
    "resolve_config", "validate_patch", "format_money",
    "format_number",
]

#: Day jobs: id, title, shifts needed to unlock, base pay, cooldown h.
JOB_LADDER: tuple[dict[str, Any], ...] = (
    {"id": "errand_runner", "title": "Errand Runner", "min_shifts": 0,
     "pay": 30, "cooldown_h": 1},
    {"id": "shop_assistant", "title": "Shop Assistant", "min_shifts": 5,
     "pay": 45, "cooldown_h": 2},
    {"id": "office_clerk", "title": "Office Clerk", "min_shifts": 15,
     "pay": 70, "cooldown_h": 3},
    {"id": "bank_teller", "title": "Bank Teller", "min_shifts": 30,
     "pay": 105, "cooldown_h": 4},
    {"id": "manager", "title": "Manager", "min_shifts": 60,
     "pay": 160, "cooldown_h": 6},
    {"id": "director", "title": "Director", "min_shifts": 120,
     "pay": 250, "cooldown_h": 8},
    {"id": "ceo", "title": "CEO", "min_shifts": 250,
     "pay": 420, "cooldown_h": 12},
)

#: Club bottles: id, name, price, prestige, spray multiplier %.
BOTTLES: tuple[dict[str, Any], ...] = (
    {"id": "house_fizz", "name": "House Fizz", "price": 40,
     "prestige": 2, "spray_bonus_pct": 0},
    {"id": "gold_label", "name": "Gold Label", "price": 150,
     "prestige": 8, "spray_bonus_pct": 10},
    {"id": "royal_reserve", "name": "Royal Reserve", "price": 400,
     "prestige": 25, "spray_bonus_pct": 25},
    {"id": "emperors_cask", "name": "Emperor's Cask", "price": 1200,
     "prestige": 90, "spray_bonus_pct": 50},
)

#: Heist targets: id, name, min crew, base loot, base success, heat.
HEIST_TARGETS: tuple[dict[str, Any], ...] = (
    {"id": "corner_store", "name": "Corner Store", "min_crew": 1,
     "loot": 120, "success": 0.75, "heat": 6},
    {"id": "jewellery_shop", "name": "Jewellery Shop", "min_crew": 2,
     "loot": 450, "success": 0.60, "heat": 12},
    {"id": "casino_vault", "name": "Casino Vault", "min_crew": 3,
     "loot": 1400, "success": 0.45, "heat": 22},
    {"id": "central_bank", "name": "Central Bank", "min_crew": 4,
     "loot": 4000, "success": 0.32, "heat": 38},
)

#: Crew roles: success bonus, loot-share weight, heat share.
HEIST_ROLES: dict[str, dict[str, Any]] = {
    "leader": {"success_bonus": 0.04, "share": 3, "heat_mult": 1.3},
    "driver": {"success_bonus": 0.05, "share": 2, "heat_mult": 0.8},
    "hacker": {"success_bonus": 0.06, "share": 2, "heat_mult": 0.7},
    "muscle": {"success_bonus": 0.03, "share": 2, "heat_mult": 1.1},
    "lookout": {"success_bonus": 0.05, "share": 1, "heat_mult": 0.5},
}

#: 24/7 markets.  Prices are game prices in sparks/unit.
ASSETS: tuple[dict[str, Any], ...] = (
    {"id": "DVN", "name": "Devon Coin", "market": "crypto",
     "base_price": 120, "volatility": 0.09},
    {"id": "ORB", "name": "Orbit Token", "market": "crypto",
     "base_price": 45, "volatility": 0.14},
    {"id": "USDX", "name": "Dollar Index", "market": "forex",
     "base_price": 100, "volatility": 0.015},
    {"id": "EURX", "name": "Euro Index", "market": "forex",
     "base_price": 108, "volatility": 0.015},
    {"id": "ACME", "name": "Acme Industries", "market": "stocks",
     "base_price": 260, "volatility": 0.035},
    {"id": "NOVA", "name": "Nova Energy", "market": "stocks",
     "base_price": 180, "volatility": 0.05},
)

#: Rentable property tiers.
PROPERTIES: tuple[dict[str, Any], ...] = (
    {"id": "studio", "name": "Studio Flat", "price": 800,
     "rent_per_day": 25, "upkeep_per_day": 3},
    {"id": "duplex", "name": "Duplex", "price": 3000,
     "rent_per_day": 110, "upkeep_per_day": 12},
    {"id": "penthouse", "name": "Penthouse", "price": 9000,
     "rent_per_day": 380, "upkeep_per_day": 45},
    {"id": "mall_unit", "name": "Mall Unit", "price": 20000,
     "rent_per_day": 900, "upkeep_per_day": 120},
)

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "preset": "",
    "timezone": "UTC",            # unset tenant = UTC, stated plainly
    "locale": "en",
    "currency": {"code": "SPK", "symbol": "✦", "decimals": 0,
                 "position": "prefix"},
    "day_window": ["08:00", "20:00"],
    "night_window": ["20:00", "08:00"],
    "enforce_windows": True,
    "theme": {
        "world_name": "The Arena", "club_name": "Club Nova",
        "enforcement": "City Watch", "president_title": "President",
        "governor_title": "Governor", "citizen_name": "citizen",
        "council_name": "Council", "passport_name": "Passport",
        "dirty_name": "dirty money", "clean_name": "clean money",
        "heat_name": "heat",
    },
    "regions": ["North", "South", "East", "West"],
    "checkin": {"base": 25, "streak_step": 2, "freeze_every": 7,
                "freeze_price": 60, "max_freezes": 3,
                "milestones": {"3": 30, "7": 100, "14": 250,
                               "30": 750, "100": 3000}},
    "work": {"pay_mult": 1.0, "xp_per_shift": 10},
    "club": {"entry_fee": 30, "party_fee": 50, "party_hours": 4,
             "spray_recipient_cap": 200, "spray_prestige_per": 50},
    "hustle": {"base": 55, "cooldown_h": 2, "heat": 5,
               "bust_chance": 0.08, "bust_fine_pct": 30},
    "heist": {"cooldown_h": 6, "max_crew": 6, "lobby_hours": 2,
              "bust_fine_pct": 25, "jail_minutes": 60},
    "rob": {"cooldown_h": 3, "success": 0.45, "loot_pct": [10, 25],
            "heat": 8, "shield_price": 120, "shield_hours": 24,
            "shield_pct": 60},
    "bank": {"interest_daily_pct": 0.5, "interest_cap": None},
    "dirty": {"launder_fee_pct": 15, "launder_cooldown_h": 1,
              "launder_heat_per_100": 2, "heat_decay_per_hour": 1.5,
              "raid_base_pct": 2, "raid_heat_pct": 0.6,
              "raid_seize_pct": 60, "raid_fine_pct": 10,
              "snitch_fee": 40, "snitch_raid_bonus_pct": 25,
              "snitch_reward_pct": 15, "snitch_cooldown_h": 4},
    "season": {"length_days": 30, "auto_next": True,
               "rewards": [1000, 600, 300], "reward_top": 3},
    # Leveraged BTC desk caps are tenant-owned: None = no cap
    # (the standing rule — no artificial limit is baked in).
    # Maintenance margin is the share of initial margin that
    # must remain as equity before liquidation.
    "markets": {"fee_pct": 1.0, "require_passport_for_forex": False,
                "btc_leverage_enabled": True,
                "btc_default_leverage": 5.0,
                "btc_max_leverage": None,
                "btc_max_margin": None,
                "btc_max_exposure": None,
                "btc_max_positions": None,
                "btc_fee_pct": None,
                "btc_max_quote_age_s": 120,
                "btc_maintenance_margin_pct": 10.0},
    "passport": {"fee": 200, "valid_days": 180, "visa_fee": 80,
                 "visa_valid_days": 30,
                 "destinations": ["Aurora Isles", "Port Meridian",
                                  "Highlands", "Solace City"]},
    "governance": {
        "term_days": 30, "election_hours": 24,
        "nomination_hours": 12, "min_citizen_days": 0,
        "max_consecutive_terms": 2, "referendum_hours": 24,
        "referendum_quorum_pct": 20, "referendum_threshold_pct": 50,
        "council_barred_from_referendum": True,
        "tax_rate_pct": 5, "tax_min_pct": 0, "tax_max_pct": 30,
        "governor_tax_band_pct": 3,
        "president_tax_holiday_max_days": 7,
    },
    "board": {"entry_fee": 100, "starting_cash": 1500,
                 "pass_go": 200, "min_players": 2, "max_players": 6},
    # Daily anti-farm caps per category; None = unlimited (default).
    "daily_caps": {"work": None, "hustle": None, "heist": None,
                   "launder": None, "spray": None, "market_gain": None,
                   "rent": None, "checkin": None},
    # Life Sim department policy overrides (wave 33 wiring):
    # validated by life_sim.resolve_life_policy at use; the key
    # set is pinned against DEFAULT_LIFE_POLICY by tests.
    "life_sim": {},
    # Championship department policy overrides (wave 51
    # wiring): validated/clamped by
    # tournament.resolve_tournament_policy at use.
    "tournament": {},
    # Carnival department policy overrides (wave 54 wiring):
    # validated/clamped by carnival.resolve_carnival_policy
    # at use.
    "carnival": {},
    # Guilds department policy overrides (wave 54 wiring):
    # validated/clamped by guilds.resolve_guild_policy at
    # use.
    "guilds": {},
    # Living seasonal policy (wave 56 wiring): traditions
    # opt-in, overrides, custom observances, hemisphere/
    # climate/theme pins — validated by
    # seasonal.resolve_seasonal_profile at use; locale and
    # timezone ride the top-level tenant keys.
    "seasonal": {},
}

_EMPIRE_CAPS = {"work": 600, "hustle": 500, "heist": 3000,
                  "launder": 2000, "spray": 5000, "market_gain": 5000,
                  "rent": None, "checkin": None}


def _preset(**kw: Any) -> dict[str, Any]:
    return kw


#: Global presets — countries, cities and fantasy worlds.  A preset
#: is a starting point a tenant admin then edits; none of it is law.
PRESETS: dict[str, dict[str, Any]] = {
    "empire_wat": _preset(
        timezone="Africa/Lagos", locale="en-NG",
        currency={"code": "NGN", "symbol": "₦", "decimals": 0,
                  "position": "prefix"},
        day_window=["06:00", "23:00"], night_window=["23:00", "06:00"],
        theme={"world_name": "The Arena", "club_name": "Club Empire",
               "enforcement": "EFCC", "president_title": "President",
               "governor_title": "Governor", "citizen_name": "citizen",
               "council_name": "Council", "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "EFCC heat"},
        regions=["Lagos", "Abuja", "Kano", "Port Harcourt"],
        daily_caps=dict(_EMPIRE_CAPS),
        markets={"fee_pct": 1.0, "require_passport_for_forex": True},
    ),
    "nigeria_gta": _preset(
        timezone="Africa/Lagos", locale="en-NG",
        currency={"code": "NGN", "symbol": "₦", "decimals": 0,
                  "position": "prefix"},
        day_window=["06:00", "23:00"], night_window=["23:00", "06:00"],
        theme={"world_name": "Grand Arena City",
               "club_name": "Vanilla Nights", "enforcement": "EFCC",
               "president_title": "President",
               "governor_title": "Governor", "citizen_name": "citizen",
               "council_name": "Council", "passport_name": "Passport",
               "dirty_name": "dirty cash", "clean_name": "clean cash",
               "heat_name": "wanted heat"},
        regions=["Lagos Island", "Mainland", "Abuja", "PH City"],
        daily_caps=dict(_EMPIRE_CAPS),
    ),
    "london": _preset(
        timezone="Europe/London", locale="en-GB",
        currency={"code": "GBP", "symbol": "£", "decimals": 0,
                  "position": "prefix"},
        day_window=["07:00", "19:00"], night_window=["19:00", "03:00"],
        theme={"world_name": "The City", "club_name": "Club Thames",
               "enforcement": "the Met",
               "president_title": "Prime Minister",
               "governor_title": "Mayor", "citizen_name": "citizen",
               "council_name": "Cabinet", "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "heat"},
        regions=["North", "South", "East", "West"],
    ),
    "new_york": _preset(
        timezone="America/New_York", locale="en-US",
        currency={"code": "USD", "symbol": "$", "decimals": 0,
                  "position": "prefix"},
        day_window=["06:00", "22:00"], night_window=["22:00", "06:00"],
        theme={"world_name": "The Boroughs",
               "club_name": "Club Empire",
               "enforcement": "the Feds",
               "president_title": "President",
               "governor_title": "Governor", "citizen_name": "citizen",
               "council_name": "Council", "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "heat"},
        regions=["Manhattan", "Brooklyn", "Queens", "The Bronx"],
    ),
    "tokyo": _preset(
        timezone="Asia/Tokyo", locale="ja-JP",
        currency={"code": "JPY", "symbol": "¥", "decimals": 0,
                  "position": "prefix"},
        day_window=["07:00", "21:00"], night_window=["21:00", "05:00"],
        theme={"world_name": "Neo Tokyo", "club_name": "Club Neon",
               "enforcement": "the Bureau",
               "president_title": "Prime Minister",
               "governor_title": "Governor", "citizen_name": "citizen",
               "council_name": "Council", "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "heat"},
        regions=["Shinjuku", "Shibuya", "Asakusa", "Akihabara"],
    ),
    "dubai": _preset(
        timezone="Asia/Dubai", locale="ar-AE",
        currency={"code": "AED", "symbol": "د.إ", "decimals": 0,
                  "position": "suffix"},
        day_window=["07:00", "22:00"], night_window=["22:00", "04:00"],
        theme={"world_name": "The Emirates Arena",
               "club_name": "Club Mirage",
               "enforcement": "the Authority",
               "president_title": "President",
               "governor_title": "Emir", "citizen_name": "citizen",
               "council_name": "Council", "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "heat"},
        regions=["Deira", "Marina", "Jumeirah", "Al Barsha"],
    ),
    "sao_paulo": _preset(
        timezone="America/Sao_Paulo", locale="pt-BR",
        currency={"code": "BRL", "symbol": "R$", "decimals": 0,
                  "position": "prefix"},
        day_window=["07:00", "21:00"], night_window=["21:00", "05:00"],
        theme={"world_name": "A Arena", "club_name": "Clube Noite",
               "enforcement": "a Polícia Federal",
               "president_title": "Presidente",
               "governor_title": "Governador",
               "citizen_name": "cidadão", "council_name": "Conselho",
               "passport_name": "Passaporte",
               "dirty_name": "dinheiro sujo",
               "clean_name": "dinheiro limpo", "heat_name": "calor"},
        regions=["Centro", "Zona Sul", "Zona Norte", "Zona Leste"],
    ),
    "mumbai": _preset(
        timezone="Asia/Kolkata", locale="en-IN",
        currency={"code": "INR", "symbol": "₹", "decimals": 0,
                  "position": "prefix"},
        day_window=["07:00", "22:00"], night_window=["22:00", "05:00"],
        theme={"world_name": "The Arena", "club_name": "Club Bandra",
               "enforcement": "the ED",
               "president_title": "Prime Minister",
               "governor_title": "Chief Minister",
               "citizen_name": "citizen", "council_name": "Council",
               "passport_name": "Passport",
               "dirty_name": "dirty money",
               "clean_name": "clean money", "heat_name": "heat"},
        regions=["Bandra", "Andheri", "Colaba", "Powai"],
    ),
    "fantasy_realm": _preset(
        timezone="UTC", locale="en",
        currency={"code": "GLD", "symbol": "◈", "decimals": 0,
                  "position": "suffix"},
        day_window=["06:00", "20:00"], night_window=["20:00", "06:00"],
        theme={"world_name": "The Realm", "club_name": "The Gilded Tavern",
               "enforcement": "the Royal Guard",
               "president_title": "High King",
               "governor_title": "Lord", "citizen_name": "subject",
               "council_name": "Small Council",
               "passport_name": "Travel Papers",
               "dirty_name": "blood gold", "clean_name": "clean gold",
               "heat_name": "notoriety"},
        regions=["Northreach", "Southlands", "Eastmark", "Westfall"],
        passport={"fee": 200, "valid_days": 180, "visa_fee": 80,
                  "visa_valid_days": 30,
                  "destinations": ["Elvenwood", "Dwarven Deep",
                                   "The Free Cities", "Dragon Coast"]},
    ),
    "cyberpunk": _preset(
        timezone="UTC", locale="en",
        currency={"code": "CRD", "symbol": "⌬", "decimals": 0,
                  "position": "prefix"},
        day_window=["08:00", "00:00"], night_window=["00:00", "08:00"],
        theme={"world_name": "Night District",
               "club_name": "Club Afterlife",
               "enforcement": "Corp Security",
               "president_title": "CEO-President",
               "governor_title": "District Boss",
               "citizen_name": "resident", "council_name": "The Board",
               "passport_name": "Transit Pass",
               "dirty_name": "untraced creds",
               "clean_name": "clean creds", "heat_name": "trace heat"},
        regions=["Downtown", "The Sprawl", "Old Town", "The Docks"],
    ),
}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def resolve_config(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """Defaults <- preset <- tenant overrides.  Pure."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    ov = dict(overrides or {})
    if "lagos_life" in ov:  # pre-rename stored tenant config
        ov.setdefault("life_sim", ov.pop("lagos_life"))
        ov.pop("lagos_life", None)
    if "monopoly" in ov:  # pre-rename board config (wave 50)
        ov.setdefault("board", ov.pop("monopoly"))
        ov.pop("monopoly", None)
    preset = str(ov.get("preset") or "")
    if preset == "septorch_wat":  # pre-rename preset key
        preset = "empire_wat"
    if preset in PRESETS:
        cfg = _deep_merge(cfg, PRESETS[preset])
        cfg["preset"] = preset
    cfg = _deep_merge(cfg, {k: v for k, v in ov.items()
                            if k != "preset"})
    if preset:
        cfg["preset"] = preset
    return cfg


_NUMERIC_RANGES: dict[str, tuple[float, float]] = {
    "governance.tax_rate_pct": (0, 90),
    "governance.tax_min_pct": (0, 90),
    "governance.tax_max_pct": (0, 90),
    "dirty.launder_fee_pct": (0, 90),
    "bank.interest_daily_pct": (0, 25),
    "markets.fee_pct": (0, 25),
    "markets.btc_fee_pct": (0, 25),
    "markets.btc_default_leverage": (0, 1000000),
    "markets.btc_max_leverage": (0, 1000000),
    "markets.btc_max_margin": (0, 10 ** 15),
    "markets.btc_max_exposure": (0, 10 ** 15),
    "markets.btc_max_positions": (0, 100000),
    "markets.btc_max_quote_age_s": (0, 86400),
    "markets.btc_maintenance_margin_pct": (0, 90),
}


def validate_patch(patch: Any) -> dict[str, Any]:
    """Validate an admin config patch; returns it or raises ValueError
    naming the bad field.  Unknown top-level keys are refused so a
    typo cannot silently do nothing."""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("config patch must be a non-empty object")
    # Wave-49 naming: pre-rename keys/preset normalize to the
    # canonical names (stored tenant configs keep working).
    patch = dict(patch)
    if "lagos_life" in patch:
        patch.setdefault("life_sim", patch.pop("lagos_life"))
        patch.pop("lagos_life", None)
    if "monopoly" in patch:  # pre-rename board config (wave 50)
        patch.setdefault("board", patch.pop("monopoly"))
        patch.pop("monopoly", None)
    if str(patch.get("preset") or "") == "septorch_wat":
        patch["preset"] = "empire_wat"
    unknown = set(patch) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    if "preset" in patch and str(patch["preset"] or "") not in \
            ("", *PRESETS):
        raise ValueError(f"unknown preset: {patch['preset']!r} "
                         f"(have: {sorted(PRESETS)})")
    if "timezone" in patch and not valid_timezone(patch["timezone"]):
        raise ValueError(f"unknown IANA timezone: {patch['timezone']!r}")
    for window in ("day_window", "night_window"):
        if window in patch:
            w = patch[window]
            if not (isinstance(w, (list, tuple)) and len(w) == 2):
                raise ValueError(f"{window} must be [start, end] HH:MM")
            parse_hhmm(w[0]); parse_hhmm(w[1])
    if "regions" in patch:
        regions = patch["regions"]
        if not (isinstance(regions, list) and 1 <= len(regions) <= 32
                and all(isinstance(r, str) and r.strip()
                        for r in regions)):
            raise ValueError("regions must be 1-32 non-empty names")
    if "daily_caps" in patch:
        caps = patch["daily_caps"]
        if not isinstance(caps, dict):
            raise ValueError("daily_caps must be an object")
        for key, value in caps.items():
            if key not in DEFAULT_CONFIG["daily_caps"]:
                raise ValueError(f"unknown daily cap category: {key}")
            if value is not None and (not isinstance(value, int)
                                      or isinstance(value, bool)
                                      or value < 0):
                raise ValueError(
                    f"daily cap {key} must be null (unlimited) "
                    f"or a non-negative integer")
    if "theme" in patch:
        theme = patch["theme"]
        if not isinstance(theme, dict):
            raise ValueError("theme must be an object")
        for key, value in theme.items():
            if key not in DEFAULT_CONFIG["theme"]:
                raise ValueError(f"unknown theme label: {key}")
            if not isinstance(value, str) or not value.strip() \
                    or len(value) > 60:
                raise ValueError(f"theme.{key} must be 1-60 chars")
    if "currency" in patch:
        cur = patch["currency"]
        if not isinstance(cur, dict):
            raise ValueError("currency must be an object")
        if "position" in cur and cur["position"] not in ("prefix",
                                                         "suffix"):
            raise ValueError("currency.position: prefix|suffix")
        if "decimals" in cur and cur["decimals"] not in (0, 2):
            raise ValueError("currency.decimals: 0|2")
    if "life_sim" in patch:
        life_cfg = patch["life_sim"]
        if not isinstance(life_cfg, dict):
            raise ValueError("life_sim must be an object")
        unknown_life = set(life_cfg) - {
            "starting_grant", "world_float", "wage_tax_pct",
            "min_wage_default", "min_wage_band",
            "policy_rate_default_pct", "policy_rate_band_pct",
            "savings_spread_pct", "bond_premium_pct",
            "bond_early_penalty_pct", "market_spread_pct",
            "max_gigs_per_day", "max_digs_per_day",
            "rent_grace_days", "election_hours", "term_days",
            "referendum_quorum_pct"}
        if unknown_life:
            raise ValueError(
                f"unknown life_sim policy keys: "
                f"{sorted(unknown_life)}")
    for dotted, (lo, hi) in _NUMERIC_RANGES.items():
        node: Any = patch
        for part in dotted.split("."):
            node = node.get(part) if isinstance(node, dict) else None
            if node is None:
                break
        if node is not None and not (isinstance(node, (int, float))
                                     and lo <= float(node) <= hi):
            raise ValueError(f"{dotted} must be {lo}-{hi}")
    return copy.deepcopy(patch)


# ── display formatting (locale/currency; display only) ──────────

_GROUP_SEP = {"de": ".", "es": ".", "pt": ".", "fr": " ",
              "ar": ",", "hi": ",", "en": ",", "ja": ","}


def format_number(amount: float, locale: str = "en",
                  decimals: int = 0) -> str:
    lang = str(locale or "en").split("-")[0].lower()
    sep = _GROUP_SEP.get(lang, ",")
    sign = "-" if amount < 0 else ""
    whole = int(abs(amount))
    digits = f"{whole:,}".replace(",", sep)
    if decimals:
        frac = int(round((abs(amount) - whole) * (10 ** decimals)))
        point = "," if sep in (".", " ") else "."
        return f"{sign}{digits}{point}{frac:0{decimals}d}"
    return f"{sign}{digits}"


def format_money(cfg: dict[str, Any], amount: float) -> str:
    """Tenant-currency display of a sparks amount.  Display only —
    the ledger unit never changes with the theme."""
    cur = cfg.get("currency") or {}
    symbol = str(cur.get("symbol") or "✦")
    num = format_number(amount, str(cfg.get("locale") or "en"),
                        int(cur.get("decimals") or 0))
    if cur.get("position") == "suffix":
        return f"{num} {symbol}"
    return f"{symbol}{num}"
