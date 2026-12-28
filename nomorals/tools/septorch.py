"""Devon Living Economy organ — Devon-native WhatsApp economy game. Benchmark credit: docs/ARENA_BENCHMARK_CREDIT.md.

Devon beats the benchmark-class floor in one plain-word surface:
wallet / bank / safe in NGN (kobo-exact), crypto + forex + stocks
spot and up-to-5x leverage, CBN policy rate + Nigeria CPI inflation
shop with quick-buy, state tickets, land across countries, and the
war loop — nuke / insurance / bunker / ICU. Plain words: "my
balance", "quick buy bunker", "long btc 50000 5x",
"buy land in ghana", "nuke <player>", "shop", "market".

Honesty rules, load-bearing:
* Play NGN only. Nothing here moves real money, real crypto, or a
  real brokerage account; every receipt says ``real_money=False``.
* Market prices come from named public rungs (Binance vision mirror
  for crypto, Frankfurter v2 for NGN forex, Yahoo chart for stocks,
  World Bank CPI, CBN MPC page for the policy rate) with provider,
  URL, fetched-at and as-of on every quote. A rung that is down is
  named down; a price is never invented, cached silently, or
  blended across providers. USDT is labelled USDT, never USD.
* State is Devon's own JSON store (``NM_SEPTORCH_STORE``, default
  ``~/.nomorals/septorch.json``), atomic under a lock, hash-chained
  ledger, op-id dedupe so a retried WhatsApp message never
  double-spends. Safe money survives a nuke; bank money is insured
  up to the policy cap; wallet cash is exposed. That ordering is
  the game.
* Caps refuse by name, never clamp: leverage >5x, oversize orders,
  secret-shaped input (refused, never echoed).
"""

from __future__ import annotations

import calendar
import contextlib
import contextvars
import inspect
import random
import tempfile
import hashlib
import json
import os
import re
import math
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..core.cross_stack_bridge import (
    bridge_identity as _bridge_identity,
    bridge_receipt as _bridge_receipt,
    canon_platform as _canon_platform,
    live_registry_canonical as _live_registry_canonical,
    registry_stamp_for_surface as _registry_stamp)

#: Injected member registry (integrator binds the live one).
#: While bound, link redeem stamps a verified m_ canonical
#: from the host surface; unbound, links stay honestly
#: operator_attested and stamps degrade, never string-trusted.
_REGISTRY: Any = None


def bind_registry(registry: Any) -> bool:
    """Bind the member registry for m_ stamping at redeem.
    Rebinding to a different registry refuses (returns
    False, keeps the first) — guild/gang pattern."""
    global _REGISTRY
    if _REGISTRY is not None and registry is not None \
            and _REGISTRY is not registry:
        return False
    if registry is not None:
        _REGISTRY = registry
    return True


def _bind_shared_registry() -> bool:
    """Runtime wiring: bind the env-configured shared
    member registry (NM_MEMBER_REGISTRY_DB /
    NM_BIND_MEMBER_REGISTRY=1) if one is configured.
    Unconfigured is honestly unbound; a configured store
    that cannot open raises rather than degrading."""
    if _REGISTRY is not None:
        return True
    from ..community.member_registry import (
        shared_member_registry)
    reg = shared_member_registry()
    return bind_registry(reg) if reg is not None else False


def _host_stamp(host: str) -> dict:
    plat, _, sender = str(host or "").partition(":")
    if not sender:
        return {}
    return _registry_stamp(
        _REGISTRY, _canon_platform(plat), sender.strip())


def _live_stamp(link: Any) -> str:
    if not isinstance(link, dict):
        return ""
    return _live_registry_canonical(
        _REGISTRY, link.get("registry_canonical"))

__all__ = ["register", "septorch", "septorch_query",
           "format_septorch_query", "SEPTORCH_ACTIONS",
           "septorch_is_write", "bulk_quotes", "CATALOG_COUNTS",
           "catalog_census",
           "PARITY_ROWS", "parity_matrix", "living_benchmark",
           "ux_card", "instant_feedback", "UX_SURFACES",
           "ux_host_plan"]

_LOCK = threading.RLock()
#: Hung-holder bound: every thread-lock and flock acquisition
#: waits at most this long, then refuses by name (retryable,
#: nothing charged) instead of queueing unboundedly behind a
#: hung holder. Per acquisition: a tap-host execution takes
#: ~7 flock acquisitions, each bounded, and the first timeout
#: aborts the door, so a hung holder costs one budget, not
#: seven. Trade price fetches happen BEFORE the main flock
#: (prefetch + freshness revalidation, see
#: _prefetch_trade_quotes), so a flock hold is one RMW, not
#: two 12s rung fetches; 45s default stays as queue slack
#: for tap executions and slow stores. Snapshots LOCK_SH,
#: writers
#: LOCK_EX: readers no longer exclude each other, only
#: writers (a continuous reader stream can still starve a
#: polling writer into its bounded refusal — flock has no
#: fairness queue; SH holds are one _load, so the stream
#: must be sustained to matter, named).
#: Operator override NM_SEPTORCH_LOCK_TIMEOUT_S, finite
#: (0, 600]; invalid values fail closed by name, never
#: silently fall back to unbounded or to the default.
_LOCK_TIMEOUT_S = 45.0
_UA = "nomorals-devon-septorch/1.0"
_TIMEOUT = 12

#: Play economy, kobo-exact (100 kobo = 1 NGN).
STARTING_NGN = 1_000_000
MAX_LEVERAGE = 5
NUKE_COST_NGN = 250_000
NUKE_COOLDOWN_S = 3600
INSURANCE_PREMIUM_PCT = 2          # of bank balance, per policy
INSURANCE_CAP_NGN = 2_000_000
ICU_COST_NGN = 50_000
TICKET_PRICE_NGN = 5_000
MAX_ORDER_NGN = 50_000_000
MAX_QTY = 1_000_000
SEASON_DAYS = 30
SEASON_EPOCH = 1767225600  # 2026-01-01T00:00:00Z
MAX_BULK_QUOTES = 50
MAX_BULK_QTY = 50          # per bulk-buy order, refused not clamped
MAX_INVENTORY_PER_ITEM = 500  # holding cap, refused not clamped
BULK_QTY_BUTTONS = (1, 5, 10, 25)
#: Muster Yard bulk units: train = permanent army, hire =
#: specialists landing in existing inventory (bodyguard
#: blocks assassins, mercenary is war power, guard-dog is
#: presence defense). trainall/hireall resolve max =
#: min(slots to cap, affordable, order-cap qty, per-order
#: cap) server-side inside the lock; client max is never
#: trusted. Quote binds qty+unit+total; confirm executes
#: exactly that, atomic, or charges nothing. Qty above
#: slots refuses whole with a fill-cap quote (empty slots
#: is not max reached); already-at-max is a named no-op,
#: never legacy qty 0 -> 1.
MAX_UNIT_QTY = 500        # per unit order, refused not clamped
TRAIN_UNITS = {
    "recruit": {"name": "Recruit", "base_ngn": 10_000,
                "power": 2, "cap": 500},
    "soldier": {"name": "Soldier", "base_ngn": 40_000,
                "power": 8, "cap": 300},
    "commando": {"name": "Commando", "base_ngn": 150_000,
                 "power": 30, "cap": 100},
    "pilot": {"name": "Pilot", "base_ngn": 400_000,
              "power": 80, "cap": 50},
    # Mech troopers: same measured 5k NGN/power as the rest of
    # the yard, low caps; mech power also feeds presence
    # defense (assassin/kidnap) and war army bonus.
    "mech-trooper": {"name": "Mech Trooper",
                     "base_ngn": 300_000, "power": 60,
                     "cap": 40, "mech": True},
    "mech-lancer": {"name": "Mech Lancer",
                    "base_ngn": 750_000, "power": 150,
                    "cap": 20, "mech": True},
    "mech-titan": {"name": "Mech Titan",
                   "base_ngn": 2_000_000, "power": 400,
                   "cap": 8, "mech": True},
}
#: 10 functional vehicles (armoury roster, not shop slugs, so
#: the 659 catalog denominator does not move): speed cuts
#: movement fare/time, armor is presence defense (capped),
#: caps refused not clamped, quote-confirm atomic buy.
VEHICLES = {
    "scout-bike": {"name": "Scout Bike", "base_ngn": 80_000,
                   "power": 0, "speed": 3, "cap": 20,
                   "terrain": "land"},
    "armoured-tricycle": {"name": "Armoured Tricycle",
                          "base_ngn": 150_000, "power": 3,
                          "speed": 2, "cap": 15,
                          "terrain": "land"},
    "patrol-pickup": {"name": "Patrol Pickup",
                      "base_ngn": 400_000, "power": 5,
                      "speed": 4, "cap": 12,
                      "terrain": "land"},
    "apc": {"name": "APC", "base_ngn": 900_000, "power": 12,
            "speed": 3, "cap": 8, "terrain": "land"},
    "artillery-truck": {"name": "Artillery Truck",
                        "base_ngn": 1_200_000, "power": 8,
                        "speed": 2, "cap": 6,
                        "terrain": "land"},
    "gun-boat": {"name": "Gun Boat", "base_ngn": 1_500_000,
                 "power": 10, "speed": 5, "cap": 5,
                 "terrain": "water"},
    "battle-tank": {"name": "Battle Tank",
                    "base_ngn": 2_000_000, "power": 25,
                    "speed": 2, "cap": 5, "terrain": "land"},
    "attack-helicopter": {"name": "Attack Helicopter",
                          "base_ngn": 3_000_000, "power": 5,
                          "speed": 7, "cap": 4,
                          "terrain": "air"},
    "mech-carrier": {"name": "Mech Carrier",
                     "base_ngn": 5_000_000, "power": 20,
                     "speed": 4, "cap": 2, "terrain": "land",
                     "note": "+10% movement fare discount"},
    "stealth-jet": {"name": "Stealth Jet",
                    "base_ngn": 6_000_000, "power": 0,
                    "speed": 9, "cap": 3, "terrain": "air"},
}
#: Special awakening: sequential, army-power gated, one-time
#: each (already-awakened refused not charged — no buff farm).
#: Buffs are connected: defense, movement discount/time, war
#: army-bonus multiplier (bonus itself capped).
AWAKENING_TIERS = (
    {"tier": "spark", "cost_ngn": 200_000, "army_power_req": 100,
     "defense": 5, "move_discount_pct": 10, "war_mult": 1.0},
    {"tier": "surge", "cost_ngn": 750_000, "army_power_req": 500,
     "defense": 12, "move_discount_pct": 20, "war_mult": 1.5},
    {"tier": "nova", "cost_ngn": 2_000_000,
     "army_power_req": 1500, "defense": 25,
     "move_discount_pct": 30, "war_mult": 2.0},
)
#: Kidnapping/ransom, assassin-grade anti-farm: contract cost
#: sink exceeds max ransom received (70% of cap), so capture
#: is pressure/restriction, never a money farm. Same-country
#: only (movement is the approach), one captive per captor,
#: 24h captor cooldown, 72h target immunity after release,
#: 24h captivity expiry auto-releases (lazy).
KIDNAP_COST_NGN = 400_000
KIDNAP_RANSOM_CAP_NGN = 500_000
KIDNAP_RANSOM_RECEIVED_PCT = 70
KIDNAP_COOLDOWN_S = 24 * 3600
KIDNAP_IMMUNITY_S = 72 * 3600
KIDNAP_EXPIRY_S = 24 * 3600
ESCAPE_COST_NGN = 100_000
MOVE_HUBS = ("nigeria", "ghana", "kenya", "south-africa",
             "egypt", "morocco", "uae", "uk", "usa", "germany",
             "japan", "india", "brazil", "australia")
HIRE_UNITS = {
    "bodyguard": {"name": "Bodyguard", "power": 0, "cap": 100,
                  "note": "blocks assassin, consumed"},
    "guard-dog": {"name": "Guard Dog", "power": 15,
                  "cap": 100, "note": "presence defense"},
    "mercenary": {"name": "Mercenary", "power": 30,
                  "cap": 100, "note": "war strike power"},
}
_UNIT_ALIASES = {"mech": "mech-trooper",
                 "mechs": "mech-trooper",
                 "mech-troopers": "mech-trooper",
                 "lancer": "mech-lancer",
                 "titan": "mech-titan",
                 "recruits": "recruit", "soldiers": "soldier",
                 "commandos": "commando", "pilots": "pilot",
                 "bodyguards": "bodyguard",
                 "guard-dogs": "guard-dog", "dog": "guard-dog",
                 "mercenaries": "mercenary", "merc": "mercenary"}
#: State-effect items are not quantity-repeatable: buying x5
#: bunker/icu/insurance has no honest meaning. Everything else
#: lands in inventory/tickets/shield-days, bulk-buys atomically.
_NON_REPEATABLE = frozenset({"bunker", "bunker2",
                             "icu", "insurance"})
CLAN_MAX_MEMBERS = 50
CLAN_CREATE_NGN = 100_000
WAR_MIN_STAKE_NGN = 50_000
WAR_MAX_STAKE_NGN = 5_000_000
WAR_ACCEPT_WINDOW_S = 24 * 3600
WAR_BURN_PCT = 5            # pot sink: wash-farming costs
WAR_STRIKE_COOLDOWN_S = 3600
WAR_TARGET_IMMUNITY_S = 3600
WAR_MAX_STRIKES_PER_PLAYER = 10
WAR_BASIC_STRIKE_NGN = 10_000
ALLIANCE_CREATE_NGN = 250_000
ALLIANCE_MAX_CLANS = 10
ALLIANCE_INVITE_WINDOW_S = 24 * 3600
EX_ALLY_WAR_COOLDOWN_S = 24 * 3600
TOURNEY_SIZES = (4, 8, 16)
TOURNEY_MIN_ENTRY_NGN = 50_000
TOURNEY_MAX_ENTRY_NGN = 5_000_000
TOURNEY_MATCH_HOURS = 24
RANKED_MIN_STAKE_NGN = 10_000
RANKED_MAX_STAKE_NGN = 2_000_000
RANKED_START = 1200
RANKED_K = 32
RANKED_PAIR_COOLDOWN_S = 24 * 3600
RANKED_QUEUE_WINDOW_S = 3600
_TIERS = ((2400, "God"), (2100, "Grandmaster"), (1900, "Master"),
          (1700, "Diamond"), (1550, "Platinum"), (1400, "Gold"),
          (1250, "Silver"), (0, "Bronze"))
_WAR_ITEM_POWER = {"missile": 25, "emp": 20, "jammer": 15,
    "spy-satellite": 15, "mercenary": 30, "tank": 35,
    "fighter-jet": 45, "warship": 50, "drone-strike": 20,
    "nuke": 60}
#: Wave15 assassins/depot balance, measured not vibes: every
#: tier's max loot RECEIVED is strictly below contract cost, so
#: assassination can never be a money farm (benchmark proves
#: it); stolen is also capped at 10% of target net worth, target
#: immunity follows the target across attackers, attacker
#: cooldown follows the attacker across clans/targets.
ASSASSIN_TIERS = {
    "shadow": {"cost_ngn": 150_000, "power": 40,
               "loot_cap_ngn": 60_000},
    "viper": {"cost_ngn": 350_000, "power": 65,
              "loot_cap_ngn": 120_000},
    "phantom": {"cost_ngn": 700_000, "power": 90,
                "loot_cap_ngn": 200_000},
}
ASSASSIN_COOLDOWN_S = 6 * 3600
ASSASSIN_TARGET_IMMUNITY_S = 12 * 3600
ASSASSIN_NEW_PLAYER_GRACE_S = 24 * 3600
ASSASSIN_MAX_LOSS_PCT_NET = 10
#: Counterplay presence scores (not consumed); bodyguard is
#: consumed and blocks outright, shield/bunker2 block outright.
_ASSASSIN_DEFENSE = {"bunker1": 35, "guard-dog": 15,
    "watchtower": 15, "cctv": 10, "air-defense": 10,
    "sandbags": 5}
#: Depot: capped, raidable (assassin takes a slice), withdraw
#: fee is a named sink. Safe stays safest; depot beats wallet
#: for items/cash at a price. Stored items are unusable in war
#: until taken out — protection trades against readiness.
DEPOT_CASH_CAP_NGN = 2_000_000
DEPOT_WITHDRAW_FEE_PCT = 2
DEPOT_ITEM_CAP = 200
#: Tickets batch (reward suggestions / retroactive decoration /
#: hunt / business / daily / upgrade / rebalance / tools
#: stacking / random petroleum ecosystem), breaker-measured:
#: every repeatable mint is a named faucet inside ONE combined
#: cap; multipliers help reach a cap, never raise it. Random
#: outcomes are seeded by (player, action, attempt ordinal) —
#: never op_id — so replay returns the original outcome and a
#: new op_id cannot reroll a consumed entitlement.
FAUCET_CAP_NGN_DAY = 75_000      # combined, rolling 24h
DAILY_BASE_NGN = 5_000
DAILY_STREAK_STEP_NGN = 500
DAILY_MAX_NGN = 10_000
HUNT_ZONES = {
    "savanna": {"name": "Savanna", "cost_ngn": 2_000,
                "loot_cap_ngn": 25_000},
    "forest": {"name": "Forest", "cost_ngn": 10_000,
               "loot_cap_ngn": 25_000},
    "deep": {"name": "Deep Wilds", "cost_ngn": 50_000,
             "loot_cap_ngn": 50_000},
}
#: Published loot table: (roll_below_of_10000, loot x cost).
#: Gross EV = 0.86x cost before tools bonus (cap +40% loot).
HUNT_LOOT_TABLE = ((4000, 0.2), (7500, 0.8), (9500, 1.5),
                   (10000, 4.0))
HUNT_COOLDOWN_S = 2 * 3600
HUNT_MAX_PER_DAY = 6
HUNT_NET_CAP_NGN_DAY = 20_000
BUSINESS_INCOME_PCT_DAY = 2      # of effective invested capital
BUSINESS_CAP_NGN_DAY = 25_000    # aggregate, never per business
BUSINESS_TAX_PCT = 10            # named sink on gross
BUSINESS_ACCRUAL_CAP_DAYS = 3
BUSINESS_MAX_PER_SLUG = 20
UPGRADE_MAX_LEVEL = 5
UPGRADE_COST_GROWTH = 1.8        # geometric sink
TOOLS_BONUS_CAP_PCT = 40         # category cap, additive
TOOLS_PER_SLUG_CAP_PCT = 15
PETROLEUM_DRILL_NGN = 100_000
PETROLEUM_WET_PCT = 65           # published dry-hole odds
PETROLEUM_RESERVE_MULT = 1.15    # lifetime gross <=115% cost
PETROLEUM_CAP_NGN_DAY = 30_000
PETROLEUM_RIG_CAP_PER_COUNTRY = 5
PETROLEUM_ENV_FEE_PCT = 5        # named sink on gross
SUGGEST_BOUNTY_NGN = 5_000
SUGGEST_VOTES_TO_ADOPT = 5
SUGGEST_MAX_PER_DAY = 3
REBALANCE_COOLDOWN_S = 7 * 86400
DECORATIONS = (
    ("first-steps", "First Steps", "joined the living economy"),
    ("millionaire", "Millionaire", "net worth >= NGN2,000,000"),
    ("tycoon", "Tycoon", "net worth >= NGN10,000,000"),
    ("landlord", "Landlord", "owns land"),
    ("estate", "Estate", "owns 5+ plots"),
    ("commander", "Commander", "army power >= 100"),
    ("warlord", "Warlord", "army power >= 1000"),
    ("house-member", "House Member", "in a gang/clan"),
    ("season-star", "Season Star", "season points >= 100"),
    ("ranked-ace", "Ranked Ace", "rating >= 1400"),
    ("fleet-owner", "Fleet Owner", "owns a vehicle"),
    ("awakened", "Awakened", "awakening level >= 1"),
    ("collector", "Collector", "inventory units >= 50"),
    ("ticket-holder", "Ticket Holder", "tickets >= 5"),
    ("entrepreneur", "Entrepreneur", "owns a business"),
    ("oil-baron", "Oil Baron", "owns a wet petroleum rig"),
    ("hunter", "Hunter", "hunts >= 10"),
    ("streak-keeper", "Streak Keeper", "daily streak >= 7"),
)
_SEASON_POINTS = {"buy": 10, "sell": 10, "long": 15, "short": 15,
    "close": 15, "quick_buy": 5, "ticket_buy": 5, "land_buy": 25,
    "train": 5, "hire": 5, "trainall": 10, "hireall": 10,
    "land_sell": 10, "rent": 5, "nuke": 50, "bunker": 10,
    "insurance": 5, "icu": 5, "transfer": 2,
    "clan_deposit": 5, "war_accept": 10, "war_strike": 10,
    "alliance_deposit": 5, "tourney_join": 10,
    "tourney_strike": 10, "ranked_strike": 10, "assassinate": 25,
    "depot_deposit": 2, "depot_store": 2,
    "vehicle_buy": 5, "awaken": 25, "move": 5,
    "hunt_go": 5, "business_buy": 10, "daily_claim": 2,
    "upgrade": 10, "petroleum_drill": 10, "suggest": 2}

#: V4 catalog hundreds: admission is quote-rung truth at trade
#: time (delisted/down named rung_down, never invented price).
_CRYPTO = ("BTC ETH SOL BNB XRP ADA DOGE TRX LINK AVAX DOT LTC BCH "
 "NEAR UNI ATOM XLM ETC FIL HBAR APT ARB OP INJ SUI SEI TIA PEPE SHIB "
 "WIF BONK FLOKI POL ICP VET ALGO SAND MANA AXS GALA THETA XTZ EOS "
 "AAVE COMP SNX CRV LDO GMX DYDX 1INCH SUSHI YFI ZRX ENJ CHZ BAT KAVA "
 "ROSE ZIL ONE CELO QTUM WAVES DASH ZEC NEO ONT IOST ICX OMG LRC ANKR "
 "BAND STORJ GLM RLC NMR KNC BAL CVC MTL OGN REEF COTI CELR SKL CTSI "
 "CHR ALPHA DENT HOT WIN BTT JST SUN TLM ALICE PYR RARE AUDIO ENS LPT "
 "APE GMT IMX MAGIC BLUR ID ARKM WLD PYTH JTO JUP DYM STRK ZK IO ZRO "
 "LISTA EIGEN ENA ETHFI OMNI REZ BB NOT DOGS HMSTR CATI NEIRO TURBO "
 "BRETT POPCAT MEW MOG GOAT PNUT MOODENG SPX FET RENDER TAO ONDO "
 "PENDLE ORDI RUNE STX CORE FLOW").split()
_FX_NGN = ("USD EUR GBP CHF JPY AUD NZD CAD CNY INR ZAR GHS KES EGP "
 "MAD AED SAR QAR KWD TRY RUB BRL MXN ARS CLP COP PEN SEK NOK DKK "
 "PLN CZK HUF RON BGN ISK ILS PHP IDR MYR SGD HKD TWD THB VND PKR "
 "BDT LKR NPR MMK KHR UGX TZS ZMW AOA XOF XAF RWF MZN BWP").split()
_FX_MAJ = ("EURUSD GBPUSD USDJPY USDCHF AUDUSD NZDUSD USDCAD EURGBP "
 "EURJPY GBPJPY EURCHF AUDJPY CADJPY CHFJPY NZDJPY EURAUD GBPAUD "
 "EURCAD GBPCAD AUDNZD EURSEK USDSEK USDNOK USDDKK USDPLN USDMXN "
 "USDZAR USDTRY USDCNY USDINR").split()
_STOCKS = ("AAPL MSFT NVDA AVGO ORCL CRM ADBE AMD INTC CSCO ACN IBM "
 "NOW INTU AMAT MU LRCX ADI TXN QCOM GOOGL GOOG META AMZN NFLX TSLA "
 "BKNG ABNB UBER LYFT DASH SHOP XYZ PYPL COIN HOOD RBLX EA TTWO SNAP "
 "JPM BAC WFC C GS MS SCHW BLK AXP V MA COF USB PNC TFC BK STT CME "
 "ICE SPGI UNH JNJ LLY ABBV MRK TMO ABT DHR BMY AMGN GILD CVS CI ELV "
 "ISRG SYK BSX MDT REGN VRTX WMT COST HD LOW MCD SBUX NKE TGT TJX PG "
 "KO PEP PM MO CL EL MDLZ GIS KMB DIS XOM CVX COP SLB EOG MPC PSX "
 "VLO OXY HAL LIN SHW FCX NEM DOW NUE APD ECL SO NEE CAT DE GE HON "
 "UNP UPS FDX MMM BA RTX LMT NOC GD EMR ETN ITW CSX NSC DAL UAL SPY "
 "QQQ DIA IWM VTI VOO IVV GLD SLV USO TLT IEF LQD HYG XLF XLK XLE "
 "XLV ARKK EEM").split()
#: NGX (Nigerian Exchange) listed names, official NGX REST
#: rung (doclib.ngxgroup.com, whole market one call), NGN unit.
#: Yahoo .LG is dead (404 proven 2026-12-26), never substituted.
_NGX = ("DANGCEM MTNN GTCO ZENITHBANK ACCESSCORP UBA FBNH STANBIC "
 "BUAFOODS BUACEMENT SEPLAT ARADEL TOTALNG OANDO CONOIL ETERNA "
 "NESTLE NB GUINNESS DANGSUGAR FLOURMILL HONYFLOUR PZ UNILEVER "
 "CADBURY VITAFOAM CHAMPION INTBREW NASCON PRESCO OKOMUOIL LIVESTOCK "
 "TRANSCORP UACN JBERGER WAPCO ASHAKACEM CCNN AIICO CORNERST CUSTODIAN "
 "MANSARD NEM LASACO SOVRENINS ROYALEX WEMABANK FIDELITYBK JAIZBANK "
 "UNITYBNK STERLINGNG FCMB ETI AFRIPRUD UCAP NGXGROUP MEYER CUTIX "
 "CHAMS CWG DAARCOMM TIP AIRTELAFRI MTNNG").split()
#: Declared V4 market catalog, in admission order.  A display
#: symbol may legitimately exist in two markets (DASH crypto
#: and stock; NEM stock and NGX): canonical keys qualify only
#: those collisions, so no declared entry is overwritten.
_MARKET_DECLARED = (
    [("crypto", _s, _s + "USDT") for _s in _CRYPTO]
    + [("forex", _c + "NGN", _c + "/NGN") for _c in _FX_NGN]
    + [("forex", _s, _s[:3] + "/" + _s[3:]) for _s in _FX_MAJ]
    + [("stock", _s, _s) for _s in _STOCKS]
    + [("ngx", _s, _s) for _s in _NGX])
_MARKET_SYMBOL_KINDS: dict[str, list[str]] = {}
for _kind, _sym, _rung in _MARKET_DECLARED:
    _MARKET_SYMBOL_KINDS.setdefault(_sym, []).append(_kind)
MARKETS: dict[str, tuple[str, str]] = {}
for _kind, _sym, _rung in _MARKET_DECLARED:
    _key = (f"{_kind}:{_sym}"
            if len(_MARKET_SYMBOL_KINDS[_sym]) > 1 else _sym)
    MARKETS[_key] = (_kind, _rung)
#: Bare symbols in pre-census stores resolved to the last
#: declared kind because it overwrote the earlier entry.
#: Legacy holdings/positions keep that meaning; new bare
#: quotes/trades refuse as ambiguous instead of guessing.
_LEGACY_MARKET_KEYS = {
    _sym: f"{_kinds[-1]}:{_sym}"
    for _sym, _kinds in _MARKET_SYMBOL_KINDS.items()
    if len(_kinds) > 1}
_SHOP_ROWS = [
 ("defense","bunker bunker2 shield sandbags watchtower air-defense missile-defense vault safe-upgrade guard-dog"),
 ("health","icu medkit antibiotics vaccine clinic-bed ambulance surgery health-insurance vitamins therapy"),
 ("food","rice-bag beans-bag garri yam-crate livestock water-tank borehole freezer food-store restaurant-meal"),
 ("energy","generator solar inverter battery fuel-tank gas-plant wind-turbine hydro-dam power-bank diesel"),
 ("transport","bicycle motorcycle keke car suv truck bus boat helicopter private-jet"),
 ("business","factory shop-stall supermarket warehouse farm poultry-farm fish-pond bakery hotel office-block"),
 ("tech","phone laptop server mining-rig drone cctv satellite-dish fiber-line ai-assistant data-center"),
 ("luxury","wristwatch gold-chain designer-shoes perfume sports-car yacht mansion penthouse art-piece diamond"),
 ("tools","toolbox drill excavator crane tractor welding-kit chainsaw ladder scaffolding cement-mixer"),
 ("war","nuke missile emp jammer spy-satellite mercenary tank fighter-jet warship drone-strike"),
 ("services","insurance ticket lawyer accountant bodyguard driver cleaner chef tutor visa-agent"),
 ("collectibles","football-card vinyl-record comic-book rare-coin stamp-album trophy jersey signed-ball antique-clock gemstone")]
SHOP: dict[str, dict[str, Any]] = {}
for _cat,_items in _SHOP_ROWS:
    for _i,_slug in enumerate(_items.split()):
        SHOP[_slug] = {"name": _slug.replace("-"," ").title(),
            "base_ngn": (5_000,25_000,100_000,400_000,1_500_000)[_i % 5] * (1+_i//5),
            "kind": _cat}
SHOP.update({
 "bunker":{"name":"Bunker (level 1)","base_ngn":300_000,"kind":"defense"},
 "bunker2":{"name":"Bunker upgrade (level 2)","base_ngn":450_000,"kind":"defense"},
 "insurance":{"name":"Bank insurance policy","base_ngn":0,"kind":"services"},
 "icu":{"name":"ICU treatment","base_ngn":ICU_COST_NGN,"kind":"health"},
 "ticket":{"name":"State ticket","base_ngn":TICKET_PRICE_NGN,"kind":"services"},
 "nuke":{"name":"Nuke","base_ngn":NUKE_COST_NGN,"kind":"war"},
 "shield":{"name":"Air shield (24h)","base_ngn":80_000,"kind":"defense"},
 "generator":{"name":"Generator","base_ngn":150_000,"kind":"energy"},
 "solar":{"name":"Solar array","base_ngn":220_000,"kind":"energy"},
 "factory":{"name":"Factory","base_ngn":900_000,"kind":"business"},
 "bodyguard":{"name":"Bodyguard","base_ngn":60_000,"kind":"services"},
 "guard-dog":{"name":"Guard Dog","base_ngn":30_000,"kind":"defense"}})
_LAND = ("nigeria ghana kenya south-africa egypt morocco ethiopia "
 "tanzania uganda angola cameroon cote-divoire senegal zambia zimbabwe "
 "botswana rwanda mozambique uk france spain italy netherlands "
 "switzerland sweden norway denmark ireland portugal poland greece "
 "germany china japan india south-korea singapore thailand vietnam "
 "indonesia malaysia philippines pakistan bangladesh sri-lanka nepal "
 "usa canada mexico argentina chile colombia peru venezuela ecuador "
 "uruguay paraguay bolivia guatemala panama brazil uae saudi-arabia "
 "qatar kuwait israel turkey iran iraq jordan lebanon oman australia "
 "new-zealand fiji").split()
COUNTRIES: dict[str, tuple[int,int,int]] = {
 c:(100-(i%5)*10, 300_000+(i%10)*250_000, 3_000+(i%10)*2_500)
 for i,c in enumerate(_LAND)}
COUNTRIES.update({"nigeria":(100,300_000,3_000),"ghana":(60,450_000,4_200),
 "kenya":(60,500_000,4_800),"south-africa":(50,700_000,6_500),
 "egypt":(50,650_000,6_000),"morocco":(40,800_000,7_400),
 "uae":(30,2_500_000,26_000),"uk":(30,3_000_000,30_000),
 "usa":(40,3_500_000,36_000),"canada":(40,2_800_000,28_000),
 "germany":(30,3_200_000,31_000),"japan":(30,3_400_000,33_000),
 "india":(60,900_000,8_600),"brazil":(50,1_100_000,10_400),
 "australia":(40,2_600_000,26_500)})
CATALOG_COUNTS = {"markets":len(MARKETS),"crypto":len(_CRYPTO),
 "forex":len(_FX_NGN)+len(_FX_MAJ),"stocks":len(_STOCKS),
 "shop":len(SHOP),"land":len(COUNTRIES),"ngx":len(_NGX),
 "total":len(MARKETS)+len(SHOP)+len(COUNTRIES)}

def _market_display(key: str) -> str:
    return key.split(":", 1)[1] if ":" in key else key


def _resolve_market(raw: Any, *, legacy: bool = False):
    """Canonical market key or a named bad_input refusal.

    Qualified ``kind:SYMBOL`` always names one entry.  A bare
    colliding symbol is ambiguous for new work; ``legacy``
    preserves the pre-census overwrite meaning for stored
    holdings/positions only.  Garbage is never echoed.
    """
    if not isinstance(raw, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "symbol must be text — use "
                         "action=catalog&query=...",
                "real_money": False}
    sym = raw.strip().upper().replace("/", "")
    if not sym or len(sym) > 32 or any(
            ord(c) < 32 for c in sym):
        return {"ok": False, "error_kind": "bad_input",
                "error": "symbol must be 1-32 printable chars",
                "real_money": False}
    if ":" in sym:
        kind, _, display = sym.partition(":")
        key = f"{kind.lower()}:{display}"
        if key in MARKETS:
            return key
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown qualified symbol — use "
                         "action=catalog&query=...",
                "real_money": False}
    if sym in MARKETS:
        return sym
    kinds = _MARKET_SYMBOL_KINDS.get(sym, [])
    if len(kinds) > 1:
        if legacy:
            return _LEGACY_MARKET_KEYS[sym]
        choices = ", ".join(f"{k}:{sym}" for k in kinds)
        return {"ok": False, "error_kind": "bad_input",
                "error": f"ambiguous symbol {sym} — qualify "
                         f"as one of: {choices}",
                "real_money": False}
    return {"ok": False, "error_kind": "bad_input",
            "error": "unknown symbol — use "
                     "action=catalog&query=...",
            "real_money": False}


def _catalog_census_inner() -> dict[str, Any]:
    """Reconcile declared V4 entries with reachable entries.

    Every declared market/shop/land entry must be reachable
    exactly once under a canonical id; colliding display
    symbols are named with their qualified ids, never
    silently overwritten or double-counted.
    """
    declared: dict[str, int] = {}
    for kind, _sym, _rung in _MARKET_DECLARED:
        declared[kind] = declared.get(kind, 0) + 1
    reachable: dict[str, int] = {}
    for kind, _rung in MARKETS.values():
        reachable[kind] = reachable.get(kind, 0) + 1
    problems = []
    if declared != reachable:
        problems.append("declared market counts do not "
                        "reconcile with reachable markets")
    if len(MARKETS) != len(_MARKET_DECLARED):
        problems.append("canonical market ids are not "
                        "one per declared entry")
    if CATALOG_COUNTS["total"] != (
            len(MARKETS) + len(SHOP) + len(COUNTRIES)):
        problems.append("catalog total does not reconcile")
    collisions = [
        {"symbol": sym,
         "canonical_ids": [f"{k}:{sym}" for k in kinds]}
        for sym, kinds in sorted(_MARKET_SYMBOL_KINDS.items())
        if len(kinds) > 1]
    return {"declared_markets": declared,
            "reachable_markets": reachable,
            "markets": len(MARKETS), "shop": len(SHOP),
            "land": len(COUNTRIES),
            "total": CATALOG_COUNTS["total"],
            "collisions": collisions,
            "legacy_bare_symbols": dict(_LEGACY_MARKET_KEYS),
            "problems": problems,
            "complete": not problems, "silent_drops": 0}


#: Many shops, categories, browse — cover everything. Septorch
#: floor has one shop list; Devon has a market of shops: 12
#: living-market category shops (120 items) + 4 exchange shops
#: (crypto/forex/stocks/NGX, 464 symbols) + land shop (75
#: countries) = every catalog entry reachable by browsing, with
#: distinct canonical ids (shop:/market:/land:) so aliases and
#: creative shop names contribute 0 to coverage. Market rows
#: carry no invented price: price_state names the live rung and
#: quote comes first. Browse is a public catalog read — player
#: balances/held counts never ride a browse row, group or DM.
_SHOP_DEPARTMENTS = (
    ("living", "Devon Living Market"),
    ("exchange", "Devon Exchange Row"),
    ("land", "Devon World Plots"),
)
_CATEGORY_SHOPS = (
    ("defense", "Devon Aegis Yard"),
    ("health", "Devon Clinic Row"),
    ("food", "Devon Chop Market"),
    ("energy", "Devon Power Yard"),
    ("transport", "Devon Motor Park"),
    ("business", "Devon Enterprise Row"),
    ("tech", "Devon Circuit Stall"),
    ("luxury", "Devon Shine Gallery"),
    ("tools", "Devon Workshop Row"),
    ("war", "Devon Arsenal Row"),
    ("services", "Devon Service Desk"),
    ("collectibles", "Devon Treasure Shelf"),
)
_EXCHANGE_SHOPS = (
    ("crypto", "Devon Coin Bazaar"),
    ("forex", "Devon Naira Bridge"),
    ("stock", "Devon Equity Yard"),
    ("ngx", "Devon Lagos Board"),
)
#: shop_id -> {name, department, category}
SHOPS: dict[str, dict[str, str]] = {}
for _cat, _name in _CATEGORY_SHOPS:
    SHOPS[_cat] = {"name": _name, "department": "living",
                   "category": _cat}
for _kind, _name in _EXCHANGE_SHOPS:
    SHOPS[_kind] = {"name": _name, "department": "exchange",
                    "category": _kind}
SHOPS["land"] = {"name": "Devon World Plots",
                 "department": "land", "category": "land"}
#: Cross-shop index: every other Devon shop, named with its own
#: currency/honesty class. Listed, never merged into the septorch
#: 659 denominator or totals; bought only through its own organ.
#: Real-money commerce/deals stay verbally separate from play.
OTHER_DEVON_SHOPS = (
    {"shop": "arena-floor", "organ": "arena/septorch_floor.py",
     "items": 292, "currency": "coins", "real_money": False,
     "note": "separate economy, same names different prices"},
    {"shop": "games-coin", "organ": "games/economy.py",
     "items": 20, "currency": "coins", "real_money": False,
     "note": "category = game field"},
    {"shop": "games-gear", "organ": "games/gear.py",
     "items": 76, "currency": "coins", "real_money": False,
     "note": "weapon/armor/trinket/sets; raid-only never sold"},
    {"shop": "games-gem", "organ": "games/economy.py",
     "items": 5, "currency": "gems", "real_money": False,
     "note": "gems never sold for real money"},
    {"shop": "group-status", "organ": "community/group_economy.py",
     "items": 7, "currency": "sparks", "real_money": False,
     "note": "sparks not redeemable for cash"},
    {"shop": "arena-markets", "organ": "arena/markets.py",
     "items": 14, "currency": "simulation", "real_money": False,
     "note": "seeded simulation, named"},
    {"shop": "arena-land", "organ": "arena/land.py",
     "items": 8, "currency": "tenant", "real_money": False,
     "note": "scarcity/sold-out named"},
    {"shop": "commerce-real", "organ": "tools/commerce.py",
     "items": None, "currency": "real_money_minor_units",
     "real_money": True,
     "note": "REAL money, credentials-gated, never faked, "
             "never blended with play shops"},
    {"shop": "deals-sites", "organ": "tools/deals.py",
     "items": 10, "currency": "real_marketplace_prices",
     "real_money": True,
     "note": "prices as returned by sites"},
    {"shop": "plugin-marketplace", "organ": "plugins/marketplace.py",
     "items": None, "currency": "install_gated",
     "real_money": False,
     "note": "install gated by plugin self-tests"},
)
#: Browse aliases resolve to a shop/department, never count as
#: extra shops or extra coverage.
_BROWSE_ALIASES = {
    "stocks": "stock", "equities": "stock", "fx": "forex",
    "coins": "crypto", "countries": "land", "plots": "land",
    "items": "living", "market": "exchange", "markets": "exchange",
    "all": "", "everything": "", "catalog": "",
}
_BROWSE_SORTS = ("name", "price_asc", "price_desc", "category")
MAX_BROWSE_LIMIT = 50
MAX_BROWSE_PAGE = 10_000
MAX_BROWSE_QUERY = 64



def catalog_census() -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_catalog_census_inner(), _s)


def _fold(text: Any) -> str:
    """Diacritic/case-insensitive search fold (Àpò == apo)."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s
                if not unicodedata.combining(c)
                and unicodedata.category(c) != "Cf")
    return " ".join(s.replace("-", " ").replace("_", " ")
                    .split()).casefold()


def _browse_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Every catalog entry exactly once, canonical-id keyed."""
    rows = []
    for slug, v in sorted(SHOP.items()):
        cat = v["kind"]
        rows.append({
            "id": f"shop:{slug}", "slug": slug, "name": v["name"],
            "shop": cat, "shop_name": SHOPS[cat]["name"],
            "department": "living", "category": cat,
            "price_ngn": _shop_price(state, slug),
            "price_state": "shop_inflation_index",
            "repeatable": slug not in _NON_REPEATABLE,
            "max_qty": MAX_BULK_QTY,
            "next": f"shop_quote item={slug} qty=1"})
    for sym, (mk, pair) in sorted(MARKETS.items()):
        rows.append({
            "id": f"market:{sym}", "slug": sym,
            "symbol": _market_display(sym),
            "canonical_id": sym, "name": sym,
            "shop": mk, "shop_name": SHOPS[mk]["name"],
            "department": "exchange", "category": mk,
            "pair": pair, "price_ngn": None,
            "price_state": "live_rung_quote_first",
            "next": f"quote symbol={sym}"})
    for ctry, (plots, price, rent) in sorted(COUNTRIES.items()):
        rows.append({
            "id": f"land:{ctry}", "slug": ctry,
            "name": ctry.replace("-", " ").title(),
            "shop": "land", "shop_name": SHOPS["land"]["name"],
            "department": "land", "category": "land",
            "plots": plots,
            "price_ngn": int(round(
                price * state["inflation_index"])),
            "rent_ngn_day": rent,
            "price_state": "land_inflation_index",
            "next": f"land_buy country={ctry}"})
    return rows


def _browse_page_params(page: Any, limit: Any):
    """Strict pagination: refused by name, never clamped.
    Integral floats accepted (endpoint coerces numbers)."""
    out = []
    for label, raw, cap, dflt in (
            ("page", page, MAX_BROWSE_PAGE, 1),
            ("limit", limit, MAX_BROWSE_LIMIT, 20)):
        if raw is None or (type(raw) is str and raw == ""):
            raw = dflt
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) \
                or (isinstance(raw, float)
                    and (not math.isfinite(raw)
                         or raw != int(raw))):
            return _err("bad_input",
                        f"{label} must be a whole number")
        raw = int(raw)
        if raw < 1 or raw > cap:
            return _err("refused",
                        f"{label} must be 1..{cap} — "
                        "refused, not clamped")
        out.append(raw)
    return out


def _browse(state: dict[str, Any], *, kind: str = "",
            query: str = "", page: Any = 1, limit: Any = 20,
            sort: str = "name") -> dict[str, Any]:
    params = _browse_page_params(page, limit)
    if isinstance(params, dict):
        return {**params, "action": "browse"}
    page, limit = params
    sort_key = _fold(sort or "name").replace(" ", "_")
    if sort_key not in _BROWSE_SORTS:
        return _err("bad_input",
                    f"unknown sort {sort!r} — one of "
                    + "|".join(_BROWSE_SORTS))
    if query is not None and type(query) is not str:
        return _err("bad_input", "query must be text")
    q_raw = query or ""
    if len(q_raw) > MAX_BROWSE_QUERY or any(
            ord(c) < 32 or ord(c) == 127 for c in q_raw):
        return _err("bad_input",
                    f"search query must be <={MAX_BROWSE_QUERY} "
                    "printable chars")
    _norm = "".join(c for c in unicodedata.normalize(
        "NFKC", q_raw) if unicodedata.category(c) != "Cf")
    if _secret_query(_norm):
        return _err("refused",
                    "secret-shaped search refused, not echoed")
    want = _fold(kind).replace(" ", "-")
    want = _BROWSE_ALIASES.get(want, want)
    dept_ids = {d for d, _ in _SHOP_DEPARTMENTS}
    if want and want not in SHOPS and want not in dept_ids:
        return _err("not_found",
                    f"unknown shop/category {kind!r} — shops: "
                    + ", ".join(sorted(SHOPS))
                    + "; departments: living, exchange, land")
    rows = _browse_rows(state)
    covered = len({r["id"] for r in rows})
    if want in SHOPS:
        rows = [r for r in rows if r["shop"] == want]
    elif want in dept_ids:
        rows = [r for r in rows if r["department"] == want]
    q = _fold(q_raw)
    if q:
        rows = [r for r in rows if q in _fold(
            f"{r['slug']} {r['name']} {r['category']} "
            f"{r['shop']} {r['shop_name']} {r['department']}")]
    if sort_key == "price_asc":
        rows.sort(key=lambda r: (r["price_ngn"] is None,
                                 r["price_ngn"] or 0, r["id"]))
    elif sort_key == "price_desc":
        rows.sort(key=lambda r: (r["price_ngn"] is None,
                                 -(r["price_ngn"] or 0), r["id"]))
    elif sort_key == "category":
        rows.sort(key=lambda r: (r["department"], r["category"],
                                 r["slug"], r["id"]))
    else:
        rows.sort(key=lambda r: (_fold(r["name"]), r["id"]))
    total = len(rows)
    pages = (total + limit - 1) // limit if total else 0
    if total and page > pages:
        return {**_err("not_found",
                       f"page {page} beyond end — {total} "
                       f"entries, {pages} pages; refused, "
                       "not clamped to last page"),
                "action": "browse", "total": total,
                "pages": pages, "page": page, "limit": limit,
                "shown": 0, "not_shown": total,
                "has_more": False, "page_beyond_end": True,
                "silent_drops": 0}
    start = (page - 1) * limit
    page_rows = rows[start:start + limit]
    return {
        "ok": True, "action": "browse", "rows": page_rows,
        "shop": want or "all", "query": q_raw.strip(),
        "sort": sort_key, "total": total, "page": page,
        "limit": limit, "pages": pages,
        "has_more": start + limit < total,
        "page_beyond_end": page > max(pages, 1),
        "shown": len(page_rows),
        "not_shown": total - len(page_rows),
        "silent_drops": 0,
        "coverage": {"covered": covered,
                     "catalog_total": CATALOG_COUNTS["total"],
                     "problems": ([] if covered
                                  == CATALOG_COUNTS["total"]
                                  else ["duplicate canonical id "
                                        "or registry drift"]),
                     "complete": covered
                     == CATALOG_COUNTS["total"],
                     "shops": len(SHOPS),
                     "departments": len(_SHOP_DEPARTMENTS)},
        "inflation_index": state["inflation_index"],
        "note": ("public catalog only — private account "
                 "detail never rides browse; market prices "
                 "are live-rung, "
                 "quote first, never invented (play ₦)"),
        "real_money": False}


def _shops(state: dict[str, Any], *, query: str = "",
           page: Any = 1, limit: Any = 20) -> dict[str, Any]:
    params = _browse_page_params(page, limit)
    if isinstance(params, dict):
        return {**params, "action": "shops"}
    page, limit = params
    if query is not None and type(query) is not str:
        return _err("bad_input", "query must be text")
    q_raw = query or ""
    if len(q_raw) > MAX_BROWSE_QUERY or any(
            ord(c) < 32 or ord(c) == 127 for c in q_raw):
        return _err("bad_input",
                    f"search query must be <={MAX_BROWSE_QUERY} "
                    "printable chars")
    _norm = "".join(c for c in unicodedata.normalize(
        "NFKC", q_raw) if unicodedata.category(c) != "Cf")
    if _secret_query(_norm):
        return _err("refused",
                    "secret-shaped search refused, not echoed")
    rows = _browse_rows(state)
    out = []
    for shop_id in sorted(SHOPS):
        mine = [r for r in rows if r["shop"] == shop_id]
        priced = [r["price_ngn"] for r in mine
                  if r["price_ngn"] is not None]
        out.append({
            "shop": shop_id, "name": SHOPS[shop_id]["name"],
            "department": SHOPS[shop_id]["department"],
            "category": SHOPS[shop_id]["category"],
            "items": len(mine),
            "cheapest_ngn": min(priced) if priced else None,
            "price_state": ("live_rung_quote_first"
                            if not priced
                            else "shop_inflation_index"),
            "next": f"browse kind={shop_id}"})
    q = _fold(q_raw)
    if q:
        out = [r for r in out if q in _fold(
            f"{r['shop']} {r['name']} {r['department']} "
            f"{r['category']}")]
    out.sort(key=lambda r: (r["department"], r["shop"]))
    total = len(out)
    pages = (total + limit - 1) // limit if total else 0
    if total and page > pages:
        return {**_err("not_found",
                       f"page {page} beyond end — {total} "
                       f"shops, {pages} pages; refused, "
                       "not clamped to last page"),
                "action": "shops", "total": total,
                "pages": pages, "page": page, "limit": limit,
                "shown": 0, "not_shown": total,
                "has_more": False, "page_beyond_end": True,
                "silent_drops": 0}
    start = (page - 1) * limit
    page_rows = out[start:start + limit]
    return {
        "ok": True, "action": "shops", "rows": page_rows,
        "departments": [{"department": d, "name": n,
                         "shops": sum(
                             1 for v in SHOPS.values()
                             if v["department"] == d),
                         "items": sum(
                             1 for r in rows
                             if r["department"] == d)}
                        for d, n in _SHOP_DEPARTMENTS],
        "query": q_raw.strip(), "total": total, "page": page,
        "limit": limit, "pages": pages,
        "has_more": start + limit < total,
        "page_beyond_end": page > max(pages, 1),
        "shown": len(page_rows),
        "not_shown": total - len(page_rows),
        "silent_drops": 0,
        "coverage": {"covered": len({r["id"] for r in rows}),
                     "catalog_total": CATALOG_COUNTS["total"],
                     "complete": len({r["id"] for r in rows})
                     == CATALOG_COUNTS["total"],
                     "shops": len(SHOPS)},
        "other_devon_shops": [dict(x)
                              for x in OTHER_DEVON_SHOPS],
        "other_shops_note": ("listed for cover-everything "
                             "discovery; separate currencies/"
                             "organs, never merged into "
                             "septorch totals; real-money "
                             "shops stay separate"),
        "real_money": False}


SEPTORCH_ACTIONS = (
    "status", "join", "state", "balance", "deposit", "withdraw",
    "safe_deposit", "safe_withdraw", "transfer", "market", "quote",
    "buy", "sell", "long", "short", "close", "positions", "shop",
    "quick_buy", "inflation", "cbn", "tickets", "ticket_buy",
    "land", "land_buy", "land_sell", "rent", "nuke", "insurance",
    "bunker", "icu", "leaderboard", "verify", "help", "catalog",
    "history", "portfolio", "quotes", "season", "season_board",
    "season_claim", "clans", "clan", "clan_board", "clan_create",
    "clan_join", "clan_leave", "clan_kick", "clan_promote",
    "clan_transfer", "clan_deposit", "clan_withdraw",
    "clan_disband", "wars", "war", "war_board",
    "war_declare", "war_accept", "war_decline", "war_cancel",
    "war_strike", "war_surrender", "war_settle",
    "war_joint_open", "war_joint_join", "war_joint_fire",
    "war_joint_list", "next_actions",
    "alliances", "alliance", "alliance_board",
    "alliance_create", "alliance_invite", "alliance_accept",
    "alliance_decline", "alliance_leave", "alliance_kick",
    "alliance_deposit", "alliance_withdraw", "alliance_disband",
    "tournaments", "tournament", "tourney_create", "tourney_join",
    "tourney_start", "tourney_strike", "tourney_settle",
    "tourney_cancel", "ranked_board", "ranked", "duels",
    "ranked_challenge", "ranked_accept", "ranked_decline",
    "ranked_strike", "ranked_surrender", "ranked_settle",
    "ranked_queue", "ranked_queue_leave", "parity", "benchmark",
    "tap", "shop_quote", "assassins", "assassinate", "depot",
    "depot_deposit", "depot_withdraw", "depot_store",
    "depot_take", "settings", "settings_set", "shops", "browse",
    "units", "unit_quote", "train", "hire", "trainall",
    "hireall", "armoury", "vehicles", "vehicle_buy",
    "awakening", "awaken", "movement", "move", "captives",
    "kidnap", "ransom_pay", "escape", "release",
    "rewards", "reward_claim", "suggestions", "suggest",
    "suggestion_vote", "decorations", "decoration_claim",
    "hunt", "hunt_go", "business", "business_buy",
    "business_collect", "daily", "daily_claim", "upgrades",
    "upgrade", "rebalance", "rebalance_apply", "tools",
    "petroleum", "petroleum_drill", "petroleum_collect",
    "ux_plan", "ux_tap_host", "link_begin", "link_redeem",
    "link_status", "link_unlink", "link_restamp",
)
_WRITE_ACTIONS = frozenset({
    "join", "deposit", "withdraw", "safe_deposit", "safe_withdraw",
    "transfer", "buy", "sell", "long", "short", "close", "quick_buy",
    "ticket_buy", "land_buy", "land_sell", "rent", "nuke",
    "insurance", "bunker", "icu", "season_claim", "clan_create",
    "clan_join", "clan_leave", "clan_kick", "clan_promote",
    "clan_transfer", "clan_deposit", "clan_withdraw",
    "clan_disband", "war_declare", "war_accept", "war_decline",
    "war_cancel", "war_strike", "war_surrender", "war_settle",
    "war_joint_open", "war_joint_join", "war_joint_fire",
    "alliance_create", "alliance_invite", "alliance_accept",
    "alliance_decline", "alliance_leave", "alliance_kick",
    "alliance_deposit", "alliance_withdraw", "alliance_disband",
    "tourney_create", "tourney_join", "tourney_start",
    "tourney_strike", "tourney_settle", "tourney_cancel",
    "ranked_challenge", "ranked_accept", "ranked_decline",
    "ranked_strike", "ranked_surrender", "ranked_settle",
    "ranked_queue", "ranked_queue_leave", "tap", "assassinate",
    "depot_deposit", "depot_withdraw", "depot_store",
    "depot_take", "settings_set", "train", "hire",
    "trainall", "hireall", "vehicle_buy", "awaken", "move",
    "kidnap", "ransom_pay", "escape", "release",
    "reward_claim", "suggest", "suggestion_vote",
    "decoration_claim", "hunt_go", "business_buy",
    "business_collect", "daily_claim", "upgrade",
    "rebalance_apply", "petroleum_drill",
    "petroleum_collect", "ux_plan", "ux_tap_host",
    "link_begin", "link_redeem", "link_unlink",
    "link_restamp",
})
#: Unified settings — same keys/defaults as devon_agent, have-all
#: ON by default for every player (commands/economy/gang/
#: federation/UX/feedback/quote/brief/anticipatory/silent-DM/
#: redaction). Off/on/reset is per player; commands stay either
#: way, preferences are honoured where they apply (UX card,
#: gang/federation invites). No player/account is hardcoded.
SETTINGS_DEFAULTS = {
    "commands": True, "economy": True, "gang": True,
    "federation": True, "gang_invites": True,
    "federation_invites": True, "ux_buttons": True,
    "instant_feedback": True, "quote_context": True,
    "daily_brief": True, "anticipatory": True,
    "silent_dm": True, "group_redaction": True,
}
_SETTING_ALIASES = {
    "clan": "gang", "clans": "gang", "house": "gang",
    "houses": "gang", "alliance": "federation",
    "alliances": "federation", "buttons": "ux_buttons",
    "feedback": "instant_feedback", "quote": "quote_context",
    "brief": "daily_brief", "dm": "silent_dm",
    "redaction": "group_redaction",
}


def _settings_of(rec):
    out = dict(SETTINGS_DEFAULTS)
    stored = rec.get("settings") if isinstance(rec, dict) else None
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in out and isinstance(v, bool):
                out[k] = v
    return out


def _setting_key(raw):
    key = str(raw or "").strip().lower().replace("-", "_")
    key = key.replace(" ", "_")
    return _SETTING_ALIASES.get(key, key)

_SECRET = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|private[_-]?key|"
    r"seed phrase|mnemonic)\s*[:=]", re.I)

#: Secret-shaped SEARCH QUERY, any separator shape: keyword
#: (token/password/key/secret/api key/private key/seed
#: phrase/mnemonic/passwd/pwd) + separator (space, [:=],
#: - _ . /, quotes, optional "is"/"equals") + a value.
#: _SECRET alone caught keyword[:=] only, so query=
#: "token xyz" passed and echoed verbatim in meta/browse/
#: shops/armoury query fields.  A bare keyword ("token",
#: "key") is a legit search and passes; "tokenize xyz" /
#: "keynote xyz" pass (separator required).  Keyword-
#: prefixed slugs ("token-xyz") refuse — named false
#: positive, a search never needs that shape.  Applied to
#: query only, never player/clan/item names.
_SECRET_QUERY = re.compile(
    r"(?<![a-z0-9])(?:api[\s_-]?key|private[\s_-]?key|"
    r"seed[\s_-]?phrase|access[\s_-]?key|secret|password|"
    r"passphrase|passcode|passwd|pwd|token|mnemonic|pin|otp|"
    r"bearer|credentials?|key)"
    r"(?:s(?=[\s\"']*[:=])"
    r"|[\s\"']*[:=][\s\"']*\S"
    r"|s?[\s\-_/.'\"']+(?:(?:is|equals)[\s\"']+)?\S"
    r"|[\s\"']*[|~@#;,+()\[\]{}<>][\s\"']*\S)",
    re.I)
_SECRET_CONFUSABLES = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o",
    "\u0456": "i", "\u0440": "p", "\u0441": "c",
    "\u0445": "x", "\u0443": "y", "\u0455": "s",
    "\u03bf": "o", "\u03b1": "a", "\u03b5": "e",
    "\u03b9": "i", "\u03c1": "p", "\u03c4": "t",
    "\u03ba": "k", "\u03bd": "v", "\u03c7": "x"})


def _secret_query(text):
    """True if text is a secret-shaped search query in any
    separator shape, after NFKC + format-char strip +
    accent fold + keyword confusable fold (fullwidth /
    zero-width / accented / homoglyph keyword spellings
    refuse too).  Refusals never echo the query."""
    if type(text) is not str:
        text = str(text or "")
    _norm = unicodedata.normalize("NFKC", text)
    _norm = "".join(c for c in _norm
                    if unicodedata.category(c) != "Cf")
    _norm = "".join(
        c for c in unicodedata.normalize("NFD", _norm)
        if not unicodedata.combining(c))
    _norm = _norm.translate(_SECRET_CONFUSABLES)
    # Residuals 15: Title appositive renders in free
    # text ("Secret Society, Hunter attended"), so
    # query passes it too; lowercase twin refuses.
    if re.fullmatch(
            r"\s*(?:Secret|Token|Key|Pin)\s+"
            r"(?:Society|Mascot|Bello|Santa|[A-Z][a-z]+),\s+"
            r"[A-Z][a-z]+(?:\s+and\s+[A-Z][a-z]+)?"
            r"\s+(?:attended|won|arrived|celebrated|"
            r"announced|smiled)\.?\s*",
            _norm):
        return False
    # Legit whole-query phrases: keyword + stoplisted
    # word (Secret Society / Token Bello / token launch
    # / pin board / password reset), optionally + a
    # common search noun.  Anything else (digits, :=,
    # extra value tokens) still refuses below.
    _toks = re.findall(r"[A-Za-z]+", _norm.lower())
    _leet = [t.translate(str.maketrans(
        {"4": "a", "3": "e", "0": "o", "1": "i",
         "5": "s", "7": "t", "$": "s", "@": "a"}))
        for t in re.findall(r"[A-Za-z0-9$@]+",
                            _norm.lower())]
    _combos = {
        "secret": {"society", "santa", "bello",
                   "mascot", "garden",
                   "menu", "door", "room", "level",
                   "world", "city", "island",
                   "castle", "tower", "gate", "hall",
                   "den", "base", "camp", "fort",
                   "arena", "club", "house", "shop",
                   "store", "market", "party",
                   "event", "show", "quest", "map",
                   "path", "trail", "chamber",
                   "tunnel", "bridge",
                   "stairs", "floor", "attic",
                   "basement", "cellar", "library",
                   "archive", "journal", "diary",
                   "letter", "message", "note",
                   "notes", "list", "guide", "book",
                   "story", "tale", "legend", "myth",
                   "order", "circle", "covenant",
                   "brotherhood", "sisterhood",
                   "recipe", "sauce", "weapon",
                   "weapons", "history", "meeting",
                   "meetings", "service", "services",
                   "agent", "agents", "mission",
                   "level", "keeper", "admirer",
                   "ingredient", "handshake",
                   "ballot", "gift", "gifts",
                   "treasure", "prize", "hunt",
                   "race", "festival", "picnic",
                   "wedding", "birthday",
                   "holiday", "vacation",
                   "garden", "park", "beach",
                   "forest", "valley", "harbor",
                   "museum", "concert", "class",
             "course", "lesson", "exam",
             "puzzle", "riddle", "award",
             "medal", "trophy", "movie",
             "film", "song", "photo",
             "video", "channel", "blog",
             "article", "post", "review",
             "score", "result", "report",
             "ticket", "badge", "costume",
             "outfit", "dress", "shirt",
             "jacket", "hat", "shoes",
             "bag", "box", "basket",
             "bottle", "camera", "guitar",
             "piano", "violin", "drum",
             "christmas", "dinner", "lunch", "breakfast", "gala", "banquet", "menus"},
        "token": {"bello", "society", "mascot",
                  "launch", "economy",
                  "burn", "burning", "supply",
                  "governance", "utility", "sale",
                  "presale", "launchpad", "migration",
                  "swap", "exchange", "trading",
                  "mint", "minting", "genesis",
                  "allocation", "emission",
                  "inflation", "deflation", "treasury",
                  "reserve", "liquidity", "pool",
                  "pools", "farm", "farming", "yield",
                  "vote", "voting", "proposal",
                  "forum", "community", "ecosystem",
                  "network", "protocol", "platform",
                  "project", "roadmap", "whitepaper",
                  "audit", "security", "safety",
                  "recovery", "support", "help",
                  "guide", "tutorial", "overview",
                  "summary", "update", "news",
                  "market", "bridge", "wallet",
                  "contract", "standard",
                  "distribution", "bucket", "gating",
                  "vesting", "unlock", "listing",
                  "airdrop", "staking", "rewards",
                  "holder", "holders", "price",
                  "prices", "system", "systems",
                  "identity", "value", "values",
                  "number", "numbers", "length",
                  "format", "feature", "features",
                  "points", "point", "gift", "gifts",
                  "treasure", "prize", "hunt",
                  "race", "festival", "picnic",
                  "birthday", "holiday",
                  "garden", "park", "beach",
                  "museum", "concert", "class",
                  "course", "puzzle", "award",
                  "medal", "trophy", "movie",
                  "song", "photo", "video",
                  "channel", "blog", "article",
                  "post", "review", "score",
                  "result", "report", "ticket",
                  "badge", "costume", "outfit",
             "dinner", "lunch", "breakfast", "christmas"},
        "password": {"reset", "manager", "policy",
                     "hint", "help", "support",
                     "guide", "tutorial", "rules",
                     "requirements", "length",
                     "format", "history", "age",
                     "rotation", "generator",
                     "recovery", "strength",
                     "checklist", "phrase", "expiry",
                     "protected", "sharing", "email",
                     "gift", "gifts"},
        "pin": {"board", "stripe", "cushion",
                "lock", "pad", "badge", "button",
                "collection", "collector", "trading",
                "game", "map", "location", "drop",
                "drops", "set", "pack", "case",
                "holder", "display", "album",
                "gift", "gifts", "suit",
                "stripe", "cushion"},
        "key": {"lime", "holder", "holders",
                "identity", "handshake", "keeper",
                "ring", "chain", "chains", "card",
                "cards", "fob", "pad", "lock",
                "master", "skeleton", "spare",
                "blank", "cutting", "copy",
                "duplication", "service", "shop",
                "store", "maker", "smith",
                "collection", "set", "pack",
                "gift", "gifts", "pie",
                "lime", "treasure", "prize"},
        "passphrase": {"manager", "reset",
                       "recovery"},
        "passcode": {"manager", "reset", "recovery"},
        "credential": {"manager"},
        "credentials": {"manager"},
        "mnemonic": {"phrase"},
        "otp": {"manager"},
        "passwd": {"reset"},
    }
    for _kw7 in ("secret", "token", "key", "pin"):
        _combos[_kw7] |= _LEGIT_BROAD7
    _stop = {
        "society", "bello", "santa", "reset", "manager",
        "policy", "launch", "level", "board", "economy",
        "market", "bridge", "wallet", "contract",
        "standard", "garden", "recipe", "sauce",
        "weapon", "weapons", "history", "meeting",
        "meetings", "service", "services", "agent",
        "agents", "mission", "holder", "holders",
        "based", "system", "systems", "distribution",
        "bucket", "gating", "vesting", "unlock",
        "listing", "airdrop", "staking", "rewards",
        "vault", "handshake", "identity", "ballot",
        "ingredient", "admirer", "keeper", "expiry",
        "protected", "sharing", "cushion", "stripe", "lime",
        "mascot", "phrase", "recovery", "strength",
        "checklist", "feature", "features", "points",
        "point", "price", "prices", "value", "values",
        "number", "numbers", "length", "format"}
    _tail = {"clan", "clans", "player", "players",
             "shop", "shops", "market", "game", "games",
             "board", "room", "house", "club", "team",
             "guild", "alliance", "war", "wars",
             "season", "ranked", "item", "items",
             "menu", "guide", "list", "page", "site",
             "app", "tool", "tools", "center",
             "centre", "hub", "zone", "area",
             "world", "city", "town", "village",
             "island", "castle", "tower", "gate",
             "door", "hall", "den", "base", "camp",
             "fort", "arena", "stadium", "meeting",
             "event", "party", "show", "quest",
             "map", "store", "service", "services",
             "support", "help", "news", "update",
             "overview", "summary", "forum",
             "community", "network", "platform",
             "project", "collection", "set",
             "pack", "case", "album", "display",
             "today", "screen", "holder",
             "holders", "question", "cap",
             "restaurant", "stairs", "notes",
             "genesis", "rules", "requirements",
             "gift", "gifts", "pie", "suit",
             "email", "mission", "rewards",
             "book", "books", "cake", "dinner",
             "lunch", "breakfast", "hunt",
             "race", "match", "tournament",
             "festival", "ceremony", "parade",
             "picnic", "wedding", "birthday",
             "holiday", "vacation", "trip",
             "tour", "walk", "ride", "drive",
             "flight", "train", "boat", "ship",
             "garden", "park", "beach", "river",
             "mountain", "forest", "desert",
             "valley", "harbor", "harbour",
             "bridge", "market", "fair",
             "school", "office", "hospital",
             "museum", "theater", "theatre",
             "cinema", "concert", "lecture",
             "class", "course", "lesson",
             "exam", "test", "quiz", "puzzle",
             "riddle", "treasure", "prize",
             "award", "medal", "trophy",
             "champion", "winner", "final",
             "finals", "round", "stage",
             "chapter", "episode", "season",
             "series", "movie", "film",
             "song", "album", "photo",
             "picture", "video", "stream",
             "channel", "podcast", "blog",
             "article", "post", "thread",
             "comment", "review", "rating",
             "score", "result", "results",
             "standing", "standings", "table",
             "chart", "graph", "report",
             "announcement", "notice",
             "reminder", "invite", "invitation",
             "ticket", "tickets", "pass",
             "passes", "badge", "badges",
             "uniform", "costume", "outfit",
             "dress", "shirt", "jacket",
             "hat", "shoes", "bag", "box",
             "basket", "bottle", "cup",
             "plate", "bowl", "spoon",
             "fork", "knife", "chair",
             "table", "desk", "lamp",
             "clock", "watch", "phone",
             "computer", "laptop", "tablet",
             "camera", "guitar", "piano",
             "violin", "drum", "trumpet", "ideas", "wrapping",
             "cookbook", "tart", "cheesecake", "night", "recipe", "exchange", "cards", "christmas", "gala", "banquet", "dinner", "lunch", "breakfast", "question", "questions", "tonight", "practice", "training", "session"}
    _tail |= _LEGIT_BROAD7 | {"me", "nearby", "hours", "card", "and", "society", "bello", "santa", "mascot",
             "jr", "sr", "ii", "iii", "iv", "md", "phd",
             "stop", "lounge", "alley", "boots",
             "racket", "dorm", "dormitory", "rental",
             "party", "story", "valley", "class",
             "keeper", "lesson", "lessons", "workshop",
             "studio", "teacher", "instructor", "plan",
             "plans", "schedule", "calendar",
             "trail", "clinic", "fair", "show",
             "camp", "hike", "tour", "house",
             "home", "office", "conference",
             "recital", "habitat", "sanctuary",
             "depot", "farm", "storm", "forecast",
             "toolbox", "workbench",
             "board", "road", "race", "pool",
             "track", "theater", "theatre",
             "msc", "cpa", "esq", "dds", "rn",
             "phd", "md", "backpack", "forest",
             "camp", "summit", "hiking",
             "court", "pitch"}
    def _sing(w):
        if w in _LEGIT_BROAD7 or w.endswith("ss"):
            return w
        if w in ("stairs", "notes", "genesis",
                 "rules", "requirements"):
            return w
        _m = {"societies": "society", "recipes": "recipe", "menus": "menu", "burnings": "burning", "coffees": "coffee", "waterfalls": "waterfall", "bananas": "banana", "scarves": "scarf", "nebulae": "nebula"}
        if w in _m:
            return _m[w]
        for _c in (w[:-3] + "y" if w.endswith("ies")
                   and len(w) > 4 else None,
                   w[:-3] + "ie" if w.endswith("ies")
                   and len(w) > 4 else None,
                   w[:-1] if w.endswith("s")
                   and len(w) > 3 else None,
                   w[:-2] if w.endswith("es")
                   and len(w) > 4 else None):
            if _c and (_c in _LEGIT_BROAD7
                       or _c in _tail):
                return _c
        return w[:-1] if w.endswith("s") \
            and len(w) > 3 else w
    _phrase_tail = (
        len(_leet) == 4 and _leet[3] in _tail and (
            (_leet[1] == "key"
             and _leet[0] in ("api", "secret",
                              "private", "access")
             and _leet[2] in ("manager", "vault",
                              "holder", "policy"))
            or (_leet[:2] == ["seed", "phrase"]
                and _leet[2] in ("recovery",
                                 "manager"))))
    _phrase = _phrase_tail or (
        len(_leet) == 3 and _leet[1] == "key"
        and _leet[0] in ("api", "secret", "private",
                         "access")
        and _leet[2] in ("manager", "vault",
                         "holder", "policy")) or (
        len(_leet) == 3 and _leet[:2] == ["seed",
                                         "phrase"]
        and _leet[2] in ("recovery", "manager"))
    if len(_leet) >= 3 and _leet[0] in (
            "my", "a", "an", "the"):
        _leet = _leet[1:]
    if _leet and _leet[0] in (
            "secrets", "tokens", "keys", "pins"):
        _leet[0] = _leet[0][:-1]
    def _tail7(i):
        return (_leet[i] in _tail
                or _sing(_leet[i]) in _tail)
    # Residuals 10: query name sequence aligned with
    # free render -- combo/tail first word, then 1-2
    # non-broad name tokens (particles allowed), then
    # optional suffix; chosen first word still refuses.
    _suf10 = ("jr", "sr", "ii", "iii", "iv", "md",
              "phd", "esq", "dds", "rn",
              "msc", "cpa")
    _leet10 = [_x.strip(",.") for _x in _leet
               if _x.strip(",.")]
    _mid10 = _leet10[2:-1] if (
        len(_leet10) >= 4
        and _leet10[-1] in _suf10) else []
    _part10 = ("van", "von", "de", "der", "den",
               "ten", "le", "la", "di", "da", "del")
    _names10 = [_x for _x in _mid10
                if _x not in _part10]
    _name10 = (
        _leet10 and _leet10[0] in ("secret", "token",
                                   "key", "pin")
        and len(_leet10) in (4, 5, 6)
        and _leet10[1] in ("society", "bello",
                           "santa", "mascot",
                           "menu", "guide", "club", "order")
        and (len(_names10) == 1
             or (len(_names10) == 2
                 and len(_names10[0]) == 2
                 and _names10[0].isalpha()
                 and _names10[0] not in (
                     "dr", "mr", "ms", "st",
                     "fr", "br", "sr", "is",
                     "an", "as", "at", "be",
                     "by", "do", "go", "if",
                     "in", "it", "me", "my",
                     "no", "of", "on", "or",
                     "so", "to", "up", "us",
                     "we")))
        and len(_mid10) <= 3
        and _mid10[-1] == _names10[-1]
        and _names10[-1].isalpha()
        and len(_names10[-1]) >= 2
        and _names10[-1] not in _LEGIT_BROAD7
        and _sing(_names10[-1]) not in _LEGIT_BROAD7
        and (_names10[-1] not in _combos
             or _names10[-1] == "key"))
    # Residuals 8: broad dictionary sequence bound.
    # >=2 broad + >=4 value tokens refuses unless the
    # final word is a collocational tail rescue
    # (opening hours / recipe card / party tonight /
    # coffee shop) with <=2 broad before it.  "and"
    # segments reset ("banana bread and coffee"
    # passes).  Separator chains of >=3 broad refuse.
    _RESCUE8Q = {
        "hours": {"opening"}, "card": {"recipe"},
        "tonight": {"party", "market", "garden"},
        "book": {"recipe", "coffee"},
        "shop": {"coffee", "tea", "book", "gift"},
        "garden": {"spring", "winter", "botanical",
                   "rose"},
        "party": {"garden", "birthday", "christmas",
                  "dinner"},
        "club": {"fan", "book", "coffee", "jazz"},
        "class": {"pottery", "calligraphy", "art",
                  "dance", "ballet", "cooking",
                  "origami", "knitting", "crochet",
                  "violin", "cello", "flute"},
        "workshop": {"origami", "pottery",
                     "woodworking", "painting",
                     "calligraphy", "knitting",
                     "crochet", "quilting"},
        "recipe": {"banana", "bread", "coffee",
                   "cake"},
        "lesson": {"violin", "piano", "guitar",
                   "pottery", "ballet", "cello",
                   "flute", "clarinet", "saxophone"},
        "keeper": {"lighthouse"},
        "studio": {"pottery", "art", "dance", "yoga"},
        "near": {"shop", "market", "park"},
        "me": {"near"},
        "teacher": {"pottery", "violin", "art"},
        "instructor": {"yoga", "pottery", "art"},
        "gallery": {"art", "pottery", "calligraphy",
                   "photography", "sculpture",
                   "painting"},
        "museum": {"art", "pottery", "calligraphy",
                   "photography", "sculpture"},
        "festival": {"music", "food", "film", "jazz",
                     "ballet", "opera", "football",
                     "tennis"},
        "bakery": {"sourdough", "baguette", "brioche",
                   "cake", "bread"},
        "cafe": {"coffee", "tea", "cake"},
        "kitchen": {"coffee", "tea", "bread"},
        "clinic": {"dentist", "doctor", "nurse"},
        "market": {"winter", "coffee", "bread",
                   "river", "forest", "camp"}}
    def _broadq(w):
        return (w in _LEGIT_BROAD7
                or _sing(w) in _LEGIT_BROAD7)
    _CAT9Q = {
        "craft": ({"craft", "pottery", "origami", "calligraphy",
                   "knitting", "crochet", "quilting",
                   "painting", "drawing", "sculpture",
                   "photography", "embroidery",
                   "weaving", "woodworking", "ceramic",
                   "mosaic", "tapestry", "art"},
                  {"gallery", "class", "workshop",
                   "studio", "lesson", "festival",
                   "museum", "teacher", "instructor",
                   "market", "fair", "show", "loom"}),
        "music": ({"ballet", "opera", "jazz", "violin",
                   "cello", "flute", "piano", "guitar",
                   "dance", "dancing", "singing",
                   "music", "clarinet", "saxophone",
                   "banjo", "ukulele", "harmonica",
                   "accordion", "drum", "trumpet",
                   "oboe", "bassoon", "harp",
                   "trombone", "tuba", "horn",
                   "viola", "organ",
                   "harpsichord", "mandolin",
                   "fiddle"},
                  {"festival", "lesson", "class",
                   "concert", "studio", "teacher",
                   "instructor", "school", "recital"}),
        "food": ({"food", "sourdough", "baguette", "brioche",
                  "banana", "bread", "coffee", "cake",
                  "tea", "chocolate", "vanilla",
                  "cinnamon", "ginger", "honey",
                  "lemon", "orange", "apple", "peach",
                  "cherry", "strawberry", "raspberry",
                  "blueberry", "mango", "pineapple",
                  "coconut", "caramel", "sugar",
                  "spice", "jam", "jelly", "cheese",
                  "butter", "cream", "pastry",
                  "cookie", "brownie", "muffin",
                  "pancake", "waffle", "croissant",
                  "bagel", "pretzel", "popcorn", "bean",
                  "roast", "leaves", "kettle",
                  "dough", "seaweed", "greens",
                  "cucumber", "broth", "vegetable",
                  "leaf", "green",
                  "basil", "pasta", "pizza",
                  "sushi", "salad", "soup"},
                 {"bakery", "cafe", "kitchen",
                  "oven",
                  "recipe", "book", "shop", "cake",
                  "market", "festival"}),
        "sport": ({"sport", "football", "basketball", "tennis",
                   "golf", "hockey", "rugby", "cricket",
                   "volleyball", "badminton", "boxing",
                   "wrestling", "diving", "rowing",
                   "sailing", "marathon", "triathlon",
                   "gymnastics", "archery", "fencing",
                   "judo", "karate", "swimming",
                   "surfing", "skiing", "skating",
                   "cycling", "running", "climbing",
                   "soccer", "baseball",
                   "softball", "lacrosse",
                   "handball", "racket", "ball",
                   "goal", "hoop", "boots",
                   "boot"},
                  {"tournament", "festival", "stadium",
                   "arena", "court", "pitch", "course",
                   "league", "championship", "club",
                   "class", "lesson", "school"}),

        "nature": ({"nature", "river", "mountain", "forest",
                    "lake", "ocean", "meadow",
                    "valley", "canyon", "cliff",
                    "waterfall", "rainbow",
                    "sunrise", "sunset", "breeze",
                    "leaves", "snowflake",
                    "campfire", "harvest",
                    "orchard", "vineyard",
                    "willow", "maple", "cedar",
                    "birch", "lavender", "tulip",
                    "daisy", "orchid", "jasmine",
                    "sunflower", "moonlight",
                    "starlight", "thunderstorm",
                    "lightning", "glacier",
                    "volcano", "lagoon", "reef"},
                   {"trail", "park", "garden",
                    "beach", "festival", "camp",
                    "hike", "museum", "market",
                    "fair", "show", "party",
                    "forest", "lake", "river",
                    "mountain"}),
        "profession": ({"profession", "dentist", "doctor",
                        "nurse", "surgeon",
                        "pharmacist", "therapist",
                        "counselor", "engineer",
                        "architect", "plumber",
                        "electrician", "carpenter",
                        "mechanic", "farmer",
                        "baker", "chef", "artist",
                        "musician", "writer",
                        "teacher", "librarian",
                        "firefighter", "gardener",
                        "photographer", "designer",
                        "scientist", "professor"},
                       {"clinic", "hospital",
                        "school", "office",
                        "studio", "workshop",
                        "market", "fair", "show",
                        "festival", "conference"}),
        "home": ({"home", "kitchen", "bedroom",
                  "bathroom", "garden",
                  "terrace", "balcony",
                  "courtyard", "cottage",
                  "cabin", "lodge", "barn",
                  "fireplace", "porch",
                  "attic", "basement",
                  "hallway", "staircase",
                  "bookshelf", "armchair",
                  "sofa", "curtain", "carpet",
                  "lamp", "candle", "blanket",
                  "pillow", "teapot", "kettle"},
                 {"tour", "show", "market",
                  "fair", "party", "garden",
                  "house", "home", "cottage",
                  "festival"}),
        "animal": ({"animal", "elephant", "giraffe", "zebra",
                    "hippo", "rhino", "panda",
                    "koala", "kangaroo", "gorilla",
                    "lemur", "otter", "beaver",
                    "moose", "bison", "camel",
                    "penguin", "flamingo",
                    "peacock", "turtle", "frog",
                    "butterfly", "octopus",
                    "alpaca", "llama", "donkey",
                    "goat", "sheep", "chicken",
                    "duck", "goose", "capybara",
                    "quokka", "axolotl", "pangolin",
                    "narwhal", "robin", "sparrow",
                    "finch", "eagle", "owl",
                    "hawk", "whale", "dolphin",
                    "shark", "bee", "ant",
                    "beetle", "spider"},
                   {"zoo", "aquarium", "safari",
                    "farm", "sanctuary", "habitat",
                    "festival", "party", "show",
                    "museum", "garden", "forest",
                    "ocean", "beach"}),
        "transport": ({"transport", "train", "plane", "boat",
                       "ship", "ferry", "tram",
                       "subway", "helicopter",
                       "rocket", "bus", "bicycle",
                       "motorcycle", "scooter",
                       "canoe", "kayak", "sailboat"},
                      {"station", "airport",
                       "harbor", "depot", "tour",
                       "museum", "festival",
                       "show", "party"}),
        "subject": ({"subject", "algebra", "geometry",
                     "calculus", "trigonometry",
                     "arithmetic", "civics",
                     "biology", "chemistry",
                     "physics", "geography",
                     "history", "literature",
                     "grammar", "spelling",
                     "vocabulary", "reading",
                     "writing", "economics",
                     "psychology", "sociology",
                     "philosophy", "mathematics",
                     "science", "language"},
                    {"class", "school", "lesson",
                     "teacher", "textbook",
                     "festival", "show"}),
        # Residuals 12: cooking, weather, space,
        # clothing, tools.  Credential-shaped words
        # stay absent; tail places (storm/forecast/
        # toolbox/workbench) kept out of broad.
        "cooking": ({"garlic", "onion", "tomato",
                     "basil", "oregano", "thyme",
                     "rosemary", "parsley",
                     "cilantro", "spinach",
                     "lettuce", "cucumber",
                     "broccoli", "cauliflower",
                     "mushroom", "pepper", "chili",
                     "avocado", "potato", "carrot",
                     "roasting", "grilling",
                     "frying", "boiling",
                     "steaming", "simmering",
                     "baking", "cooking", "pan",
                     "grill", "rice", "bean",
                     "corn", "soup", "salad",
                     "sandwich", "pasta", "pizza",
                     "sushi", "greens", "broth",
                     "vegetable", "seaweed",
                     "bean", "roast", "leaves",
                     "kettle", "dough", "cheese"},
                    {"kitchen", "garden", "market",
                     "recipe", "class", "workshop",
                     "festival"}),
        "weather": ({"weather", "thunder", "lightning",
                     "rainfall", "snowfall",
                     "sunshine", "twilight",
                     "dawn", "dusk", "stormy",
                     "rainy", "snowy", "windy",
                     "frosty", "cloudy", "misty",
                     "foggy", "sunny", "rain", "snow",
                     "wind"},
                    {"storm", "forecast",
                     "festival", "party", "show",
                     "market", "fair"}),
        "space": ({"space", "astronomy", "comet", "asteroid", "meteor",
                   "planet", "orbit", "galaxy",
                   "nebula", "eclipse",
                   "solstice", "equinox",
                   "constellation", "zodiac",
                   "telescope", "moon", "star",
                   "sun", "earth"},
                  {"observatory", "planetarium",
                   "museum", "festival", "show",
                   "party"}),
        "clothing": ({"clothing", "jacket", "sweater", "scarf",
                      "gloves", "mittens", "boots",
                      "shoes", "hat", "dress",
                      "shirt", "costume", "outfit",
                      "wardrobe", "closet", "glove",
                      "mitten", "boot", "shoe",
                      "glasses", "sunglasses", "jeans",
                      "tshirt", "handbag",
                      "skirt", "trousers",
                      "socks", "sneakers",
                      "coat"},
                     {"shop", "store", "market",
                      "festival", "show", "party",
                      "wardrobe", "closet"}),
        "tools": ({"tool", "hammer", "wrench",
                   "screwdriver", "pliers",
                   "chisel", "mallet", "plier",
                   "drill", "saw", "nail",
                   "screw", "bolt", "level"},
                  {"toolbox", "workbench",
                   "workshop", "shop", "store",
                   "market"}),
        # Residuals 13: outdoors, garden, art,
        # baking, games, fishing, wellness,
        # cycling.  Credential animals absent;
        # tails board/road/race kept out of broad.
        "outdoors": ({"outdoor", "mountain", "forest", "boot", "boots", "camp", "hiking", "trail", "summit", "tent", "lantern",
                      "hammock", "campfire",
                      "backpack", "compass",
                      "camping", "hiking", "sleeping",
                      "marshmallow", "cooler",
                      "stove"},
                     {"forest", "camp", "lake", "trail",
                      "mountain", "park", "summit",
                      "festival", "party",
                      "campsite"}),
        "garden": ({"garden", "rose", "tulip", "daisy",
                    "orchid", "jasmine",
                    "sunflower", "lavender",
                    "hydrangea", "peony",
                    "iris", "violet", "pansy",
                    "marigold", "petunia",
                    "geranium", "begonia",
                    "azalea", "camellia",
                    "magnolia", "hibiscus",
                    "gardenia", "freesia",
                    "anemone"},
                   {"garden", "greenhouse",
                    "market", "fair", "show",
                    "festival"}),
        "art": ({"art", "canvas", "easel", "palette", "color", "colour",
                 "sketchbook", "charcoal",
                 "watercolor", "acrylic",
                 "brush", "painting",
                 "drawing", "sculpture",
                 "photography"},
                {"studio", "gallery", "class",
                 "workshop", "market",
                 "fair", "show"}),
        "baking": ({"baking", "loaf", "cake", "oven", "sourdough", "flour", "sugar", "butter",
                    "yeast", "dough", "batter",
                    "frosting", "rolling", "vanilla",
                    "cinnamon", "honey",
                    "chocolate", "baking", "bread",
                    "pizza", "cheese"},
                   {"kitchen", "bakery", "loaf", "cake",
                    "recipe", "class",
                    "market", "festival",
                    "oven"}),
        "games": ({"game", "chess", "pawn", "knight",
                   "bishop", "rook",
                   "checkers", "domino"},
                  {"board", "club",
                   "tournament", "class",
                   "festival", "party"}),
        "fishing": ({"rod", "reel", "bait",
                     "paddle", "kayak",
                     "canoe", "sailboat",
                     "fishing", "trout", "bass",
                     "catfish", "perch",
                     "pike", "tackle", "hook",
                     "lure", "casting", "salmon", "river", "lake"},
                    {"lake", "river", "forest", "beach",
                     "harbor", "marina",
                     "festival", "party"}),
        "wellness": ({"wellness", "yoga", "mat", "stretch",
                      "pose", "breath", "breathing", "pilates",
                      "meditation"},
                     {"studio", "class", "meditation",
                      "retreat", "festival",
                      "party"}),
        "cycling": ({"bicycle", "bike", "helmet",
                     "pedal", "wheel",
                     "saddle", "cycling"},
                    {"road", "trail", "race",
                     "shop", "festival",
                     "party"}),
        # Residuals 14: swimming, running,
        # photography, theater, geography,
        # reading, celebration.  Tails pool/
        # track/theater kept out of broad.
        "swimming": ({"swim", "goggles", "lane",
                      "stroke", "freestyle", "lap",
                      "pool",
                      "backstroke", "swimming"},
                     {"pool", "beach", "class",
                      "goggles",
                      "lesson", "festival",
                      "party"}),
        "running": ({"sprint", "relay", "hurdle",
                     "jogging", "marathon",
                     "training",
                     "running"},
                    {"track", "race", "trail",
                     "park", "festival",
                     "party"}),
        "photography": ({"camera", "lens",
                         "tripod", "aperture",
                         "shutter", "portrait",
                         "landscape",
                         "photography"},
                        {"studio", "gallery",
                         "class", "workshop",
                         "festival", "show",
                         "tripod"}),
        "theater": ({"theater", "actor", "actress", "stage",
                     "curtain", "rehearsal",
                     "monologue"},
                    {"theater", "theatre", "curtain",
                     "stage", "festival", "class",
                     "show"}),
        "geography": ({"geography", "map", "compass", "globe",
                       "atlas", "continent",
                       "latitude", "longitude",
                       "hemisphere"},
                      {"class", "school",
                       "library", "museum",
                       "festival", "atlas"}),
        "reading": ({"reading", "novel", "chapter", "author", "page",
                     "bookmark", "story", "poem",
                     "book",
                     "bookshelf"},
                    {"library", "bookstore",
                     "club", "class",
                     "festival"}),
        "celebration": ({"celebration", "birthday", "candle",
                         "balloon", "confetti",
                         "streamer", "ribbon"},
                        {"party", "festival",
                         "market", "fair",
                         "show"}),
        "pets": ({"pet", "dog", "cat", "rabbit",
                  "hamster", "puppy", "kitten"},
                 {"home", "house", "garden",
                  "park", "festival", "party",
                  "show"}),
        "seasonal": ({"seasonal", "autumn", "harvest",
                      "pumpkin", "winter",
                      "summer", "spring"},
                     {"festival", "party",
                      "market", "fair", "show",
                      "garden"}),
        "gardening": ({"gardening", "seed", "soil", "flower",
                       "compost", "watering",
                       "shovel", "rake", "hoe",
                       "pruning", "planting",
                       "weeding", "herb",
                       "vegetable", "fertilizer",
                       "mulch", "trowel",
                       "spade"},
                      {"garden", "greenhouse",
                       "market", "fair",
                       "show", "festival"}),
        # Residuals 15: dance, textile, birding,
        # wintersport, boardgames, classroom.
        "dance": ({"dance", "ballet", "salsa",
                   "tango", "waltz", "rhythm"},
                  {"studio", "class", "festival",
                   "show", "party"}),
        "textile": ({"textile", "wool", "needles", "scarf", "quilting",
                     "embroidery", "tapestry",
                     "weaving", "knitting",
                     "crochet", "yarn",
                     "sweater", "pattern"},
                    {"loom", "workshop", "market",
                     "fair", "show", "studio",
                     "scarf", "pattern"}),
        "birding": ({"birding", "birdwatching",
                     "robin", "sparrow", "finch",
                     "eagle", "owl", "hawk"},
                    {"forest", "garden", "park",
                     "sanctuary", "festival"}),
        "wintersport": ({"wintersport", "skiing",
                         "skating", "snowboarding",
                         "slope", "snow",
                         "sledding"},
                        {"snow", "mountain",
                         "festival", "party"}),
        "boardgames": ({"boardgame", "chess",
                        "domino", "checkers",
                        "pawn", "knight"},
                       {"board", "club",
                        "tournament", "party",
                        "festival"}),
        "classroom": ({"classroom", "algebra",
                       "geometry", "calculus",
                       "biology", "chemistry"},
                      {"textbook", "school",
                       "class", "library"}),
        # Residuals 17: pottery, surfing.  Credential
        # words stay absent; strong twins refuse via
        # the coherent/NEW11 guards.
        "pottery": ({"pottery", "clay", "glaze",
                     "kiln", "ceramic",
                     "porcelain", "wheel"},
                    {"studio", "workshop", "class",
                     "gallery", "market", "fair",
                     "show", "museum", "lesson",
                     "teacher"}),
        "surfing": ({"surfing", "wave", "tide",
                     "surfboard", "paddleboard",
                     "board",
                     "ocean"},
                    {"beach", "festival", "party",
                     "class", "lesson"}),
    }
    def _coherent9q(seg):
        seg = [_x for _x in seg if _x != "and"]
        # Residuals 16: combo prefix + 5-word coherent
        # (seg 6) and two stacked prefixes + 5-word
        # coherent (seg 7) pass like the 4-word forms;
        # repeats/hunter/strong still refuse below.
        if len(seg) not in (4, 5, 6, 7):
            return False
        if len(seg) == 7 and not (
                seg[0] in ("society", "bello",
                           "santa", "mascot")
                and seg[1] in ("society", "bello",
                               "santa", "mascot")
                and seg[0] != seg[1]):
            return False
        _last = _sing(seg[-1])
        _prev = [_sing(_x) for _x in seg[:-1]]
        return any(
            _last in _tails
            and ((len(set(_prev)) == len(_prev)
                  and len(_prev) >= 3
                  and all(_x in _words
                          for _x in _prev))
                 or (_prev[0] in ("society", "bello", "menu",
                                  "guide", "club",
                                  "order", "santa",
                                  "mascot")
                     and len(set(_prev[1:]))
                     == len(_prev[1:]) >= 2
                     and all(_x in _words
                             for _x in _prev[1:]))
                 or (len(_prev) >= 4
                     and _prev[0] in ("society", "bello",
                                      "santa", "mascot")
                     and _prev[1] in ("society", "bello",
                                      "santa", "mascot")
                     and _prev[0] != _prev[1]
                     and len(set(_prev[2:]))
                     == len(_prev[2:]) >= 2
                     and all(_x in _words
                             for _x in _prev[2:])))
            for _words, _tails in _CAT9Q.values())
    if _leet and _leet[0] in (
            "secret", "token", "key", "pin",
            "password", "passphrase", "passcode",
            "otp", "pwd", "credential",
            "credentials", "mnemonic", "bearer"):
        _vals8 = _leet[1:]
        # Residuals 12 breaker: separator chains
        # count split parts, strong keywords too
        # ("password history garlic-onion-tomato"
        # / garlic.onion.tomato refuse).
        if (re.search(r"[-_/.,]", _norm)
                and not (_vals8 and _vals8[-1] in _suf10
                         and _coherent9q(_vals8[:-1])
                         and _norm.count(",") == 1
                         and not re.search(
                             r"[-_/.]", _norm))
                and sum(
                    1 for _w8 in re.split(
                        r"[-_/.,\s]+",
                        " ".join(_vals8))
                    if _w8 and _broadq(_w8)) >= 3):
            return True
        # Strong keyword + coherent phrase tail
        # refuses ("password guide garlic onion
        # tomato kitchen"); 2-word tails keep the
        # within-bound tradeoff.
        if (_leet[0] not in (
                "secret", "token", "key", "pin")
                and _coherent9q(_vals8)):
            return True
        # Residuals 17: suffix appended to a coherent
        # phrase does not launder a strong twin
        # ("password history garlic onion tomato
        # kitchen msc" refuses like without suffix).
        if (_leet[0] not in (
                "secret", "token", "key", "pin")
                and len(_vals8) >= 2
                and _vals8[-1] in _suf10
                and _coherent9q(_vals8[:-1])):
            return True
        # Residuals 13 breaker: strong keyword +
        # 4 broad value words refuses in query too
        # ("password history banana coffee
        # winter"); 3 keeps within-bound tradeoff.
        if (_leet[0] not in (
                "secret", "token", "key", "pin")
                and sum(1 for _w8 in _vals8
                        if _broadq(_w8)) >= 4):
            return True
        # Malformed and coherent refuses.
        if (_vals8 and (_vals8[0] == "and"
                        or (_vals8[-1] == "and"
                            and not _coherent9q(
                                _vals8[:-1]))
                        or any(_vals8[_i8] == "and"
                               and _vals8[_i8 + 1]
                               == "and"
                               for _i8 in range(
                                   len(_vals8) - 1)))):
            return True
        if "and" in _vals8 and _coherent9q(_vals8):
            pass
        elif "and" in _vals8 and len(
                [_x for _x in _vals8
                 if _x != "and"]) >= 4 and not _coherent9q(
                _vals8):
            # fall through to segment bound below
            pass
        _segs8, _cur8 = [], []
        for _w8 in _vals8:
            if _w8 == "and":
                _segs8.append(_cur8); _cur8 = []
            else:
                _cur8.append(_w8)
        _segs8.append(_cur8)
        for _i8, _seg8 in enumerate(
                [] if (_coherent9q(_vals8)
                       or (_leet[0] in (
                               "secret", "token",
                               "key", "pin")
                           and len(_vals8) >= 2
                           and _vals8[-1] in (
                               _suf10 + ("today",
                                         "and"))
                           and _coherent9q(
                               _vals8[:-1]))
                       or _leet[0] not in (
                           "secret", "token",
                           "key", "pin"))
                else _segs8):
            if (len(_seg8) == 1 and _i8 > 0
                    and _sing(_seg8[0]) in _RESCUE8Q
                    and sum(1 for _w8 in _segs8[_i8 - 1]
                            if _broadq(_w8)) >= 2):
                return True
            if len(_seg8) >= 4:
                _bc8 = sum(1 for _w8 in _seg8
                           if _broadq(_w8))
                _last8 = _sing(_seg8[-1])
                _prev8 = _sing(_seg8[-2])
                _resc8 = (
                    _last8 in _RESCUE8Q
                    and _prev8 in _RESCUE8Q[_last8]
                    and sum(1 for _w8 in _seg8[:-1]
                            if _broadq(_w8)) <= (
                                3 if _last8 in (
                                    "me", "hours")
                                else 2))
                if (_bc8 >= 2 and not _resc8
                        and not _coherent9q(_seg8)
                        and not (
                            _leet[0] in ("secret",
                                         "token", "key",
                                         "pin")
                            and len(_seg8) >= 2
                            and _seg8[-1] in _suf10
                            and _coherent9q(
                                _seg8[:-1]))):
                    return True
    # Residuals 13 breaker: session id / recovery
    # phrase + value refuses in query (manager/
    # policy phrases keep rendering).
    if (len(_leet) >= 4
            and (_leet[:2] in (["seed", "phrase"],
                               ["recovery", "phrase"])
                 or _leet[0] == "mnemonic")
            and _leet[2] not in ("manager",
                                 "policy", "vault",
                                 "holder")
            and not (_leet[2] == "recovery"
                     and len(_leet) <= 4)):
        return True
    if (len(_leet) >= 3
            and _leet[:2] in (["session", "id"],
                              ["recovery", "phrase"])
            and _leet[2] not in ("manager",
                                 "policy", "vault",
                                 "holder")):
        return True
    _pred19 = (
        len(_leet) in (4, 5)
        and _leet[0] in ("secret", "token",
                         "key", "pin")
        and _leet[1] in ("society", "bello",
                         "santa", "mascot", "menu",
                         "guide", "club", "order")
        and _leet[2] in ("is", "was", "are",
                         "were")
        and _leet[3] in (
            "ready", "meeting", "open",
            "closed", "today", "tonight",
            "full", "empty", "busy", "free",
            "happy", "good", "great", "fine",
            "okay", "ok", "here", "there",
            "home", "away", "back", "live",
            "early", "late", "garden",
            "party", "club", "gala",
            "quiet", "available", "now",
            "practice")
        and (len(_leet) == 4
             or _leet[4] in ("today",
                             "tonight", "now",
                             "open", "ready",
                             "closed")))
    _surn19 = (
        len(_leet) == 3
        and _leet[0] in ("secret", "token",
                         "key", "pin")
        and _leet[1] in ("society", "bello",
                         "santa", "mascot", "menu",
                         "guide", "club", "order")
        and _leet[2] in (
            "smith", "baker", "rose", "green",
            "hill", "park", "stone", "river",
            "lake", "carpenter", "young",
            "hall", "james", "price", "page",
            "black", "bishop", "knight",
            "eagle", "barnes", "west",
            "lane", "hunt", "burns",
            "fields", "abbey",
            "temple", "ready", "open",
            "closed"))
    if ((len(_leet) in (2, 3, 4, 5) or _phrase
            or _name10
            or (len(_leet) in (6, 7, 8)
                and _coherent9q(_leet[1:]))
            or (len(_leet) in (6, 7, 8, 9)
                and _leet[0] in ("secret", "token",
                                 "key", "pin")
                and _leet[-1] in _suf10
                and _coherent9q(_leet[1:-1]))
            or (len(_leet) in (6, 7, 8, 9)
                and _leet[0] in ("secret", "token",
                                 "key", "pin")
                and _leet[-1] in ("today", "and")
                and _coherent9q(_leet[1:-1])))
            and re.fullmatch(
                r"[A-Za-z0-9$@\s._,-]+",
                _norm.strip().rstrip("!.,?"))
            and not any(
                c.isdigit()
                for _tk in re.findall(
                    r"[A-Za-z0-9$@]+", _norm)[1:]
                for c in _tk)
            and (_phrase or _name10 or _pred19
                 or _surn19 or (
                _leet[0] in _combos
                and (_sing(_leet[1])
                     in _combos[_leet[0]]
                     or (_leet[0] in ("secret",
                                      "token")
                         and _leet[1] in _tail)
                     or (_leet[0] in ("key", "pin")
                         and _leet[1] in (
                             "society", "bello",
                             "santa", "mascot",
                             "menu", "guide", "club",
                             "order")
                         and (_coherent9q(_leet[1:])
                              or _name10
                              or len(_leet) == 2
                              or _leet[2:] in (
                                  ["today"],
                                  ["tonight"],
                                  ["meeting"],
                                  ["ready"],
                                  ["open"],
                                  ["closed"],
                                  ["club"],
                                  ["party"],
                                  ["event"],
                                  ["gala"],
                                  ["notes"],
                                  ["hours"],
                                  ["meeting",
                                   "today"])))
                     # Residuals 19: legit predicate
                     # sentence passes query like free
                     # renders ("secret society is
                     # ready/meeting/open/closed");
                     # surname predicates still refuse
                     # (not in the predicate set).
                     or (_leet[0] in (
                             "secret", "token",
                             "key", "pin")
                         and _leet[1] in (
                             "society", "bello",
                             "santa", "mascot",
                             "menu", "guide",
                             "club", "order")
                         and len(_leet) in (4, 5)
                         and _leet[2] in (
                             "is", "was", "are",
                             "were")
                         and _leet[3] in (
                             "ready", "meeting",
                             "open", "closed",
                             "today", "tonight",
                             "full", "empty",
                             "busy", "free",
                             "happy", "good",
                             "great", "fine",
                             "okay", "ok", "here",
                             "there", "home",
                             "away", "back",
                             "live", "early",
                             "late", "garden",
                             "party", "club",
                             "gala", "practice")
                         and (len(_leet) == 4
                              or _leet[4] in (
                                  "today",
                                  "tonight")))
                     # Residuals 19: society +
                     # closed-set surname passes
                     # query like free renders
                     # ("secret society smith");
                     # hunter/fox still refuse.
                     or (_leet[0] in (
                             "secret", "token",
                             "key", "pin")
                         and _leet[1] in (
                             "society", "bello",
                             "santa", "mascot",
                             "menu", "guide",
                             "club", "order")
                         and len(_leet) == 3
                         and _leet[2] in (
                             "smith", "baker",
                             "rose", "green",
                             "hill", "park",
                             "stone", "river",
                             "lake", "carpenter",
                             "young", "hall",
                             "james", "price",
                             "page", "black",
                             "bishop", "knight",
                             "eagle")))
                and all(_tail7(_i) and (
                    _leet[0] in ("secret", "token",
                                 "key", "pin")
                    or _sing(_leet[_i])
                    not in _NEW11)
                    for _i in
                    range(2, len(_leet)))))):
        return False
    if len(_leet) >= 2 and _leet[0] in ("secret", "token", "password", "pin", "key", "otp", "pwd", "passcode", "passphrase", "passwd", "mnemonic", "credential", "credentials", "bearer"):
        return True
    if _SECRET_QUERY.search(_norm):
        return True
    # Leet/glued/spaced twins of the same gate.
    return bool(re.search(
        r"(?:[t7][o0]k[e3]n|[s5$][e3]cr[e3][t7]|"
        r"p[a4@][s5$][s5$]w[o0]rd|k[e3]y|"
        r"p[i1]n|[o0][t7]p|pwd|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|"
        r"[s5$][e3][s5$][s5$][i1][o0]n[\s_-]?[i1]d)"
        r"(?:\s*[:=]\s*\S|\s+\S*\d"
        r"|[-_./;,:+~|#@()\[\]]\S*\d"
        r"|[A-Za-z0-9]*\d[A-Za-z0-9]*)"
        r"|[t7]\s+[o0]\s+k\s+[e3]\s+n(?:\s*[:=]|\s+\S*\d)"
        r"|p\s+[i1]\s+n\s+\S*\d"
        r"|p\.i\.n\S*\d|[o0]\s+[t7]\s+p\s+\S*\d"
        r"|(?:[A-Za-z][\s._-]){2,}[A-Za-z]\s+\S*\d"
        r"|pass[\s_-]word\s+\S*\d",
        _norm, re.I))


#: Secret-shaped FREE TEXT in public dicts/renderers.
#: keyword[:=]value always redacts (quoted multi-word
#: values whole); keyword<sep/space>value redacts when
#: the value looks secret-ish (digit+len>=8 or
#: len>=16), so legit names like Secret Society /
#: Token Bello / Token 2026 still render.  Bare token
#: shapes redact anywhere.  Keyword matching folds
#: homoglyphs/fullwidth/zero-width first, so obfuscated
#: keywords cannot slip the value past.  Dict-level
#: twin of the format renderer: format alone left
#: hash/settled_how/detail echoing to API callers.
#: Button payloads are the one named exemption (see
#: _public_copy): redacting them breaks tap binding.
class _RedactTotal:
    """secret_redactions counter, per execution context.

    A module list interleaved counts across concurrent
    doors (naming only, but wrong names).  An int in a
    ContextVar: threads/tasks each count their own
    redactions, copy_context snapshots do not leak back,
    nested doors in one context still share the delta
    the since-entry merge rule expects."""

    _var = contextvars.ContextVar(
        "septorch_redact_total", default=0)

    def __getitem__(self, _i):
        return self._var.get()

    def __setitem__(self, _i, value):
        self._var.set(int(value))


_REDACT_TOTAL = _RedactTotal()
# Leet spellings count as the keyword (t0ken=, p4ssw0rd,
# s3cr3t, k3y): each letter admits its common leet twin.
# Legit words are safe: a separator/glued-secretish value
# is still required after the keyword.
_SECRET_KW = (
    r"(?:[a4@]p[i1][\s_-]?k[e3]ys?|"
    r"[a4@]cc[e3]ss[\s_-]?t[o0]k[e3]ns?|"
    r"[a4@]uth[\s_-]?t[o0]k[e3]ns?|"
    r"pr[i1]v[a4@][t7][e3][\s_-]?k[e3]ys?|"
    r"[s5$][e3]cr[e3][t7][\s_-]?k[e3]ys?|[t7][o0]k[e3]ns?|"
    r"[s5$][e3]cr[e3][t7]s?|p[a4@][s5$][s5$]w[o0]rds?|p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
    r"p[a4@][s5$][s5$]c[o0]d[e3]|p[a4@][s5$][s5$]wd|pwd|cr[e3]d[e3]n[t7][i1][a4@]ls?|"
    r"[s5$][e3][s5$][s5$][i1][o0]n[\s_-]?[i1]ds?|[o0][t7]p|p[i1]n|k[e3]y)")
_SECRET_PATTERNS = [
    (re.compile(
        r"[\"']?" + _SECRET_KW +
        r"[\"']?\s*[:=]\s*[\"'](?P<val>[^\"'\n]{1,200})[\"']",
        re.I), None),
    (re.compile(
        r"[\"']?" + _SECRET_KW +
        r"[\"']?\s*[:=]\s*(?P<val>[^\s\"',}\]]+)", re.I),
     None),
    (re.compile(
        r"\b(?:seed\s*phrase|mnemonic|"
        r"recovery\s*phrase)"
        r"(?:\s*[:=,;|]\s*|\s+)"
        r"(?P<val>(?:[A-Za-z]{2,}"
        r"[\s\-_/.,;:+&|]+){2,}[A-Za-z]{2,})",
        re.I), None),
    # Residuals 14 breaker: strong keyword +
    # common-head coherent phrase (camera/map/
    # birthday/dog...) redacts whole; and/comma
    # chains after strong keywords redact whole;
    # hunter/attended/suffix tail after a broad
    # phrase and suffix head redact.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:password|passphrase|"
        r"passcode|passwd|pwd|otp|api[\s_-]?key|"
        r"access[\s_-]?token|private[\s_-]?key|"
        r"secret[\s_-]?key|mnemonic|credential|"
        r"credentials|bearer)\s+"
        r"(?P<val>(?:camera|map|birthday|dog|cat|"
        r"stage|story|chapter|actor|swim|sprint|"
        r"boardgames?|dance|textile|birding|"
        r"wintersport|classroom|theater|craft|"
        r"food|sport|nature|animal|transport|"
        r"subject|weather|space|clothing|tools|"
        r"outdoors|games|pets|seasonal|"
        r"celebration|reading|geography|garden|"
        r"art|music|profession|home|wellness|"
        r"gardening)"
        r"(?:[\s,;]+[A-Za-z]{2,}){2,})",
        re.I), None),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:password|passphrase|"
        r"passcode|passwd|pwd|otp|api[\s_-]?key)"
        r"[\s,;|]+(?P<val>[A-Za-z]{2,}"
        r"(?:\s*(?:,|;|\||\band\b)\s*"
        r"[A-Za-z]{2,}){2,})",
        re.I), None),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:secret|token)\s+"
        r"(?:[A-Za-z]{2,}\s+){3,}"
        r"(?P<val>hunter|attended|msc|cpa|ma)"
        r"(?![A-Za-z])",
        re.I), "tailsuffix17"),
    # Residuals 18: mnemonic phrase + guarded single
    # word redacts like query refuses / seed phrase
    # twin ("mnemonic phrase clay/elephant");
    # manager/policy/banana render via cond check.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:mnemonic|recovery|seed)"
        r"\s+phrase\s+"
        r"(?P<val>[A-Za-z]{2,}"
        r"(?:\s+[A-Za-z]{2,})?)",
        re.I), "mnemonic18"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:secret|token)\s+"
        r"(?P<val>(?:msc|cpa|ma)"
        r"(?:\s+[A-Za-z]{2,}){3,})",
        re.I), None),
    (re.compile(
        r"\b(?:authorization\s*[:=]\s*(?:bearer|basic)|"
        r"bearer)\s+(?P<val>[A-Za-z0-9._~+/=-]{6,})",
        re.I), None),
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"[-_|](?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "secretish"),
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"\s+(?:is\s+)?(?P<val>\S+)", re.I), "secretish"),
    (re.compile(
        r"(?P<val>-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"(?:.*?-----END [A-Z ]*PRIVATE KEY-----)?)",
        re.S), None),
    (re.compile(
        r"(?P<val>\b(?:sk[-_](?:live|test|proj|ant)?[-_]?"
        r"[A-Za-z0-9_-]{8,}|rk_live_[A-Za-z0-9]{8,}|"
        r"whsec_[A-Za-z0-9]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|"
        r"github_pat_[A-Za-z0-9_]{8,}|glpat-[\w-]{8,}|"
        r"xox[baprs]-[\w-]{8,}|AIza[\w-]{10,}|"
        r"(?:AKIA|ASIA)[0-9A-Z]{12,}|"
        r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\."
        r"[A-Za-z0-9_-]{4,})\b)"), None),
    # Intervening filler words: "token is the canary123456",
    # "password for my account is hunter2x9y8".  Bounded
    # filler vocabulary, value must still look secret-ish,
    # so "Secret Society" / "key to the city" render.
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"(?:\s*[:=]\s*|\s+)(?:is|was|equals?|for|the|a|an|my|your|"
        r"this|that|account|value|code|now|really|actually|currently|to)"
        r"(?:\s+(?:is|was|equals?|for|the|a|an|my|your|this|that|account|value|code|now|really|actually|currently|to)){0,4}\s+"
        r"(?P<val>\S+)", re.I), "secretish"),
    # Glued value, no separator: tokenABC12345678,
    # password12345678.  Suffix must start digit/uppercase
    # and carry a digit at len>=8, so tokenize / secretary /
    # Token2026 (suffix too short) still render.
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"(?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]{7,})",
        re.I), "glued"),
    # Separator-glued: token.canary123456, token/canary,
    # token#canary, token@canary, token(canary).
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"[./#@()](?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "secretish"),
    # Spaced/dotted keyword letters: "t o k e n = value",
    # "p.a.s.s.w.o.r.d: value".  [:=] required.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:[t7][\s._-]+[o0][\s._-]+k"
        r"[\s._-]+[e3][\s._-]+n|p[\s._-]+[a4@][\s._-]+"
        r"[s5$][\s._-]+[s5$][\s._-]+w[\s._-]+[o0]"
        r"[\s._-]+r[\s._-]+d|[s5$][\s._-]+[e3][\s._-]+c"
        r"[\s._-]+r[\s._-]+[e3][\s._-]+[t7]|k[\s._-]+"
        r"[e3][\s._-]+y|p[\s._-]+[i1][\s._-]+n)"
        r"\s*[:=]\s*(?P<val>[^\s\"',}\]]+)", re.I), None),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:[t7][\s._-]+[o0][\s._-]+k"
        r"[\s._-]+[e3][\s._-]+n|[s5$][\s._-]+[e3]"
        r"[\s._-]+c[\s._-]+r[\s._-]+[e3][\s._-]+[t7])"
        r"\s+(?P<val>\S+)", re.I), "secretish"),
    # Short codes: pin/otp/passcode/pwd + space + short
    # digit-bearing value is exactly the secret shape
    # ("pin 4821", "otp 731905", "passcode a1b2c3").
    # Year-shaped 4-digit values render (Pin 2026 clan).
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|pwd)"
        r"\s+(?:code\s+|is\s+)?(?P<val>\S+)",
        re.I), "shortcode"),
    # Password-family short values: "password hunter2"
    # (6-7 chars, digit-bearing) — below the secretish
    # len>=8 bar but still a credential shape.  A clan
    # literally named "Password Bello1" redacts in free
    # text (named tradeoff); name fields render it.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]wd|pwd)"
        r"\s+(?:is\s+)?(?P<val>\S+)", re.I), "pwdshort"),
    # Token/secret/key short mixes with >=3 digits:
    # "token abc123" redacts; "Token Bello1" (1 digit,
    # name-shaped) renders.
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"\s+(?:is\s+)?(?P<val>\S+)", re.I), "shortmix"),
    # Separator/spaced/filler twins of the short shapes:
    # pin-4821, p.i.n 4821, otp code is 731905,
    # token-abc123, t o k e n abc123, password-hunter2.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|pwd)"
        r"[-_./](?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|pwd)"
        r"(?:\s+(?:code|is)){1,3}\s+(?P<val>\S+)",
        re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[\s._-]+[i1][\s._-]+n|"
        r"[o0][\s._-]+[t7][\s._-]+p)"
        r"\s+(?P<val>\S+)", re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"[-_|./#@()](?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "shortmix"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]wd|pwd)"
        r"[-_|./#@()](?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "pwdshort"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:[t7][\s._-]+[o0][\s._-]+k"
        r"[\s._-]+[e3][\s._-]+n|[s5$][\s._-]+[e3]"
        r"[\s._-]+c[\s._-]+r[\s._-]+[e3][\s._-]+[t7])"
        r"\s+(?P<val>\S+)", re.I), "shortmix"),
    # Glued short: pin4821 otp731905 pwdabc123
    # passwordhunter2 tokenabc123 (pinball4821 renders:
    # suffix starts alpha, >7 or <3 digits).
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3])"
        r"(?P<val>[0-9][A-Za-z0-9]{3,7})"
        r"(?![A-Za-z0-9])",
        re.I), "gluedcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])pwd"
        r"(?P<val>[A-Za-z0-9]{4,8})(?![A-Za-z0-9])",
        re.I), "gluedcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]wd)"
        r"(?P<val>[A-Za-z0-9]{5,8})(?![A-Za-z0-9])",
        re.I), "gluedpwd"),
    (re.compile(
        r"(?<![A-Za-z0-9])[t7][o0]k[e3]ns?"
        r"(?P<val>[A-Za-z0-9]{5,8})(?![A-Za-z0-9])",
        re.I), "gluedtoken"),
    # Filler twins: pin number/for account/code is:/
    # is the, token code, password for account.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|pwd)"
        r"(?:\s+(?:code|number|is|for|the|account|"
        r"login|value)){1,4}\s*[:=]?\s+(?P<val>\S+)",
        re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"(?:\s+(?:code|number|is|for|the|account|"
        r"login|value|my|your)){1,4}\s*[:=]?\s+"
        r"(?P<val>\S+)", re.I), "shortmix"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"cr[e3]d[e3]n[t7][i1][a4@]ls?|mnemonic)"
        r"(?:\s+(?:code|number|is|for|the|account|"
        r"login|value|my|your)){0,4}\s*[:=]?\s+"
        r"(?P<val>\S+)", re.I), "pwdshort"),
    # Separator twins for pin/otp + spaced dash.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|pwd)"
        r"(?:[-_./;,:+~|#@()\[\]]|\s+[-\u2014]\s+)"
        r"(?P<val>[A-Za-z0-9][A-Za-z0-9._~+/=-]*)",
        re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])" + _SECRET_KW +
        r"\s+[-\u2014]\s+(?P<val>\S+)", re.I),
     "shortmix"),
    # Spaced password/passcode/key/pwd + is-filler,
    # dotted pin with separator value.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[\s._-]+[a4@][\s._-]+"
        r"[s5$][\s._-]+[s5$][\s._-]+w[\s._-]+[o0]"
        r"[\s._-]+r[\s._-]+d|p[\s._-]+[a4@][\s._-]+"
        r"[s5$][\s._-]+[s5$][\s._-]+c[\s._-]+[o0]"
        r"[\s._-]+d[\s._-]+[e3])"
        r"(?:\s+is)?\s+(?P<val>\S+)", re.I), "pwdshort"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:[o0][\s._-]+[t7][\s._-]+p|"
        r"p[\s._-]+[i1][\s._-]+n)"
        r"(?:\s+is)?(?:\s+|[-_./])"
        r"(?P<val>[A-Za-z0-9]\S*)", re.I), "shortcode"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:k[\s._-]+[e3][\s._-]+y|"
        r"p[\s._-]+w[\s._-]+d|"
        r"[t7][\s._-]+[o0][\s._-]+k[\s._-]+[e3]"
        r"[\s._-]+n|[o0][\s._-]+[t7][\s._-]+p|"
        r"p[\s._-]+[i1][\s._-]+n)"
        r"(?:\s+is)?(?:\s+|[-_./])"
        r"(?P<val>[A-Za-z0-9]\S*)", re.I), "shortmix"),
    # pass-word / pass_word / pass word hunter2.
    (re.compile(
        r"(?<![A-Za-z0-9])p[a4@][s5$][s5$][\s_-]?"
        r"w[o0]rds?\s+(?P<val>\S+)", re.I), "pwdshort"),
    # No-digit short values: "password hunter",
    # "token abcdef" — alpha-only lowercase/uppercase
    # value after a credential keyword is a credential
    # shape; Title-case values are names and render
    # ("Password Bello", "Token Bello", Secret Society).
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]wd|pwd|p[a4@][s5$][s5$]c[o0]d[e3]|"
        r"[t7][o0]k[e3]ns?|[s5$][e3]cr[e3][t7]s?|[o0][t7]p|p[i1]n)"
        r"(?:\s+(?:code|number|is|was|equals?|new|for|account|"
        r"login|value|my|your|the|a|an|now|really|actually|currently)){0,4}\s*[:=]?\s+"
        r"(?P<val>\S+)", re.I), "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|"
        r"[s5$][e3]cr[e3][t7]s?|[o0][t7]p|p[i1]n|"
        r"p[a4@][s5$][s5$]wd|pwd|[t7][o0]k[e3]ns?)"
        r"(?:[-_|./#@()]+|\s+[-\u2014]\s+)"
        r"(?P<val>[A-Za-z][A-Za-z_-]*)", re.I),
     "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[\s._-]+[a4@][\s._-]+"
        r"[s5$][\s._-]+[s5$][\s._-]+w[\s._-]+[o0]"
        r"[\s._-]+r[\s._-]+d|[t7][\s._-]+[o0][\s._-]+k"
        r"[\s._-]+[e3][\s._-]+n)"
        r"(?:\s+is)?\s+(?P<val>\S+)", re.I), "nodigit"),
    # Glued no-digit: passwordhunter tokenabcdef
    # (passwordless/tokenize suffixes too short / listed).
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$]w[o0]rds?|"
        r"p[a4@][s5$][s5$]phr[a4@][s5$][e3]|"
        r"p[a4@][s5$][s5$]c[o0]d[e3]|"
        r"[s5$][e3]cr[e3][t7]s?|pwd|"
        r"p[a4@][s5$][s5$]wd|"
        r"[t7][o0]k[e3]ns?)(?P<val>[A-Za-z]{5,12})"
        r"(?![A-Za-z0-9])", re.I), "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[a4@][s5$][s5$][\s_-]?"
        r"w[o0]rds?|[a4@]p[i1][\s_-]?k[e3]ys?|"
        r"[s5$][e3]cr[e3][t7][\s_-]k[e3]ys?|"
        r"pr[i1]v[a4@][t7][e3][\s_-]k[e3]ys?|"
        r"cr[e3]d[e3]n[t7][i1][a4@]ls?|k[e3]y)"
        r"(?:\s+(?:code|number|is|was|equals?|new|for|"
        r"account|login|value|my|your|the|a|an|now|really|actually|currently)){0,4}\s*[:=]?\s+"
        r"(?P<val>\S+)", re.I), "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:[s5$][\s._-]+[e3][\s._-]+c"
        r"[\s._-]+r[\s._-]+[e3][\s._-]+[t7]|"
        r"p[\s._-]+[a4@][\s._-]+[s5$][\s._-]+"
        r"[s5$][\s._-]+c[\s._-]+[o0][\s._-]+d"
        r"[\s._-]+[e3])"
        r"(?:\s+is)?\s+(?P<val>\S+)", re.I),
     "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:mnemonic|"
        r"seed[\s_-]?phrase|credentials?|"
        r"session(?:[\s_-]?id)?|auth[\s_-]?token)"
        r"(?:\s+(?:code|number|is|was|equals?|new|for|"
        r"account|login|value|my|your|the|a|an|now|"
        r"really|actually|currently)){0,4}"
        r"\s*[:=]?\s+(?P<val>\S+)", re.I), "nodigit"),
    (re.compile(
        r"(?<![A-Za-z0-9])(?:k[\s._-]+e[\s._-]+y|"
        r"p[\s._-]+i[\s._-]+n|o[\s._-]+t[\s._-]+p|"
        r"a[\s._-]+p[\s._-]+i\s+key)"
        r"(?:\s+is)?\s+(?P<val>\S+)", re.I),
     "nodigit"),
    # pin_code / pin-code as keyword phrase.
    (re.compile(
        r"(?<![A-Za-z0-9])(?:p[i1]n|[o0][t7]p)[\s_-]?"
        r"c[o0]d[e3](?:\s+is)?\s*[:=]?\s+"
        r"(?P<val>\S+)", re.I), "shortcode"),
]

# Whole-string public-name shape: "Token 12345678" as a
# clan/player NAME (or its canonical handle) is a chosen
# public name, not a leaked credential — free text still
# redacts it, name fields render it, button params
# naming it mint.  Keyword + digits only, nothing else.
_NAME_DIGITS = re.compile(
    r"(?i)^(?:tokens?|secrets?|keys?|passwords?|passwd|"
    r"passphrase|credentials?|"
    r"bearer)[\s_-]+\d{5,}\Z")


# Residuals 7: broad legit common-noun vocabulary.
# "secret waterfall / banana bread / winter market",
# "key coffee shop", "pin dog park" are ordinary
# searches/phrases, not credentials -- but only after
# secret/token/key/pin.  After password/passcode/otp/
# pwd/passphrase/mnemonic/credential/bearer/api-key
# the same word stays credential-shaped and redacts/
# refuses.  Credential-dictionary animals (hunter/
# fox/wolf/bear/lion/tiger) are deliberately absent.
_LEGIT_BROAD7 = {
    "waterfall", "banana", "bread", "coffee", "tea",
    "school", "library", "dog", "cat", "sunflower",
    "ocean", "mountain", "cabin", "winter", "summer",
    "autumn", "spring", "harvest", "campfire",
    "breeze", "leaves", "leaf", "snowflake", "rainbow",
    "moonlight", "starlight", "sunrise", "sunset",
    "meadow", "orchard", "vineyard", "bakery", "cafe",
    "kitchen", "bedroom", "bathroom", "playground",
    "bookstore", "pumpkin", "apple", "peach", "cherry",
    "strawberry", "blueberry", "lemon", "orange",
    "mango", "pineapple", "coconut", "chocolate",
    "vanilla", "caramel", "honey", "sugar", "spice",
    "cinnamon", "ginger", "peppermint", "lavender",
    "rose", "tulip", "daisy", "orchid", "jasmine",
    "willow", "maple", "oak", "pine", "cedar", "birch",
    "lake", "pond", "stream", "lighthouse", "cottage",
    "lodge", "barn", "terrace", "balcony", "courtyard",
    "plaza", "avenue", "street", "station", "airport",
    "golden", "silver", "crystal", "emerald", "ruby",
    "sapphire", "diamond", "pearl", "ivory", "jade",
    "amber", "coral", "velvet", "silk", "cotton",
    "wooden", "marble", "granite", "copper", "bronze",
    "championship", "leaderboard", "victory",
    "celebration", "anniversary", "reunion",
    "graduation", "performance", "exhibition",
    "gallery", "workshop", "seminar", "conference",
    "summit", "retreat", "adventure", "journey",
    "voyage", "expedition", "safari", "cruise",
    "camping", "hiking", "fishing", "swimming",
    "surfing", "skiing", "skating", "cycling",
    "running", "marathon", "yoga", "meditation",
    "fitness", "wellness", "spa", "massage", "salon",
    "barber", "brunch", "dessert", "pastry", "cookie",
    "brownie", "muffin", "pancake", "waffle", "pizza",
    "pasta", "sushi", "burger", "sandwich", "salad",
    "soup", "stew", "curry", "taco", "burrito",
    "noodle", "ramen", "dumpling", "barbecue", "grill",
    "thunderstorm", "lightning", "thunder", "rainfall",
    "snowfall", "sunshine", "daylight", "twilight",
    "dawn", "dusk", "midnight", "midday", "afternoon",
    "morning", "evening", "volcano", "glacier",
    "canyon", "cliff", "cave", "cavern", "grotto",
    "lagoon", "reef", "shore", "coast", "bay",
    "peninsula", "plateau", "peak", "ridge",
    "pathway", "boardwalk", "pier", "dock", "marina",
    "windmill", "observatory", "planetarium",
    "aquarium", "zoo", "botanical", "greenhouse",
    "conservatory", "pavilion", "gazebo", "fountain",
    "statue", "monument", "memorial", "cathedral",
    "chapel", "temple", "palace", "mansion", "villa",
    "bungalow", "apartment", "penthouse", "studio",
    "loft", "townhouse", "shell",
    "trail", "path", "route", "hike", "trek",
    "treasure", "compass", "anchor", "sailboat",
    "canoe", "kayak", "bicycle", "motorcycle",
    "scooter", "skateboard", "roller", "icecream",
    "cupcake", "donut", "doughnut", "croissant",
    "bagel", "pretzel", "popcorn", "peanut", "almond",
    "walnut", "hazelnut", "cashew", "pecan",
    "avocado", "tomato", "potato", "carrot", "onion",
    "garlic", "basil", "mint", "rosemary", "thyme",
    "oregano", "parsley", "cilantro", "spinach",
    "lettuce", "cucumber", "broccoli", "cauliflower",
    "mushroom", "pepper", "chili", "lime", "melon",
    "grape", "plum", "pear", "fig", "date", "olive",
    "annual", "fan", "chef", "special", "local",
    "national", "international", "regional", "urban",
    "rural", "coastal", "tropical", "arctic", "desert",
    "alpine", "rustic", "vintage", "modern", "classic",
    "traditional", "festive", "seasonal", "holiday",
    "weekend", "weekday", "daily", "weekly", "monthly",
    "yearly", "opening", "closing", "grand", "royal",
    "imperial", "majestic", "serene", "tranquil",
    "peaceful", "hidden", "sacred", "ancient",
    "historic", "legendary", "mystical", "enchanted",
    "magical", "wonderful", "beautiful", "lovely",
    "charming", "cozy", "cosy", "snug", "warm",
    "bright", "sunny", "cloudy", "misty", "foggy",
    "snowy", "rainy", "windy", "stormy", "frosty",
    "stairs", "card", "hours", "baking", "leather",
    "ball", "tree", "near", "west", "east", "north",
    "south", "central", "upper", "lower", "little",
    "kyoto", "lagos", "nigeria", "me", "us", "you",
    "him", "her", "them",
    # Residuals 8: hobbies, crafts, professions,
    # foods, places, non-classic animals.  Classic
    # credential-dictionary animals (hunter/fox/wolf/
    # bear/lion/tiger) stay absent by design.
    "pottery", "origami", "calligraphy", "knitting",
    "crochet", "quilting", "woodworking", "ceramic",
    "porcelain", "embroidery", "weaving", "tapestry",
    "mosaic", "fresco", "mural", "sculpture",
    "photography", "astronomy", "geology", "botany",
    "zoology", "archaeology", "birdwatching",
    "stargazing", "kayaking", "canoeing", "climbing",
    "bouldering", "geocaching", "orienteering",
    "archery", "fencing", "judo", "karate",
    "taekwondo", "aikido", "capoeira", "parkour",
    "gymnastics", "acrobatics", "juggling",
    "snowboarding", "skateboarding", "surfboard",
    "paddleboard", "windsurfing", "paragliding",
    "skydiving", "locksmith", "beekeeper",
    "bookbinder", "glassblower", "blacksmith",
    "silversmith", "goldsmith", "watchmaker",
    "clockmaker", "shoemaker", "tailor", "milliner",
    "cobbler", "cartographer", "calligrapher",
    "illustrator", "animator", "sculptor", "painter",
    "poet", "novelist", "playwright", "composer",
    "conductor", "violinist", "cellist", "pianist",
    "guitarist", "drummer", "singer", "dancer",
    "choreographer", "architect", "engineer",
    "surveyor", "geologist", "botanist", "zoologist",
    "astronomer", "archaeologist", "historian",
    "librarian", "archivist", "curator", "florist",
    "gardener", "arborist", "vintner", "brewer",
    "distiller", "baker", "chocolatier", "barista",
    "sourdough", "baguette", "focaccia", "ciabatta",
    "brioche", "scone", "crumpet", "crepe",
    "galette", "quiche", "frittata", "omelette",
    "shakshuka", "ratatouille", "gazpacho",
    "minestrone", "risotto", "paella", "jambalaya",
    "gumbo", "biryani", "pilaf", "couscous",
    "tabbouleh", "falafel", "hummus", "tzatziki",
    "quokka", "axolotl", "pangolin", "narwhal",
    "capybara", "alpaca", "llama", "donkey", "goat",
    "sheep", "chicken", "duck", "goose", "penguin",
    "flamingo", "peacock", "turtle", "frog",
    "butterfly", "dragonfly", "firefly", "ladybug",
    "snail", "octopus", "jellyfish", "seahorse",
    "starfish", "arboretum", "apiary", "aviary",
    "terrarium", "monastery", "abbey", "basilica",
    "pagoda", "shrine", "fortress", "citadel",
    "drawbridge", "moat", "turret", "spire", "dome",
    "archway", "colonnade", "rotunda", "atrium",
    "cloister", "cello", "flute", "clarinet",
    "saxophone", "banjo", "ukulele", "harmonica",
    "accordion", "lesson", "lessons", "workshop",
    "studio", "teacher", "instructor", "keeper",
    "plan", "plans", "schedule", "calendar",
    "ballet", "opera", "jazz", "painting", "drawing",
    "sewing", "cooking", "dancing", "singing",
    "dance", "art", "music", "poetry", "prose",
    "fiction", "novel", "drama", "comedy", "tragedy",
    "romance", "mystery", "thriller", "horror",
    "fantasy", "science", "geography", "mathematics",
    "physics", "chemistry", "biology", "philosophy",
    "psychology", "sociology", "economics",
    "politics", "literature", "language", "grammar",
    "vocabulary", "spelling", "reading", "writing",
    "speaking", "listening", "house",
    # Residuals 9: sports, transport, geography,
    # school, food, everyday places.  Classic
    # credential animals stay absent.
    "football", "basketball", "baseball", "softball",
    "tennis", "golf", "hockey", "rugby", "cricket",
    "volleyball", "badminton", "tabletennis", "boxing",
    "wrestling", "diving", "rowing", "sailing",
    
    
    
    
    
    
    "bus", 
    
    
    
    
    
    
    
    
    
    
    
    
    "school", 
    
    
    
    "jam", "jelly", "marmalade", "pickle", "pickles",
    "sauce", "ketchup", "mustard", "mayonnaise",
    "vinegar", "oliveoil", "butter", "cheese",
    "yogurt", "yoghurt", "cream", "milk", "egg",
    "eggs", "bacon", "sausage", "ham", "turkey",
    "chicken", "beef", "pork", "lamb", "salmon",
    "tuna", "shrimp", "crab", "lobster", "oyster",
    "raspberry", "blackberry", "cranberry", "fig",
    "plum", "pear", "peach", "apricot", "nectarine",
    "melon", "watermelon", "cantaloupe", "kiwi",
    "papaya", "guava", "lychee", "durian", "rambutan",
    
    
    
    
    
    
    
    "cake", "bus", "stop", "lounge", "alley",
    "math", "english", "green", "black", "boots",
    "racket", "dorm", "dormitory", "york", "florida",
    "francisco", "ice", "hot", "car", "rental",
    "new", "bowling", "college", "university",
    "violin", "guitar", "trumpet", "drum",
    "stadium", "tournament",
    "dentist", "doctor", "nurse", "surgeon",
    "pharmacist", "therapist", "counselor",
    "engineer", "architect", "plumber",
    "electrician", "carpenter", "mechanic",
    "farmer", "baker", "chef", "artist",
    "musician", "writer", "librarian",
    "firefighter", "gardener", "photographer",
    "designer", "scientist", "professor",
    "fireplace", "porch", "attic", "basement",
    "hallway", "staircase", "bookshelf",
    "armchair", "sofa", "curtain", "carpet",
    "candle", "blanket", "pillow", "teapot",
    "kettle",
    "bakery", "pharmacy", "grocery",
    "harbor", "lighthouse", "windmill",
    "observatory", "planetarium", "aquarium",
    "greenhouse", "conservatory", "pavilion",
    "gazebo", "fountain", "statue", "monument",
    "cathedral", "chapel", "temple", "palace",
    "mansion", "villa", "bungalow", "apartment",
    "penthouse", "loft", "townhouse",
    "notebook", "pencil", "crayon", "marker",
    "scissors", "ribbon", "button", "zipper",
    "umbrella", "backpack", "suitcase",
    "wallet", "glasses", "sunglasses",
    "bracelet", "necklace", "earring",
    "perfume", "lotion", "shampoo", "soap",
    "towel", "mirror", "brush", "comb",
    "river", "forest", "meadow", "valley",
    "canyon", "cliff", "waterfall", "rainbow",
    "sunrise", "sunset", "breeze", "leaves",
    "snowflake", "campfire", "harvest",
    "orchard", "vineyard", "willow", "maple",
    "cedar", "birch", "lavender", "tulip",
    "daisy", "orchid", "jasmine", "sunflower",
    "moonlight", "starlight", "thunderstorm",
    "lightning", "glacier", "volcano",
    "lagoon", "reef", "teacher",
    # Residuals 11: animals (non-credential),
    # transport, school subjects, everyday nouns.
    # Classic credential animals stay absent;
    # tail places (recital/habitat/sanctuary/depot)
    # kept out so bound counts do not shift.
    "elephant", "giraffe", "zebra", "hippo",
    "rhino", "panda", "koala", "kangaroo",
    "gorilla", "lemur", "otter", "beaver",
    "moose", "bison", "camel", "train", "plane",
    "boat", "ship", "ferry", "tram", "subway",
    "helicopter", "rocket", "algebra", "geometry",
    "calculus", "trigonometry", "arithmetic",
    "civics", "soccer", "lacrosse", "handball",
    "helmet", "textbook", "history",
    # Residuals 12: cooking verbs (roasting twin
    # of baking), space, clothing, tools.  Tail
    # places (storm/forecast/toolbox/workbench)
    # kept out so bound counts do not shift.
    "roasting", "grilling", "frying", "boiling", "pan",
    "steaming", "simmering", "comet", "asteroid",
    "meteor", "planet", "orbit", "galaxy",
    "nebula", "eclipse", "solstice", "equinox",
    "constellation", "zodiac", "telescope",
    "jacket", "sweater", "scarf", "gloves",
    "mittens", "shoes", "hat", "dress", "shirt",
    "costume", "outfit", "wardrobe", "closet",
    "hammer", "wrench", "screwdriver", "pliers",
    "chisel", "mallet", "glove", "mitten",
    "boot", "shoe", "plier",
    # Residuals 13: outdoors, garden flowers,
    # art supplies, baking, games, fishing,
    # wellness, cycling.  Tail places (board/
    # road/race) kept out so bound counts hold.
    "tent", "lantern", "hammock", "hydrangea", "peony", "iris",
    "violet", "pansy", "marigold", "petunia", "geranium", "begonia",
    "azalea", "camellia", "magnolia", "hibiscus", "gardenia",
    "freesia", "anemone", "canvas", "easel", "palette", "sketchbook",
    "charcoal", "watercolor", "acrylic", "flour", "yeast", "dough",
    "batter", "frosting", "chess", "pawn", "knight", "bishop", "rook",
    "checkers", "domino", "rod", "reel", "bait", "paddle", "mat",
    "stretch", "breathing", "pilates", "pedal", "wheel", "saddle",
    # Residuals 13 breaker widen.
    "seed", "soil", "compost", "watering", "shovel", "rake", "hoe",
    "pruning", "planting", "weeding", "herb", "vegetable",
    "fertilizer", "mulch", "trowel", "spade", "tackle", "hook", "lure",
    "trout", "bass", "catfish", "perch", "pike", "casting", "campsite",
    "sleeping", "marshmallow", "cooler", "stove", "oven", "rolling",
    "oboe", "bassoon", "harp", "trombone", "tuba", "horn", "viola",
    "organ", "harpsichord", "mandolin", "fiddle", "robin", "sparrow",
    "finch", "eagle", "owl", "hawk", "whale", "dolphin", "shark",
    "bee", "ant", "beetle", "spider", "drill", "saw", "nail", "screw",
    "bolt", "jeans", "tshirt", "handbag", "skirt", "trousers", "socks",
    "moon", "star", "sun", "earth", "rain", "snow", "wind", "rice",
    "bean", "corn", "sneakers", "coat", "level",
    # Residuals 14 new broad words; tails pool/
    # track/theater/party/beach kept out.
    "swim", "goggles", "lane", "stroke", "freestyle", "backstroke", "sprint", "relay", "hurdle", "jogging", "camera", "lens", "tripod", "aperture", "shutter", "portrait", "landscape", "actor", "actress", "stage", "rehearsal", "monologue", "map", "globe", "atlas", "continent", "latitude", "longitude", "hemisphere", "chapter", "author", "bookmark", "story", "poem", "birthday", "balloon", "confetti", "streamer", "rabbit", "hamster", "puppy", "kitten", "yarn", "pattern",
    # Residuals 15 category heads + closed vocab.
    "theater", "pet", "craft", "food", "sport", "nature", "profession", "home", "animal", "transport", "subject", "weather", "space", "clothing", "tool", "outdoor", "game", "textile", "birding", "wintersport", "boardgame", "classroom", "salsa", "tango", "waltz", "rhythm", "loom", "sledding", "garden", "gardening",
    # Residuals 17 closed vocab; tails studio/beach/
    # gallery/garden/library/road already broad/tail.
    "clay", "glaze", "kiln", "wave", "tide", "color",
    "colour", "page", "bike", "flower", "pottery",
    "surfing", "surfboard", "paddleboard",
    # Residuals 18 closed vocab.
    "wool", "breath", "loaf", "mountain", "road",
    "needles", "pose", "cake", "boots", "camp",
    # Residuals 19 closed vocab.
    "goal", "hoop", "lap", "training", "slope",
    "bean", "roast", "seaweed", "greens", "broth",
    "vegetable", "basil", "pasta",
    # Residuals 19 breaker closed vocab.
    "sketching", "sculpting", "acting",
    "poker", "bingo", "trivia", "karaoke",
    "hunting", "walking", "scrapbooking",
    "journaling", "metalworking",
    "glassblowing", "beekeeping", "magic",
    "crossword", "sudoku", "coding",
    "robotics", "electronics",
    "woodcarving", "leatherwork",
    "jewelry", "brewing", "winemaking",
    "pudding", "custard", "smoothie",
    "juice", "wine", "beer", "cocktail",
    "mocktail", "pickling", "fermenting",
    "canning", "lasagna", "spaghetti",
    "enchilada", "kimchi", "pho", "udon",
    "toast", "cereal", "oatmeal",
    "meatball",
}
# Residuals 11 breaker: new broad words render only
# after secret/token/key/pin; strong keywords
# (password/passcode/otp/...) must not launder them
# via combo+tail ("password history elephant").
_NEW11 = {
    "elephant", "giraffe", "zebra", "hippo",
    "rhino", "panda", "koala", "kangaroo",
    "gorilla", "lemur", "otter", "beaver",
    "moose", "bison", "camel", "train", "plane",
    "boat", "ship", "ferry", "tram", "subway",
    "helicopter", "rocket", "algebra", "geometry",
    "calculus", "trigonometry", "arithmetic",
    "civics", "soccer", "lacrosse", "handball",
    "helmet", "textbook", "history",
    # Residuals 12 new broad words, same guard.
    "roasting", "grilling", "frying", "boiling", "pan",
    "steaming", "simmering", "comet", "asteroid",
    "meteor", "planet", "orbit", "galaxy",
    "nebula", "eclipse", "solstice", "equinox",
    "constellation", "zodiac", "telescope",
    "jacket", "sweater", "scarf", "gloves",
    "mittens", "shoes", "hat", "dress", "shirt",
    "costume", "outfit", "wardrobe", "closet",
    "hammer", "wrench", "screwdriver", "pliers",
    "chisel", "mallet", "glove", "mitten",
    "boot", "shoe", "plier", "baking",
    "cooking", "grill",
    # Residuals 13 new broad words, same guard.
    "tent", "lantern", "hammock", "hydrangea", "peony", "iris",
    "violet", "pansy", "marigold", "petunia", "geranium", "begonia",
    "azalea", "camellia", "magnolia", "hibiscus", "gardenia",
    "freesia", "anemone", "canvas", "easel", "palette", "sketchbook",
    "charcoal", "watercolor", "acrylic", "flour", "yeast", "dough",
    "batter", "frosting", "chess", "pawn", "knight", "bishop", "rook",
    "checkers", "domino", "rod", "reel", "bait", "paddle", "mat",
    "stretch", "breathing", "pilates", "pedal", "wheel", "saddle",
    "seed", "soil", "compost", "watering", "shovel", "rake", "hoe",
    "pruning", "planting", "weeding", "herb", "vegetable",
    "fertilizer", "mulch", "trowel", "spade", "tackle", "hook", "lure",
    "trout", "bass", "catfish", "perch", "pike", "casting", "campsite",
    "sleeping", "marshmallow", "cooler", "stove", "oven", "rolling",
    "oboe", "bassoon", "harp", "trombone", "tuba", "horn", "viola",
    "organ", "harpsichord", "mandolin", "fiddle", "robin", "sparrow",
    "finch", "eagle", "owl", "hawk", "whale", "dolphin", "shark",
    "bee", "ant", "beetle", "spider", "drill", "saw", "nail", "screw",
    "bolt", "jeans", "tshirt", "handbag", "skirt", "trousers", "socks",
    "moon", "star", "sun", "earth", "rain", "snow", "wind", "rice",
    "bean", "corn", "sneakers", "coat", "level",
    # Residuals 14, same strong-keyword guard.
    "swim", "goggles", "lane", "stroke", "freestyle", "backstroke", "sprint", "relay", "hurdle", "jogging", "camera", "lens", "tripod", "aperture", "shutter", "portrait", "landscape", "actor", "actress", "stage", "rehearsal", "monologue", "map", "globe", "atlas", "continent", "latitude", "longitude", "hemisphere", "chapter", "author", "bookmark", "story", "poem", "birthday", "balloon", "confetti", "streamer", "rabbit", "hamster", "puppy", "kitten",
    # Residuals 15, same strong-keyword guard.
    "theater", "pet", "craft", "food", "sport", "nature", "profession", "home", "animal", "transport", "subject", "weather", "space", "clothing", "tool", "outdoor", "game", "textile", "birding", "wintersport", "boardgame", "classroom", "salsa", "tango", "waltz", "rhythm", "loom", "sledding", "garden", "gardening", "art", "music", "dance", "geography", "reading", "celebration", "seasonal", "fishing", "cycling", "swimming", "running", "photography", "dog", "cat", "board",
    # Residuals 16 strong tail places + closed vocab.
    "pool", "party", "beach", "park", "astronomy", "observatory", "hiking", "summit", "backpack", "sourdough", "yarn", "pattern", "boots", "camp",
    # Residuals 17, same strong-keyword guard.
    "clay", "glaze", "kiln", "wave", "tide", "color",
    "colour", "page", "bike", "flower", "surfboard",
    "paddleboard", "pottery", "surfing",
    # Residuals 18, same strong-keyword guard.
    "wool", "breath", "loaf", "mountain", "road",
    "needles", "pose", "cake", "boots",
    # Residuals 19, same strong-keyword guard.
    "goal", "hoop", "lap", "training", "slope",
    "roast", "seaweed", "greens", "broth",
    "basil", "pasta", "court", "pitch",
    # Residuals 19 breaker, same guard.
    "sketching", "sculpting", "acting",
    "poker", "bingo", "trivia", "karaoke",
    "hunting", "walking", "scrapbooking",
    "journaling", "metalworking",
    "glassblowing", "beekeeping", "magic",
    "crossword", "sudoku", "coding",
    "robotics", "electronics",
    "woodcarving", "leatherwork",
    "jewelry", "brewing", "winemaking",
    "pudding", "custard", "smoothie",
    "juice", "wine", "beer", "cocktail",
    "mocktail", "pickling", "fermenting",
    "canning", "lasagna", "spaghetti",
    "enchilada", "kimchi", "pho", "udon",
    "toast", "cereal", "oatmeal",
    "meatball",}


def _name_shaped(t):
    return type(t) is str and bool(
        _NAME_DIGITS.match(t.strip()))
_CONFUSE = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c",
    "х": "x", "у": "y", "і": "i", "ѕ": "s", "һ": "h",
    "к": "k", "м": "m", "н": "n", "т": "t", "в": "b",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M",
    "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "α": "a", "ο": "o", "е": "e", "ρ": "p",
    "τ": "t", "κ": "k", "ν": "v", "ι": "i",
}


def _secretish(val):
    v = val.strip(".,;:!?()[]{}<>\"'")
    return (len(v) >= 8
            and any(c.isdigit() for c in v)) or len(v) >= 16


def _redact_secret_text(text, counter=None,
                        _key=False, _strict=False,
                        _name_ctx=False):
    """Redact secret-shaped values in one exact string;
    never echo them.  Counts into counter (list) and
    the module total so boundaries can name
    secret_redactions instead of silently rewriting.
    Idempotent: [redacted] does not recount."""
    if type(text) is not str:
        text = str.__str__(text)
    folded, idx = [], []
    for i, c in enumerate(text):
        if unicodedata.category(c) == "Cf":
            continue
        c = _CONFUSE.get(c, c)
        c = "".join(
            d for d in unicodedata.normalize("NFD", c)
            if not unicodedata.combining(d))
        for d in unicodedata.normalize("NFKC", c):
            folded.append(d)
            idx.append(i)
    folded = "".join(folded)
    spans = []
    for pat, cond in _SECRET_PATTERNS:
        _pos = 0
        while _pos < len(folded):
            m = pat.search(folded, _pos)
            if m is None:
                break
            _pos = m.start() + 1
            val = m.group("val")
            if val.startswith("[redacted"):
                continue
            if cond == "tailsuffix17":
                # Residuals 17: msc/cpa/ma after an
                # all-broad distinct phrase (coherent
                # tail shape) and attended after
                # surname+suffix render; hunter and
                # chosen-word tails still redact.
                _pre17 = re.findall(
                    r"[A-Za-z]+",
                    folded[m.start():m.start("val")]
                    .lower())[1:]
                while _pre17 and _pre17[0] in (
                        "society", "bello", "santa",
                        "mascot", "menu", "guide",
                        "club", "order"):
                    _pre17 = _pre17[1:]
                # Residuals 18: and-chain coherent
                # suffix renders ("garlic and onion
                # and tomato kitchen msc").
                _pre17 = [_x for _x in _pre17
                          if _x != "and"]
                if val.lower() in ("msc", "cpa", "ma") \
                        and len(_pre17) >= 3 \
                        and len(set(_pre17)) == len(_pre17) \
                        and all(_x in _LEGIT_BROAD7
                                for _x in _pre17):
                    continue
                if val.lower() == "attended" \
                        and _pre17 and _pre17[-1] in (
                            "jr", "sr", "ii", "iii",
                            "iv", "md", "phd", "esq",
                            "dds", "rn", "msc", "cpa"):
                    continue
            if cond == "mnemonic18":
                _mw18 = val.lower().split()
                _mk18 = folded[m.start():].lower()
                if _mw18[0] in (
                        "manager", "policy", "vault",
                        "holder", "recovery",
                        "attended"):
                    continue
                if len(_mw18) == 1 and _mk18.startswith(
                        "mnemonic") and (
                        _mw18[0] in _LEGIT_BROAD7
                        and _mw18[0] not in _NEW11
                        or _mw18[0] in (
                            "meeting", "today",
                            "jr", "msc", "cpa")):
                    continue
            if cond == "secretish" and not _secretish(val):
                continue
            if cond in ("shortcode", "pwdshort",
                        "shortmix"):
                _v = val.strip(".,;:!?()[]{}<>\"'")
                _digits = sum(c.isdigit() for c in _v)
                if cond == "shortcode" and not (
                        4 <= len(_v) <= 8 and _digits
                        and _v.isalnum()
                        and not (len(_v) == 4
                                 and _v.isdigit()
                                 and 1900 <= int(_v)
                                 <= 2099)):
                    continue
                if cond == "pwdshort" and not (
                        5 <= len(_v) <= 7 and _digits
                        and (any(c.isalpha()
                                 for c in _v)
                             or len(_v) >= 6)):
                    continue
                if cond == "shortmix" and not (
                        5 <= len(_v) <= 7
                        and _digits >= 3
                        and (any(c.isalpha()
                                 for c in _v)
                             or len(_v) >= 6)):
                    continue
            if cond == "nodigit" and _key:
                continue
            if cond == "nodigit":
                _v = val.strip(".,;:!?()[]{}<>\"'")
                _pre7 = folded[m.start():m.start("val")]
                _vl7 = _v.lower()
                _vs7 = (_vl7[:-3] + "y"
                        if _vl7.endswith("ies")
                        and _vl7[:-3] + "y"
                        in _LEGIT_BROAD7
                        else _vl7[:-3] + "ie"
                        if _vl7.endswith("ies")
                        and _vl7[:-3] + "ie"
                        in _LEGIT_BROAD7
                        else _vl7[:-2] + "a"
                        if _vl7.endswith("ae")
                        and _vl7[:-2] + "a"
                        in _LEGIT_BROAD7
                        else _vl7[:-3] + "f"
                        if _vl7.endswith("ves")
                        and _vl7[:-3] + "f"
                        in _LEGIT_BROAD7
                        else _vl7[:-2]
                        if _vl7.endswith("es")
                        and _vl7[:-2] in _LEGIT_BROAD7
                        else _vl7[:-1]
                        if _vl7.endswith("s")
                        else _vl7)
                if ((_vl7 in _LEGIT_BROAD7
                        or _vs7 in _LEGIT_BROAD7
                        or _vl7 in ("party", "story",
                                    "valley", "class",
                                    "parties", "stories",
                                    "valleys", "classes",
                                    "storm", "forecast",
                                    "toolbox", "workbench",
                                    "recital", "habitat",
                                    "sanctuary", "depot",
                                    "storms", "forecasts",
                                    "toolboxes",
                                    "workbenches",
                                    "recitals", "habitats",
                                    "sanctuaries",
                                    "depots")
                        or _vl7 == "coffees")
                        and re.fullmatch(
                            r"(?i)(?:[s5$][e3]cr[e3][t7]|"
                            r"[t7][o0]k[e3]n|k[e3]y|"
                            r"p[i1]n)s?[ \t\r\n\-_.]+"
                            r"(?:(?:new|old|the|a|an)"
                            r"[ \t]+)?",
                            _pre7)):
                    continue
                _core = _v.replace("-", "").replace(
                    "_", "").replace("'", "")
                _pre = folded[m.start():m.start("val")]
                _before = folded[max(0, m.start() - 24):
                                 m.start()].lower()
                _explicit = (
                    _strict
                    or val[:1] in ("'", '"', "(", "[", "{", "<")
                    or re.search(
                        r"mnemonic|seed|credential|"
                        r"session", _pre.lower())
                    or ":" in _pre or "=" in _pre
                    or re.search(
                        r"\b(?:is|was|equals?|new|code|"
                        r"number|value|my|your|account|now|really|actually|currently|"
                        r"login)\b", _pre.lower())
                    or re.search(
                        r"[-_|./#@()\'\"\[\]{}<>"
                        r"\u2014\u2013]", _pre)
                    or re.search(
                        r"(?:api|secret|private|"
                        r"access)[\s_-]?key|"
                        r"seed[\s_-]?phrase",
                        _pre.lower())
                    or re.search(
                        r"(?:^|[\s(\'\"-])(?:my|your|"
                        r"our|his|her|their|new|the|"
                        r"this|that|old|current|real|"
                        r"login|account|admin|auth|"
                        r"master|public|encryption)"
                        r"(?:\s+|-)$", _before)
                    or re.search(
                        r"(?:^|\s)(?:api|secret|"
                        r"private|access|seed)\s+$",
                        _before)
                    # glued / spaced-keyword shapes are
                    # obfuscation, never a chosen name
                    or not re.search(r"[\s:=]", _pre)
                    or re.search(
                        r"(?:[A-Za-z][\s._-]){2,}",
                        _pre))
                _name_shape = (
                    (_core[:1].isupper()
                     and _core[1:] == _core[1:].lower()
                     and len(_core) >= 4)
                    or re.fullmatch(
                        r"(?:Mc|Mac)[A-Z][a-z]+",
                        _core)
                    or re.fullmatch(
                        r"[A-Z][a-z]+(?:-[A-Z][a-z]+)+",
                        _v)
                    or re.fullmatch(
                        r"[A-Z]'[A-Z][a-z]{2,}", _v)
                    or re.fullmatch(
                        r"(?:[A-Z][a-z]{2,}){2,}|"
                        r"(?:[A-Z][a-z])(?:[A-Z][a-z]{2,})|"
                        r"(?:[A-Z][a-z]){2}(?:[A-Z][a-z]{2,})"
                        r"(?:[A-Z][a-z]+)?", _core))
                if not (4 <= len(_core) <= 15
                        and _core.isalpha()
                        and not (_name_shape
                                 and not _explicit)
                        and (_v.lower() not in (
                            "society", "bello", "reset",
                            "change", "login", "account",
                            "entry", "field", "screen",
                            "manager", "policy", "less",
                            "phrase", "recovery",
                            "strength", "expires",
                            "expired", "required",
                            "invalid", "correct",
                            "incorrect", "accepted",
                            "rejected", "updated",
                            "created", "check", "checklist",
                            "holder", "holders", "based",
                            "economy", "market", "price",
                            "prices", "system", "systems",
                            "value", "values", "number",
                            "numbers", "length", "format",
                            "visible", "hidden", "shown",
                            "prompt", "dialog", "window",
                            "button", "buttons", "input",
                            "inputs", "lengths", "santa",
                            "service", "services",
                            "agent", "agents", "mission",
                            "garden", "recipe", "sauce",
                            "weapon", "weapons",
                            "history", "meeting",
                            "meetings", "features",
                            "feature", "points", "point", "launch",
                            "bridge", "wallet",
                            "contract", "standard",
                            "distribution", "bucket",
                            "gating", "vesting",
                            "unlock", "listing",
                            "airdrop", "staking",
                            "rewards", "level",
                            "vault", "handshake",
                            "identity", "ballot",
                            "ingredient", "admirer",
                            "keeper", "expiry",
                            "protected", "sharing",
                            "board", "cushion",
                            "stripe", "mascot",
                            "menu", "door", "room",
                            "world", "city", "island",
                            "castle", "tower", "gate",
                            "hall", "den", "base",
                            "camp", "fort", "arena",
                            "club", "house", "shop",
                            "store", "party", "event",
                            "show", "quest", "map",
                            "path", "trail", "chamber",
                            "tunnel", "stairs", "floor",
                            "attic", "basement",
                            "cellar", "library",
                            "archive", "journal",
                            "diary", "letter", "message",
                            "note", "notes", "list",
                            "guide", "book", "story",
                            "tale", "legend", "myth",
                            "order", "circle", "burn",
                            "burning", "supply",
                            "governance", "utility",
                            "sale", "presale",
                            "launchpad", "migration",
                            "swap", "exchange",
                            "trading", "mint", "minting",
                            "genesis", "allocation",
                            "emission", "inflation",
                            "deflation", "treasury",
                            "reserve", "liquidity",
                            "pool", "pools", "farm",
                            "farming", "yield", "vote",
                            "voting", "proposal",
                            "forum", "community",
                            "ecosystem", "network",
                            "protocol", "platform",
                            "project", "roadmap",
                            "whitepaper", "audit",
                            "security", "safety",
                            "support", "help",
                            "tutorial", "overview",
                            "summary", "update", "news",
                            "hint", "rules",
                            "requirements", "age",
                            "rotation", "generator",
                            "lock", "pad", "badge",
                            "button", "collection",
                            "collector", "location",
                            "drop", "drops", "set",
                            "pack", "case", "display",
                            "album", "chain", "chains",
                            "card", "cards", "fob",
                            "master", "skeleton",
                            "spare", "blank", "cutting",
                            "copy", "duplication",
                            "maker", "smith", "lime", "gift",
                            "gifts", "pie", "suit",
                            "email", "treasure",
                            "prize", "hunt", "race",
                            "festival", "picnic",
                            "wedding", "birthday",
                            "holiday", "vacation",
                            "park", "beach", "forest",
                            "valley", "harbor",
                            "museum", "concert",
                            "class", "course",
                            "lesson", "exam", "puzzle",
                            "riddle", "award", "medal",
                            "trophy", "movie", "film",
                            "song", "photo", "video",
                            "channel", "blog",
                            "article", "post",
                            "review", "score",
                            "result", "report",
                            "ticket", "costume",
                            "outfit", "dress",
                            "shirt", "jacket", "hat",
                            "shoes", "bag", "box",
                            "basket", "bottle",
                            "camera", "guitar",
                            "piano", "violin", "drum", "dinner", "lunch", "breakfast", "christmas", "gala", "banquet", "tart", "cheesecake", "wrapping", "cookbook", "ideas", "exchange", "night", "question", "tonight", "practice", "training", "session", "menus", "societies", "burnings", "recipes")
                             or ((_strict or re.search(
                                 r"\b(?:is|was|equals?)\b",
                                 _pre.lower()))
                                 and _v.lower() not in (
                                     "society", "bello",
                                     "santa", "mascot")
                                 and not (
                                     _strict
                                     and not re.search(
                                         r"\b(?:is|was|"
                                         r"equals?)\b|[:=]",
                                         _pre.lower())
                                     and _v.lower() in (
                                         "menu", "door",
                                         "burning",
                                         "supply",
                                         "governance",
                                         "hint", "lock",
                                         "chain", "card",
                                         "master",
                                         "generator",
                                         "badge",
                                         "collection",
                                         "island",
                                         "castle",
                                         "diary",
                                         "mint", "farm",
                                         "rules", "lime", "gift", "recipe", "treasure", "birthday", "dinner", "lunch", "breakfast", "christmas", "gala", "banquet", "tart", "cheesecake", "wrapping", "cookbook", "ideas", "exchange", "night", "hunt", "race", "festival", "picnic", "wedding", "holiday", "vacation", "park", "beach", "forest", "museum", "concert", "class", "course", "puzzle", "award", "medal", "trophy", "movie", "song", "photo", "video", "channel", "blog", "article", "post", "review", "score", "result", "report", "ticket", "costume", "outfit"))))):
                    continue
            if cond in ("gluedcode", "gluedpwd",
                        "gluedtoken"):
                _v = val.strip(".,;:!?()[]{}<>\"'")
                _digits = sum(c.isdigit() for c in _v)
                if not _v.isalnum() or not _digits:
                    continue
                if cond == "gluedcode" and not (
                        _v[0].isdigit() or _digits >= 3):
                    continue
                if cond == "gluedpwd" and not (
                        any(c.isalpha() for c in _v)
                        and len(_v) <= 8):
                    continue
                if cond == "gluedtoken" and _digits < 3:
                    continue
            if cond == "glued" and val.lower(
                    ).startswith(("ball", "point")):
                continue
            if cond == "glued" and not (
                    val.isalnum()
                    and any(c.isdigit() for c in val)
                    and _secretish(val)):
                continue
            spans.append((m.start("val"), m.end("val")))
            if cond in (None, "nodigit", "shortcode",
                        "pwdshort", "shortmix",
                        "secretish", "glued",
                        "gluedcode", "gluedpwd",
                        "gluedtoken"):
                _stop2 = {
                    "and", "the", "for", "clan",
                    "clans", "player", "players",
                    "shop", "shops", "game", "games",
                    "board", "room", "house", "club",
                    "team", "guild", "alliance",
                    "war", "wars", "season", "ranked",
                    "item", "items", "today",
                    "tomorrow", "yesterday", "now",
                    "please", "thanks", "thank",
                    "here", "there", "this", "that",
                    "with", "from", "your", "yours",
                    "mine", "ours", "their",
                    "theirs", "ourselves", "is",
                    "was", "are", "were", "has",
                    "have", "had", "will", "would",
                    "can", "could", "should", "not",
                    "but", "all", "any", "one",
                    "two", "new", "old", "expires", "york",
                    "florida", "francisco",
                    "expired", "expiry", "reset",
                    "change", "changed", "update",
                    "updated", "login", "account",
                    "entry", "field", "screen",
                    "manager", "policy", "phrase",
                    "recovery", "strength",
                    "required", "invalid", "correct",
                    "incorrect", "accepted",
                    "rejected", "created", "check",
                    "holder", "holders", "based",
                    "economy", "market", "price",
                    "prices", "system", "systems",
                    "value", "values", "number",
                    "numbers", "length", "format",
                    "visible", "hidden", "shown",
                    "prompt", "dialog", "window",
                    "button", "buttons", "input",
                    "inputs", "service", "services",
                    "agent", "agents", "mission",
                    "garden", "recipe", "sauce",
                    "weapon", "weapons", "history",
                    "meeting", "meetings", "feature",
                    "features", "points", "point",
                    "launch", "bridge", "wallet",
                    "contract", "standard",
                    "distribution", "bucket",
                    "gating", "vesting", "unlock",
                    "listing", "airdrop", "staking",
                    "rewards", "level", "vault",
                    "handshake", "identity",
                    "ballot", "ingredient",
                    "admirer", "keeper", "protected",
                    "sharing", "cushion", "stripe",
                    "mascot", "society", "bello",
                    "santa", "menu", "guide", "list",
                    "page", "site", "app", "tool",
                    "tools", "center", "centre",
                    "hub", "zone", "area", "world",
                    "city", "town", "village",
                    "island", "castle", "tower",
                    "gate", "door", "hall", "den",
                    "base", "camp", "fort", "arena",
                    "stadium", "event", "party",
                    "show", "quest", "map", "store",
                    "support", "help", "news",
                    "overview", "summary", "forum",
                    "community", "network",
                    "platform", "project",
                    "collection", "set", "pack",
                    "case", "album", "display",
                    "burn", "burning", "supply",
                    "governance", "utility", "sale",
                    "presale", "swap", "exchange",
                    "trading", "mint", "minting",
                    "treasury", "reserve",
                    "liquidity", "pool", "pools",
                    "farm", "farming", "yield",
                    "vote", "voting", "proposal",
                    "ecosystem", "protocol",
                    "roadmap", "audit", "security",
                    "safety", "tutorial", "hint",
                    "lock", "pad", "badge", "chain",
                    "chains", "card", "cards",
                    "fob", "master", "skeleton",
                    "spare", "blank", "copy",
                    "maker", "smith", "again",
                    "back", "soon", "later", "then",
                    "when", "where", "what", "who",
                    "why", "how", "into", "onto",
                    "over", "under", "about",
                    "after", "before", "during",
                    "while", "until", "since",
                    "because", "though", "although",
                    "however", "therefore", "thus",
                    "hence", "also", "just", "only",
                    "even", "still", "already",
                    "always", "never", "often",
                    "sometimes", "maybe", "perhaps",
                    "really", "actually", "currently",
                    "very", "quite", "rather",
                    "pretty", "much", "many", "few",
                    "more", "most", "less", "least",
                    "other", "another", "same",
                    "different", "first", "second",
                    "third", "last", "next",
                    "previous", "following",
                    "above", "below", "between",
                    "among", "through", "across",
                    "behind", "beyond", "within",
                    "without", "against", "toward",
                    "towards", "upon", "per", "via",
                    "etc", "eg", "ie", "vs",
                    "entered", "works", "failed",
                    "succeeds", "unlocks", "opens",
                    "revoked", "must", "password",
                    "token", "secret", "key", "pin",
                    "otp", "passcode", "passphrase",
                    "credential", "credentials",
                    "mnemonic", "bearer", "wrong"}
                _end = m.end("val")
                for _extra in range(5):
                    _m2 = re.match(
                        r"(?:[ \t\r\n]+"
                        r"|[ \t]*[/\-\u2014\u2013.!?;:|][ \t]*"
                        r"|[ \t]*[\)\]\}>\'\"][ \t\r\n]*"
                        r"|[ \t]+[\(\'\"\[\{][ \t]*)"
                        r"([^\s\(\'\"\[\{<.!?]{2,40})",
                        folded[_end:])
                    if not _m2:
                        break
                    _raw2 = _m2.group(1).rstrip(
                        ".,;:!?)\\]}>'\"")
                    if len(_raw2) < 2 or not any(
                            c.isalnum() for c in _raw2):
                        break
                    _w2 = _raw2.strip("'-").lower()
                    _pre_all = folded[
                        m.start():m.start("val")]
                    _strong = (
                        _strict or ":" in _pre_all
                        or "=" in _pre_all
                        or re.search(
                            r"\b(?:is|was|equals?)\b",
                            _pre_all.lower()))
                    _hard = {
                        "and", "the", "for", "today",
                        "tomorrow", "yesterday", "now",
                        "please", "thanks", "here",
                        "there", "this", "that", "with",
                        "from", "your", "is", "was",
                        "are", "were", "has", "have",
                        "will", "would", "can", "could",
                        "should", "must", "not", "but",
                        "entered", "works", "failed",
                        "succeeds", "unlocks", "opens",
                        "revoked", "password", "token",
                        "secret", "key", "pin", "otp",
                        "passcode", "passphrase",
                        "credential", "credentials",
                        "mnemonic", "bearer", "expires",
                        "expired", "reset", "changed",
                        "updated", "accepted",
                        "rejected", "correct",
                        "incorrect", "wrong", "clan",
                        "clans", "player", "players",
                        "guild", "alliance", "team",
                        "season", "ranked"}
                    if _w2 in _hard:
                        break
                    if _w2 in _stop2 and not _strong:
                        break
                    spans.append(
                        (_end + _m2.start(1),
                         _end + _m2.start(1)
                         + len(_raw2)))
                    _end = (_end + _m2.start(1)
                            + len(_raw2))
            _pos = max(m.end(), m.start() + 1)

    # Residuals 6 post-pass.  (a) Bare name/combo word
    # exempted the first value word only; trailing
    # credential-shaped words after it ("password Hunter
    # fox", "Secret Society hunter", "key chain
    # abc123") redact, while Title-name continuations
    # and common-noun tails ("Hunter Fox", "secret
    # santa gift", "key lime pie") render.  A strong
    # (digit/mixed) trailing shape after a name-shape
    # first word redacts that word too; stoplist combo
    # words (society/bello/menu...) keep rendering.
    # (b) Hard-stop trailing: after a redacted
    # credential + hard stop ("hunter clan ..."), strong
    # trailing shapes, Title pairs and lowercase pairs
    # redact; single Title/lowercase sentence words
    # render (named tradeoff).
    _COMMON6 = {
        "and", "the", "for", "clan", "clans", "player",
        "players", "shop", "shops", "game", "games",
        "board", "room", "house", "club", "team",
        "guild", "alliance", "war", "wars", "season",
        "ranked", "item", "items", "today", "tomorrow",
        "yesterday", "now", "please", "thanks", "thank",
        "here", "there", "this", "that", "with", "from",
        "your", "yours", "mine", "ours", "their",
        "theirs", "is", "was", "are", "were", "has",
        "have", "had", "will", "would", "can", "could",
        "should", "not", "but", "all", "any", "one",
        "two", "new", "old", "expires", "expired",
        "expiry", "reset", "change", "changed",
        "update", "updated", "login", "account",
        "entry", "field", "screen", "manager", "policy",
        "phrase", "recovery", "strength", "required",
        "invalid", "correct", "incorrect", "accepted",
        "rejected", "created", "check", "holder",
        "holders", "based", "economy", "market",
        "price", "prices", "system", "systems", "value",
        "values", "number", "numbers", "length",
        "format", "visible", "hidden", "shown",
        "prompt", "dialog", "window", "button",
        "buttons", "input", "inputs", "service",
        "services", "agent", "agents", "mission",
        "garden", "recipe", "sauce", "weapon",
        "weapons", "history", "meeting", "meetings",
        "feature", "features", "points", "point",
        "launch", "bridge", "wallet", "contract",
        "standard", "distribution", "bucket", "gating",
        "vesting", "unlock", "listing", "airdrop",
        "staking", "rewards", "level", "vault",
        "handshake", "identity", "ballot", "ingredient",
        "admirer", "keeper", "protected", "sharing",
        "cushion", "stripe", "mascot", "society",
        "bello", "santa", "menu", "guide", "list",
        "page", "site", "app", "tool", "tools",
        "center", "centre", "hub", "zone", "area",
        "world", "city", "town", "village", "island",
        "castle", "tower", "gate", "door", "hall",
        "den", "base", "camp", "fort", "arena",
        "stadium", "event", "party", "show", "quest",
        "map", "store", "support", "help", "news",
        "overview", "summary", "forum", "community",
        "network", "platform", "project", "collection",
        "set", "pack", "case", "album", "display",
        "burn", "burning", "supply", "governance",
        "utility", "sale", "presale", "swap",
        "exchange", "trading", "mint", "minting",
        "treasury", "reserve", "liquidity", "pool",
        "pools", "farm", "farming", "yield", "vote",
        "voting", "proposal", "ecosystem", "protocol",
        "roadmap", "audit", "security", "safety",
        "tutorial", "hint", "lock", "pad", "badge",
        "chain", "chains", "card", "cards", "fob",
        "master", "skeleton", "spare", "blank", "copy",
        "maker", "smith", "again", "back", "soon",
        "later", "then", "when", "where", "what",
        "who", "why", "how", "into", "onto", "over",
        "under", "about", "after", "before", "during",
        "while", "until", "since", "because", "though",
        "although", "however", "therefore", "thus",
        "hence", "also", "just", "only", "even",
        "still", "already", "always", "never", "often",
        "sometimes", "maybe", "perhaps", "really",
        "actually", "currently", "very", "quite",
        "rather", "pretty", "much", "many", "few",
        "more", "most", "less", "least", "other",
        "another", "same", "different", "first",
        "second", "third", "last", "next", "previous",
        "following", "above", "below", "between",
        "among", "through", "across", "behind",
        "beyond", "within", "without", "against",
        "toward", "towards", "upon", "per", "via",
        "etc", "entered", "works", "failed", "succeeds",
        "unlocks", "opens", "revoked", "must", "wrong",
        "gift", "gifts", "pie", "suit", "email",
        "book", "books", "cake", "dinner", "lunch",
        "breakfast", "hunt", "race", "match",
        "tournament", "festival", "ceremony", "parade",
        "picnic", "wedding", "birthday", "holiday",
        "vacation", "trip", "tour", "walk", "ride",
        "drive", "flight", "train", "boat", "ship",
        "park", "beach", "river", "mountain", "forest",
        "desert", "valley", "harbor", "harbour", "fair",
        "school", "office", "hospital", "museum",
        "theater", "theatre", "cinema", "concert",
        "lecture", "class", "course", "lesson", "exam",
        "test", "quiz", "puzzle", "riddle", "treasure",
        "prize", "award", "medal", "trophy", "champion",
        "winner", "final", "finals", "round", "stage",
        "chapter", "episode", "series", "movie", "film",
        "song", "photo", "picture", "video", "stream",
        "channel", "podcast", "blog", "article", "post",
        "thread", "comment", "review", "rating",
        "score", "result", "results", "standing",
        "standings", "table", "chart", "graph",
        "report", "announcement", "notice", "reminder",
        "invite", "invitation", "ticket", "tickets",
        "pass", "passes", "badges", "uniform",
        "costume", "outfit", "dress", "shirt",
        "jacket", "hat", "shoes", "bag", "box",
        "basket", "bottle", "cup", "plate", "bowl",
        "spoon", "fork", "knife", "chair", "desk",
        "lamp", "clock", "watch", "phone", "computer",
        "laptop", "tablet", "camera", "guitar", "piano",
        "violin", "drum", "trumpet", "lime", "won",
        "lost", "played", "playing", "joined", "left",
        "came", "went", "said", "says", "got", "gets",
        "made", "makes", "took", "takes", "gave",
        "gives", "saw", "sees", "knew", "knows",
        "thought", "thinks", "wanted", "wants",
        "needed", "needs", "liked", "likes", "loved",
        "loves", "hated", "hates", "started", "starts",
        "finished", "finishes", "opened", "closed",
        "closes", "moved", "moves", "lived", "lives",
        "died", "dies", "born", "grew", "grows",
        "fell", "falls", "stood", "stands", "sat",
        "sits", "ran", "runs", "walked", "walks",
        "talked", "talks", "called", "calls", "asked",
        "asks", "told", "tells", "found", "finds",
        "kept", "keeps", "held", "holds", "brought",
        "brings", "happened", "happens", "turned",
        "turns", "seemed", "seems", "helped", "helps",
        "showed", "shows", "heard", "hears", "allowed",
        "allows", "added", "adds", "spent", "spends",
        "learned", "learns", "changed", "changes",
        "led", "leads", "understood", "understands",
        "watched", "watches", "followed", "follows",
        "stopped", "stops", "created", "creates",
        "spoke", "speaks", "read", "reads", "allowed",
        "members", "member", "people", "person",
        "man", "woman", "men", "women", "child",
        "children", "friend", "friends", "family",
        "families", "group", "groups", "day", "days",
        "night", "nights", "morning", "evening",
        "week", "weeks", "month", "months", "year",
        "years", "time", "times", "way", "ways",
        "thing", "things", "place", "places", "home",
        "homes", "life", "lives", "hand", "hands",
        "part", "parts", "eye", "eyes", "head",
        "heads", "face", "faces", "door", "doors",
        "water", "food", "money", "story", "stories",
        "fact", "facts", "idea", "ideas", "kind",
        "kinds", "sort", "sorts", "lot", "lots",
        "bit", "bits", "side", "sides", "end", "ends",
        "front", "back", "top", "bottom", "left",
        "right", "high", "low", "big", "small",
        "large", "great", "good", "bad", "best",
        "worst", "better", "worse", "happy", "sad",
        "hot", "cold", "warm", "cool", "fast", "slow",
        "easy", "hard", "simple", "strong", "weak",
        "young", "ready", "able", "sure", "true",
        "false", "real", "full", "empty", "free",
        "busy", "quiet", "loud", "dark", "light",
        "bright", "heavy", "soft", "rough", "smooth",
        "sharp", "sweet", "sour", "bitter", "fresh",
        "clean", "dirty", "safe", "dangerous", "rich",
        "poor", "cheap", "expensive", "beautiful",
        "pretty", "ugly", "funny", "serious", "strange",
        "normal", "special", "common", "rare",
        "important", "useful", "useless", "possible",
        "impossible", "necessary", "available",
        "popular", "famous", "known", "unknown",
        "certain", "likely", "unlikely", "clear",
        "obvious", "hidden", "visible", "public",
        "private", "personal", "social", "political",
        "economic", "legal", "medical", "physical",
        "mental", "natural", "human", "animal",
        "plant", "tree", "trees", "flower", "flowers",
        "grass", "leaf", "leaves", "stone", "stones",
        "rock", "rocks", "sand", "soil", "air",
        "fire", "earth", "wind", "rain", "snow",
        "ice", "sun", "moon", "star", "stars", "sky",
        "sea", "ocean", "lake", "river", "rivers",
        "hill", "hills", "mountain", "mountains",
        "island", "islands", "beach", "beaches",
        "forest", "forests", "desert", "deserts", "tonight", "practice",
        "training", "session", "celebrated",
        "victory", "defeated", "rivals", "charity",
        "gala", "banquet", "announced", "attended",
        "arrived", "smiled", "tastes", "great",
        "wrapping", "cookbook", "christmas", "tart",
        "cheesecake", "ideas", "exchange", "night",
        "cards", "question", "questions", "dinner",
        "lunch", "breakfast", "menus", "societies",
        "burnings", "recipes", "gifts", "members",
        "announces", "announce", "celebrates",
        "celebrate", "defeats", "defeat", "wins",
        "loses", "plays", "joins", "leaves",
        "arrives", "attends", "smiles", "laughs",
        "laughed", "cried", "cries", "slept",
        "sleeps", "woke", "wakes", "ate", "eats",
        "drank", "drinks", "sang", "sings",
        "danced", "dances", "fought", "fights",
        "built", "builds", "bought", "buys",
        "sold", "sells", "paid", "pays", "sent",
        "sends", "received", "receives", "met",
        "meets", "visited", "visits", "travelled",
        "traveled", "travels", "returned",
        "returns", "finished", "started",
        "opened", "closed", "moved", "lived",
        "died", "grew", "fell", "stood", "sat",
        "ran", "walked", "talked", "called",
        "asked", "told", "found", "kept", "held",
        "brought", "happened", "turned", "seemed",
        "helped", "showed", "heard", "allowed",
        "added", "spent", "learned", "changed",
        "led", "watched", "followed", "stopped",
        "created", "spoke", "read", "storm",
        "forecast", "toolbox", "workbench",
        "recital", "habitat", "sanctuary",
        "depot",
        # Residuals 19 legit predicates.
        "open", "fine", "okay", "ok", "away",
        "live", "dead", "early", "late",
        } | _LEGIT_BROAD7
    _EXEMPT6 = _COMMON6 | {
        "society", "bello", "santa", "mascot", "order"}
    _HARD6 = {
        "and", "the", "for", "today", "tomorrow",
        "yesterday", "now", "please", "thanks", "here",
        "there", "this", "that", "with", "from",
        "your", "is", "was", "are", "were", "has",
        "have", "will", "would", "can", "could",
        "should", "must", "not", "but", "entered",
        "works", "failed", "succeeds", "unlocks",
        "opens", "revoked", "expires", "expired",
        "reset", "changed", "updated", "accepted",
        "rejected", "correct", "incorrect", "wrong",
        "clan", "clans", "player", "players", "guild",
        "alliance", "team", "season", "ranked"}
    def _tok6(pos):
        _m = re.match(
            r"(?:[ \t\r\n]*[,;:|.!?\u2026]+[ \t\r\n]*"
            r"|[ \t]*[/\-_\.\u2014\u2013][ \t]*|[ \t\r\n]+"
            r"|(?:[ \t]*[\(\)\[\]\{\}<>'\"`]+)+[ \t]*"
            r"|[ \t]*[\(\'\"\[\{<][ \t]*"
            r"|[ \t]*[\)\]\}>\'\"][ \t\r\n]*)"
            r"([^\s\(\'\"\[\{<,;:|.!?]{1,200}"
            r"(?:'[A-Za-z]+)?)",
            folded[pos:])
        if not _m:
            return None
        _raw = _m.group(1).rstrip(".,;:!?)]}>'\"")
        if not _raw:
            return None
        return (pos + _m.start(1),
                pos + _m.start(1) + len(_raw), _raw,
                folded[pos:pos + _m.start(1)])
    def _name6(w):
        if any(c in w for c in "_/—–."):
            return False
        if "-" in w and not re.fullmatch(
                r"[A-Z][a-z]+(?:-[A-Z][a-z]+)+", w):
            return False
        _c = w.replace("-", "").replace(
            "_", "").replace("'", "")
        return bool(
            (_c[:1].isupper()
             and _c[1:] == _c[1:].lower()
             and len(_c) >= 3)
            or re.fullmatch(r"(?:Mc|Mac)[A-Z][a-z]+", _c)
            or re.fullmatch(
                r"[A-Z][a-z]+(?:-[A-Z][a-z]+)+", w)
            or re.fullmatch(r"[A-Z]'[A-Z][a-z]{2,}", w)
            or re.fullmatch(
                r"(?:[A-Z][a-z]{2,}){2,}|"
                r"(?:[A-Z][a-z])(?:[A-Z][a-z]{2,})|"
                r"(?:[A-Z][a-z]){2}(?:[A-Z][a-z]{2,})"
                r"(?:[A-Z][a-z]+)?", _c))
    def _strong6(w):
        _c = w.strip("'-")
        if _c.isdigit() and len(_c) == 4 and 1900 <= int(_c) <= 2099:
            return False
        if any(c.isdigit() for c in _c):
            return True
        if "_" in _c or "." in _c:
            return any(c.isalnum() for c in _c)
        if _c.isupper() and len(_c) >= 3:
            return True
        if (any(c.isupper() for c in _c)
                and any(c.islower() for c in _c)
                and not _name6(_c)):
            return True
        return False
    def _common6(w):
        return (w in _COMMON6
                or (w.endswith("ies")
                    and w[:-3] + "y" in _COMMON6)
                or (w.endswith("s")
                    and w[:-1] in _COMMON6)
                or (w.endswith("es")
                    and w[:-2] in _COMMON6)
                or (w.endswith("ves")
                    and w[:-3] + "f" in _COMMON6)
                or (w.endswith("ae")
                    and w[:-2] + "a" in _COMMON6))
    def _covered6(a, b):
        return any(a < _b and _a < b
                   for _a, _b in spans)
    # (a) trailing after exempt first word
    _RESCUE8 = {
        "hours": {"opening"}, "card": {"recipe"},
        "tonight": {"party", "market", "garden"},
        "book": {"recipe", "coffee"},
        "shop": {"coffee", "tea", "book", "gift"},
        "garden": {"spring", "winter", "botanical",
                   "rose"},
        "party": {"garden", "birthday", "christmas",
                  "dinner"},
        "club": {"fan", "book", "coffee", "jazz"},
        "class": {"pottery", "calligraphy", "art",
                  "dance", "ballet", "cooking",
                  "origami", "knitting", "crochet",
                  "violin", "cello", "flute"},
        "workshop": {"origami", "pottery",
                     "woodworking", "painting",
                     "calligraphy", "knitting",
                     "crochet", "quilting"},
        "recipe": {"banana", "bread", "coffee",
                   "cake"},
        "lesson": {"violin", "piano", "guitar",
                   "pottery", "ballet", "cello",
                   "flute", "clarinet", "saxophone"},
        "keeper": {"lighthouse"},
        "studio": {"pottery", "art", "dance", "yoga"},
        "near": {"shop", "market", "park"},
        "me": {"near"},
        "teacher": {"pottery", "violin", "art"},
        "instructor": {"yoga", "pottery", "art"},
        "gallery": {"art", "pottery", "calligraphy",
                   "photography", "sculpture",
                   "painting"},
        "museum": {"art", "pottery", "calligraphy",
                   "photography", "sculpture"},
        "festival": {"music", "food", "film", "jazz",
                     "ballet", "opera", "football",
                     "tennis"},
        "bakery": {"sourdough", "baguette", "brioche",
                   "cake", "bread"},
        "cafe": {"coffee", "tea", "cake"},
        "kitchen": {"coffee", "tea", "bread"},
        "clinic": {"dentist", "doctor", "nurse"},
        "market": {"winter", "coffee", "bread",
                   "river", "forest", "camp"}}
    def _broad8(w):
        return (w in _LEGIT_BROAD7
                or (w.endswith("ies")
                    and (w[:-3] + "y" in _LEGIT_BROAD7
                         or w[:-3] + "ie"
                         in _LEGIT_BROAD7
                         or w[:-3] + "y" in _RESCUE8))
                or (w.endswith("es")
                    and w[:-2] in _LEGIT_BROAD7)
                or (w.endswith("ves")
                    and w[:-3] + "f"
                    in _LEGIT_BROAD7)
                or (w.endswith("ae")
                    and w[:-2] + "a"
                    in _LEGIT_BROAD7)
                or (w.endswith("s")
                    and w[:-1] in _LEGIT_BROAD7))
    _CAT9 = {
        "craft": ({"craft", "pottery", "origami", "calligraphy",
                   "knitting", "crochet", "quilting",
                   "painting", "drawing", "sculpture",
                   "photography", "embroidery",
                   "weaving", "woodworking", "ceramic",
                   "mosaic", "tapestry", "art"},
                  {"gallery", "class", "workshop",
                   "studio", "lesson", "festival",
                   "museum", "teacher", "instructor",
                   "market", "fair", "show", "loom"}),
        "music": ({"ballet", "opera", "jazz", "violin",
                   "cello", "flute", "piano", "guitar",
                   "dance", "dancing", "singing",
                   "music", "clarinet", "saxophone",
                   "banjo", "ukulele", "harmonica",
                   "accordion", "drum", "trumpet",
                   "oboe", "bassoon", "harp",
                   "trombone", "tuba", "horn",
                   "viola", "organ",
                   "harpsichord", "mandolin",
                   "fiddle"},
                  {"festival", "lesson", "class",
                   "concert", "studio", "teacher",
                   "instructor", "school", "recital"}),
        "food": ({"food", "sourdough", "baguette", "brioche",
                  "banana", "bread", "coffee", "cake",
                  "tea", "chocolate", "vanilla",
                  "cinnamon", "ginger", "honey",
                  "lemon", "orange", "apple", "peach",
                  "cherry", "strawberry", "raspberry",
                  "blueberry", "mango", "pineapple",
                  "coconut", "caramel", "sugar",
                  "spice", "jam", "jelly", "cheese",
                  "butter", "cream", "pastry",
                  "cookie", "brownie", "muffin",
                  "pancake", "waffle", "croissant",
                  "bagel", "pretzel", "popcorn", "bean",
                  "roast", "leaves", "kettle",
                  "dough", "seaweed", "greens",
                  "cucumber", "broth", "vegetable",
                  "leaf", "green",
                  "basil", "pasta", "pizza",
                  "sushi", "salad", "soup"},
                 {"bakery", "cafe", "kitchen",
                  "oven",
                  "recipe", "book", "shop", "cake",
                  "market", "festival"}),
        "sport": ({"sport", "football", "basketball", "tennis",
                   "golf", "hockey", "rugby", "cricket",
                   "volleyball", "badminton", "boxing",
                   "wrestling", "diving", "rowing",
                   "sailing", "marathon", "triathlon",
                   "gymnastics", "archery", "fencing",
                   "judo", "karate", "swimming",
                   "surfing", "skiing", "skating",
                   "cycling", "running", "climbing",
                   "soccer", "baseball",
                   "softball", "lacrosse",
                   "handball", "racket", "ball",
                   "goal", "hoop", "boots",
                   "boot"},
                  {"tournament", "festival", "stadium",
                   "arena", "court", "pitch", "course",
                   "league", "championship", "club",
                   "class", "lesson", "school"}),

        "nature": ({"nature", "river", "mountain", "forest",
                    "lake", "ocean", "meadow",
                    "valley", "canyon", "cliff",
                    "waterfall", "rainbow",
                    "sunrise", "sunset", "breeze",
                    "leaves", "snowflake",
                    "campfire", "harvest",
                    "orchard", "vineyard",
                    "willow", "maple", "cedar",
                    "birch", "lavender", "tulip",
                    "daisy", "orchid", "jasmine",
                    "sunflower", "moonlight",
                    "starlight", "thunderstorm",
                    "lightning", "glacier",
                    "volcano", "lagoon", "reef"},
                   {"trail", "park", "garden",
                    "beach", "festival", "camp",
                    "hike", "museum", "market",
                    "fair", "show", "party",
                    "forest", "lake", "river",
                    "mountain"}),
        "profession": ({"profession", "dentist", "doctor",
                        "nurse", "surgeon",
                        "pharmacist", "therapist",
                        "counselor", "engineer",
                        "architect", "plumber",
                        "electrician", "carpenter",
                        "mechanic", "farmer",
                        "baker", "chef", "artist",
                        "musician", "writer",
                        "teacher", "librarian",
                        "firefighter", "gardener",
                        "photographer", "designer",
                        "scientist", "professor"},
                       {"clinic", "hospital",
                        "school", "office",
                        "studio", "workshop",
                        "market", "fair", "show",
                        "festival", "conference"}),
        "home": ({"home", "kitchen", "bedroom",
                  "bathroom", "garden",
                  "terrace", "balcony",
                  "courtyard", "cottage",
                  "cabin", "lodge", "barn",
                  "fireplace", "porch",
                  "attic", "basement",
                  "hallway", "staircase",
                  "bookshelf", "armchair",
                  "sofa", "curtain", "carpet",
                  "lamp", "candle", "blanket",
                  "pillow", "teapot", "kettle"},
                 {"tour", "show", "market",
                  "fair", "party", "garden",
                  "house", "home", "cottage",
                  "festival"}),
        "animal": ({"animal", "elephant", "giraffe", "zebra",
                    "hippo", "rhino", "panda",
                    "koala", "kangaroo", "gorilla",
                    "lemur", "otter", "beaver",
                    "moose", "bison", "camel",
                    "penguin", "flamingo",
                    "peacock", "turtle", "frog",
                    "butterfly", "octopus",
                    "alpaca", "llama", "donkey",
                    "goat", "sheep", "chicken",
                    "duck", "goose", "capybara",
                    "quokka", "axolotl", "pangolin",
                    "narwhal", "robin", "sparrow",
                    "finch", "eagle", "owl",
                    "hawk", "whale", "dolphin",
                    "shark", "bee", "ant",
                    "beetle", "spider"},
                   {"zoo", "aquarium", "safari",
                    "farm", "sanctuary", "habitat",
                    "festival", "party", "show",
                    "museum", "garden", "forest",
                    "ocean", "beach"}),
        "transport": ({"transport", "train", "plane", "boat",
                       "ship", "ferry", "tram",
                       "subway", "helicopter",
                       "rocket", "bus", "bicycle",
                       "motorcycle", "scooter",
                       "canoe", "kayak", "sailboat"},
                      {"station", "airport",
                       "harbor", "depot", "tour",
                       "museum", "festival",
                       "show", "party"}),
        "subject": ({"subject", "algebra", "geometry",
                     "calculus", "trigonometry",
                     "arithmetic", "civics",
                     "biology", "chemistry",
                     "physics", "geography",
                     "history", "literature",
                     "grammar", "spelling",
                     "vocabulary", "reading",
                     "writing", "economics",
                     "psychology", "sociology",
                     "philosophy", "mathematics",
                     "science", "language"},
                    {"class", "school", "lesson",
                     "teacher", "textbook",
                     "festival", "show"}),
        # Residuals 12: cooking, weather, space,
        # clothing, tools.  Credential-shaped words
        # stay absent; tail places (storm/forecast/
        # toolbox/workbench) kept out of broad.
        "cooking": ({"garlic", "onion", "tomato",
                     "basil", "oregano", "thyme",
                     "rosemary", "parsley",
                     "cilantro", "spinach",
                     "lettuce", "cucumber",
                     "broccoli", "cauliflower",
                     "mushroom", "pepper", "chili",
                     "avocado", "potato", "carrot",
                     "roasting", "grilling",
                     "frying", "boiling",
                     "steaming", "simmering",
                     "baking", "cooking", "pan",
                     "grill", "rice", "bean",
                     "corn", "soup", "salad",
                     "sandwich", "pasta", "pizza",
                     "sushi", "greens", "broth",
                     "vegetable", "seaweed",
                     "bean", "roast", "leaves",
                     "kettle", "dough", "cheese"},
                    {"kitchen", "garden", "market",
                     "recipe", "class", "workshop",
                     "festival"}),
        "weather": ({"weather", "thunder", "lightning",
                     "rainfall", "snowfall",
                     "sunshine", "twilight",
                     "dawn", "dusk", "stormy",
                     "rainy", "snowy", "windy",
                     "frosty", "cloudy", "misty",
                     "foggy", "sunny", "rain", "snow",
                     "wind"},
                    {"storm", "forecast",
                     "festival", "party", "show",
                     "market", "fair"}),
        "space": ({"space", "astronomy", "comet", "asteroid", "meteor",
                   "planet", "orbit", "galaxy",
                   "nebula", "eclipse",
                   "solstice", "equinox",
                   "constellation", "zodiac",
                   "telescope", "moon", "star",
                   "sun", "earth"},
                  {"observatory", "planetarium",
                   "museum", "festival", "show",
                   "party"}),
        "clothing": ({"clothing", "jacket", "sweater", "scarf",
                      "gloves", "mittens", "boots",
                      "shoes", "hat", "dress",
                      "shirt", "costume", "outfit",
                      "wardrobe", "closet", "glove",
                      "mitten", "boot", "shoe",
                      "glasses", "sunglasses", "jeans",
                      "tshirt", "handbag",
                      "skirt", "trousers",
                      "socks", "sneakers",
                      "coat"},
                     {"shop", "store", "market",
                      "festival", "show", "party",
                      "wardrobe", "closet"}),
        "tools": ({"tool", "hammer", "wrench",
                   "screwdriver", "pliers",
                   "chisel", "mallet", "plier",
                   "drill", "saw", "nail",
                   "screw", "bolt", "level"},
                  {"toolbox", "workbench",
                   "workshop", "shop", "store",
                   "market"}),
        # Residuals 13: outdoors, garden, art,
        # baking, games, fishing, wellness,
        # cycling.  Credential animals absent;
        # tails board/road/race kept out of broad.
        "outdoors": ({"outdoor", "mountain", "forest", "boot", "boots", "camp", "hiking", "trail", "summit", "tent", "lantern",
                      "hammock", "campfire",
                      "backpack", "compass",
                      "camping", "hiking", "sleeping",
                      "marshmallow", "cooler",
                      "stove"},
                     {"forest", "camp", "lake", "trail",
                      "mountain", "park", "summit",
                      "festival", "party",
                      "campsite"}),
        "garden": ({"garden", "rose", "tulip", "daisy",
                    "orchid", "jasmine",
                    "sunflower", "lavender",
                    "hydrangea", "peony",
                    "iris", "violet", "pansy",
                    "marigold", "petunia",
                    "geranium", "begonia",
                    "azalea", "camellia",
                    "magnolia", "hibiscus",
                    "gardenia", "freesia",
                    "anemone"},
                   {"garden", "greenhouse",
                    "market", "fair", "show",
                    "festival"}),
        "art": ({"art", "canvas", "easel", "palette", "color", "colour",
                 "sketchbook", "charcoal",
                 "watercolor", "acrylic",
                 "brush", "painting",
                 "drawing", "sculpture",
                 "photography"},
                {"studio", "gallery", "class",
                 "workshop", "market",
                 "fair", "show"}),
        "baking": ({"baking", "loaf", "cake", "oven", "sourdough", "flour", "sugar", "butter",
                    "yeast", "dough", "batter",
                    "frosting", "rolling", "vanilla",
                    "cinnamon", "honey",
                    "chocolate", "baking", "bread",
                    "pizza", "cheese"},
                   {"kitchen", "bakery", "loaf", "cake",
                    "recipe", "class",
                    "market", "festival",
                    "oven"}),
        "games": ({"game", "chess", "pawn", "knight",
                   "bishop", "rook",
                   "checkers", "domino"},
                  {"board", "club",
                   "tournament", "class",
                   "festival", "party"}),
        "fishing": ({"rod", "reel", "bait",
                     "paddle", "kayak",
                     "canoe", "sailboat",
                     "fishing", "trout", "bass",
                     "catfish", "perch",
                     "pike", "tackle", "hook",
                     "lure", "casting", "salmon", "river", "lake"},
                    {"lake", "river", "forest", "beach",
                     "harbor", "marina",
                     "festival", "party"}),
        "wellness": ({"wellness", "yoga", "mat", "stretch",
                      "pose", "breath", "breathing", "pilates",
                      "meditation"},
                     {"studio", "class", "meditation",
                      "retreat", "festival",
                      "party"}),
        "cycling": ({"bicycle", "bike", "helmet",
                     "pedal", "wheel",
                     "saddle", "cycling"},
                    {"road", "trail", "race",
                     "shop", "festival",
                     "party"}),
        # Residuals 14: swimming, running,
        # photography, theater, geography,
        # reading, celebration.  Tails pool/
        # track/theater kept out of broad.
        "swimming": ({"swim", "goggles", "lane",
                      "stroke", "freestyle", "lap",
                      "pool",
                      "backstroke", "swimming"},
                     {"pool", "beach", "class",
                      "goggles",
                      "lesson", "festival",
                      "party"}),
        "running": ({"sprint", "relay", "hurdle",
                     "jogging", "marathon",
                     "training",
                     "running"},
                    {"track", "race", "trail",
                     "park", "festival",
                     "party"}),
        "photography": ({"camera", "lens",
                         "tripod", "aperture",
                         "shutter", "portrait",
                         "landscape",
                         "photography"},
                        {"studio", "gallery",
                         "class", "workshop",
                         "festival", "show",
                         "tripod"}),
        "theater": ({"theater", "actor", "actress", "stage",
                     "curtain", "rehearsal",
                     "monologue"},
                    {"theater", "theatre", "curtain",
                     "stage", "festival", "class",
                     "show"}),
        "geography": ({"geography", "map", "compass", "globe",
                       "atlas", "continent",
                       "latitude", "longitude",
                       "hemisphere"},
                      {"class", "school",
                       "library", "museum",
                       "festival", "atlas"}),
        "reading": ({"reading", "novel", "chapter", "author", "page",
                     "bookmark", "story", "poem",
                     "book",
                     "bookshelf"},
                    {"library", "bookstore",
                     "club", "class",
                     "festival"}),
        "celebration": ({"celebration", "birthday", "candle",
                         "balloon", "confetti",
                         "streamer", "ribbon"},
                        {"party", "festival",
                         "market", "fair",
                         "show"}),
        "pets": ({"pet", "dog", "cat", "rabbit",
                  "hamster", "puppy", "kitten"},
                 {"home", "house", "garden",
                  "park", "festival", "party",
                  "show"}),
        "seasonal": ({"seasonal", "autumn", "harvest",
                      "pumpkin", "winter",
                      "summer", "spring"},
                     {"festival", "party",
                      "market", "fair", "show",
                      "garden"}),
        "gardening": ({"gardening", "seed", "soil", "flower",
                       "compost", "watering",
                       "shovel", "rake", "hoe",
                       "pruning", "planting",
                       "weeding", "herb",
                       "vegetable", "fertilizer",
                       "mulch", "trowel",
                       "spade"},
                      {"garden", "greenhouse",
                       "market", "fair",
                       "show", "festival"}),
        # Residuals 15: dance, textile, birding,
        # wintersport, boardgames, classroom.
        "dance": ({"dance", "ballet", "salsa",
                   "tango", "waltz", "rhythm"},
                  {"studio", "class", "festival",
                   "show", "party"}),
        "textile": ({"textile", "wool", "needles", "scarf", "quilting",
                     "embroidery", "tapestry",
                     "weaving", "knitting",
                     "crochet", "yarn",
                     "sweater", "pattern"},
                    {"loom", "workshop", "market",
                     "fair", "show", "studio",
                     "scarf", "pattern"}),
        "birding": ({"birding", "birdwatching",
                     "robin", "sparrow", "finch",
                     "eagle", "owl", "hawk"},
                    {"forest", "garden", "park",
                     "sanctuary", "festival"}),
        "wintersport": ({"wintersport", "skiing",
                         "skating", "snowboarding",
                         "slope", "snow",
                         "sledding"},
                        {"snow", "mountain",
                         "festival", "party"}),
        "boardgames": ({"boardgame", "chess",
                        "domino", "checkers",
                        "pawn", "knight"},
                       {"board", "club",
                        "tournament", "party",
                        "festival"}),
        "classroom": ({"classroom", "algebra",
                       "geometry", "calculus",
                       "biology", "chemistry"},
                      {"textbook", "school",
                       "class", "library"}),
        # Residuals 17: pottery, surfing.  Credential
        # words stay absent; strong twins refuse via
        # the coherent/NEW11 guards.
        "pottery": ({"pottery", "clay", "glaze",
                     "kiln", "ceramic",
                     "porcelain", "wheel"},
                    {"studio", "workshop", "class",
                     "gallery", "market", "fair",
                     "show", "museum", "lesson",
                     "teacher"}),
        "surfing": ({"surfing", "wave", "tide",
                     "surfboard", "paddleboard",
                     "board",
                     "ocean"},
                    {"beach", "festival", "party",
                     "class", "lesson"}),
    }
    def _sing9(w):
        for _c in (w[:-3] + "y" if w.endswith("ies")
                   and len(w) > 4 else None,
                   w[:-3] + "ie" if w.endswith("ies")
                   and len(w) > 4 else None,
                   w[:-1] if w.endswith("s")
                   and len(w) > 3 else None,
                   w[:-2] if w.endswith("es")
                   and len(w) > 4 else None,
                   w[:-3] + "f" if w.endswith("ves")
                   and len(w) > 4 else None,
                   w[:-2] + "a" if w.endswith("ae")
                   and len(w) > 4 else None):
            if _c and (_c in _LEGIT_BROAD7
                       or _c in _RESCUE8
                       or _c in ("party", "story",
                                 "valley", "class",
                                 "habitat", "sanctuary",
                                 "depot", "recital",
                                 "farm", "zoo", "storm",
                                 "forecast", "toolbox",
                                 "workbench", "board",
                                 "road", "race", "pool",
                                 "track", "theater",
                                 "theatre", "camp")):
                return _c
        return w
    for _km in re.finditer(
            r"(?:[\[({<\"'`*【«]+[ \t]*)?"
            + _SECRET_KW
            + r"(?:[ \t]*[\]\)}>\"'`*】»]+)?"
            + r"(?:\s+|[,;]\s*|(?=[A-Z]))",
            folded, re.I):
        _t0 = _tok6(_km.end() - 1)
        if _t0 is None or _covered6(_t0[0], _t0[1]):
            continue
        _w0 = _t0[2].strip("'-")
        if _w0.lower() in ("is", "was", "equals",
                           "equal", "the", "a", "an",
                           "my", "your", "for", "code",
                           "number", "value", "new", "are",
                           "were", "has", "have",
                           "had", "will", "would",
                           "can", "could", "should",
                           "must", "not",
                           "or", "but", "if", "when",
                           "than", "then", "so",
                           "as", "at", "by", "in",
                           "on", "of", "to", "from",
                           "with", "without"):
            continue
        _comma_hit13 = (
            _w0.lower() == "and"
            and sum(
                1 for _j13 in range(4)
                if _tok6(_t0[1]) is not None
                and _broad8(_tok6(_t0[1])[2]
                            .strip("'-").lower()))
            >= 1
            and _tok6(_t0[1]) is not None
            and _tok6(_tok6(_t0[1])[1]) is not None
            and _broad8(_tok6(_tok6(_t0[1])[1])[2]
                        .strip("'-").lower())
            and _tok6(_tok6(_tok6(_t0[1])[1])[1])
            is not None
            and _broad8(
                _tok6(_tok6(_tok6(_t0[1])[1])[1])[2]
                .strip("'-").lower()))
        _kw_comma9 = ("," in _km.group(0)
                      or ";" in _km.group(0))
        _kw11 = re.sub(
            r"[^a-z]", "",
            _km.group(0).lower().translate(
                str.maketrans("4301", "aeoi")))
        _strong11 = any(
            _x in _kw11 for _x in (
                "password", "passcode",
                "passphrase", "passwd", "otp",
                "pwd", "mnemonic", "credential",
                "bearer", "apikey", "accesstoken",
                "authtoken", "privatekey",
                "secretkey", "sessionid"))
        # Residuals 15: strong keyword + single
        # common/guarded first word redacts like
        # query refuses ("password birthday/camera/
        # dog"); legit combos (history/reset/
        # manager) and name fields render.
        if (_strong11 and not _name_ctx
                and _sing9(_w0.lower())
                in (_NEW11 - {"history"})
                and not _covered6(_t0[0], _t0[1])):
            spans.append((_t0[0], _t0[1]))
            _comma_hit13 = True
        # Residuals 13: comma/semicolon directly
        # after a strong keyword is a credential
        # list shape, not a sentence ("password,
        # garlic" redacts; "secret,garlic" and
        # combo words like reset render).
        if ((("," in _km.group(0)
              or ";" in _km.group(0))
             and (_strong11
                  or ";" in _km.group(0)
                  or not (_is_exempt0
                          if False else
                          (_w0.lower() in _EXEMPT6
                           or _common6(
                               _w0.lower())))))
                and not _name_ctx
                and (_broad8(_w0.lower())
                     or (_w0.isalpha()
                         and _w0 == _w0.lower()
                         and not _common6(
                             _w0.lower())))
                and not _covered6(_t0[0], _t0[1])
                and (_tok6(_t0[1]) is None
                     or _tok6(_t0[1])[2].strip(
                         "'-").lower() not in (
                             "attended", "won",
                             "arrived", "smiled",
                             "celebrated",
                             "announced"))):
            spans.append((_t0[0], _t0[1]))
            _comma_hit13 = True
        if ("." in _w0 and not _name_ctx
                and len(_w0.split(".")) >= 3
                and all(_broad8(_p17.lower())
                        for _p17 in _w0.split(".")
                        if _p17)
                and not _covered6(_t0[0], _t0[1])):
            spans.append((_t0[0], _t0[1]))
            _comma_hit13 = True
        _is_name = _name6(_w0) or bool(
            re.fullmatch(r"[A-Z][a-z]{1,2}", _w0))
        _is_exempt = _is_name or (
            _w0.lower() in _EXEMPT6
            or _common6(_w0.lower()))
        # Residuals 9 breaker: first-word initial /
        # particle / suffix must not skip the trailing
        # scan ("password F Hunter Wolf" redacts
        # Hunter Wolf; name fields keep widening).
        _pad9 = (
            re.fullmatch(r"[A-Za-z]", _w0)
            or _w0.lower() in (
                "van", "von", "de", "der", "den",
                "ten", "le", "la", "di", "da", "del",
                "jr", "sr", "ii", "iii", "iv", "md",
                "phd", "esq"))
        if _pad9 and not _name_ctx:
            _is_exempt = True
            _is_name = False
        _bracket8 = any(
            c in folded[_km.start():_t0[0]]
            for c in "[](){}<>\"'`*【】«»\n\t\r")
        # Residuals 8: hyphen chain of 3+ Title parts
        # is a passphrase chain, not a double name
        # ("Hunter-Fox-Wolf" redacts Wolf; "Hunter-Fox"
        # / "Mary-Jane" render; name fields render).
        if _is_name and "-" in _w0:
            _hp = _w0.split("-")
            if len(_hp) >= 3 and all(
                    _name6(_x) or re.fullmatch(
                        r"[A-Z][a-z]{1,2}", _x)
                    for _x in _hp):
                _off8 = sum(len(_x) + 1
                            for _x in _hp[:2])
                spans.append((_t0[0] + _off8, _t0[1]))
        if not _is_exempt and not _comma_hit13:
            _parts = re.split(r"[-_/\\.—–]",
                              _w0)
            if len(_parts) > 1 and (
                    _name6(_parts[0])
                    or _parts[0].lower()
                    in _EXEMPT6):
                _off = len(_parts[0]) + 1
                for _part in _parts[1:]:
                    if (_part and not _common6(
                            _part.lower())):
                        spans.append(
                            (_t0[0] + _off,
                             _t0[0] + _off
                             + len(_part)))
                    _off += len(_part) + 1
            if (len(_parts) >= 2
                    and all(_broad8(_p9.lower())
                            for _p9 in _parts
                            if _p9)
                    and not _name_ctx):
                spans.append((_t0[0], _t0[1]))
                _comma_hit13 = True
            else:
                continue
        _pos, _hit, _common_seen = (
            _t0[1], _comma_hit13, 0)
        def _humps7(w):
            _x = re.sub(r"^(?:Mc|Mac)(?=[A-Z])", "", w)
            return max(1, len(re.findall(
                r"[A-Z][a-z]+", _x)))
        _title_seen = (_humps7(_w0) - 1
                       if _is_name else 0)
        if _strict and not _name_ctx:
            _title_cap = 0
            if (_is_name and _w0.lower()
                    not in _EXEMPT6
                    and not _covered6(_t0[0], _t0[1])):
                spans.append((_t0[0], _t0[1]))
        elif _name_ctx:
            _title_cap = (3 if (
                _is_name and _w0.lower()
                not in _EXEMPT6) else 2)
        else:
            _title_cap = (2 if (
                _is_name and _w0.lower()
                not in _EXEMPT6) else 1)
        if _pad9 and not _name_ctx:
            _title_cap = 0
        if _bracket8:
            _title_cap = 0
            if (_is_name and _w0.lower()
                    not in _EXEMPT6
                    and not _covered6(_t0[0], _t0[1])):
                spans.append((_t0[0], _t0[1]))
        _noun_run = 0
        _broad_run = 1 if _broad8(_w0.lower()) else 0
        _broad_words9 = ([_sing9(_w0.lower())]
                         if _broad8(_w0.lower()) else [])
        _broad_spans9 = []
        _suffix9 = False
        _initial9 = False
        _particle_groups9 = 0
        _in_particle9 = False
        _prev_title9 = bool(
            _is_name and not _broad8(_w0.lower()))
        _val_run = 1
        _surname16 = False
        _coh_done17 = False
        _shortcoh18 = False
        _surname_trail17 = False
        _pending8 = False
        _broad_and8 = 0
        _pre_and11 = []
        _pre_and_spans9 = []
        _broad_total10 = _broad_run
        _prev8 = _w0.lower()
        _FUNC7 = {
            "and", "the", "for", "today", "tomorrow",
            "yesterday", "now", "please", "thanks",
            "here", "there", "this", "that", "with",
            "from", "your", "is", "was", "are", "were",
            "has", "have", "will", "would", "can",
            "could", "should", "must", "not", "but",
            "attended", "won", "practice", "tonight",
            "meeting", "notes", "gala", "club"}
        for _i in range(64):
            _t = _tok6(_pos)
            if _t is None:
                break
            _w = _t[2].strip("'-")
            _lw = _w.lower()
            if "redacted" in _lw:
                _pos = _t[1]
                continue
            if _covered6(_t[0], _t[1]):
                _hit = True
                _pos = _t[1]
                continue
            if (_hit and not _name_ctx
                    and _w.isalpha()
                    and _w == _w.lower()
                    and not _common6(_lw)
                    and not _broad8(_lw)):
                spans.append((_t[0], _t[1]))
                _pos = _t[1]
                continue
            # Residuals 17: one suffix after a coherent
            # phrase renders like query passes ("secret
            # garlic onion tomato kitchen msc"); a
            # second suffix / chosen word still redacts
            # via the normal scan (flag clears).
            if (_coh_done17 and not _hit
                    and not _strong11
                    and not _name_ctx
                    and _lw in ("jr", "sr", "ii", "iii",
                                "iv", "md", "phd",
                                "esq", "dds", "rn",
                                "msc", "cpa")
                    and (_t[3] if len(_t) > 3
                         else " ").strip() in ("", ",")):
                _coh_done17 = False
                _suffix9 = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            if (_coh_done17 and not _hit
                    and not _strong11
                    and _lw in ("today", "tonight",
                                "tomorrow", "yesterday",
                                "meeting", "practice",
                                "gala", "club")
                    and (_t[3] if len(_t) > 3
                         else " ").strip() == ""):
                _coh_done17 = False
                _prev8 = _lw
                _pos = _t[1]
                continue
            if _coh_done17 and _lw not in (
                    "jr", "sr", "ii", "iii", "iv", "md",
                    "phd", "esq", "dds", "rn", "msc",
                    "cpa"):
                _coh_done17 = False
            # Residuals 18: chosen word after a
            # 2-word coherent phrase redacts
            # ("secret bike road hunter"); func/
            # broad continuations render.
            if _shortcoh18:
                _shortcoh18 = False
                if (not _hit and not _name_ctx
                        and _w.isalpha()
                        and not _broad8(_lw)
                        and not _common6(_lw)
                        and _lw not in _FUNC7):
                    spans.append((_t[0], _t[1]))
                    _hit = True
                    _prev8 = _lw
                    _pos = _t[1]
                    continue
            # Residuals 17: function-word surname shape
            # tightens free to query ("secret society
            # is smith jr" redacts smith jr; legit
            # "is meeting today" renders, chosen word
            # + suffix is the credential shape).
            if (not _hit and not _name_ctx
                    and not _strong11
                    and _val_run == 1
                    and _w0.lower() in (
                        "society", "bello", "santa",
                        "mascot", "menu", "guide",
                        "club", "order")
                    and _lw in ("is", "the", "was",
                                "are", "were")
                    and (_t[3] if len(_t) > 3
                         else " ").strip() == ""):
                _nx17 = _tok6(_t[1])
                if (_nx17 and _nx17[2].strip(
                        "'-").lower() == "the"
                        and _lw in ("is", "was", "are",
                                    "were")):
                    _nx17 = _tok6(_nx17[1])
                _nx217 = (_tok6(_nx17[1])
                          if _nx17 else None)
                if (_nx17
                        and (_nx17[3] if len(_nx17) > 3
                             else " ").strip() == ""
                        and _nx17[2].strip("'-").isalpha()
                        and (_nx17[2].strip(
                                "'-").lower() in (
                                "smith", "baker",
                                "rose", "green",
                                "hill", "park",
                                "stone", "river",
                                "lake", "carpenter",
                                # Residuals 19
                                # common-word
                                # surnames.
                                "james", "price",
                                "page", "black",
                                "bishop",
                                "knight",
                                "eagle",
                                "barnes", "west",
                                "lane", "hunt",
                                "burns", "fields",
                                "abbey",
                                "temple",
                                "young", "hall")
                             or (not _broad8(
                                     _nx17[2].strip(
                                         "'-").lower())
                                 and not _common6(
                                     _nx17[2].strip(
                                         "'-").lower())))
                        and _nx17[2].strip(
                            "'-").lower() not in (
                            "meeting", "garden",
                            "party", "club", "today",
                            # Residuals 19 legit
                            # predicates render
                            # ("is open/fine/away/
                            # live/early/late").
                            "open", "closed",
                            "ready", "fine",
                            "okay", "ok", "away",
                            "live", "dead",
                            "early", "late",
                            "on", "off", "up",
                            "down", "full",
                            "empty", "busy",
                            "free", "happy",
                            "here", "there",
                            "home", "back",
                            "practice",
                            "tonight", "gala")):
                    _suf17 = bool(
                        _nx217
                        and (_nx217[3]
                             if len(_nx217) > 3
                             else " ").strip()
                        in ("", ",")
                        and _nx217[2].strip(
                            "'-").lower() in (
                            "jr", "sr", "ii", "iii",
                            "iv", "md", "phd", "esq",
                            "dds", "rn", "msc", "cpa"))
                    # Residuals 18: no-suffix twin
                    # ("secret society is smith")
                    # redacts smith like query
                    # refuses; a following chosen
                    # word keeps the sentence scan.
                    _bare17 = (
                        _nx217 is None
                        or _nx217[2].strip(
                            "'-").lower() in (
                            "today", "tonight",
                            "tomorrow", "yesterday",
                            "attended", "won",
                            "arrived", "celebrated",
                            "announced", "smiled",
                            "and", "the", "is",
                            "was", "are", "were",
                            "meeting", "practice",
                            "gala", "club"))
                    if _suf17 or _bare17:
                        spans.append(
                            (_nx17[0], _nx17[1]))
                        if _suf17:
                            spans.append(
                                (_nx217[0],
                                 _nx217[1]))
                        _hit = True
                        _prev8 = _lw
                        _pos = _t[1]
                        continue
            if (not _hit and not _name_ctx
                    and _w0.lower() in (
                        "society", "bello", "santa",
                        "mascot")
                    and _lw in (
                        "society", "bello", "santa",
                        "mascot")
                    and _lw != _w0.lower()
                    and _lw != _prev8
                    and _val_run <= 2
                    and (_t[3] if len(_t) > 3
                         else " ").strip() == ""):
                # Residuals 15: stacked coherent
                # prefixes ("secret society bello
                # tent lantern forest") render like
                # query; hunter after still redacts.
                _prev8 = _lw
                _pos = _t[1]
                continue
            # Residuals 16: query surname after combo+
            # suffix passes, so free renders it too
            # ("secret society hunter jr",
            # "secret society van wolf jr"); two chosen
            # names / hunter-fox / strong still redact.
            if (_surname16 and not _hit
                    and ((_t[3] if len(_t) > 3
                          else " ").strip() == ""
                         or ((_t[3] if len(_t) > 3
                              else " ").strip() == ","
                             and _lw in (
                                 "jr", "sr", "ii",
                                 "iii", "iv", "md",
                                 "phd", "esq", "dds",
                                 "rn", "msc",
                                 "cpa")))):
                if _lw in ("jr", "sr", "ii", "iii",
                           "iv", "md", "phd", "esq",
                           "dds", "rn", "msc", "cpa"):
                    _surname16 = False
                    _suffix9 = True
                    if _surname_trail17:
                        _hit = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            if (_hit and _surname_trail17
                    and not _name_ctx
                    and _w.isalpha()
                    and _lw not in (
                        "attended", "won", "arrived",
                        "celebrated", "announced",
                        "smiled", "and", "the", "is",
                        "was", "are", "were", "today",
                        "tonight", "meeting", "gala",
                        "club", "practice")):
                spans.append((_t[0], _t[1]))
                _pos = _t[1]
                continue
            if (not _hit and not _strong11
                    and not _name_ctx
                    and _val_run == 1
                    and _w0.lower() in (
                        "society", "bello", "santa",
                        "mascot", "menu", "guide",
                        "club", "order")
                    and _w.isalpha()
                    and len(_lw) >= 2
                    and not _broad8(_lw)
                    and (not _common6(_lw)
                         or len(_lw) == 2)
                    and (_t[3] if len(_t) > 3
                         else " ").strip() == ""):
                _scan16, _sp16 = [_lw], _t[1]
                for _j16 in range(3):
                    _st16 = _tok6(_sp16)
                    if _st16 is None or (
                            (_st16[3]
                             if len(_st16) > 3
                             else " ").strip() != ""
                            and not (
                                (_st16[3]
                                 if len(_st16) > 3
                                 else " ").strip()
                                == ","
                                and _st16[2].strip(
                                    "'-").lower() in (
                                    "jr", "sr", "ii",
                                    "iii", "iv", "md",
                                    "phd", "esq",
                                    "dds", "rn",
                                    "msc", "cpa"))):
                        break
                    _scan16.append(
                        _st16[2].strip("'-").lower())
                    _sp16 = _st16[1]
                _suf16 = ("jr", "sr", "ii", "iii",
                          "iv", "md", "phd", "esq",
                          "dds", "rn", "msc", "cpa")
                _part16 = ("van", "von", "de", "der",
                           "den", "ten", "le", "la",
                           "di", "da", "del")
                _ok16 = False
                _sufpos17 = next(
                    (_i17 for _i17, _x17
                     in enumerate(_scan16)
                     if _i17 >= 1 and _x17 in _suf16),
                    None)
                if _sufpos17 is not None:
                    _mid16 = _scan16[:_sufpos17]
                    _names16 = [
                        _x for _x in _mid16
                        if _x not in _part16]
                    _ok16 = (
                        _mid16[-1] == _names16[-1]
                        and all(
                            _x.isalpha()
                            and not _broad8(_x)
                            and (not _common6(_x)
                                 or len(_x) == 2
                                 or _i16 == len(
                                     _names16) - 1)
                            for _i16, _x in enumerate(
                                _names16))
                        and (len(_names16) == 1
                             or (len(_names16) == 2
                                 and len(_names16[0]) == 2
                                 and _names16[0] not in (
                                     "dr", "mr", "ms",
                                     "st", "fr", "br",
                                     "sr", "is", "an",
                                     "as", "at", "be",
                                     "by", "do", "go",
                                     "if", "in", "it",
                                     "me", "my", "no",
                                     "of", "on", "or",
                                     "so", "to", "up",
                                     "us", "we"))))
                if (_ok16 and _sufpos17 is not None
                        and _sufpos17 < len(_scan16) - 1
                        and _scan16[_sufpos17 + 1]
                        == _names16[-1]):
                    _ok16 = False
                if _ok16:
                    _surname16 = True
                    # Residuals 17: trailing token after
                    # surname+suffix ("hunter jr fox")
                    # redacts alone; hunter jr renders
                    # like the surname shape, a following
                    # verb still renders the sentence.
                    _surname_trail17 = (
                        _sufpos17 is not None
                        and _sufpos17 < len(_scan16) - 1)
                    _prev8 = _lw
                    _pos = _t[1]
                    continue
            # Residuals 16: immediate repeat of a broad
            # value word redacts from the repeat on
            # ("secret society society tent...",
            # "secret dance dance salsa studio",
            # "secret garlic garlic onion kitchen");
            # query already refuses repeats.
            if (not _hit and not _name_ctx
                    and _lw == _prev8
                    and (_broad8(_lw)
                         or _lw in (
                             "society", "bello",
                             "santa", "mascot"))
                    and _val_run <= 3
                    and (_t[3] if len(_t) > 3
                         else " ").strip() == ""):
                spans.append((_t[0], _t[1]))
                _hit = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and (_t[3] if len(_t) > 3
                         else " ") == "."
                    and _broad8(_lw)
                    and _broad8(_prev8)):
                spans.append((_t0[0], _t0[1]))
                spans.append((_t[0], _t[1]))
                _hit = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            if (_strong11 and not _name_ctx
                    and _sing9(_lw) in _NEW11):
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            # Residuals 8: list/chain cues inside the
            # cap (comma/semicolon/pipe/newline/tab/
            # column spaces) are a credential list, not
            # a name ("Hunter, Fox, Wolf" redacts Fox/
            # Wolf; a following verb/func word renders
            # the appositive: "Society, Hunter
            # attended").  Broad-sequence bound: 4th
            # broad-vocab token redacts.
            _sep8 = _t[3] if len(_t) > 3 else " "
            # Format lines are not credential lists:
            # a new line starting a keyword/emoji field,
            # or any new line after a hit, ends the scan.
            if "\n" in _sep8 and (
                    _hit or _lw in (
                        "secret", "token", "password",
                        "key", "pin", "otp", "passcode",
                        "passphrase", "credential",
                        "credentials", "mnemonic",
                        "bearer")
                    or not any(c.isalnum()
                               for c in _w)):
                break
            if not any(c.isalnum() for c in _w):
                _pending8 = True
                _pos = _t[1]
                continue
            if (_initial9 and not _hit
                    and _sep8.strip() == "."
                    and _name6(_w)):
                _initial9 = False
                _prev_title9 = True
                _in_particle9 = False
                _title_seen += _humps7(_w)
                if _suffix9 or _title_seen > _title_cap:
                    spans.append((_t[0], _t[1]))
                    _hit = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            _initial9 = False
            if (_in_particle9 and not _hit
                    and _sep8.strip() == ""
                    and _name6(_w)):
                _in_particle9 = False
                _prev_title9 = True
                _title_seen += _humps7(_w)
                if _suffix9 or _title_seen > _title_cap:
                    spans.append((_t[0], _t[1]))
                    _hit = True
                _prev8 = _lw
                _pos = _t[1]
                continue
            _list8 = _pending8 or _sep8 not in (" ", "")
            # Colon/period/paren/quote after a combo or
            # broad first word is format/sentence shape
            # ("Token Bello: Gold", "Secret Society
            # (Gold)"), not a credential list; after a
            # bare name it is a list ("Hunter: Fox").
            if (_list8 and not _pending8
                    and not (_is_name and _w0.lower()
                             not in _EXEMPT6)
                    and all(c in " \t\r\n:.()[]{}<>\"'`"
                            for c in _sep8)):
                _list8 = False
            _pending8 = False
            # Residuals 9: name particles, suffixes and
            # initials inside the Title cap render
            # ("Hunter van der Wolf", "Hunter Fox, Jr",
            # "Hunter F. Wolf"); one particle group and
            # one suffix max, only in a Title-name
            # sequence (broad padding redacts), an
            # initial counts toward the cap, a suffix
            # closes the name.  Whitespace/comma-suffix
            # only; list cues still redact.
            _PART9 = (
                "van", "von", "de", "der", "den",
                "ten", "le", "la", "di", "da", "del",
                "della", "bin", "ibn", "dos", "das",
                "du", "des", "ter", "vanden",
                "vander", "los", "las", "und", "zu")
            _name_seq9 = bool(
                _prev_title9 or _title_seen)
            if not _hit and (
                    _sep8.strip() == ""
                    or (_sep8.strip() == ","
                        and _lw in (
                            "jr", "sr", "ii", "iii",
                            "iv", "md", "phd", "esq",
                            "dds", "rn", "msc",
                            "cpa"))):
                if _lw in ("jr", "sr", "ii", "iii",
                           "iv", "md", "phd", "esq",
                           "dds", "rn", "msc",
                           "cpa") and (
                        _name_seq9 or (
                            _w0.lower() in _EXEMPT6
                            and not _broad8(
                                _w0.lower()))):
                    if _suffix9:
                        spans.append((_t[0], _t[1]))
                        _hit = True
                    _suffix9 = True
                    _prev_title9 = False
                    _prev8 = _lw
                    _pos = _t[1]
                    continue
                if (_lw in _PART9
                        and (_w == _lw or _w
                             == _lw.capitalize())
                        and _prev_title9
                        and not _suffix9):
                    if (_particle_groups9 >= 1
                            and not _in_particle9):
                        spans.append((_t[0], _t[1]))
                        _hit = True
                        _prev8 = _lw
                        _pos = _t[1]
                        continue
                    _nx9 = _tok6(_t[1])
                    _nw9 = (_nx9[2].strip("'-")
                            if _nx9 else "")
                    if (_nx9 is not None
                            and (_nx9[3]
                                 if len(_nx9) > 3
                                 else " ").strip()
                            == ""
                            and (_name6(_nw9)
                                 or _nw9.lower()
                                 in _PART9
                                 or re.fullmatch(
                                     r"[A-Z]{1,2}",
                                     _nw9))):
                        if not _in_particle9:
                            _particle_groups9 += 1
                        _in_particle9 = True
                        _prev8 = _lw
                        _pos = _t[1]
                        continue
                if (re.fullmatch(r"[A-Z]{1,2}", _w)
                        and (_prev_title9
                             or _in_particle9)
                        and not _suffix9
                        and not _broad8(_lw)):
                    _title_seen += 1
                    _initial9 = True
                    _in_particle9 = False
                    _prev_title9 = False
                    if _title_seen > _title_cap:
                        spans.append((_t[0], _t[1]))
                        _hit = True
                    _prev8 = _lw
                    _pos = _t[1]
                    continue
                if ((_lw in ("jr", "sr", "ii", "iii",
                             "iv", "md", "phd", "esq")
                     or _lw in _PART9
                     or re.fullmatch(r"[A-Z]{1,2}", _w)
                     or (_lw in ("santa", "mascot")
                         and _prev_title9))
                        and not _broad8(_lw)):
                    _nx9 = _tok6(_t[1])
                    if (_lw in ("santa", "mascot")
                            and not (_nx9 and _name6(
                                _nx9[2].strip("'-")))):
                        pass
                    else:
                        spans.append((_t[0], _t[1]))
                        _hit = True
                        _prev8 = _lw
                        _pos = _t[1]
                        continue
                if (re.fullmatch(r"[a-z]", _w)
                        and _name_seq9):
                    spans.append((_t[0], _t[1]))
                    _hit = True
                    _prev8 = _lw
                    _pos = _t[1]
                    continue
            if (_hit and (_broad8(_lw)
                    or _common6(_lw))
                    and _lw not in (
                        "attended", "won", "meeting",
                        "practice", "tonight", "today",
                        "tomorrow", "yesterday", "gala",
                        "club", "recipe", "card",
                        "hours", "book", "shop",
                        "garden", "party", "class",
                        "workshop", "near", "me",
                        "clan", "clans", "player",
                        "players", "guild", "alliance",
                        "team", "season", "ranked",
                        "announced", "celebrated",
                        "arrived", "smiled", "and",
                        "the", "for", "is", "was",
                        "are", "were", "has", "have",
                        "will", "would", "can",
                        "could", "should", "must",
                        "not", "but", "with", "from",
                        "your", "this", "that",
                        "here", "there", "please",
                        "thanks", "now")):
                spans.append((_t[0], _t[1]))
                _pos = _t[1]
                continue
            if not _hit:
                _val_run += 1
            if _broad8(_lw) and not _hit:
                _broad_run += 1
                _broad_total10 += 1
                _broad_words9.append(_sing9(_lw))
                _broad_spans9.append((_t[0], _t[1]))
            if (_kw_comma9 and not _hit
                    and not _name_ctx
                    and _broad_total10 >= 3):
                # Residuals 13: comma/semicolon
                # after keyword + 3 broad words is
                # a separator chain, coherent tail
                # or not ("secret,banana coffee
                # winter" redacts whole; 1-2 broad
                # after secret/token/key/pin render).
                spans.append((_t0[0], _t0[1]))
                spans.extend(_broad_spans9)
                _hit = True
                _pos = _t[1]
                continue
            # Residuals 13 breaker: and-chains do
            # not reset the broad bound (4th broad
            # without coherent tail redacts; strong
            # redacts the phrase head too), Oxford
            # comma before and is a list, double-and
            # is malformed, partial separator and
            # colon/paren chains redact whole.
            _nx18 = _tok6(_t[1])
            _nw18 = (_nx18[2].strip("'-").lower()
                     if _nx18 else "")
            _cohlook18 = (
                _pre_and11 and _broad8(_lw)
                and _nw18
                and any(
                    _sing9(_nw18) in _t9
                    and _sing9(_lw) in _w9
                    and len(set(
                        _pre_and11
                        + [_sing9(_lw)]))
                    == len(_pre_and11) + 1
                    and all(_x9 in _w9
                            for _x9 in _pre_and11)
                    for _w9, _t9 in _CAT9.values()))
            if (not _hit and not _name_ctx
                    and _pre_and11
                    and not _cohlook18
                    and _broad8(_lw)
                    and _broad_total10 >= 4
                    and not any(
                        _sing9(_lw) in _t9
                        for _w9, _t9
                        in _CAT9.values())
                    and _sing9(_lw) not in (
                        "market", "shop", "festival",
                        "fair", "show", "party",
                        "hours", "card", "opening")
                    and (_tok6(_t[1]) is None
                         or _tok6(_t[1])[2].strip(
                             "'-").lower() not in (
                                 "market", "shop",
                                 "festival", "fair",
                                 "show", "party",
                                 "hours", "card"))):
                if _strong11:
                    spans.append((_t0[0], _t0[1]))
                    spans.extend(_pre_and_spans9)
                    spans.extend(
                        _broad_spans9[:-1])
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and _lw == "and"
                    and ("," in _sep8
                         or ";" in _sep8)
                    and (_broad_total10 >= 2
                         or sum(
                             1 for _j13 in range(3)
                             if _tok6(_t[1]) is not None
                             and _broad8(
                                 _tok6(_t[1])[2]
                                 .strip("'-")
                                 .lower()))
                         >= 1
                         and _broad_total10 >= 1
                         and _tok6(_t[1]) is not None
                         and _tok6(
                             _tok6(_t[1])[1])
                         is not None
                         and _broad8(
                             _tok6(_tok6(_t[1])[1])[2]
                             .strip("'-").lower()))):
                spans.append((_t0[0], _t0[1]))
                spans.extend(_broad_spans9)
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and _lw == "and"
                    and _prev8 == "and"):
                spans.append((_t0[0], _t0[1]))
                spans.extend(_pre_and_spans9)
                spans.extend(_broad_spans9)
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and any(c in _w
                            for c in "-/.")
                    and len(re.split(
                        r"[-/.]", _w)) >= 2
                    and all(
                        _broad8(_p9.lower())
                        or _common6(_p9.lower())
                        for _p9 in re.split(
                            r"[-/.]", _w)
                        if _p9)
                    and _broad_total10 >= 1):
                spans.append((_t0[0], _t0[1]))
                spans.extend(_broad_spans9)
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and any(c in _sep8
                            for c in ":()[]{}<>\"'`")
                    and _broad_total10 >= 3
                    and _broad8(_lw)):
                spans.append((_t0[0], _t0[1]))
                spans.extend(_broad_spans9)
                _hit = True
                _pos = _t[1]
                continue
            _sing8 = _sing9(_lw)
            _prevcat9 = (
                _broad_words9[:-1][-5:]
                if _broad8(_lw)
                else _broad_words9[:5])
            if (_w0.lower() in (
                    "history", "society", "menu",
                    "guide", "club", "order",
                    "santa", "mascot", "bello",
                    "manager", "reset", "policy",
                    "launch", "board", "lime")
                    and _sing9(_w0.lower())
                    in _prevcat9):
                _prevcat9 = list(_prevcat9)
                _prevcat9.remove(
                    _sing9(_w0.lower()))
            _resc8 = (
                # Residuals 18: 2-word coherent
                # ("secret bike road" renders like
                # query passes; hunter/strong twins
                # still redact below).
                _val_run == 2
                and len(_prevcat9) == 1
                and any(
                    _sing8 in _tails9
                    and _prevcat9[0] in _words9
                    for _words9, _tails9
                    in _CAT9.values())) or (
                _sing8 in _RESCUE8
                and _prev8 in _RESCUE8[_sing8]
                and _broad_run
                - (1 if _broad8(_lw) else 0) <= (
                    3 if _sing8 in ("me", "hours")
                    else 2)) or (
                _val_run in (3, 4, 5, 6, 7)
                and _broad_total10 <= 7
                and any(
                    _sing8 in _tails9
                    and ((len(_prevcat9) in (3, 4, 5)
                          and len(set(_prevcat9))
                          == len(_prevcat9)
                          and all(_x9 in _words9
                                  for _x9 in
                                  _prevcat9))
                         or (len(_prevcat9) == 2
                             and len(set(_prevcat9))
                             == 2
                             and _w0.lower()
                             in _EXEMPT6
                             and all(_x9 in _words9
                                     for _x9 in
                                     _prevcat9)))
                    for _words9, _tails9
                    in _CAT9.values())) or (
                _pre_and11
                and _val_run in (2, 3)
                and any(
                    _sing8 in _tails9
                    and len(set(
                        _pre_and11
                        + [_x9 for _x9
                           in _broad_words9
                           if _x9 != _sing8]))
                    in (3, 4)
                    and len(set(
                        _pre_and11
                        + [_x9 for _x9
                           in _broad_words9
                           if _x9 != _sing8]))
                    == len(_pre_and11
                           + [_x9 for _x9
                              in _broad_words9
                              if _x9 != _sing8])
                    and all(_x9 in _words9 for _x9
                            in _pre_and11
                            + [_x9 for _x9
                               in _broad_words9
                               if _x9 != _sing8])
                    for _words9, _tails9
                    in _CAT9.values()))
            if _resc8 and not _hit and not _strong11:
                _coh_done17 = True
                if _val_run == 2:
                    _shortcoh18 = True
            _nxb8 = _tok6(_t[1])
            _nwb8 = (_nxb8[2].strip("'-").lower()
                     if _nxb8 else "")
            _singn8 = _sing9(_nwb8)
            _nx2_10 = (_tok6(_nxb8[1])
                       if _nwb8 == "and" and _nxb8
                       else None)
            _singn10 = (
                _sing9(_nx2_10[2].strip("'-").lower())
                if _nx2_10 else _singn8)
            _nx3_16 = (_tok6(_nxb8[1])
                       if _nxb8 else None)
            _singn16 = (_sing9(
                _nx3_16[2].strip("'-").lower())
                if _nx3_16 else "")
            _lookresc8 = (
                _singn8 in _RESCUE8
                and _lw in _RESCUE8[_singn8]) or (
                # Residuals 16: 5-word coherent after
                # combo/plain -- current + next are
                # distinct category words, token after
                # next is the tail ("secret society
                # dance ballet salsa tango studio").
                not _strong11
                and _val_run in (3, 4, 5, 6)
                and _broad_total10 <= 6
                and len(_broad_words9) in (3, 4, 5)
                and len(set(_broad_words9))
                == len(_broad_words9)
                and _singn8 not in _broad_words9
                and any(
                    _singn16 in _tails9
                    and _sing8 in _words9
                    and _singn8 in _words9
                    and all(_x9 in _words9
                            for _x9 in
                            _broad_words9)
                    for _words9, _tails9
                    in _CAT9.values())) or (
                _val_run in (3, 4, 5, 6)
                and _broad_total10 <= 6
                and len(_broad_words9) in (3, 4, 5)
                and len(set(_broad_words9))
                == len(_broad_words9)
                and any(
                    _singn10 in _tails9
                    and _sing8 in _words9
                    and all(_x9 in _words9
                            for _x9 in
                            _broad_words9)
                    for _words9, _tails9
                    in _CAT9.values())) or (
                _val_run == 3
                and len(_broad_words9) == 2
                and _w0.lower() in _EXEMPT6
                and any(
                    _singn8 in _tails9
                    and _sing8 in _words9
                    and all(_x9 in _words9
                            for _x9 in
                            _broad_words9)
                    for _words9, _tails9
                    in _CAT9.values()))
            # Residuals 12 breaker: strong keyword
            # + coherent phrase tail, and repeat /
            # cross-category and-tails, redact the
            # whole phrase; separator chain tokens
            # after a combo redact whole.
            _all9 = (
                _pre_and11
                + [_x9 for _x9 in _broad_words9
                   if _x9 != _sing8])
            if (_w0.lower() in (
                    "history", "society", "menu",
                    "guide", "club", "order",
                    "santa", "mascot", "bello",
                    "manager", "reset", "policy",
                    "launch", "board", "lime")
                    and _sing9(_w0.lower()) in _all9):
                _all9 = list(_all9)
                _all9.remove(_sing9(_w0.lower()))
            _coh9 = (
                len(_all9) in (3, 4)
                and len(set(_all9)) == len(_all9)
                and any(
                    _sing8 in _tails9
                    and all(_x9 in _words9
                            for _x9 in _all9)
                    for _words9, _tails9
                    in _CAT9.values()))
            if (not _hit and not _name_ctx
                    and len(_all9) >= 3
                    and any(_sing8 in _tails9
                            for _words9, _tails9
                            in _CAT9.values())
                    and ((_strong11 and _coh9)
                         or (_pre_and11
                             and not _coh9
                             # generic tails (market/
                             # shop/festival) keep the
                             # and-segment sentence
                             # tradeoff; specific
                             # tails (kitchen/zoo)
                             # do not launder repeats
                             # or cross-category words
                             and sum(
                                 1 for _w9, _t9
                                 in _CAT9.values()
                                 if _sing8 in _t9)
                             <= 3))):
                spans.extend(_pre_and_spans9)
                spans.extend(_broad_spans9)
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and not _name_ctx
                    and ("-" in _w or "/" in _w)
                    and len(re.split(
                        r"[-/]", _w)) >= 3
                    and sum(
                        1 for _p9 in re.split(
                            r"[-/]", _w)
                        if _broad8(_p9.lower())
                        or _common6(
                            _p9.lower())) >= 2):
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and _broad_and8 >= 2
                    and _val_run == 2
                    and _sing8 in _RESCUE8
                    and not _resc8
                    and _nxb8 is None):
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if (not _hit and _broad_run >= 2
                    and _val_run >= 4
                    and not _resc8
                    and not _lookresc8
                    and _lw not in (
                        "attended", "won", "gala",
                        "tomorrow", "yesterday",
                        "and", "the", "for", "is",
                        "was", "are", "were", "has",
                        "have", "will", "would",
                        "can", "could", "should",
                        "must", "not", "but", "with",
                        "from", "your", "this",
                        "that", "here", "there",
                        "please", "thanks", "now")):
                # Residuals 12 breaker: strong
                # keyword + combo + broad phrase
                # tail must not render the head
                # of the phrase ("password
                # history garlic onion tomato
                # kitchen" redacts garlic on).
                if _strong11 and not _name_ctx:
                    spans.extend(
                        _broad_spans9[:-1])
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            if _list8 and (
                    _name6(_w) or _broad8(_lw)
                    or (_w.isalpha()
                        and not _common6(_lw))):
                _nx8 = _tok6(_t[1])
                _nw8 = (_nx8[2].strip("'-").lower()
                        if _nx8 else "")
                if _nx8 is not None:
                    _nx28 = _tok6(_nx8[1])
                    _nw28 = (
                        _nx28[2].strip("'-").lower()
                        if _nx28 else "")
                    if _nw28 in (
                            "recipe", "card", "hours",
                            "book", "shop", "class",
                            "workshop", "lesson"):
                        _nw8 = "attended"
                if _nw8 not in (
                        "attended", "won", "meeting",
                        "practice", "tonight", "today",
                        "tomorrow", "yesterday",
                        "announced", "celebrated",
                        "arrived", "smiled", "tastes",
                        "and", "is", "was", "for",
                        "with", "the", "or", "but",
                        "if", "when", "than", "then",
                        "so", "as", "at", "by", "in",
                        "on", "of", "to", "from",
                        "without", "here", "there",
                        "are", "were", "has", "have",
                        "will", "would", "can",
                        "could", "should", "must",
                        "not", "shop"):
                    if ((_strong11 or _kw_comma9)
                            and not _name_ctx):
                        spans.extend(
                            _broad_spans9[:-1])
                        if (_kw_comma9
                                and _broad8(
                                    _w0.lower())):
                            spans.append(
                                (_t0[0], _t0[1]))
                    spans.append((_t[0], _t[1]))
                    _hit = True
                    _pos = _t[1]
                    continue
            if _common6(_lw):
                _prev_title9 = False
                _in_particle9 = False
                if _lw == "and":
                    _broad_and8 = _broad_run
                    # Residuals 12: accumulate
                    # across every "and" so
                    # "violin and cello and flute
                    # recital(s)" rescues like
                    # query; distinct/category
                    # checks below still gate.
                    _pre_and11 = (
                        _pre_and11
                        + list(_broad_words9))
                    _pre_and_spans9 = (
                        _pre_and_spans9
                        + list(_broad_spans9))
                    _broad_words9 = []
                    _broad_spans9 = []
                    _broad_run = 0
                    _val_run = 1
                    _noun_run = -1
                    _common_seen = 0
                    _scan8, _sp8 = [], _t[1]
                    for _j8 in range(4):
                        _st8 = _tok6(_sp8)
                        if _st8 is None:
                            break
                        _scan8.append(
                            _st8[2].strip("'-").lower())
                        _sp8 = _st8[1]
                    if any(_x8 in (
                            "attended", "won", "arrived",
                            "celebrated", "smiled", "is",
                            "was", "are", "were")
                           for _x8 in _scan8):
                        _title_seen = 0
                _prev8 = _lw
                if _lw in _FUNC7:
                    _noun_run = -1 if _lw == "and" else 0
                elif not _hit:
                    _common_seen += 1
                    if not (_resc8 or _lookresc8):
                        _noun_run += 1
                    if _noun_run > 3:
                        spans.append((_t[0], _t[1]))
                        _hit = True
                elif _noun_run > 3:
                    spans.append((_t[0], _t[1]))
                _pos = _t[1]
                continue
            _prev8 = _lw
            if (_name6(_w) or re.fullmatch(
                    r"[A-Z][a-z]{1,2}", _w)) \
                    and not _hit:
                _prev_title9 = True
                _in_particle9 = False
                _title_seen += _humps7(_w)
                if _suffix9 or _title_seen > _title_cap:
                    spans.append((_t[0], _t[1]))
                    _hit = True
                _pos = _t[1]
                continue
            if ((_strong6(_w)
                    or (("-" in _w or "/" in _w)
                        and any(
                            _p.isalpha()
                            and not _common6(
                                _p.lower())
                            for _p in re.split(
                                r"[-/]", _w))))
                    or (_w.isalpha()
                        and not _common6(_lw)
                        and not _resc8
                        and not _lookresc8
                        and (len(_w) >= 2
                             or _hit))
                    or (_hit and _name6(_w))):
                if (_strong6(_w) and _is_name
                        and _w0.lower()
                        not in _EXEMPT6):
                    spans.append((_t0[0], _t0[1]))
                spans.append((_t[0], _t[1]))
                _hit = True
                _pos = _t[1]
                continue
            break
    # (b) hard-stop trailing after redacted credential
    _EVENT8 = {
        "championship", "leaderboard", "victory",
        "celebration", "anniversary", "reunion",
        "graduation", "performance", "exhibition",
        "gallery", "workshop", "seminar", "conference",
        "summit", "retreat", "adventure", "journey",
        "voyage", "expedition", "safari", "cruise",
        "market", "shop", "garden", "party", "club",
        "class", "lesson", "lessons", "studio",
        "keeper", "teacher", "instructor", "recipe",
        "card", "hours", "book", "trailhead",
        "bakery", "cafe", "kitchen", "library",
        "museum", "school", "park", "beach", "forest",
        "mountain", "lake", "river", "island",
        "castle", "tower", "bridge", "station",
        "airport", "plaza", "avenue", "street",
        "cottage", "lodge", "barn", "terrace",
        "balcony", "courtyard", "pavilion", "gazebo",
        "fountain", "statue", "monument", "cathedral",
        "chapel", "temple", "palace", "mansion",
        "villa", "house", "home", "stadium", "arena",
        "tournament", "league", "court", "pitch",
        "course", "college", "university", "campus",
        "bookstore", "pharmacy", "hospital", "clinic",
        "restaurant", "playground", "village", "town",
        "city", "district", "lounge", "alley", "stop",
        "dorm", "dormitory"}
    for _a, _b in list(spans):
        _t = _tok6(_b)
        if _t is None:
            continue
        if _covered6(_t[0], _t[1]):
            _p8, _seq8 = _t[1], []
            for _j8 in range(8):
                _st8 = _tok6(_p8)
                if _st8 is None:
                    break
                _seq8.append(_st8)
                _p8 = _st8[1]
            for _st8 in _seq8:
                _w8 = _st8[2].strip("'-")
                _sep8 = (_st8[3]
                         if len(_st8) > 3 else " ")
                if (_sep8 not in (" ", "")
                        and _w8.isalpha()
                        and not _common6(_w8.lower())
                        and not _covered6(
                            _st8[0], _st8[1])):
                    spans.append((_st8[0], _st8[1]))
            continue
        if not _common6(
                _t[2].strip("'-").lower()):
            continue
        # Residuals 8: broad noun(s) alone after the
        # hard stop are a credential fragment, not a
        # sentence ("clan banana" / "clan banana
        # bread" redact; event/place nouns and
        # func/tail continuations render: "clan
        # championship", "clan banana today",
        # "clan banana bread recipe").
        _seq8, _p8 = [], _t[1]
        for _j8 in range(8):
            _st8 = _tok6(_p8)
            if _st8 is None:
                break
            if not any(c.isalnum()
                       for c in _st8[2]):
                _p8 = _st8[1]
                continue
            _seq8.append(_st8)
            _p8 = _st8[1]
        if _seq8 and not any(
                c in (_seq8[0][3]
                      if len(_seq8[0]) > 3 else "")
                for c in ".!?"):
            _sw8 = [_x[2].strip("'-").lower()
                    for _x in _seq8]
            # broad sequence at start (skip leading
            # event/place word, then broad sequence)
            _off8 = 1 if (
                _sing9(_sw8[0]) in _EVENT8
                and len(_sw8) > 1
                and _broad8(_sw8[1])) else 0
            _run8 = []
            for _k8 in range(_off8, len(_seq8)):
                if _broad8(_sw8[_k8]):
                    _run8.append(_k8)
                else:
                    break
            if _run8 and not _covered6(
                    _seq8[_run8[0]][0],
                    _seq8[_run8[0]][1]):
                _last8 = _sw8[_run8[-1]]
                _singl8 = _sing9(_last8)
                _prevl8 = (
                    _sw8[_run8[-2]]
                    if len(_run8) >= 2 else "")
                _resc8 = (
                    _singl8 in _RESCUE8
                    and _prevl8 in _RESCUE8[_singl8]
                    and len(_run8) <= 3)
                _tail8 = (
                    _run8[-1] + 1 < len(_seq8)
                    and _sw8[_run8[-1] + 1] in (
                        "recipe", "today", "tonight",
                        "tomorrow", "yesterday",
                        "attended", "won", "meeting",
                        "practice", "and", "is",
                        "was", "for", "with", "the"))
                if (not _resc8 and not _tail8
                        and not (
                            len(_run8) == 1
                            and _off8 == 0
                            and _sing9(_sw8[0])
                            in _EVENT8)):
                    for _k8 in _run8:
                        if _sing9(_sw8[_k8]) in _EVENT8 and (
                                _k8 == _run8[-1]
                                and len(_run8) == 1):
                            continue
                        spans.append(
                            (_seq8[_k8][0],
                             _seq8[_k8][1]))
        _pos, _hit = _t[1], False
        for _i in range(64):
            _t2 = _tok6(_pos)
            if _t2 is None:
                break
            _w = _t2[2].strip("'-")
            _lw = _w.lower()
            if "redacted" in _lw:
                _pos = _t2[1]
                continue
            if _covered6(_t2[0], _t2[1]):
                _hit = True
                _pos = _t2[1]
                continue
            if _common6(_lw):
                _pos = _t2[1]
                continue
            if (_strong6(_w)
                    or (("-" in _w or "/" in _w)
                        and any(
                            _p.isalpha()
                            and not _common6(
                                _p.lower())
                            for _p in re.split(
                                r"[-/]", _w)))):
                spans.append((_t2[0], _t2[1]))
                _hit = True
                _pos = _t2[1]
                continue
            _nxt = _tok6(_t2[1])
            _nw = (_nxt[2].strip("'-")
                   if _nxt else "")
            if _nw.lower() == "and" and _nxt:
                _n2 = _tok6(_nxt[1])
                if _n2:
                    _nw = _n2[2].strip("'-")
            if _name6(_w) and (
                    _hit or (_nw and (
                        _name6(_nw)
                        or _strong6(_nw)))):
                spans.append((_t2[0], _t2[1]))
                _hit = True
                _pos = _t2[1]
                continue
            if (_w.isalpha()
                    and not _common6(_lw)
                    and _nw and _nw.isalpha()
                    and not _common6(_nw.lower())
                    and not (_name6(_w)
                             and _name6(_nw)
                             and False)):
                spans.append((_t2[0], _t2[1]))
                _hit = True
                _pos = _t2[1]
                continue
            if _hit and _w.isalpha() \
                    and not _common6(_lw):
                spans.append((_t2[0], _t2[1]))
                _pos = _t2[1]
                continue
            _parts7 = [x for x in re.split(
                r"[^A-Za-z]+", _w) if x]
            if ((len(_parts7) >= 2
                    or (len(_parts7) == 1
                        and any(ord(c) > 127
                                for c in _w)))
                    and not _w.isalpha()
                    and any(not _common6(x.lower())
                            for x in _parts7)):
                spans.append((_t2[0], _t2[1]))
                _hit = True
                _pos = _t2[1]
                continue
            if _w.isalpha() and not _common6(_lw):
                # Residuals 7: single unknown word
                # after a common/hard stop, final or
                # followed only by common words, is a
                # credential fragment, not a sentence
                # (legit sentences carry common verbs/
                # nouns: clan won / meeting / practice).
                _rest, _ok7 = _t2[1], True
                for _j in range(6):
                    _rt = _tok6(_rest)
                    if _rt is None:
                        break
                    _rw = _rt[2].strip("'-").lower()
                    if "redacted" in _rw:
                        _rest = _rt[1]
                        continue
                    if not _common6(_rw):
                        _ok7 = False
                        break
                    _rest = _rt[1]
                if _ok7:
                    spans.append((_t2[0], _t2[1]))
                    _hit = True
                    _pos = _t2[1]
                    continue
            break
    if spans:
        spans.sort(key=lambda sp: (sp[0], -(sp[1] - sp[0])))
        kept, last_end = [], -1
        for a, b in spans:
            if a >= last_end:
                kept.append((a, b))
                last_end = b
            elif b > last_end:
                kept[-1] = (kept[-1][0], b)
                last_end = b
        out, prev = [], 0
        for a, b in kept:
            oa, ob = idx[a], idx[b - 1] + 1
            out.append(text[prev:oa])
            out.append("[redacted]")
            prev = ob
        out.append(text[prev:])
        text = "".join(out)
        _REDACT_TOTAL[0] += len(kept)
        if counter is not None:
            counter[0] += len(kept)
    if len(text) > 20000:
        text = text[:20000] + " [truncated — named]"
    return text


def _public_copy(v, counter=None, depth=0, _memo=None,
                 _exempt=False, _ctx=None,
                 _identity=False, _scope=None,
                 _name=False, _name_ok=True,
                 _free=False):
    """Deep copy for public dict surfaces: every string
    (keys included) secret-redacted, containers copied
    so callers never hold state references, junk types
    named by marker instead of echoing, key collisions
    suffixed named, shared subtrees copied once.
    Depth/size caps named in-band, never silent.
    Exemption (named, scoped): button payload/params/
    actor/id and activation_token copy verbatim ONLY
    while clean — minted payloads refuse secret-shaped
    params/actor at mint (_ux_button) and activation
    tokens are machine-minted hex, so a clean exempt
    string is proof-carrying; a secret-shaped string
    inside an exempt subtree (crafted, never minted)
    redacts and counts like any other, never echoes."""
    if counter is None:
        counter = [0]
    if _memo is None:
        _memo = {}
    if depth > 12:
        return "[redacted: depth — named]"
    if type(v) is str or isinstance(v, str):
        t = str.__str__(v)
        # Bound identity (actor/player/id inside a
        # payload/button) passes verbatim: recipient is
        # that actor, redacting breaks tap binding.
        # Every other exempt string must be clean —
        # secret-shaped ones redact and count, so the
        # exemption covers only what minting produces.
        # Name fields: whole-string keyword+digits is a
        # chosen public name, renders verbatim.
        if _name and _name_shaped(t):
            return t
        # Bound identity verbatim only where the
        # recipient is that actor (dm-scoped payload) or
        # the identity is clean/name-shaped.  Group or
        # unscoped crafted identity that is secret-shaped
        # redacts and counts — a group button echo is
        # visible to everyone, not just the actor.
        if _identity:
            _snap = _REDACT_TOTAL[0]
            _clean = _redact_secret_text(
                t, _strict=_free) == t
            _REDACT_TOTAL[0] = _snap
            if _scope == "dm" or _name_shaped(t)                     or _clean:
                return t
        return _redact_secret_text(
            t, counter,
            _strict=(_free and not _name)
            or (_identity and _scope == "group"),
            _name_ctx=bool(_name))
    if v is None or type(v) is bool or type(v) is int:
        return v
    if type(v) is float:
        return v if v == v and abs(v) != float("inf") \
            else "[named: non-finite number]"
    if isinstance(v, (dict, list, tuple, set, frozenset)):
        mk = (id(v), _exempt, _ctx, _identity, _scope,
              _name_ok, _free)
        if mk in _memo:
            _hit = _memo[mk]
            if type(_hit) is dict and type(
                    _hit.get("secret_redactions")) is int:
                _REDACT_TOTAL[0] += _hit[
                    "secret_redactions"]
                counter[0] += _hit["secret_redactions"]
            return _hit
        if isinstance(v, dict):
            before = _REDACT_TOTAL[0]
            _d_scope = _scope
            if _scope != "group" and type(
                    v.get("scope")) is str and (
                    "buttons" in v or "payload" in v
                    or "actor" in v):
                _d_scope = v["scope"]
            if _scope == "group" or v.get(
                    "scope") == "group":
                _d_scope = "group"
            out = {}
            _memo[mk] = out
            _row_keys = {"rating", "tier", "wins",
                         "losses", "draws", "clan",
                         "canonical_id", "war_points",
                         "members", "member_count",
                         "season_points", "status",
                         "stake_ngn_each", "tourney_wins",
                         "real_money", "rank", "player",
                         "action", "hash", "wallet_ngn"}
            _eff_name = _name_ok or depth == 0 or len(
                {k for k in v if type(k) is str}
                & _row_keys) >= 2
            items = list(v.items())
            for k, x in items[:1024]:
                if isinstance(k, str):
                    kk = str.__str__(k)
                    if kk not in ("secret_redactions",
                                  "redactions_inner"):
                        kk = _redact_secret_text(
                            kk, counter,
                            _key=not _free,
                            _strict=_free)
                elif k is None or type(k) in (bool, int):
                    kk = k
                else:
                    kk = "[redacted: key — named]"
                if kk in out:
                    n = 2
                    while f"{kk} [collision {n}]" in out:
                        n += 1
                    kk = f"{kk} [collision {n}]"
                child_exempt = _exempt or kk in (
                    "payload", "activation_token") or (
                    _ctx == "button" and kk in (
                        "params", "actor", "id"))
                out[kk] = _public_copy(
                    x, counter, depth + 1, _memo,
                    child_exempt,
                    "buttons" if kk == "buttons" else None,
                    kk in ("actor", "player", "id")
                    and type(x) is str
                    and (child_exempt
                         or _ctx == "button"),
                    _d_scope,
                    _eff_name and kk in (
                        "clan", "name",
                        "canonical_id", "player",
                        "actor", "target", "item",
                        "resolved_clan", "clan_name",
                        "display_name")
                    and type(x) is str,
                    kk in (
                        "rows", "clan_rows", "members",
                        "officers", "entrants", "wars",
                        "duels", "tournaments",
                        "alliances", "clans", "players",
                        "history", "ledger", "buttons",
                        "params", "payload",
                        "clan_rows_page"),
                    (_free or (type(kk) is str
                               and kk.strip().lower() in (
                        "detail", "bridge", "note",
                        "notes", "memo", "text",
                        "description", "message",
                        "body", "content",
                        "settled_how", "history",
                        "label", "title", "reason",
                        "summary", "error", "caption",
                        "comment", "bio", "motto",
                        "payload")))
                    and not (kk in (
                        "clan", "name", "canonical_id",
                        "player", "actor", "target",
                        "item", "resolved_clan",
                        "clan_name", "display_name",
                        "leader", "alliance")
                        and type(x) is str))
            if len(items) > 1024:
                tk = "_truncated_keys"
                while tk in out:
                    tk += " [collision]"
                out[tk] = len(items) - 1024
            delta = _REDACT_TOTAL[0] - before
            base = out.get("secret_redactions")
            if type(base) is int and base != delta \
                    and not (delta == 0 and base > 0
                             and "[redacted]" in repr(out)):
                out["redactions_inner"] = base
                if delta:
                    out["secret_redactions"] = delta
                else:
                    del out["secret_redactions"]
            elif delta:
                out["secret_redactions"] = delta
            return out
        if isinstance(v, (set, frozenset)):
            out = [_public_copy(x, counter, depth + 1,
                                _memo, _exempt,
                                _scope=_scope,
                                _name_ok=_name_ok,
                                _free=_free)
                   for x in sorted(v, key=repr)[:1024]]
            _memo[mk] = out
            return out
        out = []
        _memo[mk] = out
        for x in v[:1024]:
            out.append(_public_copy(
                x, counter, depth + 1, _memo, _exempt,
                "button" if _ctx == "buttons" else None,
                _scope=_scope, _name_ok=_name_ok,
                _free=_free))
        if len(v) > 1024:
            out.append({"_truncated_items": len(v) - 1024})
        if isinstance(v, tuple):
            out = tuple(out)
            _memo[mk] = out
        return out
    return f"[named: {type(v).__name__} not echoed]"


def _public_dict(v, since=None):
    """Public-boundary dict: deep-redacted copy.
    secret_redactions names the subtree delta, or the
    since-entry total (builder + boundary redactions)
    when the door passes its entry snapshot — one
    merge rule, nested counts preserved not summed
    twice.  Idempotent on [redacted]."""
    start = _REDACT_TOTAL[0]
    out = _public_copy(v)
    delta = _REDACT_TOTAL[0] - (
        since if since is not None else start)
    if delta and type(out) is dict:
        out["secret_redactions"] = delta
    return out



#: Living-economy parity: reference floor feature -> Devon creative
#: name -> canonical capability id -> proving actions. Creative
#: names contribute 0 to the numerator; only distinct canonical
#: ids with distinct actions count (alias inflation refused).
#: status: parity = reference feature present stronger;
#: surpass = Devon-only, reference absent; live_rung = price truth
#: is a named live rung, never proven by the fixture benchmark.
PARITY_ROWS = (
 ("wallet", "Devon \u00c0p\u00f2 Purse", "wallet", ("balance",), "parity"),
 ("bank", "Devon Kudi Bank", "bank", ("deposit", "withdraw"), "parity"),
 ("safe", "Devon \u00ccpam\u1ecd Safe", "safe", ("safe_deposit", "safe_withdraw"), "parity"),
 ("balance", "Devon Net-Worth Mirror", "balance", ("state", "portfolio"), "parity"),
 ("transfer", "Devon Hand-to-Hand", "transfer", ("transfer",), "parity"),
 ("crypto exchange", "Devon Coin Bazaar", "crypto", ("buy", "sell"), "parity"),
 ("forex exchange", "Devon Naira Bridge", "forex", ("quote",), "parity"),
 ("stocks exchange", "Devon Equity Yard", "stocks", ("positions",), "parity"),
 ("NGX listed names", "Devon Lagos Board", "ngx", ("market",), "surpass"),
 ("live prices", "Devon Named-Rung Ticker", "live_prices", ("quotes",), "live_rung"),
 ("bulk quotes", "Devon Market Sweep", "bulk_quotes", ("quotes",), "surpass"),
 ("CBN policy rate", "Devon Policy Pulse", "cbn", ("cbn",), "parity"),
 ("inflation", "Devon Price-Weather", "inflation", ("inflation",), "parity"),
 ("leverage 5x", "Devon Five-Times Lever", "leverage", ("long", "short", "close"), "parity"),
 ("shop", "Devon Living Market", "shop", ("shop",), "parity"),
 ("quick-buy menus", "Devon One-Tap Stall", "quick_buy", ("quick_buy",), "parity"),
 ("state tickets", "Devon Ticket Gate", "tickets", ("ticket_buy", "tickets"), "parity"),
 ("land countries", "Devon World Plots", "land", ("land", "land_buy", "land_sell"), "parity"),
 ("land rent", "Devon Rent Rain", "rent", ("rent",), "parity"),
 ("nuke", "Devon Sky Hammer", "nuke", ("nuke",), "parity"),
 ("insurance", "Devon Shield Policy", "insurance", ("insurance",), "parity"),
 ("bunker", "Devon Deep Bunker", "bunker", ("bunker",), "parity"),
 ("ICU", "Devon Recovery Ward", "icu", ("icu",), "parity"),
 ("seasons", "Devon Season Wheel", "seasons", ("season", "season_board", "season_claim"), "parity"),
 ("clans", "Devon Houses", "clans", ("clans", "clan_create", "clan_join"), "parity"),
 ("clan wars", "Devon House Wars", "clan_wars", ("wars", "war_declare", "war_strike"), "parity"),
 ("joint clash", "Devon Joint Clash", "joint_clash",
  ("war_joint_open", "war_joint_join", "war_joint_fire",
   "war_joint_list"), "surpass"),
 ("next actions", "Devon Next Moves", "next_actions",
  ("next_actions", "rewards", "daily"), "surpass"),
 ("alliances", "Devon Federations", "alliances", ("alliances", "alliance_create"), "parity"),
 ("tournaments", "Devon Bracket Arena", "tournaments", ("tournaments", "tourney_create", "tourney_join"), "parity"),
 ("ranked ladder", "Devon Elo Ladder", "ranked", ("ranked", "ranked_queue", "ranked_challenge"), "parity"),
 ("leaderboard", "Devon Equity Board", "leaderboard", ("leaderboard",), "parity"),
 ("help/catalog", "Devon Living Atlas", "catalog", ("help", "catalog"), "parity"),
 ("hash-chained receipts", "Devon Receipt Chain", "receipts", ("verify", "history"), "surpass"),
 ("exactly-once benchmark", "Devon Surpass Bench", "benchmark", ("benchmark", "parity"), "surpass"),
 ("assassins", "Devon Silent Contract", "assassins",
  ("assassins", "assassinate"), "parity"),
 ("depot", "Devon Raid-Price Depot", "depot",
  ("depot", "depot_deposit", "depot_withdraw",
   "depot_store", "depot_take"), "parity"),
 ("unified settings", "Devon Have-All Settings", "settings",
  ("settings", "settings_set"), "surpass"),
 ("many shops categories browse", "Devon Market Aisles",
  "shop_browse", ("shops", "browse"), "surpass"),
 ("train/hire all bulk", "Devon Muster Yard", "units",
  ("units", "unit_quote", "train", "hire", "trainall",
   "hireall"), "parity"),
 ("mech troopers", "Devon Mech Yard", "mech_troopers",
  ("armoury", "train", "trainall"), "parity"),
 ("vehicles", "Devon Armoury Fleet", "vehicles",
  ("vehicles", "vehicle_buy"), "parity"),
 ("armoury", "Devon Armoury", "armoury",
  ("armoury",), "parity"),
 ("special awakening", "Devon Awakening", "awakening",
  ("awakening", "awaken"), "parity"),
 ("kidnapping ransom", "Devon Captive Ledger", "kidnapping",
  ("captives", "kidnap", "ransom_pay", "escape", "release"),
  "parity"),
 ("movement", "Devon World Movement", "movement",
  ("movement", "move"), "parity"),
 ("reward suggestions", "Devon Reward Compass",
  "reward_suggestions",
  ("rewards", "reward_claim", "suggestions", "suggest",
   "suggestion_vote"), "surpass"),
 ("retroactive decoration", "Devon Honour Wall",
  "retroactive_decoration",
  ("decorations", "decoration_claim"), "parity"),
 ("hunt", "Devon Wild Hunt", "hunt",
  ("hunt", "hunt_go"), "parity"),
 ("business", "Devon Enterprise Engine", "business",
  ("business", "business_buy", "business_collect"), "parity"),
 ("daily", "Devon Daily Dawn", "daily",
  ("daily", "daily_claim"), "parity"),
 ("upgrade", "Devon Forge Ladder", "upgrade",
  ("upgrades", "upgrade"), "parity"),
 ("rebalance", "Devon Fair Scales", "rebalance",
  ("rebalance", "rebalance_apply"), "surpass"),
 ("tools stacking", "Devon Tool Stack", "tools_stacking",
  ("tools",), "parity"),
 ("random petroleum ecosystem", "Devon Living Oilfield",
  "petroleum_ecosystem",
  ("petroleum", "petroleum_drill", "petroleum_collect"),
  "parity"),
)
#: Reference catalog floor (Septorch V4 rendered entries).
REFERENCE_CATALOG_FLOOR = 289


def _parity_matrix_inner() -> dict[str, Any]:
    rows, seen_ids, seen_names, bad = [], set(), set(), []
    for ref, name, cid, actions, status in PARITY_ROWS:
        if cid in seen_ids:
            bad.append(f"duplicate canonical id {cid}")
        if _canon(name) in seen_names:
            bad.append(f"duplicate creative name {name}")
        seen_ids.add(cid); seen_names.add(_canon(name))
        missing = [a for a in actions if a not in SEPTORCH_ACTIONS]
        if missing:
            bad.append(f"{cid} actions absent {missing}")
        rows.append({"reference": ref, "devon_name": name,
                     "canonical_id": cid, "actions": list(actions),
                     "status": status,
                     "counts_toward_numerator": not missing})
    denom_hash = hashlib.sha256(json.dumps(
        [r[0] for r in PARITY_ROWS], sort_keys=True).encode()).hexdigest()
    return {"rows": rows, "reference_total": len(PARITY_ROWS),
            "denominator_hash": denom_hash,
            "distinct_canonical_ids": len(seen_ids),
            "distinct_creative_names": len(seen_names),
            "surpass_rows": sum(1 for r in rows
                                if r["status"] == "surpass"),
            "live_rung_rows": sum(1 for r in rows
                                  if r["status"] == "live_rung"),
            "catalog_counts": CATALOG_COUNTS,
            "catalog_census": _catalog_census_inner(),
            "reference_catalog_floor": REFERENCE_CATALOG_FLOOR,
            "catalog_surpass": CATALOG_COUNTS["total"]
                > REFERENCE_CATALOG_FLOOR,
            "problems": bad, "silent_drops": 0,
            "fixture_counts_as_live": False, "real_money": False}



def parity_matrix() -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_parity_matrix_inner(), _s)


def _fp_num(v, default=None):
    """Canonical number: 1 == 1.0 == "1", bool distinct,
    NaN/inf named (never json NaN). Empty/None take the
    dispatch default, so omitted == "" on retry."""
    if (v is None or v == "") and default is not None:
        v = default
    if isinstance(v, bool):
        return ["bool", v]
    if isinstance(v, str):
        t = v.strip().replace("_", "")
        if not re.fullmatch(
                r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?",
                t):
            return ["str", t.lower()]
        v = float(t)
        if v in (float("inf"), float("-inf")):
            return ["bignum", t.lower()]
    if isinstance(v, int):
        return ["num", v]
    if isinstance(v, float):
        if v != v:
            return ["nan"]
        if v in (float("inf"), float("-inf")):
            return ["inf", v > 0]
        return ["num", int(v) if v == int(v) else repr(v)]
    if type(v).__name__ in ("Decimal", "Fraction"):
        try:
            f = float(v)
        except (OverflowError, ValueError):
            return ["bignum", str(v)]
        if f in (float("inf"), float("-inf")) or f != f:
            return ["bignum", str(v)]
        return ["num", int(f) if f == int(f) else repr(f)]
    if v is None:
        return ["none"]
    return ["other", type(v).__name__, str(v)]


def _fp_canon(v, _depth=0):
    if _depth > 8:
        return ["truncated", type(v).__name__]
    if v is None or isinstance(v, bool):
        return _fp_num(v)
    if isinstance(v, (int, float)) or type(v).__name__ in (
            "Decimal", "Fraction"):
        return _fp_num(v)
    if isinstance(v, str):
        return ["str", v.strip()]
    if isinstance(v, (list, tuple)):
        return ["list", [_fp_canon(x, _depth + 1)
                          for x in v]]
    if isinstance(v, dict):
        return ["dict", [[_fp_canon(k, _depth + 1),
                           _fp_canon(v[k], _depth + 1)]
                          for k in sorted(
                              v, key=lambda k: json.dumps(
                                  _fp_canon(k, _depth + 1),
                                  sort_keys=True,
                                  default=str))]]
    return ["other", type(v).__name__, str(v)]


def _fp_symbols(v):
    if isinstance(v, str):
        raw = re.split(r"[\s,;]+", v.strip())
    elif isinstance(v, (list, tuple)):
        raw = [str(x) for x in v]
    elif v in ("", None):
        raw = []
    else:
        return _fp_canon(v)
    out = []
    for x in raw:
        y = x.strip().upper().replace("/", "")
        if y and y not in out:
            out.append(y)
    return out


def _op_fingerprint_legacy(action, key, target, symbol,
                           amount, qty, leverage, item,
                           country, clan, hours, query=""):
    """Pre-v2 formula, dual-accept only: ops recorded
    before v2 dedupe on it, named legacy — their
    symbols/kind/page/etc were never bound."""
    body = {"action": action, "player": key,
            "target": _canon(str(target or "")),
            "symbol": str(symbol or "").strip().upper(),
            "amount": amount, "qty": qty, "leverage": leverage,
            "item": str(item or "").strip().lower(),
            "country": str(country or "").strip().lower(),
            "clan": _canon(str(clan or "")), "hours": hours,
            "query": str(query or "").strip().lower()}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, default=str).encode()).hexdigest()


def _op_fingerprint(action, key, target, symbol, amount, qty,
                    leverage, item, country, clan, hours,
                    query="", page=1, limit=20, kind="",
                    symbols="", setting="", fill_slots=0,
                    value=None, sort="name", extra=None):
    """v2: EVERY dispatch param binds. v1 excluded
    symbols/kind/page/limit/setting/fill_slots/value/
    sort and unknown kwargs, so a replay naming a
    different payload (symbols=deep, zone=deep)
    deduped ok instead of conflicting — validation
    bypassed, original receipt returned for a payload
    never executed. Host routing (actor/scope/surface/
    chat_key) stays out: redelivery may re-route, and
    actor must already match player on writes."""
    # Execution-canonical aliases: slug actions name the
    # slug via item/symbol/query interchangeably, unit
    # actions infer roster from action and alias the
    # slug, settings_set resolves key/value synonyms.
    # Binding the raw field would false-conflict a
    # cross-door retry naming the same intent.
    if action in ("hunt_go", "assassinate",
                  "decoration_claim"):
        _valid = {"hunt_go": set(HUNT_ZONES),
                  "assassinate": set(ASSASSIN_TIERS),
                  "decoration_claim":
                      {d[0] for d in DECORATIONS} | {"all"}}
        _slug, _src, _bad = _default_slug(
            item, symbol, query, _valid[action], "",
            action, "item")
        if not _bad and _slug:
            item, symbol, query = _slug, "", ""
    elif action in ("train", "hire", "trainall",
                    "hireall"):
        _kind_u = "train" if action.startswith("train") \
            else "hire"
        if str(kind or "").strip().lower() in (_kind_u, ""):
            kind = _kind_u
            if item or symbol:
                _slugs = {_unit_slug(x)
                          for x in (item, symbol) if x}
                if len(_slugs) == 1:
                    item, symbol = _slugs.pop(), ""
    elif action == "settings_set":
        _rk = _setting_key(setting or query or item)
        _want = str(value if value is not None else "") \
            .strip().lower()
        if _rk in ("reset", "defaults", "all") or \
                _want == "reset":
            setting, query, item, value = \
                "reset", "", "", None
        elif _rk in SETTINGS_DEFAULTS:
            setting, query, item = _rk, "", ""
            if value is True or _want in (
                    "on", "true", "yes", "enable",
                    "enabled"):
                value = True
            elif value is False or _want in (
                    "off", "false", "no", "disable",
                    "disabled"):
                value = False
    body = {"v": 2, "action": action, "player": key,
            "target": _canon(str(target or "")),
            "symbol": str(symbol or "").strip().upper(),
            "amount": _fp_num(amount, 0), "qty": _fp_num(qty, 0),
            "leverage": _fp_num(leverage, 1),
            "item": str(item or "").strip().lower(),
            "country": str(country or "").strip().lower(),
            "clan": _canon(str(clan or "")),
            "hours": _fp_num(hours, 24),
            "query": str(query or "").strip().lower(),
            "page": _fp_num(page, 1), "limit": _fp_num(limit, 20),
            "kind": str(kind or "").strip().lower(),
            "symbols": _fp_symbols(symbols),
            "setting": str(setting or "").strip().lower(),
            "fill_slots": _fp_num(fill_slots, 0),
            "value": _fp_canon(None if value == "" else value),
            "sort": str(sort or "name").strip().lower() or "name",
            "extra": _fp_canon(extra or {})}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, default=str).encode()).hexdigest()


_OP_INTENT_KEYS = ("intent_source", "duel_id", "war_id",
                   "tourney_id", "rally_id", "resolved_clan",
                   "resolved_alliance")


def _op_intent(state, prior, key="", action=""):
    """Intent fields for a deduped return: stored on the
    op record at receipt time; legacy records recover
    them from the ledger entry their hash names."""
    out = {}
    if isinstance(prior, dict):
        for k in _OP_INTENT_KEYS:
            if prior.get(k) not in (None, ""):
                out[k] = prior[k]
        if out:
            return out
        want = prior.get("hash", "")
    else:
        want = prior
    _ledger = state.get("ledger")
    if want and isinstance(_ledger, list):
        for entry in reversed(_ledger):
            if isinstance(entry, dict) and \
                    entry.get("hash") == want and \
                    (not key or _canon(str(
                        entry.get("player") or "")) == key) \
                    and (not action or
                         entry.get("action") == action):
                detail = entry.get("detail") or {}
                if isinstance(detail, dict):
                    for k in _OP_INTENT_KEYS:
                        if detail.get(k) not in (None, ""):
                            out[k] = detail[k]
                break
    return out


class _StorePathError(OSError):
    """Named store-path/lock refusal; mapped at dispatch doors."""


_DOOR_DEADLINE = contextvars.ContextVar(
    "septorch_door_deadline", default=None)
_DOOR_TIMEOUT = contextvars.ContextVar(
    "septorch_door_timeout", default=None)


def _lock_timeout_s() -> float:
    pinned = _DOOR_TIMEOUT.get()
    if pinned is not None:
        return pinned
    raw = os.environ.get("NM_SEPTORCH_LOCK_TIMEOUT_S")
    if raw is None:
        return _LOCK_TIMEOUT_S
    if not re.fullmatch(r"\d+(\.\d+)?", raw):
        raise _StorePathError(
            "store_lock_timeout_invalid: "
            "NM_SEPTORCH_LOCK_TIMEOUT_S must be decimal "
            "seconds in [0.05, 600]")
    value = float(raw)
    if not (0.05 <= value <= 600):
        raise _StorePathError(
            "store_lock_timeout_invalid: "
            "NM_SEPTORCH_LOCK_TIMEOUT_S must be decimal "
            "seconds in [0.05, 600]")
    return value


@contextlib.contextmanager
def _door_deadline():
    """One budget per door, not per acquisition.

    Nested septorch() (tap execute) inherits the outer
    deadline; each acquisition gets only the remaining
    budget. Validated timeout pinned for the door: env
    changes mid-door cannot turn a committed step into a
    config error. Outside a door each acquisition gets a
    fresh budget.
    """
    if _DOOR_DEADLINE.get() is not None:
        yield
        return
    timeout = _lock_timeout_s()
    tok_t = _DOOR_TIMEOUT.set(timeout)
    tok_d = _DOOR_DEADLINE.set(time.monotonic() + timeout)
    try:
        yield
    finally:
        _DOOR_DEADLINE.reset(tok_d)
        _DOOR_TIMEOUT.reset(tok_t)


def _remaining_s() -> float:
    deadline = _DOOR_DEADLINE.get()
    if deadline is None:
        return _lock_timeout_s()
    return max(0.0, deadline - time.monotonic())


@contextlib.contextmanager
def _thread_lock():
    """_LOCK with the hung-holder bound.

    Writers queue on the thread lock before ever reaching the
    flock, so bounding only flock left in-process queueing
    unbounded behind one hung holder. RLock reentry by the
    holding thread is immediate; other threads refuse by name
    after the budget instead of wedging every door.
    """
    if _remaining_s() <= 0 and not _LOCK._is_owned():
        # Expired door budget is a refusal, not a free
        # instant acquire: a re-entrant fetcher worker
        # queueing past its deadline must not commit
        # after the caller already refused.
        raise _StorePathError(
            "store_lock_timeout: door budget exhausted "
            "— retry, nothing charged")
    if _LOCK.acquire(blocking=False):
        try:
            yield
        finally:
            _LOCK.release()
        return
    if not _LOCK.acquire(timeout=_remaining_s()):
        raise _StorePathError(
            "store_lock_timeout: economy lock held too long "
            "(hung holder?) — retry, nothing charged")
    try:
        yield
    finally:
        _LOCK.release()


def _flock_bounded(fh, deadline, shared=False):
    """flock with a monotonic deadline, poll nonblocking.

    Writers LOCK_EX, snapshots LOCK_SH (readers coexist,
    writer excludes all). Blocking flock has no timeout.
    Polling can starve under a stream of short holders (no
    fairness queue; a reader stream can starve a writer) —
    named: the bound guarantees refusal, not acquisition.
    """
    import fcntl
    _op = (fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
    while True:
        try:
            fcntl.flock(fh, _op | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _StorePathError(
                    "store_lock_timeout: store lock held too "
                    "long (hung holder?) — retry, nothing "
                    "charged")
            time.sleep(min(0.004 + random.random() * 0.008, remaining))
        except OSError as exc:
            raise _StorePathError(
                "store_lock_refused: flock failed "
                f"(errno {exc.errno})") from exc


_HELD_LOCKS = threading.local()
#: In-process writers queued for LOCK_EX. New snapshots
#: defer to them (bounded) so a reader stream cannot
#: starve a writer in-process; cross-process reader
#: streams remain a named flock residual.
_WRITERS_WAITING = [0]
_WRITERS_WAITING_LOCK = threading.Lock()


def _canonical_store_path(path) -> Path:
    """One store, one path, whatever spelling reached it.

    Relative, ``~``, ``.``/``..``, symlinked-file and
    symlinked-directory spellings of the same store must share
    one lock file and one save target: before this, a symlinked
    store got its own ``<link>.lock`` (flock excluded nobody)
    and ``_save``'s os.replace replaced the symlink itself,
    forking state between the link name and the real name.
    Dangling symlinks resolve to their target. Unresolvable
    paths (symlink loop, unknown ~user, .. after a nonexistent
    component) fail closed with a named error: a fallback
    spelling would flock a different lock file than a process
    that resolved fine, voiding exclusion silently. Relative
    paths are cwd-relative by design and ~ uses this process's
    HOME; neither unifies across differing cwd/HOME (named).
    Canonicalize ONCE per operation and pin the result:
    _load/_save/_store_lock never re-resolve, so retargeting a
    symlink mid-operation cannot redirect a save to a store
    whose lock is not held. Retargeting between operations
    forks the store across operations (named residual;
    deployments where the old _save already replaced a symlink
    with a regular file hold a newer orphan at the link path
    and stale state at the target -- operator must reconcile).
    """
    try:
        p = Path(path).expanduser()
    except (OSError, RuntimeError) as exc:
        raise _StorePathError(
            "store_path_unresolvable: cannot expand store path"
        ) from exc
    parts = p.parts
    for i, part in enumerate(parts):
        if part == ".." and i > 0:
            prefix = Path(*parts[:i])
            if not prefix.exists():
                raise _StorePathError(
                    "store_path_unresolvable: .. after "
                    "nonexistent component")
    try:
        return p.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise _StorePathError(
            "store_path_unresolvable: cannot resolve store path"
        ) from exc


@contextlib.contextmanager
def _store_lock(path, shared=False):
    """Interprocess flock so exactly-once holds across processes,
    not only threads. Falls back to thread lock where flock absent
        The lock file is the pinned canonical store path + ".lock",
    so every alias spelling flocks the same inode. The lock is
    opened O_NOFOLLOW and must be a regular single-link file
    distinct from the store: a planted lock symlink (e.g. to
    /dev/null) would flock successfully and exclude nobody.
    After acquiring, the lock path is stat-verified (dev+ino)
    against the held fd: if it was unlinked/replaced while we
    queued (stale-lock cleanup), our flock sits on an orphan
    inode, so release and retry on the live lock file, bounded,
    then refuse by name. _save re-verifies before replace.
    Unlinking .lock after that still breaks exclusion;
    operators must not unlink it (named residual). No fcntl =
    refuse by name, never silently thread-lock only.
    Acquisition is bounded (see _LOCK_TIMEOUT_S): one
    monotonic deadline covers queueing AND lock-replacement
    retries, then store_lock_timeout refuses retryable —
    a hung holder can no longer queue callers unboundedly.
    """
    try:
        import fcntl
    except ImportError as exc:
        raise _StorePathError(
            "store_lock_unavailable: fcntl absent, refusing "
            "to run without interprocess exclusion") from exc
    path = Path(path)
    lock_path = Path(str(path) + ".lock")
    _held_live = False
    for _lp, _d, _i, _m in getattr(_HELD_LOCKS, "stack", []):
        if _lp == str(lock_path):
            try:
                _lst = lock_path.stat()
            except OSError:
                _lst = None
            # Aggregate: any live entry counts; an orphan
            # (replaced) entry never masks a live one.
            _held_live = _held_live or (
                _lst is not None and
                (_lst.st_dev, _lst.st_ino) == (_d, _i))
    if _held_live:
        # Any nested acquisition on the held store would
        # self-deadlock on a second fd for the full budget
        # (flock conflicts across fds even in-process; SH
        # under own EX and EX upgrade under own SH both
        # queue). Refuse at once. Reads use the
        # _locked_snapshot held-lock shortcut instead.
        raise _StorePathError(
            "store_lock_refused: nested lock on held store")
    if _remaining_s() <= 0:
        raise _StorePathError(
            "store_lock_timeout: door budget exhausted "
            "— retry, nothing charged")
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = None
    _deadline = time.monotonic() + _remaining_s()
    for _attempt in range(100):
        try:
            fd = os.open(lock_path,
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
                         | os.O_NONBLOCK, 0o600)
        except OSError as exc:
            raise _StorePathError(
                "store_lock_refused: lock file is a symlink "
                "or unopenable") from exc
        fh = os.fdopen(fd, "r+")
        try:
            fst = os.fstat(fh.fileno())
            import stat as _stat
            if not _stat.S_ISREG(fst.st_mode)                     or fst.st_nlink != 1:
                raise _StorePathError(
                    "store_lock_refused: lock is not a "
                    "regular single-link file")
            try:
                sst = path.stat()
            except OSError:
                sst = None
            if sst is not None and (sst.st_dev, sst.st_ino) ==                     (fst.st_dev, fst.st_ino):
                raise _StorePathError(
                    "store_lock_refused: lock is the store")
            if not shared:
                with _WRITERS_WAITING_LOCK:
                    _WRITERS_WAITING[0] += 1
            try:
                _flock_bounded(fh, _deadline, shared=shared)
            finally:
                if not shared:
                    with _WRITERS_WAITING_LOCK:
                        _WRITERS_WAITING[0] -= 1
            try:
                st = lock_path.stat()
            except OSError:
                st = None
            if st is not None and (st.st_dev, st.st_ino) == (
                    fst.st_dev, fst.st_ino):
                break
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()
            fh = None
        except BaseException:
            fh.close()
            raise
    if fh is None:
        if time.monotonic() >= _deadline:
            raise _StorePathError(
                "store_lock_timeout: store lock kept being "
                "replaced past the wait budget — retry, "
                "nothing charged")
        raise _StorePathError(
            "store_lock_refused: lock file keeps being "
            "replaced; refusing to run unlocked")
    held = getattr(_HELD_LOCKS, "stack", None)
    if held is None:
        held = _HELD_LOCKS.stack = []
    held.append((str(lock_path),
                 os.fstat(fh.fileno()).st_dev,
                 os.fstat(fh.fileno()).st_ino,
                 "sh" if shared else "ex"))
    _entry = held[-1]
    try:
        yield
    finally:
        try:
            fcntl.flock(fh, fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()
        if _entry in held:
            held.remove(_entry)


def _living_benchmark_inner() -> dict[str, Any]:
    """Fixture benchmark on an isolated temp store. Proves
    exactly-once / conservation / parity accounting in-run;
    fixture=True, live=False, gating_authorized=False always.
    The caller store is never touched."""
    t0 = time.time()
    scenarios = []

    def check(name, ok, detail=""):
        scenarios.append({"scenario": name, "pass": bool(ok),
                          "detail": str(detail)[:200]})

    with tempfile.TemporaryDirectory() as td:
        store = str(Path(td) / "bench.json")

        def run(action, **kw):
            kw.setdefault("store_path", store)
            return septorch(action, **kw)

        def snap():
            st = _load(Path(store))
            body = {k: st.get(k) for k in
                    ("players", "ledger", "ops", "last_hash",
                     "shop_sales", "inflation_index")}
            return hashlib.sha256(json.dumps(
                body, sort_keys=True, default=str).encode()).hexdigest()

        run("join", player="BenchA"); run("join", player="BenchB")
        first = run("transfer", player="BenchA", target="BenchB",
                    amount=100_000, op_id="bench-1")
        replay = run("transfer", player="BenchA", target="BenchB",
                     amount=100_000, op_id="bench-1")
        bal_b = run("balance", player="BenchB")["wallet_ngn"]
        check("replay_same_payload_deduped",
              first.get("ok") and replay.get("deduped")
              and replay.get("receipt_hash")
              == first.get("receipt_hash")
              and bal_b == STARTING_NGN + 100_000, bal_b)
        before = snap()
        conflict = run("transfer", player="BenchA", target="BenchB",
                       amount=10_000, op_id="bench-1")
        check("replay_different_payload_conflict_refused",
              not conflict.get("ok")
              and conflict.get("error_kind") == "conflict"
              and snap() == before, conflict.get("error_kind"))
        other = run("transfer", player="BenchB", target="BenchA",
                    amount=5_000, op_id="bench-1")
        check("cross_player_same_op_id_scoped_no_receipt_leak",
              other.get("ok") and not other.get("deduped")
              and other.get("receipt_hash")
              != first.get("receipt_hash"))
        before = snap()
        bad_ids = [run("transfer", player="BenchA", target="BenchB",
                       amount=1, op_id=x)
                   for x in (" bench-2", "bench-2\u200b", "bench 2")]
        check("noncanonical_op_id_refused_state_unchanged",
              all(not b.get("ok") for b in bad_ids)
              and snap() == before)
        before = snap()
        bad_amts = [run("transfer", player="BenchA",
                        target="BenchB", amount=x, op_id=f"bad-{i}")
                    for i, x in enumerate(
                        (-100, 0, float("nan"), float("inf"),
                         0.001, True))]
        check("invalid_amounts_refused_state_unchanged",
              all(not b.get("ok") for b in bad_amts)
              and snap() == before,
              [b.get("error_kind") for b in bad_amts])
        # concurrent same op_id: exactly one applied mutation
        results = []
        def same_op():
            results.append(run("transfer", player="BenchA",
                               target="BenchB", amount=1_000,
                               op_id="bench-conc"))
        threads = [threading.Thread(target=same_op)
                   for _ in range(20)]
        [t.start() for t in threads]; [t.join() for t in threads]
        applied = sum(1 for r in results
                      if r.get("ok") and not r.get("deduped"))
        check("concurrent_same_op_id_exactly_once",
              applied == 1 and len(results) == 20, applied)
        # concurrent distinct op_ids overdraw: affordable subset wins
        run("join", player="BenchC")
        outs = []
        def spend_all(i):
            outs.append(run("transfer", player="BenchC",
                            target="BenchA", amount=400_000,
                            op_id=f"bench-spend-{i}"))
        threads = [threading.Thread(target=spend_all, args=(i,))
                   for i in range(5)]
        [t.start() for t in threads]; [t.join() for t in threads]
        wins = sum(1 for r in outs if r.get("ok"))
        bal_c = run("balance", player="BenchC")["wallet_ngn"]
        check("concurrent_overdraw_no_negative",
              wins == 2 and bal_c == 200_000, f"{wins} {bal_c}")
        # conservation: cash + named sinks == minted genesis
        run("deposit", player="BenchA", amount=50_000,
            op_id="bench-dep")
        buy = run("quick_buy", player="BenchA", item="generator",
                  op_id="bench-buy")
        sink = 150_000  # generator base price, index 1.0 at bench
        cash = sum(run("balance", player=n)["net_worth_ngn"]
                   for n in ("BenchA", "BenchB", "BenchC"))
        minted = 3 * STARTING_NGN
        check("conservation_cash_plus_sinks_equals_minted",
              buy.get("ok") and cash + sink == minted,
              f"cash={cash} sink={sink} minted={minted}")
        ver = run("verify", player="BenchA")
        check("ledger_chain_verifies",
              ver.get("ok") and ver.get("broken_links") == 0, ver)
        # tamper: flip a historical amount, verify must fail
        st = _load(Path(store))
        st["ledger"][0]["detail"]["starting_ngn"] = 9_999_999
        _save(Path(store), st, _bootstrap=True)
        ver2 = run("verify", player="BenchA")
        check("tampered_ledger_detected",
              not ver2.get("ok")
              and ver2.get("broken_links", 0) >= 1, ver2)
        secret = run("transfer", player="BenchA", target="BenchB",
                     amount=1, op_id="api_key=benchcanary")
        check("secret_shaped_refused_no_echo",
              not secret.get("ok")
              and "benchcanary" not in json.dumps(secret))
        # Wave15 measured counterplay (fixture, isolated):
        run("join", player="BenchD"); run("join", player="BenchE")
        run("transfer", player="BenchD", target="BenchE",
            amount=400_000, op_id="bench-fund-e")
        loot_ok = all(v["loot_cap_ngn"] < v["cost_ngn"]
                      for v in ASSASSIN_TIERS.values())
        hit = run("assassinate", player="BenchD",
                  target="BenchE", item="shadow",
                  op_id="bench-assassin-1")
        oc = hit.get("outcome") or {}
        check("assassin_loot_below_cost_no_farm",
              loot_ok and hit.get("ok")
              and not oc.get("blocked")
              and oc.get("loot_ngn", 10**9)
              < oc.get("cost_ngn", 0)
              and oc.get("silent_dm") is True
              and oc.get("group_public") is False, oc)
        again = run("assassinate", player="BenchD",
                    target="BenchE", item="shadow",
                    op_id="bench-assassin-2")
        check("assassin_cooldown_and_immunity_refuse_uncharged",
              not again.get("ok")
              and "cooldown" in str(again.get("error")), again)
        run("join", player="BenchF")
        grace = run("assassinate", player="BenchE",
                    target="BenchF", item="shadow",
                    op_id="bench-assassin-3")
        check("assassin_new_player_grace_refused",
              not grace.get("ok")
              and "grace" in str(grace.get("error")), grace)
        dep = run("depot_deposit", player="BenchE",
                  amount=500_000, op_id="bench-depot-1")
        wd = run("depot_withdraw", player="BenchE",
                 amount=100_000, op_id="bench-depot-2")
        over = run("depot_deposit", player="BenchE",
                   amount=2_000_000, op_id="bench-depot-3")
        check("depot_cap_refuse_fee_sink",
              dep.get("ok") and wd.get("ok")
              and wd.get("fee_ngn") == 2_000
              and not over.get("ok"), (dep, wd, over))
        # Muster Yard bulk: max quote -> confirm -> atomic fill.
        run("join", player="BenchG")
        uq = run("unit_quote", player="BenchG", item="recruit",
                 kind="train")
        no_confirm = run("trainall", player="BenchG",
                         item="recruit", op_id="bench-train-0")
        trained = run("trainall", player="BenchG", item="recruit",
                      qty=uq.get("max_qty"),
                      amount=uq.get("total_ngn"),
                      op_id="bench-train-1")
        replay_t = run("trainall", player="BenchG", item="recruit",
                       qty=uq.get("max_qty"),
                       amount=uq.get("total_ngn"),
                       op_id="bench-train-1")
        check("trainall_max_quote_confirm_atomic_exactly_once",
              uq.get("ok") and uq.get("max_qty", 0) > 1
              and uq.get("total_ngn")
              == uq.get("unit_price_ngn") * uq.get("max_qty")
              and not no_confirm.get("ok")
              and no_confirm.get("error_kind") == "quote_required"
              and no_confirm.get("executed_qty") == 0
              and trained.get("ok")
              and trained.get("qty") == uq.get("max_qty")
              and trained.get("held_after") == uq.get("max_qty")
              and trained.get("partial_fill") is False
              and replay_t.get("deduped")
              and replay_t.get("receipt_hash")
              == trained.get("receipt_hash"),
              (uq, no_confirm, trained))
        run("join", player="BenchH")
        over_cap = run("train", player="BenchH", item="soldier",
                       qty=MAX_UNIT_QTY + 1, op_id="bench-train-2")
        check("unit_qty_above_cap_fill_quote_no_partial",
              not over_cap.get("ok")
              and over_cap.get("executed_qty") == 0
              and (over_cap.get("fresh_quote") or {}).get(
                  "max_qty", 0) > 0
              and "not max reached" in str(
                  over_cap.get("error")), over_cap)
        hq = run("unit_quote", player="BenchH", item="bodyguard",
                 kind="hire")
        hired = run("hireall", player="BenchH", item="bodyguard",
                    qty=hq.get("max_qty"),
                    amount=hq.get("total_ngn"),
                    op_id="bench-hire-1") if hq.get(
                        "max_qty", 0) > 0 else {"ok": False}
        check("hireall_max_quote_confirm_inventory_wired",
              hq.get("ok") and hired.get("ok")
              and hired.get("qty") == hq.get("max_qty")
              and hired.get("held_after") >= hq.get("max_qty")
              and hired.get("inventory", {}).get("bodyguard", 0)
              >= hq.get("max_qty"), (hq, hired))
        # Wave15 armoury: mech + 10 vehicles + discovery.
        run("join", player="BenchI"); run("join", player="BenchJ")
        arm = run("armoury", player="BenchI")
        veh = run("vehicles", player="BenchI")
        scout = next((r for r in veh.get("rows", [])
                      if r["unit"] == "scout-bike"), {})
        bought_v = run("vehicle_buy", player="BenchI",
                       item="scout-bike", qty=1,
                       amount=scout.get("unit_price_ngn"),
                       op_id="bench-vehicle-1")
        check("armoury_mech_10_vehicles_discovery_buy",
              arm.get("ok") and len(arm.get("mech_rows", [])) == 3
              and arm.get("vehicle_count") == 10
              and len(veh.get("rows", [])) == 10
              and bought_v.get("ok")
              and bought_v.get("held_after") == 1
              and bought_v.get("best_speed") == 3,
              (arm.get("vehicle_count"), bought_v))
        # Kidnap/ransom: received below cost, release+immunity.
        run("transfer", player="BenchI", target="BenchJ",
            amount=400_000, op_id="bench-fund-j")
        cap = run("kidnap", player="BenchI", target="BenchJ",
                  op_id="bench-kidnap-1")
        oc_k = cap.get("outcome") or {}
        captive_move = run("move", player="BenchJ",
                           country="ghana", amount=1,
                           op_id="bench-captive-move")
        paid_r = run("ransom_pay", player="BenchJ",
                     amount=oc_k.get("ransom_ngn"),
                     op_id="bench-ransom-1")
        oc_r = paid_r.get("outcome") or {}
        check("kidnap_ransom_below_cost_captive_restricted",
              cap.get("ok") and oc_k.get("captive")
              and oc_k.get("received_below_cost")
              and not captive_move.get("ok")
              and paid_r.get("ok")
              and oc_r.get("captor_received_ngn", 10**9)
              < KIDNAP_COST_NGN
              and oc_r.get("sink_ngn", 0) > 0,
              (oc_k, captive_move, oc_r))
        # Movement fare: vehicle speed discount binds amount.
        mv = run("movement", player="BenchI")
        ghana = next((d for d in mv.get("destinations", [])
                      if d["country"] == "ghana"), {})
        moved = run("move", player="BenchI", country="ghana",
                    amount=ghana.get("fare_ngn"),
                    op_id="bench-move-1")
        check("movement_fare_vehicle_discount_quote_bind",
              mv.get("ok") and ghana.get("discount_pct") == 15
              and ghana.get("fare_ngn")
              < ghana.get("base_fare_ngn", 0)
              and moved.get("ok")
              and moved.get("location") == "ghana",
              (ghana, moved))
        # Awakening sequential + army-gated, no buff farm.
        run("join", player="BenchK")
        kq = run("unit_quote", player="BenchK", item="commando",
                 kind="train", qty=4)
        run("train", player="BenchK", item="commando", qty=4,
            amount=kq.get("total_ngn"), op_id="bench-train-k")
        awk1 = run("awaken", player="BenchK", item="spark",
                   amount=200_000, op_id="bench-awaken-1")
        awk2 = run("awaken", player="BenchK", item="surge",
                   amount=750_000, op_id="bench-awaken-2")
        check("awakening_sequential_army_gated",
              awk1.get("ok")
              and awk1.get("awakening_level") == 1
              and not awk2.get("ok")
              and "army power" in str(awk2.get("error")),
              (awk1, awk2))
    browse_all = run("browse", limit=50, page=1)
    cov = browse_all.get("coverage") or {}
    check("browse_covers_everything_distinct_ids",
          browse_all.get("ok") and cov.get("complete")
          and cov.get("covered") == cov.get("catalog_total")
          and browse_all.get("silent_drops") == 0
          and browse_all.get("total") == cov.get("catalog_total"),
          cov)
    shops_out = run("shops", limit=50)
    check("many_shops_categories_no_alias_inflation",
          shops_out.get("ok")
          and shops_out.get("total") == len(SHOPS) == 17
          and sum(d["items"] for d in shops_out["departments"])
          == cov.get("catalog_total")
          and not run("browse", kind="no-such-shop").get("ok")
          and not run("browse", limit=51).get("ok"),
          shops_out.get("total"))
    pm = _parity_matrix_inner()
    check("parity_distinct_canonical_no_alias_inflation",
          not pm["problems"]
          and pm["distinct_canonical_ids"] == pm["reference_total"]
          and pm["distinct_creative_names"] == pm["reference_total"]
          and pm["silent_drops"] == 0, pm["problems"])
    check("catalog_surpasses_reference_floor",
          pm["catalog_surpass"],
          f"{pm['catalog_counts']['total']} > "
          f"{pm['reference_catalog_floor']}")
    # Tickets batch fixture scenarios (isolated store).
    run("join", player="BenchF")
    d1 = run("daily_claim", player="BenchF", op_id="bench-daily-1")
    d2 = run("daily_claim", player="BenchF", op_id="bench-daily-2")
    check("daily_once_per_lagos_period_streak_capped",
          d1.get("ok") and d1.get("amount_ngn") == DAILY_BASE_NGN
          and not d2.get("ok"), (d1.get("amount_ngn"),
                                  d2.get("error_kind")))
    dec1 = run("decoration_claim", player="BenchF", item="all",
               op_id="bench-dec-1")
    dec2 = run("decoration_claim", player="BenchF", item="all",
               op_id="bench-dec-2")
    check("retroactive_decoration_bound_zero_cash_once",
          dec1.get("ok") and dec1.get("cash_ngn") == 0
          and "first-steps" in dec1.get("claimed", [])
          and not dec2.get("ok"), dec1.get("claimed"))
    hunt1 = run("hunt_go", player="BenchF", item="savanna",
                op_id="bench-hunt-1")
    hunt2 = run("hunt_go", player="BenchF", item="savanna",
                op_id="bench-hunt-2")
    check("hunt_seeded_ordinal_cooldown_no_reroll",
          hunt1.get("ok") and hunt1.get("ordinal") == 1
          and hunt1.get("loot_ngn", 10**9)
          <= HUNT_ZONES["savanna"]["loot_cap_ngn"]
          and not hunt2.get("ok"), hunt1.get("roll"))
    biz_q = run("business_buy", player="BenchF",
                item="shop-stall", qty=1, op_id="bench-biz-q")
    fq_b = biz_q.get("fresh_quote") or {}
    biz = run("business_buy", player="BenchF", item="shop-stall",
              qty=1, amount=fq_b.get("total_ngn"),
              op_id="bench-biz-1")
    check("business_quote_confirm_aggregate_cap",
          biz_q.get("error_kind") == "quote_required"
          and biz.get("ok")
          and biz.get("income_ngn_day", 10**9)
          <= BUSINESS_CAP_NGN_DAY, biz.get("income_ngn_day"))
    tools_out = run("tools", player="BenchF")
    check("tools_stacking_additive_category_cap",
          tools_out.get("ok")
          and tools_out.get("stacking_bonus_pct", 10**9)
          <= TOOLS_BONUS_CAP_PCT, tools_out.get(
              "stacking_bonus_pct"))
    sug = run("suggest", player="BenchF",
              query="add a weekly fishing contest please",
              op_id="bench-sug-1")
    self_vote = run("suggestion_vote", player="BenchF",
                    item=sug.get("item"), op_id="bench-sug-v0")
    check("suggestion_author_private_no_self_vote",
          sug.get("ok") and not self_vote.get("ok")
          and "BenchF" not in json.dumps(
              run("suggestions", player="BenchF")["rows"]),
          sug.get("item"))
    rb = run("rebalance", player="BenchF")
    check("rebalance_measured_no_confiscation",
          rb.get("ok") and "no confiscation" in rb.get("note", "")
          and rb.get("confirm_amount")
          == int(round(rb["inflation_index"] * 1000)),
          rb.get("inflation_index"))
    pet = run("petroleum", player="BenchF")
    check("petroleum_seeded_price_ecosystem_named",
          pet.get("ok") and pet.get("price_basis", "").startswith(
              "seeded") and 0 <= pet.get("ecosystem_health", -1)
          <= 100, pet.get("price_ngn_barrel"))
    rew = run("rewards", player="BenchF")
    check("rewards_suggestions_ranked_faucet_capped",
          rew.get("ok") and rew.get("faucet_cap_ngn_day")
          == FAUCET_CAP_NGN_DAY
          and rew.get("faucet_used_ngn_24h", 10**9)
          <= FAUCET_CAP_NGN_DAY, rew.get("faucet_used_ngn_24h"))
    passed = sum(1 for s in scenarios if s["pass"])
    return {"ok": passed == len(scenarios), "action": "benchmark",
            "scenarios": scenarios, "passed": passed,
            "total": len(scenarios),
            "exact_fraction": f"{passed}/{len(scenarios)}",
            "parity": {k: pm[k] for k in
                       ("reference_total", "denominator_hash",
                        "distinct_canonical_ids", "surpass_rows",
                        "live_rung_rows", "catalog_counts",
                        "reference_catalog_floor",
                        "catalog_surpass", "silent_drops")},
            "claim": ("fixture benchmark pass + catalog surpass; "
                      "not live proof" if passed == len(scenarios)
                      else "partial — failures listed, no surpass "
                      "claim"),
            "fixture": True, "live": False,
            "gating_authorized": False, "real_money": False,
            "ms": round((time.time() - t0) * 1000, 3)}




# ------------------------------------------------------------------
# UX priority (Devon-native feel, not a copy of the floor).
# Every result carries a card: instant ack first (never fake
# success), material lines first and capped (truncation named,
# never silent), surface-capped buttons, scoped quote context.
# A button is an untrusted request, not authority: tap revalidates
# actor/scope/expiry/allowlist server-side; writes execute with
# op_id=button id so a double-tap dedupes to the same receipt.
# Host wiring (sending ack/buttons on WhatsApp/Telegram) is owed
# and named; this organ proves the card/tap contract, not live UX.
UX_SURFACES = {"whatsapp": 3, "telegram": 8, "plain": 0}
UX_BUTTON_TTL_S = 120
# Pending (registered, card verdict unproven) buttons expire on
# the same clock as the payload: activation after this refuses
# and marks inactive, so a queued/held card can never arm late.
UX_PENDING_TTL_S = UX_BUTTON_TTL_S
# Cross-process clock skew budget: the store may be shared by
# processes/hosts whose wall clocks differ, and a clock step
# must not instantly stale a live tap claim, expire a fresh
# card, or refuse a just-issued button as future-dated.
# Every wall-clock freshness/expiry check on UX/link state
# tolerates this much skew in either direction; the cost is
# bounded and named: a crashed claim/card/code can live up
# to this much longer before it is reclaimable/expired.
# Garbage timestamps beyond the budget still fail closed.
# Model: single-host multi-process store + wall-clock
# steps; multi-host shared store is unsupported (flock
# does not reliably exclude across hosts). Quantified
# acceptance: claim/pending wedge and write-button
# validity can reach TTL+2*SKEW=720s reader-time, link
# code 900+SKEW=1500s; op_id=button-id exactly-once and
# actor+chat binding still hold inside those windows.
UX_CLOCK_SKEW_S = 300
# Link codes share the budget deliberately (attempt cap
# must survive the same grace the code does).
LINK_CLOCK_SKEW_S = UX_CLOCK_SKEW_S
# Pending quotas: a plan that would exceed either refuses whole
# (no partial registration), bounding registry growth from
# cards that never land.
UX_PENDING_PER_ACTOR = 16
UX_PENDING_GLOBAL = 256
UX_TOTAL_PER_ACTOR = 64
UX_CARD_MAX_LINES = 12
_UX_PARAM_KEYS = frozenset({
    "player", "target", "symbol", "amount", "qty", "leverage",
    "item", "country", "query", "page", "limit", "kind",
    "symbols", "clan", "hours", "sort", "fill_slots",
    "setting"})
_UX_PRIVATE_ACTIONS = frozenset({
    "balance", "state", "history", "portfolio", "positions",
    "tickets", "ranked", "depot", "assassinate", "settings",
    "settings_set", "units", "armoury", "vehicles",
    "vehicle_buy", "awakening", "awaken", "movement", "move",
    "captives", "kidnap", "ransom_pay", "escape", "release",
    "rewards", "reward_claim", "decorations",
    "decoration_claim", "hunt", "hunt_go", "business",
    "business_buy", "business_collect", "daily",
    "daily_claim", "upgrades", "upgrade", "tools",
    "petroleum", "petroleum_drill", "petroleum_collect",
    "link_begin", "link_redeem", "link_status",
    "link_unlink", "link_restamp", "ux_plan",
    "ux_tap_host", "ux_activate", "ux_deactivate"})
_UX_PUBLIC_GROUP_ACTIONS = frozenset({
    "status", "help", "catalog", "shop", "shops", "browse",
    "market", "quote", "quotes", "inflation", "cbn",
    "leaderboard", "season_board", "clan_board", "war_board",
    "alliance_board", "tournaments", "ranked_board", "parity",
    "benchmark", "assassins", "land", "verify"})
_UX_FORBIDDEN_BUTTON_ACTIONS = frozenset({
    "tap", "ux_plan", "ux_tap_host", "ux_activate",
    "ux_deactivate", "link_begin",
    "link_redeem", "link_status", "link_unlink", "link_restamp"})
_UX_NEXT = {
    "balance": [("Shop", "shop", {}), ("Market", "market", {}),
                ("History", "history", {})],
    "state": [("Shop", "shop", {}), ("Market", "market", {}),
              ("Portfolio", "portfolio", {})],
    "join": [("Balance", "balance", {}), ("Shop", "shop", {}),
             ("Market", "market", {})],
    "shop": [("Balance", "balance", {}),
             ("Catalog", "catalog", {})],
    "market": [("Balance", "balance", {}),
               ("Shop", "shop", {})],
    "quote": [("Market", "market", {}),
              ("Balance", "balance", {})],
    "catalog": [("Shop", "shop", {}), ("Market", "market", {})],
    "history": [("Balance", "balance", {}),
                ("Portfolio", "portfolio", {})],
    "portfolio": [("Positions", "positions", {}),
                  ("Market", "market", {})],
    "positions": [("Portfolio", "portfolio", {}),
                  ("Balance", "balance", {})],
    "help": [("Balance", "balance", {}), ("Shop", "shop", {}),
             ("Market", "market", {})],
    "status": [("Help", "help", {}), ("Balance", "balance", {})],
    "shop_quote": [("Shop", "shop", {}),
                   ("Balance", "balance", {})],
    "quick_buy": [("Shop", "shop", {}),
                  ("Balance", "balance", {})],
    "shops": [("Browse all", "browse", {}),
              ("Balance", "balance", {})],
    "browse": [("Shops", "shops", {}),
               ("Balance", "balance", {})],
    "units": [("Balance", "balance", {}),
              ("Shop", "shop", {})],
    "unit_quote": [("Units", "units", {}),
                   ("Balance", "balance", {})],
    "train": [("Units", "units", {}),
              ("Balance", "balance", {})],
    "hire": [("Units", "units", {}),
             ("Balance", "balance", {})],
    "trainall": [("Units", "units", {}),
                 ("Balance", "balance", {})],
    "hireall": [("Units", "units", {}),
                ("Balance", "balance", {})],
    "armoury": [("Vehicles", "vehicles", {}),
                ("Movement", "movement", {}),
                ("Units", "units", {})],
    "vehicles": [("Armoury", "armoury", {}),
                 ("Movement", "movement", {})],
    "vehicle_buy": [("Armoury", "armoury", {}),
                    ("Movement", "movement", {})],
    "awakening": [("Armoury", "armoury", {}),
                  ("Units", "units", {})],
    "awaken": [("Armoury", "armoury", {}),
               ("Movement", "movement", {})],
    "movement": [("Armoury", "armoury", {}),
                 ("Land", "land", {})],
    "move": [("Armoury", "armoury", {}),
             ("Land", "land", {})],
    "captives": [("Armoury", "armoury", {}),
                 ("Balance", "balance", {})],
    "kidnap": [("Captives", "captives", {}),
               ("Armoury", "armoury", {})],
    "ransom_pay": [("Armoury", "armoury", {}),
                   ("Balance", "balance", {})],
    "escape": [("Armoury", "armoury", {}),
               ("Movement", "movement", {})],
    "release": [("Captives", "captives", {}),
                ("Armoury", "armoury", {})],
    "rewards": [("Daily", "daily", {}),
                ("Balance", "balance", {})],
    "daily": [("Rewards", "rewards", {}),
              ("Balance", "balance", {})],
    "hunt": [("Tools", "tools", {}),
             ("Balance", "balance", {})],
    "business": [("Upgrades", "upgrades", {}),
                 ("Balance", "balance", {})],
    "petroleum": [("Business", "business", {}),
                  ("Balance", "balance", {})],
    "decorations": [("Rewards", "rewards", {}),
                    ("Balance", "balance", {})],
    "suggestions": [("Rewards", "rewards", {}),
                    ("Help", "help", {})],
    "rebalance": [("Rewards", "rewards", {}),
                  ("Balance", "balance", {})],
    "tools": [("Hunt", "hunt", {}), ("Shop", "shop", {})],
    "upgrades": [("Business", "business", {}),
                 ("Balance", "balance", {})],
}
# Universal next-action coverage: every action offers a real
# next step, never a generic dead end. Family defaults fill
# the long tail; contextual entries above win.
_UX_FAMILY_NEXT = (
    ("war_joint", [("Wars", "wars", {}),
                   ("Armoury", "armoury", {})]),
    ("war_", [("Wars", "wars", {}), ("Units", "units", {})]),
    ("clan_", [("Clans", "clans", {}),
               ("Balance", "balance", {})]),
    ("alliance_", [("Alliances", "alliances", {}),
                   ("Balance", "balance", {})]),
    ("tourney_", [("Tournaments", "tournaments", {}),
                  ("Units", "units", {})]),
    ("ranked_", [("Ranked", "ranked_board", {}),
                 ("Units", "units", {})]),
    ("depot", [("Depot", "depot", {}),
               ("Balance", "balance", {})]),
    ("settings", [("Settings", "settings", {}),
                  ("Help", "help", {})]),
    ("assassin", [("Assassins", "assassins", {}),
                  ("Depot", "depot", {})]),
    ("season", [("Season", "season", {}),
                ("Rewards", "rewards", {})]),
    ("next_actions", [("Rewards", "rewards", {}),
                      ("Daily", "daily", {})]),
)
for _a in SEPTORCH_ACTIONS:
    if _a not in _UX_NEXT:
        _UX_NEXT[_a] = next(
            (v for pre, v in _UX_FAMILY_NEXT
             if _a.startswith(pre)),
            [("Balance", "balance", {}),
             ("Help", "help", {})])
_UX_RECOVERY = {
    "not_joined": [("Join", "join", {}), ("Help", "help", {})],
    "insufficient": [("Balance", "balance", {}),
                     ("Shop", "shop", {})],
    "conflict": [("History", "history", {}),
                 ("Balance", "balance", {})],
    "not_found": [("Catalog", "catalog", {}),
                  ("Help", "help", {})],
    "stale_quote": [("Shop", "shop", {}),
                    ("Balance", "balance", {})],
}



def living_benchmark() -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_living_benchmark_inner(), _s)


def instant_feedback(action: str = "") -> dict[str, Any]:
    """Ack the host sends BEFORE work: in-flight, never success."""
    verb = str(action or "").strip().lower()
    if _redact_secret_text(verb) != verb:
        verb = "[redacted]"
    return {"ack_text": "\u23f3 Working on it\u2026",
            "state": "in_flight", "action": verb,
            "fake_success": False,
            "host_must_send_ack_first": True}


def _ux_button(label, action, params, *, actor, scope, now):
    clean = {k: v for k, v in dict(params or {}).items()
             if k in _UX_PARAM_KEYS
             and isinstance(v, (str, int, float))
             and not isinstance(v, bool)}
    if actor and "player" not in clean:
        clean["player"] = actor
    # Mint refusal: payload/params/actor ride verbatim
    # under the boundary exemption, so they must never
    # carry secret-shaped free text.  A secret-shaped
    # param/actor/action drops the button (named count
    # on the card), never mints an echoing payload.
    # Legit names (Token Bello) mint fine.
    # Bound identity (actor, params player==actor) is
    # exempt: the payload recipient is that actor, and
    # redacting it breaks tap binding (prior contract).
    # Every other param is free text and must be clean.
    _snap = _REDACT_TOTAL[0]
    _bad_mint = any(
        "[redacted" in str(x)
        or _redact_secret_text(str(x)) != str(x)
        for x in [action, scope])
    # Name-shaped values ("Token 12345678") naming a
    # clan/target/player/item are public names and
    # mint; every other secret-shaped param refuses.
    _bad_mint = _bad_mint or any(
        "[redacted" in v
        or (_redact_secret_text(v) != v
            and not (k in ("clan", "target", "player",
                           "item")
                     and _name_shaped(v)))
        for k, v in clean.items()
        if isinstance(v, str)
        and not (k in ("player", "target")
                 and v == actor))
    # Secret-shaped actor: dm recipient is the actor
    # (bound identity, prior contract); group echo is
    # public, so refuse the mint instead of echoing.
    if actor and scope != "dm" \
            and not _name_shaped(str(actor)) \
            and _redact_secret_text(str(actor)) \
            != str(actor):
        _bad_mint = True
    _REDACT_TOTAL[0] = _snap
    if "[redacted" in str(actor or ""):
        _bad_mint = True
    if _bad_mint:
        return None
    write = action in _WRITE_ACTIONS
    body = {"action": action, "params": clean,
            "actor": actor or "", "scope": scope,
            "issued_at": int(now),
            "nonce": hashlib.sha256(
                os.urandom(16)).hexdigest()[:12]}
    bid = "uxb_" + hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()[:16]
    _lsnap = _REDACT_TOTAL[0]
    _label = _redact_secret_text(str(label))
    _REDACT_TOTAL[0] = _lsnap
    return {"id": bid, "label": _label, "action": action,
            "params": clean, "kind": "write" if write else "read",
            "requires_confirm": write,
            "actor_bound": bool(actor), "actor": actor or "",
            "scope": scope, "issued_at": int(now),
            "expires_at": int(now + UX_BUTTON_TTL_S)
            if write else None,
            "payload": {**body, "id": bid,
                        "expires_at": int(now + UX_BUTTON_TTL_S)
                        if write else None}}


def _ux_quote(quote, *, actor, scope):
    if not quote:
        return None
    if not isinstance(quote, dict):
        return {"state": "unavailable",
                "text": "Quoted message unavailable here."}
    q_actor = str(quote.get("actor") or "")
    q_scope = str(quote.get("scope") or "dm")
    text = str(quote.get("text") or "")
    # Cross-user / cross-scope quote: redacted, no snippet leak.
    if (q_actor and actor and _canon(q_actor) != _canon(actor)) \
            or (q_scope == "dm" and scope == "group"):
        return {"state": "redacted",
                "text": "Quoted message unavailable here."}
    if _secret_query(text) or _redact_secret_text(text) != text:
        return {"state": "refused",
                "text": "Quoted secret-shaped text not echoed."}
    clean = " ".join(text.split())
    truncated = len(clean) > 140
    return {"state": "shown", "text": clean[:140],
            "truncated": truncated,
            "scope": q_scope}


def ux_card(out: dict[str, Any], *, surface: str = "whatsapp",
            actor: str = "", scope: str = "dm",
            quote: Any = None, settings: Any = None,
            now: float | None = None) -> dict[str, Any]:
    """Result card for any septorch result. Material first."""
    now = _now() if now is None else now
    surface = surface if surface in UX_SURFACES else "plain"
    scope = "group" if str(scope).lower() == "group" else "dm"
    action = str(out.get("action") or "")
    if _redact_secret_text(action) != action:
        action = "[redacted]"
    ok = bool(out.get("ok"))
    _lines_total = 0
    _clan_below_fold = 0
    _lines_below = 0
    who = actor or str(out.get("player") or "")
    # Group surface: private detail never renders; DM pointer only.
    if scope == "group" and action in (
            "quick_buy", "shop_quote") and not ok and \
            out.get("fill_qty") is not None:
        # Empty-slot counts are private inventory detail.
        lines = ["\U0001f512 Private \u2014 sent to your DM, "
                 "not shown in the group."]
        state = "failed"
        specs = []
    elif scope == "group" and action in (
            "quick_buy", "shop_quote", "train", "hire",
            "trainall", "hireall", "unit_quote") and ok:
        # Group sees item/unit xN + total + state only; wallet,
        # held counts, slots/max and affordability stay in DM.
        verb = {"train": "trained", "trainall": "trained",
                "hire": "hired", "hireall": "hired"}.get(action)
        lines = [f"{out.get('unit') or out.get('item', 'item')} "
                 f"x{out.get('qty', 1)} — "
                 f"₦{int(out.get('total_ngn') or 0):,} "
                 f"({verb or ('confirmed' if action == 'quick_buy' else 'quoted')})"]
        state = "confirmed"
        specs = []
    elif scope == "group" and action not in \
            _UX_PUBLIC_GROUP_ACTIONS:
        lines = ["\U0001f512 Private \u2014 sent to your DM, "
                 "not shown in the group."]
        state = "confirmed" if ok else "failed"
        specs = []
    else:
        text = format_septorch_query(out)
        all_lines = text.splitlines()
        _lines_total = len(all_lines)
        lines = all_lines[:UX_CARD_MAX_LINES]
        # Clan section above the fold: at a full player
        # page the clan header sat below line 12, so the
        # card showed players only.  Pull header + first
        # clan rows into the card and name how many clan
        # rows stay below the fold.
        _chead = next(
            (i for i, ln in enumerate(all_lines)
             if ln.startswith("🏰 Clans")), None)
        _shown_orig = min(_lines_total, UX_CARD_MAX_LINES)
        if _chead is not None:
            _sec = []
            for ln in all_lines[_chead + 1:]:
                if ln.startswith("• "):
                    _sec.append(ln)
                elif "clan page beyond end" in ln:
                    continue
                else:
                    break
            _ctotal = out.get("clan_rows_total")
            _ctotal = _ctotal if type(_ctotal) is int                 and _ctotal >= len(_sec) else len(_sec)
            if _chead > UX_CARD_MAX_LINES - 4:
                # Header + 3 clan rows would not fit:
                # pull them above the fold within the
                # 12-line card (6 head + header + 3 rows
                # + below/omitted naming lines).
                lines = (all_lines[:6]
                         + all_lines[_chead:_chead + 1]
                         + _sec[:3])
                _shown_orig = 6 + 1 + min(3, len(_sec))
                _visible = min(3, len(_sec))
            else:
                _visible = max(0, min(
                    len(_sec),
                    UX_CARD_MAX_LINES - _chead - 1))
            _clan_below_fold = max(0, _ctotal - _visible)
            if _clan_below_fold:
                lines.append(
                    f"… {_clan_below_fold} clan rows "
                    "below fold — 'ranked_board' "
                    "pages them, nothing silently "
                    "dropped")
        _omitted = _lines_total - _shown_orig
        _lines_below = max(0, _omitted)
        if _omitted > 0:
            lines.append(
                f"… +{_omitted} "
                "more lines — ask for a page/search, "
                "nothing silently dropped")
        lines = lines[:UX_CARD_MAX_LINES + 2]
        state = ("confirmed" if ok else "failed")
        if out.get("deduped"):
            state = "already_done"
        if ok:
            specs = list(_UX_NEXT.get(action, [
                ("Balance", "balance", {}),
                ("Help", "help", {})]))
            if action == "shop":
                cheap = sorted(
                    (i for i in out.get("items", [])
                     if i.get("repeatable", True)),
                    key=lambda i: i.get("price_ngn", 0))
                specs = []
                if cheap:
                    i0 = cheap[0]
                    # WhatsApp cap is 3: Buy x1 confirm first,
                    # then x5/x10 total-quote cards.
                    specs = [(
                        f"Buy {i0['slug']} x1 "
                        f"₦{i0['price_ngn']:,}", "quick_buy",
                        {"item": i0["slug"], "qty": 1,
                         "amount": i0["price_ngn"]})] + [
                        (f"{i0['slug']} x{n} "
                         f"₦{i0['price_ngn'] * n:,}",
                         "shop_quote",
                         {"item": i0["slug"], "qty": n})
                        for n in (5, 10, 25)] + [
                        (f"Buy {i['slug']} "
                         f"₦{i['price_ngn']:,}", "quick_buy",
                         {"item": i["slug"], "qty": 1,
                          "amount": i["price_ngn"]})
                        for i in cheap[1:3]]
                specs = specs + list(_UX_NEXT.get("shop", []))
            if action == "shop_quote" and out.get("item"):
                unit = int(out.get("unit_price_ngn") or 0)
                fill = int(out.get("fill_qty") or 0)
                if not out.get("within_caps", True) and \
                        0 < fill < int(out.get("qty") or 0):
                    specs = [(
                        f"Fill cap x{fill} "
                        f"\u20a6{unit * fill:,} "
                        f"({out.get('empty_slots')} slots)",
                        "quick_buy",
                        {"item": out["item"], "qty": fill,
                         "amount": unit * fill,
                         "fill_slots": int(
                             out.get("empty_slots")
                             or fill)})] + [
                        (f"x{n} \u20a6{unit * n:,}",
                         "shop_quote",
                         {"item": out["item"], "qty": n})
                        for n in BULK_QTY_BUTTONS
                        if n != out.get("qty")] + specs
                else:
                    specs = [(
                        f"Confirm x{out.get('qty', 1)} "
                        f"₦{int(out.get('total_ngn') or 0):,}",
                        "quick_buy",
                        {"item": out["item"],
                         "qty": int(out.get("qty") or 1),
                         "amount": int(out.get("total_ngn")
                                       or 0)})] + [
                        (f"x{n} ₦{unit * n:,}", "shop_quote",
                         {"item": out["item"], "qty": n})
                        for n in BULK_QTY_BUTTONS
                        if n != out.get("qty")] + specs
            if action == "shops":
                specs = [(f"{r['name']} ({r['items']})",
                          "browse", {"kind": r["shop"]})
                         for r in out.get("rows", [])[:8]]
                if out.get("has_more"):
                    specs = [("More shops", "shops",
                              {"page": int(out.get("page", 1)) + 1,
                               "limit": int(out.get("limit", 20)),
                               "query": out.get("query", "")})] \
                        + specs
            if action == "browse":
                specs = []
                if out.get("has_more"):
                    specs.append(("Next page", "browse", {
                        "kind": "" if out.get("shop") == "all"
                        else out.get("shop", ""),
                        "query": out.get("query", ""),
                        "sort": out.get("sort", "name"),
                        "page": int(out.get("page", 1)) + 1,
                        "limit": int(out.get("limit", 20))}))
                priced = [r for r in out.get("rows", [])
                          if r["id"].startswith("shop:")]
                if priced:
                    cheap = min(priced, key=lambda r: (
                        r["price_ngn"], r["slug"]))
                    specs.append((
                        f"Quote {cheap['slug']} "
                        f"₦{cheap['price_ngn']:,}", "shop_quote",
                        {"item": cheap["slug"], "qty": 1}))
                specs += [("Shops", "shops", {}),
                          ("Balance", "balance", {})]
            if action == "units" and out.get("rows"):
                live = [r for r in out["rows"]
                        if r.get("max_qty")]
                # Confirm-relevant first (WhatsApp cap 3):
                # cheapest trainall, cheapest hireall, then rest.
                live.sort(key=lambda r: (
                    0 if r["kind"] == "train" else 1,
                    r["unit_price_ngn"]))
                first = []
                for kind_want in ("train", "hire"):
                    hit = next((r for r in live
                                if r["kind"] == kind_want), None)
                    if hit:
                        first.append(hit)
                ordered = first + [r for r in live
                                   if r not in first]
                specs = [(
                    f"{'Train' if r['kind'] == 'train' else 'Hire'}"
                    f" all {r['unit']} x{r['max_qty']} "
                    f"₦{r['total_ngn']:,}",
                    r["kind"] + "all",
                    {"item": r["unit"], "qty": r["max_qty"],
                     "amount": r["total_ngn"]})
                    for r in ordered] + specs
            if action == "unit_quote" and out.get("unit"):
                verb = out.get("kind") or "train"
                specs = []
                if out.get("qty"):
                    specs.append((
                        f"Confirm {verb} x{out['qty']} "
                        f"₦{int(out.get('total_ngn') or 0):,}",
                        verb + "all" if out.get("qty")
                        == out.get("max_qty") else verb,
                        {"item": out["unit"],
                         "qty": int(out["qty"]),
                         "amount": int(out.get("total_ngn")
                                       or 0)}))
                if out.get("max_qty") and out.get("qty") \
                        != out.get("max_qty"):
                    specs.append((
                        f"{verb.title()} all x{out['max_qty']} "
                        f"₦{int(out.get('max_total_ngn') or 0):,}",
                        verb + "all",
                        {"item": out["unit"],
                         "qty": int(out["max_qty"]),
                         "amount": int(out.get(
                             "max_total_ngn") or 0)}))
                specs = specs + list(_UX_NEXT.get(
                    "unit_quote", []))
            if action == "armoury":
                specs = []
                if out.get("captive"):
                    specs.append(("Captives / ransom",
                                  "captives", {}))
                mech_live = [r for r in out.get("mech_rows", [])
                             if r.get("max_qty")]
                if mech_live:
                    r0 = min(mech_live,
                             key=lambda r: r["unit_price_ngn"])
                    specs.append((
                        f"Train all {r0['unit']} "
                        f"x{r0['max_qty']} "
                        f"₦{r0['total_ngn']:,}",
                        "trainall",
                        {"item": r0["unit"],
                         "qty": r0["max_qty"],
                         "amount": r0["total_ngn"]}))
                veh_live = [r for r in
                            out.get("vehicle_rows", [])
                            if r.get("max_qty")]
                if veh_live:
                    v0 = min(veh_live,
                             key=lambda r: r["unit_price_ngn"])
                    specs.append((
                        f"Buy {v0['unit']} x1 "
                        f"₦{v0['unit_price_ngn']:,}",
                        "vehicle_buy",
                        {"item": v0["unit"], "qty": 1,
                         "amount": v0["unit_price_ngn"]}))
                nxt_a = (out.get("awakening") or {}).get("next")
                if nxt_a and (out.get("awakening") or {}).get(
                        "army_power", 0) >= \
                        nxt_a["army_power_req"]:
                    specs.append((
                        f"Awaken {nxt_a['tier']} "
                        f"₦{nxt_a['cost_ngn']:,}", "awaken",
                        {"item": nxt_a["tier"],
                         "amount": nxt_a["cost_ngn"]}))
                specs += [("Vehicles", "vehicles", {}),
                          ("Movement", "movement", {}),
                          ("Awakening", "awakening", {}),
                          ("Units", "units", {})]
            if action == "vehicles" and out.get("rows"):
                live_v = [r for r in out["rows"]
                          if r.get("max_qty")]
                specs = []
                if live_v:
                    v0 = min(live_v,
                             key=lambda r: r["unit_price_ngn"])
                    specs.append((
                        f"Buy {v0['unit']} x1 "
                        f"₦{v0['unit_price_ngn']:,}",
                        "vehicle_buy",
                        {"item": v0["unit"], "qty": 1,
                         "amount": v0["unit_price_ngn"]}))
                    specs.append((
                        f"Buy all {v0['unit']} x{v0['max_qty']} "
                        f"₦{v0['total_ngn']:,}",
                        "vehicle_buy",
                        {"item": v0["unit"],
                         "qty": v0["max_qty"],
                         "amount": v0["total_ngn"]}))
                specs += [("Armoury", "armoury", {}),
                          ("Movement", "movement", {})]
            if action == "movement" and out.get(
                    "destinations"):
                d0 = out["destinations"][0]
                specs = [(
                    f"Move {d0['country']} "
                    f"₦{d0['fare_ngn']:,} "
                    f"({d0['travel_minutes']}m)", "move",
                    {"country": d0["country"],
                     "amount": d0["fare_ngn"]}),
                    ("Armoury", "armoury", {}),
                    ("Land", "land", {})]
            if action == "awakening":
                specs = []
                nxt_a = out.get("next")
                if nxt_a and out.get("army_power", 0) >= \
                        nxt_a["army_power_req"]:
                    specs.append((
                        f"Awaken {nxt_a['tier']} "
                        f"₦{nxt_a['cost_ngn']:,}", "awaken",
                        {"item": nxt_a["tier"],
                         "amount": nxt_a["cost_ngn"]}))
                specs += [("Armoury", "armoury", {}),
                          ("Units", "units", {})]
            if action == "captives":
                specs = []
                if out.get("captivity"):
                    specs.append((
                        f"Pay ransom "
                        f"₦{out['captivity']['ransom_ngn']:,}",
                        "ransom_pay",
                        {"amount":
                             out["captivity"]["ransom_ngn"]}))
                    specs.append((
                        f"Escape ₦{ESCAPE_COST_NGN:,}",
                        "escape", {}))
                if out.get("holding"):
                    specs.append(("Release captive",
                                  "release", {}))
                specs += [("Armoury", "armoury", {}),
                          ("Balance", "balance", {})]
            if action == "rewards" and out.get("rows"):
                live_r = [r for r in out["rows"]
                          if r.get("claimable") and r.get(
                              "action") in (
                              "daily_claim", "reward_claim",
                              "decoration_claim",
                              "business_collect",
                              "petroleum_collect")]
                specs = [(
                    f"{r['kind']} ₦{int(r['amount_ngn']):,}"
                    if r["amount_ngn"] else
                    f"Claim {r['kind']}",
                    r["action"], dict(r["params"]))
                    for r in live_r] + specs
            if action == "daily" and out.get("claimable"):
                specs = [(f"Claim daily "
                          f"₦{int(out['amount_ngn']):,} "
                          f"(streak {out['next_streak']})",
                          "daily_claim", {})] + specs
            if action == "hunt" and out.get("rows"):
                z0 = out["rows"][0]
                specs = [(f"Hunt {z0['item']} "
                          f"₦{int(z0['cost_ngn']):,}",
                          "hunt_go", {"item": z0["item"]})] + specs
            if action == "business":
                specs = []
                if int(out.get("accrued_ngn") or 0) >= 100:
                    specs.append((
                        f"Collect ₦{int(out['accrued_ngn']):,}",
                        "business_collect", {}))
                cheap_b = min(out.get("rows") or [{}],
                              key=lambda r: r.get("price_ngn", 0))
                if cheap_b:
                    specs.append((
                        f"Buy {cheap_b['item']} "
                        f"₦{int(cheap_b['price_ngn']):,}",
                        "business_buy",
                        {"item": cheap_b["item"], "qty": 1,
                         "amount": int(cheap_b["price_ngn"])}))
                specs += list(_UX_NEXT.get("business", []))
            if action == "decorations" and out.get(
                    "unclaimed_eligible"):
                specs = [(f"Claim {out['unclaimed_eligible']} "
                          "decorations", "decoration_claim",
                          {"item": "all"})] + specs
            if action == "petroleum":
                specs = []
                if int(out.get("accrued_ngn") or 0) >= 100:
                    specs.append((
                        f"Collect oil "
                        f"₦{int(out['accrued_ngn']):,}",
                        "petroleum_collect", {}))
                owned_land = out.get("owned_land") or []
                if owned_land:
                    specs.append((
                        f"Drill {owned_land[0]} "
                        f"₦{int(out['drill_cost_ngn']):,} "
                        f"({out['wet_pct']}% wet)",
                        "petroleum_drill",
                        {"country": owned_land[0],
                         "amount": int(out["drill_cost_ngn"])}))
                specs += list(_UX_NEXT.get("petroleum", []))
            if action == "rebalance" and out.get("ready"):
                specs = [(f"Rebalance index "
                          f"{out['inflation_index']}",
                          "rebalance_apply",
                          {"amount": int(out["confirm_amount"])})] \
                    + specs
            if action in ("catalog", "market", "history",
                          "shop", "land", "clans",
                          "leaderboard", "ranked_board",
                          "season_board", "clan_board",
                          "wars", "tournaments", "alliances",
                          "duels", "suggestions", "units",
                          "vehicles", "armoury", "movement",
                          "rewards", "next_actions",
                          "alliance_board", "war_board",
                          "ranked") \
                    and out.get("has_more"):
                _np = {"page": int(out.get("page", 1)) + 1,
                       "limit": int(out.get("limit", 20)),
                       "query": out.get("query", "")}
                _kind = out.get("kind") or (
                    out.get("category")
                    if out.get("category") not in (None, "all")
                    else "")
                if _kind:
                    _np["kind"] = _kind
                if out.get("resolved_clan"):
                    _np["clan"] = out["resolved_clan"]
                if action == "units" and out.get("kind"):
                    _np["kind"] = out["kind"]
                if action in ("catalog", "market",
                              "history"):
                    specs = [("Next page", action,
                              _np)] + specs
                elif action in ("units", "vehicles",
                                "armoury", "movement",
                                "rewards", "next_actions",
                                "alliance_board",
                                "war_board", "ranked"):
                    # Within the WhatsApp 3-button cap:
                    # confirm-relevant first, Next second.
                    specs = (specs[:1]
                             + [("Next page", action, _np)]
                             + specs[1:])
                else:
                    specs = specs + [("Next page",
                                      action, _np)]
            if action == "quote" and out.get("symbol"):
                specs = [(f"Buy {out['symbol']}", "buy",
                          {"symbol": out["symbol"]})] + specs
        else:
            specs = list(_UX_RECOVERY.get(
                str(out.get("error_kind") or ""),
                [("Help", "help", {}),
                 ("Balance", "balance", {})]))
            fq = out.get("fresh_quote") or {}
            if fq.get("qty"):
                # Fill-cap / stale / quote-required: one tap
                # confirms the TRUE max at the TRUE total —
                # no retyping quantity, never a silent partial.
                if fq.get("unit"):
                    verb = fq.get("kind") or "train"
                    specs = [(
                        f"Confirm {verb} x{fq['qty']} "
                        f"₦{int(fq.get('total_ngn') or 0):,}",
                        verb + "all" if fq.get("qty")
                        == fq.get("max_qty") else verb,
                        {"item": fq["unit"],
                         "qty": int(fq["qty"]),
                         "amount": int(fq.get("total_ngn")
                                       or 0)})] + specs
                elif fq.get("item"):
                    specs = [(
                        f"Confirm x{fq['qty']} "
                        f"₦{int(fq.get('total_ngn') or 0):,}",
                        "quick_buy",
                        {"item": fq["item"],
                         "qty": int(fq["qty"]),
                         "amount": int(fq.get("total_ngn")
                                       or 0)})] + specs
            fq2 = out.get("fresh_quote") or {}
            if not ok and fq2.get("total_ngn") and \
                    action in ("vehicle_buy", "awaken", "move",
                               "ransom_pay", "business_buy", "upgrade",
                    "petroleum_drill", "rebalance_apply"):
                label2 = {
                    "vehicle_buy": "Confirm vehicle",
                    "awaken": "Confirm awaken",
                    "move": "Confirm move",
                    "ransom_pay": "Pay ransom",
                    "business_buy": "Confirm business",
                    "upgrade": "Confirm upgrade",
                    "petroleum_drill": "Confirm drill",
                    "rebalance_apply": "Confirm rebalance"}[action]
                params2 = {"amount": int(fq2["total_ngn"])}
                if action == "vehicle_buy":
                    params2["item"] = out.get("item") or \
                        fq2.get("unit", "")
                    params2["qty"] = int(fq2.get("qty") or 1)
                if action == "move":
                    params2["country"] = fq2.get("to", "")
                if action == "awaken":
                    params2["item"] = fq2.get("tier", "")
                if action == "ransom_pay" and fq2.get("captive"):
                    params2["target"] = fq2["captive"]
                if action in ("business_buy", "upgrade"):
                    params2["item"] = fq2.get("item", "")
                    params2["qty"] = int(fq2.get("qty") or 1)
                    if fq2.get("kind"):
                        params2["kind"] = fq2["kind"]
                if action == "petroleum_drill":
                    params2["country"] = fq2.get("item", "")
                specs = [(f"{label2} "
                          f"₦{int(fq2['total_ngn']):,}",
                          action, params2)] + specs
            fq = out.get("fill_quote") or {}
            if out.get("error_kind") == "qty_above_cap" and \
                    int(out.get("fill_qty") or 0) > 0 and fq:
                # One tap fills the empty slots at the quoted
                # total — no retyping the quantity. Unaffordable
                # or over order cap routes to the quote card,
                # never a charge the card did not show.
                fill = int(out["fill_qty"])
                total = int(fq.get("total_ngn") or 0)
                empty = int(out.get("empty_slots") or fill)
                label = (f"Fill cap x{fill}" if fill >= empty
                         else f"Fill x{fill} toward cap "
                              f"({empty - fill} slots remain)")
                if fq.get("affordable") is False or \
                        total > MAX_ORDER_NGN:
                    specs = [(f"{label} quote "
                              f"\u20a6{total:,}",
                              "shop_quote",
                              {"item": out["item"],
                               "qty": fill})] + specs
                else:
                    specs = [(f"{label} \u20a6{total:,}",
                              "quick_buy",
                              {"item": out["item"],
                               "qty": fill, "amount": total,
                               "fill_slots": empty})] + specs
    prefs = _settings_of({"settings": settings}
                         if isinstance(settings, dict) else {})
    cap = UX_SURFACES[surface] if prefs["ux_buttons"] else 0
    buttons = []
    _buttons_refused_count = 0
    for label, act, params in specs:
        if len(buttons) >= cap:
            break
        _b = _ux_button(label, act, params, actor=who,
                        scope=scope, now=now)
        if _b is None:
            _buttons_refused_count += 1
        else:
            buttons.append(_b)
    lines = [_redact_secret_text(ln) for ln in lines]
    feedback = ({**instant_feedback(action),
                 "final_state": state}
                if prefs["instant_feedback"] else
                {"ack_text": "", "state": state,
                 "action": action, "fake_success": False,
                 "host_must_send_ack_first": False,
                 "final_state": state,
                 "instant_feedback_off_by_user": True})
    return {
        "surface": surface, "scope": scope, "action": action,
        "state": state,
        "feedback": feedback,
        "title": lines[0] if lines else "",
        "lines": lines,
        "buttons": buttons,
        "buttons_refused_count":
            _buttons_refused_count,
        "numbered_fallback": [
            f"{i + 1}. {_redact_secret_text(label)}"
            for i, (label, _a, _p)
            in enumerate(specs[:max(cap, 3)])] if cap == 0 else [],
        "lines_total": _lines_total or len(lines),
        "lines_shown": len(lines),
        "lines_below_fold": _lines_below,
        "clan_rows_below_fold": _clan_below_fold,
        "quote_context": (_ux_quote(quote, actor=who, scope=scope)
                          if prefs["quote_context"] else
                          {"state": "off_by_user",
                           "text": ""} if quote else None),
        "receipt_hash": _redact_secret_text(out["receipt_hash"]) if type(out.get("receipt_hash")) is str else out.get("receipt_hash"),
        "real_money": False,
        "live": False,
        "host_wiring_owed": "ack/buttons/quote send on "
                            "WhatsApp/Telegram host",
    }



UX_TAP_CLAIM_TTL_S = 120


def _finite_ts(v):
    """Float timestamp or None: NaN/inf/bool/string refuse.

    Python json round-trips NaN, and every NaN comparison is
    False, so an unvalidated NaN timestamp is immortal
    pending, never-expiring link code, or a crash on int().
    Every timestamp gate validates through here."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _ux_chat_key(chat_key):
    """Canonical host chat key; '' when unprovable.

    Whitespace/control/format characters or an over-long key
    never bind a card: an empty key used to register buttons
    with host_chat='' that no tap could ever match (or, with
    an empty tap key, any chat could tap). Fail closed.
    """
    if not isinstance(chat_key, str):
        return ""
    key = chat_key
    if not key or key != key.strip() or len(key) > 256             or any(ord(c) < 33 or ord(c) == 127
                   or unicodedata.category(c) == "Cf"
                   for c in key):
        return ""
    return key


def _ux_claim_fresh(entry, now):
    """Fresh iff claimed_at is finite, sane, within TTL+skew.

    A claim stamped by a clock up to UX_CLOCK_SKEW_S ahead or
    behind this one is still a live claim, not a crashed one:
    reclaiming it would double-execute beside the heartbeat.
    Garbage/NaN/beyond-skew-future claims are reclaimable,
    never a permanent wedge (store-write attacker only)."""
    raw = entry.get("tap_claimed_at")
    if isinstance(raw, bool):
        return False
    try:
        claimed = float(raw)
    except (TypeError, ValueError):
        return False
    return (math.isfinite(claimed) and claimed > 0
            and claimed <= now + UX_CLOCK_SKEW_S
            and now - claimed < UX_TAP_CLAIM_TTL_S
            + UX_CLOCK_SKEW_S)



def _ux_button_actor(entry):
    """Canon actor of a button entry; '' if unprovable."""
    if not isinstance(entry, dict):
        return ""
    payload = entry.get("payload")
    if not isinstance(payload, dict):
        return ""
    return _canon(str(payload.get("actor") or ""))


def _ux_reg(state):
    reg = state.get("ux_buttons", {})
    return reg if isinstance(reg, dict) else {}


def _ux_fresh_tapping_for(state, keys):
    """True iff ANY tap claim is in flight for keys.

    Link redeem/unlink delete the actor's buttons; deleting a
    `tapping` entry mid-execution orphans the tap's release
    and lets identity change under a running action. Age does
    not prove death: a live tap heartbeats its claim (below),
    but flock queueing can starve the heartbeat past the TTL
    while the inner action still runs. So any tapping entry
    blocks the identity change; the named escape for a truly
    crashed claim is host ux_deactivate once stale, then
    retry the link.
    """
    return any(
        isinstance(v, dict) and v.get("state") == "tapping"
        and _ux_button_actor(v) in keys
        for v in _ux_reg(state).values())


def _ux_tap_heartbeat(store_path, bid, nonce, stop,
                      interval=10.0):
    """Extend a live tap claim so stale means crashed.

    Runs beside execution (which holds neither lock); each
    beat re-reads under both locks and only extends its own
    nonce. Failure is silent: the any-age link guard and
    op_id=bid exactly-once still hold without it.
    """
    path = _store_path(store_path)
    while not stop.wait(interval):
        try:
            with _thread_lock(), _store_lock(path):
                state = _load(path)
                entry = _ux_reg(state).get(bid)
                if not isinstance(entry, dict) or entry.get(
                        "state") != "tapping" or entry.get(
                        "tap_claim_nonce") != nonce:
                    return
                entry["tap_claimed_at"] = int(_now())
                _save(path, state)
        except Exception:
            pass

def _ux_tap_claim(store_path, bid, payload, *, bound="",
                  tapper="", params_player="",
                  chat_key=None):
    """Atomically claim an ACTIVE button for one tap.

    Linearization point vs ux_deactivate: both take _LOCK +
    the interprocess store flock and re-read state inside.
    Whichever lands first wins — deactivate-first refuses the
    tap, claim-first makes deactivate refuse that id while
    the tap executes. The claim is a state (tapping), not a
    held flock, so the executed action can re-take the store
    lock without deadlock. A crashed tap's claim goes stale
    after UX_TAP_CLAIM_TTL_S and may be reclaimed or
    deactivated; write exactly-once still rides op_id=bid.
    Returns (nonce, '') or (None, reason).
    """
    import secrets as _secrets
    path = _store_path(store_path)
    nonce = _secrets.token_hex(8)
    now = _now()
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return None, "corrupt"
        entry = (state.get("ux_buttons", {}) or {}).get(bid)
        if not isinstance(entry, dict) or entry.get(
                "payload") != payload:
            return None, "not_active"
        if not isinstance(entry.get("host_chat"), str) \
                or not entry.get("host_chat"):
            # Empty-chat legacy registration: retired on
            # every door, direct payload tap included.
            return None, "not_active"
        # Authoritative bound checks, revalidated HERE under
        # both locks on the same snapshot that claims: the
        # tap/plan pre-checks read a snapshot that a link or
        # unlink in another process can invalidate before the
        # claim lands (alias pre-flock race). Once claimed,
        # link/unlink refuse while any tapping entry exists,
        # so identity cannot change under the execution.
        if chat_key is not None and entry.get(
                "host_chat") != _ux_chat_key(chat_key):
            return None, "wrong_chat"
        if bound or tapper or params_player:
            if not bound or not tapper or _alias_resolved(
                    store_path, bound, state) \
                    != _alias_resolved(
                        store_path, tapper, state):
                return None, "actor_mismatch"
            if params_player and _alias_resolved(
                    store_path, params_player, state) \
                    != _alias_resolved(
                        store_path, bound, state):
                return None, "actor_mismatch"
        if entry.get("state") == "tapping":
            if _ux_claim_fresh(entry, now):
                return None, "in_progress"
            # Stale/garbage claim (crashed tap): reclaim.
        elif entry.get("state") != "active":
            return None, "not_active"
        entry["state"] = "tapping"
        entry["tap_claimed_at"] = int(now)
        entry["tap_claim_nonce"] = nonce
        _save(path, state)
    return nonce, ""


def _ux_tap_release(store_path, bid, nonce):
    """Restore active iff our claim still owns the entry.

    Never raises: a release failure must not mask a
    committed execution; the claim goes stale and is
    reclaimed/deactivated after the TTL (named)."""
    try:
        _ux_tap_release_inner(store_path, bid, nonce)
        return True
    except Exception:
        return False


def _ux_tap_release_inner(store_path, bid, nonce):
    path = _store_path(store_path)
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return
        entry = (state.get("ux_buttons", {}) or {}).get(bid)
        if isinstance(entry, dict) and entry.get(
                "state") == "tapping" and entry.get(
                "tap_claim_nonce") == nonce:
            entry["state"] = "active"
            entry.pop("tap_claimed_at", None)
            entry.pop("tap_claim_nonce", None)
            _save(path, state)


def _ux_tap(player, actor, query, kind, op_id, store_path,
            fetcher, chat_key=None):
    """Button tap: untrusted payload, revalidated server-side."""
    try:
        payload = json.loads(str(query or ""))
    except (TypeError, ValueError):
        return _err("bad_input", "button payload unreadable \u2014 "
                    "tap a fresh card")
    if not isinstance(payload, dict) or set(payload) - {
            "id", "action", "params", "actor", "scope",
            "issued_at", "expires_at", "nonce"}:
        return _err("bad_input", "button payload refused \u2014 "
                    "unknown fields, tap a fresh card")
    action = str(payload.get("action") or "").strip().lower()
    params = payload.get("params")
    if action not in SEPTORCH_ACTIONS \
            or action in _UX_FORBIDDEN_BUTTON_ACTIONS \
            or not isinstance(params, dict) \
            or set(params) - _UX_PARAM_KEYS \
            or any(not isinstance(v, (str, int, float))
                   or isinstance(v, bool)
                   for v in params.values()):
        return _err("bad_input", "button payload refused \u2014 "
                    "tap a fresh card")
    if action == "close" and not (
            isinstance(params.get("item"), str)
            and params["item"]
            and params["item"].strip() == params["item"]):
        return _err("bad_input",
                    "close button must name its position "
                    "— tap a fresh card")

    _named_btn = {
        "ranked_accept": "duel-", "ranked_decline": "duel-",
        "ranked_surrender": "duel-", "ranked_settle": "duel-",
        "ranked_strike": "duel-", "war_accept": "war-",
        "war_decline": "war-", "war_cancel": "war-",
        "war_surrender": "war-", "war_settle": "war-",
        "war_strike": "war-", "war_joint_open": "war-",
        "war_joint_join": "joint-",
        "war_joint_fire": "joint-",
        "tourney_cancel": "tourney-",
        "tourney_start": "tourney-",
        "tourney_settle": "tourney-",
        "tourney_strike": "tourney-",
        "tourney_join": "tourney-"}
    if action in _named_btn and not any(
            isinstance(params.get(k), str)
            and params[k].strip().lower().startswith(
                _named_btn[action])
            and params[k].strip() == params[k]
            for k in ("item", "query")):
        # Unnamed button would act on whichever duel/war/
        # tourney is open at tap time, TTL after the card.
        return _err("bad_input",
                    f"{action} button must name its "
                    f"{_named_btn[action]}id (item/query) "
                    "— tap a fresh card")
    if action == "land_sell" and not (
            isinstance(params.get("item"), str)
            and params["item"]
            and params["item"].strip() == params["item"]
            and params["item"].strip().lower()
            .replace(" ", "-") not in COUNTRIES):
        # Country-only button would sell whichever plot
        # is first at tap time, TTL after the card.
        return _err("bad_input",
                    "land_sell button must name its plot "
                    "(item=plot id) — tap a fresh card")
    _slug_btn = {"hunt_go": set(HUNT_ZONES),
                 "assassinate": set(ASSASSIN_TIERS),
                 "decoration_claim":
                     {d[0] for d in DECORATIONS} | {"all"}}
    if action in _slug_btn and not any(
            isinstance(params.get(k), str)
            and params[k].strip() == params[k]
            and params[k].strip().lower()
            .replace(" ", "-") in _slug_btn[action]
            for k in ("item", "symbol", "query")):
        # Unnamed button would hunt/hire/claim the
        # default at tap time, TTL after the card.
        return _err("bad_input",
                    f"{action} button must name its "
                    "item — tap a fresh card")
    if _secret_query(json.dumps(payload)):
        return _err("refused",
                    "secret-shaped button refused, not echoed")
    # Registry gate + atomic claim: a payload alone never
    # executes. The id must be a registered ACTIVE entry
    # whose stored payload matches exactly — pending/
    # inactive/unregistered/crafted payloads refuse, and so
    # do legacy no-state/garbage-state entries: they predate
    # two-phase, so no host ever proved the card was
    # delivered, and read actions never expire. The claim
    # re-reads state under both locks, closing the tap-vs-
    # deactivate TOCTOU: a deactivate that lands first
    # refuses this tap; a claim that lands first makes the
    # deactivate refuse this id until release.
    _reg_state = _locked_snapshot(store_path)
    if _reg_state.get("_corrupt"):
        return _err("store_corrupt", "septorch store corrupt")
    _entry = (_reg_state.get("ux_buttons", {}) or {}).get(
        str(payload.get("id") or ""))
    if not isinstance(_entry, dict) or _entry.get(
            "payload") != payload or _entry.get(
            "state") not in ("active", "tapping"):
        return _err("refused", "this card was not delivered — "
                    "tap a fresh card, nothing charged")
    return _ux_tap_execute(player, actor, payload, action,
                           params, kind, store_path, fetcher,
                           chat_key=chat_key)


def _ux_tap_execute(player, actor, payload, action, params,
                    kind, store_path, fetcher,
                    chat_key=None):
    """Tap body; claim taken only after all validation, so
    cross-actor/dm_only/expired/tampered taps never claim
    (and never wedge) the owner's button."""
    bound = str(payload.get("actor") or "")
    tapper = actor or player
    # One locked snapshot for every bound name: separate
    # unlocked loads could resolve bound/tapper across a
    # link change in another process (torn alias read).
    # Fast path only; _ux_tap_claim revalidates authoritatively
    # under both locks at the linearization point.
    _snap = _locked_snapshot(store_path) if ":" in (
        bound + tapper + str(params.get("player") or ""))         else None
    if _snap is not None and _snap.get("_corrupt"):
        return _err("store_corrupt", "septorch store corrupt")
    if not bound or not tapper or \
            _alias_resolved(store_path, bound, _snap) \
            != _alias_resolved(store_path, tapper, _snap):
        return _err("refused", "this button is for the person "
                    "who started it")
    _pp = str(params.get("player") or "")
    if _pp and _alias_resolved(store_path, _pp, _snap) \
            != _alias_resolved(store_path, bound, _snap):
        return _err("refused", "button player does not match "
                    "the person it was issued to")
    # Privacy scope is the CURRENT host scope only: a group-issued
    # private button tapped in DM executes; a DM button tapped in
    # a group is dm_only.
    scope = "group" if "group" in str(kind or "").lower() \
        else "dm"
    if scope == "group" and action not in \
            _UX_PUBLIC_GROUP_ACTIONS and action not in (
                "quick_buy", "shop_quote", "train", "hire",
                "trainall", "hireall", "unit_quote"):
        return {"ok": True, "action": "tap", "state": "dm_only",
                "executed": False,
                "note": "private result goes to DM, "
                        "never the group card",
                "real_money": False}
    expires = _finite_ts(payload.get("expires_at"))
    if action in _WRITE_ACTIONS and expires is not None \
            and _now() > expires + UX_CLOCK_SKEW_S:
        fresh = septorch("shop" if action == "quick_buy"
                         else "units" if action in (
                             "train", "hire", "trainall",
                             "hireall")
                         else "vehicles"
                         if action == "vehicle_buy"
                         else "awakening" if action == "awaken"
                         else "movement" if action == "move"
                         else "captives" if action in (
                             "kidnap", "ransom_pay", "escape",
                             "release")
                         else "daily" if action == "daily_claim"
                         else "hunt" if action == "hunt_go"
                         else "business" if action in (
                             "business_buy", "business_collect",
                             "upgrade")
                         else "petroleum" if action in (
                             "petroleum_drill",
                             "petroleum_collect")
                         else "decorations" if action ==
                             "decoration_claim"
                         else "rewards" if action in (
                             "reward_claim", "suggest",
                             "suggestion_vote")
                         else "rebalance" if action ==
                             "rebalance_apply"
                         else "balance",
                         player=player or bound,
                         store_path=store_path, fetcher=fetcher)
        return {"ok": True, "action": "tap", "state": "expired",
                "executed": False,
                "note": "this card expired \u2014 nothing was "
                        "charged; here is the current version",
                "fresh": fresh, "real_money": False}
    # Payload integrity: id is the hash of the issued body, so a
    # tampered qty/amount/actor cannot ride a genuine button.
    body = {"action": action, "params": params,
            "actor": str(payload.get("actor") or ""),
            "scope": payload.get("scope"),
            "issued_at": payload.get("issued_at")}
    if payload.get("nonce"):
        body["nonce"] = payload["nonce"]
    expect = "uxb_" + hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()[:16]
    if payload.get("id") != expect:
        return _err("refused", "button payload tampered — "
                    "tap a fresh card, nothing charged")
    if action in _WRITE_ACTIONS:
        issued = _finite_ts(payload.get("issued_at"))
        if issued is not None \
                and issued > _now() + UX_CLOCK_SKEW_S:
            return _err("refused", "button issued in the "
                        "future — tap a fresh card, "
                        "nothing charged")
        if issued is None \
                or payload.get("expires_at") != \
                int(issued) + UX_BUTTON_TTL_S:
            return _err("refused", "button expiry tampered — "
                        "tap a fresh card, nothing charged")
    call = dict(params)
    call["player"] = bound
    call["actor"] = tapper
    if action in _WRITE_ACTIONS:
        # Exactly-once: op_id IS the button id; a caller-supplied
        # op_id can never mint a second execution.
        call["op_id"] = str(payload.get("id") or "")
    _bid = str(payload.get("id") or "")
    _nonce, _why = _ux_tap_claim(
        store_path, _bid, payload, bound=bound,
        tapper=tapper, params_player=_pp, chat_key=chat_key)
    if _nonce is None:
        if _why == "in_progress":
            return {"ok": True, "action": "tap",
                    "state": "in_progress", "executed": False,
                    "note": "that tap is already being "
                            "handled — wait for it, do not "
                            "tap a fresh card",
                    "real_money": False}
        if _why == "actor_mismatch":
            return _err("refused", "this button is for the "
                        "person who started it")
        if _why == "wrong_chat":
            return _err("refused", "this button belongs to "
                        "another chat — tap the card where "
                        "it was sent")
        if _why == "corrupt":
            return _err("store_corrupt", "septorch store "
                        "corrupt — named, not reset")
        return _err("refused", "this card was not delivered — "
                    "tap a fresh card, nothing charged")
    _stop = threading.Event()
    _beat = threading.Thread(
        target=_ux_tap_heartbeat,
        args=(store_path, _bid, _nonce, _stop), daemon=True)
    _beat.start()
    try:
        out = septorch(action, store_path=store_path,
                       fetcher=fetcher, **call)
    finally:
        _stop.set()
    # Release with reserved budget when the door budget is
    # spent (execute timeout): a wedged tapping claim must
    # not be the price of a bounded door. Failure is named
    # in the result, never swallowed.
    _tok = _DOOR_DEADLINE.set(
        time.monotonic() + min(_lock_timeout_s(), 5.0))
    try:
        _released = _ux_tap_release(store_path, _bid, _nonce)
    finally:
        _DOOR_DEADLINE.reset(_tok)
    return {"ok": bool(out.get("ok")), "action": "tap",
            **({} if _released else
               {"release_failed": True,
                "release_note": "claim wedged until TTL; "
                                "host ux_deactivate escape"}),
            "state": ("already_done" if out.get("deduped")
                      else "confirmed" if out.get("ok")
                      else "failed"),
            "executed": bool(out.get("ok"))
            and not out.get("deduped"),
            "result": out, "real_money": False}


# --- UX-envelope host consumer + identity bridge -------------------
# Consumer: ux_plan turns a ux_card envelope into ordered host
# sends (ack first, then WhatsApp interactive / Telegram inline /
# plain numbered) and registers buttons server-side by id, so the
# host callback carries only the id (Telegram callback_data cap,
# WhatsApp reply id) — never the payload. ux_tap_host resolves
# the id and delegates to _ux_tap, which revalidates actor/scope/
# expiry/integrity and executes writes exactly once (op_id=button
# id). This proves the consumer contract locally; sending on a
# live WhatsApp/Telegram host is still host work, named not faked.
# Bridge: legacy free-name record stays canonical (clan seat,
# ledger, balances untouched — no store rewrite, no merge, no
# minting). A host actor (platform:sender) becomes an alias that
# resolves to the legacy record at entry. Proof of control both
# sides: link_begin acting as the legacy player mints a hashed,
# single-use, TTL code bound to legacy+host (DM only, shown once);
# link_redeem as the host actor (host-bound by registry when a
# live turn exists) redeems it. Conflicts refuse by name:
# already-linked either side, nonempty host record. Operator
# path can still forge both sides — webhook/host verification
# remains gateway work, named in every bridge result.
LINK_CODE_TTL_S = 900
LINK_MAX_ATTEMPTS = 5
_LINK_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _resolve_alias(state, name):
    links = state.get("identity_links", {}) or {}
    if not isinstance(links, dict):
        return _canon(str(name or ""))
    key = _canon(str(name or ""))
    seen = set()
    while key in links and key not in seen:
        seen.add(key)
        link = links[key]
        if not isinstance(link, dict) or not isinstance(
                link.get("canonical"), str)                 or not link["canonical"]:
            break  # malformed link: fail closed, never crash
        key = link["canonical"]
    return key


def _locked_snapshot(store_path):
    """State read under the interprocess flock only.

    Pre-checks (tap registry gate, tap-host entry, plan bound
    names, stateless alias resolution) must not read torn
    state across another process's link/unlink/save: an
    unlocked _load can observe a half-replaced store or
    resolve two names across an identity change. The snapshot
    is still only a fast path where a later linearization
    point exists (tap claim, plan registration); those
    revalidate on their own in-flock snapshot. If this thread
    already holds the store flock, load directly — flock on a
    second fd would self-deadlock.
    """
    path = _store_path(store_path)
    held = getattr(_HELD_LOCKS, "stack", [])
    for lp, dev, ino, _mode in held:
        if lp == str(path) + ".lock":
            try:
                st = Path(lp).stat()
            except OSError:
                st = None
            if st is not None and (st.st_dev, st.st_ino)                     == (dev, ino):
                return _load(path)
            # Orphan entry (lock replaced mid-hold): keep
            # scanning — a later live entry still shortcuts;
            # only with no live entry do we queue below
            # instead of reading unlocked.
    # Writer preference (in-process): defer new snapshots
    # while a writer queues for EX, bounded by the door
    # budget, so reader streams cannot starve writers.
    while _WRITERS_WAITING[0] > 0:
        remaining = _remaining_s()
        if remaining <= 0:
            raise _StorePathError(
                "store_lock_timeout: writer queued ahead "
                "of snapshot — retry, nothing charged")
        time.sleep(min(0.004 + random.random() * 0.008,
                       remaining))
    # Flock only, never _LOCK: writers hold the flock for
    # every RMW, and holding the global thread lock while
    # queued on flock wedged every other door in-process
    # (even other stores) behind one hung holder. LOCK_SH:
    # snapshots coexist with each other and wait out any
    # writer, so the load never observes a mid-RMW store;
    # the SH hold spans exactly one _load.
    with _store_lock(path, shared=True):
        return _load(path)


def _store_err(exc):
    """Named store refusal as an err dict, never a raise.

    Host doors (ux_host_plan/ux_activation) and the septorch
    dispatch wrapper map _StorePathError here: direct host
    callers previously got raises from lock/save (planted lock
    symlink, hardlinked store, lock lost mid-hold) instead of
    the err-dict contract every other door returns, and
    send_ux_card crashed instead of plain-fallback sending.
    Kind is closed-vocab; anything unrecognised collapses to
    store_refused, message preserved.
    """
    msg = str(exc)
    kind = msg.split(":", 1)[0].strip()
    if kind not in ("store_path_unresolvable",
                    "store_lock_unavailable",
                    "store_lock_refused", "store_lock_lost",
                    "store_lock_timeout",
                    "store_lock_timeout_invalid",
                    "store_hardlinked", "store_refused"):
        kind = "store_refused"
    out = {**_err(kind, msg), "live": False}
    if kind == "store_lock_timeout":
        out["retryable"] = True
    return out


def _alias_resolved(store_path, name, state=None):
    """Canonical record for a (possibly linked host) name.

    UX doors return before the main alias-resolution block, so
    they resolve here: a linked ``platform:sender`` actor taps a
    card issued to the legacy record (and vice versa) instead of
    refusing as cross-actor. Unlinked names pass through canon.
    Stateless calls read a locked snapshot; callers checking
    several names pass one snapshot so they resolve together.
    """
    if not name:
        return ""
    if state is None:
        if ":" not in str(name):
            # Links are keyed by host actor (platform:sender);
            # a legacy name never resolves elsewhere, so no
            # store read (and no flock) is needed.
            return _canon(str(name))
        try:
            state = _locked_snapshot(store_path)
        except _StorePathError:
            raise  # timeout is a named refusal, not "unlinked"
        except Exception:
            return _canon(str(name))
    if state.get("_corrupt"):
        return _canon(str(name))
    return _resolve_alias(state, name)


def _pristine(p):
    return (isinstance(p, dict)
            and p.get("wallet_kobo") == STARTING_NGN * 100
            and not p.get("bank_kobo") and not p.get("safe_kobo")
            and not p.get("depot_kobo") and not p.get("clan")
            and not p.get("positions") and not p.get("holdings")
            and not p.get("land") and not p.get("inventory")
            and not p.get("army") and not p.get("tickets")
            and not p.get("season_points"))


def _link_begin(player, actor, target, scope, op_id, store_path):
    if scope == "group":
        return _err("refused", "link codes are DM-only — "
                    "never mint in a group")
    legacy = _player(player)
    if isinstance(legacy, dict):
        return legacy
    host = _player(target)
    if isinstance(host, dict) or ":" not in str(host):
        return _err("bad_input", "target must be the host actor "
                    "platform:sender to link")
    if not actor or _canon(actor) != _canon(legacy):
        return _err("refused", "actor must act as legacy "
                    "player — impersonation refused")
    if ":" in str(legacy):
        return _err("bad_input", "legacy player must be a "
                    "free name, not platform:sender — chained "
                    "platform-shaped legacies refuse")
    lk, hk = _canon(legacy), _canon(host)
    if lk == hk:
        return _err("bad_input", "legacy and host are the same key")
    path = _store_path(store_path)
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt", "septorch store corrupt")
        if lk not in state["players"]:
            return _err("not_joined", "legacy player has not joined")
        links = state.setdefault("identity_links", {})
        if hk in links or any(v.get("canonical") == lk
                              for v in links.values()):
            return _err("conflict", "already linked — unlink "
                        "first, never silently re-point")
        if hk in state["players"] and not _pristine(
                state["players"][hk]):
            return _err("conflict", "host record is nonempty — "
                        "merge refused by name, nothing summed "
                        "or discarded")
        import secrets as _secrets
        raw = "".join(_secrets.choice(_LINK_ALPHABET)
                      for _ in range(8))
        code = raw[:4] + "-" + raw[4:]
        salt = _secrets.token_hex(8)
        digest = hashlib.sha256(
            f"{salt}|{lk}|{hk}|{raw}".encode()).hexdigest()
        _prior = (state.get("link_challenges", {}) or {}).get(
            f"{lk}|{hk}") or {}
        _prior_exp = _finite_ts(_prior.get("expires_at"))
        _attempts = int(_prior.get("attempts") or 0) \
            if _prior_exp is None \
            or _now() <= _prior_exp + LINK_CLOCK_SKEW_S \
            else 0
        if _attempts >= LINK_MAX_ATTEMPTS:
            return _err("refused", "link attempts capped for "
                        "this pair — wait for the challenge "
                        "window to expire; re-minting does not "
                        "reset the cap")
        state.setdefault("link_challenges", {})[f"{lk}|{hk}"] = {
            "salt": salt, "hash": digest,
            "expires_at": _now() + LINK_CODE_TTL_S,
            "attempts": _attempts,
            "mints": int(_prior.get("mints") or 0) + 1}
        _save(path, state)
    return {"ok": True, "action": "link_begin", "code": code,
            "legacy": legacy, "host": host,
            "expires_in_s": LINK_CODE_TTL_S,
            "note": "shown once, DM only; redeem as the host "
                    "actor with action=link_redeem "
                    "target=<legacy> query=<code>; stored hashed, "
                    "single-use; operator path can forge both "
                    "sides until gateway verification lands",
            "real_money": False}


def _link_redeem(player, actor, target, query, scope, op_id,
                 store_path):
    if scope == "group":
        return _err("refused", "link redeem is DM-only")
    host = _player(player)
    if isinstance(host, dict) or ":" not in str(host):
        return _err("bad_input", "player must be the host actor "
                    "platform:sender")
    if not actor or _canon(actor) != _canon(host):
        return _err("refused", "redeem must act as the host "
                    "actor itself — proof of control")
    legacy = _player(target)
    if isinstance(legacy, dict):
        return legacy
    lk, hk = _canon(legacy), _canon(host)
    raw = re.sub(r"[^A-Z0-9]", "", str(query or "").upper())
    path = _store_path(store_path)
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt", "septorch store corrupt")
        scoped = f"{lk}|link_redeem|{op_id}" if op_id else ""
        scoped_new = (f"{len(lk)}:{lk}|link_redeem|{op_id}"
                      if op_id else "")
        links = state.setdefault("identity_links", {})
        if scoped and (scoped in state["ops"] or
                       scoped_new in state["ops"]) and \
                (links.get(hk) or {}).get("canonical") == lk:
            # Dedupe only while the replayed link+stamp state
            # still holds; after unlink/relink it is not a
            # replay, it falls through to the live checks.
            return {"ok": True, "action": "link_redeem",
                    "deduped": True, "canonical": legacy,
                    "alias": host,
                    "registry_canonical":
                        links[hk].get("registry_canonical", ""),
                    "real_money": False}
        if hk in links:
            return _err("conflict", "host actor already linked")
        if any(v.get("canonical") == lk for v in links.values()):
            return _err("conflict", "legacy record already linked")
        if _ux_fresh_tapping_for(state, (lk, hk)):
            return _err("conflict", "a card tap is in flight "
                        "for this identity — retry link in a "
                        "moment (stale claim: host-deactivate "
                        "the card first), code not consumed")
        if lk not in state["players"]:
            return _err("not_joined", "legacy player has not joined")
        if hk in state["players"] and not _pristine(
                state["players"][hk]):
            return _err("conflict", "host record is nonempty — "
                        "merge refused by name")
        chal = (state.get("link_challenges", {}) or {}).get(
            f"{lk}|{hk}")
        if not chal:
            return _err("refused", "no live link challenge — "
                        "begin again from the legacy player")
        _chal_exp = _finite_ts(chal.get("expires_at"))
        if _chal_exp is None:
            # Garbage expiry never immortalizes the code and
            # never resets the attempt cap: tombstone it.
            chal["hash"] = ""
            chal["expires_at"] = _now() + LINK_CODE_TTL_S
            _save(path, state)
            return _err("refused", "link code expired — begin again")
        if _now() > _chal_exp + LINK_CLOCK_SKEW_S:
            del state["link_challenges"][f"{lk}|{hk}"]
            _save(path, state)
            return _err("refused", "link code expired — begin again")
        digest = hashlib.sha256(
            f"{chal['salt']}|{lk}|{hk}|{raw}".encode()).hexdigest()
        import hmac as _hmac
        if not _hmac.compare_digest(digest, chal.get("hash", "")):
            chal["attempts"] = int(chal.get("attempts") or 0) + 1
            if chal["attempts"] >= LINK_MAX_ATTEMPTS:
                chal["hash"] = ""  # tombstone: cap survives
                # re-mint until the window expires
            _save(path, state)
            return _err("refused", "link code refused — "
                        "attempts capped, code not echoed")
        _stamp = _host_stamp(host)
        if _stamp.get("ambiguous"):
            return _err("conflict",
                        "registry_identity_conflict — host "
                        "surface spellings resolve to two "
                        "registry persons; nothing linked")
        _m = _stamp.get("registry_canonical") or ""
        _tomb = next((_tlk for _tm, _tlk in
                      (state.get("stamp_tombstones")
                       or {}).items()
                      if _live_registry_canonical(
                          _REGISTRY, _tm) == _m), "")
        if _m and _tomb and _tomb != lk:
            return _err("conflict",
                        "registry_identity_conflict — this "
                        "registry person was unlinked from "
                        "another legacy record; stamp "
                        "transplant refused")
        if _m and any(_live_stamp(v) == _m
                      for v in links.values()
                      if isinstance(v, dict)):
            return _err("conflict",
                        "registry_identity_conflict — this "
                        "registry person is already linked to "
                        "another legacy record; nothing linked")
        del state["link_challenges"][f"{lk}|{hk}"]
        links[hk] = {"canonical": lk, "proof": "operator_attested_code",
                     "linked_at": _iso(_now())}
        if _m:
            links[hk]["registry_canonical"] = _m
            links[hk]["registry_basis"] = \
                _stamp["registry_basis"]
            links[hk]["registry_surface_platform"] = \
                _stamp["registry_surface_platform"]
        if hk in state["players"]:
            state["players"][hk]["linked_alias_of"] = lk
        for _bid in [k for k, v in
                     _ux_reg(state).items()
                     if _ux_button_actor(v) in (lk, hk)]:
            del state["ux_buttons"][_bid]
        rec = _receipt(state, lk, "link_redeem",
                       {"alias_platform": hk.split(":", 1)[0],
                        "proof": "operator_attested_code"}, op_id)
        links[hk]["linked_ledger_len"] = len(state["ledger"])
        _save(path, state)
    return {"ok": True, "action": "link_redeem",
            "canonical": legacy, "alias": host, **rec,
            "registry_canonical": _m,
            "bridge_basis": "registry_m" if _m
            else "operator_attested",
            "trust_root": "operator-attested (legacy free-name "
                    "has no secret; code proves claim, "
                    "not cryptographic ownership)",
            "note": "host actor now resolves to the legacy "
                    "record (clan/ledger/balances untouched, "
                    "nothing merged or minted)",
            "real_money": False}


def _link_restamp(player, actor, scope, op_id, store_path):
    """Stamp a link redeemed while the host surface was
    unknown to the registry (or whose stamp died), now
    that the surface is registered.  DM-only, host actor
    itself — the same proof-of-control as redeem; the
    stamp comes only from the registered surface row,
    never caller assertion.  One m_ per legacy record;
    tombstones and ambiguity refuse by name."""
    if scope == "group":
        return _err("refused", "link restamp is DM-only")
    host = _player(player)
    if isinstance(host, dict) or ":" not in str(host):
        return _err("bad_input", "player must be the host actor "
                    "platform:sender")
    if not actor or _canon(actor) != _canon(host):
        return _err("refused", "restamp must act as the host "
                    "actor itself — proof of control")
    hk = _canon(host)
    path = _store_path(store_path)
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt", "septorch store corrupt")
        links = state.setdefault("identity_links", {})
        link = links.get(hk)
        if not isinstance(link, dict):
            return _err("not_found", "no link for this host "
                        "actor — redeem first")
        lk = link.get("canonical") or ""
        if _REGISTRY is None:
            _bind_shared_registry()
        stamp = _host_stamp(host)
        if stamp.get("ambiguous"):
            return _err("conflict",
                        "registry_identity_conflict — host "
                        "surface spellings resolve to two "
                        "registry persons; nothing stamped")
        m = stamp.get("registry_canonical") or ""
        if not m:
            return _err("refused", "host surface is not "
                        "registered yet — nothing to stamp "
                        "(registry unbound or surface unknown)")
        live = _live_stamp(link)
        if live == m:
            return {"ok": True, "action": "link_restamp",
                    "deduped": True, "canonical": lk,
                    "registry_canonical": m,
                    "real_money": False}
        if live:
            return _err("conflict",
                        "registry_identity_conflict — link "
                        "already carries a different live "
                        "registry person; restamp refused")
        # Compare LIVE canonicals: a merged-away stamp
        # live-resolves to its successor, raw-string scans
        # would miss the same person holding m via m_old.
        for _tm, _tlk in (state.get("stamp_tombstones")
                          or {}).items():
            if _tlk != lk and _live_registry_canonical(
                    _REGISTRY, _tm) == m:
                return _err("conflict",
                            "registry_identity_conflict — "
                            "stamp transplant refused "
                            "(tombstone)")
        if any(_live_stamp(v) == m
               for k, v in links.items()
               if k != hk and isinstance(v, dict)):
            return _err("conflict",
                        "registry_identity_conflict — this "
                        "registry person is already linked to "
                        "another legacy record")
        link["registry_canonical"] = m
        link["registry_basis"] = stamp["registry_basis"]
        link["registry_surface_platform"] = \
            stamp["registry_surface_platform"]
        link["restamped_at"] = _iso(_now())
        rec = _receipt(state, lk, "link_restamp",
                       {"alias_platform": hk.split(":", 1)[0]},
                       op_id)
        _save(path, state)
    return {"ok": True, "action": "link_restamp",
            "canonical": lk, "registry_canonical": m,
            "bridge_basis": "registry_m", **rec,
            "real_money": False}


def _link_status(player, store_path):
    name = _player(player)
    if isinstance(name, dict):
        return name
    state = _locked_snapshot(store_path)
    if state.get("_corrupt"):
        return _err("store_corrupt", "septorch store corrupt")
    links = state.get("identity_links", {}) or {}
    if not isinstance(links, dict):
        return _err("store_corrupt",
                    "septorch identity links malformed — named")
    links = {k: v for k, v in links.items()
             if isinstance(v, dict)
             and isinstance(v.get("canonical"), str)}
    key = _canon(name)
    if key in links:
        return {"ok": True, "action": "link_status",
                "alias": name,
                "canonical_key": links[key]["canonical"],
                "proof": links[key].get("proof"),
                "bridge": _bridge_identity(
                    "septorch", links[key]["canonical"],
                    registry_canonical=_live_stamp(links[key]),
                    basis="operator_attested"),
                "real_money": False}
    for alias, v in links.items():
        if v.get("canonical") == key:
            return {"ok": True, "action": "link_status",
                    "canonical": name, "alias_key": alias,
                    "proof": v.get("proof"),
                    "bridge": _bridge_identity(
                        "septorch", key,
                        registry_canonical=_live_stamp(v),
                        basis="operator_attested"),
                    "real_money": False}
    return {"ok": True, "action": "link_status", "linked": False,
            "player": name, "real_money": False,
            "bridge": _bridge_identity(
                "septorch", _resolve_alias(state, name))}


def _link_unlink(player, actor, target, scope, op_id, store_path):
    if scope == "group":
        return _err("refused", "unlink is DM-only")
    name = _player(player)
    if isinstance(name, dict):
        return name
    if actor and _canon(actor) != _canon(name):
        return _err("refused", "actor does not match player")
    path = _store_path(store_path)
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt", "septorch store corrupt")
        links = state.setdefault("identity_links", {})
        key, other = _canon(name), _canon(str(target or ""))
        alias = key if key in links else next(
            (a for a, v in links.items()
             if v.get("canonical") == key), "")
        if not alias or (other and other not in
                         (alias, links[alias]["canonical"])):
            return _err("not_found", "no such link")
        _link = links[alias]
        if len(state["ledger"]) > int(
                _link.get("linked_ledger_len") or 0):
            return _err("conflict", "post-link activity exists "
                        "— unlink refused, manual dispute "
                        "protocol required (no duplication)")
        if _ux_fresh_tapping_for(
                state, (alias, links[alias]["canonical"])):
            return _err("conflict", "a card tap is in flight "
                        "for this identity — retry unlink in "
                        "a moment (stale claim: host-deactivate "
                        "the card first), link intact")
        _popped = links.pop(alias)
        canonical = _popped["canonical"]
        if _popped.get("registry_canonical"):
            state.setdefault("stamp_tombstones", {})[
                _popped["registry_canonical"]] = canonical
        for _bid in [k for k, v in
                     _ux_reg(state).items()
                     if _ux_button_actor(v)
                     in (alias, canonical)]:
            del state["ux_buttons"][_bid]
        if alias in state["players"]:
            state["players"][alias].pop("linked_alias_of", None)
        rec = _receipt(state, canonical, "link_unlink",
                       {"alias_platform": alias.split(":", 1)[0]},
                       op_id)
        _save(path, state)
    return {"ok": True, "action": "link_unlink", **rec,
            "note": "alias removed; both records intact, "
                    "nothing moved", "real_money": False}


def _ux_pending_expired(entry, now):
    reg_at = _finite_ts(entry.get("registered_at")) or 0.0
    return (reg_at <= 0
            or reg_at > now + UX_CLOCK_SKEW_S
            or now >= reg_at + UX_PENDING_TTL_S
            + UX_CLOCK_SKEW_S)


def _ux_expire_pending(reg, now):
    """Mark stale pending buttons inactive. Returns count.

    Fail closed: pending with missing/invalid registered_at
    expires too. Inactive is terminal (never reactivates);
    the existing expires_at prune eventually deletes rows.
    """
    n = 0
    for entry in reg.values():
        if not isinstance(entry, dict) or entry.get(
                "state") != "pending":
            continue
        if _ux_pending_expired(entry, now):
            entry["state"] = "inactive"
            entry["expired_pending_at"] = int(now)
            n += 1
    return n


def _ux_plan(player, actor, query, surface, scope,
             store_path, chat_key="", *, _host_token=False):
    try:
        env = json.loads(str(query or ""))
    except (TypeError, ValueError):
        return _err("bad_input", "ux_plan query must be the "
                    "ux envelope JSON")
    if isinstance(env, dict) and isinstance(env.get("ux"), dict):
        env = env["ux"]
    if not isinstance(env, dict) or not isinstance(
            env.get("lines"), list):
        return _err("bad_input", "envelope needs lines[] — "
                    "pass a ux_card result")
    if _secret_query(json.dumps(env)):
        return _err("refused", "secret-shaped envelope refused")
    surface = surface if surface in UX_SURFACES else "plain"
    scope = "group" if str(scope).lower() == "group" else "dm"
    who = actor or player
    buttons = env.get("buttons") or []
    if not isinstance(buttons, list) or len(buttons) > 8:
        return _err("bad_input", "buttons must be a list of <=8")
    _seen_ids = set()
    # Snapshot only when alias resolution can actually move a
    # name (a colon host actor among bound/who/params): a
    # plain/no-colon dry plan must not flock or create the
    # lock file on a read.
    _needs_alias = bool(buttons) and any(
        ":" in str(who or "") or ":" in str(
            (b.get("payload") or {}).get("actor") or "")
        or ":" in str(((b.get("payload") or {}).get(
            "params") or {}).get("player") or "")
        for b in buttons if isinstance(b, dict))
    _snap = _locked_snapshot(store_path)         if _needs_alias else None
    if _snap is not None and _snap.get("_corrupt"):
        return _err("store_corrupt", "septorch store corrupt")
    for b in buttons:
        if not isinstance(b, dict) or not isinstance(
                b.get("payload"), dict) or not b.get("id"):
            return _err("bad_input", "each button needs id+payload")
        _pl = b["payload"]
        bound = str(_pl.get("actor") or "")
        _act = str(_pl.get("action") or "").strip().lower()
        _params = _pl.get("params")
        if not bound or not who or _alias_resolved(
                store_path, bound, _snap) != _alias_resolved(
                    store_path, who, _snap):
            return _err("refused", "button actor does not match "
                        "the person this plan is for")
        if _act not in SEPTORCH_ACTIONS or _act in \
                _UX_FORBIDDEN_BUTTON_ACTIONS or not isinstance(
                    _params, dict) or set(_params) - _UX_PARAM_KEYS:
            return _err("bad_input", "button action/params "
                        "refused — tap a fresh card")
        if _act == "close" and not (
                isinstance(_params.get("item"), str)
                and _params["item"]
                and _params["item"].strip()
                == _params["item"]):
            return _err("bad_input",
                        "close button must name its "
                        "position — tap a fresh card")
        if _act in {
                "ranked_accept", "ranked_decline",
                "ranked_surrender", "ranked_settle",
                "ranked_strike", "war_accept",
                "war_decline", "war_cancel",
                "war_surrender", "war_settle",
                "war_strike", "war_joint_open",
                "war_joint_join", "war_joint_fire",
                "tourney_cancel", "tourney_start",
                "tourney_settle", "tourney_strike",
                "tourney_join"} and not any(
                isinstance(_params.get(k), str)
                and _params[k].strip() == _params[k]
                and "-" in _params[k]
                for k in ("item", "query")):
            return _err("bad_input",
                        f"{_act} button must name its id "
                        "(item/query) — tap a fresh card")
        if (_act.startswith("clan_") or
                _act.startswith("alliance_")) and any(
                str(_params.get(k) or "").strip()
                for k in ((() if _act in (
                              "clan_board", "alliance_board")
                           else ("query",))
                          + ("symbol", "kind",
                             "country")) + (() if _act in (
                              "clan_kick", "clan_promote",
                              "clan_transfer")
                              else ("target",))):
            return _err("bad_input",
                        f"{_act} button carries a name "
                        "it does not take — tap a "
                        "fresh card")
        if _act == "land_sell" and not (
                isinstance(_params.get("item"), str)
                and _params["item"]
                and _params["item"].strip()
                == _params["item"]
                and _params["item"].strip().lower()
                .replace(" ", "-") not in COUNTRIES):
            return _err("bad_input",
                        "land_sell button must name its "
                        "plot (item=plot id) — tap a "
                        "fresh card")
        _slug_btn = {"hunt_go": set(HUNT_ZONES),
                     "assassinate": set(ASSASSIN_TIERS),
                     "decoration_claim":
                         {d[0] for d in DECORATIONS}
                         | {"all"}}
        if _act in _slug_btn and not any(
                isinstance(_params.get(k), str)
                and _params[k].strip() == _params[k]
                and _params[k].strip().lower()
                .replace(" ", "-") in _slug_btn[_act]
                for k in ("item", "symbol", "query")):
            return _err("bad_input",
                        f"{_act} button must name its "
                        "item — tap a fresh card")
        _pp = str(_params.get("player") or "")
        if _pp and _alias_resolved(store_path, _pp, _snap) \
                != _alias_resolved(store_path, bound, _snap):
            return _err("refused", "button player does not match "
                        "the person it was issued to")
        _body = {"action": _act, "params": _params,
                 "actor": bound, "scope": _pl.get("scope"),
                 "issued_at": _pl.get("issued_at")}
        if _pl.get("nonce"):
            _body["nonce"] = _pl["nonce"]
        _expect = "uxb_" + hashlib.sha256(json.dumps(
            _body, sort_keys=True).encode()).hexdigest()[:16]
        if str(b["id"]) != _expect or _pl.get("id") != _expect:
            return _err("refused", "button id does not match its "
                        "payload — tap a fresh card")
        if _expect in _seen_ids:
            return _err("bad_input", "duplicate button id in "
                        "envelope refused")
        _seen_ids.add(_expect)
        # Envelope age: an old envelope never resurrects, even
        # after its inactive entry was pruned/evicted.
        _issued = _finite_ts(_pl.get("issued_at"))
        if _issued is None:
            return _err("refused", "button issued_at missing "
                        "— tap a fresh card")
        _env_now = _now()
        if _issued < _env_now - UX_BUTTON_TTL_S \
                - UX_CLOCK_SKEW_S \
                or _issued > _env_now + UX_CLOCK_SKEW_S:
            return _err("refused", "card expired — tap a "
                        "fresh card, nothing charged")
    chat_key = _ux_chat_key(chat_key)
    # Shown-only registration: overflow/plain/collision buttons
    # are never tappable, so they never register or burn quota.
    _wa_collision = False
    _reg_buttons = buttons[:UX_SURFACES[surface]]
    if surface == "whatsapp" and _reg_buttons:
        _titles = [(str(b.get("label") or "Open")[:19] + "…"
                    if len(str(b.get("label") or "Open")) > 20
                    else str(b.get("label") or "Open"))
                   for b in _reg_buttons]
        if len(set(_titles)) != len(_titles):
            surface = "plain"
            _reg_buttons = []
            _wa_collision = True
    _act_token = ""
    if _host_token:
        if _reg_buttons and not chat_key:
            # Empty chat_key host plan: registering would bind
            # buttons to host_chat='' — untappable from the
            # real chat, tappable from an empty-key tap. Refuse
            # by name, register nothing; the host plain-sends
            # the card lines + numbered labels instead.
            return _err("refused", "host plan needs a chat_key "
                        "to bind buttons to their chat — "
                        "nothing registered, tap a fresh card")
        path = _store_path(store_path)
        with _thread_lock(), _store_lock(path):
            state = _load(path)
            if state.get("_corrupt"):
                return _err("store_corrupt", "septorch store corrupt")
            # Authoritative bound recheck on THIS snapshot,
            # before any sweep/quota/registration mutation:
            # the pre-check snapshot can be invalidated by a
            # link/unlink landing before this flock (alias
            # pre-flock race) — registering then would bind
            # buttons to a person the plan is no longer for.
            for _b in _reg_buttons:
                _pl2 = _b["payload"]
                _bound2 = str(_pl2.get("actor") or "")
                _pp2 = str((_pl2.get("params") or {}).get(
                    "player") or "")
                if not _bound2 or not who or _alias_resolved(
                        store_path, _bound2, state) \
                        != _alias_resolved(
                            store_path, who, state) or (
                        _pp2 and _alias_resolved(
                            store_path, _pp2, state)
                        != _alias_resolved(
                            store_path, _bound2, state)):
                    return _err(
                        "refused", "button actor does not "
                        "match the person this plan is for — "
                        "nothing registered")
            reg = state.setdefault("ux_buttons", {})
            if not isinstance(reg, dict):
                reg = {}
                state["ux_buttons"] = reg
            now = _now()
            def _safe_exp(v):
                return _finite_ts(v.get("expires_at"))
            for bid in [k for k, v in reg.items()
                        if isinstance(v, dict)
                        and v.get("state") != "tapping"
                        and _safe_exp(v) is not None
                        and _safe_exp(v) < now - 3600]:
                del reg[bid]
            if _ux_expire_pending(reg, now):
                _save(path, state)  # sweep persists even
                # if quota then refuses the plan
            # Pending quota gate, before any registration mutation:
            # only genuinely new ids count (re-plan of an existing
            # pending/active id adds nothing).
            # Legacy no-state/garbage-state entries count as
            # new: migrating one burns quota like a fresh
            # registration, never a quota-free re-arm.
            _new_ids = [str(b["id"]) for b in _reg_buttons
                        if not isinstance(
                            reg.get(str(b["id"])), dict)
                        or reg[str(b["id"])].get("state")
                        not in ("pending", "active",
                                "tapping")]
            if _new_ids:
                _pending = [v for v in reg.values()
                            if isinstance(v, dict)
                            and v.get("state") == "pending"]
                _mine = [v for v in _pending
                         if _alias_resolved(
                             store_path, str(
                                 (v.get("payload")
                                  if isinstance(
                                      v.get("payload"), dict)
                                  else {}).get(
                                     "actor") or ""), state)
                         == _alias_resolved(store_path, who, state)]
                if len(_mine) + len(_new_ids) \
                        > UX_PENDING_PER_ACTOR:
                    return _err(
                        "refused", "pending card quota for this "
                        "person reached — tap or let a card expire "
                        "first, nothing registered")
                _mine_total = [v for v in reg.values()
                               if isinstance(v, dict)
                               and v.get("state") in (
                                   "pending", "active",
                                   "tapping")
                               and _alias_resolved(
                                   store_path, str(
                                       (v.get("payload")
                                        if isinstance(
                                            v.get("payload"),
                                            dict) else {}
                                        ).get("actor") or ""),
                                   state)
                               == _alias_resolved(
                                   store_path, who, state)]
                if len(_mine_total) + len(_new_ids) > UX_TOTAL_PER_ACTOR:
                    return _err(
                        "refused", "card quota for this person "
                        "reached - tap or let a card expire "
                        "first, nothing registered")
                if len(_pending) + len(_new_ids) \
                        > UX_PENDING_GLOBAL:
                    return _err(
                        "refused", "pending card quota reached — "
                        "try again shortly, nothing registered")
            # Two-phase activation: buttons register PENDING and
            # are not tappable until the host proves the card send
            # verdict via ux_activate with this plan's token (only
            # its hash is stored; the token never rides the chat).
            # A card that never landed can never be tapped by a
            # typed/guessed id; overflow/plain buttons never shown
            # stay pending forever.
            import secrets as _secrets
            _act_token = _secrets.token_hex(16)
            if not re.fullmatch(
                    r"[0-9a-f]{32,}", _act_token):
                return _err(
                    "refused",
                    "activation token shape "
                    "refused — nothing "
                    "registered")
            _act_hash = hashlib.sha256(
                _act_token.encode()).hexdigest()
            for b in _reg_buttons:
                _existing = reg.get(str(b["id"]))
                if isinstance(_existing, dict) and _existing.get(
                        "payload") != b["payload"]:
                    return _err("refused", "button id already "
                                "registered to a different payload")
                if isinstance(_existing, dict):
                    # Re-plan CAS: inactive terminal, active never
                    # demotes, host_chat immutable, pending retry
                    # rotates token.
                    if _existing.get("state") == "inactive":
                        return _err("refused", "button was "
                                    "deactivated - tap a fresh card")
                    if _existing.get("state") in (
                            "pending", "active", "tapping") \
                            and not str(_existing.get(
                                "host_chat") or ""):
                        # Empty-chat legacy registration: never
                        # adoptable into a chat after the fact.
                        return _err("refused", "that old card "
                                    "was retired — ask again "
                                    "for a fresh one")
                    if str(_existing.get("host_chat") or "") and str(chat_key or "") and str(_existing.get("host_chat")) != str(chat_key):
                        return _err("refused", "button belongs to another chat")
                    if _existing.get("state") in (
                            "active", "tapping"):
                        continue
                    if _existing.get("state") == "pending":
                        if not _host_token:
                            # Tool-door re-plan must not rotate
                            # (kill) a host plan's token or refresh
                            # its pending clock.
                            continue
                        _existing["activation_hash"] = _act_hash
                        _existing["registered_at"] = int(now)
                        continue
                reg[str(b["id"])] = {
                    "payload": b["payload"], "label": b.get("label", ""),
                    "surface": surface, "scope": scope,
                    "host_chat": str(chat_key or ""),
                    "expires_at": b.get("expires_at"),
                    "state": "pending",
                    "activation_hash": _act_hash,
                    "registered_at": int(now)}
            while len(reg) > 1000:
                _evict = next(
                    (k for k, v in reg.items()
                     if not isinstance(v, dict)
                     or (v.get("state") != "tapping" and (
                         v.get("state") not in (
                             "pending", "active")
                         or (_safe_exp(v) is not None
                             and _safe_exp(v) < now
                             - UX_CLOCK_SKEW_S)))),
                    None)
                if _evict is None:
                    break  # never evict live pending/active
                del reg[_evict]
            _save(path, state)
    lines = [str(x) for x in env["lines"]][:UX_CARD_MAX_LINES]
    quote = env.get("quote_context") or {}
    if isinstance(quote, dict) and quote.get("state") == "shown" \
            and quote.get("text"):
        lines = ["↩ " + str(quote["text"])] + lines
    text = "\n".join(lines)
    warnings, sends = [], []
    if _wa_collision:
        warnings.append("WhatsApp truncated labels collide - "
                        "plain numbered fallback, no ambiguous "
                        "buttons")
    fb = env.get("feedback") or {}
    if fb.get("host_must_send_ack_first") and fb.get("ack_text"):
        sends.append({"order": 0, "kind": "ack",
                      "text": str(fb["ack_text"]),
                      "fake_success": False})
    cap = UX_SURFACES[surface]
    shown, overflow = buttons[:cap], buttons[cap:]
    if overflow:
        warnings.append(f"{len(overflow)} button(s) over the "
                        f"{surface} cap — named as numbered "
                        "text, never silently dropped")
        text += "\n" + "\n".join(
            f"{i + 1}. {b.get('label', '')}"
            for i, b in enumerate(overflow))
    _wa_titles = [(str(b.get("label") or "Open")[:19] + "…"
                   if len(str(b.get("label") or "Open")) > 20
                   else str(b.get("label") or "Open"))
                  for b in shown]
    if surface == "whatsapp" and shown and len(
            set(_wa_titles)) != len(_wa_titles):
        warnings.append("WhatsApp truncated labels collide — "
                        "plain numbered fallback, no ambiguous "
                        "buttons")
        surface = "plain"
    if surface == "whatsapp" and shown:
        wa = []
        for b in shown:
            title = str(b.get("label") or "Open")
            if len(title) > 20:
                warnings.append("WhatsApp button title "
                                "truncated to 20 chars: " + title)
                title = title[:19] + "…"
            wa.append({"type": "reply", "reply": {
                "id": str(b["id"]), "title": title}})
        body = text[:1024]
        if len(text) > 1024:
            warnings.append("WhatsApp body truncated to 1024")
        sends.append({"order": 1, "kind": "card",
                      "payload": {"type": "interactive",
                                  "interactive": {
                                      "type": "button",
                                      "body": {"text": body},
                                      "action": {"buttons": wa}}}})
    elif surface == "telegram" and shown:
        rows = [[{"text": str(b.get("label") or "Open"),
                  "callback_data": str(b["id"])}]
                for b in shown]
        sends.append({"order": 1, "kind": "card", "payload": {
            "method": "sendMessage", "text": text[:4096],
            "reply_markup": {"inline_keyboard": rows}}})
    else:
        if env.get("numbered_fallback"):
            text += "\n" + "\n".join(
                str(x) for x in env["numbered_fallback"])
        sends.append({"order": 1, "kind": "card",
                      "payload": {"type": "text", "text": text}})
    _shown_ids = [str(b["id"]) for b in shown] \
        if surface in ("whatsapp", "telegram") else []
    return {"ok": True, "action": "ux_plan", "surface": surface,
            "scope": scope, "sends": sends,
            "buttons_registered": len(_reg_buttons)
            if _host_token else 0,
            "dry_run": not _host_token,
            "buttons_shown": len(shown),
            "button_ids": [str(b["id"])
                           for b in _reg_buttons]
            if _host_token else [],
            "shown_button_ids": _shown_ids,
            # Host-only secret: the model-callable septorch
            # tool door (action ux_plan) must never see the
            # token — it would ride the tool observation into
            # model context. Only ux_host_plan (host code)
            # receives it; tool-door plans stay pending and
            # untappable until a host re-plans.
            "activation_token": _act_token if _host_token
            else "",
            "activation_token_host_only": not _host_token,
            "activation": "pending — host must ux_activate "
                          "shown ids after card send verdict, "
                          "ux_deactivate on failure",
            "pending_ttl_s": UX_PENDING_TTL_S,
            "pending_quota_per_actor": UX_PENDING_PER_ACTOR,
            "overflow_named": [str(b.get("label", ""))
                               for b in overflow],
            "warnings": warnings, "silent_drops": 0,
            "live": False,
            "host_must_send_in_order": True,
            "note": "consumer contract proven locally; live "
                    "WhatsApp/Telegram send is host work",
            "real_money": False}


def _ux_tap_host(player, actor, query, kind, scope, op_id,
                 store_path, fetcher, chat_key=""):
    bid = str(query or "").strip()
    if not bid or len(bid) > 128 or _SECRET.search(bid):
        return _err("bad_input", "button id required")
    state = _locked_snapshot(store_path)
    if state.get("_corrupt"):
        return _err("store_corrupt", "septorch store corrupt")
    entry = (state.get("ux_buttons", {}) or {}).get(bid)
    if not isinstance(entry, dict) or not isinstance(
            entry.get("payload"), dict):
        return _err("not_found", "unknown button — tap a fresh "
                    "card, nothing charged")
    # Exact chat binding: empty tap key or empty registered
    # host_chat (pre-fix empty-chat plan) both refuse — an
    # unbound button is retired, never tappable anywhere.
    if not _ux_chat_key(chat_key) or str(
            entry.get("host_chat") or "") != _ux_chat_key(
            chat_key):
        return _err("refused", "this button belongs to another "
                    "chat — tap the card where it was sent")
    # Two-phase: pending = registered but card send not proven;
    # inactive = send failed / deactivated. Legacy no-state /
    # garbage-state entries predate two-phase: no delivery was
    # ever proven, so they refuse by name until a host re-plan
    # migrates them pending -> active on a proven send.
    if entry.get("state") not in ("pending", "inactive",
                                  "active", "tapping"):
        # Legacy/garbage state: breaking change named to user.
        return _err("refused", "that old card was retired — "
                    "ask again for a fresh one, nothing "
                    "charged")
    if entry.get("state") not in ("active", "tapping"):
        return _err("refused", "this card was not delivered — "
                    "tap a fresh card, nothing charged")
    # tapping passes through: the atomic claim inside _ux_tap
    # is the linearization point (in_progress / stale reclaim).
    out = _ux_tap(player, actor, json.dumps(entry["payload"]),
                  scope or entry.get("scope") or kind,
                  op_id, store_path, fetcher,
                  chat_key=chat_key)
    return {**out, "action": "ux_tap_host", "button_id": bid,
            "consumer": "registered-id lookup, payload never "
                        "rode the callback",
            "live": False}


def _ux_activation(player, actor, query, store_path,
                   chat_key="", *, activate):
    """Phase two: flip pending buttons after the send verdict.

    ``query`` is JSON {token, button_ids[]}. The token is the
    plan's host-only activation token (hash compared); actor
    must alias-match each button's bound actor and chat_key
    must match the registered host chat when present. Only
    pending buttons flip; already-active is idempotent-ok for
    activate, deactivated buttons never reactivate.
    """
    try:
        req = json.loads(str(query or ""))
    except (TypeError, ValueError):
        return _err("bad_input", "activation query must be JSON")
    if not isinstance(req, dict):
        return _err("bad_input", "activation query must be JSON")
    token = str(req.get("token") or "")
    ids = req.get("button_ids")
    if not token or not isinstance(ids, list) or not ids \
            or len(ids) > 8 or not all(
                isinstance(i, str) and i for i in ids):
        return _err("bad_input", "token + button_ids[1..8] "
                    "required")
    tok_hash = hashlib.sha256(token.encode()).hexdigest()
    who = actor or player
    path = _store_path(store_path)
    flipped, refused = [], []
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt", "septorch store corrupt")
        reg = state.get("ux_buttons", {}) or {}
        _expired = 0
        _act_now = _now()
        for bid in ids:
            entry = reg.get(bid)
            if not isinstance(entry, dict):
                refused.append(bid)
                continue
            bound = str((entry.get("payload")
                         if isinstance(entry.get("payload"),
                                       dict) else {})
                        .get("actor") or "")
            _chat_ok = bool(_ux_chat_key(chat_key)) and (
                str(entry.get("host_chat") or "")
                == _ux_chat_key(chat_key)
                or (not activate and not str(
                    entry.get("host_chat") or "")))
            if activate and entry.get("state") == "active" \
                    and who and _alias_resolved(
                        store_path, bound, state) == _alias_resolved(
                            store_path, who, state) and _chat_ok:
                flipped.append(bid)  # resend: already armed
                continue
            if entry.get("activation_hash") != tok_hash \
                    or not who or _alias_resolved(
                        store_path, bound, state) != _alias_resolved(
                            store_path, who, state) \
                    or not _chat_ok:
                refused.append(bid)
                continue
            if activate and entry.get("state") == "pending" and _ux_pending_expired(entry, _act_now):
                # Auth passed above; only now mark expired.
                entry["state"] = "inactive"
                entry["expired_pending_at"] = int(_act_now)
                _expired += 1
                refused.append(bid)
                continue
            if activate:
                if entry.get("state") == "pending":
                    entry["state"] = "active"
                    entry["activated_at"] = int(_now())
                    flipped.append(bid)
                elif entry.get("state") == "active":
                    flipped.append(bid)
                else:
                    # tapping: retry after the tap releases.
                    refused.append(bid)
            else:
                if entry.get("state") == "tapping":
                    # Tap claimed first (linearized before this
                    # deactivate): refuse while the claim is
                    # fresh; a stale crashed claim deactivates.
                    if _ux_claim_fresh(entry, _act_now):
                        refused.append(bid)
                    else:
                        entry["state"] = "inactive"
                        entry.pop("tap_claimed_at", None)
                        entry.pop("tap_claim_nonce", None)
                        flipped.append(bid)
                elif entry.get("state") in ("pending", "active"):
                    entry["state"] = "inactive"
                    flipped.append(bid)
                else:
                    refused.append(bid)
        if flipped or _expired:
            _save(path, state)
    return {"ok": bool(flipped) and not refused,
            "action": "ux_activate" if activate
            else "ux_deactivate",
            "flipped": flipped, "refused": refused,
            "live": False, "real_money": False}


def ux_activation(player, actor, query, store_path="",
                  chat_key="", *, activate):
    """Host-internal phase-two door. NOT a septorch action:
    absent from SEPTORCH_ACTIONS/dispatch/tool schema, callable
    only by host code (ux_host) holding the plan token.
    Direct host callers get the same preflight + err-dict
    contract as dispatch: unsafe store shapes refuse by name
    here instead of raising from lock/save."""
    _pinned, _pre_err = _store_preflight(store_path)
    if _pre_err is not None:
        return {**_pre_err, "live": False}
    try:
        _s = _REDACT_TOTAL[0]
        return _public_dict(_ux_activation(
            player, actor, query, _pinned,
            chat_key=chat_key, activate=activate), _s)
    except _StorePathError as exc:
        return _store_err(exc)


def ux_host_plan(player, actor, query, surface, scope,
                 store_path, chat_key=""):
    """Host-internal plan door: the ONLY caller that receives
    activation_token. NOT a septorch action; absent from
    SEPTORCH_ACTIONS/dispatch/tool schema. Direct host
    callers get dispatch preflight + err dicts: unsafe
    store shapes refuse by name, never raise into
    send_ux_card (which plain-fallback sends on refusal)."""
    _pinned, _pre_err = _store_preflight(store_path)
    if _pre_err is not None:
        return {**_pre_err, "live": False}
    try:
        _s = _REDACT_TOTAL[0]
        return _public_dict(_ux_plan(
            player, actor, query, surface, scope,
                        _host_token=True,
                        store_path=_pinned,
                        chat_key=chat_key), _s)
    except _StorePathError as exc:
        return _store_err(exc)


def septorch_is_write(action: str) -> bool:
    return str(action or "").strip().lower() in _WRITE_ACTIONS


def _now() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "real_money": False}


def _kobo(ngn: Any) -> int | dict[str, Any]:
    if isinstance(ngn, bool):
        return _err("bad_input", "amount must be a number of NGN")
    try:
        value = float(ngn)
    except (TypeError, ValueError, OverflowError):
        return _err("bad_input", f"amount must be a number, got {ngn!r}")
    if value != value or value in (float("inf"), float("-inf")):
        return _err("bad_input", "amount must be finite")
    return int(round(value * 100))


def _ngn(kobo: int) -> float:
    return round(kobo / 100, 2)


def _player(raw: Any) -> str | dict[str, Any]:
    name = " ".join(str(raw or "").split())
    if not name:
        return _err("bad_input", "player is required — whose Devon economy?")
    if len(name) > 64 or any(ord(c) < 32 for c in name):
        return _err("bad_input", "player must be 1-64 printable chars")
    if _SECRET.search(name):
        return _err("refused", "secret-shaped input refused, not echoed")
    return name


def _canon(name: str) -> str:
    s = unicodedata.normalize("NFKC", name)
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    return " ".join(s.split()).casefold()


def _resolve_clan_key(state, name):
    """Clan read-name resolution: (key, ambiguous).

    Exact canon key wins (``Red Lions`` != ``Red-Lions`` as
    stored).  Otherwise a unique fold match (diacritic /
    hyphen / underscore / case variants of the key or the
    display name) resolves; a fold matching two stored
    clans is ambiguous and must never pick one.
    """
    clans = state.get("clans", {}) \
        if isinstance(state, dict) else {}
    if not isinstance(clans, dict) or \
            not str(name or "").strip():
        return None, False
    ckey = _canon(str(name))
    if ckey in clans:
        return ckey, False
    folded = _fold(name)
    if not folded:
        return None, False
    hits = []
    for k, c in clans.items():
        if not isinstance(k, str):
            continue
        disp = c.get("name", "") if isinstance(c, dict) else ""
        if _fold(k) == folded or \
                (disp and _fold(disp) == folded):
            hits.append(k)
    if len(hits) == 1:
        return hits[0], False
    return None, len(hits) > 1


def _clan_display(state, key):
    clans = state.get("clans", {}) \
        if isinstance(state, dict) else {}
    c = clans.get(key) if isinstance(clans, dict) else None
    if isinstance(c, dict) and isinstance(
            c.get("name"), str) and c["name"].strip():
        return c["name"]
    return key


def _resolve_alliance_key(state, name):
    """Alliance write-name resolution: (key, ambiguous).

    Same contract as _resolve_clan_key: exact canon key
    wins, otherwise a unique fold match (key or display
    name) resolves, a fold matching two stored alliances
    is ambiguous and must never pick one.
    """
    als = state.get("alliances", {}) \
        if isinstance(state, dict) else {}
    if not isinstance(als, dict) or \
            not str(name or "").strip():
        return None, False
    akey = _canon(str(name))
    if akey in als:
        return akey, False
    folded = _fold(name)
    if not folded:
        return None, False
    hits = []
    for k, a in als.items():
        if not isinstance(k, str):
            continue
        disp = a.get("name", "") if isinstance(a, dict) else ""
        if _fold(k) == folded or \
                (disp and _fold(disp) == folded):
            hits.append(k)
    if len(hits) == 1:
        return hits[0], False
    return None, len(hits) > 1


def _alliance_display(state, key):
    als = state.get("alliances", {}) \
        if isinstance(state, dict) else {}
    a = als.get(key) if isinstance(als, dict) else None
    if isinstance(a, dict) and isinstance(
            a.get("name"), str) and a["name"].strip():
        return a["name"]
    return key


def _resolve_in_keys(keys, name):
    """(key, ambiguous) within a scoped key set (clan
    members, alliance clans): exact canon wins, unique
    fold resolves, ambiguous fold never picks one."""
    if not isinstance(keys, (list, tuple)):
        return None, False
    keys = list(dict.fromkeys(
        k for k in keys if isinstance(k, str)))
    if not str(name or "").strip():
        return None, False
    ckey = _canon(str(name))
    if ckey in keys:
        return ckey, False
    folded = _fold(name)
    if not folded:
        return None, False
    hits = [k for k in keys if _fold(k) == folded]
    if len(hits) == 1:
        return hits[0], False
    return None, len(hits) > 1


def _write_named(state, clan, item, resolver, what):
    """Resolve clan/item naming an existing clan/alliance
    on a write door: (key, err).  Both names present must
    resolve to the same record (fold variants of one name
    agree); ambiguous refuses bad_input, unknown is
    not_found, conflicting names refuse — a write never
    silently uses clan and ignores item."""
    keys = []
    unknown = False
    for raw in (clan, item):
        if not str(raw or "").strip():
            continue
        key, amb = resolver(state, raw)
        if amb:
            return None, _err(
                "bad_input",
                f"ambiguous {what} name — name the "
                f"exact {what}; nothing changed")
        if key is None:
            unknown = True
            continue
        keys.append(key)
    if unknown and keys:
        return None, _err(
            "bad_input",
            f"clan and item name different {what}s — "
            "nothing changed")
    if not keys:
        return None, _err("not_found", f"no such {what}")
    if len(set(keys)) > 1:
        return None, _err(
            "bad_input",
            f"clan and item name different {what}s — "
            "nothing changed")
    return keys[0], None


def _clan_record_corrupt(c):
    """Named corruption for a clan record a write touches:
    junk record/members/officers/treasury or duplicate
    members crash or ghost instead of naming corruption."""
    if not isinstance(c, dict):
        return _err("store_corrupt",
                    "clan record corrupt — named, "
                    "nothing changed")
    members = c.get("members")
    officers = c.get("officers", [])
    treasury = c.get("treasury_kobo", 0)
    if not isinstance(members, list) or any(
            not isinstance(m, str) for m in members) or             len(set(members)) != len(members) or             not isinstance(officers, list) or any(
                not isinstance(m, str) for m in officers) or             isinstance(treasury, bool) or not isinstance(
                treasury, (int, float)) or             treasury != treasury or treasury in (
                float("inf"), float("-inf")):
        return _err("store_corrupt",
                    "clan record corrupt — named, "
                    "nothing changed")
    return None


def _alliance_record_corrupt(al):
    if not isinstance(al, dict):
        return _err("store_corrupt",
                    "alliance record corrupt — named, "
                    "nothing changed")
    clans_ = al.get("clans")
    invites = al.get("invites", {})
    deposits = al.get("deposits", {})
    vault = al.get("vault_kobo", 0)
    if not isinstance(clans_, list) or any(
            not isinstance(m, str) for m in clans_) or             len(set(clans_)) != len(clans_) or             not isinstance(invites, dict) or             not isinstance(deposits, dict) or             isinstance(vault, bool) or not isinstance(
                vault, (int, float)) or vault != vault or             vault in (float("inf"), float("-inf")):
        return _err("store_corrupt",
                    "alliance record corrupt — named, "
                    "nothing changed")
    return None


def _own_clan_guard(state, clan, item, mine):
    """Own-clan write naming a clan: it must be the
    caller's clan (fold variants agree); a foreign,
    unknown or ambiguous name refuses instead of being
    ignored while the write acts on the caller's clan."""
    for raw in (clan, item):
        if not str(raw or "").strip():
            continue
        key, amb = _resolve_clan_key(state, raw)
        if amb or key != mine:
            return _err(
                "bad_input",
                "clan is not your clan — nothing changed")
    return None


def _board_clan(state, clan, item):
    """Board clan filter: (ckey, resolved, err).

    Unnamed is (None, "", None) — the whole board.  A named
    clan/item resolves like every other clan door (exact
    canon wins, unique fold resolves, ambiguous/conflicting
    refuses bad_input, unknown is not_found) instead of
    being silently ignored while the whole board returns.
    """
    for _raw in (clan, item):
        if _raw is not None and _raw != "" and                 not isinstance(_raw, str):
            return None, "", _err(
                "bad_input",
                "clan name must be text — nothing changed")
    if not str(clan or "").strip() and             not str(item or "").strip():
        return None, "", None
    key, err = _write_named(state, clan, item,
                            _resolve_clan_key, "clan")
    if err:
        return None, "", err
    bad = _clan_record_corrupt(
        state.get("clans", {}).get(key))
    if bad:
        return None, "", bad
    return key, _clan_display(state, key), None


def _in_board_clan(state, ckey, pkey, prec):
    """Member-list membership, or a legacy player clan field
    resolving to the same clan (key/display fold variant)."""
    _listed = [k for k, c in state.get("clans", {}).items()
               if isinstance(c, dict) and isinstance(
                   c.get("members"), (list, tuple))
               and pkey in c["members"]]
    if _listed:
        return ckey in _listed
    raw = prec.get("clan", "") if isinstance(prec, dict) \
        else ""
    if isinstance(raw, str) and raw.strip():
        key, _amb = _resolve_clan_key(state, raw)
        return key == ckey
    return False


def _board_players(state, ckey):
    """(key, record) pairs for a board, clan-filtered when
    ckey is named; junk records are named store_corrupt
    instead of crashing the board render."""
    out = []
    for k, x in state["players"].items():
        if ckey and not _in_board_clan(state, ckey, k, x):
            continue
        if not isinstance(x, dict) or type(
                x.get("name")) is not str or type(
                x.get("clan", "")) is not str:
            return None, _err(
                "store_corrupt",
                "player record corrupt — named")
        _raw = x.get("clan", "")
        if _raw.strip() and not any(
                isinstance(c, dict) and isinstance(
                    c.get("members"), (list, tuple))
                and k in c["members"]
                for c in state.get("clans", {}).values()):
            _k2, _amb = _resolve_clan_key(state, _raw)
            if _amb:
                return None, _err(
                    "store_corrupt",
                    "player clan field ambiguous — named")
        out.append((k, x))
    return out, None


def _finite_num(v):
    return type(v) in (int, float) and v == v and \
        abs(v) <= 10 ** 15


def _board_ignored(action, kind_ok, **kw):
    """Refuse non-default params a board does not take,
    by name, instead of silently returning the board."""
    for name, val in kw.items():
        if name == "kind" and kind_ok:
            continue
        if not any(type(val) is type(_d) and val == _d
                   for _d in (None, "", 0, 1, 24, "name",
                              False)):
            return _err(
                "bad_input",
                f"{action} does not take {name}= — "
                "nothing changed")
        if name in ("target", "symbol", "country",
                    "setting", "query") and                 isinstance(val, str) and val.strip():
            return _err(
                "bad_input",
                f"{action} does not take {name}= — "
                "nothing changed")
    return None


def _equity_row(state, p):
    """Leaderboard row or None on junk money fields."""
    for f in ("wallet_kobo", "bank_kobo", "safe_kobo"):
        if not _finite_num(p.get(f)):
            return None
    if not _finite_num(p.get("depot_kobo", 0)):
        return None
    land = p.get("land")
    if not isinstance(land, list) or any(
            not isinstance(x, dict) or not _finite_num(
                x.get("paid_ngn", 0)) for x in land):
        return None
    try:
        shares = sum(_shares(state, p)[:2])
    except Exception:
        return None
    if not _finite_num(shares):
        return None
    return {"player": p["name"], "equity_ngn": _ngn(
        p["wallet_kobo"] + p["bank_kobo"] + p["safe_kobo"]
        + p.get("depot_kobo", 0) + shares
        + sum(int(x.get("paid_ngn", 0) * 100)
              for x in land))}


def _duel_corrupt(d):
    if not isinstance(d, dict):
        return True
    if not isinstance(d.get("id"), str) or not isinstance(
            d.get("status"), str) or not isinstance(
            d.get("challenger"), str) or not isinstance(
            d.get("opponent"), str):
        return True
    if d.get("winner") is not None and not isinstance(
            d.get("winner"), str):
        return True
    if not _finite_num(d.get("stake_kobo")):
        return True
    scores = d.get("scores")
    if not isinstance(scores, dict) or any(
            not _finite_num(v) for v in scores.values()):
        return True
    ratings = d.get("ratings", {})
    if not isinstance(ratings, dict):
        return True
    return False


#: Declared visible/searchable row fields for _page query
#: matching.  Query matches ONLY these human name/text
#: fields (exact str values, plus exact-str items of the
#: list fields) — never dict keys, hashes, prev/op_id,
#: amounts, dates, booleans, params, scores/ratings or
#: nested records, so query="hash"/"status"/"real_money"/
#: "false"/"ngn"/an amount or hash substring cannot return
#: rows whose visible text does not contain it.  Visible
#: handles (_SEARCH_HANDLE_FIELDS: duel_id/war_id/
#: tourney_id/canonical_id/suggestion item) match ONLY on
#: exact folded equality — query="duel-7" finds that duel,
#: query="duel"/"war" does not match every row via its id.
#: History ledger rows recurse one level into ``detail``
#: with _DETAIL_SEARCH_FIELDS (its own allowlist: symbol/
#: zone/location/target/setting/claimed/...; never unit=
#: NGN, from/to=wallet_kobo, leader/winner keys, op_id/
#: hash/prev; detail item is an exact handle like the
#: suggestions list).  Tourney match statuses are visible
#: state and searchable.  ``from`` (movement origin,
#: constant per door) is excluded; destination country/to
#: search.  A row with no searchable field never matches a
#: non-empty query; plain string rows (market symbols)
#: search themselves.  Matching is per-field phrase, or
#: token-AND across visible fields — never a concatenated
#: string.  Per-field/list caps bound junk rows; rows cut
#: by a cap are counted in meta search_truncated_rows.
_SEARCH_FIELDS = (
    "name", "player", "clan", "alliance", "founder_clan",
    "leader", "attacker", "defender", "winner",
    "challenger", "opponent", "country", "to",
    "slug", "symbol", "category", "kind", "status", "tier",
    "action", "reason", "text", "unit", "terrain",
    "limited_by", "settled_how", "shop", "shop_name",
    "department")
_SEARCH_LIST_FIELDS = (
    "members", "officers", "clans", "entrants", "seeds")
_SEARCH_HANDLE_FIELDS = (
    "duel_id", "war_id", "tourney_id", "canonical_id",
    "qualified_id", "item")
_DETAIL_SEARCH_FIELDS = (
    "symbol", "zone", "location", "target", "setting",
    "clan", "alliance", "country", "name", "kind",
    "status", "provider", "covers", "match_rule")
_SEARCH_FIELD_CAP = 512
_SEARCH_LIST_CAP = 64


def _search_fields(row):
    """(visible field values, handle values, truncated)
    for one _page row.  Exact types only: subclass/junk
    values contribute nothing and never crash; row keys
    are never iterated, only allowlisted lookups."""
    if type(row) is str:
        return [row], [], False
    if type(row) is not dict:
        return [], [], False
    parts, handles, truncated = [], [], False

    def add(v):
        nonlocal truncated
        if type(v) is str and v:
            if len(v) > _SEARCH_FIELD_CAP:
                truncated = True
                v = v[:_SEARCH_FIELD_CAP]
            parts.append(v)

    for f in _SEARCH_FIELDS:
        add(row.get(f))
    for f in _SEARCH_LIST_FIELDS:
        v = row.get(f)
        if type(v) in (list, tuple):
            if len(v) > _SEARCH_LIST_CAP:
                truncated = True
            for x in v[:_SEARCH_LIST_CAP]:
                add(x)
    for f in _SEARCH_HANDLE_FIELDS:
        v = row.get(f)
        if type(v) is str and v:
            handles.append(v)
    matches = row.get("matches")
    if type(matches) in (list, tuple):
        for m in matches[:_SEARCH_LIST_CAP]:
            if type(m) is dict:
                add(m.get("status"))
    detail = row.get("detail")
    if type(detail) is dict:
        for f in _DETAIL_SEARCH_FIELDS:
            add(detail.get(f))
        claimed = detail.get("claimed")
        if type(claimed) in (list, tuple):
            for x in claimed[:_SEARCH_LIST_CAP]:
                add(x)
        v = detail.get("item")
        if type(v) is str and v:
            handles.append(v)
    return parts, handles, truncated


def _search_text(row):
    """Visible searchable text (space-joined fields) —
    display/debug view of _search_fields; matching itself
    is per-field/token-AND, never this concatenation."""
    return " ".join(_search_fields(row)[0])


def _page_query_gate(query):
    """Uniform _page query gate, like browse/shops: exact
    str (None/"" = no query), <=64 printable chars, and a
    normalized (NFKC + format-char strip) secret-shape
    check (_secret_query: any separator shape, not just
    keyword[:=]).  Refusal never echoes the query.
    Returns (query_str, None) or (None, err_dict)."""
    if query is None:
        return "", None
    if type(query) is not str:
        return None, _err("bad_input",
                          "query must be text")
    if len(query) > MAX_BROWSE_QUERY or any(
            ord(c) < 32 or ord(c) == 127 for c in query):
        return None, _err(
            "bad_input",
            f"search query must be <={MAX_BROWSE_QUERY} "
            "printable chars")
    _norm = "".join(c for c in unicodedata.normalize(
        "NFKC", query) if unicodedata.category(c) != "Cf")
    if _secret_query(_norm):
        return None, _err(
            "refused",
            "secret-shaped search refused, not echoed")
    return query, None


def _query_filter(rows, query):
    """(kept_rows, search_truncated_rows) for a gated
    query: visible-fields phrase / token-AND / exact
    handle, punctuation-only raw per-field.  Shared by
    _page and composite lists (ranked clan_rows) so every
    list on a door filters under the same scope."""
    q_raw = query.strip().lower()
    q = _fold(query)
    if not (q or q_raw):
        return list(rows), 0
    _tokens = q.split()
    _kept, _truncated_rows = [], 0
    for r in rows:
        _parts, _handles, _trunc = _search_fields(r)
        if _trunc:
            _truncated_rows += 1
        if q:
            _folded = [_fold(x) for x in _parts]
            if (any(q in x for x in _folded)
                    or all(any(t in x for x in _folded)
                           for t in _tokens)
                    or any(q == _fold(h)
                           for h in _handles)):
                _kept.append(r)
        elif any(q_raw in x.lower() for x in _parts):
            _kept.append(r)
    return _kept, _truncated_rows


def _page(rows, query="", page=1, limit=20):
    # Fold both sides like browse search: a list query for
    # "red-lions"/"apo" must find "Red Lions"/"Àpò" rows,
    # not silently page an empty list.  Matching is over
    # declared visible fields only (_search_fields), never
    # the whole dict repr: per-field folded phrase, or
    # token-AND across visible fields, or exact folded
    # handle equality.  A query that folds to nothing
    # (punctuation/format chars only) keeps the raw
    # per-field substring match over visible text instead
    # of matching every row.
    query, _qerr = _page_query_gate(query)
    if _qerr is not None:
        return None, _qerr
    rows, _truncated_rows = _query_filter(rows, query)
    # Pagination explicit, like browse/shops/catalog:
    # page<1, limit<1 or >50, page>10000, bool/fractional/
    # NaN/string/junk page or limit refuse by name — never
    # silently clamped to 1/50 or defaulted to 1/20.
    # ""/None are the named defaults (1/20).  A page past
    # the end of a non-empty list is not_found with the
    # totals, not an empty page dressed as the last one;
    # an empty list keeps ok rows=[] with page_beyond_end
    # named.  Error shape: (None, err_dict); callers return
    # the err dict unchanged.
    params = _browse_page_params(page, limit)
    if isinstance(params, dict):
        return None, params
    page, limit = params
    total = len(rows)
    pages = (total + limit - 1) // limit if total else 0
    if total and page > pages:
        return None, {**_err(
            "not_found",
            f"page {page} beyond end \u2014 {total} "
            f"entries, {pages} pages; refused, "
            "not clamped to last page"),
            "total": total, "pages": pages, "page": page,
            "limit": limit, "shown": 0,
            "query": query,
            "query_scope": "visible_fields+exact_handle",
            "search_truncated_rows": _truncated_rows,
            "not_shown": total, "has_more": False,
            "page_beyond_end": True, "silent_drops": 0}
    start = (page - 1) * limit
    shown_rows = rows[start:start + limit]
    return shown_rows, {
        "total": total, "page": page, "limit": limit,
        "query": query,
        "query_scope": "visible_fields+exact_handle",
        "search_truncated_rows": _truncated_rows,
        "pages": pages, "shown": len(shown_rows),
        "not_shown": total - len(shown_rows),
        "has_more": start + limit < total,
        "page_beyond_end": page > max(pages, 1),
        "silent_drops": 0}


#: Doors that consume page/limit.  Every other door refuses
#: a non-default page/limit by name (global gate in
#: dispatch) instead of executing with junk pagination
#: silently ignored — a write with page="junk"/limit=999
#: must not charge.
_PAGINATED_ACTIONS = frozenset((
    "catalog", "market", "browse", "shops", "shop", "land",
    "clans", "clan_board", "alliances",
    "alliance_board", "wars",
    "tournaments",
    "tournament", "ranked_board", "ranked", "duels",
    "war_board", "season_board", "leaderboard", "history",
    "suggestions", "units", "vehicles", "armoury",
    "movement", "rewards", "next_actions"))


def _page_composite(rows, query="", page=1, limit=20):
    """_page for one list of a composite door (armoury):
    beyond-end of THIS list is named in its meta, never an
    error that kills the sibling list's real page."""
    shown, meta = _page(rows, query, page, limit)
    if shown is None:
        if not meta.get("page_beyond_end"):
            return None, meta
        meta = {k: meta[k] for k in (
            "total", "pages", "page", "limit", "shown",
            "query", "query_scope", "search_truncated_rows",
            "not_shown", "has_more",
            "page_beyond_end", "silent_drops")}
        return [], meta
    return shown, meta


def _store_preflight(store_path):
    """Canonicalize once + refuse unsafe store shapes by name.

    Returns (pinned_path_str, None) or (None, err_dict).
    Refuses: unresolvable path, non-regular/hardlinked store,
    planted lock symlink/non-regular/hardlinked lock, lock
    name too long, NFS/SMB filesystem (flock does not reliably
    exclude across hosts; multi-host shared store unsupported),
    absent fcntl. FUSE named residual: flock semantics vary.
    """
    if store_path and not isinstance(store_path, str):
        return None, _err("bad_input",
                          "store_path must be text")
    try:
        _lock_timeout_s()
    except _StorePathError as exc:
        return None, _err("store_lock_timeout_invalid",
                          str(exc))
    try:
        import fcntl  # noqa: F401
    except ImportError:
        return None, _err(
            "store_lock_unavailable",
            "fcntl absent — refusing to run without "
            "interprocess exclusion")
    try:
        path = _store_path(store_path)
    except _StorePathError as exc:
        return None, _err("store_path_unresolvable", str(exc))
    if len(path.name) > 250:
        return None, _err(
            "store_path_unresolvable",
            "store basename too long for lock file")
    import stat as _stat
    try:
        st = path.stat()
    except OSError:
        st = None
    if st is not None:
        if not _stat.S_ISREG(st.st_mode):
            return None, _err(
                "store_refused",
                "store is not a regular file — named, "
                "not reset")
        if st.st_nlink > 1:
            return None, _err(
                "store_hardlinked",
                "hardlinked store aliases refused; remove "
                "the extra link")
    lock_path = Path(str(path) + ".lock")
    try:
        lst = lock_path.lstat()
    except OSError:
        lst = None
    if lst is not None and (not _stat.S_ISREG(lst.st_mode)
                            or lst.st_nlink != 1):
        return None, _err(
            "store_lock_refused",
            "lock file is a symlink or non-regular — "
            "refusing to flock an alias")
    try:
        fst = os.statvfs(path.parent if path.parent.exists()
                         else Path.home())
        if fst.f_type in (0x6969, 0x517B, 0xFF534D42):
            return None, _err(
                "store_refused",
                "store on NFS/SMB — flock does not "
                "exclude across hosts; unsupported")
    except (OSError, AttributeError):
        pass
    return str(path), None


def _store_path(store_path: str = "") -> Path:
    raw = store_path or os.environ.get("NM_SEPTORCH_STORE", "")
    if not store_path and raw and (raw != raw.strip()
                                   or "$" in raw):
        raise _StorePathError(
            "store_path_unresolvable: NM_SEPTORCH_STORE has "
            "whitespace or unexpanded $VAR")
    base = Path(raw) if raw else \
        Path.home() / ".nomorals" / "septorch.json"
    return _canonical_store_path(base)


def _empty() -> dict[str, Any]:
    return {"players": {}, "ledger": [], "ops": {},
            "inflation_index": 1.0, "shop_sales": 0,
            "land_owners": {}, "land_counter": {},
            "clans": {}, "wars": {}, "war_counter": 0,
            "alliances": {}, "tournaments": {},
            "tourney_counter": 0, "duels": {}, "duel_counter": 0,
            "ranked_queue": {}, "ranked_last_pair": {},
            "season_id": None, "season_archive": [],
            "captives": {}, "suggestions": {}, "ux_buttons": {},
            "identity_links": {}, "link_challenges": {},
            "suggestion_counter": 0, "rebalance_last_at": 0.0,
            "last_hash": "genesis"}


def _load(path: Path) -> dict[str, Any]:
    # Pinned path only: never re-resolve inside an operation
    # (a retargeted symlink must not redirect the read).
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty()
    except (OSError, ValueError):
        return {"_corrupt": True}
    if not isinstance(data, dict) or "players" not in data:
        return {"_corrupt": True}
    base = _empty()
    base.update(data)
    return base


def _save(path: Path, state: dict[str, Any],
          _bootstrap: bool = False) -> None:
    """Atomic whole-state write.

    Unique temp per writer: the old shared ``<store>.tmp``
    let a writer outside the flock (or a second process)
    clobber/replace another writer's temp mid-write — lost
    update or torn state. Serialize first (a dumps failure
    leaves no temp), fsync, replace, clean up on failure.
    Callers still hold _LOCK + _store_lock for RMW atomicity;
    unique temps only remove the temp-file race itself. The
    path is the pinned canonical target (never re-resolved
    here), so a symlinked store saves through to its target
    and the link survives. A hardlinked store (nlink > 1)
    refuses by name: two names would flock two lock files and
    os.replace would fork the aliases into divergent ledgers.
    Before replace, a lock held by this thread is re-verified
    against the lock path; if it was unlinked/replaced
    mid-hold the commit aborts instead of writing unlocked.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(state, sort_keys=True)
    try:
        _sst = path.stat()
    except OSError:
        _sst = None
    if _sst is not None:
        import stat as _stat
        if not _stat.S_ISREG(_sst.st_mode):
            raise _StorePathError(
                "store_refused: store is not a regular file")
        if _sst.st_nlink > 1:
            raise _StorePathError(
                "store_hardlinked: hardlinked store aliases "
                "refused; remove the extra link")
    _live_modes = []
    _orphan = False
    for _lp, _dev, _ino, _mode in getattr(
            _HELD_LOCKS, "stack", []):
        if _lp == str(path) + ".lock":
            try:
                _lst = Path(_lp).stat()
            except OSError:
                _lst = None
            if _lst is not None and (
                    _lst.st_dev, _lst.st_ino) == (_dev, _ino):
                _live_modes.append(_mode)
            else:
                _orphan = True
    if "ex" not in _live_modes and not _bootstrap:
        # No live exclusive hold: saving would write while
        # readers/writers are unexcluded (shared snapshot
        # hold, orphaned lock, or no lock at all).
        raise _StorePathError(
            "store_lock_lost: no live exclusive lock held "
            "for save; commit aborted"
            if _orphan else
            "store_lock_refused: save without live "
            "exclusive lock; commit aborted")
    fd, tmp = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".",
        suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, path.stat().st_mode & 0o777)
        except OSError:
            pass  # new store keeps mkstemp 0600
        if _COMMIT_GUARD.get():
            _cerr, _cages = _commit_quote_verdict()
            if _cerr is not None:
                raise _StaleQuoteCommit(_cerr)
        os.replace(tmp, path)
        try:
            dfd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _new_player(name: str) -> dict[str, Any]:
    return {"name": name, "wallet_kobo": STARTING_NGN * 100,
            "bank_kobo": 0, "safe_kobo": 0, "tickets": 0,
            "bunker_level": 0, "shield_until": 0.0,
            "insurance_until": 0.0, "icu": False, "hp": 100,
            "positions": [], "holdings": {}, "land": [],
            "inventory": {}, "army": {}, "last_nuke_at": 0.0,
            "depot_kobo": 0, "depot_items": {},
            "last_assassin_at": 0.0,
            "assassin_immune_until": 0.0,
            "clan": "", "season_points": 0, "rating": RANKED_START,
            "ranked_wins": 0, "ranked_losses": 0,
            "ranked_draws": 0,
            "season_claimed": -1, "settings": {},
            "vehicles": {}, "awakening_level": 0,
            "location": "nigeria", "move_ready_at": 0.0,
            "last_kidnap_at": 0.0, "kidnap_immune_until": 0.0,
            "daily_last_period": -1, "daily_streak": 0,
            "decorations": {}, "businesses": {},
            "business_last_collect": 0.0, "tool_levels": {},
            "petroleum": {"rigs": {}, "level": 1,
                          "last_collect": 0.0, "drills": 0,
                          "collects": 0},
            "hunt_last_at": 0.0, "hunt_count": 0,
            "hunt_log": [], "faucet_log": [],
            "pending_faucet_ngn": 0,
            "joined_at": _iso(_now()), "joined_ts": _now()}


def _receipt(state: dict[str, Any], player: str, action: str,
             detail: dict[str, Any], op_id: str,
             fp: str = "") -> dict[str, Any]:
    _links = [v for v in (state.get("identity_links")
                          or {}).values()
              if isinstance(v, dict)]
    _linked = any(v.get("canonical") == _canon(player)
                  for v in _links)
    _live_m = next((_live_stamp(v) for v in _links
                    if v.get("canonical") == _canon(player)
                    and _live_stamp(v)), "")
    _bridge = _bridge_receipt(
        "septorch", _canon(player), action, op_id=op_id,
        detail=detail, prev_hash=state["last_hash"],
        registry_canonical=_live_m,
        basis="operator_attested" if _linked else "local_only",
        at=_iso(_now()))
    body = {"player": player, "action": action, "detail": detail,
            "op_id": op_id, "at": _iso(_now()),
            "prev": state["last_hash"],
            "bridge": _bridge if _bridge.get("ok") else None}
    digest = hashlib.sha256(
        json.dumps(body, sort_keys=True).encode()).hexdigest()
    entry = {**body, "hash": digest}
    state["ledger"].append(entry)
    state["last_hash"] = digest
    if op_id:
        _rec = {"hash": digest, "fp": fp}
        if isinstance(detail, dict):
            for _k in _OP_INTENT_KEYS:
                if detail.get(_k) not in (None, ""):
                    _rec[_k] = detail[_k]
        state["ops"][f"{len(player)}:{player}|{action}|"
                     f"{op_id}"] = _rec
    return {"receipt_hash": digest,
            "ledger_len": len(state["ledger"]),
            "bridge": body["bridge"]}


def _tier(rating: Any) -> str:
    try:
        r = float(rating)
    except (TypeError, ValueError):
        r = RANKED_START
    for floor, name in _TIERS:
        if r >= floor:
            return name
    return "Bronze"


def _elo(ra: float, rb: float, score_a: float):
    """Elo deltas (K=32); score_a 1 win / 0.5 draw / 0 loss."""
    ea = 1 / (1 + 10 ** ((rb - ra) / 400))
    da = round(RANKED_K * (score_a - ea))
    db = round(RANKED_K * ((1 - score_a) - (1 - ea)))
    return da, db


def _shares(state, p):
    """Gang treasury + federation vault shares for one player.

    Economy wiring: clan/federation money is part of the
    player's economic picture, named as shares — never silently
    merged into wallet cash, never double-counted (treasury and
    vault stay collective until a split/payout moves them)."""
    clan_share = fed_share = 0
    clan_name = fed_name = ""
    if isinstance(state, dict):
        clans = state.get("clans", {}) or {}
        ckey = p.get("clan", "")
        clan = clans.get(ckey) if ckey else None
        if clan and clan.get("members"):
            clan_share = (clan.get("treasury_kobo", 0)
                          // len(clan["members"]))
            clan_name = clan.get("name", ckey)
            akey = clan.get("alliance", "")
            al = (state.get("alliances", {}) or {}).get(akey)
            if al and al.get("clans"):
                fed_share = (al.get("vault_kobo", 0)
                             // len(al["clans"])
                             // max(1, len(clan["members"])))
                fed_name = al.get("name", akey)
    return clan_share, fed_share, clan_name, fed_name


def _public(p: dict[str, Any],
            state: dict[str, Any] | None = None) -> dict[str, Any]:
    clan_share, fed_share, clan_name, fed_name = _shares(state, p)
    cash = (p["wallet_kobo"] + p["bank_kobo"] + p["safe_kobo"]
            + p.get("depot_kobo", 0))
    return {
        "player": p["name"],
        "wallet_ngn": _ngn(p["wallet_kobo"]),
        "bank_ngn": _ngn(p["bank_kobo"]),
        "safe_ngn": _ngn(p["safe_kobo"]),
        "depot_ngn": _ngn(p.get("depot_kobo", 0)),
        "depot_items": p.get("depot_items", {}),
        "net_worth_ngn": _ngn(cash),
        "gang_treasury_share_ngn": _ngn(clan_share),
        "federation_vault_share_ngn": _ngn(fed_share),
        "net_worth_with_shares_ngn": _ngn(
            cash + clan_share + fed_share),
        "gang": clan_name, "federation": fed_name,
        "settings": _settings_of(p),
        "tickets": p["tickets"], "bunker_level": p["bunker_level"],
        "shield_active": p["shield_until"] > _now(),
        "insurance_active": p["insurance_until"] > _now(),
        "icu": p["icu"], "hp": p["hp"],
        "holdings": p["holdings"], "land": p["land"],
        "inventory": p["inventory"],
        "army": p.get("army", {}),
        "army_power": _army_power(p),
        "vehicles": p.get("vehicles", {}),
        "awakening_level": int(p.get("awakening_level", 0) or 0),
        "awakening_tier": (
            AWAKENING_TIERS[int(p.get("awakening_level", 0) or 0) - 1]
            ["tier"] if int(p.get("awakening_level", 0) or 0)
            else "none"),
        "location": p.get("location", "nigeria"),
        "daily_streak": int(p.get("daily_streak", 0) or 0),
        "decorations": sorted((p.get("decorations") or {})),
        "businesses": p.get("businesses", {}),
        "petroleum_rigs": {
            c: r.get("wet", 0) for c, r in
            ((p.get("petroleum") or {}).get("rigs") or {}).items()},
        "pending_faucet_ngn": int(
            p.get("pending_faucet_ngn", 0) or 0),
        "open_positions": len(p["positions"]),
        "clan": p.get("clan", ""),
        "season_points": p.get("season_points", 0),
        "rating": p.get("rating", RANKED_START),
        "tier": _tier(p.get("rating", RANKED_START)),
        "ranked_record": {"wins": p.get("ranked_wins", 0),
            "losses": p.get("ranked_losses", 0),
            "draws": p.get("ranked_draws", 0)},
        "real_money": False,
    }


def _season_id(now: float | None = None) -> int:
    return int(((now or _now()) - SEASON_EPOCH)
               // (SEASON_DAYS * 86400))


def _season_window(sid: int) -> dict[str, Any]:
    start = SEASON_EPOCH + sid * SEASON_DAYS * 86400
    return {"season_id": sid, "starts_at": _iso(start),
            "ends_at": _iso(start + SEASON_DAYS * 86400),
            "days": SEASON_DAYS}


def _roll_season(state: dict[str, Any]) -> bool:
    """Lazy rollover: freeze standings, reset points, never
    lose. Returns True when state changed — callers must
    persist, else the next writer reloads pre-roll totals
    and adds new-season points onto them."""
    sid = _season_id()
    if type(state.get("season_id")) not in (int, float) \
            and state.get("season_id") is not None:
        return False
    if state.get("season_id") is None:
        state["season_id"] = sid
        return True
    if sid <= state["season_id"]:
        return False
    _players = state.get("players")
    if type(_players) is not dict:
        return False
    rows = sorted(
        ({"player": p["name"],
          "points": p.get("season_points", 0)}
         for p in _players.values()
         if type(p) is dict
         and type(p.get("name")) is str
         and _finite_num(p.get("season_points", 0))
         and p.get("season_points", 0) > 0),
        key=lambda r: (-r["points"], r["player"]))
    body = {"season_id": state["season_id"], "standings": rows,
            "archived_at": _iso(_now())}
    body["hash"] = hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()
    state.setdefault("season_archive", []).append(body)
    for p in _players.values():
        if type(p) is not dict:
            continue
        p["season_points"] = 0
        r = p.get("rating", RANKED_START)
        if _finite_num(r):
            p["rating"] = RANKED_START + \
                (r - RANKED_START) // 2
    _clans = state.get("clans")
    for c in (_clans.values()
              if type(_clans) is dict else ()):
        if type(c) is not dict:
            continue
        r = c.get("rating", RANKED_START)
        if _finite_num(r):
            c["rating"] = RANKED_START + \
                (r - RANKED_START) // 2
    state["season_id"] = sid
    return True



def _pub_dict(v):
    return v if type(v) is dict else {}


def _pub_str(v, default=""):
    return v if type(v) is str else default


def _pub_text(v, default="", _strict=False):
    """Output free text: exact str, secret-shaped values
    redacted never echoed (legit names render).  Internal
    lookup keys stay raw via _pub_str; only emitted
    fields pass here."""
    return _redact_secret_text(v, _strict=_strict) \
        if type(v) is str else default


def _corrupt_summary(rows, scope="filtered_pre_query_pre_page",
                     policy="builder_safe_defaults"):
    """Door corrupt naming, one closed vocab with the
    builders: field junk safe-defaults with
    corrupt_fields (builder_corrupt_fields); doors
    that refuse record junk use error_kind
    store_corrupt (policy names which, per door).
    Summary always present (clean = zeros), scope
    named exactly: filtered rows, pre-query, pre-page
    for list doors; all player rows pre-page for
    history.  Never a second vocabulary."""
    bad = [r for r in rows if type(r) is dict
           and r.get("corrupt_fields")]
    fields = sorted({f for r in bad
                     for f in r["corrupt_fields"]
                     if type(f) is str})
    return {"corrupt_rows": len(bad),
            "corrupt_rows_total": max(len(rows),
                                      len(bad)),
            "corrupt_fields": fields,
            "corrupt_scope": scope,
            "corrupt_naming": "builder_corrupt_fields",
            "corrupt_policy": policy}


def _pub_num(v, default=0):
    return v if _finite_num(v) else default


def _pub_str_list(v):
    if type(v) not in (list, tuple):
        return []
    return [x for x in v[:512] if type(x) is str]


def _pub_players(state):
    pl = _pub_dict(state).get("players")
    return pl if type(pl) is dict else {}


def _pub_name_text(v, default=""):
    """Name-field text: whole-string keyword+digits is
    a chosen public name and renders; anything else
    secret-shaped redacts like free text."""
    if type(v) is not str:
        return default
    return v if _name_shaped(v) \
        else _redact_secret_text(v)


def _pub_name(state, key):
    rec = _pub_players(state).get(key) \
        if type(key) is str else None
    if type(rec) is dict and type(rec.get("name")) is str \
            and rec["name"].strip():
        return _pub_name_text(rec["name"])
    return _pub_name_text(key) \
        if type(key) is str else ""


def _pub_clan_name(state, key):
    if type(key) is not str:
        return ""
    name = _clan_display(state, key)
    return _pub_name_text(name) \
        if type(name) is str \
        else _pub_name_text(key)


def _pub_iso(v):
    if not _finite_num(v):
        return None
    try:
        return _iso(v)
    except (OverflowError, OSError, ValueError):
        return None


def _pub_corrupt(rec, spec):
    """Present-but-junk field names (missing = legacy
    default, not corruption).  spec: field -> checker.
    Non-spec fields are named unknown:<field> only when
    junk-typed (nested containers, non-finite, exotic
    types) — legit extra scalar/str-list/str-dict
    fields stay invisible, junk cannot hide off-spec."""
    if type(rec) is not dict:
        return ["record"]
    bad = [f for f, ok in spec.items()
           if f in rec and not ok(rec[f])]
    for f, v in rec.items():
        if f in spec or type(f) is not str:
            continue
        if v is None or type(v) is bool:
            continue
        if type(v) is str and len(v) <= 512:
            continue
        if type(v) is int and abs(v) <= 10 ** 15:
            continue
        if type(v) is float and _finite_num(v) \
                and abs(v) <= 10 ** 15:
            continue
        if type(v) in (list, tuple) and len(v) <= 512 \
                and all(type(x) is str
                        and len(x) <= 512 for x in v):
            continue
        if type(v) is dict and len(v) <= 512 and all(
                type(k) is str and len(k) <= 512 and (
                    x is None or type(x) is bool
                    or (type(x) is str
                        and len(x) <= 512)
                    or (type(x) is int
                        and abs(x) <= 10 ** 15)
                    or (type(x) is float
                        and _finite_num(x)
                        and abs(x) <= 10 ** 15))
                for k, x in v.items()):
            continue
        bad.append("unknown:" + f)
    return sorted(bad)


def _is_str(v):
    return type(v) is str


def _is_str_list(v):
    return type(v) in (list, tuple) and all(
        type(x) is str for x in v)


def _history_public(e):
    """One ledger entry as a public row: allowlisted
    fields, detail deep-redacted copy, junk-typed
    fields named corrupt_fields (closed vocab)."""
    if type(e) is not dict:
        return {"player": "", "action": "", "at": "",
                "hash": "", "prev": "", "op_id": "",
                "bridge": {},
                "detail": {},
                "corrupt_fields": ["record"],
                "corrupt_naming":
                    "builder_corrupt_fields"}
    bad = []
    out = {}
    _counter = [0]
    for f in ("player", "action", "at", "hash", "prev",
              "op_id"):
        v = e.get(f)
        if type(v) is str:
            out[f] = _redact_secret_text(
                v, _counter, _strict=f != "player")
        else:
            out[f] = ""
            if f in e:
                bad.append(f)
    _bridge = e.get("bridge")
    if type(_bridge) is dict:
        out["bridge"] = _public_copy(
            _bridge, _counter, _free=True)
    elif type(_bridge) is str:
        out["bridge"] = _redact_secret_text(
            _bridge, _counter, _strict=True)
    else:
        out["bridge"] = {}
        if "bridge" in e:
            bad.append("bridge")
    detail = e.get("detail", {})
    if type(detail) is dict:
        out["detail"] = _public_copy(
            detail, _counter, _free=True)
        if _counter[0]:
            out["secret_redactions"] = _counter[0]
    else:
        out["detail"] = {}
        bad.append("detail")
    if bad:
        out["corrupt_fields"] = sorted(bad)
        out["corrupt_naming"] = "builder_corrupt_fields"
    return out



def _ranked_clan_public(state, key, clan):
    """Ranked clan_rows builder: emitted name/id pass
    _pub_text at build time (not boundary-only), junk
    fields safe-default + corrupt_fields named, same
    closed vocab as _clan_public.  Door policy stays
    door_refuses_record_junk for record junk it checks;
    builder naming covers the rest (bounds/magnitude)."""
    c = _pub_dict(clan)
    bad = _pub_corrupt(clan, {
        "name": _is_str,
        "rating": lambda v: _finite_num(v)
        and 0 <= v <= 100000,
        "tourney_wins": lambda v: type(v) is int
        and 0 <= v <= 10 ** 9})
    if type(key) is not str:
        bad = sorted(set(bad) | {"canonical_id"})
    rating = c.get("rating", RANKED_START)         if _finite_num(c.get("rating", RANKED_START))         and 0 <= c.get("rating", RANKED_START) <= 100000         else RANKED_START
    out = {"clan": _pub_clan_name(state, key)
           if type(key) is str else "",
           "canonical_id": _pub_name_text(key),
           "rating": rating, "tier": _tier(rating),
           "tourney_wins": c.get("tourney_wins", 0)
           if type(c.get("tourney_wins", 0)) is int
           and 0 <= c.get("tourney_wins", 0) <= 10 ** 9
           else 0}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = "builder_corrupt_fields"
    return out


def _war_clan_public(state, key, clan):
    """War-board clan row builder, same naming contract
    as _ranked_clan_public."""
    c = _pub_dict(clan)
    bounded = lambda v: type(v) is int         and 0 <= v <= 10 ** 9
    bad = _pub_corrupt(clan, {
        "name": _is_str, "war_wins": bounded,
        "war_losses": bounded, "war_draws": bounded,
        "members": _is_str_list})
    if type(key) is not str:
        bad = sorted(set(bad) | {"canonical_id"})
    w = c.get("war_wins", 0) if bounded(
        c.get("war_wins", 0)) else 0
    d = c.get("war_draws", 0) if bounded(
        c.get("war_draws", 0)) else 0
    out = {"clan": _pub_clan_name(state, key)
           if type(key) is str else "",
           "canonical_id": _pub_name_text(key),
           "wins": w,
           "losses": c.get("war_losses", 0) if bounded(
               c.get("war_losses", 0)) else 0,
           "draws": d, "war_points": w * 3 + d,
           "members": len(set(_pub_str_list(
               c.get("members", []))))}
    _mem = c.get("members", [])
    if type(_mem) in (list, tuple) and (
            len(_mem) > 512
            or len(set(_pub_str_list(_mem)))
            != len(_pub_str_list(_mem))):
        bad = sorted(set(bad) | {"members"})
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = "builder_corrupt_fields"
    return out


def _door_summary(action, store_path, clan_name=""):
    _st = {}
    try:
        if store_path and _store_path(
                store_path).exists():
            _st = _locked_snapshot(store_path)
    except Exception:
        _st = {"_corrupt": True}
    if type(_st) is not dict or _st.get("_corrupt"):
        _bad = {"corrupt_rows": 1,
                "corrupt_rows_total": 1,
                "corrupt_fields": ["record"],
                "corrupt_scope": "store_unreadable",
                "corrupt_naming":
                    "builder_corrupt_fields",
                "corrupt_policy":
                    "door_refuses_record_junk"}
        return ({"clan_" + k: v
                 for k, v in _bad.items()}
                if action == "ranked_board" else _bad)
    _ck = None
    if clan_name and str(clan_name).strip():
        try:
            _ck, _amb = _resolve_clan_key(
                _st, str(clan_name))
            if _amb:
                _ck = None
        except Exception:
            _ck = None
    return (_ranked_clan_summary(_st, _ck)
            if action == "ranked_board"
            else _war_clan_summary(_st, _ck))


def _ranked_clan_summary(state, bkey=None):
    """Clan corrupt summary for ranked doors, exact on
    every refusal (bad page/query/clan/player junk),
    never absent, never a misleading zero."""
    clans = state.get("clans") if type(state) is dict \
        else None
    items = [(k, c) for k, c in clans.items()
             if not bkey or k == bkey] \
        if type(clans) is dict else []
    rows = [_ranked_clan_public(state, k, c)
            for k, c in items]
    return {"clan_" + k: v for k, v in
            _corrupt_summary(
                rows,
                scope=("filtered_clan_pre_query_pre_page" if bkey
                       else "global_all_clans_pre_query_pre_page"),
                policy="door_refuses_record_junk"
            ).items()}


def _war_clan_summary(state, ckey=None):
    clans = state.get("clans") if type(state) is dict \
        else None
    items = [(k, c) for k, c in clans.items()
             if not ckey or k == ckey] \
        if type(clans) is dict else []
    rows = [_war_clan_public(state, k, c)
            for k, c in items]
    return _corrupt_summary(
        rows,
        scope=("filtered_clan_pre_query_pre_page" if ckey
               else "global_all_clans_pre_query_pre_page"),
        policy="door_refuses_record_junk")


def _clan_public(state: dict[str, Any], clan: dict[str, Any],
                 ) -> dict[str, Any]:
    """Total/safe: junk-typed fields render defaults and
    are named in corrupt_fields, never crash or echo."""
    c = _pub_dict(clan)
    players = _pub_players(state)
    members = _pub_str_list(c.get("members"))
    points = sum(_pub_num(_pub_dict(players.get(m)).get(
        "season_points", 0)) for m in members)
    rating = _pub_num(c.get("rating", RANKED_START),
                      RANKED_START)
    bad = _pub_corrupt(clan, {
        "name": _is_str, "leader": _is_str,
        "members": _is_str_list, "officers": _is_str_list,
        "treasury_kobo": _finite_num,
        "war_wins": _finite_num, "war_losses": _finite_num,
        "war_draws": _finite_num, "alliance": _is_str,
        "rating": _finite_num, "tourney_wins": _finite_num})
    out = {"clan": _pub_name_text(c.get("name"))
           if _is_str(c.get("name"))
           and c["name"].strip() else "",
           "leader": _pub_text(c.get("leader")),
           "members": [_pub_name(state, m) for m in members],
           "member_count": len(members),
           "officers": [_pub_text(x) for x in
                        _pub_str_list(c.get("officers"))],
           "treasury_ngn": _ngn(_pub_num(
               c.get("treasury_kobo", 0))),
           "season_points": points,
           "war_record": {
               "wins": _pub_num(c.get("war_wins", 0)),
               "losses": _pub_num(c.get("war_losses", 0)),
               "draws": _pub_num(c.get("war_draws", 0))},
           "alliance": _pub_text(c.get("alliance")),
           "rating": rating, "tier": _tier(rating),
           "tourney_wins": _pub_num(c.get("tourney_wins", 0)),
           "created_at": c.get("created_at")
           if _finite_num(c.get("created_at"))
           else _pub_text(c.get("created_at")) or None,
           "real_money": False}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = \
            "builder_corrupt_fields"
    return out


def _war_public(state: dict[str, Any], war: dict[str, Any],
                ) -> dict[str, Any]:
    w = _pub_dict(war)
    atk = _pub_str(w.get("attacker"))
    dfn = _pub_str(w.get("defender"))
    scores = _pub_dict(w.get("scores"))
    stake = _pub_num(w.get("stake_kobo", 0))
    bad = _pub_corrupt(war, {
        "id": _is_str, "status": _is_str,
        "attacker": _is_str, "defender": _is_str,
        "stake_kobo": _finite_num,
        "scores": lambda v: type(v) is dict and all(
            _finite_num(x) for x in v.values()),
        "strike_count": _finite_num,
        "declared_at": _finite_num,
        "accept_deadline": _finite_num,
        "ends_at": lambda v: v is None or _finite_num(v),
        "winner": lambda v: v is None or _is_str(v),
        "settled_how": lambda v: v is None or _is_str(v),
        "hash": lambda v: v is None or _is_str(v)})
    out = {"war_id": _pub_text(w.get("id")),
           "status": _pub_text(w.get("status")),
           "attacker": _pub_clan_name(state, atk),
           "defender": _pub_clan_name(state, dfn),
           "stake_ngn_each": _ngn(stake),
           "pot_ngn": _ngn(stake * 2),
           "burn_pct": WAR_BURN_PCT,
           "scores": {_pub_clan_name(state, atk):
                      _pub_num(scores.get(atk, 0)),
                      _pub_clan_name(state, dfn):
                      _pub_num(scores.get(dfn, 0))},
           "strikes": _pub_num(w.get("strike_count", 0)),
           "declared_at": _pub_iso(w.get("declared_at")),
           "accept_deadline": _pub_iso(
               w.get("accept_deadline")),
           "ends_at": _pub_iso(w.get("ends_at")),
           "winner": (_pub_clan_name(state, w["winner"])
                      if _is_str(w.get("winner"))
                      and w["winner"] else None),
           "settled_how": _pub_text(
            w.get("settled_how"), _strict=True)
           or None,
           "hash": _pub_text(w.get("hash")) or None,
           "real_money": False}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = \
            "builder_corrupt_fields"
    return out


def _open_war(state: dict[str, Any], clan_key: str):
    for war in state.get("wars", {}).values():
        if isinstance(war, dict) and war.get(
                "status") in ("challenged", "active") and \
                clan_key in (war.get("attacker"),
                             war.get("defender")):
            return war
    return None


def _settle_war(state: dict[str, Any], war: dict[str, Any],
                how: str) -> None:
    """Idempotent settlement: escrow already deducted both sides.
    Winner takes pot minus burn sink; draw refunds both full.
    Status guard makes a second settle a no-op — never double-pay."""
    if war["status"] not in ("active",):
        return
    clans = state.get("clans", {})
    atk, dfn = war["attacker"], war["defender"]
    sa = war["scores"].get(atk, 0)
    sd = war["scores"].get(dfn, 0)
    if how == "surrender":
        winner = war["surrender_winner"]
    elif sa == sd:
        winner = ""
    else:
        winner = atk if sa > sd else dfn
    stake = war["stake_kobo"]
    if winner:
        payout = stake * 2 * (100 - WAR_BURN_PCT) // 100
        if winner in clans:
            clans[winner]["treasury_kobo"] += payout
            clans[winner]["war_wins"] = \
                clans[winner].get("war_wins", 0) + 1
            for m in clans[winner]["members"]:
                if m in state["players"]:
                    state["players"][m]["season_points"] = \
                        state["players"][m].get(
                            "season_points", 0) + 25
        loser = dfn if winner == atk else atk
        if loser in clans:
            clans[loser]["war_losses"] = \
                clans[loser].get("war_losses", 0) + 1
        war["payout_ngn"] = _ngn(payout)
        war["burn_ngn"] = _ngn(stake * 2 - payout)
    else:
        for k in (atk, dfn):
            if k in clans:
                clans[k]["treasury_kobo"] += stake
                clans[k]["war_draws"] = \
                    clans[k].get("war_draws", 0) + 1
        war["payout_ngn"] = _ngn(stake)
        war["burn_ngn"] = 0.0
    if atk in clans and dfn in clans:
        ra = clans[atk].get("rating", RANKED_START)
        rb = clans[dfn].get("rating", RANKED_START)
        score = 0.5 if not winner else (1 if winner == atk else 0)
        da, db = _elo(ra, rb, score)
        clans[atk]["rating"] = ra + da
        clans[dfn]["rating"] = rb + db
        war["rating_delta"] = {atk: da, dfn: db}
    war["status"] = "settled"
    war["winner"] = winner
    war["settled_how"] = how
    war["settled_at"] = _now()
    body = {k: war[k] for k in ("id", "attacker", "defender",
            "stake_kobo", "scores", "winner", "settled_how")}
    war["hash"] = hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()


def _lazy_wars(state: dict[str, Any]) -> bool:
    """Expire stale challenges (refund attacker) and settle
    finished wars on any touch. Returns True if state changed."""
    now = _now()
    changed = False
    clans = state.get("clans", {})
    _wars = state.get("wars", {})
    if not isinstance(_wars, dict) or \
            not isinstance(clans, dict):
        return False
    for war in _wars.values():
        if not isinstance(war, dict) or not isinstance(
                war.get("status"), str):
            continue
        if war["status"] == "challenged" and isinstance(
                war.get("accept_deadline"),
                (int, float)) and \
                now > war["accept_deadline"]:
            if war.get("attacker") in clans and \
                    isinstance(war.get("stake_kobo"),
                               (int, float)) and \
                    isinstance(clans[war["attacker"]],
                               dict):
                clans[war["attacker"]]["treasury_kobo"] = \
                    clans[war["attacker"]].get(
                        "treasury_kobo", 0) + \
                    war["stake_kobo"]
            war["status"] = "expired"
            war["settled_how"] = "accept_window_expired_refund"
            changed = True
        elif war["status"] == "active" and war.get("ends_at") \
                and now > war["ends_at"]:
            _settle_war(state, war, "time_score")
            changed = True
    return changed



# ------------------------------------------------- alliances/tourney/ranked
def _alliance_public(state, al):
    a = _pub_dict(al)
    clans = _pub_dict(_pub_dict(state).get("clans"))
    members = [k for k in _pub_str_list(a.get("clans"))
               if k in clans]
    points = 0
    member_count = 0
    wins = losses = 0
    ratings = []
    for k in members:
        c = _pub_dict(clans.get(k))
        ratings.append(_pub_num(
            c.get("rating", RANKED_START), RANKED_START))
        wins += _pub_num(c.get("war_wins", 0))
        losses += _pub_num(c.get("war_losses", 0))
        mem = _pub_str_list(c.get("members"))
        member_count += len(mem)
        points += sum(_pub_num(_pub_dict(
            _pub_players(state).get(m)).get(
                "season_points", 0)) for m in mem)
    rating = (round(sum(ratings) / len(ratings))
              if ratings else RANKED_START)
    founder = _pub_str(a.get("founder"))
    bad = _pub_corrupt(al, {
        "name": _is_str, "founder": _is_str,
        "clans": _is_str_list, "vault_kobo": _finite_num,
        "invites": lambda v: type(v) is dict,
        "created_at": lambda v: _finite_num(v) or _is_str(v)})
    out = {"alliance": _pub_text(a.get("name")),
           "founder_clan": _pub_clan_name(state, founder)
           if founder in clans else _pub_text(founder),
           "clans": [_pub_clan_name(state, k)
                     for k in members],
           "clan_count": len(members),
           "members": member_count,
           "vault_ngn": _ngn(_pub_num(a.get("vault_kobo", 0))),
           "season_points": points, "rating": rating,
           "tier": _tier(rating),
           "war_record": {"wins": wins, "losses": losses},
           "invites_pending": len(a["invites"])
           if type(a.get("invites")) is dict else 0,
           "created_at": a.get("created_at")
           if _finite_num(a.get("created_at"))
           else _pub_text(a.get("created_at")) or None,
           "real_money": False}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = \
            "builder_corrupt_fields"
    return out


def _lazy_alliances(state):
    now, changed = _now(), False
    _als = state.get("alliances", {})
    if not isinstance(_als, dict):
        return False
    for al in _als.values():
        if not isinstance(al, dict):
            continue
        inv = al.get("invites", {})
        if not isinstance(inv, dict):
            continue
        for k in [k for k, dl in inv.items()
                  if isinstance(dl, (int, float))
                  and now > dl]:
            del inv[k]; changed = True
    return changed


def _ex_ally_mark(state, clan_keys):
    until = _now() + EX_ALLY_WAR_COOLDOWN_S
    clans = state.get("clans", {})
    for a in clan_keys:
        if a in clans:
            ex = clans[a].setdefault("ex_allies", {})
            for b in clan_keys:
                if b != a:
                    ex[b] = until


def _tourney_public(state, t):
    rec = _pub_dict(t)
    entrants = _pub_str_list(rec.get("entrants"))
    entry = _pub_num(rec.get("entry_kobo", 0))
    matches = []
    raw_matches = rec.get("matches", [])
    if type(raw_matches) in (list, tuple):
        for m in raw_matches[:64]:
            mm = _pub_dict(m)
            ma, mb = _pub_str(mm.get("a")), _pub_str(
                mm.get("b"))
            mscores = _pub_dict(mm.get("scores"))
            matches.append({
                "a": _pub_clan_name(state, ma),
                "b": _pub_clan_name(state, mb),
                "scores": {
                    _pub_clan_name(state, ma):
                    _pub_num(mscores.get(ma, 0)),
                    _pub_clan_name(state, mb):
                    _pub_num(mscores.get(mb, 0))},
                "status": _pub_text(mm.get("status")),
                "winner": (_pub_clan_name(state, mm["winner"])
                           if _is_str(mm.get("winner"))
                           and mm["winner"] else None),
                "ends_at": _pub_iso(mm.get("ends_at"))})
    bad = _pub_corrupt(t, {
        "id": _is_str, "name": _is_str, "status": _is_str,
        "size": _finite_num, "entry_kobo": _finite_num,
        "entrants": _is_str_list, "seeds": _is_str_list,
        "round": _finite_num,
        "matches": lambda v: type(v) in (list, tuple)
        and all(type(x) is dict for x in v),
        "reg_deadline": _finite_num,
        "winner": lambda v: v is None or _is_str(v),
        "payout_ngn": lambda v: v is None or _finite_num(v),
        "hash": lambda v: v is None or _is_str(v)})
    out = {"tourney_id": _pub_text(rec.get("id")),
           "name": _pub_text(rec.get("name")),
           "status": _pub_text(rec.get("status")),
           "size": _pub_num(rec.get("size", 0)),
           "entry_ngn_each": _ngn(entry),
           "pot_ngn": _ngn(entry * len(entrants)),
           "burn_pct": WAR_BURN_PCT,
           "entrants": [_pub_clan_name(state, k)
                        for k in entrants],
           "seeds": [_pub_clan_name(state, k) for k in
                     _pub_str_list(rec.get("seeds"))],
           "round": _pub_num(rec.get("round", 0)),
           "matches": matches,
           "reg_deadline": _pub_iso(rec.get("reg_deadline")),
           "winner": (_pub_clan_name(state, rec["winner"])
                      if _is_str(rec.get("winner"))
                      and rec["winner"] else None),
           "payout_ngn": _pub_num(rec["payout_ngn"])
           if _finite_num(rec.get("payout_ngn")) else None,
           "hash": _pub_text(rec.get("hash")) or None,
           "real_money": False}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = \
            "builder_corrupt_fields"
    return out


def _open_tourney_clan(state, clan_key):
    for t in state.get("tournaments", {}).values():
        if t["status"] in ("registering", "running") and                 clan_key in t["entrants"]:
            return t
    return None


def _seed_order(keys):
    """Standard bracket seeding: 1vN, 2vN-1 ... interleaved."""
    if len(keys) <= 2:
        return list(keys)
    half = _seed_order(keys[::2]) + _seed_order(keys[1::2])
    return half


def _start_tourney(state, t):
    clans = state.get("clans", {})
    ranked = sorted(t["entrants"], key=lambda k: (
        -(clans[k].get("rating", RANKED_START)
          if k in clans else RANKED_START), k))
    t["seeds"] = ranked
    order = []
    lo, hi = 0, len(ranked) - 1
    while lo < hi:
        order += [ranked[lo], ranked[hi]]; lo += 1; hi -= 1
    if lo == hi:
        order.append(ranked[lo])
    t["status"] = "running"; t["round"] = 1
    t["matches"] = [_new_match(order[i], order[i + 1])
                    for i in range(0, len(order) - 1, 2)]


def _new_match(a, b):
    return {"a": a, "b": b, "scores": {a: 0, b: 0},
            "strikes_by": {}, "status": "active", "winner": None,
            "ends_at": _now() + TOURNEY_MATCH_HOURS * 3600}


def _finish_tourney(state, t, winner, runner):
    clans = state.get("clans", {})
    pot = t["entry_kobo"] * len(t["entrants"])
    payout = pot * (100 - WAR_BURN_PCT) // 100
    if winner in clans:
        clans[winner]["treasury_kobo"] += payout
        clans[winner]["tourney_wins"] =             clans[winner].get("tourney_wins", 0) + 1
        for m in clans[winner]["members"]:
            if m in state["players"]:
                state["players"][m]["season_points"] =                     state["players"][m].get("season_points", 0) + 50
    if winner in clans and runner in clans and runner != winner:
        ra = clans[winner].get("rating", RANKED_START)
        rb = clans[runner].get("rating", RANKED_START)
        da, db = _elo(ra, rb, 1)
        clans[winner]["rating"] = ra + da
        clans[runner]["rating"] = rb + db
    t["status"] = "settled"; t["winner"] = winner
    t["payout_ngn"] = _ngn(payout)
    t["burn_ngn"] = _ngn(pot - payout)
    body = {"id": t["id"], "entrants": t["entrants"],
            "winner": winner, "payout": payout}
    t["hash"] = hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()


def _advance_tourney(state, t):
    """Settle expired matches; build next round; crown winner.
    Tie on score: higher seed advances (named, bracket must move)."""
    if t["status"] != "running":
        return False
    changed, now = False, _now()
    seeds = t.get("seeds", [])
    for m in t["matches"]:
        if m["status"] == "active" and now > m["ends_at"]:
            sa, sb = m["scores"].get(m["a"], 0),                 m["scores"].get(m["b"], 0)
            if sa == sb:
                m["winner"] = (m["a"] if seeds.index(m["a"])
                               <= seeds.index(m["b"]) else m["b"])                     if m["a"] in seeds and m["b"] in seeds else m["a"]
                m["settled_how"] = "tie_higher_seed_advances"
            else:
                m["winner"] = m["a"] if sa > sb else m["b"]
                m["settled_how"] = "time_score"
            m["status"] = "settled"; changed = True
    if t["matches"] and all(m["status"] == "settled"
                            for m in t["matches"]):
        winners = [m["winner"] for m in t["matches"]]
        if len(winners) == 1:
            final = t["matches"][0]
            runner = final["b"] if final["winner"] == final["a"]                 else final["a"]
            _finish_tourney(state, t, winners[0], runner)
        else:
            t["round"] += 1
            t["matches"] = [_new_match(winners[i], winners[i + 1])
                            for i in range(0, len(winners) - 1, 2)]
        changed = True
    return changed


def _lazy_tourneys(state):
    now, changed = _now(), False
    clans = state.get("clans", {})
    for t in state.get("tournaments", {}).values():
        if not isinstance(t, dict) or not isinstance(
                t.get("status"), str) or not isinstance(
                t.get("entrants"), list):
            continue
        if t["status"] == "registering" and now > t.get(
                "reg_deadline", now + 1):
            n = len(t["entrants"])
            if n >= 4:
                keep = 16 if n >= 16 else 8 if n >= 8 else 4
                ranked = sorted(t["entrants"], key=lambda k: (
                    -(clans[k].get("rating", RANKED_START)
                      if k in clans else RANKED_START), k))
                for k in ranked[keep:]:  # trimmed: entry refunded
                    if k in clans:
                        clans[k]["treasury_kobo"] += t["entry_kobo"]
                t["entrants"] = ranked[:keep]
                _start_tourney(state, t)
            else:
                for k in t["entrants"]:
                    if k in clans:
                        clans[k]["treasury_kobo"] += t["entry_kobo"]
                t["status"] = "cancelled"
                t["settled_how"] = "reg_expired_refund_all"
            changed = True
        elif _advance_tourney(state, t):
            changed = True
    return changed


def _duel_public(state, d):
    rec = _pub_dict(d)
    chal = _pub_str(rec.get("challenger"))
    opp = _pub_str(rec.get("opponent"))
    scores = _pub_dict(rec.get("scores"))
    ratings = _pub_dict(rec.get("ratings"))
    stake = _pub_num(rec.get("stake_kobo", 0))
    bad = _pub_corrupt(d, {
        "id": _is_str, "status": _is_str,
        "challenger": _is_str, "opponent": _is_str,
        "stake_kobo": _finite_num,
        "scores": lambda v: type(v) is dict and all(
            _finite_num(x) for x in v.values()),
        "ratings": lambda v: type(v) is dict,
        "winner": lambda v: v is None or _is_str(v),
        "ends_at": lambda v: v is None or _finite_num(v),
        "hash": lambda v: v is None or _is_str(v)})
    out = {"duel_id": _pub_text(rec.get("id")),
           "status": _pub_text(rec.get("status")),
           "challenger": _pub_name(state, chal),
           "opponent": _pub_name(state, opp),
           "stake_ngn_each": _ngn(stake),
           "pot_ngn": _ngn(stake * 2),
           "burn_pct": WAR_BURN_PCT,
           "scores": {_pub_name(state, chal):
                      _pub_num(scores.get(chal, 0)),
                      _pub_name(state, opp):
                      _pub_num(scores.get(opp, 0))},
           "ratings": {_pub_name(state, chal):
                       _pub_num(ratings[chal])
                       if _finite_num(ratings.get(chal))
                       else None,
                       _pub_name(state, opp):
                       _pub_num(ratings[opp])
                       if _finite_num(ratings.get(opp))
                       else None},
           "winner": (_pub_name(state, rec["winner"])
                      if _is_str(rec.get("winner"))
                      and rec["winner"] else None),
           "rating_delta": (
               {_redact_secret_text(k): v
                for k, v in rec["rating_delta"].items()
                if type(k) is str}
               if type(rec.get("rating_delta")) is dict
               and all(_finite_num(v) for v in
                       rec["rating_delta"].values())
               else rec.get("rating_delta")
               if _finite_num(rec.get("rating_delta"))
               else None),
           "ends_at": _pub_iso(rec.get("ends_at")),
           "hash": _pub_text(rec.get("hash")) or None,
           "real_money": False}
    if bad:
        out["corrupt_fields"] = bad
        out["corrupt_naming"] = \
            "builder_corrupt_fields"
    return out


def _records_corrupt(records, kind, fields):
    """Malformed/duplicate-id records are store_corrupt by
    name, never a crash or a silent substitute."""
    if not isinstance(records, dict):
        return _err("store_corrupt", f"{kind} store corrupt")
    seen = set()
    for rid, rec in records.items():
        if not isinstance(rec, dict) \
                or rec.get("id") != rid or rid in seen \
                or any(not isinstance(rec.get(f), str)
                       or not rec.get(f) for f in fields):
            return _err("store_corrupt",
                        f"{kind} record {rid!r} corrupt — "
                        "nothing was used")
        seen.add(rid)
    return None


def _named_or_open(records, named, open_rec, kind):
    """(record, intent_source, err). A named id resolves
    exactly or refuses — never the open substitute."""
    if not named:
        if open_rec is None:
            return None, "open", _err(
                "not_found", f"no open {kind}")
        return open_rec, "open", None
    rec = records.get(named)
    if rec is None:
        return None, "named", _err(
            "not_found",
            f"no {kind} named {named} — no other {kind} "
            "was used")
    return rec, "named", None


def _id_candidates(item, query, symbol, prefix):
    """Named-id candidates from item/query/symbol.
    Returns (named, err): differing names refuse."""
    names = []
    for raw in (item, query, symbol):
        v = str(raw or "").strip()
        if v and v.lower().startswith(prefix):
            names.append(v)
    if len(set(names)) > 1:
        return "", _err("bad_input",
                        "item/query/symbol name different "
                        f"{prefix}ids — nothing was used")
    return (names[0] if names else ""), None


def _strike_slug(item, symbol, record_id):
    """Strike war-item slug from item or symbol.
    Returns (slug, err). symbol=nuke used to be silently
    ignored and a basic strike charged instead; item and
    symbol naming different items refuses. item naming
    the record itself is the id, not an item."""
    a = str(item or "").strip().lower()
    b = str(symbol or "").strip().lower()
    if a == str(record_id or "").lower():
        a = ""
    if b == str(record_id or "").lower():
        b = ""
    if a and b and a != b:
        return "", _err("bad_input",
                        "item and symbol name different "
                        "strike items — nothing charged"), ""
    slug = a or b
    if slug == "basic":
        return "", None, "basic_named"
    if slug and slug not in _WAR_ITEM_POWER:
        return "", _err("bad_input", "war item must be "
                        "one of basic, " + ", ".join(
                            sorted(_WAR_ITEM_POWER))), ""
    return slug, None, ("item" if a else
                        "symbol" if b else "basic_default")


def _default_slug(item, symbol, query, valid, default,
                  action, label):
    """(slug, intent_source, err). item/symbol/query may
    each name the slug; differing or invalid names
    refuse — never silently the default. Unnamed keeps
    the legacy default, named as such."""
    named = []
    for src_name, raw in (("item", item),
                          ("symbol", symbol),
                          ("query", query)):
        if raw is None or raw == "":
            continue
        if not isinstance(raw, str):
            return "", "", _err(
                "bad_input",
                f"{action} {src_name} must name a {label} "
                "— nothing charged")
        v = raw.strip().lower().replace(" ", "-")
        if v:
            named.append((src_name, v))
    slugs = {v for _, v in named}
    if len(slugs) > 1:
        return "", "", _err(
            "bad_input",
            f"{action} item/symbol/query name different "
            f"{label}s — nothing charged")
    if not named:
        return default, f"default_{default}", None
    slug = named[0][1]
    if slug not in valid:
        return "", "", _err(
            "bad_input",
            f"unknown {label} {slug!r} — one of "
            + ", ".join(sorted(valid))
            + "; nothing charged")
    return slug, named[0][0], None


def _ignored_names(action, **kw):
    """Params this action does not consume must refuse
    by name, never ride along silently ignored."""
    for name, raw in kw.items():
        if raw is not None and str(raw).strip():
            return _err(
                "bad_input",
                f"{action} does not take {name}= — "
                "nothing charged")
    return None


def _ignored_params(action, symbols="", leverage=1,
                    page=1, limit=20, hours=24,
                    setting="", fill_slots=0, value=None,
                    sort="name", extra=None, **named):
    """Every unconsumed param at a non-default value
    refuses by name — symbols=deep must not hunt the
    default zone, tier=phantom must not hire shadow."""
    bad = _ignored_names(action, **named)
    if bad:
        return bad
    checks = (("symbols", symbols, ("", None, [])),
              ("leverage", leverage, (1, 1.0, "", None)),
              ("page", page, (1, 1.0, "", None)),
              ("limit", limit, (20, 20.0, "", None)),
              ("hours", hours, (24, 24.0, "", None)),
              ("setting", setting, ("", None)),
              ("fill_slots", fill_slots, (0, 0.0, "", None)),
              ("value", value, (None, "")),
              ("sort", sort, ("name", "", None)))
    for name, raw, ok_vals in checks:
        if not any(type(raw) is type(v) and raw == v
                   for v in ok_vals):
            return _err("bad_input",
                        f"{action} does not take "
                        f"{name}= — nothing charged")
    for name in (extra or {}):
        if name not in ("scope", "surface", "chat_key"):
            return _err("bad_input",
                        f"{action} does not take "
                        f"{name}= — nothing charged")
    return None


def _amount_exact(action, amount):
    """Sub-kobo amounts refuse; _kobo rounding must not
    bind 1999.999 to a 2000 debit."""
    if amount in (0, 0.0, "", None):
        return None
    try:
        v = float(amount)
    except (TypeError, ValueError):
        return _err("bad_input",
                    f"{action} amount must be a number")
    if isinstance(amount, bool) or v != v             or v in (float("inf"), float("-inf"))             or abs(v * 100 - round(v * 100)) > 1e-6:
        return _err("bad_input",
                    f"{action} amount must be exact "
                    "to the kobo — nothing charged")
    return None


def _finite_num(v):
    return type(v) in (int, float) and v == v \
        and abs(v) <= 10 ** 15


def _slug_button_bad(action, params):
    """Button gate = execution equivalence: named slug
    agreeing across item/symbol/query, no ignored
    params, amount/qty bind, assassinate names target.
    A doomed button must not register and burn quota."""
    valid = {"hunt_go": set(HUNT_ZONES),
             "assassinate": set(ASSASSIN_TIERS),
             "decoration_claim":
                 {d[0] for d in DECORATIONS} | {"all"}}
    if action not in valid:
        return None
    slug, _src, bad = _default_slug(
        params.get("item", ""), params.get("symbol", ""),
        params.get("query", ""), valid[action], "",
        action, "item")
    if bad or not slug:
        return _err("bad_input",
                    f"{action} button must name its "
                    "item — tap a fresh card")
    named = {}
    if action != "assassinate":
        named["target"] = params.get("target", "")
    elif not str(params.get("target") or "").strip():
        return _err("bad_input",
                    "assassinate button must name its "
                    "target — tap a fresh card")
    bad = _ignored_params(
        action, symbols=params.get("symbols", ""),
        leverage=params.get("leverage", 1),
        page=params.get("page", 1),
        limit=params.get("limit", 20),
        hours=params.get("hours", 24),
        setting=params.get("setting", ""),
        fill_slots=params.get("fill_slots", 0),
        value=params.get("value"),
        sort=params.get("sort", "name"),
        clan=params.get("clan", ""),
        country=params.get("country", ""),
        kind=params.get("kind", ""), **named)
    if bad:
        return bad
    cost = (HUNT_ZONES[slug]["cost_ngn"]
            if action == "hunt_go" else
            ASSASSIN_TIERS[slug]["cost_ngn"]
            if action == "assassinate" else 0)
    amt = params.get("amount", 0)
    bad = _amount_exact(action, amt)
    if bad:
        return bad
    kobo = _kobo(amt)
    if isinstance(kobo, dict):
        return kobo
    return _bind_amount_qty(kobo, params.get("qty", 0),
                            cost * 100)


def _bind_amount_qty(kobo, qty, expected_kobo):
    """amount=0/qty=0 legacy unbound; named amount must
    equal exact debit, qty 0 or 1 — never ignored."""
    if isinstance(qty, bool) or qty not in (
            0, 1, 0.0, 1.0, "", None):
        return _err("bad_input",
                    "qty must be 1 — one action, "
                    "nothing charged")
    if kobo and kobo != expected_kobo:
        return _err("bad_input",
                    "amount does not bind the exact "
                    f"debit {_ngn(expected_kobo):,.0f} NGN "
                    "— nothing charged")
    return None


def _counter_corrupt(state, records, counter, prefix):
    cur = state.get(counter, 0)
    if isinstance(cur, bool) or not isinstance(cur, int) \
            or cur < 0:
        return _err("store_corrupt",
                    f"{counter} corrupt — nothing created")
    for rid in records:
        tail = str(rid)[len(prefix):] if str(
            rid).startswith(prefix) else ""
        if tail.isdigit() and int(tail) > cur:
            return _err("store_corrupt",
                        f"{counter} behind {rid} — "
                        "nothing overwritten")
    return None


def _open_duel(state, player_key):
    for d in state.get("duels", {}).values():
        if d["status"] in ("challenged", "active") and                 player_key in (d["challenger"], d["opponent"]):
            return d
    return None


def _settle_duel(state, d, how):
    if d["status"] != "active":
        return
    players = state["players"]
    a, b = d["challenger"], d["opponent"]
    if how == "surrender":
        winner = d["surrender_winner"]
    elif how == "ko":
        winner = d["ko_winner"]
    else:
        sa, sb = d["scores"].get(a, 0), d["scores"].get(b, 0)
        winner = "" if sa == sb else (a if sa > sb else b)
    stake = d["stake_kobo"]
    if winner:
        payout = stake * 2 * (100 - WAR_BURN_PCT) // 100
        if winner in players:
            players[winner]["wallet_kobo"] += payout
            players[winner]["ranked_wins"] =                 players[winner].get("ranked_wins", 0) + 1
            players[winner]["season_points"] =                 players[winner].get("season_points", 0) + 20
        loser = b if winner == a else a
        if loser in players:
            players[loser]["ranked_losses"] =                 players[loser].get("ranked_losses", 0) + 1
        d["payout_ngn"] = _ngn(payout)
        d["burn_ngn"] = _ngn(stake * 2 - payout)
    else:
        for k in (a, b):
            if k in players:
                players[k]["wallet_kobo"] += stake
                players[k]["ranked_draws"] =                     players[k].get("ranked_draws", 0) + 1
        d["payout_ngn"] = _ngn(stake); d["burn_ngn"] = 0.0
    if a in players and b in players:
        ra = players[a].get("rating", RANKED_START)
        rb = players[b].get("rating", RANKED_START)
        score = 0.5 if not winner else (1 if winner == a else 0)
        da, db = _elo(ra, rb, score)
        players[a]["rating"] = ra + da
        players[b]["rating"] = rb + db
        d["rating_delta"] = {a: da, b: db}
    pair = "|".join(sorted((a, b)))
    state.setdefault("ranked_last_pair", {})[pair] = _now()
    d["status"] = "settled"; d["winner"] = winner
    d["settled_how"] = how
    body = {"id": d["id"], "a": a, "b": b, "winner": winner,
            "how": how}
    d["hash"] = hashlib.sha256(json.dumps(
        body, sort_keys=True).encode()).hexdigest()


def _lazy_duels(state):
    now, changed = _now(), False
    players = state["players"]
    queue = state.setdefault("ranked_queue", {})
    for k in [k for k, q in queue.items()
              if now - q.get("at", now) > RANKED_QUEUE_WINDOW_S]:
        if k in players:
            players[k]["wallet_kobo"] += queue[k]["stake_kobo"]
        del queue[k]; changed = True
    for d in state.get("duels", {}).values():
        if not isinstance(d, dict) or not isinstance(
                d.get("status"), str):
            continue
        if d["status"] == "challenged" and                 now > d["accept_deadline"]:
            if d["challenger"] in players:
                players[d["challenger"]]["wallet_kobo"] +=                     d["stake_kobo"]
            d["status"] = "expired"
            d["settled_how"] = "accept_window_expired_refund"
            changed = True
        elif d["status"] == "active" and d.get("ends_at") and                 now > d["ends_at"]:
            _settle_duel(state, d, "time_score"); changed = True
    return changed


def _lazy_captives(state):
    """24h captivity expiry auto-releases + 72h immunity.
    Returns True if state changed."""
    caps = state.setdefault("captives", {})
    now = _now(); changed = False
    for tkey in list(caps):
        rec = caps[tkey]
        if float(rec.get("expires_at", 0)) <= now:
            del caps[tkey]; changed = True
            t = state.get("players", {}).get(tkey)
            if t is not None:
                t["kidnap_immune_until"] = now + KIDNAP_IMMUNITY_S
    return changed


def _lazy_all(state):
    # Junk records must not crash a read door before its
    # own validation names store_corrupt; a subsystem
    # that cannot settle safely settles nothing.
    changed = False
    for _fn in (_lazy_wars, _lazy_alliances,
                _lazy_tourneys, _lazy_duels,
                _lazy_captives):
        try:
            changed = bool(_fn(state)) or changed
        except Exception:
            continue
    return changed


# ---------------------------------------------------------------- rungs

class _FetchTimeout(Exception):
    """Fetcher exceeded its deadline; rung named down."""


#: In-flight fetch workers. A fetcher that ignores its
#: deadline is abandoned in its daemon thread (the caller
#: and any flock it held are released on time; the thread
#: is not preempted and its late result is discarded).
#: Slots bound abandoned-thread accumulation: saturated
#: fetches refuse named instead of spawning unboundedly.
_FETCH_SLOTS = threading.BoundedSemaphore(16)
#: Set in the fetch worker context: septorch doors refuse
#: re-entry from inside a fetcher (a re-entrant write
#: could commit after the caller refused rung_down).
#: Fetchers are pure GETs; spawning threads/processes to
#: evade this is outside the contract, named.
_IN_FETCH = contextvars.ContextVar(
    "septorch_in_fetch", default=False)
#: Trade quotes prefetched before the main flock, keyed
#: (canonical symbol, legacy) -> (fetch-start monotonic,
#: quote dict). Set only for one buy/sell/long/short/close
#: dispatch attempt; _quote_inner() inside the flock serves only
#: this cache (miss/stale = named stale_quote, door retries
#: with a fresh prefetch) and never fetches under the flock.
#: Age bound from fetch START (conservative: rung as_of may
#: be older, named on the quote): fetch <=12s + queue slack.
#: Previous bound was ~24s of fetch-inside-flock staleness
#: AND writer hold; now hold ~0 and staleness <= bound.
_PREFETCHED_QUOTES = contextvars.ContextVar(
    "septorch_prefetched_quotes", default=None)
MAX_PREFETCH_AGE_S = 20.0
_PREFETCH_ATTEMPTS = 3
#: Rung as_of max age per kind. Fetch age alone (above)
#: let a rung returning an ancient timestamp trade as
#: fresh: quote_age_s measured our fetch, not the price.
#: Bounds honour each rung's cadence, named: crypto
#: closeTime is seconds old (600s is skew/lag slack);
#: stock regularMarketTime is the last trade (weekend +
#: holiday stretch inside 7d, halted beyond refuses);
#: forex is a daily ECB value date and NGX a daily close
#: (date-only as_of parsed as 00:00 UTC, so age overstates
#: intraday by <1d; 7d/10d cover weekend/holiday gaps).
#: Beyond bound = stale_quote refused, never executed,
#: and WITHOUT the _prefetch_stale marker: refetching the
#: same ancient rung in the door retry loop cannot fix
#: a closed/halted market, so no retry burn.
MAX_AS_OF_AGE_S = {"crypto": 600.0,
                   "stock": 7 * 86400.0,
                   "forex": 7 * 86400.0,
                   "ngx": 10 * 86400.0}
#: Future-dated as_of tolerance: clock skew for instant
#: rungs; a full day for date-only rungs (value date can
#: be tomorrow in UTC terms from the publisher's zone).
_AS_OF_FUTURE_SKEW_S = {"crypto": 300.0, "stock": 300.0,
                        "forex": 86400.0, "ngx": 86400.0}


def _as_of_age_s(as_of):
    """Seconds since rung as_of, or None if unparseable.

    Only the two shapes our rungs emit: ISO-Z instant
    (crypto/stock) and date-only (forex/NGX). Anything
    else is not a timestamp we can bound — refuse, never
    guess a parse.
    """
    text = str(as_of or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            ts = calendar.timegm(time.strptime(text, fmt))
        except ValueError:
            continue
        return time.time() - ts
    return None


def _as_of_verdict(kind, sym, as_of):
    """(age_s, None) if within bound, else (age, err)."""
    age = _as_of_age_s(as_of)
    bound = MAX_AS_OF_AGE_S.get(kind)
    if age is None or bound is None:
        return age, {**_err(
            "stale_quote",
            f"{sym} rung as_of {as_of!r} is not a "
            "boundable timestamp — refused, no price "
            "invented"), "retryable": True, "live": False,
            "as_of": as_of, "as_of_age_s": None}
    if age < -_AS_OF_FUTURE_SKEW_S.get(kind, 300.0):
        return age, {**_err(
            "stale_quote",
            f"{sym} rung price is future-dated as of "
            f"{as_of} ({-age:.0f}s ahead) — refused, "
            "no price invented"), "retryable": True,
            "live": False, "as_of": as_of,
            "as_of_age_s": round(age, 3)}
    if age > bound:
        return age, {**_err(
            "stale_quote",
            f"{sym} rung price is as of {as_of} "
            f"({age:.0f}s old, bound {bound:.0f}s for "
            f"{kind}) — refused stale, nothing charged"),
            "retryable": True, "live": False,
            "as_of": as_of, "as_of_age_s": round(age, 3)}
    return age, None


#: Quotes served from the prefetch cache inside the flock
#: for THIS dispatch, revalidated at commit. Serve-time
#: checks alone let the hold between _quote_inner() and the
#: os.replace commit (FX serve, mutation, receipt,
#: whole-state dumps/write/fsync, GIL/CPU starvation)
#: cross MAX_PREFETCH_AGE_S / the as_of bound and still
#: execute, with receipts understating the age. Each
#: cache serve registers (symbol, kind, as_of,
#: fetch-start monotonic); finish() revalidates before
#: receipt and _save revalidates again immediately
#: before os.replace (guard armed only by finish, so
#: season/lazy/other saves are untouched). Fetch-age
#: crossing carries _prefetch_stale: a fresh prefetch
#: retry can fix it, and nothing was saved, so the door
#: retry is exactly-once safe (op_id unrecorded).
#: as_of crossing carries NO retry marker: refetching
#: the same rung returns the same/older as_of.
_COMMIT_QUOTES = contextvars.ContextVar(
    "septorch_commit_quotes", default=None)
_COMMIT_GUARD = contextvars.ContextVar(
    "septorch_commit_guard", default=False)

#: Close-without-item intent: the position id resolved
#: as "first" at the FIRST prefetch snapshot of this
#: door call. Without it, execution re-reads
#: positions[0] inside the flock and the door stale
#: retry re-dispatches from scratch, so a concurrent
#: close of the intended position between snapshot /
#: execution / attempts silently substitutes the NEXT
#: position — one the user never named. Bound intent
#: matches exactly or refuses not_found naming that no
#: substitute was closed. None = no door/dispatch owns
#: it yet; "" = owned, unbound; str = bound position
#: id. Item-named close never consults it. Bound
#: value is the tuple (canonical store path, player
#: key, position id, symbol): an alias flip or store
#: switch between attempts refuses instead of
#: matching a same-id position on another record.
#: Semantics: "first" = first at the first prefetch
#: snapshot that can see positions (corrupt/empty/
#: not-joined snapshots bind nothing; a repaired
#: store binds then-first on retry — named, not
#: door-entry). Binding happens before the fetch, so
#: a rung_down attempt still bound its intent.
_CLOSE_INTENT = contextvars.ContextVar(
    "septorch_close_intent", default=None)


class _StaleQuoteCommit(Exception):
    """Commit-time stale quote; carries the err dict."""

    def __init__(self, err):
        super().__init__(err.get("error", "stale_quote"))
        self.err = err


def _commit_quote_verdict():
    """(err|None, [(quote_age_s, as_of_age_s), ...]) now."""
    ages = []
    # as_of first across all entries: an unfixable
    # as_of crossing must not hide behind a retryable
    # fetch-age crossing and burn a door retry.
    _entries = _COMMIT_QUOTES.get() or []
    _as_of_ages = []
    for _sym, _kind, _as_of, _start in _entries:
        _as_of_age, _as_of_err = _as_of_verdict(
            _kind, _sym, _as_of)
        if _as_of_err is not None:
            return {**_as_of_err,
                    "error": _as_of_err["error"]
                    + " (crossed at commit, nothing "
                    "charged)"}, ages
        _as_of_ages.append(_as_of_age)
    for (_sym, _kind, _as_of, _start), _as_of_age in zip(
            _entries, _as_of_ages):
        _age = time.monotonic() - _start
        if not 0 <= _age <= MAX_PREFETCH_AGE_S:
            return {**_err(
                "stale_quote",
                f"prefetched price for {_sym} is "
                f"{_age:.1f}s old at commit (bound "
                f"{MAX_PREFETCH_AGE_S:.0f}s) — retry "
                "with a fresh quote, nothing charged"),
                "retryable": True, "_prefetch_stale": True,
                "live": False,
                "quote_age_s": round(_age, 3),
                "as_of_age_s": round(_as_of_age, 3)}, ages
        ages.append((round(_age, 3),
                     round(_as_of_age, 3)))
    return None, ages


def _fetch_deadline_s() -> float:
    """Per-fetch deadline: _TIMEOUT, capped by the door
    budget remaining so a fetch inside the main flock can
    never hold it past the door deadline."""
    deadline = _DOOR_DEADLINE.get()
    if deadline is None:
        return float(_TIMEOUT)
    return min(float(_TIMEOUT),
               max(0.0, deadline - time.monotonic()))


def _call_fetcher(fetcher, url, timeout_s):
    """fetcher(url) legacy, or fetcher(url, timeout_s=...)
    when the callable declares it (named param or **kwargs;
    positional-only timeout_s does not count)."""
    try:
        params = inspect.signature(fetcher).parameters
    except (TypeError, ValueError):
        params = {}
    p = params.get("timeout_s")
    if p is not None and p.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY):
        # Explicit named param only: **kwargs fetchers that
        # forward kwargs must not receive an unknown
        # timeout_s. An integrator-pinned shorter default
        # is honoured, never extended upward.
        d = p.default
        if isinstance(d, (int, float)) and d == d                 and 0 < d < timeout_s:
            timeout_s = float(d)
        return fetcher(url, timeout_s=timeout_s)
    return fetcher(url)


def _fetch(url: str, fetcher: Any = None) -> str:
    """One rung fetch under a hard caller deadline.

    Injected fetchers previously had no deadline contract:
    a hung fetcher inside the main flock held it forever
    (waiters refused bounded, holder never released). Now
    the fetch runs in a daemon worker and the caller waits
    at most _fetch_deadline_s(); on expiry _FetchTimeout
    names the rung down and the flock is released. The
    worker inherits a context whose door deadline is the
    fetch deadline, so a fetcher re-entering septorch on
    the same store queues only until that instant, never
    committing long after the caller refused (a commit
    racing the deadline instant itself remains possible —
    fetchers must not re-enter the same store, named).
    Default urllib is wrapped too: its timeout is per
    socket operation, so a trickling response could hold
    the flock past _TIMEOUT in total.
    """
    timeout_s = _fetch_deadline_s()
    if timeout_s < 0.05:
        raise _FetchTimeout(
            "fetch deadline exhausted before rung call")
    if not _FETCH_SLOTS.acquire(blocking=False):
        raise _FetchTimeout(
            "fetch slots saturated by hung fetchers")
    box: dict[str, Any] = {}
    _end = time.monotonic() + timeout_s

    def work():
        try:
            if fetcher is not None:
                box["value"] = _call_fetcher(
                    fetcher, url, timeout_s)
            else:
                req = urllib.request.Request(
                    url, headers={"User-Agent": _UA})
                with urllib.request.urlopen(
                        req, timeout=timeout_s) as resp:
                    box["value"] = resp.read(
                        2_000_000).decode("utf-8", "replace")
        except BaseException as exc:  # re-raised in caller
            # Non-Exception (SystemExit etc.) must not kill
            # the caller door at the join point.
            box["error"] = exc if isinstance(
                exc, Exception) else RuntimeError(
                f"fetcher raised {type(exc).__name__}")
        finally:
            _FETCH_SLOTS.release()

    ctx = contextvars.copy_context()

    def run():
        _DOOR_DEADLINE.set(_end)
        _IN_FETCH.set(True)
        work()
        _v = box.get("value")
        if isinstance(_v, str) and len(_v) > 2_000_000:
            box.pop("value", None)
            box["error"] = ValueError(
                "fetcher response over 2MB cap")

    t = threading.Thread(target=ctx.run, args=(run,),
                         daemon=True, name="septorch-fetch")
    try:
        t.start()
    except BaseException:
        _FETCH_SLOTS.release()
        raise
    t.join(max(0.0, _end - time.monotonic()))
    if t.is_alive():
        raise _FetchTimeout(
            f"fetcher exceeded {timeout_s:.3g}s deadline")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _quote_inner(symbol: str, *, fetcher: Any = None,
          _legacy: bool = False) -> dict[str, Any]:
    """One pinned rung per market; down is named, never invented."""
    resolved = _resolve_market(symbol, legacy=_legacy)
    if isinstance(resolved, dict):
        return resolved
    sym = resolved
    _cache = _PREFETCHED_QUOTES.get()
    if _cache is not None:
        _entry = _cache.get((sym, bool(_legacy)))
        if _entry is None:
            # State changed while fetching (e.g. position
            # replaced): fetching here would be inside the
            # main flock. Refuse retryable; door re-prefetch.
            return {**_err(
                "stale_quote",
                "market state changed while the price was "
                "fetched — retry with a fresh quote, "
                "nothing charged"), "retryable": True,
                "_prefetch_stale": True,
                "live": False}
        if not _entry[1].get("ok"):
            # Aged rung_down stays rung_down: ageing an
            # error into stale_quote refetches a down rung
            # and masks the named verdict. (An as_of
            # refusal cached at prefetch likewise keeps
            # its name and carries no retry marker.)
            return dict(_entry[1])
        _as_of_age, _as_of_err = _as_of_verdict(
            _entry[1].get("kind"), sym,
            _entry[1].get("as_of"))
        if _as_of_err is not None:
            return _as_of_err
        _age = time.monotonic() - _entry[0]
        if not 0 <= _age <= MAX_PREFETCH_AGE_S:
            return {**_err(
                "stale_quote",
                f"prefetched price is {_age:.1f}s old "
                f"(bound {MAX_PREFETCH_AGE_S:.0f}s) — "
                "retry with a fresh quote, nothing "
                "charged"), "retryable": True,
                "_prefetch_stale": True,
                "live": False}
        _reg = _COMMIT_QUOTES.get()
        if _reg is not None:
            _reg.append((sym, _entry[1].get("kind"),
                         _entry[1].get("as_of"),
                         _entry[0]))
        return {**_entry[1],
                "prefetched_outside_flock": True,
                "quote_age_s": round(_age, 3),
                "as_of_age_s": round(_as_of_age, 3)}
    kind, rung_id = MARKETS[sym]
    fetched = _iso(_now())
    try:
        if kind == "crypto":
            url = ("https://data-api.binance.vision/api/v3/ticker/"
                   f"24hr?symbol={rung_id}")
            data = json.loads(_fetch(url, fetcher))
            price = float(data["lastPrice"])
            as_of = _iso(int(data["closeTime"]) / 1000)
            unit = "USDT"
            provider = "binance-vision-mirror"
        elif kind == "forex":
            base, quote_ccy = rung_id.split("/")
            url = ("https://api.frankfurter.dev/v2/rates"
                   f"?base={base}&quotes={quote_ccy}")
            rows = json.loads(_fetch(url, fetcher))
            row = rows[0] if isinstance(rows, list) else rows
            price = float(row["rate"])
            as_of = str(row.get("date") or "")
            unit = quote_ccy
            provider = "frankfurter-v2"
        elif kind == "ngx":
            url = ("https://doclib.ngxgroup.com/REST/api/"
                   "statistics/equities/?market=&sector=&orderby="
                   "&pageSize=500&pageNo=0")
            rows = json.loads(_fetch(url, fetcher))
            row = next((r for r in rows
                        if r.get("Symbol") == rung_id), None)
            if row is None:
                return _err("rung_down", f"{sym} not in NGX "
                            "official list — no price invented")
            price = float(row["ClosePrice"])
            as_of = str(row.get("TradeDate") or "")[:10]
            unit = "NGN"
            provider = "ngx-official-rest"
        else:
            # Stooq free CSV is bot-walled (proven 2026-12-26) and
            # ends 2027-01-01; Yahoo chart is the pinned rung.
            url = ("https://query1.finance.yahoo.com/v8/finance/"
                   f"chart/{rung_id}?interval=1d&range=1d")
            data = json.loads(_fetch(url, fetcher))
            meta = data["chart"]["result"][0]["meta"]
            price = float(meta["regularMarketPrice"])
            as_of = _iso(int(meta["regularMarketTime"]))
            unit = str(meta.get("currency") or "USD")
            provider = "yahoo-chart"
    except Exception as exc:  # rung down is a named state, not a crash
        return _err("rung_down",
                    f"{kind} rung for {sym} down "
                    f"({type(exc).__name__}) — no price invented")
    if not price > 0:
        return _err("rung_down", f"{sym} rung returned non-positive "
                                 "price — refused")
    _as_of_age, _as_of_err = _as_of_verdict(kind, sym, as_of)
    if _as_of_err is not None:
        return _as_of_err
    return {"ok": True, "symbol": sym,
            "display_symbol": _market_display(sym),
            "kind": kind, "price": price,
            "unit": unit, "provider": provider, "url": url,
            "fetched_at": fetched, "as_of": as_of,
            "as_of_age_s": round(_as_of_age, 3),
            "live": kind == "crypto", "real_money": False}



def quote(symbol: str, **kw: Any) -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_quote_inner(symbol, **kw), _s)


def _prefetch_trade_quotes_inner(action, symbol, item, key,
                           store_path, fetcher, op_id="",
                           qty=0, leverage=1, amount=0):
    """Fetch trade prices BEFORE the main flock.

    Snapshot pre-validation first (LOCK_SH): corrupt /
    not-joined / deduped op / bad qty/leverage/amount /
    no position skip the fetch entirely (empty cache;
    in-flock checks return their named verdict, and a
    state flip meanwhile cache-misses into the bounded
    stale retry instead of fetching under the flock).
    This keeps ghost/invalid/deduped trades from burning
    rung quota and the global fetch slots. Inside the
    flock every state fact is revalidated on live state
    (identity, dedupe, joined, balance/holdings/position);
    only the price comes from here, age-bounded in
    _quote_inner(). Symbol+FX fetch in parallel (sequential
    11s+11s would age the first past the bound and make
    slow-rung trades impossible). Fetch deadline reserves
    door budget for flock+RMW so a hung rung returns
    rung_down, not store_lock_timeout masking it.
    """
    cache = {}
    state = _locked_snapshot(store_path)
    if state.get("_corrupt"):
        return cache
    players = state.get("players")
    if not isinstance(players, dict) or key not in players:
        return cache
    _ops0 = state.get("ops")
    if op_id and isinstance(_ops0, dict) and (
            f"{key}|{action}|{op_id}" in _ops0 or
            f"{len(key)}:{key}|{action}|{op_id}" in _ops0):
        return cache
    if action in ("buy", "sell"):
        try:
            units = float(qty)
        except (TypeError, ValueError):
            return cache
        if not math.isfinite(units)                 or not 0 < units <= MAX_QTY:
            return cache
    if action in ("long", "short"):
        try:
            lev = float(leverage)
        except (TypeError, ValueError):
            return cache
        if not math.isfinite(lev)                 or lev < 1 or lev > MAX_LEVERAGE:
            return cache
        if isinstance(_kobo(amount), dict):
            return cache
    # Reserve door budget for flock + revalidation.
    deadline = _DOOR_DEADLINE.get()
    tok = None
    if deadline is not None:
        remaining = deadline - time.monotonic()
        reserve = min(2.0, max(0.1, remaining * 0.25))
        tok = _DOOR_DEADLINE.set(deadline - reserve)
    try:
        if action == "close":
            rec = players.get(key)
            positions = (rec.get("positions")
                         if isinstance(rec, dict) else None)
            if not isinstance(positions, list):
                return cache
            pos = None
            _intent = _CLOSE_INTENT.get()
            if item:
                pos = next((x for x in positions
                            if isinstance(x, dict)
                            and x.get("id") == item), None)
            elif _intent:
                # Retry attempt: same position or none.
                # Gone/mismatched means execution refuses
                # by name; fetching the next position's
                # price here would arm a substitution.
                if (_intent[0] == str(_store_path(store_path))
                        and _intent[1] == key):
                    _m = [x for x in positions
                          if isinstance(x, dict)
                          and x.get("id") == _intent[2]]
                    pos = _m[0] if len(_m) == 1 else None
            elif positions and isinstance(positions[0], dict):
                pos = positions[0]
                if isinstance(pos.get("id"), str)                         and pos["id"]                         and isinstance(pos.get("symbol"), str):
                    _CLOSE_INTENT.set(
                        (str(_store_path(store_path)), key,
                         pos["id"], pos["symbol"]))
            if pos is None or not isinstance(
                    pos.get("symbol"), str):
                return cache
            start = time.monotonic()
            q = _quote_inner(pos["symbol"], fetcher=fetcher,
                      _legacy=True)
            resolved = _resolve_market(pos["symbol"],
                                       legacy=True)
            if isinstance(resolved, str):
                cache[(resolved, True)] = (start, q)
            return cache
        resolved = _resolve_market(symbol)
        if isinstance(resolved, dict):
            return cache
        kind = MARKETS[resolved][0]
        want_fx = (action in ("buy", "sell")
                   and kind != "ngx"
                   and resolved != "USDNGN")
        start = time.monotonic()
        box = {}

        def _one(name, sym):
            box[name] = _quote_inner(sym, fetcher=fetcher)

        threads = [threading.Thread(
            target=contextvars.copy_context().run,
            args=(_one, "q", symbol), daemon=True)]
        if want_fx:
            threads.append(threading.Thread(
                target=contextvars.copy_context().run,
                args=(_one, "fq", "USDNGN"), daemon=True))
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        cache[(resolved, False)] = (start, box["q"])
        if want_fx:
            fx_resolved = _resolve_market("USDNGN")
            if isinstance(fx_resolved, str):
                cache[(fx_resolved, False)] = (
                    start, box["fq"])
        return cache
    finally:
        if tok is not None:
            _DOOR_DEADLINE.reset(tok)


def _prefetch_trade_quotes(*args: Any, **kw: Any):
    _prior = _PREFETCHED_QUOTES.get()
    _PREFETCHED_QUOTES.set(None)
    try:
        return _prefetch_trade_quotes_inner(*args, **kw)
    finally:
        _PREFETCHED_QUOTES.set(_prior)


def _bulk_quotes_inner(symbols: Any, *, fetcher: Any = None,
                ) -> dict[str, Any]:
    """Bulk rung: one fetch per provider group where the rung
    supports it (Binance symbols list, Frankfurter multi-quote
    same base), per-symbol Yahoo chart otherwise. Every symbol
    accounted: ok row or named rung_down, silent_drops=0."""
    if isinstance(symbols, str):
        raw = re.split(r"[\s,;]+", symbols.strip())
    elif isinstance(symbols, (list, tuple)):
        raw = [str(x) for x in symbols]
    else:
        return _err("bad_input", "symbols must be a list or "
                                 "comma-separated string")
    syms = []
    for x in raw:
        x = x.strip().upper().replace("/", "")
        if x and x not in syms:
            syms.append(x)
    resolved_syms, resolve_errors = [], {}
    for x in syms:
        resolved = _resolve_market(x)
        if isinstance(resolved, dict):
            resolve_errors[x] = resolved
            resolved_syms.append(x)
        elif resolved not in resolved_syms:
            resolved_syms.append(resolved)
    syms = resolved_syms
    if not syms:
        return _err("bad_input", "symbols required — e.g. "
                                 "BTC,ETH,USDNGN,DANGCEM")
    if len(syms) > MAX_BULK_QUOTES:
        return _err("refused", f"bulk cap {MAX_BULK_QUOTES} "
                    "symbols — refused, not truncated")
    rows: dict[str, dict[str, Any]] = {}
    fetched = _iso(_now())
    # Bulk total deadline when called outside a door:
    # per-fetch deadlines alone allow ~50 sequential
    # 12s fetches. Inside a door the door budget governs.
    _bulk_tok = None
    if _DOOR_DEADLINE.get() is None:
        _bulk_tok = _DOOR_DEADLINE.set(
            time.monotonic() + 60.0)
    crypto = [s for s in syms
              if MARKETS.get(s, ("", ""))[0] == "crypto"]
    if crypto:
        ids = [MARKETS[s][1] for s in crypto]
        url = ("https://data-api.binance.vision/api/v3/ticker/"
               "24hr?symbols=" + urllib.parse.quote(
                   json.dumps(ids, separators=(",", ":"))))
        try:
            data = json.loads(_fetch(url, fetcher))
            by_id = {d["symbol"]: d for d in data}
            for s in crypto:
                d = by_id.get(MARKETS[s][1])
                if d and float(d["lastPrice"]) > 0:
                    rows[s] = {"ok": True, "symbol": s,
                        "kind": "crypto",
                        "price": float(d["lastPrice"]),
                        "unit": "USDT",
                        "provider": "binance-vision-mirror-bulk",
                        "url": url, "fetched_at": fetched,
                        "as_of": _iso(int(d["closeTime"]) / 1000),
                        "live": True, "real_money": False}
        except _FetchTimeout:
            # Group timeout: per-symbol fallback would burn
            # a fetch slot per symbol and saturate trades.
            for s in crypto:
                rows.setdefault(s, _err(
                    "rung_down",
                    f"crypto rung for {s} down "
                    "(_FetchTimeout) — no price invented"))
        except Exception:
            pass  # per-symbol fallback below names each down rung
    fx_by_base: dict[str, list[str]] = {}
    for s in syms:
        if MARKETS.get(s, ("", ""))[0] == "forex":
            fx_by_base.setdefault(
                MARKETS[s][1].split("/")[0], []).append(s)
    for base, group in fx_by_base.items():
        quotes = ",".join(MARKETS[s][1].split("/")[1]
                          for s in group)
        url = ("https://api.frankfurter.dev/v2/rates"
               f"?base={base}&quotes={quotes}")
        try:
            data = json.loads(_fetch(url, fetcher))
            by_q = {r["quote"]: r for r in data}
            for s in group:
                r = by_q.get(MARKETS[s][1].split("/")[1])
                if r and float(r["rate"]) > 0:
                    rows[s] = {"ok": True, "symbol": s,
                        "kind": "forex", "price": float(r["rate"]),
                        "unit": r["quote"],
                        "provider": "frankfurter-v2-bulk",
                        "url": url, "fetched_at": fetched,
                        "as_of": str(r.get("date") or ""),
                        "live": False, "real_money": False}
        except Exception:
            pass
    ngx = [s for s in syms
           if MARKETS.get(s, ("", ""))[0] == "ngx"]
    if ngx:
        url = ("https://doclib.ngxgroup.com/REST/api/statistics/"
               "equities/?market=&sector=&orderby=&pageSize=500"
               "&pageNo=0")
        try:
            data = json.loads(_fetch(url, fetcher))
            by_sym = {r.get("Symbol"): r for r in data}
            for s in ngx:
                r = by_sym.get(MARKETS[s][1])
                if r and float(r["ClosePrice"]) > 0:
                    rows[s] = {"ok": True, "symbol": s,
                        "kind": "ngx",
                        "price": float(r["ClosePrice"]),
                        "unit": "NGN",
                        "provider": "ngx-official-rest-bulk",
                        "url": url, "fetched_at": fetched,
                        "as_of": str(r.get("TradeDate")
                                     or "")[:10],
                        "live": False, "real_money": False}
        except Exception:
            pass
    stocks = [s for s in syms
              if MARKETS.get(s, ("", ""))[0] == "stock"]
    for i in range(0, len(stocks), 20):  # spark cap 20 proven
        chunk = stocks[i:i + 20]
        url = ("https://query1.finance.yahoo.com/v7/finance/"
               "spark?symbols=" + ",".join(
                       MARKETS[s][1] for s in chunk)
               + "&range=1d&interval=15m")
        try:
            data = json.loads(_fetch(url, fetcher))
            for entry in data["spark"]["result"]:
                meta = entry["response"][0]["meta"]
                s = next((k for k in chunk
                          if MARKETS[k][1] == entry["symbol"]),
                         entry["symbol"])
                if s in chunk and float(
                        meta["regularMarketPrice"]) > 0:
                    rows[s] = {"ok": True, "symbol": s,
                        "kind": "stock",
                        "price": float(
                            meta["regularMarketPrice"]),
                        "unit": str(meta.get("currency")
                                    or "USD"),
                        "provider": "yahoo-spark-bulk",
                        "url": url, "fetched_at": fetched,
                        "as_of": _iso(int(
                            meta["regularMarketTime"])),
                        "live": False, "real_money": False}
        except Exception:
            pass  # fallback names each down rung; diff is rows
    for _bs, _brow in list(rows.items()):
        if _brow.get("ok"):
            _bage, _berr = _as_of_verdict(
                _brow.get("kind"), _bs, _brow.get("as_of"))
            if _berr is not None:
                rows[_bs] = {"ok": False, "symbol": _bs,
                             "error_kind":
                                 _berr["error_kind"],
                             "error": _berr["error"],
                             "as_of": _brow.get("as_of"),
                             "as_of_age_s":
                                 _berr["as_of_age_s"]}
            else:
                _brow["as_of_age_s"] = round(_bage, 3)
    for s in syms:
        if s in resolve_errors:
            rows[s] = {"ok": False, "symbol": s,
                       "error_kind":
                           resolve_errors[s]["error_kind"],
                       "error": resolve_errors[s]["error"]}
        elif s not in rows:
            q = _quote_inner(s, fetcher=fetcher)
            rows[s] = q if q.get("ok") else {
                "ok": False, "symbol": s,
                "error_kind": q.get("error_kind"),
                "error": q["error"]}
    ordered = [rows[s] for s in syms]
    if _bulk_tok is not None:
        _DOOR_DEADLINE.reset(_bulk_tok)
    return {"ok": True, "action": "quotes", "quotes": ordered,
            "requested": len(syms),
            "ok_count": sum(1 for r in ordered if r.get("ok")),
            "down_count": sum(1 for r in ordered
                              if not r.get("ok")),
            "silent_drops": 0, "fetched_at": fetched,
            "real_money": False}



def bulk_quotes(symbols: Any, **kw: Any) -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_bulk_quotes_inner(symbols, **kw), _s)


def _cbn_rate_inner(*, fetcher: Any = None) -> dict[str, Any]:
    url = "https://www.cbn.gov.ng/MonetaryPolicy/decisions.html"
    try:
        html = _fetch(url, fetcher)
    except Exception as exc:
        return _err("rung_down", f"CBN rung down ({type(exc).__name__})"
                                 " — rate not invented")
    m = re.search(r"(?:Retain|Reset|Raise|Lower|Increase|Reduce)"
                  r"[^<]{0,80}?Monetary Policy Rate[^<]{0,40}?"
                  r"(\d+(?:\.\d+)?)\s*per cent", html, re.I)
    if not m:
        return _err("rung_down",
                    "CBN page fetched but MPR parse failed — layout "
                    "changed, rate not defaulted")
    return {"ok": True, "cbn_mpr_pct": float(m.group(1)),
            "provider": "cbn-mpc-page", "url": url,
            "fetched_at": _iso(_now()),
            "note": "first MPC block only; scrape rung, no CBN API"}


def _nigeria_cpi_inner(*, fetcher: Any = None) -> dict[str, Any]:
    url = ("https://api.worldbank.org/v2/country/NGA/indicator/"
           "FP.CPI.TOTL.ZG?format=json&per_page=5")
    try:
        data = json.loads(_fetch(url, fetcher))
        rows = [r for r in data[1] if r.get("value") is not None]
        row = rows[0]
    except Exception as exc:
        return _err("rung_down",
                    f"World Bank CPI rung down ({type(exc).__name__})")
    return {"ok": True, "nigeria_cpi_pct": float(row["value"]),
            "year": row["date"], "provider": "world-bank-wdi",
            "url": url, "fetched_at": _iso(_now()),
            "note": "annual CPI, not a daily tick"}



def cbn_rate(**kw: Any) -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_cbn_rate_inner(**kw), _s)


def nigeria_cpi(**kw: Any) -> dict[str, Any]:
    _s = _REDACT_TOTAL[0]
    return _public_dict(_nigeria_cpi_inner(**kw), _s)


def _bulk_qty(qty: Any) -> int | dict[str, Any]:
    """Strict quantity: absent/0 = legacy single. Integral float
    accepted (endpoint coerces numbers); bool/str/fraction/NaN/
    negative/over-cap refused by name, never clamped."""
    if qty is None or qty == 0:
        return 1
    if isinstance(qty, bool) or not isinstance(qty, (int, float)) \
            or (isinstance(qty, float)
                and (not math.isfinite(qty)
                     or qty != int(qty))):
        return _err("bad_input", "quantity must be a whole number")
    qty = int(qty)
    if qty < 1:
        return _err("bad_input", "quantity must be at least 1")
    if qty > MAX_BULK_QTY:
        return {**_err("qty_above_cap",
                       f"bulk cap {MAX_BULK_QTY} per order — "
                       "refused whole, not clamped, "
                       "nothing charged"),
                "requested_qty": qty,
                "max_qty_per_order": MAX_BULK_QTY,
                "executed_qty": 0}
    return qty


def _unit_slug(raw: Any) -> str:
    slug = str(raw or "").strip().lower().replace(" ", "-")
    return _UNIT_ALIASES.get(slug, slug)


def _army_power(p: dict[str, Any]) -> int:
    army = p.get("army", {}) if isinstance(p, dict) else {}
    if not isinstance(army, dict):
        return 0
    return sum(TRAIN_UNITS[u]["power"] * int(n)
               for u, n in army.items()
               if u in TRAIN_UNITS
               and isinstance(n, (int, float))
               and not isinstance(n, bool))


def _unit_held(p: dict[str, Any], kind: str, slug: str) -> int:
    if kind == "train":
        return int((p.get("army", {}) or {}).get(slug, 0))
    if kind == "vehicle":
        return int((p.get("vehicles", {}) or {}).get(slug, 0))
    # Hire specialists live in inventory; depot-stored ones
    # still count toward cap so it cannot be cycled around.
    return int(p["inventory"].get(slug, 0)
               + (p.get("depot_items", {}) or {}).get(slug, 0))


def _unit_price(state: dict[str, Any], kind: str,
                slug: str) -> int:
    if kind == "hire":
        return _shop_price(state, slug)
    roster = VEHICLES if kind == "vehicle" else TRAIN_UNITS
    return int(round(roster[slug]["base_ngn"]
                     * state["inflation_index"]))


def _unit_quote(state: dict[str, Any], p: dict[str, Any],
                kind: str, slug: str,
                qty_req: int | None) -> dict[str, Any]:
    """Max/total quote, recomputed from live state in-lock.

    qty_req None = all: qty resolves to executable max.
    max = min(slots, affordable, order-cap qty, per-order cap),
    binding constraint named. Flat unit price whole order."""
    spec = (TRAIN_UNITS if kind == "train"
            else VEHICLES if kind == "vehicle"
            else HIRE_UNITS)[slug]
    unit = _unit_price(state, kind, slug)
    held = _unit_held(p, kind, slug)
    slots = max(0, spec["cap"] - held)
    wallet_kobo = int(p["wallet_kobo"])
    affordable = wallet_kobo // (unit * 100) if unit > 0 else slots
    order_qty = MAX_ORDER_NGN // unit if unit > 0 else slots
    bounds = [("slots_to_cap", slots), ("wallet", affordable),
              ("order_cap", order_qty),
              ("per_order_cap", MAX_UNIT_QTY)]
    max_qty = min(v for _k, v in bounds)
    limited_by = next(k for k, v in bounds if v == max_qty)
    qty = max_qty if qty_req is None else qty_req
    return {
        "kind": kind, "unit": slug, "name": spec["name"],
        "power_each": spec["power"], "qty": qty,
        "requested_qty": qty_req, "max_qty": max_qty,
        "max_total_ngn": unit * max_qty,
        "limited_by": limited_by,
        "unit_price_ngn": unit, "total_ngn": unit * qty,
        "held_now": held, "held_after": held + qty,
        "slots_to_cap": slots, "cap": spec["cap"],
        "wallet_ngn": _ngn(wallet_kobo),
        "affordable": wallet_kobo >= unit * qty * 100,
        "shortfall_ngn": max(0, unit * qty
                             - wallet_kobo // 100),
        "caps": {"max_qty_per_order": MAX_UNIT_QTY,
                 "max_held_per_unit": spec["cap"],
                 "max_order_ngn": MAX_ORDER_NGN},
        "inflation_index": state["inflation_index"],
        "inflation_after": round(min(
            3.0, state["inflation_index"] * 1.001 ** qty), 6),
        "atomic": True, "partial_fill": False,
        "speed": spec.get("speed"),
        "terrain": spec.get("terrain"),
        "mech": bool(spec.get("mech")),
        "real_money": False}


def _mech_power(p: dict[str, Any]) -> int:
    army = p.get("army", {}) if isinstance(p, dict) else {}
    if not isinstance(army, dict):
        return 0
    return sum(TRAIN_UNITS[u]["power"] * int(n)
               for u, n in army.items()
               if u in TRAIN_UNITS and TRAIN_UNITS[u].get("mech")
               and isinstance(n, (int, float))
               and not isinstance(n, bool))


def _awakening_of(p: dict[str, Any]) -> dict[str, Any]:
    lvl = int(p.get("awakening_level", 0) or 0)
    lvl = max(0, min(lvl, len(AWAKENING_TIERS)))
    cur = AWAKENING_TIERS[lvl - 1] if lvl else None
    nxt = (AWAKENING_TIERS[lvl]
           if lvl < len(AWAKENING_TIERS) else None)
    return {"level": lvl,
            "tier": cur["tier"] if cur else "none",
            "defense": cur["defense"] if cur else 0,
            "move_discount_pct":
                cur["move_discount_pct"] if cur else 0,
            "war_mult": cur["war_mult"] if cur else 1.0,
            "next": nxt, "army_power": _army_power(p),
            "tiers": [dict(t) for t in AWAKENING_TIERS]}


def _defense_score(p: dict[str, Any]) -> dict[str, Any]:
    """Presence defense, one aggregation for assassin+kidnap:
    bunker1 + guard items + mech (cap 30) + vehicle armor
    (cap 30) + awakening. Shield/bunker2/bodyguard block
    outright before this score is consulted."""
    presence = (_ASSASSIN_DEFENSE["bunker1"]
                if p.get("bunker_level") == 1 else 0) + sum(
        v for slug2, v in _ASSASSIN_DEFENSE.items()
        if slug2 != "bunker1"
        and p.get("inventory", {}).get(slug2, 0) > 0)
    mech = min(30, _mech_power(p) // 10)
    armor = min(30, sum(
        VEHICLES[u]["power"] * int(n)
        for u, n in (p.get("vehicles", {}) or {}).items()
        if u in VEHICLES and isinstance(n, (int, float))
        and not isinstance(n, bool)))
    awk = _awakening_of(p)["defense"]
    return {"total": min(90, presence + mech + armor + awk),
            "presence": presence, "mech": mech,
            "vehicle_armor": armor, "awakening": awk}


def _best_speed(p: dict[str, Any]) -> int:
    return max([VEHICLES[u]["speed"]
                for u, n in (p.get("vehicles", {}) or {}).items()
                if u in VEHICLES and int(n or 0) > 0] or [0])


def _region(country: str) -> int:
    try:
        i = _LAND.index(country)
    except ValueError:
        return 0
    for limit, region in ((18, 0), (32, 1), (48, 2), (62, 3),
                          (73, 4)):
        if i < limit:
            return region
    return 5


def _fare(p: dict[str, Any], dest: str) -> dict[str, Any]:
    """Movement quote: region distance base, vehicle speed +
    mech-carrier + awakening discounts (total cap 60%), fare
    floor named, travel minutes from speed/awakening."""
    here = str(p.get("location", "nigeria") or "nigeria")
    steps = abs(_region(dest) - _region(here))
    base = 20_000 + 30_000 * steps + (10_000 if steps == 0
                                      and dest != here else 0)
    speed = _best_speed(p)
    awk = _awakening_of(p)
    carrier = 10 if int((p.get("vehicles", {}) or {}).get(
        "mech-carrier", 0) or 0) > 0 else 0
    disc = min(60, min(45, speed * 5) + carrier
               + awk["move_discount_pct"])
    fare = max(5_000, base * (100 - disc) // 100)
    minutes = max(5, 60 - speed * 6 - awk["level"] * 5)
    return {"from": here, "to": dest, "base_fare_ngn": base,
            "discount_pct": disc, "fare_ngn": fare,
            "best_speed": speed, "travel_minutes": minutes,
            "region_steps": steps}


def _net_kobo(p: dict[str, Any]) -> int:
    cash = (p["wallet_kobo"] + p["bank_kobo"] + p["safe_kobo"]
            + p.get("depot_kobo", 0))
    book = sum(TRAIN_UNITS[u]["base_ngn"] * int(n)
               for u, n in (p.get("army", {}) or {}).items()
               if u in TRAIN_UNITS
               and isinstance(n, (int, float))
               and not isinstance(n, bool))
    book += sum(VEHICLES[u]["base_ngn"] * int(n)
                for u, n in (p.get("vehicles", {}) or {}).items()
                if u in VEHICLES
                and isinstance(n, (int, float))
                and not isinstance(n, bool))
    lvl = int(p.get("awakening_level", 0) or 0)
    book += sum(t["cost_ngn"]
                for t in AWAKENING_TIERS[:lvl])
    return cash + book * 50  # 50% of NGN book, in kobo


def _captive_public(state, key):
    caps = state.get("captives", {}) or {}
    mine = caps.get(key)
    holding = next(({"captive": tk, **rec}
                    for tk, rec in caps.items()
                    if rec.get("captor") == key), None)
    return {"captive": bool(mine),
            "captivity": ({"captor": mine["captor"],
                           "ransom_ngn": mine["ransom_ngn"],
                           "since": _iso(mine["since"]),
                           "expires_at": _iso(mine["expires_at"]),
                           "location": mine.get("location", "")}
                          if mine else None),
            "holding": ({"captive": holding["captive"],
                         "ransom_ngn": holding["ransom_ngn"],
                         "expires_at":
                             _iso(holding["expires_at"])}
                        if holding else None),
            "rules": {"cost_ngn": KIDNAP_COST_NGN,
                      "ransom_cap_ngn": KIDNAP_RANSOM_CAP_NGN,
                      "received_pct":
                          KIDNAP_RANSOM_RECEIVED_PCT,
                      "received_below_cost":
                          KIDNAP_RANSOM_CAP_NGN
                          * KIDNAP_RANSOM_RECEIVED_PCT // 100
                          < KIDNAP_COST_NGN,
                      "cooldown_s": KIDNAP_COOLDOWN_S,
                      "immunity_s": KIDNAP_IMMUNITY_S,
                      "expiry_s": KIDNAP_EXPIRY_S,
                      "escape_cost_ngn": ESCAPE_COST_NGN,
                      "same_country_only": True,
                      "one_captive_per_captor": True}}


def _unit_qty(qty: Any) -> int | dict[str, Any]:
    """Strict explicit quantity for train/hire. Zero is NOT
    legacy-single here: all-actions bypass this entirely."""
    if isinstance(qty, bool) or not isinstance(qty, (int, float)) \
            or (isinstance(qty, float)
                and (not math.isfinite(qty)
                     or qty != int(qty))):
        return _err("bad_input",
                    "quantity must be a whole number")
    qty = int(qty)
    if qty < 1:
        return _err("bad_input", "quantity must be at least 1")
    return qty


# ------------------------------------------------------------------
# Tickets batch helpers. Faucet accounting: every repeatable mint
# (daily/hunt net/business/petroleum/suggestion bounty) is logged
# per player; the combined rolling-24h cap binds after all
# multipliers. Excess is queued as pending_faucet_ngn, named on
# the receipt, claimable via reward_claim when room returns —
# never silently dropped, never paid past the cap.
def _roll(*parts) -> int:
    """Seeded verifiable roll 0..9999. Parts never include op_id,
    so replay/new-op_id cannot reroll a consumed attempt."""
    body = "|".join(str(x) for x in parts)
    return int(hashlib.sha256(body.encode()).hexdigest()[:8], 16) % 10000


def _lagos_period(now=None):
    ts = (_now() if now is None else now) + 3600  # Africa/Lagos
    return int(ts // 86400), time.strftime(
        "%Y-%m-%d", time.gmtime(ts))


def _faucet_used(p, now=None, source=""):
    now = _now() if now is None else now
    log = [e for e in (p.get("faucet_log") or [])
           if isinstance(e, dict) and now - float(e.get("at", 0)) < 86400]
    p["faucet_log"] = log
    return sum(int(e.get("ngn", 0)) for e in log
               if not source or e.get("source") == source)


def _faucet_room(p, now=None):
    return max(0, FAUCET_CAP_NGN_DAY - _faucet_used(p, now))


def _faucet_pay(p, amount_ngn, source, now=None):
    """Pay up to combined-cap room now; queue the rest named.
    Returns (paid_ngn, queued_ngn). Caller credits wallet paid."""
    now = _now() if now is None else now
    amount_ngn = int(amount_ngn)
    paid = min(amount_ngn, _faucet_room(p, now))
    if paid > 0:
        p.setdefault("faucet_log", []).append(
            {"at": now, "ngn": paid, "source": source})
    queued = amount_ngn - paid
    if queued > 0:
        p["pending_faucet_ngn"] = int(
            p.get("pending_faucet_ngn", 0) or 0) + queued
    return paid, queued


def _business_slugs():
    return [k for k, v in SHOP.items() if v["kind"] == "business"]


def _tool_slugs():
    return [k for k, v in SHOP.items() if v["kind"] == "tools"]


def _tools_bonus_pct(p):
    """Additive stacking, diminishing per slug, category cap.
    Duplicates help less each time; cap binds after upgrades."""
    inv = p.get("inventory", {}) or {}
    depot = p.get("depot_items", {}) or {}
    levels = p.get("tool_levels", {}) or {}
    rows, total = [], 0.0
    for slug in _tool_slugs():
        held = int(inv.get(slug, 0) or 0)
        stored = int(depot.get(slug, 0) or 0)
        lvl = int(levels.get(slug, 1) or 1)
        # Stored tools are protected, not active (depot rule).
        bonus = min(TOOLS_PER_SLUG_CAP_PCT,
                    3.0 * math.sqrt(held)) * (1 + 0.1 * (lvl - 1))
        bonus = min(TOOLS_PER_SLUG_CAP_PCT, bonus)
        total += bonus
        rows.append({"item": slug, "held": held, "stored": stored,
                     "level": lvl, "bonus_pct": round(bonus, 2),
                     "price_ngn": SHOP[slug]["base_ngn"]})
    return rows, round(min(TOOLS_BONUS_CAP_PCT, total), 2)


def _business_invested(p):
    total = 0
    for slug, rec in (p.get("businesses") or {}).items():
        if slug in SHOP and isinstance(rec, dict):
            total += SHOP[slug]["base_ngn"] * int(rec.get("count", 0))
    return total


def _business_daily_income(p):
    invested = _business_invested(p)
    if invested <= 0:
        return 0
    # Diminishing capital: sqrt-scaled above NGN500k invested.
    eff = invested if invested <= 500_000 else int(
        500_000 + math.sqrt((invested - 500_000) * 500_000))
    levels = [int(r.get("level", 1)) for r in
              (p.get("businesses") or {}).values()
              if isinstance(r, dict) and int(r.get("count", 0)) > 0]
    lvl_mult = 1 + 0.25 * (max(levels) - 1) if levels else 1
    _, tools_pct = _tools_bonus_pct(p)
    gross = eff * BUSINESS_INCOME_PCT_DAY / 100 * lvl_mult
    gross *= 1 + tools_pct / 200  # tools half-weight on business
    return int(min(BUSINESS_CAP_NGN_DAY, gross))


def _business_accrued(p, now=None):
    now = _now() if now is None else now
    last = float(p.get("business_last_collect", 0) or 0)
    if not last or _business_invested(p) <= 0:
        return 0
    days = min(BUSINESS_ACCRUAL_CAP_DAYS, max(0.0, (now - last) / 86400))
    return int(_business_daily_income(p) * days)


def _petroleum_price_ngn(now=None):
    """Seeded play-simulation price (not a live rung, named)."""
    period, _ = _lagos_period(now)
    return 30_000 + _roll("petroleum-price", period) % 30_001


def _petroleum_wet_rigs(p):
    rigs = ((p.get("petroleum") or {}).get("rigs") or {})
    return sum(int(r.get("wet", 0)) for r in rigs.values()
               if isinstance(r, dict))


def _petroleum_accrued(p, now=None):
    now = _now() if now is None else now
    pet = p.get("petroleum") or {}
    last = float(pet.get("last_collect", 0) or 0)
    wet = _petroleum_wet_rigs(p)
    if not last or wet <= 0:
        return 0
    days = min(BUSINESS_ACCRUAL_CAP_DAYS,
               max(0.0, (now - last) / 86400))
    lvl = int(pet.get("level", 1) or 1)
    gross = wet * 0.5 * _petroleum_price_ngn(now) * days
    gross *= 1 + 0.1 * (lvl - 1)
    reserve = sum(int(r.get("reserve_ngn", 0)) for r in
                  (pet.get("rigs") or {}).values()
                  if isinstance(r, dict))
    return int(min(gross, reserve))


def _ecosystem_health(state):
    rigs = 0
    for p in (state.get("players") or {}).values():
        rigs += _petroleum_wet_rigs(p)
    return max(0, 100 - rigs * 2), rigs


def _decoration_eligible(state, p):
    cash = (p["wallet_kobo"] + p["bank_kobo"] + p["safe_kobo"]
            + p.get("depot_kobo", 0)) // 100
    checks = {
        "first-steps": True,
        "millionaire": cash >= 2_000_000,
        "tycoon": cash >= 10_000_000,
        "landlord": len(p.get("land", [])) >= 1,
        "estate": len(p.get("land", [])) >= 5,
        "commander": _army_power(p) >= 100,
        "warlord": _army_power(p) >= 1000,
        "house-member": bool(p.get("clan")),
        "season-star": int(p.get("season_points", 0) or 0) >= 100,
        "ranked-ace": float(p.get("rating", 0) or 0) >= 1400,
        "fleet-owner": sum((p.get("vehicles") or {}).values()) >= 1,
        "awakened": int(p.get("awakening_level", 0) or 0) >= 1,
        "collector": sum((p.get("inventory") or {}).values()) >= 50,
        "ticket-holder": int(p.get("tickets", 0) or 0) >= 5,
        "entrepreneur": _business_invested(p) > 0,
        "oil-baron": _petroleum_wet_rigs(p) >= 1,
        "hunter": int(p.get("hunt_count", 0) or 0) >= 10,
        "streak-keeper": int(p.get("daily_streak", 0) or 0) >= 7,
    }
    return checks


def _daily_state(p, now=None):
    now = _now() if now is None else now
    period, period_id = _lagos_period(now)
    last = int(p.get("daily_last_period", -1) or -1)
    streak = int(p.get("daily_streak", 0) or 0)
    next_streak = streak + 1 if last == period - 1 else 1
    amount = min(DAILY_MAX_NGN, DAILY_BASE_NGN
                 + (next_streak - 1) * DAILY_STREAK_STEP_NGN)
    joined_ts = float(p.get("joined_ts", 0) or 0)
    grace = bool(joined_ts and now - joined_ts < 86400)
    if grace:
        amount = DAILY_BASE_NGN
    return {"period": period, "period_id": period_id,
            "timezone": "Africa/Lagos", "claimable": last != period,
            "streak": streak, "next_streak": next_streak,
            "amount_ngn": amount, "base_ngn": DAILY_BASE_NGN,
            "max_ngn": DAILY_MAX_NGN, "new_player_grace": grace}


def _rewards_board(state, p, key):
    now = _now()
    rows = []
    d = _daily_state(p, now)
    rows.append({"kind": "daily", "amount_ngn": d["amount_ngn"],
                 "claimable": d["claimable"], "action": "daily_claim",
                 "params": {}, "reason": f"streak {d['next_streak']} "
                 f"({d['period_id']} Africa/Lagos)"})
    elig = _decoration_eligible(state, p)
    unclaimed = [s for s, ok in elig.items() if ok
                 and s not in (p.get("decorations") or {})]
    rows.append({"kind": "decoration", "amount_ngn": 0,
                 "claimable": bool(unclaimed),
                 "action": "decoration_claim",
                 "params": {"item": "all"},
                 "reason": f"{len(unclaimed)} retroactive "
                 "decorations unclaimed (bound, zero cash)"})
    biz = _business_accrued(p, now)
    rows.append({"kind": "business",
                 "amount_ngn": biz * 90 // 100,
                 "gross_ngn": biz, "fee_pct": 10,
                 "claimable": biz >= 100,
                 "action": "business_collect", "params": {},
                 "reason": "accrued business income net of 10% tax sink"})
    pet = _petroleum_accrued(p, now)
    rows.append({"kind": "petroleum",
                 "amount_ngn": pet * 95 // 100,
                 "gross_ngn": pet, "fee_pct": 5,
                 "claimable": pet >= 100,
                 "action": "petroleum_collect", "params": {},
                 "reason": "accrued oil net of 5% env fee sink "
                 "(seeded play price)"})
    pending = int(p.get("pending_faucet_ngn", 0) or 0)
    rows.append({"kind": "pending_faucet", "amount_ngn": pending,
                 "claimable": pending > 0 and _faucet_room(p, now) > 0,
                 "action": "reward_claim", "params": {},
                 "reason": "queued past the combined faucet cap"})
    rows.sort(key=lambda r: (not r["claimable"], -r["amount_ngn"]))
    return {"rows": rows,
            "claimable_total_ngn": sum(r["amount_ngn"] for r in rows
                                       if r["claimable"]),
            "faucet_cap_ngn_day": FAUCET_CAP_NGN_DAY,
            "faucet_used_ngn_24h": _faucet_used(p, now),
            "faucet_room_ngn": _faucet_room(p, now),
            "note": "suggested rewards ranked claimable-first; "
                    "multipliers reach caps, never raise them"}

def _shop_quote(state: dict[str, Any], slug: str, qty: int,
                player_key: str = "") -> dict[str, Any]:
    """Total quote for qty units at the current inflation index.
    Flat unit price for the whole order (bulk does not reprice
    mid-order); inflation/sales advance by qty after, named here
    so confirm can bind the exact total."""
    unit = _shop_price(state, slug)
    total = unit * qty
    held = 0
    wallet = None
    if player_key and player_key in state["players"]:
        pl = state["players"][player_key]
        held = (pl["tickets"] if slug == "ticket"
                else int(max(0.0, pl["shield_until"] - _now())
                         // 86400) if slug == "shield"
                else pl["inventory"].get(slug, 0)
                + pl.get("depot_items", {}).get(slug, 0))
        wallet = _ngn(pl["wallet_kobo"])
    cap_here = (HIRE_UNITS[slug]["cap"]
                if slug in HIRE_UNITS
                else MAX_INVENTORY_PER_ITEM)
    return {
        "item": slug, "name": SHOP[slug]["name"],
        "repeatable": slug not in _NON_REPEATABLE,
        "qty": qty, "unit_price_ngn": unit,
        "total_ngn": total,
        "inflation_index": state["inflation_index"],
        "inflation_after": round(min(
            3.0, state["inflation_index"] * 1.001 ** qty), 6),
        "caps": {"max_qty_per_order": MAX_BULK_QTY,
                 "max_inventory_per_item": cap_here,
                 "max_order_ngn": MAX_ORDER_NGN},
        "held_now": held, "held_after": held + qty,
        "wallet_ngn": wallet,
        "affordable": (None if wallet is None
                       else wallet >= total),
        "within_caps": qty <= MAX_BULK_QTY
        and held + qty <= cap_here
        and total <= MAX_ORDER_NGN,
        "empty_slots": max(0, cap_here - held),
        "max_reached": held >= cap_here,
        "fill_qty": min(MAX_BULK_QTY,
                        max(0, cap_here - held)),
        "atomic": True, "partial_fill": False,
        "real_money": False}


def _fill_slots(state, slug, requested, player_key=""):
    """SUP-FLJX: quantity above a cap while empty slots remain is
    NOT max reached. Refuse whole (executed 0, never a silent
    partial/clamp) but hand back the honest fill: empty slots,
    fill_qty = min(per-order cap, empty slots) and its total
    quote, so one tap fills without retyping the quantity.
    Max truly reached (0 slots) gets no fill button."""
    probe = _shop_quote(state, slug, 1, player_key)
    empty = probe["empty_slots"]
    fill = probe["fill_qty"] if slug not in _NON_REPEATABLE else 0
    out = {"item": slug, "requested_qty": requested,
           "executed_qty": 0, "held_now": probe["held_now"],
           "empty_slots": empty, "fill_qty": fill,
           "max_reached": empty == 0,
           "caps": probe["caps"], "atomic": True,
           "partial_fill": False}
    if fill > 0:
        out["fill_quote"] = _shop_quote(state, slug, fill,
                                        player_key)
    return out


def _qty_cap_err(state, slug, requested, player_key, action):
    """Above-cap refusal enriched with the fill-slots offer."""
    slots = _fill_slots(state, slug, requested, player_key)
    if slots["max_reached"]:
        msg = (f"{slug} max reached: hold "
               f"{slots['held_now']}/"
               f"{slots['caps']['max_inventory_per_item']}, 0 empty slots — "
               f"x{requested} refused whole, nothing charged")
    elif slots["fill_qty"] > 0:
        fq = slots["fill_quote"]
        msg = (f"x{requested} is above the cap (bulk cap "
               f"{MAX_BULK_QTY} per order, inventory cap "
               f"{slots['caps']['max_inventory_per_item']} per item), but max "
               f"is not reached: {slots['empty_slots']} "
               f"empty slots (hold {slots['held_now']}/"
               f"{slots['caps']['max_inventory_per_item']}) — tap Fill "
               f"x{slots['fill_qty']} \u20a6{fq['total_ngn']:,} "
               "to fill the slots, no retyping; refused "
               "whole for now, nothing charged")
    else:
        msg = (f"x{requested} refused whole — {slug} is not "
               "quantity-repeatable; nothing charged")
    return {**_err("qty_above_cap", msg), "action": action,
            **slots}


def _shop_price(state: dict[str, Any], slug: str) -> int:
    item = SHOP[slug]
    return int(round(item["base_ngn"] * state["inflation_index"]))


# ---------------------------------------------------------------- core

def _septorch_dispatch_inner(action: str = "status", *,
                       player: str = "",
             target: str = "", symbol: str = "", amount: Any = 0,
             qty: Any = 0, leverage: Any = 1, item: str = "",
             country: str = "", op_id: str = "", actor: str = "",
             query: str = "", page: Any = 1, limit: Any = 20,
             kind: str = "", symbols: Any = "", clan: str = "",
             hours: Any = 24, setting: str = "",
             fill_slots: Any = 0,
             value: Any = None, sort: str = "name",
             store_path: str = "", fetcher: Any = None,
             **_kw: Any) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    if _SECRET.search(action) or _SECRET.search(str(op_id or "")):
        return _err("refused", "secret-shaped input refused, not echoed")
    if action not in SEPTORCH_ACTIONS:
        return _err("bad_input", "unknown action — use action=help")
    # Pagination gate, every door: paginated doors validate
    # page/limit by name (junk/out-of-range refuses, never
    # clamped); every other door — writes included — takes
    # only the named defaults (page 1/""/None/1.0, limit
    # 20/""/None/20.0, exact types: bool/EvilInt refuse)
    # and refuses anything else by name, nothing charged.
    if action in _PAGINATED_ACTIONS:
        _params = _browse_page_params(page, limit)
        if isinstance(_params, dict):
            _r = {**_params, "action": action}
            if action in ("ranked_board", "war_board"):
                _r.update(_door_summary(
                    action, store_path, clan))
            return _r
        page, limit = _params
    else:
        _bad_label = None
        for _label, _raw, _dflt in (("page", page, 1),
                                    ("limit", limit, 20)):
            if not (_raw is None
                    or (type(_raw) is str and _raw == "")
                    or (type(_raw) is int and _raw == _dflt)
                    or (type(_raw) is float
                        and _raw == float(_dflt))):
                _bad_label = _label
                break
        if _bad_label is not None:
            # Replay semantics win over the gate: a prior
            # op record means the fingerprint check inside
            # the write door decides conflict/dedupe (a
            # differing page= replay must conflict, a
            # same-payload legacy replay dedupes uncharged).
            # No prior record = first execution, refused.
            _defer = False
            if op_id and action in _WRITE_ACTIONS and \
                    not action.startswith("link_") and \
                    action not in ("ux_plan", "ux_tap_host",
                                   "tap"):
                if store_path and not isinstance(
                        store_path, str):
                    return {**_err(
                        "bad_input",
                        "store_path must be text"),
                        "action": action}
                _snap = (_locked_snapshot(store_path)
                         if _store_path(store_path).exists()
                         else {})
                if _snap.get("_corrupt"):
                    return {**_err(
                        "store_corrupt",
                        "Devon economy store corrupt — "
                        "named, not reset"),
                        "action": action}
                _who = _resolve_alias(
                    _snap, str(player or actor or ""))
                _key = _canon(_who)
                _ops = _snap.get("ops")
                if isinstance(_ops, dict) and (
                        f"{len(_key)}:{_key}|{action}|"
                        f"{op_id}" in _ops
                        or f"{_key}|{action}|{op_id}"
                        in _ops):
                    _defer = True
            if not _defer:
                return {**_err(
                    "bad_input",
                    f"{action} does not take "
                    f"{_bad_label}= — nothing charged"),
                    "action": action}
    for raw in (player, target, item, country, symbol, actor,
                query, clan, sort, symbols if isinstance(symbols, str)
                else ""):
        if raw and _SECRET.search(str(raw)):
            _e = _err(
                "refused",
                "secret-shaped input refused, not echoed")
            if action in ("ranked_board", "war_board"):
                return {**_e, **_door_summary(
                    action, store_path, clan)}
            return _e
    if action not in ("ux_plan", "ux_tap_host", "tap",
                      "suggest") \
            and query and _secret_query(query):
        # Any separator shape ("token xyz", "key-xyz",
        # "password is xyz"): refused before any door can
        # echo it in meta/next-page/format or bind it into
        # an op fingerprint.  Nothing charged.
        _e = _err("refused",
                  "secret-shaped search refused, "
                  "not echoed")
        if action in ("ranked_board", "war_board"):
            return {**_e, **_door_summary(
                action, store_path, clan)}
        return _e
    for _raw in (kind, sort, symbol, country,
                 symbols if isinstance(symbols, str) else ""):
        # Closed-vocab fields echo in unknown-value errors
        # (kind/sort/symbol/country/symbols): same refusal,
        # never echoed.  Name fields (player/clan/item)
        # keep the keyword[:=] gate only — a clan may be
        # named "Secret Society".
        if _raw and _secret_query(_raw):
            _e = _err(
                "refused",
                "secret-shaped input refused, not echoed")
            if action in ("ranked_board", "war_board"):
                return {**_e, **_door_summary(
                    action, store_path, clan)}
            return _e
    if action in ("units", "vehicles", "armoury",
                  "movement", "rewards", "next_actions"):
        _kinds = {"units": ("", "train", "hire"),
                  "vehicles": ("", "vehicle")}.get(
                      action, ("",))
        if str(kind or "").strip().lower() not in _kinds:
            return {**_err(
                "bad_input",
                f"{action} does not take kind={kind!r} — "
                "nothing charged"), "action": action}
        if not (sort is None
                or (type(sort) is str
                    and sort in ("name", ""))):
            return {**_err(
                "bad_input",
                f"{action} does not take sort= — "
                "nothing charged"), "action": action}
    if action == "status":
        return {"ok": True, "action": action,
                "actions": list(SEPTORCH_ACTIONS),
                "catalog_counts": CATALOG_COUNTS,
                "catalog_census": _catalog_census_inner(),
                "starting_ngn": STARTING_NGN,
                "max_leverage": MAX_LEVERAGE,
                "currency": "NGN (play)", "real_money": False,
                "settings_defaults": dict(SETTINGS_DEFAULTS),
                "plain_words": ["my balance", "shop",
                                "quick buy bunker", "long btc 50000 5x",
                                "buy land in ghana", "nuke <player>", "devon benchmark", "devon parity", "shops",
                                "browse war", "browse shops", "tap a card button",
                                "settings", "turn off gang",
                                "reset settings", "armoury",
                                "vehicles", "movement",
                                "awakening", "captives", "rewards", "daily",
                                "hunt", "business", "decorations",
                                "tools", "petroleum",
                                "suggestions", "rebalance", "joint clash",
                                "next actions"]}
    if action == "help":
        reads = [a for a in SEPTORCH_ACTIONS
                 if a not in _WRITE_ACTIONS]
        return {"ok": True, "action": action,
                "reads": reads, "writes_post_only":
                sorted(_WRITE_ACTIONS),
                "catalog_counts": CATALOG_COUNTS,
                "catalog_census": _catalog_census_inner(),
                "caps": {"max_leverage": MAX_LEVERAGE,
                         "max_order_ngn": MAX_ORDER_NGN},
                "examples": ["help", "catalog query=btc",
                    "market kind=crypto page=2", "shop query=war",
                    "shops", "browse kind=war page=1",
                    "browse query=drone sort=price_asc",
                    "shop_quote item=medkit qty=10",
                    "quick_buy item=medkit qty=10",
                    "armoury", "vehicles",
                    "vehicle_buy item=scout-bike qty=1",
                    "movement", "move country=ghana",
                    "awakening", "captives", "rewards", "daily",
                    "daily_claim", "hunt", "hunt_go item=savanna",
                    "business", "decorations",
                    "decoration_claim item=all", "tools",
                    "petroleum", "suggestions", "rebalance",
                    "long btc 50000 5x", "buy land in ghana"],
                "next": "catalog search, then quote, then trade",
                "real_money": False}
    if action == "parity":
        return {"ok": True, "action": action, **_parity_matrix_inner()}
    if action == "assassins":
        _tier_f, _tsrc, _terr = _default_slug(
            item, symbol, query, set(ASSASSIN_TIERS),
            "", action, "assassin tier")
        if _terr:
            return _terr
        _bad = _ignored_params(
            action, symbols=symbols, leverage=leverage,
            page=page, limit=limit, hours=hours,
            setting=setting, fill_slots=fill_slots,
            value=value, sort=sort, extra=_kw,
            target=target, clan=clan, country=country,
            kind=kind)
        if _bad:
            return _bad
        if amount or qty:
            return _err("bad_input",
                        f"{action} does not take "
                        "amount=/qty=")
        return {"ok": True, "action": action,
                **({"tier": _tier_f,
                    "intent_source": _tsrc}
                   if _tier_f else {}),
                "tiers": {k: {**v,
                    "loot_below_cost": v["loot_cap_ngn"]
                    < v["cost_ngn"],
                    "max_loss_pct_target_net":
                    ASSASSIN_MAX_LOSS_PCT_NET}
                    for k, v in ASSASSIN_TIERS.items()
                    if not _tier_f or k == _tier_f},
                "cooldown_s": ASSASSIN_COOLDOWN_S,
                "target_immunity_s":
                ASSASSIN_TARGET_IMMUNITY_S,
                "new_player_grace_s":
                ASSASSIN_NEW_PLAYER_GRACE_S,
                "counters": {"shield": "blocks",
                    "bunker2": "blocks",
                    "bodyguard": "blocks, consumed",
                    "presence_defense": _ASSASSIN_DEFENSE},
                "depot": {"cash_cap_ngn": DEPOT_CASH_CAP_NGN,
                    "withdraw_fee_pct":
                    DEPOT_WITHDRAW_FEE_PCT,
                    "item_cap": DEPOT_ITEM_CAP,
                    "raidable": True},
                "silent_dm": True, "group_public": False,
                "note": "loot received always below contract "
                        "cost — assassination is pressure, "
                        "never a farm (play NGN)",
                "real_money": False}
    if action == "benchmark":
        return _living_benchmark_inner()
    if action not in ("catalog", "market", "quotes", "quote",
                      "cbn"):
        _pinned_store, _pre_err = _store_preflight(store_path)
        if _pre_err is not None:
            return {**_pre_err, "live": False}
        store_path = _pinned_store
    if action == "next_actions":
        # Read door: flock snapshot (was _LOCK-only, torn vs
        # another process's flock writer), compute unlocked
        # on the private copy — holding _LOCK while queued
        # on flock wedged every in-process door.
        state = _locked_snapshot(store_path)
        if True:
            if state.get("_corrupt"):
                return _err("store_corrupt",
                            "Devon economy store corrupt — named")
            rows = []
            pk = _resolve_alias(
                state, str(player or actor or ""))
            rec = (state.get("players", {}) or {}).get(pk)
            if rec is None:
                rows = [
                    {"action": "join", "params": {},
                     "reason": "join the living economy"},
                    {"action": "shops", "params": {},
                     "reason": "browse Devon shops"},
                    {"action": "help", "params": {},
                     "reason": "what works, plain words"}]
            else:
                board = _rewards_board(state, rec, pk)
                for r in board["rows"]:
                    if r["claimable"]:
                        rows.append({
                            "action": r["action"],
                            "params": r.get("params", {}),
                            "reason": r["reason"],
                            "amount_ngn": r["amount_ngn"]})
                if pk in (state.get("captives", {}) or {}):
                    rows.insert(0, {
                        "action": "captives", "params": {},
                        "reason": "you are captive — ransom "
                                  "or escape first"})
                war = _open_war(state, rec.get("clan", ""))
                if war and war.get("status") == "active":
                    rows.append({
                        "action": "war_joint_list",
                        "params": {},
                        "reason": "active house war — rally "
                                  "a joint clash"})
                rows += [
                    {"action": "armoury", "params": {},
                     "reason": "mech, vehicles, awakening"},
                    {"action": "shops", "params": {},
                     "reason": "browse Devon shops"},
                    {"action": "balance", "params": {},
                     "reason": "wallet, bank, vault"}]
            _next = rows[0]["action"] if rows else "help"
            rows, meta = _page(rows, query, page, limit)
            if meta.get("ok") is False:
                return {**meta, "action": action}
            return {"ok": True, "action": action,
                    "rows": rows, **meta, "next": _next,
                    "next_scope": "global_first",
                    "real_money": False}
    _orig_identity = (player, actor, target)
    if not action.startswith("link_") and action not in (
            "ux_plan", "ux_tap_host", "tap",
            # Store-independent reads: a colon name must not
            # flock (or create the lock file) for catalog/
            # market/quote data that never touches the store.
            "catalog", "market", "quotes", "quote", "cbn"):
        # Linked host actor acts as the canonical record on EVERY
        # door (shop_quote/units/unit_quote return before the
        # main alias block below).
        if ":" in str(player or "") or ":" in str(
                actor or "") or ":" in str(target or ""):
            # One locked snapshot: player/actor/target must
            # resolve against the same identity state, not
            # three loads torn across a link/unlink.
            _asnap = _locked_snapshot(store_path)
            if ":" in str(player or ""):
                player = _alias_resolved(
                    store_path, player, _asnap)
            if ":" in str(actor or ""):
                actor = _alias_resolved(
                    store_path, actor, _asnap)
            if ":" in str(target or ""):
                target = _alias_resolved(
                    store_path, target, _asnap)
    if action in ("shops", "browse"):
        state = _locked_snapshot(store_path)
        if True:
            if state.get("_corrupt"):
                return _err("store_corrupt",
                            "septorch store corrupt — "
                            "named, not reset")
            if action == "shops":
                return _shops(state, query=query, page=page,
                              limit=limit)
            return _browse(state, kind=kind or item, query=query,
                           page=page, limit=limit, sort=sort)
    if action in ("catalog", "market"):
        params = _browse_page_params(page, limit)
        if isinstance(params, dict):
            return {**params, "action": action}
        page, limit = params
        if not isinstance(query, str) or len(query) > 64 or any(
                ord(c) < 32 or ord(c) == 127 for c in query):
            return _err("bad_input",
                        "query must be <=64 printable chars")
        if not isinstance(kind, str):
            return _err("bad_input", "kind must be text")
        want_kind = kind.strip().lower()
        valid_kinds = ({"crypto", "forex", "stock", "ngx",
                        "shop", "land"}
                       | {v["kind"] for v in SHOP.values()})
        if want_kind and want_kind not in valid_kinds:
            return _err("bad_input",
                        "unknown catalog kind — use crypto|"
                        "forex|stock|ngx|shop|land or a shop "
                        "category")
    if action == "catalog":
        rows = ([{"kind": v[0], "symbol": _market_display(k),
                  "name": _market_display(k),
                  "canonical_id": k,
                  "qualified_id":
                      f"{v[0]}:{_market_display(k)}"}
                 for k, v in sorted(MARKETS.items())]
                + [{"kind": "shop", "symbol": k,
                    "name": v["name"],
                    "canonical_id": f"shop:{k}",
                    "category": v["kind"]}
                   for k, v in sorted(SHOP.items())]
                + [{"kind": "land", "symbol": k,
                    "name": k.replace("-", " ").title(),
                    "canonical_id": f"land:{k}"}
                   for k in sorted(COUNTRIES)])
        if want_kind:
            rows = [r for r in rows if r["kind"] == want_kind
                    or r.get("category") == want_kind]
        rows, meta = _page(rows, query, page, limit)
        if meta.get('ok') is False:
            return {**meta, "action": action}
        return {"ok": True, "action": action, "rows": rows,
                **meta, "kind": want_kind,
                "catalog_counts": CATALOG_COUNTS,
                "catalog_census": _catalog_census_inner(),
                "real_money": False}
    if action == "market":
        syms = [s for s in sorted(MARKETS)
                if not want_kind
                or MARKETS[s][0] == want_kind]
        # Field rows, never bare string keys: symbol/name
        # (display) + kind are the visible fields, the
        # qualified kind:SYMBOL key is an exact handle
        # only — query=":" matches nothing, query=
        # "crypto:BTC" finds that colliding entry,
        # query="btc"/"crypto" search visible text.
        _mrows = [{"kind": MARKETS[s][0],
                   "symbol": _market_display(s),
                   "name": _market_display(s),
                   "canonical_id":
                       f"{MARKETS[s][0]}:"
                       f"{_market_display(s)}",
                   "_key": s} for s in syms]
        _mrows, meta = _page(_mrows, query, page, limit)
        syms = [r["_key"] for r in _mrows] \
            if _mrows is not None else []
        if meta.get('ok') is False:
            return {**meta, "action": action}
        if not syms:
            return {"ok": True, "action": action,
                    "rows": [], "quotes": [], "kind": want_kind,
                    **meta,
                    "silent_drops": 0, "real_money": False}
        bulk = _bulk_quotes_inner(syms, fetcher=fetcher)
        return {"ok": True, "action": action,
                "kind": want_kind,
                "quotes": bulk["quotes"],
                "ok_count": bulk["ok_count"],
                "down_count": bulk["down_count"],
                "silent_drops": 0, **meta, "real_money": False}
    if action == "quotes":
        return _bulk_quotes_inner(symbols or symbol or query,
                           fetcher=fetcher)
    if action == "quote":
        q = _quote_inner(symbol, fetcher=fetcher)
        return {**q, "action": action} if q.get("ok") else q
    if action == "cbn":
        out = _cbn_rate_inner(fetcher=fetcher)
        return {**out, "action": action} if out.get("ok") else out
    if action == "inflation":
        cpi = _nigeria_cpi_inner(fetcher=fetcher)
        state = _locked_snapshot(store_path)
        if state.get("_corrupt"):
            return _err("store_corrupt",
                        "septorch store corrupt — named")
        index = state.get("inflation_index", 1.0)
        return {"ok": True, "action": action,
                "shop_inflation_index": index,
                "cpi": cpi if cpi.get("ok") else
                {"ok": False, "error": cpi["error"]},
                "note": "shop index rises 0.1% per sale, decays "
                        "toward 1.0; CPI is annual macro context"}

    if action in ("season", "season_board", "clans", "clan",
                  "clan_board", "wars", "war", "war_board",
                  "alliances", "alliance", "alliance_board",
                  "tournaments", "tournament", "ranked_board",
                  "ranked", "duels"):
        # Whole-state RMW (_roll_season/_lazy_all/_save): take
        # the interprocess flock like the main dispatch, else a
        # second process's transfer/claim is lost-updated by
        # this board read.
        _pinned = _store_path(store_path)
        with _thread_lock(), _store_lock(_pinned):
            state = _load(_pinned)
            if state.get("_corrupt"):
                return _err("store_corrupt",
                            "Devon economy store corrupt — named")
            for _coll in ("clans", "wars", "tournaments",
                          "alliances", "duels", "players"):
                if _coll in state and not isinstance(
                        state[_coll], dict):
                    return _err("store_corrupt",
                                f"{_coll} store corrupt "
                                "— named")
            _rolled = _roll_season(state)
            if _rolled or _lazy_all(state):
                _save(_pinned, state)
            if action in ("alliances", "alliance",
                          "alliance_board"):
                als = state.get("alliances", {})
                if not isinstance(als, dict) or any(
                        not isinstance(a, dict)
                        for a in als.values()):
                    return _err("store_corrupt",
                                "alliances store corrupt "
                                "— named")
                def _al_key(name):
                    """(alliance key, ambiguous, known)"""
                    _exact = _canon(str(name or ""))
                    _hits = []
                    if _exact in als:
                        _hits.append(_exact)
                    _f = _fold(name)
                    if _f:
                        for _k, _a in als.items():
                            if not isinstance(_k, str):
                                continue
                            _d = _a.get("name", "")
                            if _k not in _hits and (
                                    _fold(_k) == _f or (
                                        isinstance(_d, str)
                                        and _d
                                        and _fold(_d) == _f)):
                                _hits.append(_k)
                    _ck, _amb = _resolve_clan_key(
                        state, name)
                    if _amb:
                        return None, True, True
                    _via = ""
                    if _ck:
                        _via = state.get("clans", {}).get(
                            _ck, {}).get("alliance", "")
                    _all = set(_hits)
                    if _via:
                        _all.add(_via)
                    if len(_all) > 1:
                        return None, True, True
                    if _all:
                        return _all.pop(), False, True
                    return None, False, bool(_ck)
                if action == "alliance":
                    _names = [x for x in (clan, item, query)
                              if str(x or "").strip()]
                    _aks = []
                    for _n in _names:
                        _ak, _amb, _known = _al_key(_n)
                        if _amb:
                            return _err(
                                "bad_input",
                                "ambiguous alliance/clan "
                                "name — name it exactly")
                        if _ak is None:
                            return _err(
                                "not_found",
                                "no such alliance — "
                                "action=alliances")
                        _aks.append(_ak)
                    if len(set(_aks)) > 1:
                        return _err("bad_input",
                                    "names resolve to "
                                    "different alliances")
                    if not _aks or _aks[0] not in als:
                        return _err("not_found",
                                    "no such alliance — "
                                    "action=alliances")
                    return {"ok": True, "action": action,
                            **_alliance_public(
                                state, als[_aks[0]])}
                _vals = list(als.values())
                _resolved = ""
                _lname = clan if str(
                    clan or "").strip() else item
                if str(clan or "").strip() and str(
                        item or "").strip():
                    _k1, _a1 = _resolve_clan_key(state, clan)
                    _k2, _a2 = _resolve_clan_key(state, item)
                    if _a1 or _a2 or _k1 != _k2:
                        _e = _err("bad_input",
                                  "clan/item name "
                                  "different clans")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                if str(_lname or "").strip():
                    ckey, _amb = _resolve_clan_key(
                        state, _lname)
                    if _amb:
                        _e = _err(
                            "bad_input",
                            "ambiguous clan name — "
                            "name the exact clan")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    if ckey is None:
                        _e = _err(
                            "not_found",
                            "no such clan — "
                            "action=clans lists them")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    _resolved = _clan_display(state, ckey)
                    _vals = [
                        a for a in _vals
                        if isinstance(a, dict)
                        and isinstance(a.get("clans"),
                                       (list, tuple))
                        and ckey in a["clans"]]
                rows = [_alliance_public(state, a)
                        for a in _vals]
                rows.sort(key=lambda r: (-r["season_points"],
                                         -r["rating"],
                                         r["alliance"]))
                _csum = _corrupt_summary(rows, policy="door_refuses_record_junk")
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action, **_csum}
                return {"ok": True, "action": action,
                        "rows": rows, **_csum, **meta,
                        **({"resolved_clan": _resolved}
                           if _resolved else {}),
                        "rules": "allied clans cannot war each "
                        "other; vault withdraw capped at own "
                        "net deposits; ex-ally war cooldown 24h",
                        "real_money": False}
            if action in ("tournaments", "tournament"):
                ts = state.get("tournaments", {})
                if not isinstance(ts, dict):
                    return _err("store_corrupt",
                                "tournaments store corrupt "
                                "— named")
                if action == "tournament":
                    if page != 1 or limit != 20:
                        return _err(
                            "bad_input",
                            "tournament does not take "
                            "page=/limit= — tournaments "
                            "pages")
                    _ids = [str(x).strip()
                            for x in (item, query)
                            if str(x or "").strip()
                            and str(x).strip() in ts]
                    if len(set(_ids)) > 1:
                        return _err("bad_input",
                                    "item/query name "
                                    "different tournaments")
                    t = ts.get(_ids[0]) if _ids else None
                    if _ids and not isinstance(t, dict):
                        return _err("store_corrupt",
                                    "tournament record "
                                    "corrupt — named")
                    _names = [(clan, True)] if str(
                        clan or "").strip() else []
                    _names += [
                        (x, False) for x in (item, query)
                        if str(x or "").strip()
                        and str(x).strip() not in ts]
                    _keys = []
                    for _n, _explicit in _names:
                        _k, _amb = _resolve_clan_key(
                            state, _n)
                        if _amb:
                            return _err(
                                "bad_input",
                                "ambiguous clan name — "
                                "name the exact clan")
                        if _k is None:
                            if _explicit:
                                return _err(
                                    "not_found",
                                    "no such clan — "
                                    "action=clans lists them")
                            if _ids:
                                return _err(
                                    "bad_input",
                                    "named item/query is "
                                    "no clan — nothing "
                                    "was used")
                            return _err(
                                "not_found",
                                "no such tournament — "
                                "action=tournaments")
                        _keys.append(_k)
                    if len(set(_keys)) > 1:
                        return _err("bad_input",
                                    "names resolve to "
                                    "different clans")
                    ckey = _keys[0] if _keys else ""
                    if t is not None and not isinstance(
                            t.get("entrants"), (list, tuple)):
                        return _err("store_corrupt",
                                    "tournament entrants "
                                    "corrupt — named")
                    if t is not None and ckey and ckey not in (
                            t.get("entrants") or []):
                        return _err("bad_input",
                                    "named clan is not an "
                                    "entrant in the named "
                                    "tournament")
                    if t is None and ckey:
                        _cands = [
                            x for x in ts.values()
                            if isinstance(x, dict)
                            and isinstance(
                                x.get("entrants"),
                                (list, tuple))
                            and ckey in x["entrants"]]
                        t = next(
                            (x for x in reversed(_cands)
                             if x.get("status") in (
                                 "registering", "running")),
                            None) or (_cands[-1]
                                      if _cands else None)
                    if t is None:
                        return _err("not_found",
                                    "no such tournament — "
                                    "action=tournaments")
                    return {"ok": True, "action": action,
                            "intent_source": (
                                "named_id" if _ids
                                else "clan_name"),
                            **({"resolved_clan":
                                _clan_display(state, ckey)}
                               if ckey else {}),
                            **_tourney_public(state, t)}
                _vals = list(ts.values())
                if any(not isinstance(x, dict)
                       or not isinstance(
                           x.get("entrants"), (list, tuple))
                       for x in _vals):
                    return _err("store_corrupt",
                                "tournament record "
                                "corrupt — named")
                _resolved = ""
                _lname = clan if str(
                    clan or "").strip() else item
                if str(clan or "").strip() and str(
                        item or "").strip():
                    _k1, _a1 = _resolve_clan_key(state, clan)
                    _k2, _a2 = _resolve_clan_key(state, item)
                    if _a1 or _a2 or _k1 != _k2:
                        _e = _err("bad_input",
                                  "clan/item name "
                                  "different clans")
                        return {**_e,
                                **_war_clan_summary(state)} \
                            if action == "war_board" else _e
                if str(_lname or "").strip():
                    ckey, _amb = _resolve_clan_key(
                        state, _lname)
                    if _amb:
                        _e = _err(
                            "bad_input",
                            "ambiguous clan name — "
                            "name the exact clan")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    if ckey is None:
                        _e = _err(
                            "not_found",
                            "no such clan — "
                            "action=clans lists them")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    _resolved = _clan_display(state, ckey)
                    _vals = [
                        x for x in _vals
                        if isinstance(x, dict)
                        and isinstance(x.get("entrants"),
                                       (list, tuple))
                        and ckey in x["entrants"]]
                rows = [_tourney_public(state, t) for t in
                        reversed(_vals)]
                if kind:
                    rows = [r for r in rows
                            if r["status"] == kind.lower()]
                _csum = _corrupt_summary(rows, policy="door_refuses_record_junk")
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action, **_csum}
                return {"ok": True, "action": action,
                        "rows": rows, **_csum, **meta,
                        **({"resolved_clan": _resolved}
                           if _resolved else {}),
                        "kind": kind.lower() if kind else "",
                        "rules": "entry escrowed from treasury, "
                        "seeded single-elim 4/8/16, winner pot "
                        "minus 5% burn, tie higher seed advances",
                        "real_money": False}
            if action in ("ranked_board", "ranked", "duels"):
                _berr = _board_ignored(
                    action, action == "duels",
                    target=target, symbol=symbol,
                    symbols=symbols, country=country,
                    setting=setting, sort=sort,
                    amount=amount, qty=qty,
                    leverage=leverage, hours=hours,
                    fill_slots=fill_slots, value=value,
                    kind=kind,
                    price=_kw.get("price"),
                    format=_kw.get("format"))
                if _berr:
                    return {**_berr,
                            **_ranked_clan_summary(state)} \
                        if action == "ranked_board" \
                        else _berr
                _bkey, _bres, _berr = _board_clan(
                    state, clan, item)
                if _berr:
                    return {**_berr,
                            **_ranked_clan_summary(state)} \
                        if action == "ranked_board" \
                        else _berr
                _bextra = ({"resolved_clan": _bres,
                            "intent_source": "clan_name"}
                           if _bkey else {})
                if action == "duels":
                    _dvals = list(reversed(list(
                        state.get("duels", {}).values())))
                    if any(not isinstance(d, dict) or
                           not isinstance(
                               d.get("challenger"), str) or
                           not isinstance(
                               d.get("opponent"), str)
                           for d in _dvals):
                        return _err(
                            "store_corrupt",
                            "duel record corrupt — named")
                    if _bkey:
                        _dvals = [
                            d for d in _dvals
                            if isinstance(d, dict) and any(
                                _in_board_clan(
                                    state, _bkey, d.get(side),
                                    state["players"].get(
                                        d.get(side), {}))
                                for side in ("challenger",
                                             "opponent"))]
                    if any(_duel_corrupt(d) or
                           not isinstance(
                               state["players"].get(
                                   d["challenger"], {}),
                               dict) or
                           not isinstance(
                               state["players"].get(
                                   d["opponent"], {}), dict)
                           for d in _dvals):
                        return _err(
                            "store_corrupt",
                            "duel record corrupt — named")
                    rows = [_duel_public(state, d)
                            for d in _dvals]
                    if kind:
                        _kind = str(kind).strip().lower()
                        if _kind not in (
                                "challenged", "declined",
                                "active", "settled",
                                "expired"):
                            return _err(
                                "bad_input",
                                "duels kind must be "
                                "challenged|declined|active|"
                                "settled|expired")
                        rows = [r for r in rows
                                if r["status"] == _kind]
                    _csum = _corrupt_summary(rows, policy="door_refuses_record_junk")
                    rows, meta = _page(rows, query, page, limit)
                    if meta.get('ok') is False:
                        return {**meta, "action": action,
                                **_csum}
                    return {"ok": True, "action": action,
                            "rows": rows, **_csum, **meta,
                            **_bextra,
                            "kind": _kind if kind else "",
                            "real_money": False}
                _bpairs, _berr = _board_players(state, _bkey)
                if _berr:
                    return {**_berr,
                            **_ranked_clan_summary(
                                state, _bkey)}
                for _k, _x in _bpairs:
                    if not _finite_num(
                            _x.get("rating", RANKED_START)) \
                            or any(not _finite_num(
                                _x.get(_f, 0)) or not (
                                    0 <= _x.get(_f, 0)
                                    <= 10 ** 9)
                                for _f in (
                                    "ranked_wins",
                                    "ranked_losses",
                                    "ranked_draws")):
                        return {**_err(
                            "store_corrupt",
                            "player rating corrupt — named"),
                            **_ranked_clan_summary(
                                state, _bkey)}
                rows = sorted(
                    ({"player": x["name"],
                      "rating": x.get("rating", RANKED_START),
                      "tier": _tier(x.get("rating",
                                          RANKED_START)),
                      "wins": x.get("ranked_wins", 0),
                      "losses": x.get("ranked_losses", 0),
                      "draws": x.get("ranked_draws", 0),
                      "clan": x.get("clan", "")}
                     for _k, x in _bpairs),
                    key=lambda r: (-r["rating"], r["player"]))
                if action == "ranked" and player:
                    if page != 1 or limit != 20:
                        return _err(
                            "bad_input",
                            "ranked does not take "
                            "page=/limit= — ranked_board "
                            "pages")
                    pk = _canon(str(player))
                    me = state["players"].get(pk)
                    if me is None:
                        return _err("not_joined",
                                    "not joined — join first")
                    if str(query or "").strip():
                        return _err(
                            "bad_input",
                            "ranked does not take query= — "
                            "ranked_board query= searches")
                    if _bkey and not _in_board_clan(
                            state, _bkey, pk, me):
                        return _err(
                            "bad_input",
                            "clan is not your clan — "
                            "ranked_board clan= lists that "
                            "clan")
                    _apairs, _aerr = _board_players(
                        state, None)
                    if _aerr:
                        return _aerr
                    if any(not _finite_num(
                            x.get("rating", RANKED_START))
                           for _k, x in _apairs):
                        return {**_err(
                            "store_corrupt",
                            "player rating corrupt — named"),
                            **_ranked_clan_summary(
                                state, _bkey)}
                    _all_rows = sorted(
                        _apairs,
                        key=lambda kv: (
                            -kv[1].get("rating",
                                       RANKED_START),
                            kv[1]["name"]))
                    rank = next(i + 1 for i, (_k, _x) in
                                enumerate(_all_rows)
                                if _k == pk)
                    duel = _open_duel(state, pk)
                    return {"ok": True, "action": action,
                            **_bextra,
                            "player": me["name"], "rank": rank,
                            "rating": me.get("rating",
                                             RANKED_START),
                            "tier": _tier(me.get(
                                "rating", RANKED_START)),
                            "tiers": [n for _, n in _TIERS],
                            "open_duel": _duel_public(state, duel)
                            if duel else None,
                            "queued": pk in state.get(
                                "ranked_queue", {}),
                            "real_money": False}
                _citems = [(_ck, c) for _ck, c in state.get(
                    "clans", {}).items()
                    if not _bkey or _ck == _bkey]
                # Builder rows first (total/safe) so the
                # corrupt summary is exact even when the
                # door refuses: refused fields are counted
                # and named, never a misleading zero.
                _clan_all = sorted(
                    (_ranked_clan_public(state, _ck, c)
                     for _ck, c in _citems),
                    key=lambda r: (-r["rating"], r["clan"]))
                _ccsum = {
                    "clan_" + k: v for k, v in
                    _corrupt_summary(
                        _clan_all,
                        scope=("filtered_clan_pre_query_"
                               "pre_page" if _bkey else
                               "global_all_clans_pre_"
                               "query_pre_page"),
                        policy="door_refuses_record_junk"
                    ).items()}
                if any(type(_ck) is not str or
                       not isinstance(c, dict) or
                       ("name" in c and type(
                           c["name"]) is not str) or
                       not _finite_num(
                           c.get("rating", RANKED_START)) or
                       not _finite_num(
                           c.get("tourney_wins", 0)) or
                       not 0 <= c.get("tourney_wins", 0)
                       <= 10 ** 9
                       for _ck, c in _citems):
                    return {**_err(
                        "store_corrupt",
                        "clan rating corrupt — named"),
                        **_ccsum,
                        "clan_corrupt_refused": True}
                # clan_rows paginates under the SAME
                # page/limit/query contract as player rows
                # (composite: clan beyond-end is named in
                # its own meta, never kills the player
                # page; player beyond-end still carries
                # the clan page + meta, never omits it).
                clan_rows, _cmeta = _page_composite(
                    _clan_all, query, page, limit)
                if clan_rows is None:
                    return {**_cmeta, "action": action,
                            **_ccsum}
                _clan_fields = {
                    "clan_rows_total": _cmeta["total"],
                    "clan_rows_unfiltered_total":
                        len(_clan_all),
                    "clan_rows_shown": _cmeta["shown"],
                    "clan_rows_paginated": True,
                    "clan_rows_pages": _cmeta["pages"],
                    "clan_rows_page": _cmeta["page"],
                    "clan_rows_limit": _cmeta["limit"],
                    "clan_rows_not_shown":
                        _cmeta["not_shown"],
                    "clan_rows_has_more": _cmeta["has_more"],
                    "clan_rows_page_beyond_end":
                        _cmeta["page_beyond_end"],
                    "clan_rows_silent_drops": 0,
                    "clan_rows_query_filtered":
                        bool(_cmeta["query"].strip()),
                    "clan_rows_query_scope":
                        "visible_fields+exact_handle",
                    "clan_search_truncated_rows":
                        _cmeta["search_truncated_rows"]}
                rows, meta = _page_composite(
                    rows, query, page, limit)
                if rows is None:
                    return {**meta, "action": action,
                            **_ccsum}
                if meta["page_beyond_end"] and \
                        meta["total"] and \
                        _cmeta["page_beyond_end"] and \
                        _cmeta["total"]:
                    return {**_err(
                        "not_found",
                        "page beyond end for players "
                        "and clans — refused, not "
                        "clamped"),
                        "action": action, "rows": [],
                        "clan_rows": clan_rows,
                        **_clan_fields, **_ccsum, **meta}
                return {"ok": True, "action": action,
                        "rows": rows, "clan_rows": clan_rows,
                        **_clan_fields, **_ccsum,
                        "meta_scope": "player_rows",
                        **meta, **_bextra,
                        "k_factor": RANKED_K,
                        "soft_reset": "season roll halves "
                        "distance from 1200",
                        "real_money": False}
            if action in ("wars", "war", "war_board"):
                wars = state.get("wars", {})
                if not isinstance(wars, dict):
                    return _err("store_corrupt",
                                "wars store corrupt — named")
                if action == "war":
                    _ids = [str(x).strip()
                            for x in (item, query)
                            if str(x or "").strip()
                            and str(x).strip() in wars]
                    if len(set(_ids)) > 1:
                        return _err("bad_input",
                                    "item/query name "
                                    "different wars")
                    war = wars.get(_ids[0]) if _ids else None
                    if _ids and not isinstance(war, dict):
                        return _err("store_corrupt",
                                    "war record corrupt "
                                    "— named")
                    _names = [(clan, True)] if str(
                        clan or "").strip() else []
                    _names += [
                        (x, False) for x in (item, query)
                        if str(x or "").strip()
                        and str(x).strip() not in wars]
                    _keys = []
                    for _n, _explicit in _names:
                        _k, _amb = _resolve_clan_key(
                            state, _n)
                        if _amb:
                            return _err(
                                "bad_input",
                                "ambiguous clan name — "
                                "name the exact clan")
                        if _k is None:
                            if _explicit:
                                return _err(
                                    "not_found",
                                    "no such clan — "
                                    "action=clans lists them")
                            if _ids:
                                return _err(
                                    "bad_input",
                                    "named item/query is "
                                    "no clan — nothing "
                                    "was used")
                            return _err(
                                "not_found",
                                "no such war — "
                                "action=wars lists them")
                        _keys.append(_k)
                    if len(set(_keys)) > 1:
                        return _err("bad_input",
                                    "names resolve to "
                                    "different clans")
                    ckey = _keys[0] if _keys else ""
                    if war is not None and ckey and ckey not in (
                            war.get("attacker"),
                            war.get("defender")):
                        return _err("bad_input",
                                    "named clan is not a "
                                    "side in the named war")
                    if war is None and ckey:
                        _cands = [
                            w for w in wars.values()
                            if isinstance(w, dict)
                            and ckey in (w.get("attacker"),
                                         w.get("defender"))]
                        war = next(
                            (w for w in reversed(_cands)
                             if w.get("status") in (
                                 "challenged", "active")),
                            None) or (_cands[-1]
                                      if _cands else None)
                    if war is None:
                        return _err("not_found",
                                    "no such war — "
                                    "action=wars lists them")
                    return {"ok": True, "action": action,
                            "intent_source": (
                                "named_id" if _ids
                                else "clan_name"),
                            **({"resolved_clan":
                                _clan_display(state, ckey)}
                               if ckey else {}),
                            **_war_public(state, war)}
                if action == "wars" and any(
                        not isinstance(x, dict)
                        for x in wars.values()):
                    return {**_err(
                        "store_corrupt",
                        "war record corrupt "
                        "— named"),
                        **_corrupt_summary(
                            [_war_public(state, w)
                             for w in wars.values()],
                            policy="door_refuses_"
                                   "record_junk"),
                        "corrupt_refused": True}
                _resolved = ""
                ckey = ""
                _lname = clan if str(
                    clan or "").strip() else item
                if str(clan or "").strip() and str(
                        item or "").strip():
                    _k1, _a1 = _resolve_clan_key(state, clan)
                    _k2, _a2 = _resolve_clan_key(state, item)
                    if _a1 or _a2 or _k1 != _k2:
                        _e = _err("bad_input",
                                  "clan/item name "
                                  "different clans")
                        return {**_e,
                                **_war_clan_summary(state)} \
                            if action == "war_board" else _e
                if str(_lname or "").strip():
                    ckey, _amb = _resolve_clan_key(
                        state, _lname)
                    if _amb:
                        _e = _err(
                            "bad_input",
                            "ambiguous clan name — "
                            "name the exact clan")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    if ckey is None:
                        _e = _err(
                            "not_found",
                            "no such clan — "
                            "action=clans lists them")
                        return {**_e,
                                **_war_clan_summary(state)}                             if action == "war_board" else _e
                    _resolved = _clan_display(state, ckey)
                if action == "war_board":
                    _werr = _board_ignored(
                        action, False, target=target,
                        symbol=symbol, symbols=symbols,
                        country=country,
                        setting=setting, sort=sort,
                        amount=amount, qty=qty,
                        leverage=leverage, hours=hours,
                        fill_slots=fill_slots,
                        value=value, kind=kind,
                        price=_kw.get("price"),
                        format=_kw.get("format"))
                    if _werr:
                        return {**_werr,
                                **_war_clan_summary(state)}
                    _witems = [(_ck, c) for _ck, c in
                               state.get(
                                   "clans", {}).items()
                               if not ckey or _ck == ckey]
                    rows = [_war_clan_public(state, _ck, c)
                            for _ck, c in _witems]
                    if any(not isinstance(c, dict) or
                           type(_ck) is not str or
                           ("name" in c and type(
                               c["name"]) is not str) or
                           any(not _finite_num(
                               c.get(_f, 0)) for _f in (
                                   "war_wins",
                                   "war_losses",
                                   "war_draws")) or
                           not _is_str_list(
                               c.get("members", []))
                           for _ck, c in _witems):
                        return {**_err(
                            "store_corrupt",
                            "clan war record corrupt "
                            "— named"),
                            **_corrupt_summary(
                                rows,
                                scope=("filtered_clan_"
                                       "pre_query_pre_page"
                                       if ckey else
                                       "global_all_clans_"
                                       "pre_query_pre_page"),
                                policy="door_refuses_"
                                       "record_junk"),
                            "corrupt_refused": True}
                    rows.sort(key=lambda r: (-r["war_points"],
                                             -r["wins"],
                                             r["clan"]))
                    _csum = _corrupt_summary(
                        rows,
                        scope=("filtered_clan_pre_query_"
                               "pre_page" if ckey else
                               "global_all_clans_pre_"
                               "query_pre_page"),
                        policy="door_refuses_record_junk")
                    rows, meta = _page(rows, query, page, limit)
                    if meta.get('ok') is False:
                        return {**meta, "action": action,
                                **_csum}
                    return {"ok": True, "action": action,
                            "rows": rows, **_csum, **meta,
                            **({"resolved_clan": _resolved}
                               if _resolved else {}),
                            "real_money": False}
                _vals = [
                    w for w in wars.values()
                    if not ckey or (isinstance(w, dict)
                                    and ckey in (
                                        w.get("attacker"),
                                        w.get("defender")))]
                rows = [_war_public(state, w) for w in
                        reversed(_vals)]
                if kind:
                    rows = [r for r in rows
                            if r["status"] == kind.lower()]
                _csum = _corrupt_summary(rows, policy="door_refuses_record_junk")
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action, **_csum}
                return {"ok": True, "action": action,
                        "rows": rows, **_csum, **meta,
                        **({"resolved_clan": _resolved}
                           if _resolved else {}),
                        "kind": kind.lower() if kind else "",
                        "rules": "declare escrows stake, accept "
                        "matches it, strikes score vs shield/"
                        "bunker, winner pot minus 5% burn, draw "
                        "refunds both, one open war per clan",
                        "real_money": False}
            if action == "season":
                _berr = _board_ignored(
                    action, False, target=target,
                    symbol=symbol, symbols=symbols,
                    country=country, setting=setting,
                    sort=sort, amount=amount, qty=qty,
                    leverage=leverage, hours=hours,
                    fill_slots=fill_slots, value=value,
                    kind=kind, query=query)
                if _berr:
                    return _berr
                _bkey, _bres, _berr = _board_clan(
                    state, clan, item)
                if _berr:
                    return _berr
                return {"ok": True, "action": action,
                        **({"resolved_clan": _bres,
                            "intent_source": "clan_name"}
                           if _bkey else {}),
                        **_season_window(state["season_id"]),
                        "archive": state.get("season_archive", []),
                        "points_table": _SEASON_POINTS,
                        "claim": "season_claim once per season: "
                        ">=100pts 1 ticket, >=250pts +250k play "
                        "NGN, >=500pts +1m play NGN + ticket",
                        "real_money": False}
            if action == "season_board":
                _berr = _board_ignored(
                    action, False, target=target,
                    symbol=symbol, symbols=symbols,
                    country=country, setting=setting,
                    sort=sort, amount=amount, qty=qty,
                    leverage=leverage, hours=hours,
                    fill_slots=fill_slots, value=value,
                    kind=kind)
                if _berr:
                    return _berr
                _bkey, _bres, _berr = _board_clan(
                    state, clan, item)
                if _berr:
                    return _berr
                _bpairs, _berr = _board_players(state, _bkey)
                if _berr:
                    return _berr
                for _k, _x in _bpairs:
                    _pt = _x.get("season_points", 0)
                    if isinstance(_pt, bool) or not isinstance(
                            _pt, (int, float)) or \
                            _pt != _pt or _pt in (
                                float("inf"), float("-inf")):
                        return _err(
                            "store_corrupt",
                            "season points corrupt — named")
                rows = sorted(
                    ({"player": x["name"],
                      "points": x.get("season_points", 0),
                      "clan": x.get("clan", "")}
                     for _k, x in _bpairs),
                    key=lambda r: (-r["points"], r["player"]))
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        **_season_window(state["season_id"]),
                        "rows": rows, **meta,
                        **({"resolved_clan": _bres,
                            "intent_source": "clan_name"}
                           if _bkey else {}),
                        "real_money": False}
            clans = state.get("clans", {})
            if action == "clan":
                _names = [x for x in (clan, item, query)
                          if str(x or "").strip()]
                _keys = []
                for _n in _names:
                    _k, _amb = _resolve_clan_key(state, _n)
                    if _amb:
                        return _err("bad_input",
                                    "ambiguous clan name — "
                                    "name the exact clan")
                    if _k is None:
                        return _err("not_found",
                                    "no such clan — "
                                    "action=clans lists them")
                    _keys.append(_k)
                if len(set(_keys)) > 1:
                    return _err("bad_input",
                                "names resolve to "
                                "different clans")
                if not _keys:
                    return _err("not_found",
                                "no such clan — "
                                "action=clans lists them")
                ckey = _keys[0]
                return {"ok": True, "action": action,
                        "intent_source": "clan_name",
                        "resolved_clan":
                            _clan_display(state, ckey),
                        **_clan_public(state, clans[ckey])}
            _row_keys = list(clans.keys())
            rows = [_clan_public(state, c)
                    for c in clans.values()]
            _resolved = ""
            _lname = clan if str(
                clan or "").strip() else item
            if str(clan or "").strip() and str(
                    item or "").strip():
                _k1, _a1 = _resolve_clan_key(state, clan)
                _k2, _a2 = _resolve_clan_key(state, item)
                if _a1 or _a2 or _k1 != _k2:
                    return _err("bad_input",
                                "clan/item name "
                                "different clans")
            if str(_lname or "").strip():
                ckey, _amb = _resolve_clan_key(state, _lname)
                if _amb:
                    return _err("bad_input",
                                "ambiguous clan name — "
                                "name the exact clan")
                if ckey is None:
                    return _err("not_found",
                                "no such clan — "
                                "action=clans lists them")
                _resolved = _clan_display(state, ckey)
                rows = [r for _rk, r in zip(_row_keys, rows)
                        if _rk == ckey]
            rows.sort(key=lambda r: (-r["season_points"],
                                     -r["treasury_ngn"],
                                     r["clan"]))
            _csum = _corrupt_summary(rows)
            rows, meta = _page(rows, query, page, limit)
            if meta.get('ok') is False:
                return {**meta, "action": action, **_csum}
            return {"ok": True, "action": action, "rows": rows,
                    **_csum, **meta,
                    **({"resolved_clan": _resolved}
                       if _resolved else {}),
                    "real_money": False}
    if action in ("shop", "land", "leaderboard") and not player:
        state = _locked_snapshot(store_path)
        if state.get("_corrupt"):
            return _err("store_corrupt",
                        "septorch store corrupt — named")
        if True:
            if action == "leaderboard":
                _berr = _board_ignored(
                    action, False, target=target,
                    symbol=symbol, symbols=symbols,
                    country=country, setting=setting,
                    sort=sort, amount=amount, qty=qty,
                    leverage=leverage, hours=hours,
                    fill_slots=fill_slots, value=value,
                    kind=kind)
                if _berr:
                    return _berr
                _bkey, _bres, _berr = _board_clan(
                    state, clan, item)
                if _berr:
                    return _berr
                _bpairs, _berr = _board_players(state, _bkey)
                if _berr:
                    return _berr
                rows = [_equity_row(state, p)
                        for _k, p in _bpairs]
                if any(x is None for x in rows):
                    return _err(
                        "store_corrupt",
                        "player money record corrupt "
                        "— named")
                rows = sorted(
                    rows, key=lambda r: -r["equity_ngn"])
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action, "rows": rows,
                        **meta,
                        **({"resolved_clan": _bres,
                            "intent_source": "clan_name"}
                           if _bkey else {}),
                        "real_money": False}
            if action == "shop":
                want = _fold(kind).replace(" ", "-")
                cats = sorted({v["kind"] for v in SHOP.values()})
                if want and want not in cats:
                    return _err("not_found",
                                f"unknown shop category "
                                f"{kind!r} — categories: "
                                + ", ".join(cats))
                rows = [{"slug": s, "name": v["name"],
                         "kind": v["kind"],
                         "repeatable":
                         s not in _NON_REPEATABLE,
                         "max_qty": MAX_BULK_QTY,
                         "price_ngn": _shop_price(state, s)}
                        for s, v in sorted(SHOP.items())
                        if not want or v["kind"] == want]
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action, "items": rows,
                        **meta, "category": want or "all",
                        "categories": [{"category": c, "items": sum(
                            1 for v in SHOP.values()
                            if v["kind"] == c)} for c in cats],
                        "inflation_index":
                        state["inflation_index"],
                        "real_money": False}
            rows = [{"country": c, "plots": n, "price_ngn":
                     int(round(pr*state["inflation_index"])),
                     "rent_ngn_day": rent}
                    for c, (n, pr, rent) in sorted(COUNTRIES.items())]
            rows, meta = _page(rows, query, page, limit)
            if meta.get('ok') is False:
                return {**meta, "action": action}
            return {"ok": True, "action": action, "countries": rows,
                    **meta, "real_money": False}
    if action == "shop_quote":
        if item and symbol and str(item).strip().lower() \
                != str(symbol).strip().lower():
            return _err("bad_input",
                        "shop_quote item and symbol name "
                        "different items")
        slug = str(item or symbol or "").strip().lower()
        if slug not in SHOP:
            return _err("bad_input",
                        f"unknown shop item {slug!r} — "
                        "search action=shop")
        qty_n = _bulk_qty(qty)
        if isinstance(qty_n, dict) and \
                qty_n.get("error_kind") != "qty_above_cap":
            return qty_n
        if isinstance(qty_n, int) and \
                slug in _NON_REPEATABLE and qty_n > 1:
            return _err("refused",
                        f"{slug} is not quantity-repeatable "
                        "(state effect, one at a time) — "
                        "refused, not clamped")
        with _thread_lock(), _store_lock(_store_path(store_path)):
            state = _load(_store_path(store_path))
            if state.get("_corrupt"):
                return _err("store_corrupt",
                            "septorch store corrupt — "
                            "named, not reset")
            pkey = _canon(player) if player else ""
            if pkey and pkey not in state["players"]:
                return _err("not_joined",
                            f"{player} has not joined — "
                            "action=join first")
            if isinstance(qty_n, dict):
                return _qty_cap_err(
                    state, slug, qty_n["requested_qty"],
                    pkey, "shop_quote")
            q = _shop_quote(state, slug, qty_n, pkey)
        return {"ok": True, "action": action, **q,
                "confirm": "quick_buy item=" + slug
                + f" qty={qty_n} amount={q['total_ngn']} "
                "(amount binds the quoted total; a moved "
                "price refuses stale, charges nothing)"}
    if action in ("units", "unit_quote"):
        with _thread_lock(), _store_lock(_store_path(store_path)):
            state = _load(_store_path(store_path))
            if state.get("_corrupt"):
                return _err("store_corrupt",
                            "septorch store corrupt — "
                            "named, not reset")
            pkey = _canon(player) if player else ""
            if pkey and pkey not in state["players"]:
                return _err("not_joined",
                            f"{player} has not joined — "
                            "action=join first")
            if not pkey:
                return _err("bad_input",
                            "player is required — max is "
                            "per player (wallet + slots)")
            p0 = state["players"][pkey]
            if action == "units":
                _ukind = str(kind or "").strip().lower()
                if _ukind not in ("", "train", "hire"):
                    return _err("bad_input",
                                "units kind must be "
                                "train|hire — nothing "
                                "charged")
                rows = []
                for kind0, roster in (("train", TRAIN_UNITS),
                                      ("hire", HIRE_UNITS)):
                    for slug0 in roster:
                        q0 = _unit_quote(state, p0, kind0,
                                         slug0, None)
                        rows.append({
                            k: q0[k] for k in (
                                "kind", "unit", "name",
                                "power_each", "unit_price_ngn",
                                "held_now", "cap",
                                "slots_to_cap", "max_qty",
                                "limited_by")})
                        rows[-1]["total_ngn"] = \
                            q0["max_total_ngn"]
                if _ukind:
                    rows = [r for r in rows
                            if r["kind"] == _ukind]
                rows, meta = _page(rows, query, page, limit)
                if meta.get("ok") is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        "player": p0["name"], "rows": rows,
                        **meta, "kind": _ukind,
                        "army": p0.get("army", {}),
                        "army_power": _army_power(p0),
                        "wallet_ngn": _ngn(p0["wallet_kobo"]),
                        "note": "max = min(slots, affordable, "
                                "order cap, per-order cap); "
                                "button carries qty+total, "
                                "confirm binds both",
                        "real_money": False}
            kind0 = str(kind or "").strip().lower()
            if item and symbol and _unit_slug(item) \
                    != _unit_slug(symbol):
                return _err("bad_input",
                            "unit_quote item and symbol "
                            "name different units")
            slug0 = _unit_slug(item or symbol)
            if not kind0:
                kind0 = ("train" if slug0 in TRAIN_UNITS
                         else "hire" if slug0 in HIRE_UNITS
                         else "")
            roster = (TRAIN_UNITS if kind0 == "train"
                      else HIRE_UNITS if kind0 == "hire"
                      else None)
            if roster is None or slug0 not in roster:
                return _err(
                    "bad_input",
                    f"unknown {kind0 or 'unit'} {slug0!r} — "
                    "train: " + ", ".join(TRAIN_UNITS)
                    + "; hire: " + ", ".join(HIRE_UNITS))
            if qty in (0, None, "", "all", "max"):
                qty_req = None
            else:
                qty_req = _unit_qty(qty)
                if isinstance(qty_req, dict):
                    return qty_req
            q0 = _unit_quote(state, p0, kind0, slug0, qty_req)
        return {"ok": True, "action": action, **q0,
                "confirm": f"{kind0}all item={slug0} "
                f"qty={q0['qty']} amount={q0['total_ngn']} "
                "(amount binds qty+unit+total; a moved "
                "price/slots/wallet refuses stale, "
                "charges nothing)"}
    _scope = str(_kw.get("scope") or "dm").lower()
    _surface = str(_kw.get("surface") or kind or "whatsapp").lower()
    if action == "ux_plan":
        return _ux_plan(player, actor, query, _surface, _scope,
                        store_path,
                        chat_key=str(_kw.get("chat_key") or ""))
    if action == "ux_tap_host":
        return _ux_tap_host(player, actor, query, kind, _scope,
                            op_id, store_path, fetcher,
                            chat_key=str(_kw.get("chat_key")
                                         or ""))
    if action == "link_begin":
        return _link_begin(player, actor, target, _scope, op_id,
                           store_path)
    if action == "link_redeem":
        return _link_redeem(player, actor, target, query, _scope,
                            op_id, store_path)
    if action == "link_status":
        return _link_status(player or actor, store_path)
    if action == "link_unlink":
        return _link_unlink(player, actor, target, _scope, op_id,
                            store_path)
    if action == "link_restamp":
        return _link_restamp(player, actor, _scope, op_id,
                             store_path)
    if action == "tap":
        # Payload door: actor-bound + exactly-once, chat
        # binding enforced when the caller supplies chat_key
        # (explicit empty refuses at claim); chat binding as
        # a host property lives on ux_tap_host, which always
        # supplies it. Absent chat_key = caller asserts the
        # chat context (named design, not a silent bypass).
        return _ux_tap(
            player, actor, query, kind, op_id, store_path,
            fetcher,
            chat_key=(str(_kw.get("chat_key") or "")
                      if "chat_key" in _kw else None))
    # Identity bridge alias resolution: a linked host actor acts
    # as the canonical legacy record; target aliases resolve too
    # so predation lands on the same record. No store rewrite.
    if player or actor or target:
        try:
            _st = _locked_snapshot(store_path)
            if not _st.get("_corrupt") and _st.get("identity_links"):
                if player:
                    player = _resolve_alias(_st, player)
                if actor:
                    actor = _resolve_alias(_st, actor)
                if target:
                    target = _resolve_alias(_st, target)
        except Exception:
            pass
    name = _player(player)
    if isinstance(name, dict):
        return name
    key = _canon(name)
    if actor and action in _WRITE_ACTIONS and _canon(actor) != key:
        return _err("refused", "actor does not match player — "
                    "impersonation refused")
    if op_id and (str(op_id) != str(op_id).strip()
                  or any(ord(c) < 33 or ord(c) == 127
                         or unicodedata.category(c) == "Cf"
                         for c in str(op_id))):
        return _err("bad_input", "op_id must be canonical: no "
                    "whitespace, control or zero-width chars")
    path = _store_path(store_path)
    if action in ("buy", "sell", "long", "short") \
            and item not in ("", None):
        _ires0 = _resolve_market(item) \
            if isinstance(item, str) else None
        if not isinstance(_ires0, str) or _ires0 != \
                _resolve_market(symbol):
            return _err(
                "bad_input",
                f"{action} item does not name the "
                "same market as symbol — nothing "
                "traded")
    if action in ("buy", "sell", "long", "short", "close"):
        # Fetch outside the flock; _quote_inner() inside serves
        # only this age-bounded cache. Wrapper clears it
        # per attempt and retries stale_quote bounded.
        _PREFETCHED_QUOTES.set(_prefetch_trade_quotes(
            action, symbol, item, key, store_path, fetcher,
            op_id=op_id, qty=qty, leverage=leverage,
            amount=amount))
    with _thread_lock(), _store_lock(path):
        state = _load(path)
        if state.get("_corrupt"):
            return _err("store_corrupt",
                        "Devon economy store corrupt — named, not reset")
        # Identity linearization: player/actor/target were
        # alias-resolved on a snapshot before this flock; a
        # link/unlink landing in between must not let a
        # now-unlinked host actor write as the canonical
        # record (or a newly linked one write as itself).
        # Recheck on THIS state, refuse retryable by name.
        for _orig, _cur in zip(_orig_identity,
                               (player, actor, target)):
            if ":" in str(_orig or "") and _resolve_alias(
                    state, _orig) != _canon(str(_cur or "")):
                return _err(
                    "refused", "identity link changed while "
                    "this was queued — retry, nothing charged")
        _rolled = _roll_season(state)
        if _rolled or _lazy_all(state):
            _save(path, state)
        scoped = f"{key}|{action}|{op_id}"
        fp = _op_fingerprint(
            action, key, target, symbol, amount, qty,
            leverage, item, country, clan, hours, query,
            page=page, limit=limit, kind=kind,
            symbols=symbols, setting=setting,
            fill_slots=fill_slots, value=value, sort=sort,
            extra={k: v for k, v in _kw.items()
                   if k not in ("scope", "surface",
                                "chat_key", "quote")})
        _ops = state.get("ops")
        if op_id and not isinstance(_ops, dict):
            return _err("store_corrupt",
                        "ops store corrupt — named, "
                        "nothing charged")
        scoped_new = f"{len(key)}:{key}|{action}|{op_id}"
        _legacy_key = bool(op_id) and \
            scoped_new not in _ops and scoped in _ops
        if op_id and (scoped_new in _ops or _legacy_key):
            prior = _ops[scoped_new if not _legacy_key
                         else scoped]
            if isinstance(prior, dict):
                _pfp = prior.get("fp")
                if _pfp not in (None, "") and \
                        not isinstance(_pfp, str):
                    return _err("store_corrupt",
                                "op fingerprint corrupt — "
                                "named, nothing charged")
                if _legacy_key and "|" in key and not _pfp:
                    return _err(
                        "conflict",
                        "legacy op record cannot bind a "
                        "pipe-named player — refused, "
                        "original preserved")
                if _pfp and _pfp != fp:
                    _legacy = _op_fingerprint_legacy(
                        action, key, target, symbol, amount,
                        qty, leverage, item, country, clan,
                        hours, query)
                    _legacy_ok = _pfp == _legacy
                    if not _legacy_ok:
                        def _variants(v):
                            out = [v]
                            try:
                                f = float(v)
                            except (TypeError, ValueError,
                                    OverflowError):
                                return out
                            out += [f, str(v)]
                            if f == int(f) and abs(f) < 1e15:
                                out.append(int(f))
                            return out
                        for _a in _variants(amount):
                            for _q in _variants(qty):
                                for _l in _variants(leverage):
                                    for _h in _variants(hours):
                                        if _pfp == \
                                                _op_fingerprint_legacy(
                                                action, key,
                                                target, symbol,
                                                _a, _q, _l,
                                                item, country,
                                                clan, _h,
                                                query):
                                            _legacy_ok = True
                    if not _legacy_ok:
                        return _err(
                            "conflict",
                            "op_id already used with a "
                            "different payload — refused, "
                            "original preserved")
                    # Upgrade-on-dedupe when every v2-only
                    # field is default: the v2 fingerprint
                    # then names the original intent, and
                    # unbound-field acceptance expires.
                    if not symbols and not kind and \
                            page in (1, 1.0, "", None) and \
                            limit in (20, 20.0, "", None) \
                            and not setting and \
                            fill_slots in (0, 0.0, "", None) \
                            and value in (None, "") and \
                            sort in ("name", "", None) and \
                            not {k: v for k, v in
                                 _kw.items()
                                 if k not in (
                                     "scope", "surface",
                                     "chat_key", "quote")}:
                        _up = {**prior, "fp": fp,
                               **_op_intent(state, prior,
                                            key, action)}
                        _ops[scoped_new] = _up
                        _ops.pop(scoped, None)
                        _save(path, state)
                    return {"ok": True, "action": action,
                            "deduped": True,
                            "receipt_hash":
                                prior.get("hash", ""),
                            "fingerprint_legacy_v1": True,
                            **_op_intent(state, prior, key, action),
                            "real_money": False}
                _out = {"ok": True, "action": action,
                        "deduped": True,
                        "receipt_hash": prior.get("hash", ""),
                        **_op_intent(state, prior, key, action),
                        "real_money": False}
                if not _pfp:
                    _out["fingerprint_unverified_legacy"] = True
                return _out
            if isinstance(prior, str):
                if _legacy_key and "|" in key:
                    return _err(
                        "conflict",
                        "legacy op record cannot bind a "
                        "pipe-named player — refused, "
                        "original preserved")
                return {"ok": True, "action": action,
                        "deduped": True,
                        "receipt_hash": prior,
                        "fingerprint_unverified_legacy": True,
                        **_op_intent(state, prior, key, action),
                        "real_money": False}
            return _err("store_corrupt",
                        "op record corrupt — named, "
                        "nothing charged")
        players = state["players"]
        if action == "join":
            if key in players:
                # already_joined is a successful write-door
                # outcome: receipt + op record, never a
                # bare ok that leaves op_id reusable for a
                # different payload.
                rec = _receipt(
                    state, key, action,
                    {"already_joined": True}, op_id, fp)
                _save(path, state)
                return {"ok": True, "action": action,
                        "already_joined": True, **rec,
                        **_public(players[key], state)}
            players[key] = _new_player(name)
            rec = _receipt(state, key, action,
                           {"starting_ngn": STARTING_NGN}, op_id, fp)
            _save(path, state)
            return {"ok": True, "action": action, **rec,
                    **_public(players[key], state)}
        if action == "leaderboard":
            _berr = _board_ignored(
                action, False, target=target,
                symbol=symbol, symbols=symbols,
                country=country, setting=setting,
                sort=sort, amount=amount, qty=qty,
                leverage=leverage, hours=hours,
                fill_slots=fill_slots, value=value,
                kind=kind)
            if _berr:
                return _berr
            _bkey, _bres, _berr = _board_clan(
                state, clan, item)
            if _berr:
                return _berr
            _bpairs, _berr = _board_players(state, _bkey)
            if _berr:
                return _berr
            rows = [_equity_row(state, p)
                    for _k, p in _bpairs]
            if any(x is None for x in rows):
                return _err(
                    "store_corrupt",
                    "player money record corrupt — named")
            rows = sorted(
                rows, key=lambda r: -r["equity_ngn"])
            rows, meta = _page(rows, query, page, limit)
            if meta.get('ok') is False:
                return {**meta, "action": action}
            return {"ok": True, "action": action, "rows": rows,
                    **meta,
                    **({"resolved_clan": _bres,
                        "intent_source": "clan_name"}
                       if _bkey else {})}
        if action == "verify":
            prev, bad = "genesis", 0
            _vledger = state.get("ledger")
            for entry in (_vledger
                          if type(_vledger) is list
                          else []):
                if type(entry) is not dict or any(
                        k not in entry for k in
                        ("player", "action", "detail",
                         "op_id", "at", "prev", "hash")):
                    bad += 1
                    continue
                body = {k: entry[k] for k in
                        ("player", "action", "detail", "op_id", "at",
                         "prev")}
                digest = hashlib.sha256(json.dumps(
                    body, sort_keys=True).encode()).hexdigest()
                if entry["prev"] != prev or digest != entry["hash"]:
                    bad += 1
                prev = entry["hash"]
            return {"ok": bad == 0
                    and type(_vledger) is list,
                    "action": action,
                    "ledger_len": len(_vledger)
                    if type(_vledger) is list else 0,
                    "broken_links": bad,
                    "note": "unkeyed SHA-256 = consistency, "
                            "not authenticity"}
        if key not in players:
            return _err("not_joined",
                        f"{name} has not joined — action=join first")
        p = players[key]
        if action == "history":
            _ledger = state.get("ledger")
            _ledger_bad = _ledger is not None and                 type(_ledger) is not list
            _ledger = _ledger if type(_ledger) is list                 else []
            _junk = sum(1 for e in _ledger
                        if type(e) is not dict
                        or type(e.get("player")) is not str)
            # Public rows BEFORE search/page: filtering
            # raw rows was a presence oracle for secret
            # substrings in detail.  Search runs over
            # the redacted allowlist only.
            pub_all = [_history_public(e) for e in _ledger
                       if type(e) is dict
                       and e.get("player") == key][::-1]
            _csum = _corrupt_summary(
                pub_all, scope="all_player_rows_pre_page")
            if _ledger_bad:
                _csum["corrupt_rows"] += 1
                _csum["corrupt_fields"] = sorted(
                    set(_csum["corrupt_fields"])
                    | {"ledger"})
            rows, meta = _page(pub_all, query, page, limit)
            _extra = {"corrupt_ledger_rows": _junk,
                      "corrupt_ledger_scope":
                          "unattributable_or_junk_player"}
            if meta.get('ok') is False:
                return {**meta, "action": action,
                        **_csum, **_extra}
            return {"ok": True, "action": action,
                    "rows": rows, **_csum, **_extra,
                    **meta, "real_money": False}
        if action == "settings":
            return {"ok": True, "action": action,
                    "player": p["name"],
                    "settings": _settings_of(p),
                    "defaults": dict(SETTINGS_DEFAULTS),
                    "explicit": {
                        k: v for k, v in
                        (p.get("settings") or {}).items()
                        if k in SETTINGS_DEFAULTS
                        and isinstance(v, bool)},
                    "note": "have-all ON by default; off/on/"
                            "reset per player; commands stay",
                    "real_money": False}
        if action == "portfolio":
            _cs, _fs, _cn, _fn = _shares(state, p)
            return {"ok": True, "action": action,
                    "holdings": p["holdings"],
                    "positions": p["positions"],
                    "land": p["land"], "inventory": p["inventory"],
                    "army": p.get("army", {}),
                    "army_power": _army_power(p),
                    "depot_ngn": _ngn(p.get("depot_kobo", 0)),
                    "depot_items": p.get("depot_items", {}),
                    "cash_ngn": _ngn(p["wallet_kobo"]
                                     + p["bank_kobo"]
                                     + p["safe_kobo"]
                                     + p.get("depot_kobo", 0)),
                    "gang": _cn,
                    "gang_treasury_share_ngn": _ngn(_cs),
                    "federation": _fn,
                    "federation_vault_share_ngn": _ngn(_fs),
                    "settings": _settings_of(p),
                    "note": "mark-to-market via quote per symbol; "
                            "rung-down never zeroed",
                    "real_money": False}
        if action == "depot":
            return {"ok": True, "action": action,
                    "depot_ngn": _ngn(p.get("depot_kobo", 0)),
                    "depot_items": p.get("depot_items", {}),
                    "item_units": sum(
                        p.get("depot_items", {}).values()),
                    "caps": {"cash_cap_ngn":
                             DEPOT_CASH_CAP_NGN,
                             "item_cap": DEPOT_ITEM_CAP,
                             "withdraw_fee_pct":
                             DEPOT_WITHDRAW_FEE_PCT},
                    "raidable": True,
                    "note": "stored items unusable until "
                            "depot_take; safe is safer, depot "
                            "is capped + raidable + fee",
                    "real_money": False}
        if action in ("armoury", "vehicles", "awakening",
                      "movement", "captives"):
            awk = _awakening_of(p)
            cap_pub = _captive_public(state, key)
            if action == "captives":
                return {"ok": True, "action": action,
                        "player": p["name"], **cap_pub,
                        "silent_dm": True,
                        "group_public": False,
                        "real_money": False}
            if action == "awakening":
                return {"ok": True, "action": action,
                        "player": p["name"], **awk,
                        "note": "sequential + army-power gated; "
                                "already-awakened refused, "
                                "not charged",
                        "real_money": False}
            if action == "movement":
                dests = []
                owned = {x["country"] for x in p.get("land", [])}
                for dest in sorted(set(MOVE_HUBS) | owned):
                    if dest == p.get("location", "nigeria"):
                        continue
                    f = _fare(p, dest)
                    dests.append({**f, "country": dest,
                                  "owned_land": dest in owned})
                dests.sort(key=lambda r: (
                    not r["owned_land"], r["fare_ngn"],
                    MOVE_HUBS.index(r["country"])
                    if r["country"] in MOVE_HUBS else 99))
                dests, meta = _page(dests, query, page,
                                    limit)
                if meta.get("ok") is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        "player": p["name"],
                        "location": p.get("location", "nigeria"),
                        "move_ready_at": _iso(float(
                            p.get("move_ready_at", 0) or 0)),
                        "captive": cap_pub["captive"],
                        "destinations": dests, **meta,
                        "note": "fare binds amount on move; "
                                "vehicle speed + awakening cut "
                                "fare/time; captive cannot move",
                        "real_money": False}
            veh_rows = []
            for slug0 in VEHICLES:
                q0 = _unit_quote(state, p, "vehicle", slug0, None)
                veh_rows.append({
                    k: q0[k] for k in (
                        "kind", "unit", "name", "power_each",
                        "speed", "terrain", "unit_price_ngn",
                        "held_now", "cap", "slots_to_cap",
                        "max_qty", "limited_by")})
                veh_rows[-1]["total_ngn"] = q0["max_total_ngn"]
                veh_rows[-1]["armor"] = q0["power_each"]
            if action == "vehicles":
                veh_rows, meta = _page(veh_rows, query, page,
                                       limit)
                if meta.get("ok") is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": veh_rows,
                        **meta,
                        "vehicle_count": len(VEHICLES),
                        "vehicles": p.get("vehicles", {}),
                        "best_speed": _best_speed(p),
                        "defense": _defense_score(p),
                        "note": "10 vehicles; speed cuts "
                                "movement fare/time, armor is "
                                "presence defense capped 30; "
                                "buy quote-confirm atomic",
                        "real_money": False}
            mech_rows = []
            for slug0, spec0 in TRAIN_UNITS.items():
                if not spec0.get("mech"):
                    continue
                q0 = _unit_quote(state, p, "train", slug0, None)
                mech_rows.append({
                    k: q0[k] for k in (
                        "kind", "unit", "name", "power_each",
                        "unit_price_ngn", "held_now", "cap",
                        "slots_to_cap", "max_qty",
                        "limited_by")})
                mech_rows[-1]["total_ngn"] = q0["max_total_ngn"]
            war_held = {k2: v for k2, v in
                        p.get("inventory", {}).items()
                        if k2 in _WAR_ITEM_POWER and v}
            mech_rows, mech_meta = _page_composite(
                mech_rows, query, page, limit)
            if mech_rows is None:
                return {**mech_meta, "action": action}
            veh_rows, veh_meta = _page_composite(
                veh_rows, query, page, limit)
            if veh_rows is None:
                return {**veh_meta, "action": action}
            _tot = mech_meta["total"] + veh_meta["total"]
            _pages = max(mech_meta["pages"],
                         veh_meta["pages"])
            if _tot and page > _pages:
                return {**_err(
                    "not_found",
                    f"page {page} beyond end \u2014 "
                    f"{_tot} entries, {_pages} pages; "
                    "refused, not clamped to last page"),
                    "action": action, "total": _tot,
                    "pages": _pages, "page": page,
                    "limit": limit, "shown": 0,
                    "query": str(query or ""),
                    "not_shown": _tot, "has_more": False,
                    "page_beyond_end": True,
                    "silent_drops": 0,
                    "mech_meta": mech_meta,
                    "vehicle_meta": veh_meta}
            return {"ok": True, "action": action,
                    "player": p["name"],
                    "mech_rows": mech_rows,
                    "mech_meta": mech_meta,
                    "vehicle_meta": veh_meta,
                    "total": _tot, "pages": _pages,
                    "page": page, "limit": limit,
                    "query": str(query or ""),
                    "shown": (mech_meta["shown"]
                              + veh_meta["shown"]),
                    "not_shown": (mech_meta["not_shown"]
                                  + veh_meta["not_shown"]),
                    "has_more": (mech_meta["has_more"]
                                 or veh_meta["has_more"]),
                    "page_beyond_end": page > max(_pages, 1),
                    "meta_scope": "mech_rows+vehicle_rows",
                    "limit_scope": "per_list",
                    "silent_drops": 0,
                    "mech_power": _mech_power(p),
                    "army": p.get("army", {}),
                    "army_power": _army_power(p),
                    "vehicle_rows": veh_rows,
                    "vehicles": p.get("vehicles", {}),
                    "vehicle_count": len(VEHICLES),
                    "best_speed": _best_speed(p),
                    "defense": _defense_score(p),
                    "awakening": awk,
                    "location": p.get("location", "nigeria"),
                    "captive": cap_pub["captive"],
                    "holding": cap_pub["holding"],
                    "war_items_held": war_held,
                    "note": "one discovery door: mech yard, "
                            "10-vehicle fleet, awakening, "
                            "movement, captives — buttons "
                            "carry qty+total, confirm binds",
                    "real_money": False}
        if action in ("state", "balance", "tickets", "positions"):
            out = {"ok": True, "action": action, **_public(p, state)}
            if action == "positions":
                out["positions"] = p["positions"]
            return out
        if action == "shop":
            want = _fold(kind).replace(" ", "-")
            cats = sorted({v["kind"] for v in SHOP.values()})
            if want and want not in cats:
                return _err("not_found",
                            f"unknown shop category {kind!r} "
                            "— categories: " + ", ".join(cats))
            rows, meta = _page(
                [{"slug": s, "name": v["name"], "kind": v["kind"],
                  "repeatable": s not in _NON_REPEATABLE,
                  "max_qty": MAX_BULK_QTY,
                  "price_ngn": _shop_price(state, s)}
                 for s, v in sorted(SHOP.items())
                 if not want or v["kind"] == want],
                query, page, limit)
            if meta.get("ok") is False:
                return {**meta, "action": action}
            return {"ok": True, "action": action,
                    "inflation_index": state["inflation_index"],
                    "items": rows, **meta,
                    "category": want or "all",
                    "categories": [{"category": c, "items": sum(
                        1 for v in SHOP.values()
                        if v["kind"] == c)} for c in cats],
                    "real_money": False}
        if action == "land":
            rows, meta = _page(
                [{"country": c, "plots": n,
                  "owned": sum(1 for v in
                               state["land_owners"].values()
                               if v["country"] == c),
                  "price_ngn": int(round(
                      price * state["inflation_index"])),
                  "rent_ngn_day": rent}
                 for c, (n, price, rent)
                 in sorted(COUNTRIES.items())],
                query, page, limit)
            if meta.get("ok") is False:
                return {**meta, "action": action}
            return {"ok": True, "action": action,
                    "countries": rows, **meta,
                    "real_money": False}


        if action in ("rewards", "daily", "decorations", "hunt",
                      "business", "upgrades", "tools",
                      "petroleum", "suggestions", "rebalance"):
            now_r = _now()
            if action == "rewards":
                _board = _rewards_board(state, p, key)
                _rrows, meta = _page(_board.pop("rows"),
                                     query, page, limit)
                if meta.get("ok") is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": _rrows,
                        **meta, **_board,
                        "claimable_total_scope": "full_board",
                        "real_money": False}
            if action == "daily":
                return {"ok": True, "action": action,
                        "player": p["name"],
                        **_daily_state(p, now_r),
                        "faucet_room_ngn": _faucet_room(p, now_r),
                        "real_money": False}
            if action == "decorations":
                _dec_f, _dsrc, _derr = _default_slug(
                    item, symbol, query,
                    {d[0] for d in DECORATIONS} | {"all"},
                    "", action, "decoration")
                if _derr:
                    return _derr
                _bad = _ignored_params(
                    action, symbols=symbols,
                    leverage=leverage, page=page,
                    limit=limit, hours=hours,
                    setting=setting,
                    fill_slots=fill_slots, value=value,
                    sort=sort, extra=_kw, target=target,
                    clan=clan, country=country,
                    kind=kind)
                if _bad:
                    return _bad
                if amount or qty:
                    return _err(
                        "bad_input",
                        f"{action} does not take "
                        "amount=/qty=")
                try:
                    elig = _decoration_eligible(state, p)
                except (TypeError, ValueError, KeyError,
                        AttributeError, OverflowError):
                    return _err("store_corrupt",
                                "decoration basis state "
                                "corrupt — nothing read")
                held = p.get("decorations", {})
                if not isinstance(held, dict):
                    return _err("store_corrupt",
                                "decorations store "
                                "corrupt — nothing read "
                                "as claimed")
                rows = [{"item": slug, "name": name,
                         "basis": basis, "eligible": elig[slug],
                         "claimed": slug in held,
                         "retroactive": True, "bound": True,
                         "sell_ngn": 0, "cash_ngn": 0,
                         "counts_in_net_worth": False}
                        for slug, name, basis in DECORATIONS
                        if _dec_f in ("", "all")
                        or slug == _dec_f]
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": rows,
                        **({"item": _dec_f,
                            "intent_source": _dsrc}
                           if _dec_f else {}),
                        "unclaimed_eligible": sum(
                            1 for r in rows if r["eligible"]
                            and not r["claimed"]),
                        "note": "retroactive scan of existing "
                                "achievements; bound, zero cash, "
                                "excluded from net worth",
                        "real_money": False}
            if action == "hunt":
                _zone_f, _zsrc, _zerr = _default_slug(
                    item, symbol, query, set(HUNT_ZONES),
                    "", action, "hunt zone")
                if _zerr:
                    return _zerr
                _bad = _ignored_params(
                    action, symbols=symbols,
                    leverage=leverage, page=page,
                    limit=limit, hours=hours,
                    setting=setting,
                    fill_slots=fill_slots, value=value,
                    sort=sort, extra=_kw, target=target,
                    clan=clan, country=country,
                    kind=kind)
                if _bad:
                    return _bad
                if amount or qty:
                    return _err(
                        "bad_input",
                        f"{action} does not take "
                        "amount=/qty=")
                if not _finite_num(
                        p.get("hunt_last_at", 0.0)) \
                        or p.get("hunt_last_at", 0.0) < 0:
                    return _err("store_corrupt",
                                "hunt state corrupt")
                try:
                    _, tools_pct = _tools_bonus_pct(p)
                except (TypeError, ValueError, KeyError,
                        AttributeError, OverflowError):
                    return _err("store_corrupt",
                                "tools state corrupt")
                _hlog = p.get("hunt_log", [])
                if not isinstance(_hlog, list) or any(
                        not _finite_num(t)
                        for t in _hlog):
                    return _err("store_corrupt",
                                "hunt log corrupt")
                log = [t for t in _hlog
                       if now_r - float(t) < 86400]
                rows = []
                for slug, z in HUNT_ZONES.items():
                    if _zone_f and slug != _zone_f:
                        continue
                    ev = sum(((hi - lo) / 10000) * mult * z["cost_ngn"]
                             for (lo, _), (hi, mult) in zip(
                                 ((0, 0),) + HUNT_LOOT_TABLE[:-1],
                                 HUNT_LOOT_TABLE))
                    rows.append({"item": slug, **z,
                                 "gross_ev_ngn": int(ev),
                                 "loot_table": [
                                     {"roll_below": hi,
                                      "loot_x_cost": mult}
                                     for hi, mult in
                                     HUNT_LOOT_TABLE]})
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": rows,
                        **({"item": _zone_f,
                            "intent_source": _zsrc}
                           if _zone_f else {}),
                        "tools_bonus_pct": tools_pct,
                        "cooldown_ready_at": _iso(
                            float(p.get("hunt_last_at", 0) or 0)
                            + HUNT_COOLDOWN_S),
                        "attempts_24h": len(log),
                        "max_per_day": HUNT_MAX_PER_DAY,
                        "net_cap_ngn_day": HUNT_NET_CAP_NGN_DAY,
                        "note": "seeded by attempt ordinal, "
                                "never op_id; outcome committed "
                                "at confirm, no reroll",
                        "real_money": False}
            if action == "business":
                held_b = p.get("businesses") or {}
                rows = [{"item": slug,
                         "name": SHOP[slug]["name"],
                         "price_ngn": int(round(
                             SHOP[slug]["base_ngn"]
                             * state["inflation_index"])),
                         "held": int((held_b.get(slug) or {})
                                     .get("count", 0)),
                         "level": int((held_b.get(slug) or {})
                                      .get("level", 1)),
                         "cap": BUSINESS_MAX_PER_SLUG}
                        for slug in _business_slugs()]
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": rows,
                        "invested_ngn": _business_invested(p),
                        "income_ngn_day": _business_daily_income(p),
                        "accrued_ngn": _business_accrued(p, now_r),
                        "aggregate_cap_ngn_day":
                            BUSINESS_CAP_NGN_DAY,
                        "tax_pct": BUSINESS_TAX_PCT,
                        "accrual_cap_days":
                            BUSINESS_ACCRUAL_CAP_DAYS,
                        "note": "aggregate cap per player, "
                                "diminishing capital, idle "
                                "accrual capped at 3 days",
                        "real_money": False}
            if action == "tools":
                rows, bonus = _tools_bonus_pct(p)
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": rows,
                        "stacking_bonus_pct": bonus,
                        "category_cap_pct": TOOLS_BONUS_CAP_PCT,
                        "per_slug_cap_pct": TOOLS_PER_SLUG_CAP_PCT,
                        "note": "additive diminishing stacking; "
                                "stored tools inactive; bonus "
                                "reaches caps, never raises them",
                        "real_money": False}
            if action == "upgrades":
                rows = []
                for slug, rec in (p.get("businesses") or {}).items():
                    lvl = int(rec.get("level", 1))
                    rows.append({"kind": "business", "item": slug,
                                 "level": lvl,
                                 "max_level": UPGRADE_MAX_LEVEL,
                                 "next_cost_ngn": int(
                                     SHOP[slug]["base_ngn"] * 0.5
                                     * UPGRADE_COST_GROWTH
                                     ** (lvl - 1))
                                 if lvl < UPGRADE_MAX_LEVEL
                                 else None})
                for slug in _tool_slugs():
                    if int((p.get("inventory") or {})
                           .get(slug, 0) or 0) > 0:
                        lvl = int((p.get("tool_levels") or {})
                                  .get(slug, 1) or 1)
                        rows.append({"kind": "tool", "item": slug,
                                     "level": lvl,
                                     "max_level": UPGRADE_MAX_LEVEL,
                                     "next_cost_ngn": int(
                                         SHOP[slug]["base_ngn"]
                                         * 0.5
                                         * UPGRADE_COST_GROWTH
                                         ** (lvl - 1))
                                     if lvl < UPGRADE_MAX_LEVEL
                                     else None})
                pet_lvl = int((p.get("petroleum") or {})
                              .get("level", 1) or 1)
                rows.append({"kind": "petroleum", "item": "rig",
                             "level": pet_lvl,
                             "max_level": UPGRADE_MAX_LEVEL,
                             "next_cost_ngn": int(
                                 PETROLEUM_DRILL_NGN * 0.5
                                 * UPGRADE_COST_GROWTH
                                 ** (pet_lvl - 1))
                             if pet_lvl < UPGRADE_MAX_LEVEL
                             else None})
                return {"ok": True, "action": action,
                        "player": p["name"], "rows": rows,
                        "cost_growth": UPGRADE_COST_GROWTH,
                        "note": "additive capped bonuses; "
                                "geometric cost sink; quote "
                                "amount binds next level",
                        "real_money": False}
            if action == "petroleum":
                pet = p.get("petroleum") or {}
                health, total_rigs = _ecosystem_health(state)
                return {"ok": True, "action": action,
                        "player": p["name"],
                        "price_ngn_barrel":
                            _petroleum_price_ngn(now_r),
                        "price_basis": "seeded play simulation, "
                                       "not a live rung",
                        "drill_cost_ngn": PETROLEUM_DRILL_NGN,
                        "wet_pct": PETROLEUM_WET_PCT,
                        "rigs": pet.get("rigs", {}),
                        "wet_rigs": _petroleum_wet_rigs(p),
                        "level": int(pet.get("level", 1) or 1),
                        "accrued_ngn": _petroleum_accrued(p, now_r),
                        "reserve_ngn": sum(
                            int(r.get("reserve_ngn", 0)) for r in
                            (pet.get("rigs") or {}).values()
                            if isinstance(r, dict)),
                        "ecosystem_health": health,
                        "total_wet_rigs": total_rigs,
                        "cap_ngn_day": PETROLEUM_CAP_NGN_DAY,
                        "env_fee_pct": PETROLEUM_ENV_FEE_PCT,
                        "owned_land": sorted({x["country"] for x
                                              in p.get("land", [])}),
                        "note": "finite reserves, lifetime "
                                "gross <=115% drill cost; "
                                "dry holes sunk, ordinal-bound",
                        "real_money": False}
            if action == "suggestions":
                rows = [{"item": sid, "text": rec["text"],
                         "votes": len(rec.get("votes", [])),
                         "status": rec.get("status", "pending"),
                         "mine": rec.get("author") == key,
                         "bounty_ngn": SUGGEST_BOUNTY_NGN,
                         "votes_to_adopt":
                             SUGGEST_VOTES_TO_ADOPT}
                        for sid, rec in
                        (state.get("suggestions") or {}).items()]
                rows.sort(key=lambda r: (-r["votes"], r["item"]))
                rows, meta = _page(rows, query, page, limit)
                if meta.get('ok') is False:
                    return {**meta, "action": action}
                return {"ok": True, "action": action,
                        "rows": rows, **meta,
                        "note": "author private; text is data, "
                                "never executed; bounty on "
                                "adoption, counted in faucet cap",
                        "real_money": False}
            if action == "rebalance":
                idx = float(state.get("inflation_index", 1.0))
                cash = (p["wallet_kobo"] + p["bank_kobo"]
                        + p["safe_kobo"]
                        + p.get("depot_kobo", 0)) or 1
                alloc = {k: round(100 * p.get(k, 0) / cash, 1)
                         for k in ("wallet_kobo", "bank_kobo",
                                   "safe_kobo", "depot_kobo")}
                last_rb = float(state.get("rebalance_last_at", 0)
                                or 0)
                return {"ok": True, "action": action,
                        "player": p["name"],
                        "inflation_index": idx, "target": 1.0,
                        "drift_pct": round((idx - 1) * 100, 2),
                        "shop_sales": state.get("shop_sales", 0),
                        "players": len(state.get("players", {})),
                        "allocation_pct": alloc,
                        "confirm_amount": int(round(idx * 1000)),
                        "ready_at": _iso(last_rb
                                         + REBALANCE_COOLDOWN_S),
                        "ready": now_r >= last_rb
                        + REBALANCE_COOLDOWN_S,
                        "note": "bounded 25% move toward 1.0, "
                                "future prices only; no "
                                "confiscation, holdings "
                                "grandfathered",
                        "real_money": False}
        # ---- writes below; validate amount once
        kobo = _kobo(amount)
        if isinstance(kobo, dict):
            return kobo

        def spend(source: str, need: int) -> dict[str, Any] | None:
            if need <= 0:
                return _err("bad_input", "amount must be positive")
            if need > MAX_ORDER_NGN * 100:
                return _err("refused",
                            f"order cap {MAX_ORDER_NGN:,} NGN — "
                            "refused, not clamped")
            if p[source] < need:
                return _err("insufficient",
                            f"insufficient {source.split('_')[0]}: "
                            f"have {_ngn(p[source]):,.2f} NGN, "
                            f"need {_ngn(need):,.2f}")
            p[source] -= need
            return None

        def finish(detail: dict[str, Any],
                   extra: dict[str, Any] | None = None):
            # Commit revalidation: ages were checked at
            # quote serve; the hold since then must not
            # have crossed either bound. Refusal here
            # saves nothing (mutations/receipt/op_id are
            # in-memory only), so a fetch-age retry with
            # a fresh prefetch is exactly-once safe.
            _cerr, _cages = _commit_quote_verdict()
            if _cerr is not None:
                return _cerr
            if _cages:
                detail = {**detail,
                          "quote_age_s": _cages[0][0],
                          "as_of_age_s": _cages[0][1]}
                if len(_cages) > 1:
                    detail = {
                        **detail,
                        "fx_quote_age_s": _cages[1][0],
                        "fx_as_of_age_s": _cages[1][1]}
                if extra is not None and (
                        "quote_age_s" in extra
                        or "as_of_age_s" in extra):
                    extra = {**extra,
                             "quote_age_s": _cages[0][0],
                             "as_of_age_s": _cages[0][1]}
            if extra is None:
                extra = {}
            if extra is not None:
                for _k in ("intent_source", "duel_id",
                           "war_id", "tourney_id",
                           "rally_id", "resolved_clan",
                           "resolved_alliance"):
                    if _k in detail and _k not in extra:
                        extra = {**extra,
                                 _k: detail[_k]}
            pts = _SEASON_POINTS.get(action, 0)
            if pts:
                p["season_points"] = p.get("season_points", 0) + pts
                detail = {**detail, "season_points_awarded": pts,
                          "season_id": state["season_id"]}
            rec = _receipt(state, key, action, detail, op_id, fp)
            _gtok = _COMMIT_GUARD.set(True)
            try:
                _save(path, state)
            except _StaleQuoteCommit as _exc:
                # Crossed during dumps/write/fsync:
                # _save aborted before os.replace and
                # cleaned its temp; nothing committed.
                return _exc.err
            finally:
                _COMMIT_GUARD.reset(_gtok)
            return {"ok": True, "action": action, **rec,
                    **(extra or {}), **_public(p, state)}

        if key in (state.get("captives", {}) or {}) and \
                action in ("transfer", "deposit", "withdraw",
                           "safe_deposit", "safe_withdraw",
                           "depot_deposit", "depot_withdraw",
                           "depot_store", "depot_take", "buy",
                           "sell", "long", "short", "close",
                           "land_sell", "business_buy",
                           "business_collect", "upgrade",
                           "petroleum_drill",
                           "petroleum_collect", "hunt_go"):
            return _err("refused",
                        "captive cannot move money/trade — "
                        "ransom, escape, or expiry first; "
                        "refused, not charged")
        if action == "settings_set":
            raw_key = _setting_key(setting or query or item)
            want = str(value if value is not None else "").strip().lower()
            if raw_key in ("reset", "defaults", "all") or \
                    want == "reset":
                p["settings"] = {}
                return finish({"settings_reset": True},
                              {"settings": _settings_of(p),
                               "reset": True})
            if raw_key not in SETTINGS_DEFAULTS:
                return _err("bad_input",
                            "unknown setting; settings lists "
                            "all: " + ", ".join(
                                sorted(SETTINGS_DEFAULTS)))
            if value is True or want in ("on", "true", "yes",
                                         "enable", "enabled"):
                val = True
            elif value is False or want in (
                    "off", "false", "no", "disable", "disabled"):
                val = False
            else:
                return _err("bad_input",
                            "settings_set needs value on/off")
            stored = p.setdefault("settings", {})
            if not isinstance(stored, dict):
                stored = p["settings"] = {}
            stored[raw_key] = val
            return finish({"setting": raw_key, "value": val},
                          {"setting": raw_key, "value": val,
                           "settings": _settings_of(p)})
        if action in ("deposit", "withdraw", "safe_deposit",
                      "safe_withdraw"):
            src, dst = {
                "deposit": ("wallet_kobo", "bank_kobo"),
                "withdraw": ("bank_kobo", "wallet_kobo"),
                "safe_deposit": ("wallet_kobo", "safe_kobo"),
                "safe_withdraw": ("safe_kobo", "wallet_kobo"),
            }[action]
            bad = spend(src, kobo)
            if bad:
                return bad
            p[dst] += kobo
            return finish({"amount_ngn": _ngn(kobo),
                           "from": src, "to": dst})
        if action == "transfer":
            tname = _player(target)
            if isinstance(tname, dict):
                return tname
            tkey = _canon(tname)
            if tkey == key:
                return _err("bad_input", "cannot transfer to yourself")
            if tkey not in players:
                return _err("not_joined", f"{tname} has not joined")
            bad = spend("wallet_kobo", kobo)
            if bad:
                return bad
            players[tkey]["wallet_kobo"] += kobo
            return finish({"amount_ngn": _ngn(kobo), "to": tkey})
        if action in ("buy", "sell", "long", "short"):
            if action in ("buy", "sell"):
                try:
                    _units0 = float(qty)
                except (TypeError, ValueError):
                    return _err("bad_input",
                                "qty must be a number")
                if not math.isfinite(_units0)                         or not 0 < _units0 <= MAX_QTY:
                    return _err(
                        "refused",
                        f"qty cap {MAX_QTY} — refused")
            else:
                try:
                    _lev0 = float(leverage)
                except (TypeError, ValueError):
                    return _err(
                        "bad_input",
                        "leverage must be a number")
                if not math.isfinite(_lev0)                         or _lev0 < 1                         or _lev0 > MAX_LEVERAGE:
                    return _err(
                        "refused",
                        f"leverage cap {MAX_LEVERAGE}x — "
                        "refused, not clamped")
            if item not in ("", None):
                # Item was silently ignored: sell item=ETH
                # symbol=BTC sold BTC. A named item must
                # be the same market or refuse by name.
                _ires = _resolve_market(item) \
                    if isinstance(item, str) else None
                _sres = _resolve_market(symbol)
                if not isinstance(_ires, str) \
                        or _ires != _sres:
                    return _err(
                        "bad_input",
                        f"{action} item does not name "
                        "the same market as symbol — "
                        "nothing traded")
            q = _quote_inner(symbol, fetcher=fetcher)
            if not q.get("ok"):
                return q
            sym = q["symbol"]
            if action in ("buy", "sell"):
                bare = _market_display(sym)
                if (sym in _LEGACY_MARKET_KEYS.values()
                        and bare in p["holdings"]):
                    legacy_held = p["holdings"].pop(bare)
                    held_now = p["holdings"].get(
                        sym, {"units": 0.0})
                    held_now["units"] = round(
                        held_now["units"]
                        + legacy_held.get("units", 0.0), 8)
                    p["holdings"][sym] = held_now
                try:
                    units = float(qty)
                except (TypeError, ValueError):
                    return _err("bad_input", "qty must be a number")
                if not math.isfinite(units) or not 0 < units <= MAX_QTY:
                    return _err("refused",
                                f"qty cap {MAX_QTY} — refused")
                # NGN cost via USDNGN rung for non-NGN quotes.
                fx = 1.0
                if q["unit"] != "NGN":
                    fq = _quote_inner("USDNGN", fetcher=fetcher)
                    if not fq.get("ok"):
                        return fq
                    fx = fq["price"]
                cost = int(round(units * q["price"] * fx * 100))
                if action == "buy":
                    bad = spend("wallet_kobo", cost)
                    if bad:
                        return bad
                    held = p["holdings"].get(sym, {"units": 0.0})
                    held["units"] = round(held["units"] + units, 8)
                    p["holdings"][sym] = held
                else:
                    held = p["holdings"].get(sym, {"units": 0.0})
                    if held["units"] < units:
                        return _err("insufficient",
                                    f"hold {held['units']} {sym}")
                    held["units"] = round(held["units"] - units, 8)
                    p["holdings"][sym] = held
                    p["wallet_kobo"] += cost
                return finish({"symbol": sym, "units": units,
                               "price": q["price"], "unit": q["unit"],
                               "provider": q["provider"],
                               "as_of": q["as_of"],
                               "as_of_age_s": q.get(
                                   "as_of_age_s"),
                               "quote_age_s": q.get(
                                   "quote_age_s"),
                               "prefetched_outside_flock": bool(
                                   q.get(
                                       "prefetched_outside_flock")),
                               "ngn": _ngn(cost)},
                              {"as_of_age_s": q.get(
                                  "as_of_age_s"),
                               "quote_age_s": q.get(
                                  "quote_age_s"),
                               "prefetched_outside_flock":
                               bool(q.get(
                                   "prefetched_outside_flock")),
                               "symbol": sym,
                               "ngn": _ngn(cost)})
            # leverage long/short, margin = amount NGN
            try:
                lev = float(leverage)
            except (TypeError, ValueError):
                return _err("bad_input", "leverage must be a number")
            if not math.isfinite(lev) or lev < 1 or lev > MAX_LEVERAGE:
                return _err("refused",
                            f"leverage cap {MAX_LEVERAGE}x — "
                            "refused, not clamped")
            bad = spend("wallet_kobo", kobo)
            if bad:
                return bad
            direction = 1 if action == "long" else -1
            liq = q["price"] * (1 - direction / lev * 0.9)
            pos = {"id": hashlib.sha256(
                       f"{key}{_now()}{len(p['positions'])}"
                       .encode()).hexdigest()[:12],
                   "symbol": sym, "kind": q["kind"],
                   "direction": action,
                   "leverage": lev, "margin_ngn": _ngn(kobo),
                   "entry": q["price"], "unit": q["unit"],
                   "liquidation": round(liq, 8),
                   "provider": q["provider"], "as_of": q["as_of"],
                   "opened_at": _iso(_now())}
            p["positions"].append(pos)
            return finish(
                {**pos, "as_of_age_s": q.get(
                    "as_of_age_s"),
                 "quote_age_s": q.get(
                    "quote_age_s"),
                 "prefetched_outside_flock": bool(
                     q.get("prefetched_outside_flock"))},
                {"position": pos,
                 "as_of_age_s": q.get("as_of_age_s"),
                 "quote_age_s": q.get("quote_age_s"),
                 "prefetched_outside_flock": bool(
                     q.get("prefetched_outside_flock"))})
        if action == "close":
            if not isinstance(p.get("positions"), list):
                return _err("store_corrupt",
                            "positions malformed — named, "
                            "not reset")
            if item not in ("", None) and not (
                    isinstance(item, str) and item
                    and item.strip() == item):
                return _err("bad_input",
                            "close item must be a position "
                            "id string — nothing closed")
            _intent = None if item else _CLOSE_INTENT.get()
            if not isinstance(_intent, tuple):
                _intent = None
            if not p["positions"]:
                if _intent:
                    return _err(
                        "not_found",
                        f"position {_intent[2]} you asked "
                        "to close is already closed — "
                        "no other position was closed")
                return _err("bad_input", "no open positions")
            if any(not isinstance(x, dict)
                   or not isinstance(x.get("id"), str)
                   or not x["id"]
                   or not isinstance(x.get("symbol"), str)
                   for x in p["positions"]):
                return _err("store_corrupt",
                            "positions malformed — named, "
                            "nothing closed, not reset")
            _ids = [x["id"] for x in p["positions"]]
            if len(set(_ids)) != len(_ids):
                return _err("store_corrupt",
                            "duplicate position ids — "
                            "named, nothing closed")
            if _intent and (_intent[0] != str(path)
                            or _intent[1] != key):
                return _err("refused",
                            "identity/store changed while "
                            "this close was queued — "
                            "nothing closed; retry")
            _want = item or (_intent[2] if _intent else "")
            pos = p["positions"][0]
            if _want:
                match = [x for x in p["positions"]
                         if x["id"] == _want]
                if not match:
                    if _intent:
                        return _err(
                            "not_found",
                            f"position {_intent[2]} you "
                            "asked to close is already "
                            "closed — no other position "
                            "was closed; name one to "
                            "close another")
                    return _err("not_found",
                                f"no position {item}")
                pos = match[0]
            if _intent and pos["symbol"] != _intent[3]:
                return _err("refused",
                            "position changed while this "
                            "close was queued — nothing "
                            "closed; retry")
            if symbol and str(symbol).strip().upper()                     != str(pos["symbol"]).strip().upper():
                return _err("bad_input",
                            f"close named {symbol} but the "
                            f"position is {pos['symbol']} — "
                            "nothing closed")
            q = _quote_inner(pos["symbol"], fetcher=fetcher,
                      _legacy=True)
            if not q.get("ok"):
                return q
            direction = 1 if pos["direction"] == "long" else -1
            move = (q["price"] - pos["entry"]) / pos["entry"]
            pnl = pos["margin_ngn"] * pos["leverage"] * move * direction
            payout = max(0.0, pos["margin_ngn"] + pnl)
            liquidated = payout == 0.0
            p["positions"].remove(pos)
            p["wallet_kobo"] += int(round(payout * 100))
            _isrc = ("named" if item else
                     "bound_first" if _intent else "first")
            return finish({"position": pos["id"],
                           "intent_source": _isrc,
                           "as_of_age_s": q.get("as_of_age_s"),
                           "quote_age_s": q.get("quote_age_s"),
                           "provider": q["provider"],
                           "as_of": q["as_of"],
                           "exit": q["price"], "pnl_ngn": round(pnl, 2),
                           "payout_ngn": round(payout, 2),
                           "liquidated": liquidated},
                          {"position": pos["id"],
                           "intent_source": _isrc,
                           "pnl_ngn": round(pnl, 2),
                           "as_of_age_s": q.get(
                               "as_of_age_s"),
                           "quote_age_s": q.get(
                               "quote_age_s"),
                           "prefetched_outside_flock":
                           bool(q.get(
                               "prefetched_outside_flock")),
                           "liquidated": liquidated})

        if action == "daily_claim":
            d = _daily_state(p)
            if not d["claimable"]:
                return _err("refused",
                            f"daily already claimed for "
                            f"{d['period_id']} (Africa/Lagos) — "
                            "refused, uncharged")
            p["daily_last_period"] = d["period"]
            p["daily_streak"] = d["next_streak"]
            paid, queued = _faucet_pay(p, d["amount_ngn"], "daily")
            p["wallet_kobo"] += paid * 100
            return finish(
                {"period_id": d["period_id"],
                 "timezone": "Africa/Lagos",
                 "streak": d["next_streak"],
                 "amount_ngn": d["amount_ngn"],
                 "paid_ngn": paid, "queued_ngn": queued},
                {"period_id": d["period_id"],
                 "timezone": "Africa/Lagos",
                 "streak": d["next_streak"],
                 "amount_ngn": d["amount_ngn"],
                 "paid_ngn": paid, "queued_ngn": queued})
        if action == "reward_claim":
            pending = int(p.get("pending_faucet_ngn", 0) or 0)
            if pending <= 0:
                return _err("refused", "no queued reward — "
                            "rewards lists what is claimable")
            room = _faucet_room(p)
            if room <= 0:
                return _err("refused",
                            "combined faucet cap reached for "
                            "24h — queued reward stays queued, "
                            "nothing lost")
            paid = min(pending, room)
            p["pending_faucet_ngn"] = pending - paid
            p.setdefault("faucet_log", []).append(
                {"at": _now(), "ngn": paid, "source": "pending"})
            p["wallet_kobo"] += paid * 100
            return finish({"paid_ngn": paid,
                           "remaining_queued_ngn": pending - paid},
                          {"paid_ngn": paid,
                           "remaining_queued_ngn": pending - paid})
        if action == "decoration_claim":
            _bad = _ignored_params(
                action, symbols=symbols,
                leverage=leverage, page=page,
                limit=limit, hours=hours,
                setting=setting, fill_slots=fill_slots,
                value=value, sort=sort, extra=_kw,
                target=target, clan=clan,
                country=country, kind=kind) or                 _amount_exact(action, amount)
            if _bad:
                return _bad
            want, _isrc, _bad = _default_slug(
                item, symbol, query,
                {d[0] for d in DECORATIONS} | {"all"},
                "all", action, "decoration")
            if _bad:
                return _bad
            _bad = _bind_amount_qty(kobo, qty, 0)
            if _bad:
                return _bad
            try:
                elig = _decoration_eligible(state, p)
            except (TypeError, ValueError, KeyError,
                    AttributeError, OverflowError):
                return _err("store_corrupt",
                            "decoration basis state "
                            "corrupt — nothing claimed")
            held = p.setdefault("decorations", {})
            if not isinstance(held, dict):
                return _err("store_corrupt",
                            "decorations store corrupt "
                            "— nothing claimed")
            if want == "all":
                targets = [s for s, ok in elig.items()
                           if ok and s not in held]
            elif want in elig:
                if want in held:
                    return _err("refused",
                                f"{want} already claimed — "
                                "retroactive decoration pays "
                                "once, refused uncharged")
                if not elig[want]:
                    return _err("refused",
                                f"{want} not earned yet — "
                                "decorations lists the basis")
                targets = [want]
            else:  # unreachable: _default_slug validated
                return _err("bad_input",
                            f"unknown decoration {want!r} — "
                            "action=decorations")
            if not targets:
                return _err("refused",
                            "no unclaimed eligible decoration "
                            "— refused, uncharged")
            for slug in targets:
                held[slug] = {"claimed_at": _iso(_now()),
                              "retroactive": True, "bound": True}
            return finish({"claimed": targets, "cash_ngn": 0,
                           "bound": True, "item": want,
                           "intent_source": _isrc},
                          {"claimed": targets, "cash_ngn": 0,
                           "item": want,
                           "intent_source": _isrc,
                           "decorations": sorted(held)})
        if action == "hunt_go":
            _bad = _ignored_params(
                action, symbols=symbols,
                leverage=leverage, page=page,
                limit=limit, hours=hours,
                setting=setting, fill_slots=fill_slots,
                value=value, sort=sort, extra=_kw,
                target=target, clan=clan,
                country=country, kind=kind) or                 _amount_exact(action, amount)
            if _bad:
                return _bad
            zone_slug, _isrc, _bad = _default_slug(
                item, symbol, query, set(HUNT_ZONES),
                "savanna", action, "hunt zone")
            if _bad:
                return _bad
            zone = HUNT_ZONES[zone_slug]
            _bad = _bind_amount_qty(
                kobo, qty, zone["cost_ngn"] * 100)
            if _bad:
                return _bad
            _hlog = p.get("hunt_log", [])
            _hcount = p.get("hunt_count", 0)
            _hlast = p.get("hunt_last_at", 0.0)
            if not isinstance(_hlog, list) or any(
                    not _finite_num(t)
                    for t in _hlog) or isinstance(
                    _hcount, bool) or not isinstance(
                    _hcount, int) or _hcount < 0 \
                    or not _finite_num(_hlast)                     or _hlast < 0:
                return _err("store_corrupt",
                            "hunt state corrupt — "
                            "nothing charged")
            _inv = p.get("inventory", {})
            if not isinstance(_inv, dict) or any(
                    not _finite_num(v)
                    for v in _inv.values()):
                return _err("store_corrupt",
                            "inventory corrupt — "
                            "nothing charged")
            now_h = _now()
            if now_h - float(p.get("hunt_last_at", 0) or 0) \
                    < HUNT_COOLDOWN_S:
                return _err("refused",
                            "hunt cooldown 2h — refused, "
                            "uncharged; ready at " + _iso(
                                float(p.get("hunt_last_at", 0) or 0)
                                + HUNT_COOLDOWN_S))
            log = [t for t in (p.get("hunt_log") or [])
                   if now_h - float(t) < 86400]
            if len(log) >= HUNT_MAX_PER_DAY:
                return _err("refused",
                            f"hunt cap {HUNT_MAX_PER_DAY}/24h — "
                            "refused, uncharged")
            if _faucet_used(p, now_h, "hunt") \
                    >= HUNT_NET_CAP_NGN_DAY:
                return _err("refused",
                            "hunt net cap reached for 24h — "
                            "refused, uncharged")
            bad = spend("wallet_kobo", zone["cost_ngn"] * 100)
            if bad:
                return bad
            ordinal = int(p.get("hunt_count", 0) or 0) + 1
            roll = _roll(key, "hunt", ordinal, zone_slug)
            mult = next(m for hi, m in HUNT_LOOT_TABLE
                        if roll < hi)
            _, tools_pct = _tools_bonus_pct(p)
            loot = int(zone["cost_ngn"] * mult
                       * (1 + tools_pct / 100))
            loot = min(loot, zone["loot_cap_ngn"])
            net = loot - zone["cost_ngn"]
            paid_net, queued = (0, 0)
            if net > 0:
                room_h = HUNT_NET_CAP_NGN_DAY - _faucet_used(
                    p, now_h, "hunt")
                paid_net, queued = _faucet_pay(
                    p, min(net, room_h), "hunt", now_h)
                queued += net - min(net, room_h)
                if net > min(net, room_h):
                    p["pending_faucet_ngn"] = int(
                        p.get("pending_faucet_ngn", 0) or 0) \
                        + (net - min(net, room_h))
            wallet_loot = loot - queued
            p["wallet_kobo"] += wallet_loot * 100
            hp_loss = 10 if zone_slug == "deep" and roll < 1000 \
                else 0
            if hp_loss:
                p["hp"] = max(1, int(p.get("hp", 100)) - hp_loss)
            p["hunt_count"] = ordinal
            p["hunt_last_at"] = now_h
            p["hunt_log"] = log + [now_h]
            detail_h = {"zone": zone_slug,
                        "intent_source": _isrc,
                        "ordinal": ordinal,
                        "roll": roll, "cost_ngn": zone["cost_ngn"],
                        "loot_ngn": loot,
                        "wallet_loot_ngn": wallet_loot,
                        "net_ngn": net, "queued_ngn": queued,
                        "tools_bonus_pct": tools_pct,
                        "hp_loss": hp_loss,
                        "seed_basis": "player|hunt|ordinal|zone"}
            return finish(detail_h, dict(detail_h))
        if action == "business_buy":
            if symbol and item and str(symbol).strip() \
                    .lower() != str(item).strip().lower():
                return _err(
                    "bad_input",
                    "business_buy item and symbol "
                    "name different businesses — "
                    "nothing charged")
            slug_b = str(item or symbol or "").strip().lower()
            if slug_b not in _business_slugs():
                return _err("bad_input",
                            f"unknown business {slug_b!r} — "
                            + ", ".join(_business_slugs()))
            qty_b = 1 if qty in (0, None, "") else _unit_qty(qty)
            if isinstance(qty_b, dict):
                return qty_b
            held_b = p.setdefault("businesses", {})
            rec_b = held_b.get(slug_b) or {"count": 0, "level": 1}
            if rec_b["count"] + qty_b > BUSINESS_MAX_PER_SLUG:
                return _err("refused",
                            f"{slug_b} cap "
                            f"{BUSINESS_MAX_PER_SLUG} — "
                            f"x{qty_b} refused whole, "
                            "not clamped, nothing charged")
            unit_b = int(round(SHOP[slug_b]["base_ngn"]
                               * state["inflation_index"]))
            total_b = unit_b * qty_b
            if not amount:
                return {**_err("quote_required",
                               f"business_buy {slug_b} x{qty_b} "
                               f"needs quote confirm "
                               f"amount={total_b}; nothing "
                               "charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": slug_b,
                                        "qty": qty_b,
                                        "unit_price_ngn": unit_b,
                                        "total_ngn": total_b}}
            if isinstance(amount, bool) or float(amount) != total_b:
                return {**_err("stale_quote",
                               "business price moved — nothing "
                               "charged; fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": slug_b,
                                        "qty": qty_b,
                                        "unit_price_ngn": unit_b,
                                        "total_ngn": total_b}}
            bad = spend("wallet_kobo", total_b * 100)
            if bad:
                return bad
            if not p.get("business_last_collect"):
                p["business_last_collect"] = _now()
            rec_b["count"] += qty_b
            held_b[slug_b] = rec_b
            state["shop_sales"] += qty_b
            detail_b = {"item": slug_b, "qty": qty_b,
                        "unit_price_ngn": unit_b,
                        "total_ngn": total_b,
                        "held_after": rec_b["count"],
                        "income_ngn_day":
                            _business_daily_income(p),
                        "atomic": True, "partial_fill": False}
            return finish(detail_b, dict(detail_b))
        if action == "business_collect":
            accrued = _business_accrued(p)
            if accrued < 100:
                return _err("refused",
                            "business income accrued below "
                            "NGN100 — refused, nothing lost; "
                            "accrual caps at 3 days")
            tax = accrued * BUSINESS_TAX_PCT // 100
            net_b = accrued - tax
            paid, queued = _faucet_pay(p, net_b, "business")
            p["wallet_kobo"] += paid * 100
            p["business_last_collect"] = _now()
            return finish({"accrued_ngn": accrued,
                           "tax_sink_ngn": tax,
                           "paid_ngn": paid, "queued_ngn": queued},
                          {"accrued_ngn": accrued,
                           "tax_sink_ngn": tax,
                           "paid_ngn": paid, "queued_ngn": queued})
        if action == "upgrade":
            kind_u2 = str(kind or "").strip().lower()
            slug_u2 = str(item or "").strip().lower()
            if kind_u2 == "business":
                rec_u = (p.get("businesses") or {}).get(slug_u2)
                if not rec_u or int(rec_u.get("count", 0)) <= 0:
                    return _err("refused",
                                "own that business first — "
                                "upgrade refused, uncharged")
                lvl_u = int(rec_u.get("level", 1))
                base_u = SHOP[slug_u2]["base_ngn"]
            elif kind_u2 == "tool":
                if slug_u2 not in _tool_slugs() or int(
                        (p.get("inventory") or {})
                        .get(slug_u2, 0) or 0) <= 0:
                    return _err("refused",
                                "own that tool first — upgrade "
                                "refused, uncharged")
                lvl_u = int((p.get("tool_levels") or {})
                            .get(slug_u2, 1) or 1)
                base_u = SHOP[slug_u2]["base_ngn"]
            elif kind_u2 == "petroleum":
                slug_u2 = "rig"
                lvl_u = int((p.get("petroleum") or {})
                            .get("level", 1) or 1)
                base_u = PETROLEUM_DRILL_NGN
            else:
                return _err("bad_input",
                            "upgrade kind must be "
                            "business|tool|petroleum")
            if lvl_u >= UPGRADE_MAX_LEVEL:
                return _err("refused",
                            f"{slug_u2} already level "
                            f"{UPGRADE_MAX_LEVEL} — max reached, "
                            "refused, not charged again")
            cost_u = int(base_u * 0.5
                         * UPGRADE_COST_GROWTH ** (lvl_u - 1))
            if not amount:
                return {**_err("quote_required",
                               f"upgrade {kind_u2} {slug_u2} "
                               f"to level {lvl_u + 1} needs "
                               f"quote confirm amount={cost_u}; "
                               "nothing charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"kind": kind_u2,
                                        "item": slug_u2,
                                        "qty": 1,
                                        "total_ngn": cost_u}}
            if isinstance(amount, bool) or float(amount) != cost_u:
                return {**_err("stale_quote",
                               "upgrade cost moved — nothing "
                               "charged; fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {"kind": kind_u2,
                                        "item": slug_u2,
                                        "qty": 1,
                                        "total_ngn": cost_u}}
            bad = spend("wallet_kobo", cost_u * 100)
            if bad:
                return bad
            if kind_u2 == "business":
                p["businesses"][slug_u2]["level"] = lvl_u + 1
            elif kind_u2 == "tool":
                p.setdefault("tool_levels", {})[slug_u2] = lvl_u + 1
            else:
                p.setdefault("petroleum", {})["level"] = lvl_u + 1
            detail_u = {"kind": kind_u2, "item": slug_u2,
                        "level": lvl_u + 1, "cost_ngn": cost_u}
            return finish(detail_u, dict(detail_u))
        if action == "petroleum_drill":
            dest_p = str(country or item or "").strip().lower() \
                .replace(" ", "-")
            owned_p = {x["country"] for x in p.get("land", [])}
            if dest_p not in owned_p:
                return _err("refused",
                            "drill needs owned land there — "
                            "buy land first; refused, uncharged")
            pet = p.setdefault("petroleum", {"rigs": {},
                                             "level": 1,
                                             "last_collect": 0.0,
                                             "drills": 0,
                                             "collects": 0})
            rigs = pet.setdefault("rigs", {})
            rec_p = rigs.get(dest_p) or {"wet": 0, "dry": 0,
                                         "reserve_ngn": 0}
            if rec_p["wet"] + rec_p["dry"] \
                    >= PETROLEUM_RIG_CAP_PER_COUNTRY:
                return _err("refused",
                            f"rig cap "
                            f"{PETROLEUM_RIG_CAP_PER_COUNTRY} "
                            f"in {dest_p} — max reached, "
                            "refused, uncharged")
            if not amount:
                return {**_err("quote_required",
                               f"petroleum_drill {dest_p} needs "
                               f"quote confirm "
                               f"amount={PETROLEUM_DRILL_NGN} "
                               f"({PETROLEUM_WET_PCT}% wet); "
                               "nothing charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": dest_p, "qty": 1,
                                        "total_ngn":
                                            PETROLEUM_DRILL_NGN}}
            if isinstance(amount, bool) or float(amount) \
                    != PETROLEUM_DRILL_NGN:
                return {**_err("stale_quote",
                               "drill cost moved — nothing "
                               "charged; fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": dest_p, "qty": 1,
                                        "total_ngn":
                                            PETROLEUM_DRILL_NGN}}
            bad = spend("wallet_kobo", PETROLEUM_DRILL_NGN * 100)
            if bad:
                return bad
            ordinal_p = int(pet.get("drills", 0) or 0) + 1
            roll_p = _roll(key, "petroleum_drill", ordinal_p,
                           dest_p)
            wet = roll_p < PETROLEUM_WET_PCT * 100
            if wet:
                rec_p["wet"] += 1
                rec_p["reserve_ngn"] += int(
                    PETROLEUM_DRILL_NGN * PETROLEUM_RESERVE_MULT)
                if not pet.get("last_collect"):
                    pet["last_collect"] = _now()
            else:
                rec_p["dry"] += 1
            rigs[dest_p] = rec_p
            pet["drills"] = ordinal_p
            health, _tr = _ecosystem_health(state)
            detail_p = {"country": dest_p, "ordinal": ordinal_p,
                        "roll": roll_p, "wet": wet,
                        "cost_ngn": PETROLEUM_DRILL_NGN,
                        "reserve_ngn": rec_p["reserve_ngn"],
                        "ecosystem_health": health,
                        "seed_basis":
                            "player|petroleum_drill|ordinal|country"}
            return finish(detail_p, dict(detail_p))
        if action == "petroleum_collect":
            accrued_p = _petroleum_accrued(p)
            if accrued_p < 100:
                return _err("refused",
                            "petroleum accrued below NGN100 "
                            "— refused, nothing lost")
            pet = p["petroleum"]
            ordinal_c = int(pet.get("collects", 0) or 0) + 1
            spill = _roll(key, "petroleum_collect",
                          ordinal_c) < 500
            env_fee = accrued_p * PETROLEUM_ENV_FEE_PCT // 100
            cleanup = accrued_p // 10 if spill else 0
            net_p = accrued_p - env_fee - cleanup
            room_p = PETROLEUM_CAP_NGN_DAY - _faucet_used(
                p, source="petroleum")
            paid, queued = _faucet_pay(
                p, min(net_p, max(0, room_p)), "petroleum")
            extra_q = net_p - min(net_p, max(0, room_p))
            if extra_q > 0:
                p["pending_faucet_ngn"] = int(
                    p.get("pending_faucet_ngn", 0) or 0) + extra_q
                queued += extra_q
            p["wallet_kobo"] += paid * 100
            remaining = accrued_p
            for rec_p in (pet.get("rigs") or {}).values():
                take = min(remaining,
                           int(rec_p.get("reserve_ngn", 0)))
                rec_p["reserve_ngn"] -= take
                remaining -= take
            pet["last_collect"] = _now()
            pet["collects"] = ordinal_c
            health, _tr = _ecosystem_health(state)
            detail_pc = {"accrued_ngn": accrued_p,
                         "env_fee_sink_ngn": env_fee,
                         "spill": spill,
                         "cleanup_sink_ngn": cleanup,
                         "paid_ngn": paid, "queued_ngn": queued,
                         "price_ngn_barrel":
                             _petroleum_price_ngn(),
                         "ecosystem_health": health}
            return finish(detail_pc, dict(detail_pc))
        if action == "suggest":
            text_s = " ".join(str(query or item or "").split())
            if not 10 <= len(text_s) <= 280:
                return _err("bad_input",
                            "suggestion must be 10-280 chars")
            if "http" in text_s.lower() or "@" in text_s:
                return _err("refused",
                            "links/mentions refused in "
                            "suggestions — text is data, "
                            "never executed")
            sugs = state.setdefault("suggestions", {})
            canon_s = _canon(text_s)
            if any(_canon(r.get("text", "")) == canon_s
                   for r in sugs.values()):
                return _err("refused",
                            "duplicate suggestion — vote the "
                            "existing one; refused, uncharged")
            period_s, _pid = _lagos_period()
            mine_today = sum(1 for r in sugs.values()
                             if r.get("author") == key
                             and r.get("period") == period_s)
            if mine_today >= SUGGEST_MAX_PER_DAY:
                return _err("refused",
                            f"suggestion cap "
                            f"{SUGGEST_MAX_PER_DAY}/day — "
                            "refused, uncharged")
            if any(r.get("author") == key
                   and r.get("status") == "pending"
                   for r in sugs.values()):
                return _err("refused",
                            "one pending suggestion at a time "
                            "— refused, uncharged")
            state["suggestion_counter"] = int(
                state.get("suggestion_counter", 0) or 0) + 1
            sid = f"sug-{state['suggestion_counter']}"
            sugs[sid] = {"author": key, "text": text_s,
                         "votes": [], "status": "pending",
                         "period": period_s,
                         "created_at": _iso(_now())}
            return finish({"item": sid, "status": "pending",
                           "bounty_ngn": SUGGEST_BOUNTY_NGN},
                          {"item": sid, "status": "pending",
                           "votes": 0,
                           "votes_to_adopt":
                               SUGGEST_VOTES_TO_ADOPT})
        if action == "suggestion_vote":
            sid = str(item or query or "").strip().lower()
            rec_s = (state.get("suggestions") or {}).get(sid)
            if rec_s is None:
                return _err("not_found",
                            "no such suggestion — "
                            "action=suggestions")
            if rec_s.get("author") == key:
                return _err("refused",
                            "cannot vote your own suggestion")
            if key in rec_s.get("votes", []):
                return _err("refused",
                            "already voted — once per player")
            if rec_s.get("status") != "pending":
                return _err("refused",
                            "suggestion already adopted")
            rec_s.setdefault("votes", []).append(key)
            adopted = len(rec_s["votes"]) >= SUGGEST_VOTES_TO_ADOPT
            bounty_paid = bounty_queued = 0
            if adopted:
                rec_s["status"] = "adopted"
                author = players.get(rec_s["author"])
                if author is not None:
                    bounty_paid, bounty_queued = _faucet_pay(
                        author, SUGGEST_BOUNTY_NGN, "suggestion")
                    author["wallet_kobo"] += bounty_paid * 100
            return finish({"item": sid,
                           "votes": len(rec_s["votes"]),
                           "adopted": adopted,
                           "bounty_paid_ngn": bounty_paid,
                           "bounty_queued_ngn": bounty_queued},
                          {"item": sid,
                           "votes": len(rec_s["votes"]),
                           "adopted": adopted,
                           "status": rec_s["status"]})
        if action == "rebalance_apply":
            idx = float(state.get("inflation_index", 1.0))
            confirm_amt = int(round(idx * 1000))
            last_rb = float(state.get("rebalance_last_at", 0)
                            or 0)
            if _now() < last_rb + REBALANCE_COOLDOWN_S:
                return _err("refused",
                            "rebalance cooldown 7d — refused, "
                            "unchanged; ready at " + _iso(
                                last_rb + REBALANCE_COOLDOWN_S))
            if not amount:
                return {**_err("quote_required",
                               f"rebalance_apply needs quote "
                               f"confirm amount={confirm_amt} "
                               f"(index {idx}); unchanged"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": "rebalance",
                                        "qty": 1,
                                        "total_ngn": confirm_amt}}
            if isinstance(amount, bool) or float(amount) \
                    != confirm_amt:
                return {**_err("stale_quote",
                               "index moved — unchanged; "
                               "fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {"item": "rebalance",
                                        "qty": 1,
                                        "total_ngn": confirm_amt}}
            new_idx = round(idx + (1.0 - idx) * 0.25, 6)
            state["inflation_index"] = new_idx
            state["rebalance_last_at"] = _now()
            return finish({"index_before": idx,
                           "index_after": new_idx,
                           "confiscation_ngn": 0,
                           "grandfathered": True},
                          {"index_before": idx,
                           "index_after": new_idx,
                           "confiscation_ngn": 0})
        if action in ("train", "hire", "trainall", "hireall"):
            kind_u = "train" if action.startswith("train") \
                else "hire"
            all_u = action.endswith("all")
            if kind and str(kind).strip().lower() \
                    not in (kind_u, ""):
                return _err(
                    "bad_input",
                    f"{action} kind names a different "
                    "roster — nothing charged")
            if item and symbol and _unit_slug(item) \
                    != _unit_slug(symbol):
                return _err(
                    "bad_input",
                    f"{action} item and symbol name "
                    "different units — nothing charged")
            slug_u = _unit_slug(item or symbol)
            roster_u = (TRAIN_UNITS if kind_u == "train"
                        else HIRE_UNITS)
            if slug_u not in roster_u:
                return _err(
                    "bad_input",
                    f"unknown {kind_u} unit {slug_u!r} — "
                    + ", ".join(roster_u))
            # Quantity: all-actions with no qty resolve max
            # server-side; explicit qty is strict, never the
            # legacy 0->1. Button payload carries qty+amount.
            if qty in (0, None, ""):
                if not all_u:
                    return _err(
                        "bad_input",
                        f"{action} needs qty, or use "
                        f"{kind_u}all for max")
                qty_req = None
            else:
                qty_req = _unit_qty(qty)
                if isinstance(qty_req, dict):
                    return qty_req
            q_u = _unit_quote(state, p, kind_u, slug_u, qty_req)
            fresh_max = _unit_quote(state, p, kind_u, slug_u,
                                    None)
            if q_u["slots_to_cap"] == 0:
                return {**_err(
                    "already_at_max",
                    f"{slug_u} already at cap "
                    f"{q_u['cap']} (hold {q_u['held_now']}) "
                    "— max reached, nothing charged"),
                    "executed_qty": 0, "requested_qty": qty_req,
                    "fresh_quote": fresh_max}
            if qty_req is not None and qty_req > MAX_UNIT_QTY:
                return {**_err(
                    "refused",
                    f"per-order cap {MAX_UNIT_QTY}: x{qty_req} "
                    f"refused whole, not clamped — "
                    f"{q_u['slots_to_cap']} empty slots, "
                    "not max reached; fill quote attached"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fill_qty": fresh_max["max_qty"],
                    "fresh_quote": fresh_max}
            if qty_req is not None \
                    and qty_req > q_u["slots_to_cap"]:
                return {**_err(
                    "refused",
                    f"only {q_u['slots_to_cap']} empty "
                    f"{slug_u} slots to cap {q_u['cap']} "
                    f"(hold {q_u['held_now']}) — x{qty_req} "
                    "refused whole, not max reached; "
                    "fill-cap quote attached, no retyping"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fill_qty": fresh_max["max_qty"],
                    "fresh_quote": fresh_max}
            if qty_req is not None \
                    and q_u["total_ngn"] > MAX_ORDER_NGN:
                return {**_err(
                    "refused",
                    f"order cap {MAX_ORDER_NGN:,} NGN — "
                    "refused whole, not clamped; "
                    "max quote attached"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fresh_quote": fresh_max}
            if q_u["qty"] == 0:
                return {**_err(
                    "insufficient",
                    f"cannot afford one {slug_u} at "
                    f"₦{q_u['unit_price_ngn']:,} — max 0, "
                    "nothing charged, no partial fill"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fresh_quote": fresh_max}
            if not q_u["affordable"]:
                return {**_err(
                    "insufficient",
                    f"x{qty_req} {slug_u} totals "
                    f"₦{q_u['total_ngn']:,} over wallet — "
                    "refused whole, no silent partial; "
                    f"max x{fresh_max['max_qty']} quote "
                    "attached"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fill_qty": fresh_max["max_qty"],
                    "fresh_quote": fresh_max}
            if (all_u or q_u["qty"] > 1) and not amount:
                return {**_err(
                    "quote_required",
                    f"{action} needs a total quote first — "
                    f"confirm x{q_u['qty']} "
                    f"₦{q_u['total_ngn']:,} "
                    f"(₦{q_u['unit_price_ngn']:,} each, "
                    f"max x{q_u['max_qty']} by "
                    f"{q_u['limited_by']}); nothing charged"),
                    "executed_qty": 0,
                    "requested_qty": qty_req,
                    "fresh_quote": q_u}
            if amount:
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) \
                        or not math.isfinite(float(amount)) \
                        or float(amount) != q_u["total_ngn"]:
                    return {**_err(
                        "stale_quote",
                        "quoted qty/unit/total moved — "
                        "nothing charged; fresh quote "
                        "attached"),
                        "executed_qty": 0,
                        "requested_qty": qty_req,
                        "fresh_quote": q_u}
            bad = spend("wallet_kobo", q_u["total_ngn"] * 100)
            if bad:
                return bad
            if kind_u == "train":
                army_u = p.setdefault("army", {})
                army_u[slug_u] = army_u.get(slug_u, 0) \
                    + q_u["qty"]
            else:
                p["inventory"][slug_u] = \
                    p["inventory"].get(slug_u, 0) + q_u["qty"]
            state["shop_sales"] += q_u["qty"]
            state["inflation_index"] = q_u["inflation_after"]
            detail_u = {
                "kind": kind_u, "unit": slug_u,
                "qty": q_u["qty"],
                "max_qty": q_u["max_qty"],
                "limited_by": q_u["limited_by"],
                "unit_price_ngn": q_u["unit_price_ngn"],
                "total_ngn": q_u["total_ngn"],
                "held_after": q_u["held_after"],
                "army_power": _army_power(p),
                "atomic": True, "partial_fill": False,
                "inflation_index": state["inflation_index"]}
            return finish(detail_u, dict(detail_u))
        if action in ("quick_buy", "ticket_buy", "bunker",
                      "insurance", "icu"):
            slug = {"ticket_buy": "ticket", "bunker": "bunker",
                    "insurance": "insurance", "icu": "icu"}.get(
                        action, str(item or "").strip().lower())
            if action != "quick_buy" and item and \
                    str(item).strip().lower() != slug:
                return _err(
                    "bad_input",
                    f"{action} item names a different "
                    "item — nothing charged")
            if symbol and str(symbol).strip().lower() != slug:
                # Symbol was silently ignored beside item.
                return _err(
                    "bad_input",
                    f"{action} symbol does not name the "
                    "same item — nothing charged")
            if slug not in SHOP:
                return _err("bad_input",
                            f"unknown shop item {slug!r} — one of "
                            f"{', '.join(sorted(SHOP))}")
            qty_n = _bulk_qty(qty)
            if isinstance(qty_n, dict):
                if qty_n.get("error_kind") == "qty_above_cap":
                    return _qty_cap_err(
                        state, slug, qty_n["requested_qty"],
                        key, "quick_buy")
                return qty_n
            if slug in _NON_REPEATABLE and qty_n > 1:
                return _err("refused",
                            f"{slug} is not quantity-"
                            "repeatable (state effect, one "
                            "at a time) — refused, not "
                            "clamped; nothing charged")
            if slug == "bunker" and p["bunker_level"] >= 1:
                return _err("refused",
                            "bunker already owned — "
                            "not charged again")
            if slug == "bunker2" and p["bunker_level"] >= 2:
                return _err("refused",
                            "bunker level 2 already owned "
                            "— not charged again")
            if slug == "icu" and not p["icu"] and p["hp"] >= 100:
                return _err("refused",
                            "already at full HP — ICU "
                            "not charged")
            if slug == "insurance":
                premium = int(p["bank_kobo"] *
                              INSURANCE_PREMIUM_PCT / 100)
                premium = max(premium, 10_000 * 100)
                bad = spend("wallet_kobo", premium)
                if bad:
                    return bad
                p["insurance_until"] = max(_now(),
                    p["insurance_until"]) + 7 * 86400
                return finish({"item": slug,
                               "premium_ngn": _ngn(premium),
                               "cap_ngn": INSURANCE_CAP_NGN,
                               "covers": "bank, 7 days"})
            if slug == "bunker2" and p["bunker_level"] < 1:
                return _err("refused",
                            "bunker level 1 required first")
            # SUP-7Q84 quantity bulk buy: validate EVERYTHING
            # before spending — atomic, no silent partial fill.
            quote_q = _shop_quote(state, slug, qty_n, key)
            if fill_slots:
                # Fill tap: slots must be exactly as issued —
                # shrunk or grown slots refuse stale whole with
                # a fresh offer, never a silent partial/bump.
                if isinstance(fill_slots, bool) or not                         isinstance(fill_slots, (int, float))                         or int(fill_slots) !=                         quote_q["empty_slots"] or qty_n !=                         quote_q["fill_qty"]:
                    return {**_qty_cap_err(
                        state, slug, qty_n, key, "quick_buy"),
                        "error_kind": "stale_slots"}
            if quote_q["total_ngn"] > MAX_ORDER_NGN:
                return {**_err(
                    "order_cap",
                    f"order cap {MAX_ORDER_NGN:,} NGN — "
                    f"x{qty_n} total "
                    f"{quote_q['total_ngn']:,} refused whole, "
                    "nothing charged"),
                    "action": "quick_buy", "item": slug,
                    "requested_qty": qty_n, "executed_qty": 0,
                    "fresh_quote": quote_q}
            if quote_q["held_after"] > \
                    quote_q["caps"]["max_inventory_per_item"]:
                return _qty_cap_err(state, slug, qty_n, key,
                                    "quick_buy")
            if qty_n > 1 and not amount:
                return {**_err(
                    "quote_required",
                    "bulk buy needs a total quote first — "
                    "confirm with amount=total_ngn from "
                    "shop_quote; nothing charged"),
                    "executed_qty": 0,
                    "requested_qty": qty_n,
                    "fresh_quote": quote_q}
            if amount:
                # Confirm binds the quoted total: a moved
                # price refuses stale instead of charging
                # a different total than the card showed.
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) or not math.isfinite(
                        float(amount)) \
                        or float(amount) != quote_q["total_ngn"]:
                    return {**_err(
                        "stale_quote",
                        "quoted total moved — nothing "
                        "charged; fresh quote attached"),
                        "executed_qty": 0,
                        "requested_qty": qty_n,
                        "fresh_quote": quote_q}
            price = quote_q["total_ngn"] * 100
            bad = spend("wallet_kobo", price)
            if bad:
                return bad
            state["shop_sales"] += qty_n
            state["inflation_index"] = quote_q["inflation_after"]
            if slug == "ticket":
                p["tickets"] += qty_n
            elif slug == "bunker":
                p["bunker_level"] = max(p["bunker_level"], 1)
            elif slug == "bunker2":
                p["bunker_level"] = 2
            elif slug == "shield":
                p["shield_until"] = max(p["shield_until"], _now()) \
                    + qty_n * 86400
            elif slug == "icu":
                p["icu"], p["hp"] = False, 100
            else:
                p["inventory"][slug] = \
                    p["inventory"].get(slug, 0) + qty_n
            return finish(
                {"item": slug, "qty": qty_n,
                 "unit_price_ngn": quote_q["unit_price_ngn"],
                 "total_ngn": quote_q["total_ngn"],
                 "price_ngn": _ngn(price),
                 "held_after": quote_q["held_after"],
                 "atomic": True, "partial_fill": False,
                 "inflation_index": state["inflation_index"]},
                {"qty": qty_n,
                 "unit_price_ngn": quote_q["unit_price_ngn"],
                 "total_ngn": quote_q["total_ngn"],
                 "held_after": quote_q["held_after"]})
        if action in ("land_buy", "land_sell", "rent"):
            if item not in ("", None) and not isinstance(
                    item, str):
                return _err("bad_input",
                            "land item must be text — "
                            "nothing sold")
            if country not in ("", None) and not isinstance(
                    country, str):
                return _err("bad_input",
                            "land country must be text — "
                            "nothing sold")
            _ctry_in = str(country or "").strip().lower() \
                .replace(" ", "-")
            _item_in = str(item or "").strip().lower() \
                .replace(" ", "-")
            # Legacy item=<country> keeps meaning country;
            # item=<plot id> names the exact plot. Before
            # this, land_sell always sold the first plot
            # in the country — unnamed, unnameable.
            _plot_want = ""
            _legacy_ctry = False
            if _ctry_in and _item_in in COUNTRIES \
                    and _item_in != _ctry_in:
                return _err(
                    "bad_input",
                    "land country and item name "
                    "different countries — nothing "
                    "moved")
            if action == "land_sell" and _item_in \
                    and _item_in not in COUNTRIES:
                _plot_want = _item_in
                ctry = _ctry_in
            else:
                ctry = _ctry_in or _item_in
                _legacy_ctry = bool(
                    action == "land_sell" and _item_in
                    and not _ctry_in)
            if action == "land_sell":
                if symbol and str(symbol).strip().lower() \
                        .replace(" ", "-") not in (
                        _plot_want, ctry):
                    return _err(
                        "bad_input",
                        "land_sell symbol names a "
                        "different plot/country — "
                        "nothing sold")
                if qty not in (0, None, "", 1, 1.0):
                    return _err(
                        "bad_input",
                        "land_sell sells exactly one "
                        "named/first plot — qty refused, "
                        "nothing sold")
            if action == "rent":
                if ctry and ctry not in COUNTRIES:
                    return _err(
                        "bad_input",
                        f"unknown country {ctry!r} — "
                        "rent not widened to all plots")
                total = 0; now = _now()
                for plot in [x for x in p["land"]
                             if not ctry or (
                                 isinstance(x, dict)
                                 and x.get("country")
                                 == ctry)]:
                    last = float(plot.get("last_rent_at")
                                 or plot.get("bought_at") or now)
                    days = min(30, int((now-last)//86400))
                    if days > 0:
                        due = COUNTRIES[plot["country"]][2]*days
                        if p.get("location", "nigeria") == \
                                plot["country"] and now - float(
                                    p.get("location_since", 0)
                                    or 0) >= 86400:
                            due = due * 110 // 100
                        total += due
                        plot["last_rent_at"] = last + days*86400
                p["wallet_kobo"] += total * 100
                return finish({"rent_ngn": total,
                               "plots": len(p["land"])},
                              {"rent_ngn": total})
            if ctry and ctry not in COUNTRIES:
                return _err("bad_input",
                            f"unknown country {ctry!r} — one of "
                            f"{', '.join(sorted(COUNTRIES))}")
            if not ctry and not _plot_want:
                return _err("bad_input",
                            "unknown country '' — one of "
                            f"{', '.join(sorted(COUNTRIES))}")
            plots, base, rent = COUNTRIES[ctry] \
                if ctry else (0, 0, 0)
            price = int(round(base * state["inflation_index"])) * 100
            if action == "land_buy":
                owned = sum(1 for v in state["land_owners"].values()
                            if v["country"] == ctry)
                if owned >= plots:
                    return _err("refused",
                                f"{ctry} sold out ({plots} plots)")
                bad = spend("wallet_kobo", price)
                if bad:
                    return bad
                ctr = state.setdefault("land_counter", {})
                if not isinstance(ctr, dict) or isinstance(
                        ctr.get(ctry, 0), bool) or not \
                        isinstance(ctr.get(ctry, 0), int) \
                        or ctr.get(ctry, 0) < 0:
                    return _err(
                        "store_corrupt",
                        "land counter malformed — "
                        "named, nothing bought")
                ctr[ctry] = ctr.get(ctry, 0) + 1
                if f"{ctry}-{ctr[ctry]}" in (
                        state.get("land_owners") or {}):
                    return _err(
                        "store_corrupt",
                        "land counter would reissue a "
                        "plot id — named, nothing "
                        "bought")
                plot_id = f"{ctry}-{ctr[ctry]}"
                state["land_owners"][plot_id] = {
                    "country": ctry, "owner": key}
                p["land"].append({"plot": plot_id, "country": ctry,
                                  "paid_ngn": _ngn(price),
                                  "rent_ngn_day": rent,
                                  "bought_at": _now(),
                                  "last_rent_at": _now()})
                return finish({"plot": plot_id, "country": ctry,
                               "price_ngn": _ngn(price)})
            if not isinstance(p.get("land"), list) or any(
                    not isinstance(x, dict)
                    or not isinstance(x.get("plot"), str)
                    or not x["plot"]
                    or x.get("country") not in COUNTRIES
                    for x in p["land"]):
                return _err("store_corrupt",
                            "land malformed — named, "
                            "nothing sold, not reset")
            _plot_ids = [x["plot"] for x in p["land"]]
            if len(set(_plot_ids)) != len(_plot_ids):
                return _err("store_corrupt",
                            "duplicate plot ids — named, "
                            "nothing sold")
            if _plot_want:
                _match = [x for x in p["land"]
                          if x["plot"] == _plot_want]
                if not _match:
                    return _err(
                        "not_found",
                        f"no plot {_plot_want} — no other "
                        "plot was sold")
                plot = _match[0]
                if ctry and plot["country"] != ctry:
                    return _err(
                        "bad_input",
                        f"plot {_plot_want} is in "
                        f"{plot['country']}, not {ctry} "
                        "— nothing sold")
                ctry = plot["country"]
                plots, base, rent = COUNTRIES[ctry]
                price = int(round(
                    base * state["inflation_index"])) * 100
                _isrc = "named"
            else:
                mine = [x for x in p["land"]
                        if x["country"] == ctry]
                if not mine:
                    return _err("insufficient",
                                f"no land in {ctry}")
                plot = mine[0]
                _isrc = ("legacy_country_first"
                         if _legacy_ctry else "first")
            if amount and (isinstance(amount, bool)
                    or not isinstance(amount, (int, float))
                    or float(amount) != _ngn(price)):
                return _err(
                    "stale_quote",
                    "land price moved — nothing sold; "
                    f"fresh price {_ngn(price)} NGN")
            _owner = (state.get("land_owners") or {}).get(
                plot["plot"])
            if isinstance(_owner, dict) and _owner.get(
                    "owner") not in (None, key):
                return _err("store_corrupt",
                            "plot owner record disagrees "
                            "— named, nothing sold")
            p["land"].remove(plot)
            state["land_owners"].pop(plot["plot"], None)
            p["wallet_kobo"] += price
            return finish({"plot": plot["plot"],
                           "country": ctry,
                           "intent_source": _isrc,
                           "sold_ngn": _ngn(price)},
                          {"plot": plot["plot"],
                           "country": ctry,
                           "intent_source": _isrc,
                           "sold_ngn": _ngn(price)})
        if action == "season_claim":
            sid = state["season_id"]
            if p.get("season_claimed", -1) >= sid:
                return _err("refused", "season reward already "
                            "claimed this season")
            pts = p.get("season_points", 0)
            if pts < 100:
                return _err("refused", f"season claim needs "
                            f"100 points, have {pts}")
            p["season_claimed"] = sid
            reward = {"points": pts, "season_id": sid}
            if pts >= 500:
                p["wallet_kobo"] += 1_000_000 * 100
                p["tickets"] += 1
                reward.update({"ngn": 1_000_000, "tickets": 1})
            elif pts >= 250:
                p["wallet_kobo"] += 250_000 * 100
                reward.update({"ngn": 250_000, "tickets": 0})
            else:
                p["tickets"] += 1
                reward.update({"ngn": 0, "tickets": 1})
            return finish(reward, {"reward": reward})
        if action.startswith("clan_"):
            _bad = _ignored_params(
                action, symbols=symbols, leverage=leverage,
                page=page, limit=limit, hours=hours,
                setting=setting, fill_slots=fill_slots,
                value=value, sort=sort, extra=_kw,
                query=query, symbol=symbol, kind=kind,
                country=country,
                **({} if action in ("clan_kick",
                                    "clan_promote",
                                    "clan_transfer")
                   else {"target": target}))
            if _bad:
                return _bad
            _expected = {
                "clan_create": CLAN_CREATE_NGN * 100,
                "clan_deposit": kobo,
                "clan_withdraw": kobo}.get(action, 0)
            _bad = _bind_amount_qty(kobo, qty, _expected)
            if _bad:
                return _bad
            clans = state.setdefault("clans", {})
            if not isinstance(clans, dict):
                return _err("store_corrupt",
                            "clans store corrupt — named")
            cname = " ".join(str(clan or item or "").split())
            ckey = _canon(cname)
            mine = p.get("clan", "")
            if action == "clan_create":
                if str(clan or "").strip() and str(
                        item or "").strip() and _fold(
                        clan) != _fold(item):
                    return _err("bad_input",
                                "clan and item name "
                                "different clans — "
                                "nothing created")
                if mine:
                    return _err("refused", "already in a clan — "
                                "clan_leave first")
                if not 2 <= len(cname) <= 40:
                    return _err("bad_input", "clan name 2-40 chars")
                if ckey in clans:
                    return _err("refused", "clan name taken")
                bad = spend("wallet_kobo", CLAN_CREATE_NGN * 100)
                if bad:
                    return bad
                clans[ckey] = {"name": cname, "leader": key,
                    "members": [key], "officers": [],
                    "treasury_kobo": 0,
                    "created_at": _iso(_now())}
                p["clan"] = ckey
                return finish({"clan": cname,
                               "cost_ngn": CLAN_CREATE_NGN},
                              {"clan_state": _clan_public(
                                  state, clans[ckey])})
            if action == "clan_join":
                if not _settings_of(p)["gang_invites"] or \
                        not _settings_of(p)["gang"]:
                    return _err("refused",
                                "gang invites are off in your "
                                "settings — turn on gang to "
                                "join; nothing changed")
                if mine:
                    return _err("refused", "already in a clan — "
                                "clan_leave first")
                ckey, _werr = _write_named(
                    state, clan, item, _resolve_clan_key,
                    "clan")
                if _werr:
                    return _werr
                c = clans[ckey]
                _bad = _clan_record_corrupt(c)
                if _bad:
                    return _bad
                if len(c["members"]) >= CLAN_MAX_MEMBERS:
                    return _err("refused", f"clan full "
                                f"({CLAN_MAX_MEMBERS})")
                c["members"].append(key)
                p["clan"] = ckey
                return finish(
                    {"clan": c["name"],
                     "resolved_clan": _clan_display(
                         state, ckey),
                     "intent_source": "clan_name"},
                    {"clan_state": _clan_public(state, c)})
            if not mine or mine not in clans:
                return _err("not_found", "not in a clan — "
                            "clan_create or clan_join first")
            _werr = _own_clan_guard(state, clan, item, mine)
            if _werr:
                return _werr
            _bad = _clan_record_corrupt(clans[mine])
            if _bad:
                return _bad
            c = clans[mine]
            is_leader = c["leader"] == key
            is_officer = key in c.get("officers", [])
            if action == "clan_leave":
                if is_leader:
                    return _err("refused", "leader must "
                                "clan_transfer or clan_disband")
                c["members"].remove(key)
                if key in c.get("officers", []):
                    c["officers"].remove(key)
                p["clan"] = ""
                return finish({"clan": c["name"]})
            if action == "clan_disband":
                al_key = c.get("alliance", "")
                if al_key and state.get("alliances", {}).get(
                        al_key, {}).get("founder") == mine:
                    return _err("refused", "founding clan — "
                                "alliance_disband first")
                if _open_tourney_clan(state, mine):
                    return _err("refused", "clan in open "
                                "tournament — escrow locked")
                if _open_war(state, mine):
                    return _err("refused", "clan has an open "
                                "war — settle it first, escrow "
                                "is not disbandable")
                if not is_leader:
                    return _err("refused", "leader only")
                # Federation net deposits refund into the gang
                # treasury before the member split — disbanding
                # a gang never forfeits its vault money.
                _al = state.get("alliances", {}).get(
                    c.get("alliance", ""), {})
                _refund = (_al.get("deposits", {}) or {}).pop(
                    mine, 0)
                _refund = min(_refund, _al.get("vault_kobo", 0))
                if _refund:
                    _al["vault_kobo"] -= _refund
                    c["treasury_kobo"] += _refund
                share = c["treasury_kobo"] // len(c["members"])
                rest = c["treasury_kobo"] - share * len(c["members"])
                for m in c["members"]:
                    if m in players:
                        players[m]["wallet_kobo"] += share
                        players[m]["clan"] = ""
                p["wallet_kobo"] += rest
                name_ = c["name"]
                if al_key and al_key in state.get(
                        "alliances", {}):
                    al = state["alliances"][al_key]
                    if mine in al["clans"]:
                        al["clans"].remove(mine)
                    al.get("deposits", {}).pop(mine, None)
                    _ex_ally_mark(state, al["clans"] + [mine])
                del clans[mine]
                return finish({"clan": name_,
                               "treasury_split_ngn": _ngn(share),
                               "members": len(c["members"])})
            if action in ("clan_kick", "clan_promote",
                          "clan_transfer"):
                tname = _player(target)
                if isinstance(tname, dict):
                    return tname
                # Global first: an exact player outside the
                # clan must refuse, never fold to an
                # in-clan twin (apo vs àpò transfer).
                tkey, _amb = _resolve_in_keys(
                    list(players) + list(c["members"]),
                    tname)
                if _amb:
                    return _err("bad_input",
                                "ambiguous member name — "
                                "name the exact member; "
                                "nothing changed")
                if tkey is None or tkey not in c["members"]:
                    return _err("not_found", "target not in clan")
                if tkey in players and not isinstance(
                        players[tkey], dict):
                    return _err("store_corrupt",
                                "player record corrupt — "
                                "named, nothing changed")
                if action == "clan_transfer":
                    if _open_war(state, mine):
                        return _err("refused", "clan has an "
                                    "open war — settle first")
                    if not is_leader:
                        return _err("refused", "leader only")
                    if tkey == key:
                        return _err("bad_input", "already leader")
                    c["leader"] = tkey
                    if tkey in c.get("officers", []):
                        c["officers"].remove(tkey)
                    return finish({"clan": c["name"],
                                   "leader": tkey})
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if tkey == c["leader"]:
                    return _err("refused", "cannot touch leader")
                if action == "clan_promote":
                    if not is_leader:
                        return _err("refused", "leader only")
                    if tkey not in c.setdefault("officers", []):
                        c["officers"].append(tkey)
                    return finish({"clan": c["name"],
                                   "officer": tkey})
                if tkey in c.get("officers", []) and not is_leader:
                    return _err("refused", "officer cannot kick "
                                "officer")
                c["members"].remove(tkey)
                if tkey in c.get("officers", []):
                    c["officers"].remove(tkey)
                if tkey in players:
                    players[tkey]["clan"] = ""
                return finish({"clan": c["name"], "kicked": tkey})
            if action == "clan_deposit":
                bad = spend("wallet_kobo", kobo)
                if bad:
                    return bad
                c["treasury_kobo"] += kobo
                return finish({"clan": c["name"],
                               "amount_ngn": _ngn(kobo),
                               "treasury_ngn":
                               _ngn(c["treasury_kobo"])})
            if action == "clan_withdraw":
                if not is_leader:
                    return _err("refused", "leader only — "
                                "treasury is not a wallet")
                if kobo <= 0 or kobo > MAX_ORDER_NGN * 100:
                    return _err("refused", "amount cap refused")
                if c["treasury_kobo"] < kobo:
                    return _err("insufficient", "treasury short")
                c["treasury_kobo"] -= kobo
                p["wallet_kobo"] += kobo
                return finish({"clan": c["name"],
                               "amount_ngn": _ngn(kobo),
                               "treasury_ngn":
                               _ngn(c["treasury_kobo"])})

        if action.startswith("alliance_"):
            _bad = _ignored_params(
                action, symbols=symbols, leverage=leverage,
                page=page, limit=limit, hours=hours,
                setting=setting, fill_slots=fill_slots,
                value=value, sort=sort, extra=_kw,
                query=query, symbol=symbol, kind=kind,
                country=country, target=target)
            if _bad:
                return _bad
            _expected = {
                "alliance_create": ALLIANCE_CREATE_NGN * 100,
                "alliance_deposit": kobo,
                "alliance_withdraw": kobo}.get(action, 0)
            _bad = _bind_amount_qty(kobo, qty, _expected)
            if _bad:
                return _bad
            clans = state.setdefault("clans", {})
            als = state.setdefault("alliances", {})
            if not isinstance(clans, dict) or                     not isinstance(als, dict):
                return _err("store_corrupt",
                            "clan/alliance store corrupt "
                            "— named")
            mine = p.get("clan", "")
            if not mine or mine not in clans:
                return _err("not_found", "not in a clan — "
                            "alliances are clan federations")
            _bad = _clan_record_corrupt(clans[mine])
            if _bad:
                return _bad
            c = clans[mine]
            is_leader = c["leader"] == key
            is_officer = key in c.get("officers", [])
            if action == "alliance_create":
                if not is_leader:
                    return _err("refused", "clan leader only")
                if c.get("alliance"):
                    return _err("refused", "clan already in an "
                                "alliance — alliance_leave first")
                if str(clan or "").strip() and str(
                        item or "").strip() and _fold(
                        clan) != _fold(item):
                    return _err("bad_input",
                                "clan and item name "
                                "different alliances — "
                                "nothing created")
                aname = " ".join(str(clan or item or "").split())
                akey = _canon(aname)
                if not 2 <= len(aname) <= 40:
                    return _err("bad_input",
                                "alliance name 2-40 chars")
                if akey in als:
                    return _err("refused", "alliance name taken")
                if c["treasury_kobo"] < ALLIANCE_CREATE_NGN * 100:
                    return _err("insufficient", "treasury cannot "
                                f"cover {ALLIANCE_CREATE_NGN:,} "
                                "founding cost")
                c["treasury_kobo"] -= ALLIANCE_CREATE_NGN * 100
                als[akey] = {"name": aname, "founder": mine,
                    "clans": [mine], "vault_kobo": 0,
                    "deposits": {}, "invites": {},
                    "created_at": _iso(_now())}
                c["alliance"] = akey
                return finish({"alliance": aname,
                               "cost_ngn": ALLIANCE_CREATE_NGN},
                    {"alliance_state":
                     _alliance_public(state, als[akey])})
            # invite accept/decline target an alliance by name
            if action in ("alliance_accept", "alliance_decline"):
                if not is_leader:
                    return _err("refused", "clan leader only")
                akey, _werr = _write_named(
                    state, clan, item,
                    _resolve_alliance_key, "alliance")
                if _werr:
                    if _werr.get("error_kind") == "not_found":
                        return _err(
                            "not_found",
                            "no pending invite from "
                            "that alliance")
                    return _werr
                al = als.get(akey)
                _bad = _alliance_record_corrupt(al)
                if _bad:
                    return _bad
                if mine not in al.get("invites", {}):
                    return _err("not_found", "no pending invite "
                                "from that alliance")
                if action == "alliance_accept":
                    if not _settings_of(p)["federation_invites"] \
                            or not _settings_of(p)["federation"]:
                        return _err("refused",
                                    "federation invites are "
                                    "off in your settings — "
                                    "turn on federation to "
                                    "accept; invite kept")
                    if c.get("alliance"):
                        return _err("refused", "clan already "
                                    "in an alliance — invite "
                                    "kept")
                    if len(al["clans"]) >= ALLIANCE_MAX_CLANS:
                        return _err("refused", "alliance full "
                                    f"({ALLIANCE_MAX_CLANS} "
                                    "clans) — invite kept")
                del al["invites"][mine]
                if action == "alliance_decline":
                    return finish(
                        {"alliance": al["name"],
                         "resolved_alliance":
                         _alliance_display(state, akey),
                         "intent_source": "alliance_name",
                         "declined": True})
                al["clans"].append(mine); c["alliance"] = akey
                return finish(
                    {"alliance": al["name"],
                     "resolved_alliance":
                     _alliance_display(state, akey),
                     "intent_source": "alliance_name"},
                    {"alliance_state":
                     _alliance_public(state, al)})
            akey = c.get("alliance", "")
            if not akey or akey not in als:
                return _err("not_found", "clan not in an "
                            "alliance — alliance_create first")
            if action in ("alliance_leave",
                          "alliance_deposit",
                          "alliance_withdraw",
                          "alliance_disband"):
                for _raw in (clan, item):
                    if not str(_raw or "").strip():
                        continue
                    _ak, _aamb = _resolve_alliance_key(
                        state, _raw)
                    _ck, _camb = _resolve_clan_key(
                        state, _raw)
                    _via = clans.get(_ck, {}).get(
                        "alliance", "") if _ck else ""
                    _hits = {x for x in (_ak, _via) if x}
                    if _aamb or _camb or \
                            _hits != {akey}:
                        return _err(
                            "bad_input",
                            "alliance is not your "
                            "alliance — nothing changed")
            _bad = _alliance_record_corrupt(als[akey])
            if _bad:
                return _bad
            al = als[akey]
            founder = al["founder"] == mine
            if action == "alliance_invite":
                if not (founder and is_leader):
                    return _err("refused", "founding clan "
                                "leader only")
                tkey, _werr = _write_named(
                    state, clan, item, _resolve_clan_key,
                    "clan")
                if _werr:
                    return _werr
                _bad = _clan_record_corrupt(clans[tkey])
                if _bad:
                    return _bad
                if clans[tkey].get("alliance"):
                    return _err("refused", "that clan already "
                                "in an alliance")
                if len(al["clans"]) >= ALLIANCE_MAX_CLANS:
                    return _err("refused", "alliance full")
                al.setdefault("invites", {})[tkey] = \
                    _now() + ALLIANCE_INVITE_WINDOW_S
                return finish(
                    {"alliance": al["name"],
                     "invited_clan": tkey,
                     "resolved_clan": _clan_display(
                         state, tkey),
                     "intent_source": "clan_name"})
            if action == "alliance_leave":
                if not is_leader:
                    return _err("refused", "clan leader only")
                if founder:
                    return _err("refused", "founding clan — "
                                "alliance_disband instead")
                # Net deposits refund to the departing gang
                # treasury — leaving/kicking is never a loot
                # path for the founder (conservation).
                refund = al.get("deposits", {}).pop(mine, 0)
                refund = min(refund, al.get("vault_kobo", 0))
                al["vault_kobo"] = al.get("vault_kobo", 0) - refund
                c["treasury_kobo"] += refund
                al["clans"].remove(mine); c["alliance"] = ""
                _ex_ally_mark(state, al["clans"] + [mine])
                return finish({"alliance": al["name"],
                               "left": True,
                               "vault_refund_ngn": _ngn(refund)},
                              {"vault_refund_ngn": _ngn(refund)})
            if action == "alliance_kick":
                if not (founder and is_leader):
                    return _err("refused", "founding clan "
                                "leader only")
                _named = [x for x in (clan, item)
                          if str(x or "").strip()]
                _resolved = []
                for _raw in _named:
                    # Global first: exact clan outside the
                    # alliance refuses, never folds to an
                    # in-alliance twin.
                    _k, _amb = _resolve_clan_key(
                        state, _raw)
                    if _amb:
                        return _err(
                            "bad_input",
                            "ambiguous clan name — name "
                            "the exact clan; nothing "
                            "changed")
                    if _k is None or _k not in al["clans"]:
                        return _err(
                            "not_found",
                            "clan not in alliance "
                            "(or is founder)")
                    _resolved.append(_k)
                if len(set(_resolved)) > 1:
                    return _err("bad_input",
                                "clan and item name "
                                "different clans — "
                                "nothing changed")
                tkey = _resolved[0] if _resolved else ""
                if tkey == mine or tkey not in al["clans"]:
                    return _err("not_found", "clan not in "
                                "alliance (or is founder)")
                refund = al.get("deposits", {}).pop(tkey, 0)
                refund = min(refund, al.get("vault_kobo", 0))
                al["vault_kobo"] = al.get("vault_kobo", 0) - refund
                if tkey in clans:
                    clans[tkey]["alliance"] = ""
                    clans[tkey]["treasury_kobo"] += refund
                al["clans"].remove(tkey)
                _ex_ally_mark(state, al["clans"] + [tkey])
                return finish(
                    {"alliance": al["name"],
                     "kicked_clan": tkey,
                     "resolved_clan": _clan_display(
                         state, tkey),
                     "intent_source": "clan_name",
                     "vault_refund_ngn": _ngn(refund)},
                    {"vault_refund_ngn": _ngn(refund)})
            if action == "alliance_deposit":
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if kobo <= 0 or kobo > MAX_ORDER_NGN * 100:
                    return _err("refused", "amount cap refused")
                if c["treasury_kobo"] < kobo:
                    return _err("insufficient", "treasury short")
                c["treasury_kobo"] -= kobo
                al["vault_kobo"] = al.get("vault_kobo", 0) + kobo
                dep = al.setdefault("deposits", {})
                dep[mine] = dep.get(mine, 0) + kobo
                return finish({"alliance": al["name"],
                               "amount_ngn": _ngn(kobo),
                               "vault_ngn":
                               _ngn(al["vault_kobo"])})
            if action == "alliance_withdraw":
                if not is_leader:
                    return _err("refused", "clan leader only")
                net = al.get("deposits", {}).get(mine, 0)
                if kobo <= 0 or kobo > net:
                    return _err("refused", "withdraw capped at "
                                "own net deposits "
                                f"({_ngn(net):,.2f} NGN) — vault "
                                "is not lootable")
                if al.get("vault_kobo", 0) < kobo:
                    return _err("insufficient", "vault short")
                al["vault_kobo"] -= kobo
                al["deposits"][mine] = net - kobo
                c["treasury_kobo"] += kobo
                return finish({"alliance": al["name"],
                               "amount_ngn": _ngn(kobo),
                               "vault_ngn":
                               _ngn(al["vault_kobo"])})
            if action == "alliance_disband":
                if not (founder and is_leader):
                    return _err("refused", "founding clan "
                                "leader only")
                members = [k for k in al["clans"] if k in clans]
                vault = al.get("vault_kobo", 0)
                deps = al.get("deposits", {}) or {}
                # Split by net deposits, never equally: equal
                # split of forfeited deposits was a founder
                # loot path. Unattributed legacy remainder is
                # split equally and named.
                paid = 0
                refunds = {}
                for k in members:
                    amt = min(int(deps.get(k, 0) or 0),
                              vault - paid)
                    refunds[k] = amt; paid += amt
                rest = vault - paid
                share = rest // len(members) if members else 0
                for k in members:
                    clans[k]["treasury_kobo"] += refunds[k] + share
                    clans[k]["alliance"] = ""
                c["treasury_kobo"] += rest - share * len(members)
                _ex_ally_mark(state, members)
                name_ = al["name"]; del als[akey]
                return finish({"alliance": name_,
                               "vault_refunds_ngn": {
                                   k: _ngn(v) for k, v
                                   in refunds.items()},
                               "unattributed_split_ngn":
                                   _ngn(share),
                               "clans": len(members)})
        if action.startswith("tourney_"):
            clans = state.setdefault("clans", {})
            ts = state.setdefault("tournaments", {})
            mine = p.get("clan", "")
            if not mine or mine not in clans:
                return _err("not_found", "not in a clan — "
                            "tournaments are clan brackets")
            c = clans[mine]
            is_leader = c["leader"] == key
            is_officer = key in c.get("officers", [])
            if action == "tourney_create":
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if _open_tourney_clan(state, mine):
                    return _err("refused", "clan already in an "
                                "open tournament — one bracket")
                if str(symbol or "").strip() or str(
                        target or "").strip() or str(
                        clan or "").strip():
                    return _err("bad_input",
                                "tourney_create symbol/"
                                "target/clan name nothing")
                if str(item or "").strip() and str(
                        query or "").strip() and " ".join(
                        str(item).split()) != " ".join(
                        str(query).split()):
                    return _err("bad_input",
                                "item/query name different "
                                "tournaments — nothing "
                                "created")
                _bad = _counter_corrupt(
                    state, ts, "tourney_counter",
                    "tourney-")
                if _bad:
                    return _bad
                if isinstance(qty, bool) or qty not in (
                        0, 4, 8, 16, 4.0, 8.0, 16.0):
                    return _err("bad_input",
                                "qty=size 4|8|16 exactly")
                size = int(qty or 4)
                if size not in TOURNEY_SIZES:
                    return _err("refused", "size 4/8/16 — "
                                "refused, not clamped")
                if kobo < TOURNEY_MIN_ENTRY_NGN * 100 or \
                        kobo > TOURNEY_MAX_ENTRY_NGN * 100:
                    return _err("refused", f"entry "
                        f"{TOURNEY_MIN_ENTRY_NGN:,}-"
                        f"{TOURNEY_MAX_ENTRY_NGN:,} NGN play")
                try:
                    hrs = float(hours)
                except (TypeError, ValueError):
                    return _err("bad_input", "hours numeric")
                if not math.isfinite(hrs) or not 1 <= hrs <= 72:
                    return _err("refused", "registration "
                                "1-72h — refused")
                if c["treasury_kobo"] < kobo:
                    return _err("insufficient", "treasury "
                                "cannot cover entry escrow")
                c["treasury_kobo"] -= kobo
                state["tourney_counter"] = \
                    state.get("tourney_counter", 0) + 1
                tid = f"tourney-{state['tourney_counter']}"
                tname = " ".join(str(item or query or
                                     "Devon Cup").split())[:40]
                ts[tid] = {"id": tid, "name": tname,
                    "host": mine, "size": size,
                    "entry_kobo": kobo, "entrants": [mine],
                    "status": "registering", "round": 0,
                    "matches": [], "seeds": [], "winner": None,
                    "reg_deadline": _now() + hrs * 3600,
                    "created_at": _iso(_now())}
                return finish({"tourney_id": tid, "size": size,
                               "entry_ngn": _ngn(kobo)},
                    {"tourney_id": tid, "tournament": _tourney_public(state, ts[tid])})
            _bad = _records_corrupt(
                ts, "tournament", ("status", "host"))
            if _bad:
                return _bad
            _tnamed, _terr = _id_candidates(
                item, query, symbol, "tourney-")
            if _terr:
                return _terr
            if action != "tourney_strike" and str(
                    item or "").strip() and not str(
                    item).strip().lower().startswith(
                    "tourney-"):
                return _err("bad_input",
                            f"{action} item names no "
                            "tournament — nothing was used")
            if action != "tourney_strike" and str(
                    symbol or "").strip() and not str(
                    symbol).strip().lower().startswith(
                    "tourney-"):
                return _err("bad_input",
                            f"{action} symbol names no "
                            "tournament — nothing was used")
            if str(query or "").strip() and not str(
                    query).strip().lower().startswith(
                    "tourney-"):
                return _err("bad_input",
                            f"{action} query names no "
                            "tournament — nothing was used")
            t, _tisrc, _terr = _named_or_open(
                ts, _tnamed,
                _open_tourney_clan(state, mine),
                "tournament")
            if action == "tourney_join":
                if not _tnamed:
                    return _err("bad_input",
                                "tourney_join must name "
                                "its tourney- id")
                if _terr:
                    return _terr
                _bad = _bind_amount_qty(
                    kobo, qty, t["entry_kobo"])
                if _bad:
                    return _bad
                if _own_clan_guard(state, clan, "", mine):
                    return _err("bad_input",
                                "clan is not your clan")
                if str(target or "").strip():
                    return _err("bad_input",
                                "tourney_join target names "
                                "nothing")
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if t["status"] != "registering":
                    return _err("refused", "registration closed")
                if mine in t["entrants"]:
                    return _err("refused", "clan already entered")
                if _open_tourney_clan(state, mine):
                    return _err("refused", "clan in another "
                                "open tournament")
                if len(t["entrants"]) >= t["size"]:
                    return _err("refused", "tournament full")
                if c["treasury_kobo"] < t["entry_kobo"]:
                    return _err("insufficient", "treasury "
                                "cannot cover entry escrow")
                c["treasury_kobo"] -= t["entry_kobo"]
                t["entrants"].append(mine)
                if len(t["entrants"]) >= t["size"]:
                    _start_tourney(state, t)
                return finish({"tourney_id": t["id"],
                               "entrants": len(t["entrants"])},
                    {"tournament": _tourney_public(state, t)})
            if _terr:
                return _terr
            if _own_clan_guard(state, clan, "", mine):
                return _err("bad_input",
                            "clan is not your clan — "
                            "nothing was used")
            if action != "tourney_strike" and str(
                    target or "").strip():
                return _err("bad_input",
                            f"{action} target names "
                            "nothing — nothing was used")
            _exp = t["entry_kobo"] if action == \
                "tourney_join" else 0
            if action == "tourney_strike":
                _s0, _e0, _i0 = _strike_slug(
                    item, symbol, t["id"])
                if _e0:
                    return _e0
                _exp = 0 if _s0 else \
                    WAR_BASIC_STRIKE_NGN * 100
            _bad = _bind_amount_qty(kobo, qty, _exp)
            if _bad:
                return _bad
            if action == "tourney_cancel":
                if t["host"] != mine or not is_leader:
                    return _err("refused", "host clan leader only")
                if t["status"] != "registering":
                    return _err("refused", "running bracket "
                                "cannot cancel — escrow locked")
                for k in t["entrants"]:
                    if k in clans:
                        clans[k]["treasury_kobo"] += t["entry_kobo"]
                t["status"] = "cancelled"
                t["settled_how"] = "host_cancel_refund_all"
                return finish({"tourney_id": t["id"],
                               "intent_source": _tisrc,
                               "cancelled": True},
                    {"tournament": _tourney_public(state, t)})
            if action == "tourney_start":
                if t["host"] != mine or not is_leader:
                    return _err("refused", "host clan leader only")
                if t["status"] != "registering":
                    return _err("refused", f"tournament is "
                                f"{t['status']}")
                n = len(t["entrants"])
                if n not in TOURNEY_SIZES:
                    return _err("refused", f"start needs "
                                f"4/8/16 entrants, have {n} — "
                                "or wait for reg deadline "
                                "auto-start/trim")
                _start_tourney(state, t)
                return finish({"tourney_id": t["id"],
                               "intent_source": _tisrc,
                               "started": True},
                    {"tournament": _tourney_public(state, t)})
            if action == "tourney_settle":
                if mine not in t["entrants"]:
                    return _err("refused",
                                "entrant clan only — "
                                "not your tournament")
                if t["status"] == "settled":
                    return finish(
                        {"tourney_id": t["id"],
                         "intent_source": _tisrc,
                         "already_settled": True,
                         "status": "settled"},
                        {"already_settled": True,
                         "tournament":
                         _tourney_public(state, t)})
                if not _advance_tourney(state, t):
                    return _err("refused", "no match expired "
                                "yet — bracket still running")
                return finish({"tourney_id": t["id"],
                               "intent_source": _tisrc,
                               "status": t["status"]},
                    {"tournament": _tourney_public(state, t)})
            if action == "tourney_strike":
                if t["status"] != "running":
                    return _err("refused", f"tournament is "
                                f"{t['status']}, not running")
                match = next((m for m in t["matches"]
                              if m["status"] == "active" and
                              mine in (m["a"], m["b"])), None)
                if match is None:
                    return _err("refused", "your clan has no "
                                "active match this round")
                enemy = match["b"] if mine == match["a"] \
                    else match["a"]
                tname = _player(target)
                if isinstance(tname, dict):
                    return tname
                tkey = _canon(tname)
                if tkey == key:
                    return _err("bad_input",
                                "cannot strike yourself")
                if enemy not in clans or tkey not in \
                        clans[enemy]["members"]:
                    return _err("refused", "target not in "
                                "opposing clan")
                tp = players.get(tkey)
                if tp is None:
                    return _err("not_joined", "target not joined")
                if tp["icu"]:
                    return _err("refused", "target in ICU — "
                                "no corpse farming")
                now = _now()
                if now - p.get("last_tourney_strike_at", 0) < \
                        WAR_STRIKE_COOLDOWN_S:
                    return _err("refused", "strike cooldown 1h")
                if now - tp.get("last_struck_at", 0) < \
                        WAR_TARGET_IMMUNITY_S:
                    return _err("refused", "target immunity 1h")
                used = match["strikes_by"].get(key, 0)
                if used >= WAR_MAX_STRIKES_PER_PLAYER:
                    return _err("refused", "strike cap per "
                                "player per match")
                slug, _serr, _isrc_item = _strike_slug(
                    item, symbol, t["id"])
                if _serr:
                    return _serr
                if slug:
                    if p["inventory"].get(slug, 0) <= 0:
                        return _err("insufficient",
                                    f"no {slug} in inventory")
                    p["inventory"][slug] -= 1
                    power, cost_ngn = _WAR_ITEM_POWER[slug], 0
                else:
                    bad = spend("wallet_kobo",
                                WAR_BASIC_STRIKE_NGN * 100)
                    if bad:
                        return bad
                    power, cost_ngn = 10, WAR_BASIC_STRIKE_NGN
                p["last_tourney_strike_at"] = now
                tp["last_struck_at"] = now
                match["strikes_by"][key] = used + 1
                if tp["shield_until"] > now or \
                        tp["bunker_level"] >= 2:
                    outcome = {"blocked": True, "points": 0,
                               "item": slug or "basic", "item_source": _isrc_item,
                               "cost_ngn": cost_ngn}
                    return finish({"tourney_id": t["id"],
                                   "intent_source": _tisrc,
                                   "target": tkey, **outcome},
                        {"outcome": outcome, "tournament":
                         _tourney_public(state, t)})
                points = power // 2 if tp["bunker_level"] == 1 \
                    else power
                match["scores"][mine] = \
                    match["scores"].get(mine, 0) + points
                tp["hp"] = max(0, tp["hp"] - points)
                if tp["hp"] <= 0:
                    tp["icu"], tp["hp"] = True, 10
                outcome = {"blocked": False, "points": points,
                           "item": slug or "basic", "item_source": _isrc_item,
                           "cost_ngn": cost_ngn,
                           "target_hp": tp["hp"]}
                return finish({"tourney_id": t["id"],
                               "intent_source": _tisrc,
                               "target": tkey, **outcome},
                    {"outcome": outcome, "tournament":
                     _tourney_public(state, t)})
        if action.startswith("ranked_"):
            duels = state.setdefault("duels", {})
            queue = state.setdefault("ranked_queue", {})
            if action in ("ranked_queue_leave",
                          "ranked_queue",
                          "ranked_challenge") and any(
                    str(x or "").strip() for x in
                    (item, query, symbol, clan)):
                return _err("bad_input",
                            f"{action} item/query/symbol/"
                            "clan name nothing — nothing "
                            "was used")
            if action == "ranked_queue_leave":
                q = queue.get(key)
                if q is not None:
                    _bad = _bind_amount_qty(
                        kobo, qty, q["stake_kobo"])
                    if _bad:
                        return _bad
                    del queue[key]
                if q is None:
                    return _err("not_found", "not in ranked queue")
                p["wallet_kobo"] += q["stake_kobo"]
                return finish({"left_queue": True,
                               "refunded_ngn":
                               _ngn(q["stake_kobo"])})
            if action == "ranked_queue":
                if _open_duel(state, key):
                    return _err("refused", "already in an "
                                "open duel")
                if key in queue:
                    return _err("refused", "already queued — "
                                "ranked_queue_leave first")
                if kobo < RANKED_MIN_STAKE_NGN * 100 or \
                        kobo > RANKED_MAX_STAKE_NGN * 100:
                    return _err("refused", f"stake "
                        f"{RANKED_MIN_STAKE_NGN:,}-"
                        f"{RANKED_MAX_STAKE_NGN:,} NGN play")
                my_r = p.get("rating", RANKED_START)
                opp_key = next(
                    (k for k, q in queue.items()
                     if k != key and q["stake_kobo"] == kobo
                     and abs(q.get("rating", RANKED_START)
                             - my_r) <= 300
                     and _now() - state.get(
                         "ranked_last_pair", {}).get(
                             "|".join(sorted((k, key))), 0)
                     >= RANKED_PAIR_COOLDOWN_S), None)
                bad = spend("wallet_kobo", kobo)
                if bad:
                    return bad
                if opp_key is None:
                    queue[key] = {"stake_kobo": kobo,
                                  "rating": my_r, "at": _now()}
                    return finish({"queued": True,
                                   "stake_ngn": _ngn(kobo),
                                   "rating": my_r,
                                   "tier": _tier(my_r),
                                   "match_rule": "same stake, "
                                   "rating within 300, pair "
                                   "cooldown respected"},
                                  {"queued": True})
                del queue[opp_key]
                _bad = _counter_corrupt(
                    state, duels, "duel_counter", "duel-")
                if _bad:
                    return _bad
                state["duel_counter"] = \
                    state.get("duel_counter", 0) + 1
                did = f"duel-{state['duel_counter']}"
                duels[did] = {"id": did, "challenger": opp_key,
                    "opponent": key, "stake_kobo": kobo,
                    "status": "active", "duration_s": 24 * 3600,
                    "ends_at": _now() + 24 * 3600,
                    "accept_deadline": _now(),
                    "scores": {opp_key: 0, key: 0},
                    "strikes_by": {}, "winner": None,
                    "ratings": {opp_key: players[opp_key].get(
                        "rating", RANKED_START), key: my_r}}
                return finish({"matched": True, "duel_id": did},
                    {"duel_id": did, "duel": _duel_public(state, duels[did])})
            if action == "ranked_challenge":
                tname = _player(target)
                if isinstance(tname, dict):
                    return tname
                tkey = _canon(tname)
                if tkey == key:
                    return _err("bad_input",
                                "cannot duel yourself")
                if tkey not in players:
                    return _err("not_joined", "target not joined")
                if _open_duel(state, key) or \
                        _open_duel(state, tkey):
                    return _err("refused", "one open duel "
                                "per player")
                if key in queue or tkey in queue:
                    return _err("refused", "queued players "
                                "leave queue first")
                pair = "|".join(sorted((key, tkey)))
                if _now() - state.get("ranked_last_pair", {}) \
                        .get(pair, 0) < RANKED_PAIR_COOLDOWN_S:
                    return _err("refused", "pair cooldown 24h "
                                "— no Elo wash-farming rematch")
                if kobo < RANKED_MIN_STAKE_NGN * 100 or \
                        kobo > RANKED_MAX_STAKE_NGN * 100:
                    return _err("refused", f"stake "
                        f"{RANKED_MIN_STAKE_NGN:,}-"
                        f"{RANKED_MAX_STAKE_NGN:,} NGN play")
                try:
                    hrs = float(hours)
                except (TypeError, ValueError):
                    return _err("bad_input", "hours numeric")
                if not math.isfinite(hrs) or not 1 <= hrs <= 72:
                    return _err("refused", "duel duration "
                                "1-72h — refused")
                bad = spend("wallet_kobo", kobo)
                if bad:
                    return bad
                _bad = _counter_corrupt(
                    state, duels, "duel_counter", "duel-")
                if _bad:
                    return _bad
                state["duel_counter"] = \
                    state.get("duel_counter", 0) + 1
                did = f"duel-{state['duel_counter']}"
                duels[did] = {"id": did, "challenger": key,
                    "opponent": tkey, "stake_kobo": kobo,
                    "status": "challenged",
                    "duration_s": hrs * 3600, "ends_at": None,
                    "accept_deadline":
                    _now() + WAR_ACCEPT_WINDOW_S,
                    "scores": {key: 0, tkey: 0},
                    "strikes_by": {}, "winner": None,
                    "ratings": {key: p.get("rating",
                                           RANKED_START),
                                tkey: players[tkey].get(
                                    "rating", RANKED_START)}}
                return finish({"duel_id": did,
                               "stake_ngn": _ngn(kobo)},
                    {"duel_id": did, "duel": _duel_public(state, duels[did])})
            _bad = _records_corrupt(
                duels, "duel",
                ("status", "challenger", "opponent"))
            if _bad:
                return _bad
            _dnamed, _derr = _id_candidates(
                item, query, symbol, "duel-")
            if _derr:
                return _derr
            if action != "ranked_strike":
                for _raw, _what in ((item, "item"),
                                    (query, "query"),
                                    (symbol, "symbol")):
                    if str(_raw or "").strip() and not str(
                            _raw).strip().lower(
                            ).startswith("duel-"):
                        return _err(
                            "bad_input",
                            f"{action} {_what} names no "
                            "duel — nothing was used")
            d, _disrc, _derr = _named_or_open(
                duels, _dnamed, _open_duel(state, key),
                "duel")
            if _derr:
                return _derr
            if key not in (d["challenger"], d["opponent"]):
                return _err("refused", "not your duel")
            if str(clan or "").strip():
                return _err("bad_input",
                            "ranked clan names nothing — "
                            "nothing was used")
            _enemy0 = d["opponent"] if key == \
                d["challenger"] else d["challenger"]
            if str(target or "").strip() and _canon(
                    str(target)) != _enemy0:
                return _err("bad_input",
                            "target is not your duel "
                            "opponent — nothing was used")
            _exp = d["stake_kobo"] if action == \
                "ranked_accept" else 0
            if action == "ranked_strike":
                _s0, _e0, _i0 = _strike_slug(
                    item, symbol, d["id"])
                if _e0:
                    return _e0
                _exp = 0 if _s0 else \
                    WAR_BASIC_STRIKE_NGN * 100
            _bad = _bind_amount_qty(kobo, qty, _exp)
            if _bad:
                return _bad
            enemy = d["opponent"] if key == d["challenger"] \
                else d["challenger"]
            if action in ("ranked_accept", "ranked_decline"):
                if key != d["opponent"]:
                    return _err("refused", "opponent only")
                if d["status"] != "challenged":
                    return _err("refused", f"duel is "
                                f"{d['status']}")
                if action == "ranked_decline":
                    players[d["challenger"]]["wallet_kobo"] += \
                        d["stake_kobo"]
                    d["status"] = "declined"
                    d["settled_how"] = "declined_refund"
                    return finish({"duel_id": d["id"],
                                   "intent_source": _disrc,
                                   "declined": True},
                        {"duel": _duel_public(state, d)})
                bad = spend("wallet_kobo", d["stake_kobo"])
                if bad:
                    return bad
                d["status"] = "active"
                d["ends_at"] = _now() + d["duration_s"]
                return finish({"duel_id": d["id"],
                               "intent_source": _disrc,
                               "matched_ngn":
                               _ngn(d["stake_kobo"])},
                    {"duel": _duel_public(state, d)})
            if action == "ranked_surrender":
                if d["status"] != "active":
                    return _err("refused", f"duel is "
                                f"{d['status']}")
                d["surrender_winner"] = enemy
                _settle_duel(state, d, "surrender")
                return finish({"duel_id": d["id"],
                               "intent_source": _disrc,
                               "winner": enemy},
                    {"duel": _duel_public(state, d)})
            if action == "ranked_settle":
                if d["status"] == "settled":
                    return finish(
                        {"duel_id": d["id"],
                         "intent_source": _disrc,
                         "already_settled": True,
                         "status": "settled",
                         "winner": d.get("winner")},
                        {"already_settled": True,
                         "duel": _duel_public(state, d)})
                if d["status"] != "active":
                    return _err("refused", f"duel is "
                                f"{d['status']}")
                if _now() <= d["ends_at"]:
                    return _err("refused", "duel still "
                                "running until "
                                f"{_iso(d['ends_at'])}")
                _settle_duel(state, d, "time_score")
                return finish({"duel_id": d["id"],
                               "intent_source": _disrc,
                               "winner": d["winner"]},
                    {"duel": _duel_public(state, d)})
            if action == "ranked_strike":
                if d["status"] != "active":
                    return _err("refused", f"duel is "
                                f"{d['status']}, not active")
                tp = players.get(enemy)
                if tp is None:
                    return _err("not_joined", "opponent gone")
                if tp["icu"]:
                    return _err("refused", "opponent in ICU")
                if p["icu"]:
                    return _err("refused", "you are in ICU — "
                                "icu heal first")
                now = _now()
                if now - p.get("last_duel_strike_at", 0) < \
                        WAR_STRIKE_COOLDOWN_S:
                    return _err("refused", "strike cooldown 1h")
                if now - tp.get("last_struck_at", 0) < \
                        WAR_TARGET_IMMUNITY_S:
                    return _err("refused", "target immunity 1h")
                used = d["strikes_by"].get(key, 0)
                if used >= WAR_MAX_STRIKES_PER_PLAYER:
                    return _err("refused", "strike cap per duel")
                slug, _serr, _isrc_item = _strike_slug(
                    item, symbol, d["id"])
                if _serr:
                    return _serr
                if slug:
                    if p["inventory"].get(slug, 0) <= 0:
                        return _err("insufficient",
                                    f"no {slug} in inventory")
                    p["inventory"][slug] -= 1
                    power, cost_ngn = _WAR_ITEM_POWER[slug], 0
                else:
                    bad = spend("wallet_kobo",
                                WAR_BASIC_STRIKE_NGN * 100)
                    if bad:
                        return bad
                    power, cost_ngn = 10, WAR_BASIC_STRIKE_NGN
                p["last_duel_strike_at"] = now
                tp["last_struck_at"] = now
                d["strikes_by"][key] = used + 1
                if tp["shield_until"] > now or \
                        tp["bunker_level"] >= 2:
                    outcome = {"blocked": True, "points": 0,
                               "item": slug or "basic", "item_source": _isrc_item,
                               "cost_ngn": cost_ngn}
                    return finish({"duel_id": d["id"],
                                   "intent_source": _disrc,
                                   **outcome},
                        {"outcome": outcome,
                         "duel": _duel_public(state, d)})
                points = power // 2 if tp["bunker_level"] == 1 \
                    else power
                d["scores"][key] = d["scores"].get(key, 0) + points
                tp["hp"] = max(0, tp["hp"] - points)
                ko = tp["hp"] <= 0
                if ko:
                    tp["icu"], tp["hp"] = True, 10
                    d["ko_winner"] = key
                    _settle_duel(state, d, "ko")
                outcome = {"blocked": False, "points": points,
                           "item": slug or "basic", "item_source": _isrc_item,
                           "cost_ngn": cost_ngn,
                           "opponent_hp": tp["hp"], "ko": ko}
                return finish({"duel_id": d["id"],
                               "intent_source": _disrc,
                               **outcome},
                    {"outcome": outcome,
                     "duel": _duel_public(state, d)})
        if action.startswith("war_"):
            clans = state.setdefault("clans", {})
            wars = state.setdefault("wars", {})
            mine = p.get("clan", "")
            if not mine or mine not in clans:
                return _err("not_found", "not in a clan — "
                            "clan wars need a clan first")
            c = clans[mine]
            is_leader = c["leader"] == key
            is_officer = key in c.get("officers", [])
            if action == "war_declare":
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if any(str(x or "").strip() for x in
                       (query, symbol, target)):
                    return _err("bad_input",
                                "war_declare query/symbol/"
                                "target name nothing — "
                                "nothing declared")
                _bad = _bind_amount_qty(kobo, qty, kobo)
                if _bad:
                    return _bad
                _bad = _counter_corrupt(
                    state, wars, "war_counter", "war-")
                if _bad:
                    return _bad
                dkey, _werr = _write_named(
                    state, clan, item, _resolve_clan_key,
                    "clan")
                if _werr:
                    if _werr.get("error_kind") == "not_found":
                        return _err(
                            "not_found",
                            "no such clan — action=clans "
                            "lists them")
                    return _werr
                if dkey == mine:
                    return _err("bad_input",
                                "cannot declare war on your clan")
                _bad = _clan_record_corrupt(clans[dkey]) or                     _clan_record_corrupt(c)
                if _bad:
                    return _bad
                if c.get("alliance") and c["alliance"] ==                         clans[dkey].get("alliance"):
                    return _err("refused", "allied clans cannot "
                                "war each other — alliance_leave "
                                "first, then 24h ex-ally cooldown")
                if c.get("ex_allies", {}).get(dkey, 0) > _now():
                    return _err("refused", "ex-ally war "
                                "cooldown 24h — no instant "
                                "betrayal strike")
                if _open_war(state, mine):
                    return _err("refused", "your clan already "
                                "has an open war — one front")
                if _open_war(state, dkey):
                    return _err("refused", "defender already "
                                "has an open war — one front")
                try:
                    hrs = float(hours)
                except (TypeError, ValueError):
                    return _err("bad_input",
                                "hours must be a number")
                if not math.isfinite(hrs) or not 1 <= hrs <= 72:
                    return _err("refused", "war duration "
                                "1-72h — refused, not clamped")
                if kobo < WAR_MIN_STAKE_NGN * 100 or \
                        kobo > WAR_MAX_STAKE_NGN * 100:
                    return _err("refused", f"stake "
                        f"{WAR_MIN_STAKE_NGN:,}-"
                        f"{WAR_MAX_STAKE_NGN:,} NGN play — "
                        "refused, not clamped")
                if c["treasury_kobo"] < kobo:
                    return _err("insufficient", "treasury "
                                "cannot cover stake escrow")
                c["treasury_kobo"] -= kobo
                state["war_counter"] = \
                    state.get("war_counter", 0) + 1
                wid = f"war-{state['war_counter']}"
                now = _now()
                wars[wid] = {
                    "id": wid, "attacker": mine,
                    "defender": dkey, "stake_kobo": kobo,
                    "status": "challenged",
                    "declared_by": key, "declared_at": now,
                    "accept_deadline": now + WAR_ACCEPT_WINDOW_S,
                    "duration_s": hrs * 3600, "ends_at": None,
                    "scores": {mine: 0, dkey: 0},
                    "strike_count": 0, "strikes_by": {},
                    "winner": None, "settled_how": None}
                return finish(
                    {"war_id": wid, "defender": dkey,
                     "resolved_clan": _clan_display(
                         state, dkey),
                     "intent_source": "clan_name",
                     "stake_ngn": _ngn(kobo), "hours": hrs},
                    {"war": _war_public(state, wars[wid])})
            # ── Devon Joint Clash: clan + federation allies
            # rally, then fire one pooled strike. Consent is
            # explicit (open/join), every participant pays,
            # counterplay (shield/bunker/immunity) applies.
            rallies = state.setdefault("joint_rallies", {})
            def _rally_public(r):
                return {"rally_id": r["id"], "war_id": r["war_id"],
                        "clan": r["clan"], "target": r["target"],
                        "leader": r["leader"],
                        "participants": list(r["participants"]),
                        "status": r["status"],
                        "expires_at": _iso(r["expires_at"])}
            if action in ("war_joint_list",
                          "war_joint_join") and (
                    str(symbol or "").strip() or str(
                        target or "").strip() or (
                        _own_clan_guard(
                            state, clan, "", mine))):
                return _err("bad_input",
                            f"{action} symbol/target/clan "
                            "name nothing — nothing "
                            "was used")
            if action == "war_joint_join":
                _bad = _bind_amount_qty(kobo, qty, 0)
                if _bad:
                    return _bad
                _jn = {str(x).strip() for x in
                       (item, query)
                       if str(x or "").strip()}
                if len(_jn) > 1:
                    return _err("bad_input",
                                "item/query name different "
                                "rallies — nothing joined")
            if action == "war_joint_list":
                rows = [_rally_public(r)
                        for r in rallies.values()
                        if r["status"] == "open"
                        and (r["clan"] == mine or (
                            c.get("alliance") and
                            clans.get(r["clan"], {}).get(
                                "alliance") == c["alliance"]))]
                return {"ok": True, "action": action,
                        "rows": rows, "total": len(rows),
                        **_public(p, state)}
            if action == "war_joint_join":
                r = rallies.get(str(item or query or "").strip())
                if r is None or r["status"] != "open":
                    return _err("not_found",
                                "no open joint rally — "
                                "war_joint_list shows them")
                if _now() > r["expires_at"]:
                    r["status"] = "expired"
                    return _err("refused",
                                "rally expired — open a fresh one")
                rally_clan = clans.get(r["clan"], {})
                allied = bool(c.get("alliance")) and \
                    rally_clan.get("alliance") == c["alliance"]
                if mine != r["clan"] and not allied:
                    return _err("refused",
                                "only the rally clan or its "
                                "federation allies can join")
                if key in r["participants"]:
                    return finish(
                        {"rally_id": r["id"],
                         "intent_source": "named",
                         "already_joined": True,
                         "participants":
                         len(r["participants"])},
                        {"already_joined": True,
                         "rally": _rally_public(r)})
                if key in (state.get("captives", {}) or {}):
                    return _err("refused",
                                "captive cannot joint clash")
                r["participants"].append(key)
                return finish(
                    {"rally_id": r["id"],
                     "intent_source": "named",
                     "participants": len(r["participants"])},
                    {"rally": _rally_public(r)})
            _bad = _records_corrupt(
                wars, "war",
                ("status", "attacker", "defender"))
            if _bad:
                return _bad
            if action == "war_joint_fire":
                # item/query name the rally; the war is
                # derived from the rally below, never the
                # open-war substitute.
                _r0 = rallies.get(str(
                    item or query or "").strip())
                if _r0 is None or _r0.get(
                        "status") != "open":
                    return _err("not_found",
                                "no open joint rally "
                                "to fire")
                war = wars.get(_r0.get("war_id") or "")
                if war is None:
                    return _err("store_corrupt",
                                "rally war record missing "
                                "— nothing charged")
                _wisrc = "named"
            else:
                _wnamed, _werr = _id_candidates(
                    item, query, symbol, "war-")
                if _werr:
                    return _werr
                if action != "war_strike":
                    for _raw, _what in ((item, "item"),
                                        (query, "query"),
                                        (symbol, "symbol")):
                        if str(_raw or "").strip() \
                                and not str(_raw).strip(
                                ).lower().startswith(
                                "war-"):
                            return _err(
                                "bad_input",
                                f"{action} {_what} names "
                                "no war — nothing "
                                "was used")
                war, _wisrc, _werr = _named_or_open(
                    wars, _wnamed,
                    _open_war(state, mine), "war")
                if _werr:
                    return _werr
            if mine not in (war["attacker"], war["defender"]):
                return _err("refused", "not your clan's war")
            enemy = (war["defender"] if mine == war["attacker"]
                     else war["attacker"])
            if _own_clan_guard(state, clan, "", mine):
                return _err("bad_input",
                            "clan is not your clan — "
                            "nothing was used")
            if action not in ("war_strike",
                              "war_joint_open",
                              "war_joint_fire") and str(
                    target or "").strip():
                return _err("bad_input",
                            f"{action} target names "
                            "nothing — nothing was used")
            _exp = war["stake_kobo"] if action == \
                "war_accept" else 0
            if action == "war_strike":
                _s0, _e0, _i0 = _strike_slug(
                    item, symbol, war["id"])
                if _e0:
                    return _e0
                _exp = 0 if _s0 else \
                    WAR_BASIC_STRIKE_NGN * 100
            if action == "war_joint_fire":
                _exp = WAR_BASIC_STRIKE_NGN * 100
                if str(target or "").strip() and _canon(
                        str(target)) != _r0.get("target"):
                    return _err("bad_input",
                                "target is not the rally "
                                "target — nothing charged")
            _bad = _bind_amount_qty(kobo, qty, _exp)
            if _bad:
                return _bad
            if action == "war_joint_open":
                if war["status"] != "active":
                    return _err("refused", f"war is "
                                f"{war['status']}, not active")
                tname = _player(target)
                if isinstance(tname, dict):
                    return tname
                tkey = _canon(tname)
                if enemy not in clans or tkey not in \
                        clans[enemy]["members"]:
                    return _err("refused", "target is not in "
                                "the enemy clan")
                if key in (state.get("captives", {}) or {}):
                    return _err("refused",
                                "captive cannot joint clash")
                state["joint_counter"] = \
                    state.get("joint_counter", 0) + 1
                rid = f"joint-{state['joint_counter']}"
                rallies[rid] = {
                    "id": rid, "war_id": war["id"],
                    "clan": mine, "target": tkey,
                    "leader": key, "participants": [key],
                    "status": "open",
                    "expires_at": _now() + 3600}
                return finish(
                    {"rally_id": rid, "war_id": war["id"],
                     "intent_source": _wisrc,
                     "target": tkey,
                     "next": "allies war_joint_join, then "
                             "leader war_joint_fire"},
                    {"rally": _rally_public(rallies[rid]),
                     "war": _war_public(state, war)})
            if action == "war_joint_fire":
                r = rallies.get(str(item or query or "").strip())
                if r is None or r["status"] != "open":
                    return _err("not_found",
                                "no open joint rally to fire")
                if r["leader"] != key:
                    return _err("refused",
                                "rally leader fires the clash")
                if war["status"] != "active" or \
                        r["war_id"] != war["id"]:
                    return _err("refused",
                                "rally war is not active")
                if _now() > r["expires_at"]:
                    r["status"] = "expired"
                    return _err("refused", "rally expired")
                parts = list(r["participants"])
                if len(parts) < 2:
                    return _err("refused",
                                "joint clash needs at least "
                                "2 participants — allies join "
                                "first, nothing charged")
                t = players.get(r["target"])
                if t is None:
                    return _err("not_joined", "target gone")
                if t["icu"]:
                    return _err("refused",
                                "target in ICU — no farming")
                now = _now()
                if now - t.get("last_struck_at", 0) < \
                        WAR_TARGET_IMMUNITY_S:
                    return _err("refused",
                                "target immunity 1h — "
                                "nothing charged")
                cost = WAR_BASIC_STRIKE_NGN * 100
                for pk in parts:
                    rec = players.get(pk)
                    if rec is None:
                        return _err("not_joined",
                                    "a participant is gone")
                    if pk in (state.get("captives", {}) or {}):
                        return _err("refused",
                                    "a participant is captive")
                    if now - rec.get("last_war_strike_at",
                                     0) < WAR_STRIKE_COOLDOWN_S:
                        return _err("refused",
                                    "a participant is on "
                                    "strike cooldown")
                    if war["strikes_by"].get(pk, 0) >= \
                            WAR_MAX_STRIKES_PER_PLAYER:
                        return _err("refused",
                                    "a participant hit the "
                                    "strike cap")
                    if rec["wallet_kobo"] < cost:
                        return _err("insufficient",
                                    "a participant cannot "
                                    "cover the clash cost — "
                                    "nothing charged")
                power = 0
                for pk in parts:
                    rec = players[pk]
                    rec["wallet_kobo"] -= cost
                    rec["last_war_strike_at"] = now
                    war["strikes_by"][pk] = \
                        war["strikes_by"].get(pk, 0) + 1
                    bonus = min(15, int(
                        _army_power(rec) // 50
                        * _awakening_of(rec)["war_mult"]))
                    power += 10 + bonus
                power = min(power, 60)
                war["strike_count"] += 1
                t["last_struck_at"] = now
                r["status"] = "fired"
                if t["shield_until"] > now or \
                        t["bunker_level"] >= 2:
                    outcome = {"blocked": True,
                        "by": "shield" if
                        t["shield_until"] > now else "bunker2",
                        "points": 0, "power": power,
                        "participants": parts,
                        "cost_each_ngn": WAR_BASIC_STRIKE_NGN}
                    return finish(
                        {"rally_id": r["id"], **outcome},
                        {"outcome": outcome,
                         "rally": _rally_public(r),
                         "war": _war_public(state, war)})
                points = power // 2 if t["bunker_level"] == 1 \
                    else power
                war["scores"][mine] = \
                    war["scores"].get(mine, 0) + points
                t["hp"] = max(0, t["hp"] - points)
                if t["hp"] <= 0:
                    t["icu"], t["hp"] = True, 10
                outcome = {"blocked": False, "points": points,
                    "power": power, "participants": parts,
                    "cost_each_ngn": WAR_BASIC_STRIKE_NGN,
                    "target": r["target"],
                    "target_hp": t["hp"],
                    "target_icu": t["icu"]}
                return finish(
                    {"rally_id": r["id"], **outcome},
                    {"outcome": outcome,
                     "rally": _rally_public(r),
                     "war": _war_public(state, war)})
            if action in ("war_accept", "war_decline"):
                if mine != war["defender"]:
                    return _err("refused", "defender only")
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if war["status"] != "challenged":
                    return _err("refused", f"war is "
                                f"{war['status']}, not challenged")
                if action == "war_decline":
                    if war["attacker"] in clans:
                        clans[war["attacker"]][
                            "treasury_kobo"] += war["stake_kobo"]
                    war["status"] = "declined"
                    war["settled_how"] = "declined_refund"
                    return finish({"war_id": war["id"],
                                   "intent_source": _wisrc,
                                   "declined": True},
                        {"war": _war_public(state, war)})
                if c["treasury_kobo"] < war["stake_kobo"]:
                    return _err("insufficient", "treasury "
                                "cannot match stake — challenge "
                                "stays open")
                c["treasury_kobo"] -= war["stake_kobo"]
                war["status"] = "active"
                war["ends_at"] = _now() + war["duration_s"]
                return finish({"war_id": war["id"],
                               "intent_source": _wisrc,
                               "matched_ngn":
                               _ngn(war["stake_kobo"])},
                    {"war": _war_public(state, war)})
            if action == "war_cancel":
                if mine != war["attacker"]:
                    return _err("refused", "attacker only")
                if not (is_leader or is_officer):
                    return _err("refused", "leader/officer only")
                if war["status"] != "challenged":
                    return _err("refused", "only a challenged "
                                "war can cancel — active war "
                                "surrenders or settles")
                c["treasury_kobo"] += war["stake_kobo"]
                war["status"] = "cancelled"
                war["settled_how"] = "cancelled_refund"
                return finish({"war_id": war["id"],
                               "intent_source": _wisrc,
                               "cancelled": True},
                    {"war": _war_public(state, war)})
            if action == "war_surrender":
                if not is_leader:
                    return _err("refused", "leader only — "
                                "surrender is not an officer call")
                if war["status"] != "active":
                    return _err("refused", f"war is "
                                f"{war['status']}, not active")
                war["surrender_winner"] = enemy
                _settle_war(state, war, "surrender")
                return finish({"war_id": war["id"],
                               "intent_source": _wisrc,
                               "surrendered": True,
                               "winner": enemy},
                    {"war": _war_public(state, war)})
            if action == "war_settle":
                if war["status"] == "settled":
                    return finish(
                        {"war_id": war["id"],
                         "intent_source": _wisrc,
                         "already_settled": True,
                         "status": "settled",
                         "winner": war.get("winner")},
                        {"already_settled": True,
                         "war": _war_public(state, war)})
                if war["status"] != "active":
                    return _err("refused", f"war is "
                                f"{war['status']}")
                if _now() <= war["ends_at"]:
                    return _err("refused", "war still running "
                                f"until {_iso(war['ends_at'])}")
                _settle_war(state, war, "time_score")
                return finish({"war_id": war["id"],
                               "intent_source": _wisrc,
                               "winner": war["winner"]},
                    {"war": _war_public(state, war)})
            if action == "war_strike":
                if key in (state.get("captives", {}) or {}):
                    return _err("refused",
                                "captive cannot war strike — "
                                "ransom/escape first")
                if war["status"] != "active":
                    return _err("refused", f"war is "
                                f"{war['status']}, not active")
                tname = _player(target)
                if isinstance(tname, dict):
                    return tname
                tkey = _canon(tname)
                if tkey == key:
                    return _err("bad_input",
                                "cannot strike yourself")
                if enemy not in clans or tkey not in \
                        clans[enemy]["members"]:
                    return _err("refused", "target is not in "
                                "the enemy clan")
                t = players.get(tkey)
                if t is None:
                    return _err("not_joined",
                                f"{tname} has not joined")
                if t["icu"]:
                    return _err("refused", "target in ICU — "
                                "no corpse farming")
                now = _now()
                if now - p.get("last_war_strike_at", 0) < \
                        WAR_STRIKE_COOLDOWN_S:
                    return _err("refused", "strike cooldown "
                                "1h — refused")
                if now - t.get("last_struck_at", 0) < \
                        WAR_TARGET_IMMUNITY_S:
                    return _err("refused", "target struck "
                                "within 1h — immunity")
                used = war["strikes_by"].get(key, 0)
                if used >= WAR_MAX_STRIKES_PER_PLAYER:
                    return _err("refused", f"strike cap "
                                f"{WAR_MAX_STRIKES_PER_PLAYER} "
                                "per player per war")
                slug, _serr, _isrc_item = _strike_slug(
                    item, symbol, war["id"])
                if _serr:
                    return _serr
                if slug:
                    if p["inventory"].get(slug, 0) <= 0:
                        return _err("insufficient",
                                    f"no {slug} in inventory "
                                    "— quick_buy it first")
                    p["inventory"][slug] -= 1
                    power = _WAR_ITEM_POWER[slug]
                    cost_ngn = 0
                else:
                    bad = spend("wallet_kobo",
                                WAR_BASIC_STRIKE_NGN * 100)
                    if bad:
                        return bad
                    # Army (incl. mech) + awakening feed the
                    # basic strike, bonus capped +15.
                    army_bonus = min(15, int(
                        _army_power(p) // 50
                        * _awakening_of(p)["war_mult"]))
                    power = 10 + army_bonus
                    cost_ngn = WAR_BASIC_STRIKE_NGN
                p["last_war_strike_at"] = now
                t["last_struck_at"] = now
                war["strikes_by"][key] = used + 1
                war["strike_count"] += 1
                if t["shield_until"] > now or \
                        t["bunker_level"] >= 2:
                    outcome = {"blocked": True,
                        "by": "shield" if
                        t["shield_until"] > now else "bunker2",
                        "points": 0, "item": slug or "basic", "item_source": _isrc_item,
                        "cost_ngn": cost_ngn}
                    return finish({"war_id": war["id"],
                                   "intent_source": _wisrc,
                                   "target": tkey, **outcome},
                        {"outcome": outcome,
                         "war": _war_public(state, war)})
                points = power // 2 if t["bunker_level"] == 1 \
                    else power
                war["scores"][mine] = \
                    war["scores"].get(mine, 0) + points
                t["hp"] = max(0, t["hp"] - points)
                if t["hp"] <= 0:
                    t["icu"], t["hp"] = True, 10
                outcome = {"blocked": False, "points": points,
                    "item": slug or "basic", "item_source": _isrc_item,
                    "cost_ngn": cost_ngn,
                    "target_hp": t["hp"],
                    "target_icu": t["icu"],
                    "bunker1_halved":
                        t["bunker_level"] == 1}
                return finish({"war_id": war["id"],
                               "intent_source": _wisrc,
                               "target": tkey, **outcome},
                    {"outcome": outcome,
                     "war": _war_public(state, war)})
        if action in ("depot_deposit", "depot_withdraw",
                      "depot_store", "depot_take"):
            p.setdefault("depot_kobo", 0)
            p.setdefault("depot_items", {})
            if action == "depot_deposit":
                if p["depot_kobo"] + kobo > \
                        DEPOT_CASH_CAP_NGN * 100:
                    return _err("refused",
                                f"depot cash cap "
                                f"{DEPOT_CASH_CAP_NGN:,} NGN "
                                "— refused whole, not "
                                "clamped; nothing moved")
                bad = spend("wallet_kobo", kobo)
                if bad:
                    return bad
                p["depot_kobo"] += kobo
                return finish({"depot_ngn":
                               _ngn(p["depot_kobo"]),
                               "moved_ngn": _ngn(kobo)},
                              {"depot_ngn":
                               _ngn(p["depot_kobo"])})
            if action == "depot_withdraw":
                if kobo <= 0 or kobo > p["depot_kobo"]:
                    return _err("insufficient",
                                "depot withdraw exceeds "
                                "depot balance — refused, "
                                "nothing moved")
                fee = int(kobo * DEPOT_WITHDRAW_FEE_PCT / 100)
                p["depot_kobo"] -= kobo
                p["wallet_kobo"] += kobo - fee
                return finish({"depot_ngn":
                               _ngn(p["depot_kobo"]),
                               "withdrawn_ngn": _ngn(kobo),
                               "fee_ngn": _ngn(fee),
                               "fee_sink": True},
                              {"depot_ngn":
                               _ngn(p["depot_kobo"]),
                               "fee_ngn": _ngn(fee)})
            slug = str(item or "").strip().lower()
            if symbol and str(symbol).strip().lower() \
                    != slug:
                return _err(
                    "bad_input",
                    f"{action} symbol names a "
                    "different item — nothing moved")
            if slug not in SHOP:
                return _err("bad_input",
                            "unknown depot item — shop slug "
                            "required")
            qty_n = _bulk_qty(qty)
            if isinstance(qty_n, dict):
                return qty_n
            if action == "depot_store":
                if p["inventory"].get(slug, 0) < qty_n:
                    return _err("insufficient",
                                f"hold "
                                f"{p['inventory'].get(slug,0)}"
                                f" {slug}, cannot store "
                                f"x{qty_n} — nothing moved")
                if sum(p["depot_items"].values()) + qty_n > \
                        DEPOT_ITEM_CAP:
                    return _err("refused",
                                f"depot item cap "
                                f"{DEPOT_ITEM_CAP} units — "
                                "refused whole, not clamped")
                p["inventory"][slug] -= qty_n
                p["depot_items"][slug] = \
                    p["depot_items"].get(slug, 0) + qty_n
            else:
                if p["depot_items"].get(slug, 0) < qty_n:
                    return _err("insufficient",
                                f"depot holds "
                                f"{p['depot_items'].get(slug,0)}"
                                f" {slug}, cannot take "
                                f"x{qty_n} — nothing moved")
                if p["inventory"].get(slug, 0) + qty_n > \
                        MAX_INVENTORY_PER_ITEM:
                    return _err("refused",
                                "inventory cap — refused "
                                "whole, not clamped")
                p["depot_items"][slug] -= qty_n
                p["inventory"][slug] = \
                    p["inventory"].get(slug, 0) + qty_n
            return finish({"item": slug, "qty": qty_n,
                           "depot_items": p["depot_items"]},
                          {"item": slug, "qty": qty_n,
                           "depot_items": p["depot_items"]})
        if action in ("vehicle_buy", "awaken", "move",
                      "kidnap", "ransom_pay", "escape",
                      "release"):
            caps = state.setdefault("captives", {})
            if action == "vehicle_buy":
                if item and symbol and _unit_slug(item) \
                        != _unit_slug(symbol):
                    return _err(
                        "bad_input",
                        "vehicle_buy item and symbol "
                        "name different vehicles — "
                        "nothing charged")
                slug_v = _unit_slug(item or symbol)
                if slug_v not in VEHICLES:
                    return _err(
                        "bad_input",
                        f"unknown vehicle {slug_v!r} — "
                        + ", ".join(VEHICLES))
                if qty in (0, None, ""):
                    qty_v = 1
                else:
                    qty_v = _unit_qty(qty)
                    if isinstance(qty_v, dict):
                        return qty_v
                q_v = _unit_quote(state, p, "vehicle", slug_v,
                                  qty_v)
                fresh_v = _unit_quote(state, p, "vehicle",
                                      slug_v, None)
                if q_v["slots_to_cap"] == 0:
                    return {**_err(
                        "already_at_max",
                        f"{slug_v} already at cap {q_v['cap']} "
                        f"(hold {q_v['held_now']}) — max "
                        "reached, nothing charged"),
                        "executed_qty": 0,
                        "fresh_quote": fresh_v}
                if qty_v > q_v["slots_to_cap"] or \
                        q_v["total_ngn"] > MAX_ORDER_NGN:
                    return {**_err(
                        "refused",
                        f"x{qty_v} {slug_v} refused whole — "
                        f"{q_v['slots_to_cap']} empty slots, "
                        "not max reached; fill quote attached, "
                        "no retyping, nothing charged"),
                        "executed_qty": 0,
                        "fill_qty": fresh_v["max_qty"],
                        "fresh_quote": fresh_v}
                if not q_v["affordable"]:
                    return {**_err(
                        "insufficient",
                        f"x{qty_v} {slug_v} totals "
                        f"₦{q_v['total_ngn']:,} over wallet — "
                        "refused whole, no silent partial; "
                        f"max x{fresh_v['max_qty']} quote "
                        "attached"),
                        "executed_qty": 0,
                        "fill_qty": fresh_v["max_qty"],
                        "fresh_quote": fresh_v}
                if not amount:
                    return {**_err(
                        "quote_required",
                        f"vehicle_buy needs a total quote "
                        f"first — confirm x{qty_v} "
                        f"₦{q_v['total_ngn']:,} "
                        f"(₦{q_v['unit_price_ngn']:,} each); "
                        "nothing charged"),
                        "executed_qty": 0, "fresh_quote": q_v}
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) \
                        or not math.isfinite(float(amount)) \
                        or float(amount) != q_v["total_ngn"]:
                    return {**_err(
                        "stale_quote",
                        "quoted qty/unit/total moved — "
                        "nothing charged; fresh quote attached"),
                        "executed_qty": 0, "fresh_quote": q_v}
                bad = spend("wallet_kobo",
                            q_v["total_ngn"] * 100)
                if bad:
                    return bad
                veh = p.setdefault("vehicles", {})
                veh[slug_v] = veh.get(slug_v, 0) + qty_v
                state["shop_sales"] += qty_v
                state["inflation_index"] = q_v["inflation_after"]
                detail_v = {"kind": "vehicle", "unit": slug_v,
                            "qty": qty_v,
                            "max_qty": q_v["max_qty"],
                            "limited_by": q_v["limited_by"],
                            "unit_price_ngn":
                                q_v["unit_price_ngn"],
                            "total_ngn": q_v["total_ngn"],
                            "held_after": q_v["held_after"],
                            "speed": q_v["speed"],
                            "terrain": q_v["terrain"],
                            "best_speed": _best_speed(p),
                            "defense": _defense_score(p),
                            "atomic": True,
                            "partial_fill": False}
                return finish(detail_v, dict(detail_v))
            if action == "awaken":
                awk = _awakening_of(p)
                nxt = awk["next"]
                if nxt is None:
                    return _err("refused",
                                "already fully awakened (nova) "
                                "— refused, not charged again")
                want_tier = str(item or "").strip().lower()
                if want_tier and want_tier != nxt["tier"]:
                    return _err(
                        "refused",
                        f"awakening is sequential — next is "
                        f"{nxt['tier']}, not {want_tier}; "
                        "refused, not charged")
                if awk["army_power"] < nxt["army_power_req"]:
                    return _err(
                        "refused",
                        f"{nxt['tier']} awakening needs army "
                        f"power {nxt['army_power_req']}, have "
                        f"{awk['army_power']} — train mech/"
                        "units first; refused, not charged")
                if not amount:
                    return {**_err(
                        "quote_required",
                        f"awaken {nxt['tier']} needs quote "
                        f"confirm amount={nxt['cost_ngn']}; "
                        "nothing charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"tier": nxt["tier"],
                                        "total_ngn":
                                            nxt["cost_ngn"]}}
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) \
                        or float(amount) != nxt["cost_ngn"]:
                    return {**_err(
                        "stale_quote",
                        "awakening cost moved — nothing "
                        "charged; fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {"tier": nxt["tier"],
                                        "total_ngn":
                                            nxt["cost_ngn"]}}
                bad = spend("wallet_kobo", nxt["cost_ngn"] * 100)
                if bad:
                    return bad
                p["awakening_level"] = awk["level"] + 1
                detail_a = {"tier": nxt["tier"],
                            "awakening_level": p["awakening_level"],
                            "cost_ngn": nxt["cost_ngn"],
                            "defense": _defense_score(p),
                            "move_discount_pct":
                                nxt["move_discount_pct"],
                            "war_mult": nxt["war_mult"]}
                return finish(detail_a, dict(detail_a))
            if action == "move":
                dest = str(country or item or "").strip().lower() \
                    .replace(" ", "-")
                if dest not in COUNTRIES:
                    return _err("bad_input",
                                f"unknown country {dest!r} — "
                                "movement lists destinations")
                if key in caps:
                    return _err("refused",
                                "captive cannot move — pay "
                                "ransom, escape, or wait for "
                                "expiry; refused, not charged")
                here = str(p.get("location", "nigeria"))
                if dest == here:
                    return _err("refused",
                                f"already in {dest} — refused, "
                                "not charged")
                now_m = _now()
                if float(p.get("move_ready_at", 0) or 0) > now_m:
                    return _err(
                        "refused",
                        "movement cooldown — travel in "
                        "progress, ready at " + _iso(float(
                            p["move_ready_at"]))
                        + "; refused, not charged")
                fare = _fare(p, dest)
                if not amount:
                    return {**_err(
                        "quote_required",
                        f"move {here} -> {dest} fare "
                        f"₦{fare['fare_ngn']:,} "
                        f"({fare['travel_minutes']} min, "
                        f"discount {fare['discount_pct']}%) "
                        "— confirm amount=fare; nothing "
                        "charged"),
                        "executed_qty": 0,
                        "fresh_quote": {**fare,
                                        "total_ngn":
                                            fare["fare_ngn"]}}
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) \
                        or float(amount) != fare["fare_ngn"]:
                    return {**_err(
                        "stale_quote",
                        "fare moved — nothing charged; "
                        "fresh quote attached"),
                        "executed_qty": 0,
                        "fresh_quote": {**fare,
                                        "total_ngn":
                                            fare["fare_ngn"]}}
                bad = spend("wallet_kobo",
                            fare["fare_ngn"] * 100)
                if bad:
                    return bad
                p["location"] = dest
                p["location_since"] = now_m
                p["move_ready_at"] = (
                    now_m + fare["travel_minutes"] * 60)
                detail_m = {**fare, "location": dest,
                            "move_ready_at":
                                _iso(p["move_ready_at"])}
                return finish(detail_m, dict(detail_m))
            if action == "release":
                holding = next(
                    (tk for tk, rec in caps.items()
                     if rec.get("captor") == key), None)
                if holding is None:
                    return _err("refused",
                                "you hold no captive — nothing "
                                "to release")
                if target and _canon(str(target)) != holding:
                    return _err("refused",
                                "that player is not your "
                                "captive — refused")
                del caps[holding]
                t_rel = players.get(holding)
                if t_rel is not None:
                    t_rel["kidnap_immune_until"] = (
                        _now() + KIDNAP_IMMUNITY_S)
                detail_r = {"released": holding,
                            "refund_ngn": 0,
                            "immunity_s": KIDNAP_IMMUNITY_S,
                            "silent_dm": True,
                            "group_public": False}
                return finish(detail_r, {"outcome": detail_r})
            if action == "escape":
                if key not in caps:
                    return _err("refused",
                                "you are not captive — nothing "
                                "to escape")
                bad = spend("wallet_kobo",
                            ESCAPE_COST_NGN * 100)
                if bad:
                    return bad
                captor_k = caps[key]["captor"]
                del caps[key]
                p["hp"] = max(10, int(p.get("hp", 100)) - 20)
                p["kidnap_immune_until"] = (
                    _now() + KIDNAP_IMMUNITY_S)
                detail_e = {"escaped_from": captor_k,
                            "cost_ngn": ESCAPE_COST_NGN,
                            "hp": p["hp"],
                            "immunity_s": KIDNAP_IMMUNITY_S,
                            "silent_dm": True,
                            "group_public": False}
                return finish(detail_e, {"outcome": detail_e})
            if action == "ransom_pay":
                tname_r = _player(target) if target else name
                if isinstance(tname_r, dict):
                    return tname_r
                tkey_r = _canon(tname_r)
                rec_r = caps.get(tkey_r)
                if rec_r is None:
                    return _err("refused",
                                "that player is not captive — "
                                "no ransom due, nothing charged")
                t_r = players[tkey_r]
                if tkey_r != key and not (
                        p.get("clan")
                        and p.get("clan") == t_r.get("clan")):
                    return _err("refused",
                                "only the captive or a gang "
                                "mate can pay ransom — refused, "
                                "not charged")
                ransom = int(rec_r["ransom_ngn"])
                if not amount:
                    return {**_err(
                        "quote_required",
                        f"ransom for {tkey_r} is "
                        f"₦{ransom:,} — confirm "
                        "amount=ransom; partial refused, "
                        "nothing charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"captive": tkey_r,
                                        "total_ngn": ransom}}
                if isinstance(amount, bool) or not isinstance(
                        amount, (int, float)) \
                        or float(amount) != ransom:
                    return {**_err(
                        "stale_quote",
                        "ransom amount must equal the "
                        f"demand ₦{ransom:,} exactly — "
                        "partial/over refused, nothing "
                        "charged"),
                        "executed_qty": 0,
                        "fresh_quote": {"captive": tkey_r,
                                        "total_ngn": ransom}}
                bad = spend("wallet_kobo", ransom * 100)
                if bad:
                    return bad
                received = ransom * KIDNAP_RANSOM_RECEIVED_PCT \
                    // 100
                captor_p = players.get(rec_r["captor"])
                if captor_p is not None:
                    captor_p["wallet_kobo"] += received * 100
                del caps[tkey_r]
                t_r["kidnap_immune_until"] = (
                    _now() + KIDNAP_IMMUNITY_S)
                detail_p = {"captive": tkey_r,
                            "ransom_ngn": ransom,
                            "captor_received_ngn": received,
                            "sink_ngn": ransom - received,
                            "received_below_cost":
                                received < KIDNAP_COST_NGN,
                            "immunity_s": KIDNAP_IMMUNITY_S,
                            "silent_dm": True,
                            "group_public": False}
                return finish(detail_p, {"outcome": detail_p})
            # kidnap
            tname_k = _player(target)
            if isinstance(tname_k, dict):
                return tname_k
            tkey_k = _canon(tname_k)
            if tkey_k == key:
                return _err("bad_input",
                            "cannot kidnap yourself")
            if tkey_k not in players:
                return _err("not_joined",
                            f"{tname_k} has not joined")
            t_k = players[tkey_k]
            now_k = _now()
            if key in caps:
                return _err("refused",
                            "captive cannot kidnap — refused, "
                            "not charged")
            if tkey_k in caps:
                return _err("refused",
                            "target already captive — refused, "
                            "not charged")
            if any(rec.get("captor") == key
                   for rec in caps.values()):
                return _err("refused",
                            "one captive per captor — release "
                            "or settle first; refused, "
                            "not charged")
            if p.get("clan") and p.get("clan") == t_k.get("clan"):
                return _err("refused",
                            "same gang — kidnap refused, "
                            "not charged")
            _clans_k = state.get("clans", {}) or {}
            _mine_k = (_clans_k.get(p.get("clan", ""), {})
                       .get("alliance", ""))
            _tgt_k = (_clans_k.get(t_k.get("clan", ""), {})
                      .get("alliance", ""))
            if _mine_k and _mine_k == _tgt_k:
                return _err("refused",
                            "same federation — kidnap refused, "
                            "not charged")
            if str(p.get("location", "nigeria")) != str(
                    t_k.get("location", "nigeria")):
                return _err(
                    "refused",
                    "kidnap is same-country only — target is "
                    "not in your country; movement first, "
                    "refused not charged")
            if t_k.get("icu"):
                return _err("refused",
                            "target in ICU — refused, "
                            "not charged")
            if now_k - float(p.get("last_kidnap_at", 0) or 0) \
                    < KIDNAP_COOLDOWN_S:
                return _err("refused",
                            "kidnap cooldown 24h — refused, "
                            "not charged")
            if float(t_k.get("kidnap_immune_until", 0) or 0) \
                    > now_k:
                return _err("refused",
                            "target under kidnap immunity 72h "
                            "— refused, not charged")
            t_net_k = _net_kobo(t_k)
            p_net_k = _net_kobo(p)
            try:
                joined_k = time.mktime(time.strptime(
                    str(t_k.get("joined_at", ""))[:19],
                    "%Y-%m-%dT%H:%M:%S")) - time.timezone
            except (ValueError, OverflowError):
                joined_k = 0.0
            if now_k - joined_k < ASSASSIN_NEW_PLAYER_GRACE_S \
                    and t_net_k <= int(STARTING_NGN * 1.1) * 100:
                return _err("refused",
                            "new-player grace 24h — refused, "
                            "not charged")
            if t_net_k < 500_000 * 100 and p_net_k > 3 * t_net_k:
                return _err("refused",
                            "power bracket: rich attacker vs "
                            "poor target — refused, "
                            "not charged")
            bad = spend("wallet_kobo", KIDNAP_COST_NGN * 100)
            if bad:
                return bad
            p["last_kidnap_at"] = now_k
            power_k = 50 + min(50, _army_power(p) // 30)
            base_k = {"cost_ngn": KIDNAP_COST_NGN,
                      "power": power_k, "silent_dm": True,
                      "group_public": False,
                      "location": p.get("location", "nigeria")}

            def done_k(outcome):
                return finish({"target": tkey_k, **outcome},
                              {"outcome": outcome})
            if t_k["shield_until"] > now_k or \
                    t_k["bunker_level"] >= 2:
                t_k["kidnap_immune_until"] = (
                    now_k + KIDNAP_IMMUNITY_S)
                return done_k({**base_k, "blocked": True,
                    "by": "shield"
                    if t_k["shield_until"] > now_k else "bunker2",
                    "captive": False,
                    "attacker_revealed": False})
            if t_k["inventory"].get("bodyguard", 0) > 0:
                t_k["inventory"]["bodyguard"] -= 1
                t_k["kidnap_immune_until"] = (
                    now_k + KIDNAP_IMMUNITY_S)
                return done_k({**base_k, "blocked": True,
                    "by": "bodyguard", "bodyguard_consumed": 1,
                    "captive": False,
                    "attacker_revealed": True})
            defense_k = _defense_score(t_k)
            if power_k - defense_k["total"] < 15:
                t_k["kidnap_immune_until"] = (
                    now_k + KIDNAP_IMMUNITY_S)
                return done_k({**base_k, "blocked": True,
                    "by": "defense",
                    "captive": False,
                    "attacker_revealed": True})
            ransom_k = min(KIDNAP_RANSOM_CAP_NGN,
                           max(50_000,
                               int(t_net_k // 100 * 0.05)))
            caps[tkey_k] = {"captor": key, "since": now_k,
                            "expires_at":
                                now_k + KIDNAP_EXPIRY_S,
                            "ransom_ngn": ransom_k,
                            "location":
                                p.get("location", "nigeria")}
            return done_k({**base_k, "blocked": False,
                "captive": True,
                "ransom_ngn": ransom_k,
                "max_received_ngn": ransom_k
                * KIDNAP_RANSOM_RECEIVED_PCT // 100,
                "received_below_cost": ransom_k
                * KIDNAP_RANSOM_RECEIVED_PCT // 100
                < KIDNAP_COST_NGN,
                "expires_at": _iso(now_k + KIDNAP_EXPIRY_S),
                "attacker_revealed": False})
        if action == "assassinate":
            _bad = _ignored_params(
                action, symbols=symbols,
                leverage=leverage, page=page,
                limit=limit, hours=hours,
                setting=setting, fill_slots=fill_slots,
                value=value, sort=sort, extra=_kw,
                clan=clan, country=country,
                kind=kind) or _amount_exact(action, amount)
            if _bad:
                return _bad
            tier_name, _isrc, _bad = _default_slug(
                item, symbol, query, set(ASSASSIN_TIERS),
                "shadow", action, "assassin tier")
            if _bad:
                return _bad
            tier = ASSASSIN_TIERS[tier_name]
            _bad = _bind_amount_qty(
                kobo, qty, tier["cost_ngn"] * 100)
            if _bad:
                return _bad
            _last_a = p.get("last_assassin_at", 0.0)
            if not _finite_num(_last_a) or _last_a < 0:
                return _err("store_corrupt",
                            "assassin cooldown state "
                            "corrupt — nothing charged")
            tname = _player(target)
            if isinstance(tname, dict):
                return tname
            tkey = _canon(tname)
            if tkey == key:
                return _err("bad_input",
                            "cannot assassinate yourself")
            if tkey not in players:
                return _err("not_joined",
                            f"{tname} has not joined")
            t = players[tkey]
            if not isinstance(t, dict) or not all(
                    _finite_num(t.get(f, 0))
                    for f in ("assassin_immune_until",
                              "shield_until", "bunker_level",
                              "hp", "wallet_kobo",
                              "depot_kobo")) \
                    or not isinstance(
                        t.get("inventory", {}), dict) \
                    or not _finite_num(
                        t.get("inventory", {}).get(
                            "bodyguard", 0)) \
                    or not isinstance(
                        p.get("clan") or "", str) \
                    or not isinstance(
                        t.get("clan") or "", str) \
                    or not isinstance(
                        state.get("clans", {}), dict) \
                    or not isinstance(
                        state.get("captives", {}), dict):
                return _err("store_corrupt",
                            "assassin target state "
                            "corrupt — nothing charged")
            now = _now()
            # Refused-not-charged gates first: probing a
            # protected target never burns the contract.
            if p.get("clan") and p.get("clan") == t.get("clan"):
                return _err("refused",
                            "same gang — assassin refused, "
                            "not charged")
            _clans = state.get("clans", {}) or {}
            _mine_al = (_clans.get(p.get("clan", ""), {})
                        .get("alliance", ""))
            _tgt_al = (_clans.get(t.get("clan", ""), {})
                       .get("alliance", ""))
            if _mine_al and _mine_al == _tgt_al:
                return _err("refused",
                            "same federation — assassin "
                            "refused, not charged")
            if t.get("icu"):
                return _err("refused",
                            "target in ICU — refused, "
                            "not charged")
            _caps_a = state.get("captives", {}) or {}
            if key in _caps_a:
                return _err("refused",
                            "captive cannot hire assassins — "
                            "refused, not charged")
            if tkey in _caps_a:
                return _err("refused",
                            "target is captive — refused, "
                            "not charged")
            if now - p.get("last_assassin_at", 0.0) < \
                    ASSASSIN_COOLDOWN_S:
                return _err("refused",
                            "assassin cooldown 6h — refused, "
                            "not charged")
            if t.get("assassin_immune_until", 0.0) > now:
                return _err("refused",
                            "target under assassin immunity "
                            "12h — refused, not charged")
            t_net = _net_kobo(t)
            p_net = _net_kobo(p)
            try:
                joined = time.mktime(time.strptime(
                    str(t.get("joined_at", ""))[:19],
                    "%Y-%m-%dT%H:%M:%S")) - time.timezone
            except (ValueError, OverflowError):
                joined = 0.0
            if now - joined < ASSASSIN_NEW_PLAYER_GRACE_S \
                    and t_net <= int(STARTING_NGN * 1.1) * 100:
                return _err("refused",
                            "new-player grace 24h — refused, "
                            "not charged")
            if t_net < 500_000 * 100 and p_net > 3 * t_net:
                return _err("refused",
                            "power bracket: rich attacker vs "
                            "poor target — refused, "
                            "not charged")
            bad = spend("wallet_kobo", tier["cost_ngn"] * 100)
            if bad:
                return bad
            p["last_assassin_at"] = now
            t["assassin_immune_until"] = \
                now + ASSASSIN_TARGET_IMMUNITY_S
            base_out = {"tier": tier_name,
                        "intent_source": _isrc,
                        "cost_ngn": tier["cost_ngn"],
                        "silent_dm": True,
                        "group_public": False,
                        "target_immunity_s":
                        ASSASSIN_TARGET_IMMUNITY_S}
            def done(outcome):
                return finish({"target": tkey, **outcome},
                              {"outcome": outcome})
            if t["shield_until"] > now or \
                    t["bunker_level"] >= 2:
                return done({**base_out, "blocked": True,
                    "by": "shield" if t["shield_until"] > now
                    else "bunker2", "loot_ngn": 0,
                    "attacker_revealed": False})
            if t["inventory"].get("bodyguard", 0) > 0:
                t["inventory"]["bodyguard"] -= 1
                return done({**base_out, "blocked": True,
                    "by": "bodyguard", "bodyguard_consumed": 1,
                    "loot_ngn": 0,
                    "attacker_revealed": True})
            # Unified defense: presence + mech + vehicle
            # armor + awakening; cross-country target +10
            # (movement is protection, contract must travel).
            defense = _defense_score(t)["total"] + (
                10 if str(p.get("location", "nigeria")) != str(
                    t.get("location", "nigeria")) else 0)
            margin = tier["power"] - defense
            if margin <= 0:
                return done({**base_out, "blocked": True,
                    "by": "defense", "defense_score": defense,
                    "power": tier["power"], "loot_ngn": 0,
                    "attacker_revealed": True})
            hp_dmg = tier["power"] // 2
            if margin < 15:
                hp_dmg //= 2
                t["hp"] = max(0, t["hp"] - hp_dmg)
                if t["hp"] <= 0:
                    t["icu"], t["hp"] = True, 10
                return done({**base_out, "blocked": False,
                    "partial": True, "defense_score": defense,
                    "power": tier["power"],
                    "hp_damage": hp_dmg, "loot_ngn": 0,
                    "attacker_revealed": True})
            # Success: steal wallet-first then depot slice,
            # capped by tier and by 10% of target net worth;
            # attacker receives half, assassin cut is sink.
            cap_kobo = min(tier["loot_cap_ngn"] * 2 * 100,
                           int(t_net
                               * ASSASSIN_MAX_LOSS_PCT_NET
                               / 100))
            wallet_take = min(int(t["wallet_kobo"] * 0.15),
                              cap_kobo)
            depot_take = min(int(t.get("depot_kobo", 0)
                                 * 0.05),
                             cap_kobo - wallet_take)
            stolen = wallet_take + depot_take
            received = min(stolen // 2,
                           tier["loot_cap_ngn"] * 100)
            t["wallet_kobo"] -= wallet_take
            t["depot_kobo"] = t.get("depot_kobo", 0) - depot_take
            p["wallet_kobo"] += received
            t["hp"] = max(0, t["hp"] - hp_dmg)
            if t["hp"] <= 0:
                t["icu"], t["hp"] = True, 10
            return done({**base_out, "blocked": False,
                "partial": False, "defense_score": defense,
                "power": tier["power"], "hp_damage": hp_dmg,
                "stolen_ngn": _ngn(stolen),
                "wallet_take_ngn": _ngn(wallet_take),
                "depot_take_ngn": _ngn(depot_take),
                "loot_ngn": _ngn(received),
                "assassin_cut_sink_ngn":
                _ngn(stolen - received),
                "loot_below_cost": received
                < tier["cost_ngn"] * 100,
                "safe_untouched_ngn": _ngn(t["safe_kobo"]),
                "attacker_revealed": False})
        if action == "nuke":
            tname = _player(target)
            if isinstance(tname, dict):
                return tname
            tkey = _canon(tname)
            if tkey == key:
                return _err("bad_input", "cannot nuke yourself")
            if tkey not in players:
                return _err("not_joined", f"{tname} has not joined")
            _t = players[tkey]
            if p.get("clan") and p.get("clan") == _t.get("clan"):
                return _err("refused",
                            "same gang — nuke refused, "
                            "not charged")
            _clans = state.get("clans", {}) or {}
            _mine_al = (_clans.get(p.get("clan", ""), {})
                        .get("alliance", ""))
            _tgt_al = (_clans.get(_t.get("clan", ""), {})
                       .get("alliance", ""))
            if _mine_al and _mine_al == _tgt_al:
                return _err("refused",
                            "same federation — nuke refused, "
                            "not charged")
            if _now() - p["last_nuke_at"] < NUKE_COOLDOWN_S:
                return _err("refused", "nuke cooldown 1h — refused")
            if p["inventory"].get("nuke", 0) > 0:
                p["inventory"]["nuke"] -= 1
            else:
                bad = spend("wallet_kobo", NUKE_COST_NGN * 100)
                if bad:
                    return bad
            p["last_nuke_at"] = _now()
            t = players[tkey]
            if t["shield_until"] > _now() or t["bunker_level"] >= 2:
                outcome = {"blocked": True,
                           "by": "shield" if t["shield_until"] > _now()
                           else "bunker2"}
                return finish({"target": tkey, **outcome},
                              {"outcome": outcome})
            wallet_loss = int(t["wallet_kobo"] * 0.5)
            bank_loss = int(t["bank_kobo"] *
                            (0.1 if t["bunker_level"] == 1 else 0.3))
            payout = 0
            if t["insurance_until"] > _now():
                payout = min(bank_loss, INSURANCE_CAP_NGN * 100)
            t["wallet_kobo"] -= wallet_loss
            t["bank_kobo"] -= bank_loss - payout
            t["icu"], t["hp"] = True, 10
            outcome = {"blocked": False,
                       "wallet_loss_ngn": _ngn(wallet_loss),
                       "bank_loss_ngn": _ngn(bank_loss),
                       "insurance_payout_ngn": _ngn(payout),
                       "safe_untouched_ngn": _ngn(t["safe_kobo"]),
                       "target_icu": True}
            return finish({"target": tkey, **outcome},
                          {"outcome": outcome})
    return _err("bad_input", f"unhandled action {action}")


def _septorch_dispatch(*args: Any, **kw: Any) -> dict[str, Any]:
    """Dispatch with prefetch-cache ownership.

    The inner body sets _PREFETCHED_QUOTES at the trade
    point and returns from dozens of branches; the door
    wrapper restored it, but a direct dispatch caller
    leaked the cache into the ambient context, where a
    later _quote_inner() served stale/miss instead of fetching
    and a later non-trade dispatch inherited a dead
    cache. Save/restore here so every caller — door,
    tap execute, direct — leaves the context exactly as
    found, nested dispatch included.
    """
    _prior = _PREFETCHED_QUOTES.get()
    _prior_reg = _COMMIT_QUOTES.get()
    _prior_intent = _CLOSE_INTENT.get()
    _COMMIT_QUOTES.set([])
    if _prior_intent is None:
        _CLOSE_INTENT.set("")
    try:
        return _septorch_dispatch_inner(*args, **kw)
    finally:
        _PREFETCHED_QUOTES.set(_prior)
        _COMMIT_QUOTES.set(_prior_reg)
        if _prior_intent is None:
            # Direct caller: leave context as found.
            # Door-owned intent ("" / bound) is NOT
            # restored here — restoring "" after
            # attempt 1 would erase the binding and
            # let the stale retry substitute the next
            # position. The door restores its prior.
            _CLOSE_INTENT.set(None)


def septorch(action: str = "status", *, player: str = "",
             target: str = "", symbol: str = "", amount: Any = 0,
             qty: Any = 0, leverage: Any = 1, item: str = "",
             country: str = "", op_id: str = "", actor: str = "",
             query: str = "", page: Any = 1, limit: Any = 20,
             kind: str = "", symbols: Any = "", clan: str = "",
             hours: Any = 24, setting: str = "",
             fill_slots: Any = 0,
             value: Any = None, sort: str = "name",
             store_path: str = "", fetcher: Any = None,
             **_kw: Any) -> dict[str, Any]:
    """Dispatch door: named store refusals are err dicts.

    Preflight maps unsafe shapes up front, but a lock planted
    or a store hardlinked between preflight and save, or a
    lock replaced mid-hold, raised _StorePathError out of
    dispatch into callers expecting the err-dict contract.
    Only that named class maps; real bugs still raise.
    """
    if _IN_FETCH.get():
        return _public_dict(_err(
            "refused",
            "septorch re-entry from inside a "
            "fetcher refused; fetchers are pure "
            "GETs and must not write the store"))
    try:
        with _door_deadline():
            _prior_cache = _PREFETCHED_QUOTES.get()
            _prior_intent = _CLOSE_INTENT.get()
            # Fresh intent per door call, carried across
            # stale attempts: attempt 1 binds the first
            # position, retries close THAT one or refuse
            # — never the next in line. A nested door
            # call (tap execute) rebinds its own and
            # restores the outer on exit.
            _CLOSE_INTENT.set("")
            _since = _REDACT_TOTAL[0]
            try:
                return _public_dict(_septorch_door_attempts(
                    action, player=player, target=target,
                    symbol=symbol, amount=amount, qty=qty,
                    leverage=leverage, item=item,
                    country=country, op_id=op_id,
                    actor=actor, query=query, page=page,
                    limit=limit, kind=kind, symbols=symbols,
                    clan=clan, hours=hours, setting=setting,
                    fill_slots=fill_slots, value=value,
                    sort=sort, store_path=store_path,
                    fetcher=fetcher, _prior_cache=_prior_cache,
                    **_kw), _since)
            finally:
                _CLOSE_INTENT.set(_prior_intent)
    except _StorePathError as exc:
        return _public_dict(_store_err(exc))


def _septorch_door_attempts(action, *, _prior_cache, **kw):
    """Door stale-retry loop; intent owned by caller."""
    player = kw.pop("player"); target = kw.pop("target")
    symbol = kw.pop("symbol"); amount = kw.pop("amount")
    qty = kw.pop("qty"); leverage = kw.pop("leverage")
    item = kw.pop("item"); country = kw.pop("country")
    op_id = kw.pop("op_id"); actor = kw.pop("actor")
    query = kw.pop("query"); page = kw.pop("page")
    limit = kw.pop("limit"); kind = kw.pop("kind")
    symbols = kw.pop("symbols"); clan = kw.pop("clan")
    hours = kw.pop("hours"); setting = kw.pop("setting")
    fill_slots = kw.pop("fill_slots"); value = kw.pop("value")
    sort = kw.pop("sort"); store_path = kw.pop("store_path")
    fetcher = kw.pop("fetcher"); _kw = kw
    if True:
            for _attempt in range(_PREFETCH_ATTEMPTS):
                _PREFETCHED_QUOTES.set(None)
                try:
                    out = _septorch_dispatch(
                        action, player=player,
                        target=target, symbol=symbol,
                        amount=amount, qty=qty,
                        leverage=leverage, item=item,
                        country=country, op_id=op_id,
                        actor=actor, query=query, page=page,
                        limit=limit, kind=kind,
                        symbols=symbols, clan=clan,
                        hours=hours, setting=setting,
                        fill_slots=fill_slots, value=value,
                        sort=sort, store_path=store_path,
                        fetcher=fetcher, **_kw)
                finally:
                    _PREFETCHED_QUOTES.set(_prior_cache)
                # Stale/miss means nothing was charged (the
                # trade branch returns before any mutation
                # is saved; season roll/lazy saves are
                # idempotent), so a fresh prefetch retry is
                # exactly-once safe. Bounded attempts and
                # door budget; final stale is named.
                if not (isinstance(out, dict)
                        and action in ("buy", "sell",
                                       "long", "short",
                                       "close")
                        and out.get("_prefetch_stale")
                        and out.get("error_kind")
                        == "stale_quote"
                        and _attempt + 1
                        < _PREFETCH_ATTEMPTS
                        and _remaining_s() > 3.0):
                    if isinstance(out, dict):
                        out.pop("_prefetch_stale", None)
                    return out
            if isinstance(out, dict):
                out.pop("_prefetch_stale", None)
            return out


def septorch_query(action: str = "status", **kw: Any) -> dict[str, Any]:
    # One door budget across dispatch + prefs snapshot.
    try:
        with _door_deadline():
            _since = _REDACT_TOTAL[0]
            return _public_dict(
                _septorch_query_inner(action, **kw), _since)
    except _StorePathError as exc:
        return _public_dict(_store_err(exc))


def _septorch_query_inner(action: str = "status",
                          **kw: Any) -> dict[str, Any]:
    surface = str(kw.pop("surface", "whatsapp") or "whatsapp")
    scope = str(kw.pop("scope", "dm") or "dm")
    quote_ctx = kw.pop("quote", None)
    # Forward scope/surface: DM-only link actions must
    # see group scope through the query door too.
    out = septorch(action, scope=scope, surface=surface,
                   **kw)
    if isinstance(out, dict) and "ux" not in out:
        # Honour this player's unified settings on the card:
        # buttons/feedback/quote off means off, commands stay.
        prefs = out.get("settings") if isinstance(
            out.get("settings"), dict) else None
        if prefs is None and str(
                out.get("error_kind") or "").startswith(
                    "store_lock"):
            prefs = None  # no second wait after lock refusal
        elif prefs is None:
            who = str(kw.get("actor") or kw.get("player") or "")
            if who:
                try:
                    _st = _locked_snapshot(
                        str(kw.get("store_path") or ""))
                    _rec = (_st.get("players", {}) or {}).get(
                        _canon(who))
                    if isinstance(_rec, dict):
                        prefs = _settings_of(_rec)
                except Exception:
                    # Named degradation, never silent: card
                    # renders with default settings.
                    prefs = None
                    out = {**out, "prefs_degraded": True}
        out = {**out, "ux": ux_card(
            out, surface=surface,
            actor=str(kw.get("actor") or kw.get("player") or ""),
            scope=scope, quote=quote_ctx, settings=prefs)}
    return out


def _format_septorch_query_inner(out) -> str:
    """WhatsApp/Telegram plain words, same rendering both surfaces."""
    if not out.get("ok"):
        if out.get("error_kind") == "qty_above_cap":
            fq = out.get("fill_quote") or {}
            if int(out.get("fill_qty") or 0) > 0 and fq:
                return (f"❌ {out.get('error')}\n"
                        f"↪ Tap Fill x{out['fill_qty']} "
                        f"₦{int(fq['total_ngn']):,} — fills "
                        "the empty slots, no retyping quantity.")
            if out.get("max_reached"):
                return (f"❌ {out.get('error')}\n"
                        "↪ Max reached — use or sell some "
                        "first, then buy again.")
        nxt = {"not_joined": "Tap Join, or say 'join devon'.",
               "insufficient": "Check balance, or pick a smaller "
                               "amount.",
               "conflict": "That already went through once — "
                           "check history for the receipt.",
               "not_found": "Search the catalog for the right "
                            "name.",
               "store_lock_timeout": "Busy lock — retry in a "
                                     "moment, nothing charged."}.get(
                   str(out.get("error_kind") or ""),
                   "Say 'devon help' for what works.")
        return (f"❌ {out.get('error') or 'that did not work'}"
                f"\n↪ {nxt}")
    action = out.get("action")
    if action in ("settings", "settings_set"):
        cur = out.get("settings", {})
        return ("⚙️ Settings: " + ", ".join(
            f"{k}={'on' if v else 'off'}"
            for k, v in cur.items())
            + " — have-all by default, commands stay")
    if out.get("receipt_hash") and (out.get("deduped")
                                    or not out.get("player")):
        head = ("✅ Already done — same receipt, not charged "
                "twice." if out.get("deduped")
                else f"✅ {action} done.")
        bits = [head]
        if out.get("wallet_ngn") is not None:
            bits.append(f"Wallet ₦{out['wallet_ngn']:,.2f}")
        bits.append(f"receipt {out['receipt_hash'][:12]}")
        return " · ".join(bits) + "\n↪ 'balance' or 'history'"
    if action in ("state", "balance", "join", "deposit", "withdraw",
                  "safe_deposit", "safe_withdraw", "transfer"):
        return (f"🏦 {out['player']}\n"
                f"👛 Wallet: ₦{out['wallet_ngn']:,.2f}\n"
                f"🏛 Bank: ₦{out['bank_ngn']:,.2f}\n"
                f"🔐 Safe: ₦{out['safe_ngn']:,.2f}\n"
                f"🎟 Tickets: {out['tickets']} · "
                f"Bunker L{out['bunker_level']} · "
                f"HP {out['hp']}{' · ICU 🏥' if out['icu'] else ''}")
    if action == "shop_quote":
        return (f"🧾 {out['item']} x{out['qty']} — "
                f"₦{out['unit_price_ngn']:,} each, "
                f"total ₦{out['total_ngn']:,}\n"
                f"Hold {out['held_now']} → "
                f"{out['held_after']} "
                f"(cap {out['caps']['max_inventory_per_item']}, "
                f"max x{out['caps']['max_qty_per_order']}/order)"
                + (f"\n{out['empty_slots']} empty slots"
                   + (" — max not reached, tap Fill "
                      f"x{out['fill_qty']} instead of "
                      "retyping"
                      if not out.get("within_caps", True)
                      and 0 < int(out.get("fill_qty") or 0)
                      < int(out.get("qty") or 0) else "")
                   if out.get("empty_slots") is not None
                   else "")
                + ("\n⚠ wallet short of the total"
                   if out.get("affordable") is False else "")
                + "\nTap Confirm — whole order or nothing, "
                "never a silent partial (play ₦)")
    if action == "quick_buy" and out.get("qty"):
        return (f"✅ {out.get('item', 'item')} "
                f"x{out['qty']} — "
                f"₦{out['total_ngn']:,} total "
                f"(₦{out['unit_price_ngn']:,} each), "
                f"now hold {out['held_after']}\n"
                f"Wallet ₦{out['wallet_ngn']:,.2f} · "
                f"receipt {out['receipt_hash'][:12]}")
    if action == "shops":
        lines = [f"🏬 Devon shops {out['total']} "
                 f"(page {out['page']}/{out['pages']}, "
                 f"{out['coverage']['covered']} entries, "
                 "play ₦)"]
        for r in out["rows"]:
            price = (f"from ₦{r['cheapest_ngn']:,}"
                     if r["cheapest_ngn"] is not None
                     else "live rung — quote first")
            lines.append(f"• {r['name']} [{r['shop']}] "
                         f"{r['items']} items, {price}")
        if out.get("has_more"):
            lines.append("↪ More: 'shops page="
                         f"{int(out['page']) + 1} limit="
                         f"{int(out.get('limit', 20))}' or "
                         "'browse kind=<shop>'")
        return "\n".join(lines)
    if action == "browse":
        lines = [f"🧺 Browse {out['shop']} — {out['total']} "
                 f"entries (page {out['page']}/"
                 f"{out['pages']}, sort {out['sort']})"]
        for r in out["rows"]:
            price = (f"₦{r['price_ngn']:,}"
                     if r["price_ngn"] is not None
                     else "live rung — quote first")
            lines.append(f"• {r['slug']}: {price} — "
                         f"{r['name']} [{r['shop_name']}]")
        if not out["rows"]:
            lines.append("• No matches — try 'shops' for "
                         "every category.")
        if out.get("has_more"):
            lines.append("↪ Next: 'browse page="
                         f"{int(out['page']) + 1} limit="
                         f"{int(out.get('limit', 20))} kind="
                         f"{out.get('shop', 'all')} query="
                         f"{out.get('query', '')} sort="
                         f"{out.get('sort', 'name')}' — "
                         f"{out['not_shown']} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "units":
        lines = [f"🎖 Muster Yard — army power "
                 f"{out['army_power']} (play ₦)"]
        for r in out["rows"]:
            lines.append(
                f"• {r['kind']} {r['unit']}: "
                f"₦{r['unit_price_ngn']:,} each · hold "
                f"{r['held_now']}/{r['cap']} · max "
                f"x{r['max_qty']} ₦{r['total_ngn']:,} "
                f"({r['limited_by']})")
        lines.append("Tap Train/Hire all — qty+total on the "
                     "button, confirm binds both")
        if out.get("has_more"):
            lines.append("↪ More: 'units page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} kind="
                         f"{out.get('kind', '')} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "unit_quote":
        return (f"🧾 {out['kind']} {out['unit']} x{out['qty']} "
                f"— ₦{out['unit_price_ngn']:,} each, total "
                f"₦{out['total_ngn']:,}\n"
                f"Hold {out['held_now']} → {out['held_after']} "
                f"(cap {out['cap']}, max x{out['max_qty']} "
                f"by {out['limited_by']})"
                + ("\n⚠ wallet short of the total"
                   if out.get("affordable") is False else "")
                + "\nTap Confirm — whole order or nothing, "
                "never a silent partial (play ₦)")
    if action in ("train", "hire", "trainall", "hireall") \
            and out.get("qty"):
        verb = "Trained" if out.get("kind") == "train" \
            else "Hired"
        return (f"✅ {verb} {out.get('unit')} x{out['qty']} "
                f"— ₦{out['total_ngn']:,} total "
                f"(₦{out['unit_price_ngn']:,} each, max "
                f"x{out['max_qty']}), now hold "
                f"{out['held_after']} · army power "
                f"{out.get('army_power', 0)}\n"
                f"Wallet ₦{out['wallet_ngn']:,.2f} · "
                f"receipt {out['receipt_hash'][:12]}")
    if action == "shop":
        lines = [f"🛒 Shop {out.get('category', 'all')} — "
                 f"{out.get('total', len(out['items']))} items "
                 f"(page {out.get('page', 1)}, inflation "
                 f"x{out['inflation_index']}, play ₦)"]
        lines += [f"• {i['slug']}: ₦{i['price_ngn']:,} — "
                  f"{i['name']} [{i['kind']}]"
                  for i in out["items"]]
        if out.get("has_more"):
            lines.append("↪ More: 'shop page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} kind="
                         f"{out.get('category', 'all')} query="
                         f"{out.get('query', '')}' or "
                         "'shops' for every category")
        return "\n".join(lines)
    if action == "market":
        lines = ["📈 Market"]
        for q in out.get("quotes") or []:
            lines.append(
                f"• {q['symbol']}: {q['price']:,} {q['unit']} "
                f"({q['provider']}, {q['as_of']})" if q.get("ok")
                else f"• {q['symbol']}: rung down")
        return "\n".join(lines)
    if action == "assassins":
        lines = ["\U0001f977 Silent Contract (play \u20a6)"]
        lines += [f"\u2022 {k}: \u20a6{v['cost_ngn']:,} "
                  f"power {v['power']}, max loot "
                  f"\u20a6{v['loot_cap_ngn']:,} (below cost)"
                  for k, v in out["tiers"].items()]
        lines.append("Counters: shield/bunker2/bodyguard "
                     "block; immunity 12h; silent DM only")
        return "\n".join(lines)
    if action == "assassinate":
        o = out.get("outcome", {})
        if o.get("blocked"):
            return (f"\U0001f6e1 Contract blocked by "
                    f"{o.get('by')} — cost sunk, target "
                    "immune 12h (silent DM)")
        return (f"\U0001f977 Contract landed: loot "
                f"\u20a6{o.get('loot_ngn', 0):,.0f} vs cost "
                f"\u20a6{o.get('cost_ngn', 0):,} · HP "
                f"-{o.get('hp_damage', 0)} · silent DM, "
                "nothing in group")
    if action == "armoury":
        lines = [f"🛡 Devon Armoury — army power "
                 f"{out['army_power']} (mech {out['mech_power']})"
                 f" · defense {out['defense']['total']} · "
                 f"{out['location']} (play ₦)"]
        for r in out["mech_rows"]:
            lines.append(
                f"• mech {r['unit']}: ₦{r['unit_price_ngn']:,} "
                f"power {r['power_each']} hold "
                f"{r['held_now']}/{r['cap']} max "
                f"x{r['max_qty']} ₦{r['total_ngn']:,}")
        for r in out.get("vehicle_rows", []):
            lines.append(
                f"• vehicle {r['unit']}: "
                f"₦{r['unit_price_ngn']:,} speed "
                f"{r['speed']} armor {r['armor']} hold "
                f"{r['held_now']}/{r['cap']} max "
                f"x{r['max_qty']} ₦{r['total_ngn']:,}")
        lines.append(
            f"• fleet {out['vehicle_count']} vehicles, best "
            f"speed {out['best_speed']} — 'vehicles'")
        awk_f = out["awakening"]
        lines.append(
            f"• awakening {awk_f['tier']} (level "
            f"{awk_f['level']})"
            + (f", next {awk_f['next']['tier']} "
               f"₦{awk_f['next']['cost_ngn']:,} needs army "
               f"{awk_f['next']['army_power_req']}"
               if awk_f["next"] else ", fully awakened"))
        if out.get("captive"):
            lines.append("• ⛓ You are captive — 'captives' "
                         "for ransom/escape (DM only)")
        lines.append("Tap a button — qty+total on it, confirm "
                     "binds both")
        if out.get("has_more"):
            lines.append("↪ More: 'armoury page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "vehicles":
        lines = [f"🚙 Armoury Fleet {out['vehicle_count']} "
                 f"vehicles · best speed {out['best_speed']} "
                 f"· armor defense "
                 f"{out['defense']['vehicle_armor']} (play ₦)"]
        for r in out["rows"]:
            lines.append(
                f"• {r['unit']}: ₦{r['unit_price_ngn']:,} "
                f"speed {r['speed']} armor {r['armor']} "
                f"{r['terrain']} hold {r['held_now']}/"
                f"{r['cap']} max x{r['max_qty']} "
                f"₦{r['total_ngn']:,}")
        lines.append("Speed cuts movement fare/time; armor is "
                     "presence defense (cap 30)")
        if out.get("has_more"):
            lines.append("↪ More: 'vehicles page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "vehicle_buy" and out.get("qty"):
        return (f"✅ {out.get('unit')} x{out['qty']} — "
                f"₦{out['total_ngn']:,} total "
                f"(₦{out['unit_price_ngn']:,} each), now hold "
                f"{out['held_after']} · best speed "
                f"{out.get('best_speed', 0)}\n"
                f"Wallet ₦{out['wallet_ngn']:,.2f} · "
                f"receipt {out['receipt_hash'][:12]}")
    if action == "awakening":
        nxt_f = out.get("next")
        return (f"✨ Awakening {out['tier']} (level "
                f"{out['level']}) · army power "
                f"{out['army_power']} · defense "
                f"+{out['defense']} · movement "
                f"-{out['move_discount_pct']}% · war x"
                f"{out['war_mult']}"
                + (f"\nNext {nxt_f['tier']}: "
                   f"₦{nxt_f['cost_ngn']:,}, needs army "
                   f"{nxt_f['army_power_req']} — tap Awaken"
                   if nxt_f else "\nFully awakened (nova)"))
    if action == "awaken" and out.get("tier"):
        return (f"✨ Awakened {out['tier']} (level "
                f"{out['awakening_level']}) — "
                f"₦{out['cost_ngn']:,} · defense "
                f"{out['defense']['total']} · movement "
                f"-{out['move_discount_pct']}%\n"
                f"receipt {out['receipt_hash'][:12]}")
    if action == "movement":
        lines = [f"🧭 Movement — you are in {out['location']}"
                 + (" ⛓ captive, cannot move"
                    if out.get("captive") else "")
                 + " (play ₦)"]
        for r in out["destinations"]:
            lines.append(
                f"• {r['country']}: ₦{r['fare_ngn']:,} "
                f"{r['travel_minutes']}m"
                + (" 🏠 land" if r["owned_land"] else ""))
        lines.append("Fare binds amount on move; vehicles + "
                     "awakening cut fare/time")
        if out.get("has_more"):
            lines.append("↪ More: 'movement page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "move" and out.get("location"):
        return (f"🧭 Moved {out.get('from')} → "
                f"{out['location']} — ₦{out['fare_ngn']:,} "
                f"({out['travel_minutes']}m, discount "
                f"{out['discount_pct']}%)\n"
                f"receipt {out['receipt_hash'][:12]}")
    if action == "captives":
        if out.get("captivity"):
            c_f = out["captivity"]
            return (f"⛓ Captive of {c_f['captor']} in "
                    f"{c_f['location']} — ransom "
                    f"₦{c_f['ransom_ngn']:,}, expires "
                    f"{c_f['expires_at'][:16]} (DM only)\n"
                    "Tap Pay ransom or Escape; gang mate can "
                    "pay too")
        if out.get("holding"):
            h_f = out["holding"]
            return (f"⛓ Holding {h_f['captive']} — ransom "
                    f"₦{h_f['ransom_ngn']:,}, expires "
                    f"{h_f['expires_at'][:16]} (DM only)")
        return ("⛓ No captivity — kidnap is same-country, "
                "cost above max ransom received, silent DM")
    if action in ("kidnap", "ransom_pay", "escape", "release"):
        o = out.get("outcome", {})
        if action == "kidnap" and o.get("blocked"):
            return (f"🛡 Kidnap blocked by {o.get('by')} — "
                    "cost sunk, target immune 72h (silent DM)")
        if action == "kidnap":
            return (f"⛓ Captured — ransom "
                    f"₦{o.get('ransom_ngn', 0):,}, max "
                    f"received ₦{o.get('max_received_ngn', 0):,} "
                    f"below cost ₦{o.get('cost_ngn', 0):,} "
                    "(silent DM, nothing in group)")
        if action == "ransom_pay":
            return (f"✅ Ransom paid ₦{o.get('ransom_ngn', 0):,} "
                    f"— captive free, captor received "
                    f"₦{o.get('captor_received_ngn', 0):,}, "
                    f"sink ₦{o.get('sink_ngn', 0):,} (DM only)")
        if action == "escape":
            return (f"🏃 Escaped — ₦{o.get('cost_ngn', 0):,}, "
                    f"HP {o.get('hp')}, immune 72h (DM only)")
        return ("✅ Captive released — no refund, immune 72h "
                "(DM only)")
    if action == "next_actions":
        lines = ["🧭 Next moves"]
        lines += [f"• {r['action']}: {r['reason']}"
                  for r in out["rows"]]
        if out.get("has_more"):
            lines.append("↪ More: 'next_actions page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action == "rewards":
        lines = [f"🎁 Rewards — claimable "
                 f"₦{out['claimable_total_ngn']:,} · faucet "
                 f"{out['faucet_used_ngn_24h']:,}/"
                 f"{out['faucet_cap_ngn_day']:,} (24h)"]
        lines += [f"{'✅' if r['claimable'] else '⏳'} "
                  f"{r['kind']}: ₦{r['amount_ngn']:,} — "
                  f"{r['reason']}" for r in out["rows"]]
        if out.get("has_more"):
            lines.append("↪ More: 'rewards page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}' — "
                         f"{out.get('not_shown', 0)} not shown, "
                         "nothing silently dropped")
        return "\n".join(lines)
    if action in ("daily", "daily_claim"):
        if action == "daily_claim":
            return (f"🌅 Daily ₦{out['amount_ngn']:,} claimed "
                    f"(streak {out['streak']}, "
                    f"{out['period_id']} Africa/Lagos)"
                    + (f" · ₦{out['queued_ngn']:,} queued past "
                       "faucet cap" if out.get("queued_ngn")
                       else "")
                    + f"\nreceipt {out['receipt_hash'][:12]}")
        return (f"🌅 Daily {'claimable' if out['claimable'] else 'claimed'}"
                f" — ₦{out['amount_ngn']:,} streak "
                f"{out['next_streak']} ({out['period_id']} "
                "Africa/Lagos, max ₦10,000)")
    if action == "decorations":
        lines = [f"🏅 Honour Wall — "
                 f"{out['unclaimed_eligible']} retroactive "
                 "unclaimed (bound, zero cash)"]
        lines += [f"{'✅' if r['claimed'] else '🎖' if r['eligible'] else '🔒'} "
                  f"{r['name']} — {r['basis']}"
                  for r in out["rows"]]
        return "\n".join(lines)
    if action == "decoration_claim":
        return ("🏅 Decorations claimed: "
                + ", ".join(out["claimed"])
                + " (retroactive, bound, zero cash)\n"
                f"receipt {out['receipt_hash'][:12]}")
    if action == "hunt":
        lines = [f"🏹 Wild Hunt — tools +"
                 f"{out['tools_bonus_pct']}% loot · "
                 f"{out['attempts_24h']}/{out['max_per_day']} "
                 "today"]
        lines += [f"• {r['item']}: ₦{r['cost_ngn']:,} · "
                  f"EV ₦{r['gross_ev_ngn']:,} · cap "
                  f"₦{r['loot_cap_ngn']:,}" for r in out["rows"]]
        lines.append("Seeded by attempt ordinal — no reroll")
        return "\n".join(lines)
    if action == "hunt_go":
        return (f"🏹 Hunt {out['zone']} — loot "
                f"₦{out['loot_ngn']:,} vs cost "
                f"₦{out['cost_ngn']:,} (net "
                f"₦{out['net_ngn']:,}, roll {out['roll']})\n"
                f"receipt {out['receipt_hash'][:12]}")
    if action == "business":
        lines = [f"🏭 Enterprise — invested "
                 f"₦{out['invested_ngn']:,} · income "
                 f"₦{out['income_ngn_day']:,}/day · accrued "
                 f"₦{out['accrued_ngn']:,}"]
        lines += [f"• {r['item']}: ₦{r['price_ngn']:,} "
                  f"held {r['held']} lvl {r['level']}"
                  for r in out["rows"]]
        return "\n".join(lines)
    if action in ("business_buy", "business_collect",
                  "upgrade", "petroleum_drill",
                  "petroleum_collect", "reward_claim",
                  "suggest", "suggestion_vote",
                  "rebalance_apply"):
        bits = [f"✅ {action} done."]
        for k in ("item", "qty", "total_ngn", "paid_ngn",
                  "accrued_ngn", "level", "cost_ngn", "wet",
                  "country", "votes", "adopted",
                  "index_after"):
            if out.get(k) is not None:
                bits.append(f"{k}={out[k]}")
        if out.get("receipt_hash"):
            bits.append(f"receipt {out['receipt_hash'][:12]}")
        return " · ".join(bits)
    if action == "tools":
        lines = [f"🧰 Tool Stack — +"
                 f"{out['stacking_bonus_pct']}% "
                 f"(cap {out['category_cap_pct']}%)"]
        lines += [f"• {r['item']}: held {r['held']} lvl "
                  f"{r['level']} +{r['bonus_pct']}%"
                  for r in out["rows"] if r["held"] or r["stored"]]
        return "\n".join(lines)
    if action == "upgrades":
        lines = ["🔨 Forge Ladder — geometric cost, capped "
                 "additive bonuses"]
        lines += [f"• {r['kind']} {r['item']}: lvl {r['level']}"
                  + (f" → ₦{r['next_cost_ngn']:,}"
                     if r["next_cost_ngn"] else " (max)")
                  for r in out["rows"]]
        return "\n".join(lines)
    if action == "petroleum":
        return (f"🛢 Living Oilfield — ₦"
                f"{out['price_ngn_barrel']:,}/barrel (seeded "
                f"play price) · wet rigs {out['wet_rigs']} · "
                f"accrued ₦{out['accrued_ngn']:,} · reserve "
                f"₦{out['reserve_ngn']:,} · ecosystem "
                f"{out['ecosystem_health']}/100\n"
                f"Drill ₦{out['drill_cost_ngn']:,} "
                f"({out['wet_pct']}% wet, owned land only)")
    if action == "suggestions":
        lines = ["💡 Suggestions — author private, bounty "
                 "₦5,000 on adoption (5 votes)"]
        lines += [f"• {r['item']} [{r['status']}] "
                  f"{r['votes']} votes: {r['text']}"
                  for r in out["rows"]]
        return "\n".join(lines)
    if action == "rebalance":
        return (f"⚖️ Fair Scales — inflation index "
                 f"{out['inflation_index']} (target 1.0, drift "
                 f"{out['drift_pct']}%) · allocation "
                 f"{out['allocation_pct']}\n"
                 "Bounded move, future prices only, no "
                 "confiscation")
    if action == "depot":
        return (f"\U0001f3ed Depot \u20a6{out['depot_ngn']:,.2f} "
                f"· {out['item_units']} item units · cap "
                f"\u20a6{out['caps']['cash_cap_ngn']:,} · "
                "raidable, withdraw fee "
                f"{out['caps']['withdraw_fee_pct']}%")
    if action == "nuke":
        o = out.get("outcome", {})
        return ("🛡 Nuke blocked by " + str(o.get("by"))
                if o.get("blocked") else
                f"☢️ Hit! Wallet -₦{o.get('wallet_loss_ngn', 0):,.0f}, "
                f"bank -₦{o.get('bank_loss_ngn', 0):,.0f}, insurance "
                f"+₦{o.get('insurance_payout_ngn', 0):,.0f}, "
                "target in ICU 🏥")
    if action == "benchmark":
        lines = [f"\U0001f3c1 Devon Surpass Bench "
                 f"{out['exact_fraction']} (fixture, not live)"]
        lines += [("✅ " if s["pass"] else "❌ ") + s["scenario"]
                  for s in out["scenarios"]]
        lines.append(out["claim"])
        return "\n".join(lines)
    if action == "parity":
        lines = [f"\U0001f5fa Devon Living Atlas parity "
                 f"{out['distinct_canonical_ids']}/"
                 f"{out['reference_total']} canonical, "
                 f"catalog {out['catalog_counts']['total']} vs "
                 f"floor {out['reference_catalog_floor']}"]
        lines += [f"• {r['reference']} → {r['devon_name']} "
                  f"[{r['status']}]" for r in out["rows"]]
        return "\n".join(lines)
    if action == "help":
        return ("🆘 Devon Living Economy — just say it plain:\n"
                "• 'my balance' · 'shop' · 'market' · 'catalog btc'\n"
                "• 'quick buy bunker' · 'long btc 50000 5x'\n"
                "• 'units' · 'trainall soldier' · "
                "'hireall bodyguard'\n"
                "• 'armoury' · 'vehicles' · 'movement' · "
                "'awakening' · 'captives'\n"
                "• 'rewards' · 'daily' · 'hunt' · 'business' · "
                "'decorations' · 'tools' · 'petroleum'\n"
                "• 'buy land in ghana' · 'my portfolio' · "
                "'history'\n"
                f"Catalog: {out['catalog_counts']['total']} entries "
                "(play ₦, not real money)")
    if action == "catalog":
        return "\n".join(
            [f"📚 Catalog {out['total']} (page {out['page']})"]
            + [f"• {r['kind']}: {r['symbol']}"
               for r in out["rows"]])
    if action == "leaderboard":
        return "\n".join(["🏆 Leaderboard"] + [
            f"• {r['player']}: ₦{r['equity_ngn']:,.0f}"
            for r in out["rows"]])
    if action == "land":
        return "\n".join(["🌍 Land"] + [
            f"• {r['country']}: ₦{r['price_ngn']:,} "
            f"rent ₦{r['rent_ngn_day']:,}/day"
            for r in out["countries"]])
    if action == "quotes":
        lines = [f"📈 Bulk quotes {out['ok_count']}/"
                 f"{out['requested']} live"]
        for q in out["quotes"]:
            lines.append(
                f"• {q['symbol']}: {q['price']:,} {q['unit']} "
                f"({q['provider']})" if q.get("ok")
                else f"• {q['symbol']}: rung down")
        return "\n".join(lines)
    if action in ("season", "season_board"):
        lines = [f"🏁 Season {out['season_id']} "
                 f"({out['starts_at'][:10]} → "
                 f"{out['ends_at'][:10]})"]
        lines += [f"• {r['player']}: {r['points']} pts"
                  for r in out.get("rows", [])]
        return "\n".join(lines)
    if action in ("clans", "clan_board"):
        return "\n".join(["🛡 Clans"] + [
            f"• {r['clan']}: {r['member_count']} members, "
            f"treasury ₦{r['treasury_ngn']:,.0f}, "
            f"{r['season_points']} pts" for r in out["rows"]])
    if action == "clan":
        return (f"🛡 {out['clan']} — {out['member_count']} "
                f"members, treasury ₦{out['treasury_ngn']:,.0f}, "
                f"{out['season_points']} season pts\n"
                + ", ".join(out["members"]))
    if action in ("wars", "war_board"):
        key = "rows"
        lines = ["⚔️ Clan wars" if action == "wars"
                 else "⚔️ War board"]
        for r in out[key]:
            lines.append(
                f"• {r['attacker']} vs {r['defender']}: "
                f"{r['status']} {r['scores']} stake "
                f"₦{r['stake_ngn_each']:,.0f} each"
                if action == "wars" else
                f"• {r['clan']}: {r['wins']}W/{r['losses']}L/"
                f"{r['draws']}D = {r['war_points']} pts")
        return "\n".join(lines)
    if action == "war" or out.get("war"):
        w = out.get("war") or out
        return (f"⚔️ {w['attacker']} vs {w['defender']} — "
                f"{w['status']}, scores {w['scores']}, pot "
                f"₦{w['pot_ngn']:,.0f}"
                + (f", winner {w['winner']}"
                   if w.get("winner") else ""))
    if action in ("alliances", "alliance_board"):
        return "\n".join(["🤝 Alliances"] + [
            f"• {r['alliance']}: {r['clan_count']} clans, "
            f"{r['members']} members, vault "
            f"₦{r['vault_ngn']:,.0f}, {r['tier']} "
            f"{r['rating']}" for r in out["rows"]])
    if action == "alliance" or out.get("alliance_state"):
        a = out.get("alliance_state") or out
        return (f"🤝 {a['alliance']} — {a['clan_count']} "
                f"clans ({', '.join(a['clans'])}), vault "
                f"₦{a['vault_ngn']:,.0f}, {a['tier']} "
                f"{a['rating']}")
    if action == "tournaments":
        return "\n".join(["🏆 Tournaments"] + [
            f"• {r['tourney_id']} {r['name']}: {r['status']} "
            f"{len(r['entrants'])}/{r['size']} pot "
            f"₦{r['pot_ngn']:,.0f}" for r in out["rows"]])
    if action == "tournament" or out.get("tournament"):
        t = out.get("tournament") or out
        lines = [f"🏆 {t['name']} ({t['tourney_id']}) — "
                 f"{t['status']}, pot ₦{t['pot_ngn']:,.0f}"]
        lines += [f"• {m['a']} vs {m['b']}: {m['scores']}"
                  + (f" → {m['winner']}" if m["winner"]
                     else "") for m in t["matches"]]
        if t.get("winner"):
            lines.append(f"👑 Winner: {t['winner']} "
                         f"₦{t.get('payout_ngn') or 0:,.0f}")
        return "\n".join(lines)
    if action in ("ranked_board", "ranked"):
        if out.get("rows") is not None:
            def _safe_row(r, name_f):
                r = r if type(r) is dict else {}
                name = r.get(name_f)
                tier = r.get("tier")
                rating = r.get("rating")
                return (name if type(name) is str
                        else "(corrupt name)",
                        tier if type(tier) is str else "?",
                        rating if _finite_num(rating)
                        else "?")
            lines = ["🎖 Ranked"]
            if out.get("page_beyond_end") and \
                    not out.get("rows"):
                lines.append(
                    "• player page beyond end — named, "
                    "not clamped")
            _prows = out["rows"] if type(
                out["rows"]) in (list, tuple) else []
            for r in _prows[:50]:
                _n, _t, _rt = _safe_row(r, "player")
                _w = r.get("wins") if type(r) is dict \
                    else None
                _l = r.get("losses") if type(r) is dict \
                    else None
                _d = r.get("draws") if type(r) is dict \
                    else None
                lines.append(
                    f"• {_n}: {_t} {_rt} ("
                    f"{_w if _finite_num(_w) else '?'}W/"
                    f"{_l if _finite_num(_l) else '?'}L/"
                    f"{_d if _finite_num(_d) else '?'}D)")
            if out.get("clan_rows") is not None:
                _crows = out["clan_rows"] if type(
                    out["clan_rows"]) in (list, tuple) \
                    else []
                _ct = out.get("clan_rows_total")
                _cs = out.get("clan_rows_shown")
                _cp = out.get("clan_rows_page")
                _cg = out.get("clan_rows_pages")
                lines.append(
                    "🏰 Clans ("
                    f"{_cs if _finite_num(_cs) else len(_crows)}"
                    f"/{_ct if _finite_num(_ct) else '?'}"
                    + (f", page {_cp}/{_cg}"
                       if _finite_num(_cp)
                       and _finite_num(_cg) else "")
                    + ")")
                if out.get("clan_rows_page_beyond_end"):
                    lines.append(
                        "• clan page beyond end — named, "
                        "not clamped")
                for r in _crows[:50]:
                    _n, _t, _rt = _safe_row(r, "clan")
                    _tw = r.get("tourney_wins") \
                        if type(r) is dict else None
                    lines.append(
                        f"• {_n}: {_t} {_rt} ("
                        f"{_tw if _finite_num(_tw) else '?'}"
                        " tourney wins)")
                _cns = out.get("clan_rows_not_shown")
                if _finite_num(_cns) and _cns > 0:
                    lines.append(
                        f"↪ {_cns} clans not shown — "
                        "'ranked_board page="
                        f"{int(_cp) + 1 if _finite_num(_cp) else 2}"
                        " limit="
                        f"{int(out['clan_rows_limit']) if _finite_num(out.get('clan_rows_limit')) else 20}"
                        "'")
            return "\n".join(lines)
        return (f"🎖 {out['player']}: {out['tier']} "
                f"{out['rating']} rank #{out['rank']}")
    if action == "duels" or out.get("duel"):
        if out.get("duel"):
            d = out["duel"]
            return (f"⚔️ Duel {d['challenger']} vs "
                    f"{d['opponent']} — {d['status']}, "
                    f"scores {d['scores']}, pot "
                    f"₦{d['pot_ngn']:,.0f}"
                    + (f", winner {d['winner']}"
                       if d.get("winner") else ""))
        return "\n".join(["⚔️ Duels"] + [
            f"• {r['challenger']} vs {r['opponent']}: "
            f"{r['status']} {r['scores']}"
            for r in out["rows"]])
    if action == "quote":
        return (f"💱 {out.get('symbol')}: {out.get('price'):,} "
                f"{out.get('unit')} ({out.get('provider')}, "
                f"as of {out.get('as_of')})"
                if out.get("price") is not None else
                f"💱 {out.get('symbol')}: rung down — no price "
                "invented, try again shortly")
    if action == "positions":
        rows = out.get("positions") or []
        if not rows:
            return "📍 No open positions. Say 'long btc 50000 5x'."
        return "\n".join(["📍 Open positions"] + [
            f"• {r['symbol']} {r['direction']} {r['leverage']}x "
            f"entry {r['entry']:,} {r['unit']}, margin "
            f"₦{r['margin_ngn']:,.0f}, liquidation "
            f"{r['liquidation']:,}" for r in rows[:10]])
    if action == "history":
        rows = out.get("rows") or []
        if not rows:
            return "🧾 No history yet — your first move lands here."
        lines = ["🧾 History (newest first)"] + [
            f"• {r['action']} · {r['at'][:10]} · receipt "
            f"{r['hash'][:12]}" for r in rows[:10]]
        if out.get("has_more"):
            lines.append("↪ More: 'history page="
                         f"{int(out.get('page', 1)) + 1} limit="
                         f"{int(out.get('limit', 20))} query="
                         f"{out.get('query', '')}'")
        return "\n".join(lines)
    if action == "portfolio":
        held = out.get("holdings") or {}
        lines = [f"🎒 Portfolio — cash ₦{out.get('cash_ngn', 0):,.2f}"]
        lines += [f"• {sym}: {v.get('units')} units"
                  for sym, v in sorted(held.items())[:10]] \
            or ["• No holdings yet — say 'market' to browse."]
        lines.append(f"Positions: {len(out.get('positions') or [])}"
                     f" · Land: {len(out.get('land') or [])} plots")
        return "\n".join(lines)
    if action == "tap":
        if out.get("state") == "expired":
            return ("⌛ That card expired — nothing was charged. "
                    "Here is the current version; tap fresh.")
        if out.get("state") == "dm_only":
            return "🔒 Private — that result goes to your DM."
        inner = out.get("result") or {}
        return format_septorch_query(inner) if inner else \
            "✅ Done."
    if action == "status":
        return ("🌍 Devon Living Economy is live (play ₦).\n"
                "Say 'my balance', 'shop', 'market' or "
                "'devon help'.")
    if out.get("receipt_hash"):
        head = ("✅ Already done — same receipt, not charged "
                "twice." if out.get("deduped")
                else f"✅ {action} done.")
        bits = [head]
        if out.get("wallet_ngn") is not None:
            bits.append(f"Wallet ₦{out['wallet_ngn']:,.2f}")
        if out.get("item"):
            bits.append(str(out["item"]))
        if out.get("price_ngn") is not None:
            bits.append(f"₦{out['price_ngn']:,.0f}")
        bits.append(f"receipt {out['receipt_hash'][:12]}")
        return " · ".join(bits) + "\n↪ 'balance' or 'history'"
    return ("🌍 Devon Living Economy — say 'my balance', "
            "'shop', 'market' or 'devon help'.")


def _redact_render(text):
    """Rendered text twin of the dict boundary: same
    secret redaction, control/format chars stripped
    (no fake-line injection), output capped named."""
    text = _redact_secret_text(text)
    text = "".join(c for c in text if c in "\n\t" or
                   unicodedata.category(c) not in
                   ("Cc", "Cf"))
    if len(text) > 16000:
        text = text[:16000] + "\n\u21aa render truncated \u2014 named"
    return text


def format_septorch_query(out: dict[str, Any]) -> str:
    """Public renderer: total.  Junk-typed fields (non-str,
    NaN, nested, lying subclasses) render a named safe
    refusal instead of crashing; secret-shaped values are
    redacted, never echoed."""
    if type(out) is not dict:
        return ("⚠️ That result could not be rendered "
                "safely — render_refused, nothing charged.")
    def _clean(v, depth=0):
        if depth > 8:
            return None
        if type(v) is str:
            return "".join(
                c if unicodedata.category(c) not in
                ("Cc", "Cf") else " "
                for c in v[:4000])
        if type(v) is dict:
            return {_clean(k, depth + 1)
                    if type(k) is str else k:
                    _clean(x, depth + 1)
                    for k, x in list(v.items())[:256]}
        if type(v) in (list, tuple):
            return [_clean(x, depth + 1)
                    for x in v[:256]]
        return v
    try:
        text = _format_septorch_query_inner(_clean(out))
    except Exception:
        return ("⚠️ That result could not be rendered "
                "safely — render_refused, nothing charged.")
    if type(text) is not str:
        return ("⚠️ That result could not be rendered "
                "safely — render_refused, nothing charged.")
    return _redact_render(text)


def register(registry: Any) -> None:
    _bind_shared_registry()
    from ..core.policy import Capability

    @registry.register(
        "septorch",
        description=(
            "Devon's native WhatsApp economy game, "
            "stronger: NGN wallet/bank/safe, crypto/forex/stocks "
            "spot + up to 5x leverage (live named rungs, down is "
            "named, USDT labelled), CBN policy rate + Nigeria CPI "
            "inflation shop with quick-buy, state tickets, land "
            "across countries with rent, nuke/insurance/bunker/ICU "
            "war loop, hash-chained ledger, op-id dedupe. Play NGN "
            "only, real_money=False on every receipt. Plain words: "
            "'my balance', 'shop', 'quick buy bunker', "
            "'long btc 50000 5x', 'buy land in ghana', "
            "'nuke <player>'. NGX listed names in NGN, bulk "
            "quotes one fetch per provider group, 30-day seasons "
            "with points/archive/claim, clans with treasury and "
            "roles, clan wars escrowed matched-stake strikes vs "
            "shield/bunker winner pot minus burn, alliances of clans "
            "with vault and no friendly war, seeded clan "
            "tournaments 4/8/16 escrowed entry, ranked Elo "
            "duels + queue with tiers Bronze..God and clan "
            "rating from wars/tournaments. Living-economy "
            "parity matrix with Devon creative names (distinct "
            "canonical ids, alias inflation refused, denominator "
            "hash-pinned) + fixture benchmark proving exactly-once "
            "replay/conflict/concurrency, conservation and ledger "
            "tamper detection (fixture, not live, gating not "
            "authorized); UX cards on every result (ack-first "
            "feedback, surface-capped actor-bound expiring "
            "buttons, scoped quote context, tap revalidates "
            "server-side exactly-once, group-private DM-only); "
            "Wave15 assassins (loot below cost, shield/bunker/bodyguard "
            "counterplay, cooldown+target immunity+new-player "
            "grace, silent DM) + depot (capped raidable stash, "
            "withdraw fee sink, stored items unusable); "
            "many shops/categories browse (17 shops: 12 living-"
            "market category shops + crypto/forex/stocks/NGX "
            "exchanges + land, covering all 659 catalog "
            "entries distinct canonical ids, strict "
            "pagination/search/sort refused-not-clamped, "
            "market price live-rung quote-first never "
            "invented, public rows no balance/held leak); "
            "Muster Yard train/hire bulk units "
            "(trainall/hireall max qty+unit+total quote "
            "confirm, fill-cap button, atomic no partial); "
            "Wave15 armoury (mech troopers in Muster Yard, "
            "10 functional vehicles speed/armor, special "
            "awakening sequential army-gated, movement "
            "between land countries fare/time by vehicle+"
            "awakening, kidnapping/ransom same-country "
            "received-below-cost silent DM, connected "
            "discovery buttons armoury/vehicles/movement/"
            "awakening/captives); "
            "tickets batch: reward suggestions compass + "
            "player suggestions (author private, bounty on "
            "adoption), retroactive decoration honour wall "
            "(bound zero-cash once), seeded hunt zones "
            "(ordinal-bound no reroll, cooldown+net cap), "
            "business enterprise (aggregate income cap, tax "
            "sink, 3-day accrual), daily dawn (Africa/Lagos "
            "period, streak capped), forge upgrade ladder "
            "(geometric cost, additive capped bonuses), fair "
            "scales rebalance (bounded index move, no "
            "confiscation), tools stacking (diminishing "
            "additive category cap), living oilfield "
            "petroleum ecosystem (seeded play price named, "
            "finite reserves, env fee, ecosystem health); "
            "combined faucet cap 75k/24h queues excess named; "
            "op_id payload fingerprint, conflict "
            "refused, interprocess flock. Actions: " + ", ".join(SEPTORCH_ACTIONS)),
        capability=Capability.SOCIAL_PLAY,
        action_capabilities={
            "market": Capability.NET_OUT, "quote": Capability.NET_OUT,
            "quotes": Capability.NET_OUT,
            "season": Capability.DB_READ,
            "season_board": Capability.DB_READ,
            "clans": Capability.DB_READ,
            "clan": Capability.DB_READ,
            "clan_board": Capability.DB_READ,
            "wars": Capability.DB_READ,
            "war": Capability.DB_READ,
            "war_board": Capability.DB_READ,
            "alliances": Capability.DB_READ,
            "alliance": Capability.DB_READ,
            "alliance_board": Capability.DB_READ,
            "tournaments": Capability.DB_READ,
            "tournament": Capability.DB_READ,
            "ranked_board": Capability.DB_READ,
            "ranked": Capability.DB_READ,
            "duels": Capability.DB_READ,
            "cbn": Capability.NET_OUT, "inflation": Capability.NET_OUT,
            "settings": Capability.DB_READ,
            "settings_set": Capability.MEM_WRITE,
            "state": Capability.DB_READ, "balance": Capability.DB_READ,
            "leaderboard": Capability.DB_READ,
            "verify": Capability.VERIFY_RUN,
            "help": Capability.DB_READ,
            "catalog": Capability.DB_READ,
            "history": Capability.DB_READ,
            "portfolio": Capability.DB_READ,
            "parity": Capability.DB_READ,
            "benchmark": Capability.VERIFY_RUN,
            "assassins": Capability.DB_READ,
            "shops": Capability.DB_READ,
            "browse": Capability.DB_READ,
            "depot": Capability.DB_READ,
            "units": Capability.DB_READ,
            "unit_quote": Capability.DB_READ,
            "armoury": Capability.DB_READ,
            "vehicles": Capability.DB_READ,
            "awakening": Capability.DB_READ,
            "movement": Capability.DB_READ,
            "captives": Capability.DB_READ,
            "rewards": Capability.DB_READ,
            "suggestions": Capability.DB_READ,
            "decorations": Capability.DB_READ,
            "hunt": Capability.DB_READ,
            "business": Capability.DB_READ,
            "daily": Capability.DB_READ,
            "upgrades": Capability.DB_READ,
            "tools": Capability.DB_READ,
            "petroleum": Capability.DB_READ,
            "rebalance": Capability.DB_READ,
            "link_status": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "game.player", "game.amount"],
            "outputs": ["game.state", "game.quote", "game.receipt"],
            "cost": ["play-ngn", "network"],
            "latency": ["network", "local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(SEPTORCH_ACTIONS),
            "player": "str — whose Devon economy",
            "target": "str — transfer/nuke target",
            "symbol": "str — BTC|ETH|SOL|BNB|USDNGN|AAPL|...",
            "amount": "number — NGN amount / leverage margin",
            "qty": "number — spot units",
            "leverage": "number — 1..5, above refused",
            "item": "str — shop slug / position id",
            "country": "str — land country slug",
            "op_id": "str — idempotency key, retry dedupes",
            "actor": "str — platform:sender, must match player on writes",
            "query": "str — catalog/market/shop search",
            "page": "int — 1..10000, beyond-end refused "
                    "not clamped",
            "limit": "int — 1..50, refused not clamped",
            "kind": "str — shop/category/department: defense|health|food|energy|transport|business|tech|luxury|tools|war|services|collectibles|crypto|forex|stock|ngx|land|living|exchange",
            "sort": "str — browse sort name|price_asc|price_desc|category",
            "symbols": "str — bulk quotes BTC,ETH,USDNGN,DANGCEM "
                       "(cap 50, refused not truncated)",
            "clan": "str — clan/alliance name for clan_*/war_*/"
                       "alliance_*",
            "hours": "number — war/duel duration or tourney reg "
                     "1..72, refused outside",
            "setting": "str — unified setting key",
            "value": "bool|str — on/off/reset for settings_set",
            "fill_slots": "int — cap-fill confirm quantity",
            "surface": "str — whatsapp|telegram|plain",
            "scope": "str — dm|group",
        },
        examples=["my balance", "shops", "browse war",
                  "quick buy bunker",
                  "long btc 50000 5x", "buy land in ghana",
                  "trainall soldier", "hireall bodyguard",
                  "armoury", "vehicles", "movement",
                  "devon benchmark", "devon parity",
                  "rewards", "daily", "hunt", "business",
                  "decorations", "tools", "petroleum", "link_status", "ux_plan"],
    )
    def septorch_tool(action: str = "status", player: str = "",
                      target: str = "", symbol: str = "",
                      amount: float = 0, qty: float = 0,
                      leverage: float = 1, item: str = "",
                      country: str = "", op_id: str = "", actor: str = "",
                      query: str = "", page: int = 1,
                      limit: int = 20, kind: str = "",
                      symbols: str = "", clan: str = "",
                      hours: float = 24, sort: str = "name",
                      setting: str = "", value: Any = None,
                      fill_slots: int = 0,
                      surface: str = "whatsapp",
                      scope: str = "dm",
                      quote: Any = None,
                      ) -> dict[str, Any]:
        # Host sender binding: when a gateway-verified turn is
        # live, player/actor come from the host, never from the
        # caller. Public reads stay public; everything
        # player-bound refuses a mismatched claim by name.
        _public = {"status", "help", "catalog", "shops", "browse",
                   "parity", "benchmark", "market", "quote",
                   "quotes", "cbn", "inflation", "leaderboard",
                   "season_board", "clan_board", "wars",
                   "war_board", "alliances", "alliance_board",
                   "tournaments", "ranked_board", "verify"}
        _host = registry.host_identity()
        if _host is not None and str(action or "").strip().lower() \
                not in _public:
            player, _err, _host = registry.bind_host_identity(player)
            if _err is not None:
                return {**_err, "action": _redact_secret_text(str(action)),
                        "real_money": False}
            if actor:
                _bound_actor, _err, _ = \
                    registry.bind_host_identity(actor)
                if _err is not None:
                    return {**_err, "action": _redact_secret_text(str(action)),
                            "real_money": False}
            actor = _host["actor"]
            if _host["chat_kind"] == "group":
                scope = "group"
            if _host["platform"] in ("whatsapp", "telegram"):
                surface = _host["platform"]
            if not op_id and _host["message_id"] and \
                    septorch_is_write(action) and \
                    str(action).strip().lower() not in \
                    ("tap", "ux_tap_host"):
                # Redelivery replay: op_id binds host message +
                # exact payload, so an identical retry dedupes
                # and a different call in the same turn does not
                # collide.
                _fp = json.dumps(
                    [action, target, symbol, amount, qty, leverage,
                     item, country, clan, hours, setting,
                     str(value), fill_slots, query, kind],
                    sort_keys=True, default=str)
                op_id = "host:" + hashlib.sha256(
                    (_host["actor"] + "|" + _host["message_id"]
                     + "|" + _fp).encode()).hexdigest()[:32]
        return septorch_query(
                        action=action, player=player, target=target,
                        symbol=symbol, amount=amount, qty=qty,
                        leverage=leverage, item=item, country=country, op_id=op_id, actor=actor,
                        query=query, page=page, limit=limit,
                        kind=kind, symbols=symbols, clan=clan, hours=hours,
                        sort=sort, setting=setting, value=value,
                        fill_slots=fill_slots, surface=surface,
                        scope=scope, quote=quote)
