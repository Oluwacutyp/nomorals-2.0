"""Arena Life Sim department: a complete life-sim living world
(wave 32, builder F).

Needs bars, jobs/degrees, gigs, buy-and-resell markets, rented
homes with furniture, player businesses, transport companies, a
bank with savings/bonds under a central bank, daily hustle
missions with streaks, gem hunts, and a governor whose wage laws
bend everyone's pay — never shallow or global: no hardcoded
city/catalogue/prices for every group, no flat wages, no money
minted from nowhere on a tap, no redelivered tap paying twice,
no staff/till/price as decoration, and no governor who is a
title with no law behind it.

On Devon's standing terms:

* **Generated per tenant, never hardcoded to one city.**  The
  world (districts from the tenant's configured regions, goods,
  gig flavour, business/transport company names, footfall, base
  prices, home ladder jitter) is generated deterministically from
  (tenant, preset, regions, theme): a Lagos tenant lives a Lagos
  life, a London/Tokyo/fantasy tenant lives theirs over the same
  engine, and two rooms never share a catalogue or a price.
* **Needs are a system, not four bars.**  Energy/hygiene/fun/
  fitness decay with elapsed tenant time (home comfort and
  furniture bend decay and recovery), actions restore them at a
  cost, and the resulting mood/performance multiplier bends wages,
  gig pay, study and business service — a wrecked citizen earns
  like one until they sleep/shower/eat/train.
* **One conserved money supply, on the canonical ledger
  (wave 34).**  Bound to the arena's ``GroupEconomy`` — the only
  production construction (tick_hooks + department hub) — Lagos
  Life keeps NO standalone purse: tenant state carries no
  ``accounts``/``minted`` balances at all.  Member cash *is* the
  canonical wallet, savings *is* the canonical bank vault
  (``bank:<member>``), and every system/till/escrow account is a
  named ``lagos:*`` account in the same ledger.  Every wage,
  rent, tuition, fare, till, bond and gem movement is a paired
  debit/credit leg pair in that ledger, so a Lagos operation
  never changes the group's total supply.  The only issuance is
  the world float, seeded exactly once per tenant into the
  ``lagos:*`` system accounts under deterministic seed op ids
  (or, for a pre-binding snapshot, the legacy purse migrated
  account-by-account under deterministic migration op ids — the
  purse is then dropped, never double-counted).
  :meth:`LifeSim.conservation` proves it from the canonical
  ledger itself: seed total, every transfer op paired net-zero,
  no negative ``lagos:*`` account, no purse in state.  Unbound
  construction keeps the internal conserved mirror purely so
  the department stands alone in tests, exactly like
  quests/careers; no arena surface constructs it unbound.
* **Exactly-once everything.**  Every mutation is receipt-
  idempotent under ``op_id`` (replay returns the original result,
  ``duplicate=True``; reuse for another member/action/args is an
  ``op_id_conflict``), refusals roll back wholesale, and the
  daily tick is day-bucketed in the tenant's timezone so a
  duplicate scheduler firing re-pays no rent/interest/wages.
  Bound money legs are staged during the operation and committed
  only on success (a refusal commits nothing), each under a
  deterministic ledger op id derived from the caller's ``op_id``
  — or, for tick settlement, from the settled tenant-local day,
  so a retry under a new tick slot still cannot re-pay a day.
  A leg already in the ledger is never re-applied, so a crash
  between ledger commit and snapshot persist replays safely:
  money moves exactly once even when the receipt was lost.
  Bound money movement without an ``op_id`` is refused
  (``op_id_required``), the tick_hooks binding discipline.
* **Politics with teeth.**  Governor and central-bank governor
  are elected offices with terms; the governor enacts minimum-
  wage law inside a band (citizens can referendum it down, and
  out-of-band changes need a passed law), the central-bank
  governor sets the policy rate that prices savings interest and
  new bond yields.  Wage law floors career pay, gig pay and staff
  wages; the policy rate is read by the bank on every tick.
* **Buttons + intents.**  Declared ``arena_life_*`` intents and a
  menu tree rendered through the existing WA/TG/numbered model;
  :meth:`LifeSim.dispatch` routes an intent (or a numbered/
  button reply via the menu payload) to the same code a command
  would call.  Surface parity is structural.

Fake/simulated surfaces only: tenant/member ids and injected
clocks.  No network, no platform assumptions, opaque member ids.
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import threading
import time
from typing import Any

from ..community.group_economy import canonical_member_key
from ..community.tenancy import tenant_id_of
from .clock import local_date
from .config import resolve_config
from .menus import Menu, MenuAction
from .quests import Refuse, menu_payloads

__all__ = [
    "DEFAULT_LIFE_POLICY", "resolve_life_policy",
    "LIFE_SIM_INTENTS", "NEED_ACTIONS", "SKILLS", "DEGREES",
    "CAREER_TRACKS", "HOME_LADDER", "FURNITURE", "BUSINESS_TYPES",
    "VEHICLE_TYPES", "GEM_RARITIES",
    "generate_life_world", "skill_level", "LifeSim",
    "SYSTEM_ACCOUNTS", "life_canonical_account",
]

#: Named system accounts of the life world.  Bound, each lives in
#: the canonical ledger as ``lagos:<name>``; the world float is
#: seeded across them exactly once per tenant.
SYSTEM_ACCOUNTS = ("treasury", "central_bank", "employer",
                   "market_float", "npc_customers", "landlord",
                   "university")
_FLOAT_SPLIT = {"treasury": 25, "central_bank": 20, "employer": 20,
                "market_float": 10, "npc_customers": 15,
                "landlord": 5, "university": 5}


def life_canonical_account(account: str) -> str:
    """Map a Lagos logical account onto its canonical-ledger
    member: cash -> the member's wallet, savings -> their bank
    vault, everything else (system, tills, escrows) -> a named
    ``lagos:*`` account in the same ledger."""
    account = str(account)
    if account.startswith("member:") and account.endswith(":cash"):
        return account[len("member:"):-len(":cash")]
    if account.startswith("member:") and \
            account.endswith(":savings"):
        return "bank:" + account[len("member:"):-len(":savings")]
    return f"lagos:{account}"


def _tenant_hash(tenant: str) -> str:
    return hashlib.sha256(str(tenant).encode()).hexdigest()[:12]

DEFAULT_LIFE_POLICY: dict[str, Any] = {
    "starting_grant": 2000,
    "world_float": 24_000_000,
    "wage_tax_pct": 5,
    "min_wage_default": 60,
    "min_wage_band": [30, 400],
    "policy_rate_default_pct": 8.0,
    "policy_rate_band_pct": [0.0, 30.0],
    "savings_spread_pct": 2.0,
    "bond_premium_pct": 3.0,
    "bond_early_penalty_pct": 10,
    "market_spread_pct": 3,
    "max_gigs_per_day": 3,
    "max_digs_per_day": 5,
    "rent_grace_days": 3,
    "election_hours": 24,
    "term_days": 30,
    "referendum_quorum_pct": 20,
}

LIFE_SIM_INTENTS: tuple[dict[str, Any], ...] = tuple(
    {"name": f"arena_life_{name}", "aliases": list(aliases),
     "args": args, "phase": "any", "menu": "life_menu",
     "blurb": blurb}
    for name, aliases, args, blurb in (
        ("", ("life", "lifesim"), "", "Life Sim home: needs, cash, home, missions"),
        ("needs", ("needs",), "[sleep|eat|shower|party|gym|stroll|clinic]",
         "Needs bars and care actions"),
        ("career", ("lifecareer",), "[apply <track>|work|promote]",
         "Career tracks, shifts, promotion"),
        ("study", ("study",), "[train <skill>|enroll <degree>|study]",
         "Skills and degrees"),
        ("gigs", ("gigs",), "[do <id>|post <pay> <title>|take <id>]",
         "Daily gig board + player-posted gigs"),
        ("market", ("lifemarket",), "[buy|sell <good> <qty>]",
         "Buy-and-resell market"),
        ("home", ("lifehome",), "[move <tier>|rent|furniture <id>|repair]",
         "Homes, rent ladder, furniture, repairs"),
        ("business", ("business",),
         "[found <type>|hire|price <x>|stock <n>|serve|collect]",
         "Your business: staff, prices, till"),
        ("transport", ("transport",), "[ride <district>|found|fare <n>|collect]",
         "Transport companies and rides"),
        ("bank", ("lifebank",), "[deposit|withdraw <n>|bond <n> <days>|redeem <id>]",
         "Savings, bonds, central bank"),
        ("missions", ("hustle_missions",), "[claim]",
         "Daily hustle missions and streak"),
        ("gems", ("gemhunt",), "[dig <district>|sell <rarity>|set]",
         "Gem hunt"),
        ("politics", ("lifepolitics",),
         "[nominate|vote|wage <n>|rate <pct>|law ...]",
         "Governor wage laws, central-bank politics"),
    ))
# Fix the home intent name (arena_life, not arena_life_).
LIFE_SIM_INTENTS = (
    {**LIFE_SIM_INTENTS[0], "name": "arena_life"},
) + LIFE_SIM_INTENTS[1:]

SKILLS = ("coding", "sales", "driving", "care", "finance",
          "craft", "cooking", "fitness")
DEGREES: dict[str, dict[str, Any]] = {
    "diploma": {"title": "Diploma", "sessions": 4, "tuition": 600,
                "level": 1},
    "degree": {"title": "Degree", "sessions": 10, "tuition": 2500,
               "level": 2},
    "masters": {"title": "Masters", "sessions": 16, "tuition": 6000,
                "level": 3},
}
# track -> skill, degree field flavour, rank titles + base wages.
CAREER_TRACKS: dict[str, dict[str, Any]] = {
    "tech": {"skill": "coding", "titles": (
        "Junior Dev", "Developer", "Senior Dev", "Tech Lead",
        "Engineering Director"), "wages": (90, 160, 280, 450, 750)},
    "trade": {"skill": "sales", "titles": (
        "Market Runner", "Trader", "Wholesaler", "Distributor",
        "Trade Baron"), "wages": (80, 140, 240, 400, 700)},
    "health": {"skill": "care", "titles": (
        "Orderly", "Nurse", "Senior Nurse", "Clinic Manager",
        "Hospital Director"), "wages": (85, 150, 260, 430, 720)},
    "finance": {"skill": "finance", "titles": (
        "Bank Clerk", "Teller", "Loan Officer", "Branch Manager",
        "Bank Director"), "wages": (95, 170, 300, 480, 800)},
    "transport": {"skill": "driving", "titles": (
        "Conductor", "Driver", "Senior Driver", "Fleet Manager",
        "Transport Chief"), "wages": (80, 145, 250, 410, 680)},
    "craft": {"skill": "craft", "titles": (
        "Apprentice", "Artisan", "Master Artisan", "Workshop Lead",
        "Guild Master"), "wages": (75, 135, 235, 390, 660)},
    "food": {"skill": "cooking", "titles": (
        "Kitchen Hand", "Cook", "Head Cook", "Chef",
        "Restaurant Director"), "wages": (75, 140, 245, 405, 690)},
    "public": {"skill": "sales", "titles": (
        "Clerk", "Officer", "Senior Officer", "Permanent Secretary",
        "Director General"), "wages": (85, 145, 255, 440, 760)},
}
_RANK_REQ = (  # shifts, skill level, degree level per rank
    (0, 0, 0), (5, 2, 0), (15, 4, 1), (35, 6, 2), (70, 8, 3))

HOME_LADDER: tuple[dict[str, Any], ...] = (
    {"id": "street", "title": "Street Corner", "rent": 0,
     "deposit": 0, "comfort": 0, "storage": 20},
    {"id": "bunk", "title": "Shared Bunk", "rent": 15,
     "deposit": 30, "comfort": 1, "storage": 40},
    {"id": "room", "title": "Single Room", "rent": 40,
     "deposit": 120, "comfort": 2, "storage": 80},
    {"id": "flat", "title": "Flat", "rent": 110, "deposit": 400,
     "comfort": 3, "storage": 160},
    {"id": "duplex", "title": "Duplex", "rent": 260,
     "deposit": 1000, "comfort": 4, "storage": 320},
    {"id": "penthouse", "title": "Penthouse", "rent": 550,
     "deposit": 2500, "comfort": 5, "storage": 640},
    {"id": "mansion", "title": "Mansion", "rent": 1200,
     "deposit": 6000, "comfort": 6, "storage": 1280},
)
FURNITURE: dict[str, dict[str, Any]] = {
    "bed": {"title": "Proper Bed", "price": 300, "need": "energy",
            "boost": 25},
    "shower": {"title": "Hot Shower", "price": 250,
               "need": "hygiene", "boost": 25},
    "tv": {"title": "Big TV", "price": 400, "need": "fun",
           "boost": 25},
    "gym_kit": {"title": "Home Gym Kit", "price": 450,
                "need": "fitness", "boost": 25},
    "fridge": {"title": "Fridge", "price": 350, "need": "energy",
               "boost": 12},
    "sofa": {"title": "Sofa", "price": 280, "need": "fun",
             "boost": 12},
    "desk": {"title": "Study Desk", "price": 320, "need": "study",
             "boost": 20},
    "generator": {"title": "Generator", "price": 900,
                  "need": "comfort", "boost": 1},
}
BUSINESS_TYPES: dict[str, dict[str, Any]] = {
    "food_stall": {"title": "Food Stall", "founding": 1500,
                   "unit_price": 45, "stock_cost": 18,
                   "staff_wage": 70, "skill": "cooking"},
    "salon": {"title": "Salon", "founding": 2000, "unit_price": 70,
              "stock_cost": 25, "staff_wage": 80, "skill": "care"},
    "repair_shop": {"title": "Repair Shop", "founding": 3000,
                    "unit_price": 120, "stock_cost": 50,
                    "staff_wage": 100, "skill": "craft"},
    "boutique": {"title": "Boutique", "founding": 3500,
                 "unit_price": 150, "stock_cost": 70,
                 "staff_wage": 90, "skill": "sales"},
    "cafe": {"title": "Cafe", "founding": 4000, "unit_price": 90,
             "stock_cost": 35, "staff_wage": 85, "skill": "cooking"},
    "logistics": {"title": "Logistics Depot", "founding": 6000,
                  "unit_price": 220, "stock_cost": 100,
                  "staff_wage": 120, "skill": "driving"},
}
VEHICLE_TYPES: dict[str, dict[str, Any]] = {
    "minibus": {"title": "Minibus", "price": 2500, "capacity": 14,
                "upkeep": 60},
    "bus": {"title": "Bus", "price": 6000, "capacity": 40,
            "upkeep": 140},
    "premium": {"title": "Premium Shuttle", "price": 9000,
                "capacity": 20, "upkeep": 180},
}
GEM_RARITIES: dict[str, dict[str, Any]] = {
    "quartz": {"value": 60, "chance": 0.45},
    "amethyst": {"value": 180, "chance": 0.25},
    "emerald": {"value": 500, "chance": 0.14},
    "ruby": {"value": 1200, "chance": 0.08},
    "diamond": {"value": 3000, "chance": 0.03},
}  # remaining 0.05 = empty hole

NEED_ACTIONS: dict[str, dict[str, Any]] = {
    "sleep": {"cost": 0, "effects": {"energy": 50, "hygiene": -5,
                                     "fun": -5}, "cooldown_h": 4},
    "eat": {"cost": 35, "effects": {"energy": 18, "fun": 6},
            "cooldown_h": 2},
    "shower": {"cost": 5, "effects": {"hygiene": 55},
               "cooldown_h": 2},
    "party": {"cost": 80, "effects": {"fun": 50, "energy": -15,
                                      "hygiene": -10},
              "cooldown_h": 6},
    "gym": {"cost": 30, "effects": {"fitness": 22, "energy": -12,
                                    "hygiene": -15},
            "cooldown_h": 6, "skill": "fitness"},
    "stroll": {"cost": 0, "effects": {"fun": 15, "fitness": 6,
                                      "energy": -5},
               "cooldown_h": 3},
    "clinic": {"cost": 200, "effects": {"energy": 25,
                                        "hygiene": 25, "fun": 10,
                                        "fitness": 10},
               "cooldown_h": 24},
}
_DECAY_PER_HOUR = {"energy": 3.0, "hygiene": 2.0, "fun": 2.5,
                   "fitness": 0.7}
_GOODS_POOL = (
    ("rice_bag", "Rice Bag", 90, True), ("phone_case", "Phone Case",
     60, False), ("sneakers", "Sneakers", 220, False),
    ("generator_fuel", "Generator Fuel", 140, True),
    ("ankara_fabric", "Ankara Fabric", 110, False),
    ("solar_lamp", "Solar Lamp", 160, False),
    ("hair_bundle", "Hair Bundle", 300, False),
    ("spice_crate", "Spice Crate", 80, True),
    ("headphones", "Headphones", 180, False),
    ("water_pack", "Water Pack", 40, True),
    ("laptop_battery", "Laptop Battery", 260, False),
    ("perfume", "Perfume", 200, False),
)
_GIG_POOL = (
    ("Deliver parcels across {district}", "driving", 12),
    ("Run a market stall shift in {district}", "sales", 10),
    ("Fix a neighbour's generator in {district}", "craft", 14),
    ("Cater a small party in {district}", "cooking", 14),
    ("Tutor kids in {district}", "coding", 10),
    ("Care for an elder in {district}", "care", 10),
    ("Balance a shop's books in {district}", "finance", 8),
    ("Coach a street workout in {district}", "fitness", 12),
    ("Queue at the passport office for someone", "sales", 6),
    ("Haul furniture across {district}", "fitness", 16),
)
_NAME_A = ("Eko", "Naija", "Golden", "Swift", "Unity", "Harbour",
           "Sunrise", "Metro", "Palm", "Crown", "Bridge", "Market")
_NAME_B = ("Express", "Ventures", "Lines", "Collective", "Works",
           "Partners", "Group", "Transit", "Trading", "Studio")


def resolve_life_policy(cfg: dict[str, Any] | None = None,
                        overrides: dict[str, Any] | None = None,
                        ) -> dict[str, Any]:
    policy = copy.deepcopy(DEFAULT_LIFE_POLICY)
    # Canonical key life_sim; the pre-rename key still reads
    # (tenant configs persisted before wave 49).
    _cfg = cfg or {}
    for source in (_cfg.get("life_sim", _cfg.get("lagos_life")),
                   overrides):
        if not source:
            continue
        if not isinstance(source, dict):
            raise ValueError("life_sim policy must be an object")
        for key, value in source.items():
            if key not in DEFAULT_LIFE_POLICY:
                raise ValueError(f"unknown life_sim policy key: {key}")
            policy[key] = copy.deepcopy(value)
    for key in ("starting_grant", "world_float", "wage_tax_pct",
                "min_wage_default", "bond_early_penalty_pct",
                "market_spread_pct", "max_gigs_per_day",
                "max_digs_per_day", "rent_grace_days",
                "election_hours", "term_days",
                "referendum_quorum_pct"):
        if not isinstance(policy[key], int) or policy[key] < 0:
            raise ValueError(f"life_sim policy {key} must be int >= 0")
    lo, hi = policy["min_wage_band"]
    if not (0 <= lo <= policy["min_wage_default"] <= hi):
        raise ValueError("min_wage_default outside min_wage_band")
    lo, hi = policy["policy_rate_band_pct"]
    if not (0 <= lo <= policy["policy_rate_default_pct"] <= hi):
        raise ValueError("policy_rate_default outside band")
    return policy


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(seed)


def skill_level(xp: int) -> int:
    return int(math.isqrt(max(0, int(xp)) // 10))


def generate_life_world(tenant: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """The tenant's generated life world: districts, goods, home
    ladder jitter, NPC transport companies, footfall.  Pure and
    deterministic in (tenant, preset, regions, theme)."""
    tenant = tenant_id_of(tenant)
    regions = [str(r) for r in (cfg.get("regions") or
                                ["North", "South"])]
    theme = cfg.get("theme") or {}
    # Seed tag is persisted world-gen input: kept byte-identical
    # across the wave-49 rename so existing worlds never reshuffle.
    rng = _rng("lagos_life", tenant, cfg.get("preset", ""),
               ",".join(regions), theme.get("world_name", ""))
    districts = [{"id": f"d{i}", "name": name,
                  "footfall": round(rng.uniform(0.7, 1.6), 2),
                  "rent_mult": round(rng.uniform(0.8, 1.5), 2)}
                 for i, name in enumerate(regions)]
    goods = []
    for gid, title, base, perishable in rng.sample(
            list(_GOODS_POOL), 10):
        price = max(5, int(round(base * rng.uniform(0.75, 1.35))))
        goods.append({"id": gid,
                      "title": title, "base_price": price,
                      "price": price, "perishable": perishable,
                      "demand": 0})
    homes = [{**h, "rent": int(round(h["rent"] *
                                     rng.uniform(0.9, 1.2))),
              "deposit": int(round(h["deposit"] *
                                   rng.uniform(0.9, 1.2)))}
             for h in HOME_LADDER]
    companies = []
    for i in range(3):
        name = f"{rng.choice(_NAME_A)} {rng.choice(_NAME_B)}"
        companies.append({
            "id": f"npc_co_{i}", "name": name, "owner": None,
            "fare": rng.choice((25, 30, 40, 50)),
            "vehicles": [{"type": "minibus", "condition": 80},
                         {"type": "bus", "condition": 70}],
            "drivers": 2, "till_account": f"transport:npc_co_{i}",
            "rides": 0, "wage_debt": 0})
    return {"districts": districts, "goods": goods, "homes": homes,
            "npc_companies": companies,
            "seed": hashlib.sha256(
                f"{tenant}|{regions}".encode()).hexdigest()[:16]}


class LifeSim:
    """Multi-tenant life-sim department, canonical-ledger bound.

    One state slice per tenant; ``configs`` maps tenant -> arena
    config patch (preset/regions/timezone/theme/policy).  Every
    mutating method takes ``now`` (injected clock) and ``op_id``
    (exactly-once receipt) and returns a plain dict; refusals are
    ``{"ok": False, "reason": ...}``, never exceptions.

    ``economy`` is the arena's ``GroupEconomy``: bound, all money
    lives in its canonical ledger and tenant state holds no
    balances (see module docstring).  Unbound (``economy=None``)
    is the standalone test mirror only.
    """

    def __init__(self, configs: dict[str, Any] | None = None,
                 economy: Any = None):
        self.economy = economy
        self._configs: dict[str, dict[str, Any]] = {}
        self._states: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._stage: dict[str, Any] | None = None
        for tenant, cfg in (configs or {}).items():
            self.set_config(tenant, cfg)

    @property
    def bound(self) -> bool:
        return self.economy is not None

    def bind_economy(self, economy: Any) -> "LifeSim":
        """Bind to the canonical ledger after construction
        (hub override seam).  A legacy standalone purse in any
        restored state is migrated into the ledger exactly once
        and dropped.  Rebinding to a different economy is refused:
        silently re-pointing money is how purses fork."""
        with self._lock:
            if self.economy is economy:
                return self
            if self.economy is not None:
                raise ValueError(
                    "LifeSim already bound to another economy")
            self.economy = economy
            for tenant, st in list(self._states.items()):
                self._migrate_legacy(tenant, st, time.time())
            return self

    # ── config / state ──────────────────────────────────────────
    def set_config(self, tenant: str, cfg: dict[str, Any] | None):
        tenant = tenant_id_of(tenant)
        self._configs[tenant] = resolve_config(cfg)
        return self._configs[tenant]

    def _cfg(self, tenant: str) -> dict[str, Any]:
        if tenant not in self._configs:
            self._configs[tenant] = resolve_config(None)
        return self._configs[tenant]

    def _policy(self, tenant: str) -> dict[str, Any]:
        return resolve_life_policy(self._cfg(tenant))

    def state(self, tenant: str) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        with self._lock:
            if tenant not in self._states:
                cfg, pol = self._cfg(tenant), self._policy(tenant)
                world = generate_life_world(tenant, cfg)
                st: dict[str, Any] = {
                    "tenant": tenant, "world": world, "members": {},
                    "receipts": {}, "ledger": [], "audit": [],
                    "audit_head": "genesis", "businesses": {},
                    "companies": {c["id"]: c
                                  for c in world["npc_companies"]},
                    "posted_gigs": {}, "seq": 0,
                    "politics": {
                        "governor": None, "central_governor": None,
                        "min_wage": int(pol["min_wage_default"]),
                        "policy_rate_pct": float(
                            pol["policy_rate_default_pct"]),
                        "elections": {}, "laws": {},
                        "law_history": []},
                    "processed_days": [], "last_tick_at": 0.0,
                }
                if self.bound:
                    # No purse: balances live in the canonical
                    # ledger; the float seeds lazily on first
                    # citizen so an unused room mints nothing.
                    st["money"] = {"bound": True, "seeded": False,
                                   "seed_total": 0,
                                   "migrated": False}
                else:
                    float_total = int(pol["world_float"])
                    accounts = {
                        name: float_total * pct // 100
                        for name, pct in _FLOAT_SPLIT.items()}
                    accounts["treasury"] += float_total - sum(
                        accounts.values())
                    st["accounts"] = accounts
                    st["minted"] = float_total
                self._states[tenant] = st
            st = self._states[tenant]
            if self.bound and "accounts" in st:
                self._migrate_legacy(tenant, st, time.time())
            return st

    def has_tenant(self, tenant: str) -> bool:
        """True when this tenant ever entered the life world
        (state exists).  The arena tick advances only those —
        it must never mint a world for a room that never played."""
        return tenant_id_of(tenant) in self._states

    def tenants(self) -> list[str]:
        return sorted(self._states)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._states)

    def restore(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._states = copy.deepcopy(snapshot or {})
            if self.bound:
                for tenant, st in list(self._states.items()):
                    if isinstance(st, dict):
                        self._migrate_legacy(
                            tenant_id_of(tenant), st, time.time())

    # ── canonical ledger: seed / migrate / balances ─────────────
    def _ledger_view(self, tenant: str):
        """(balances by canonical member, lagos op ids present)
        from ONE canonical-ledger read."""
        balances: dict[str, int] = {}
        op_ids: set[str] = set()
        for entry in self.economy.ledger_entries(tenant):
            key = canonical_member_key(entry.member)
            balances[key] = balances.get(key, 0) + int(entry.amount)
            if entry.op_id:
                op_ids.add(entry.op_id)
        return balances, op_ids

    def _issue_once(self, tenant, account, amount, reason, ref,
                    op_id, now, known_op_ids=None) -> bool:
        """One-time issuance leg (seed / legacy migration) into a
        canonical account, exactly once under ``op_id``: a leg
        already in the ledger is never re-issued, whatever shape
        a retry recomputes.  Returns True when this call issued."""
        amount = int(amount)
        if amount <= 0:
            return False
        if known_op_ids is None:
            _, known_op_ids = self._ledger_view(tenant)
        if op_id in known_op_ids:
            return False
        entry = self.economy.wager_credit(
            tenant, life_canonical_account(account), amount,
            reason, ref=ref, now=float(now), op_id=op_id)
        if entry is None:
            raise Refuse("ledger_issue_failed", account=account)
        known_op_ids.add(op_id)
        return True

    def _ensure_float(self, st, tenant, now) -> None:
        """Seed the world float into the ``lagos:*`` system
        accounts exactly once per tenant (bound mode).  Idempotent
        across crashes: seed legs already in the ledger stand."""
        if not self.bound:
            return
        money = st.setdefault("money", {"bound": True,
                                        "seeded": False,
                                        "seed_total": 0,
                                        "migrated": False})
        if money.get("seeded"):
            return
        float_total = int(self._policy(tenant)["world_float"])
        split = {name: float_total * pct // 100
                 for name, pct in _FLOAT_SPLIT.items()}
        split["treasury"] += float_total - sum(split.values())
        _, known = self._ledger_view(tenant)
        th = _tenant_hash(tenant)
        for name in SYSTEM_ACCOUNTS:
            issued = self._issue_once(
                tenant, name, split[name],
                "lagos world float seed", "arena:lagos:seed",
                f"arena:lagos:{th}:seed:{name}", now,
                known_op_ids=known)
            stage = self._stage
            if issued and stage is not None \
                    and stage["tenant"] == tenant:
                # The stage's balance view predates the seed;
                # fold newly issued float into it so this very
                # operation can spend from it.
                canon = life_canonical_account(name)
                stage["balances"][canon] = stage["balances"].get(
                    canon, 0) + split[name]
                stage["known_op_ids"].add(
                    f"arena:lagos:{th}:seed:{name}")
        money.update({"seeded": True, "seed_total": float_total,
                      "seeded_at": float(now)})
        self._audit(st, "float_seed", "system",
                    f"world_float={float_total}", now)

    def _migrate_legacy(self, tenant, st, now) -> None:
        """Move a pre-binding standalone purse into the canonical
        ledger account-by-account, exactly once, then drop it.
        Member cash lands in wallets, savings in bank vaults,
        tills/escrows/system accounts in ``lagos:*``.  A crash
        before the migrated snapshot persists re-runs safely:
        migration legs already in the ledger are skipped."""
        if not self.bound or "accounts" not in st:
            return
        accounts = st.pop("accounts") or {}
        minted = int(st.pop("minted", 0) or 0)
        _, known = self._ledger_view(tenant)
        th = _tenant_hash(tenant)
        migrated, member_total, shortfall = 0, 0, {}
        for account in sorted(accounts):
            amount = int(accounts[account] or 0)
            if amount > 0:
                if account.startswith("member:"):
                    member_total += amount
                self._issue_once(
                    tenant, account, amount,
                    "lagos legacy purse migration",
                    "arena:lagos:migrate",
                    f"arena:lagos:{th}:migrate:{account}", now,
                    known_op_ids=known)
                migrated += amount
            elif amount < 0:
                # A negative legacy account cannot be debited into
                # existence; name it, never invent the money.
                shortfall[account] = amount
        st["money"] = {"bound": True, "seeded": True,
                       "seed_total": migrated, "migrated": True,
                       "migrated_member_total": member_total,
                       "legacy_minted": minted,
                       "migration_shortfall": shortfall,
                       "seeded_at": float(now)}
        self._audit(st, "purse_migrated", "system",
                    f"accounts={len(accounts)} total={migrated}",
                    now)

    def _acct_balance(self, st, account: str) -> int:
        """Balance of one logical account: canonical ledger (plus
        this operation's staged legs) bound, mirror unbound."""
        if not self.bound:
            return int((st.get("accounts") or {}).get(account, 0))
        canon = life_canonical_account(account)
        stage = self._stage
        if stage is not None and stage["tenant"] == st["tenant"]:
            return int(stage["balances"].get(canon, 0)
                       + stage["deltas"].get(canon, 0))
        return int(self.economy.balance(st["tenant"], canon))

    def conservation(self, tenant: str) -> dict[str, Any]:
        st = self.state(tenant)
        tenant = st["tenant"]
        if not self.bound:
            if "accounts" not in st:
                return {"ok": False, "reason": "economy_not_bound",
                        "accounts_total": 0, "minted": 0,
                        "negative": [], "bound": True}
            total = sum(st["accounts"].values())
            return {"ok": total == st["minted"],
                    "accounts_total": total, "minted": st["minted"],
                    "negative": [a for a, v in
                                 st["accounts"].items() if v < 0],
                    "bound": False}
        # Bound proof, from the canonical ledger itself: the seed
        # (or migration) issued exactly the recorded total, every
        # Lagos transfer op is paired legs netting zero, no
        # lagos:* account is negative, and state holds no purse.
        balances, _ = self._ledger_view(tenant)
        th = _tenant_hash(tenant)
        seed_prefixes = (f"arena:lagos:{th}:seed:",
                         f"arena:lagos:{th}:migrate:")
        issued = 0
        by_op: dict[str, list[Any]] = {}
        member_net = 0
        for entry in self.economy.ledger_entries(tenant):
            op = entry.op_id or ""
            if not op.startswith("arena:lagos:"):
                continue
            if op.startswith(seed_prefixes):
                issued += int(entry.amount)
                continue
            by_op.setdefault(op, []).append(entry)
            if not str(entry.member).startswith("lagos:"):
                member_net += int(entry.amount)
        unpaired = [op for op, legs in by_op.items()
                    if len(legs) != 2
                    or sum(int(e.amount) for e in legs) != 0]
        system_total = sum(v for k, v in balances.items()
                           if k.startswith("lagos:"))
        negative = sorted(k for k, v in balances.items()
                          if k.startswith("lagos:") and v < 0)
        money = st.get("money") or {}
        seed_expected = int(money.get("seed_total") or 0)
        seeded = bool(money.get("seeded"))
        ok = (not unpaired and not negative
              and "accounts" not in st and "minted" not in st
              and (issued == seed_expected if seeded
                   else issued == 0))
        return {"ok": ok, "bound": True, "seeded": seeded,
                "minted": issued,
                "accounts_total": system_total + member_net
                + int(money.get("migrated_member_total") or 0),
                "system_total": system_total,
                "member_net": member_net,
                "transfer_ops": len(by_op),
                "unpaired_ops": unpaired[:10],
                "negative": negative,
                "standalone_purse": "accounts" in st}

    # ── op plumbing ─────────────────────────────────────────────
    def _op(self, tenant, member, op_id, now, action, fn, fp=""):
        with self._lock:
            return self._op_locked(tenant, member, op_id, now,
                                   action, fn, fp)

    def _op_locked(self, tenant, member, op_id, now, action, fn,
                   fp=""):
        tenant = tenant_id_of(tenant)
        st = self.state(tenant)
        key = canonical_member_key(member)
        if not key or (action != "advance" and (
                key.startswith(("lagos:", "bank:", "jackpot:"))
                or key == "system")):
            # A citizen key must never alias a ledger system
            # account (cash would land in the vault/pot itself).
            return {"ok": False, "reason": "bad_member"}
        moment = float(now if now is not None else time.time())
        fingerprint = f"{action}:{key}:{fp}"
        base = str(op_id or "")
        if base and base in st["receipts"]:
            stored = st["receipts"][base]
            if stored.get("_fp") != fingerprint:
                return {"ok": False, "reason": "op_id_conflict",
                        "op_id": base}
            replay = copy.deepcopy(
                {k: v for k, v in stored.items() if k != "_fp"})
            replay["duplicate"] = True
            return replay
        snapshot = copy.deepcopy(st)
        stage = None
        if self.bound:
            balances, known = self._ledger_view(tenant)
            stage = {"tenant": tenant, "action": action,
                     "op_id": base, "day": None, "legs": [],
                     "deltas": {}, "balances": balances,
                     "known_op_ids": known, "counter": 0,
                     "day_counts": {}}
            self._stage = stage
        commit_failed = None
        try:
            try:
                result = fn(st, key, moment)
            except Refuse as refuse:
                st.clear(); st.update(snapshot)
                result = {"ok": False, "reason": refuse.reason,
                          **refuse.extra}
            except Exception as exc:  # never half-apply
                st.clear(); st.update(snapshot)
                result = {"ok": False, "reason": "life_error",
                          "detail": f"{type(exc).__name__}: {exc}"
                          [:200]}
            result.setdefault("ok", True)
            if stage is not None and result.get("ok") \
                    and stage["legs"]:
                # Staged legs commit only on success: a refusal
                # above committed nothing, so state rollback and
                # ledger can never disagree about a refusal.
                ok, reason, extra = self._commit_legs(
                    tenant, stage["legs"], moment)
                if not ok:
                    st.clear(); st.update(snapshot)
                    result = {"ok": False, "reason": reason,
                              "retryable": True, **extra}
                    commit_failed = result
                elif "conservation" in result:
                    result["conservation"] = self.conservation(
                        tenant)
        finally:
            if stage is not None:
                self._stage = None
        result.setdefault("tenant", tenant)
        result.setdefault("member", key)
        if base and commit_failed is None:
            # A commit failure stores NO receipt: the same op_id
            # retry must re-run and finish the remaining legs
            # (applied legs dedupe in the ledger), never replay
            # a failure as if it were the operation's outcome.
            st["receipts"][base] = {**copy.deepcopy(result),
                                    "_fp": fingerprint}
            while len(st["receipts"]) > 4000:
                st["receipts"].pop(next(iter(st["receipts"])))
        return result

    def _commit_legs(self, tenant, legs, now):
        """Commit staged paired legs to the canonical ledger.
        Preflight (fresh balances + bank-vault blacklist) refuses
        the whole operation before any leg lands; a leg already
        in the ledger is skipped, so a retry after a partial
        commit finishes exactly the remaining legs."""
        balances, known = self._ledger_view(tenant)
        pending = [leg for leg in legs
                   if leg["op_id"] not in known]
        for leg in pending:
            dst = leg["dst_canon"]
            if dst.startswith("bank:"):
                owner = dst[len("bank:"):]
                check = getattr(self.economy, "bank_blacklist",
                                None)
                if check is not None and check(
                        tenant, owner, now=float(now)) is not None:
                    return False, "bank_blacklisted", {
                        "member": owner}
        sim = dict(balances)
        for leg in pending:
            src = leg["src_canon"]
            if sim.get(src, 0) < leg["amount"]:
                return False, "insufficient_funds", {
                    "account": leg["src"],
                    "needed": leg["amount"],
                    "balance": sim.get(src, 0)}
            sim[src] = sim.get(src, 0) - leg["amount"]
            sim[leg["dst_canon"]] = sim.get(
                leg["dst_canon"], 0) + leg["amount"]
        for leg in pending:
            try:
                moved = self.economy._move(
                    tenant, leg["src_canon"], leg["dst_canon"],
                    leg["amount"], "lagos",
                    f"lagos: {leg['reason']}", now=float(now),
                    op_id=leg["op_id"])
            except Exception as exc:  # partial commit: retryable
                return False, "ledger_commit_failed", {
                    "detail": f"{type(exc).__name__}: {exc}"[:200],
                    "leg": leg["op_id"]}
            if not moved:
                return False, "ledger_commit_failed", {
                    "leg": leg["op_id"]}
        return True, "", {}

    def _audit(self, st, kind, actor, detail, now):
        head = hashlib.sha256(
            f"{st['audit_head']}|{kind}|{actor}|{detail}|{now}"
            .encode()).hexdigest()[:16]
        st["audit"].append({"kind": kind, "actor": actor,
                            "detail": str(detail)[:240], "at": now,
                            "hash": head, "prev": st["audit_head"]})
        st["audit"] = st["audit"][-1000:]
        st["audit_head"] = head

    def _leg_id(self, st, src, dst, reason, leg_key):
        tenant = st["tenant"]
        th = _tenant_hash(tenant)
        if leg_key:
            return f"arena:lagos:{th}:{leg_key}"
        stage = self._stage
        if stage is None or stage["tenant"] != tenant:
            raise Refuse("op_id_required",
                         detail="bound Lagos money movement "
                                "needs an op_id")
        if stage["day"]:
            # Tick settlement legs are keyed by the settled day,
            # not the firing: a retry under a new tick slot (or
            # after a lost snapshot) re-derives the same ids and
            # the ledger dedupes them.
            base = (f"arena:lagos:{th}:tick:{stage['day']}:"
                    f"{src}>{dst}:{reason}")
            occ = stage["day_counts"].get(base, 0)
            stage["day_counts"][base] = occ + 1
            return f"{base}:{occ}"
        if not stage["op_id"]:
            raise Refuse("op_id_required",
                         detail="bound Lagos money movement "
                                "needs an op_id")
        op_hash = hashlib.sha256(
            stage["op_id"].encode()).hexdigest()[:16]
        idx = stage["counter"]
        stage["counter"] += 1
        return (f"arena:lagos:{th}:op:{stage['action']}:"
                f"{op_hash}:{idx}:{src}>{dst}:{reason}")

    def _transfer(self, st, src, dst, amount, reason, now,
                  leg_key=None):
        """Move ``amount`` src -> dst.  Bound: a paired leg pair
        in the canonical ledger (staged until the operation
        succeeds; immediate for deterministic read-path legs like
        the starting grant).  Unbound: the standalone mirror."""
        amount = int(amount)
        if amount <= 0:
            return 0
        if not self.bound:
            if st["accounts"].get(src, 0) < amount:
                raise Refuse(
                    "insufficient_funds", account=src,
                    needed=amount,
                    balance=st["accounts"].get(src, 0))
            st["accounts"][src] = st["accounts"].get(src, 0) - amount
            st["accounts"][dst] = st["accounts"].get(dst, 0) + amount
            st["ledger"].append({"src": src, "dst": dst,
                                 "amount": amount,
                                 "reason": reason, "at": now})
            st["ledger"] = st["ledger"][-5000:]
            return amount
        tenant = st["tenant"]
        if src in SYSTEM_ACCOUNTS:
            self._ensure_float(st, tenant, now)
        op_id = self._leg_id(st, src, dst, reason, leg_key)
        stage = self._stage
        in_stage = stage is not None and stage["tenant"] == tenant
        known = stage["known_op_ids"] if in_stage else \
            self._ledger_view(tenant)[1]
        if op_id in known:
            # Already in the canonical ledger (crash/redelivery
            # replay): the money moved exactly once; staging a
            # delta again would double-count it in this result.
            return amount
        balance = self._acct_balance(st, src)
        if balance < amount:
            raise Refuse("insufficient_funds", account=src,
                         needed=amount, balance=balance)
        leg = {"src": src, "dst": dst, "amount": amount,
               "reason": reason, "op_id": op_id,
               "src_canon": life_canonical_account(src),
               "dst_canon": life_canonical_account(dst)}
        if in_stage:
            stage["legs"].append(leg)
            stage["known_op_ids"].add(op_id)
            for canon, delta in ((leg["src_canon"], -amount),
                                 (leg["dst_canon"], amount)):
                stage["deltas"][canon] = stage["deltas"].get(
                    canon, 0) + delta
        else:
            ok, fail_reason, extra = self._commit_legs(
                tenant, [leg], now)
            if not ok:
                raise Refuse(fail_reason, **extra)
        st["ledger"].append({"src": src, "dst": dst,
                             "amount": amount, "reason": reason,
                             "at": now, "op_id": op_id})
        st["ledger"] = st["ledger"][-5000:]
        return amount

    def _applied_leg_amount(self, st, src, dst, reason) -> int:
        """Amount this operation already moved src->dst in the
        canonical ledger (crash/redelivery replay), else 0.
        Lets balance-derived operations (till collect) report
        and settle state from the leg that already landed
        instead of re-deriving from the drained account."""
        stage = self._stage
        if not self.bound or stage is None or not stage["op_id"]:
            return 0
        op_hash = hashlib.sha256(
            stage["op_id"].encode()).hexdigest()[:16]
        prefix = (f"arena:lagos:{_tenant_hash(st['tenant'])}:op:"
                  f"{stage['action']}:{op_hash}:")
        total = 0
        for entry in self.economy.ledger_entries(st["tenant"]):
            op = entry.op_id or ""
            if op.startswith(prefix) and op.endswith(
                    f":{src}>{dst}:{reason}") \
                    and int(entry.amount) > 0:
                total += int(entry.amount)
        return total

    @staticmethod
    def _cash(key): return f"member:{key}:cash"
    @staticmethod
    def _savings(key): return f"member:{key}:savings"

    def balance(self, tenant, member):
        st = self.state(tenant)
        key = canonical_member_key(member)
        return {"cash": self._acct_balance(st, self._cash(key)),
                "savings": self._acct_balance(
                    st, self._savings(key))}

    # ── member lifecycle / needs ────────────────────────────────
    def _member(self, st, tenant, key, now):
        with self._lock:
            return self._member_locked(st, tenant, key, now)

    def _member_locked(self, st, tenant, key, now):
        tenant = st["tenant"]
        rec = st["members"].get(key)
        if rec is None:
            pol = self._policy(tenant)
            district = st["world"]["districts"][
                len(st["members"]) % len(st["world"]["districts"])]
            rec = {
                "joined_at": now, "district": district["id"],
                "needs": {n: 80.0 for n in _DECAY_PER_HOUR},
                "needs_at": now, "cooldowns": {},
                "skills": {s: 0 for s in SKILLS},
                "degrees": [], "enrolled": None,
                "career": None, "shifts": 0, "gigs_done": 0,
                "inventory": {}, "gems": {},
                "home": {"tier": "bunk", "condition": 100,
                         "arrears": 0, "arrears_days": 0,
                         "furniture": {}},
                "businesses": [], "companies": [], "bonds": [],
                "missions": {"date": "", "items": [], "streak": 0,
                             "last_streak_date": "",
                             "best_streak": 0},
                "daily": {"date": "", "gigs": [], "digs": []},
                "grant_claimed": False,
            }
            st["members"][key] = rec
            self._audit(st, "join", key, district["name"], now)
        if key.startswith(("lagos:", "bank:", "jackpot:")) \
                or key == "system":
            # Read paths reach _member without the _op guard; a
            # pseudo key must never collect a grant into a vault,
            # pot or system account.
            return rec
        if self.bound and not rec.get("ledger_verified"):
            if not self.economy.is_verified(tenant, key):
                self.economy.verify_member(tenant, key)
            rec["ledger_verified"] = True
        if not rec["grant_claimed"]:
            grant = int(self._policy(tenant)["starting_grant"])
            if self.bound:
                self._ensure_float(st, tenant, now)
            if grant <= 0:
                rec["grant_claimed"] = True
            elif self._acct_balance(st, "treasury") >= grant:
                # Deterministic leg: rejoining after a lost
                # snapshot can never re-pay the grant.
                self._transfer(
                    st, "treasury", self._cash(key), grant,
                    "starting grant", now,
                    leg_key=f"grant:{key}")
                rec["grant_claimed"] = True
            else:
                # Treasury drained: join honestly without the
                # grant; it stays claimable on a later visit
                # rather than refusing the citizen at the door.
                self._audit(st, "grant_deferred", key,
                            f"grant={grant}", now)
        return rec

    def _decay(self, st, rec, now):
        elapsed_h = max(0.0, (now - float(rec["needs_at"])) / 3600.0)
        if elapsed_h <= 0:
            return
        home = next(h for h in st["world"]["homes"]
                    if h["id"] == rec["home"]["tier"])
        comfort = home["comfort"] + (
            1 if "generator" in rec["home"]["furniture"] else 0)
        for need, rate in _DECAY_PER_HOUR.items():
            factor = max(0.55, 1.0 - 0.06 * comfort)
            if need == "fitness":
                factor = 1.0  # fitness fades regardless of sofa
            rec["needs"][need] = max(
                0.0, rec["needs"][need] - rate * elapsed_h * factor)
        rec["needs_at"] = now

    @staticmethod
    def _mood(rec):
        n = rec["needs"]
        mood = (0.35 * n["energy"] + 0.2 * n["hygiene"]
                + 0.2 * n["fun"] + 0.25 * n["fitness"])
        return {"mood": round(mood, 1),
                "performance_mult": round(0.6 + 0.55 * mood / 100, 3)}

    def _needs_view(self, rec):
        return {**{k: round(v, 1) for k, v in rec["needs"].items()},
                **self._mood(rec)}

    def _progress(self, st, tenant, key, rec, event, now, amount=1):
        day = local_date(self._cfg(tenant)["timezone"], now)
        self._ensure_missions(st, tenant, key, rec, day)
        for item in rec["missions"]["items"]:
            if item["event"] == event and not item["claimed"]:
                item["progress"] = min(item["target"],
                                       item["progress"] + amount)

    def _cooldown(self, rec, name, hours, now):
        until = float(rec["cooldowns"].get(name, 0))
        if now < until:
            raise Refuse("cooldown", action=name,
                         retry_at=until,
                         retry_in_s=int(until - now))
        rec["cooldowns"][name] = now + hours * 3600

    def join(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            return {"joined": True, "district": rec["district"],
                    "balance": self.balance(tenant, key),
                    "needs": self._needs_view(rec),
                    "home": rec["home"]["tier"]}
        return self._op(tenant, member, op_id, now, "join", fn)

    def status(self, tenant, member, *, now=None):
        st = self.state(tenant)
        key = canonical_member_key(member)
        moment = float(now if now is not None else time.time())
        rec = self._member(st, tenant, key, moment)
        self._decay(st, rec, moment)
        day = local_date(self._cfg(tenant)["timezone"], moment)
        self._ensure_missions(st, tenant, key, rec, day)
        return {"ok": True, "tenant": tenant_id_of(tenant),
                "member": key, "district": rec["district"],
                "needs": self._needs_view(rec),
                "balance": self.balance(tenant, key),
                "skills": {s: {"xp": xp, "level": skill_level(xp)}
                           for s, xp in rec["skills"].items()},
                "degrees": list(rec["degrees"]),
                "enrolled": copy.deepcopy(rec["enrolled"]),
                "career": copy.deepcopy(rec["career"]),
                "home": copy.deepcopy(rec["home"]),
                "inventory": copy.deepcopy(rec["inventory"]),
                "gems": dict(rec["gems"]),
                "businesses": list(rec["businesses"]),
                "companies": list(rec["companies"]),
                "bonds": copy.deepcopy(rec["bonds"]),
                "missions": copy.deepcopy(rec["missions"]),
                "politics": self._politics_view(st)}

    def needs_action(self, tenant, member, action, *, now=None,
                     op_id=""):
        def fn(st, key, moment):
            spec = NEED_ACTIONS.get(str(action))
            if spec is None:
                raise Refuse("unknown_action", action=action,
                             actions=sorted(NEED_ACTIONS))
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            self._cooldown(rec, f"need:{action}",
                           float(spec["cooldown_h"]), moment)
            if spec["cost"]:
                self._transfer(st, self._cash(key), "npc_customers",
                               spec["cost"], f"needs:{action}", moment)
            for need, delta in spec["effects"].items():
                boost = 0
                if delta > 0:
                    for fid, f in FURNITURE.items():
                        if f["need"] == need and fid in \
                                rec["home"]["furniture"]:
                            cond = rec["home"]["furniture"][fid][
                                "condition"]
                            boost = max(boost, f["boost"] * cond // 100)
                rec["needs"][need] = min(
                    100.0, max(0.0, rec["needs"][need] + delta + boost))
            if spec.get("skill"):
                rec["skills"][spec["skill"]] += 15
            self._progress(st, tenant, key, rec, f"need:{action}",
                           moment)
            self._audit(st, "needs", key, action, moment)
            return {"action": action, "cost": spec["cost"],
                    "needs": self._needs_view(rec),
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "needs", fn,
                        fp=str(action))

    # ── skills / degrees / careers ──────────────────────────────
    def train(self, tenant, member, skill, *, now=None, op_id=""):
        def fn(st, key, moment):
            if skill not in SKILLS:
                raise Refuse("unknown_skill", skill=skill,
                             skills=list(SKILLS))
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            if rec["needs"]["energy"] < 10:
                raise Refuse("too_tired", needs=self._needs_view(rec))
            self._cooldown(rec, f"train:{skill}", 2, moment)
            self._transfer(st, self._cash(key), "university", 40,
                           f"train:{skill}", moment)
            gain = int(30 * self._mood(rec)["performance_mult"])
            if "desk" in rec["home"]["furniture"]:
                gain = int(gain * 1.2)
            rec["skills"][skill] += gain
            rec["needs"]["energy"] -= 10
            rec["needs"]["fun"] = max(0.0, rec["needs"]["fun"] - 3)
            self._progress(st, tenant, key, rec, "train", moment)
            return {"skill": skill, "xp_gain": gain,
                    "xp": rec["skills"][skill],
                    "level": skill_level(rec["skills"][skill]),
                    "needs": self._needs_view(rec)}
        return self._op(tenant, member, op_id, now, "train", fn,
                        fp=str(skill))

    def enroll(self, tenant, member, degree, field="general", *,
               now=None, op_id=""):
        def fn(st, key, moment):
            spec = DEGREES.get(str(degree))
            if spec is None:
                raise Refuse("unknown_degree", degree=degree,
                             degrees=sorted(DEGREES))
            rec = self._member(st, tenant, key, moment)
            if rec["enrolled"]:
                raise Refuse("already_enrolled",
                             enrolled=rec["enrolled"])
            if any(d["degree"] == degree and d["field"] == field
                   for d in rec["degrees"]):
                raise Refuse("already_graduated", degree=degree,
                             field=field)
            # Higher degrees need the rung below (any field).
            have = max([DEGREES[d["degree"]]["level"]
                        for d in rec["degrees"]] or [0])
            if spec["level"] > have + 1:
                raise Refuse("degree_prerequisite", degree=degree,
                             have_level=have)
            self._transfer(st, self._cash(key), "university",
                           spec["tuition"], f"tuition:{degree}",
                           moment)
            rec["enrolled"] = {"degree": degree, "field": str(field),
                               "sessions": 0,
                               "needed": spec["sessions"]}
            self._audit(st, "enroll", key, f"{degree}:{field}", moment)
            return {"enrolled": copy.deepcopy(rec["enrolled"]),
                    "tuition": spec["tuition"]}
        return self._op(tenant, member, op_id, now, "enroll", fn,
                        fp=f"{degree}:{field}")

    def study(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            if not rec["enrolled"]:
                raise Refuse("not_enrolled")
            if rec["needs"]["energy"] < 12:
                raise Refuse("too_tired", needs=self._needs_view(rec))
            self._cooldown(rec, "study", 3, moment)
            rec["enrolled"]["sessions"] += 1
            rec["needs"]["energy"] -= 12
            rec["needs"]["fun"] = max(0.0, rec["needs"]["fun"] - 4)
            self._progress(st, tenant, key, rec, "study", moment)
            graduated = None
            if rec["enrolled"]["sessions"] >= rec["enrolled"]["needed"]:
                graduated = {**rec["enrolled"],
                             "level": DEGREES[
                                 rec["enrolled"]["degree"]]["level"],
                             "at": moment}
                rec["degrees"].append(graduated)
                rec["enrolled"] = None
                self._audit(st, "graduate", key,
                            graduated["degree"], moment)
            return {"enrolled": copy.deepcopy(rec["enrolled"]),
                    "graduated": graduated,
                    "degrees": copy.deepcopy(rec["degrees"]),
                    "needs": self._needs_view(rec)}
        return self._op(tenant, member, op_id, now, "study", fn)

    def _degree_level(self, rec):
        return max([d["level"] for d in rec["degrees"]] or [0])

    def apply_career(self, tenant, member, track, *, now=None,
                     op_id=""):
        def fn(st, key, moment):
            if track not in CAREER_TRACKS:
                raise Refuse("unknown_track", track=track,
                             tracks=sorted(CAREER_TRACKS))
            rec = self._member(st, tenant, key, moment)
            if rec["career"] and rec["career"]["track"] == track:
                raise Refuse("already_in_track", track=track)
            rec["career"] = {"track": track, "rank": 0,
                             "track_shifts": 0, "since": moment}
            self._audit(st, "career", key, track, moment)
            return {"career": copy.deepcopy(rec["career"]),
                    "title": CAREER_TRACKS[track]["titles"][0]}
        return self._op(tenant, member, op_id, now, "apply", fn,
                        fp=str(track))

    def work_shift(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            if not rec["career"]:
                raise Refuse("no_career",
                             tracks=sorted(CAREER_TRACKS))
            if rec["needs"]["energy"] < 15:
                raise Refuse("too_tired", needs=self._needs_view(rec))
            if rec["needs"]["hygiene"] < 10:
                raise Refuse("too_dirty", needs=self._needs_view(rec))
            self._cooldown(rec, "work", 4, moment)
            track = CAREER_TRACKS[rec["career"]["track"]]
            rank = rec["career"]["rank"]
            skill_lvl = skill_level(rec["skills"][track["skill"]])
            base = track["wages"][rank]
            gross = int(base * self._mood(rec)["performance_mult"]
                        * (1 + 0.03 * skill_lvl))
            min_wage = st["politics"]["min_wage"]
            floored = gross < min_wage
            gross = max(gross, min_wage)  # governor's wage law
            tax = gross * int(self._policy(tenant)["wage_tax_pct"]) // 100
            self._transfer(st, "employer", self._cash(key),
                           gross - tax, "wage", moment)
            if tax:
                self._transfer(st, "employer", "treasury", tax,
                               "wage tax", moment)
            rec["career"]["track_shifts"] += 1
            rec["shifts"] += 1
            rec["skills"][track["skill"]] += 12
            rec["needs"]["energy"] -= 15
            rec["needs"]["hygiene"] = max(
                0.0, rec["needs"]["hygiene"] - 8)
            rec["needs"]["fun"] = max(0.0, rec["needs"]["fun"] - 5)
            self._progress(st, tenant, key, rec, "work", moment)
            return {"title": track["titles"][rank], "gross": gross,
                    "tax": tax, "net": gross - tax,
                    "min_wage_applied": floored,
                    "min_wage": min_wage,
                    "needs": self._needs_view(rec),
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "work", fn)

    def promote(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            if not rec["career"]:
                raise Refuse("no_career")
            rank = rec["career"]["rank"]
            if rank >= len(_RANK_REQ) - 1:
                raise Refuse("top_rank")
            shifts, skill_req, deg_req = _RANK_REQ[rank + 1]
            track = CAREER_TRACKS[rec["career"]["track"]]
            have_skill = skill_level(rec["skills"][track["skill"]])
            have_deg = self._degree_level(rec)
            missing = {}
            if rec["career"]["track_shifts"] < shifts:
                missing["shifts"] = shifts - rec["career"]["track_shifts"]
            if have_skill < skill_req:
                missing["skill_level"] = skill_req - have_skill
            if have_deg < deg_req:
                missing["degree_level"] = deg_req - have_deg
            if missing:
                raise Refuse("promotion_requirements", missing=missing,
                             next_title=track["titles"][rank + 1])
            rec["career"]["rank"] = rank + 1
            self._audit(st, "promote", key,
                        track["titles"][rank + 1], moment)
            return {"career": copy.deepcopy(rec["career"]),
                    "title": track["titles"][rank + 1],
                    "wage": track["wages"][rank + 1]}
        return self._op(tenant, member, op_id, now, "promote", fn)

    # ── gigs ────────────────────────────────────────────────────
    def gig_board(self, tenant, member, *, now=None):
        st = self.state(tenant)
        key = canonical_member_key(member)
        moment = float(now if now is not None else time.time())
        rec = self._member(st, tenant, key, moment)
        day = local_date(self._cfg(tenant)["timezone"], moment)
        board = self._gigs_for_day(st, tenant, day)
        done = rec["daily"]["gigs"] if rec["daily"]["date"] == day \
            else []
        return {"ok": True, "day": day,
                "gigs": [{**g, "done": g["id"] in done}
                         for g in board],
                "posted": [copy.deepcopy(g) for g in
                           st["posted_gigs"].values()
                           if g["status"] == "open"],
                "done_today": len(done),
                "max_per_day": self._policy(tenant)[
                    "max_gigs_per_day"]}

    def _gigs_for_day(self, st, tenant, day):
        rng = _rng("gigs", tenant, day)
        districts = st["world"]["districts"]
        gigs = []
        for i, (title, skill, energy) in enumerate(
                rng.sample(list(_GIG_POOL), 6)):
            district = rng.choice(districts)
            pay = int(round(rng.uniform(50, 160) / 5) * 5)
            gigs.append({
                "id": f"gig:{day}:{i}",
                "title": title.format(district=district["name"]),
                "skill": skill, "energy": energy, "pay": pay,
                "district": district["id"],
                "min_skill_level": rng.choice((0, 0, 1, 2))})
        return gigs

    def do_gig(self, tenant, member, gig_id, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            day = local_date(self._cfg(tenant)["timezone"], moment)
            if rec["daily"]["date"] != day:
                rec["daily"] = {"date": day, "gigs": [], "digs": []}
            pol = self._policy(tenant)
            if len(rec["daily"]["gigs"]) >= pol["max_gigs_per_day"]:
                raise Refuse("gig_daily_limit",
                             max_per_day=pol["max_gigs_per_day"])
            board = {g["id"]: g
                     for g in self._gigs_for_day(st, tenant, day)}
            gig = board.get(str(gig_id))
            if gig is None:
                raise Refuse("unknown_gig", gig_id=gig_id, day=day)
            if gig["id"] in rec["daily"]["gigs"]:
                raise Refuse("gig_already_done", gig_id=gig["id"])
            if skill_level(rec["skills"][gig["skill"]]) < \
                    gig["min_skill_level"]:
                raise Refuse("skill_too_low", skill=gig["skill"],
                             needed=gig["min_skill_level"])
            if rec["needs"]["energy"] < gig["energy"]:
                raise Refuse("too_tired", needs=self._needs_view(rec))
            pay = int(gig["pay"]
                      * self._mood(rec)["performance_mult"])
            pay = max(pay, st["politics"]["min_wage"] // 2)
            self._transfer(st, "npc_customers", self._cash(key), pay,
                           "gig pay", moment)
            rec["daily"]["gigs"].append(gig["id"])
            rec["gigs_done"] += 1
            rec["skills"][gig["skill"]] += 10
            rec["needs"]["energy"] -= gig["energy"]
            self._progress(st, tenant, key, rec, "gig", moment)
            return {"gig": gig, "pay": pay,
                    "needs": self._needs_view(rec),
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "gig", fn,
                        fp=str(gig_id))

    def post_gig(self, tenant, member, title, pay, *, skill="sales",
                 now=None, op_id=""):
        def fn(st, key, moment):
            pay_i = int(pay)
            if pay_i < st["politics"]["min_wage"] // 2:
                raise Refuse("below_min_wage",
                             min_pay=st["politics"]["min_wage"] // 2)
            if skill not in SKILLS:
                raise Refuse("unknown_skill", skill=skill)
            rec = self._member(st, tenant, key, moment)
            st["seq"] += 1
            gid = f"posted:{st['seq']}"
            self._transfer(st, self._cash(key), f"escrow:{gid}",
                           pay_i, "gig escrow", moment)
            st["posted_gigs"][gid] = {
                "id": gid, "title": str(title)[:120], "pay": pay_i,
                "skill": skill, "poster": key, "status": "open",
                "at": moment}
            return {"gig": copy.deepcopy(st["posted_gigs"][gid])}
        return self._op(tenant, member, op_id, now, "post_gig", fn,
                        fp=f"{title}:{pay}:{skill}")

    def take_posted_gig(self, tenant, member, gig_id, *, now=None,
                        op_id=""):
        def fn(st, key, moment):
            gig = st["posted_gigs"].get(str(gig_id))
            if gig is None or gig["status"] != "open":
                raise Refuse("gig_not_open", gig_id=gig_id)
            if gig["poster"] == key:
                raise Refuse("own_gig")
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            if rec["needs"]["energy"] < 10:
                raise Refuse("too_tired")
            self._transfer(st, f"escrow:{gig['id']}",
                           self._cash(key), gig["pay"],
                           "posted gig pay", moment)
            gig["status"] = "done"; gig["worker"] = key
            rec["gigs_done"] += 1
            rec["skills"][gig["skill"]] += 10
            rec["needs"]["energy"] -= 10
            self._progress(st, tenant, key, rec, "gig", moment)
            return {"gig": copy.deepcopy(gig), "pay": gig["pay"]}
        return self._op(tenant, member, op_id, now, "take_gig", fn,
                        fp=str(gig_id))

    # ── market buy / resell ─────────────────────────────────────
    def market(self, tenant, member=None, *, now=None):
        st = self.state(tenant)
        out = {"ok": True, "goods": copy.deepcopy(st["world"]["goods"])}
        if member:
            key = canonical_member_key(member)
            rec = st["members"].get(key)
            out["inventory"] = copy.deepcopy(
                rec["inventory"] if rec else {})
        return out

    def _good(self, st, good_id):
        for g in st["world"]["goods"]:
            if g["id"] == str(good_id):
                return g
        raise Refuse("unknown_good", good=good_id,
                     goods=[g["id"] for g in st["world"]["goods"]])

    def _storage_used(self, rec):
        return sum(v["qty"] for v in rec["inventory"].values())

    def buy_good(self, tenant, member, good_id, qty=1, *, now=None,
                 op_id=""):
        def fn(st, key, moment):
            qty_i = int(qty)
            if qty_i <= 0:
                raise Refuse("bad_qty")
            rec = self._member(st, tenant, key, moment)
            good = self._good(st, good_id)
            home = next(h for h in st["world"]["homes"]
                        if h["id"] == rec["home"]["tier"])
            if self._storage_used(rec) + qty_i > home["storage"]:
                raise Refuse("storage_full", storage=home["storage"],
                             used=self._storage_used(rec))
            cost = good["price"] * qty_i
            self._transfer(st, self._cash(key), "market_float", cost,
                           f"buy:{good['id']}", moment)
            inv = rec["inventory"].setdefault(
                good["id"], {"qty": 0, "avg_cost": 0})
            inv["avg_cost"] = (inv["avg_cost"] * inv["qty"] + cost) \
                // (inv["qty"] + qty_i)
            inv["qty"] += qty_i
            good["demand"] += qty_i
            good["price"] = max(5, int(round(
                good["price"] * (1 + 0.004 * qty_i))))
            self._progress(st, tenant, key, rec, "trade", moment)
            return {"good": good["id"], "qty": qty_i, "cost": cost,
                    "unit_price": good["price"],
                    "inventory": copy.deepcopy(rec["inventory"])}
        return self._op(tenant, member, op_id, now, "buy", fn,
                        fp=f"{good_id}:{qty}")

    def sell_good(self, tenant, member, good_id, qty=1, *, now=None,
                  op_id=""):
        def fn(st, key, moment):
            qty_i = int(qty)
            if qty_i <= 0:
                raise Refuse("bad_qty")
            rec = self._member(st, tenant, key, moment)
            good = self._good(st, good_id)
            inv = rec["inventory"].get(good["id"], {"qty": 0,
                                                    "avg_cost": 0})
            if inv["qty"] < qty_i:
                raise Refuse("not_enough_stock", have=inv["qty"])
            spread = int(self._policy(tenant)["market_spread_pct"])
            unit = max(1, good["price"] * (100 - spread) // 100)
            proceeds = unit * qty_i
            self._transfer(st, "market_float", self._cash(key),
                           proceeds, f"sell:{good['id']}", moment)
            pnl = proceeds - inv["avg_cost"] * qty_i
            inv["qty"] -= qty_i
            if inv["qty"] == 0:
                rec["inventory"].pop(good["id"], None)
            good["demand"] -= qty_i
            good["price"] = max(5, int(round(
                good["price"] * (1 - 0.004 * qty_i))))
            self._progress(st, tenant, key, rec, "trade", moment)
            return {"good": good["id"], "qty": qty_i, "unit": unit,
                    "proceeds": proceeds, "pnl": pnl,
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "sell", fn,
                        fp=f"{good_id}:{qty}")

    # ── homes / furniture / repair ──────────────────────────────
    def homes(self, tenant):
        st = self.state(tenant)
        return {"ok": True, "homes": copy.deepcopy(st["world"]["homes"]),
                "furniture": copy.deepcopy(FURNITURE)}

    def move_home(self, tenant, member, tier, *, now=None, op_id=""):
        def fn(st, key, moment):
            target = next((h for h in st["world"]["homes"]
                           if h["id"] == str(tier)), None)
            if target is None:
                raise Refuse("unknown_home", tier=tier,
                             tiers=[h["id"]
                                    for h in st["world"]["homes"]])
            rec = self._member(st, tenant, key, moment)
            if rec["home"]["tier"] == tier:
                raise Refuse("already_home", tier=tier)
            if rec["home"]["arrears"] > 0:
                raise Refuse("rent_arrears",
                             arrears=rec["home"]["arrears"])
            current = next(h for h in st["world"]["homes"]
                           if h["id"] == rec["home"]["tier"])
            # Old deposit returns, new deposit + first rent due.
            due = target["deposit"] + target["rent"]
            refund = current["deposit"]
            if self._acct_balance(st, self._cash(key)) + refund < due:
                raise Refuse("insufficient_funds", needed=due,
                             refund=refund,
                             balance=self._acct_balance(
                                 st, self._cash(key)))
            if refund:
                self._transfer(st, "landlord", self._cash(key), refund,
                               "deposit refund", moment)
            if due:
                self._transfer(st, self._cash(key), "landlord", due,
                               f"home:{tier}", moment)
            rec["home"]["tier"] = tier
            rec["home"]["condition"] = 100
            self._audit(st, "move_home", key, tier, moment)
            return {"home": copy.deepcopy(rec["home"]),
                    "paid": due, "deposit_refund": refund,
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "move", fn,
                        fp=str(tier))

    def pay_rent(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            home = next(h for h in st["world"]["homes"]
                        if h["id"] == rec["home"]["tier"])
            amount = rec["home"]["arrears"] or home["rent"]
            if amount <= 0:
                raise Refuse("no_rent_due")
            self._transfer(st, self._cash(key), "landlord", amount,
                           "rent", moment)
            rec["home"]["arrears"] = 0
            self._progress(st, tenant, key, rec, "rent", moment)
            return {"paid": amount, "home": copy.deepcopy(rec["home"])}
        return self._op(tenant, member, op_id, now, "rent", fn)

    def buy_furniture(self, tenant, member, item, *, now=None,
                      op_id=""):
        def fn(st, key, moment):
            spec = FURNITURE.get(str(item))
            if spec is None:
                raise Refuse("unknown_furniture", item=item,
                             items=sorted(FURNITURE))
            rec = self._member(st, tenant, key, moment)
            if rec["home"]["tier"] == "street":
                raise Refuse("no_home_for_furniture")
            if item in rec["home"]["furniture"]:
                raise Refuse("already_owned", item=item)
            self._transfer(st, self._cash(key), "market_float",
                           spec["price"], f"furniture:{item}", moment)
            rec["home"]["furniture"][item] = {"condition": 100}
            return {"item": item, "price": spec["price"],
                    "home": copy.deepcopy(rec["home"])}
        return self._op(tenant, member, op_id, now, "furniture", fn,
                        fp=str(item))

    def repair(self, tenant, member, target="home", *, now=None,
               op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            if target == "home":
                cond = rec["home"]["condition"]
                if cond >= 100:
                    raise Refuse("nothing_to_repair")
                cost = max(20, (100 - cond) * 3)
                self._transfer(st, self._cash(key), "npc_customers",
                               cost, "home repair", moment)
                rec["home"]["condition"] = 100
            elif target in rec["home"]["furniture"]:
                cond = rec["home"]["furniture"][target]["condition"]
                if cond >= 100:
                    raise Refuse("nothing_to_repair")
                cost = max(15, (100 - cond) * 2)
                self._transfer(st, self._cash(key), "npc_customers",
                               cost, f"repair:{target}", moment)
                rec["home"]["furniture"][target]["condition"] = 100
            else:
                raise Refuse("unknown_repair_target", target=target)
            rec["skills"]["craft"] += 5
            return {"target": target, "cost": cost,
                    "home": copy.deepcopy(rec["home"])}
        return self._op(tenant, member, op_id, now, "repair", fn,
                        fp=str(target))

    # ── businesses: staff / prices / till ───────────────────────
    def _business(self, st, key, business_id=None):
        if business_id:
            biz = st["businesses"].get(str(business_id))
            if biz is None:
                raise Refuse("unknown_business", id=business_id)
            return biz
        mine = [b for b in st["businesses"].values()
                if b["owner"] == key]
        if not mine:
            raise Refuse("no_business",
                         types=sorted(BUSINESS_TYPES))
        return mine[-1]

    def found_business(self, tenant, member, biz_type, name="", *,
                       now=None, op_id=""):
        def fn(st, key, moment):
            spec = BUSINESS_TYPES.get(str(biz_type))
            if spec is None:
                raise Refuse("unknown_business_type", type=biz_type,
                             types=sorted(BUSINESS_TYPES))
            rec = self._member(st, tenant, key, moment)
            self._transfer(st, self._cash(key), "treasury",
                           spec["founding"], f"found:{biz_type}",
                           moment)
            st["seq"] += 1
            bid = f"biz:{st['seq']}"
            district = next(d for d in st["world"]["districts"]
                            if d["id"] == rec["district"])
            biz = {"id": bid, "type": biz_type,
                   "name": str(name)[:60] or
                   f"{spec['title']} {st['seq']}",
                   "owner": key, "district": rec["district"],
                   "footfall": district["footfall"],
                   "price_level": 1.0, "stock": 20, "staff": 0,
                   "staff_wage": spec["staff_wage"],
                   "till_account": f"business:{bid}",
                   "serves": 0, "revenue": 0, "wage_debt": 0,
                   "condition": 100}
            st["businesses"][bid] = biz
            rec["businesses"].append(bid)
            self._audit(st, "found_business", key, bid, moment)
            return {"business": self._biz_view(st, biz)}
        return self._op(tenant, member, op_id, now, "found_biz", fn,
                        fp=f"{biz_type}:{name}")

    def _biz_view(self, st, biz):
        return {**copy.deepcopy(biz),
                "till": self._acct_balance(st, biz["till_account"]),
                "unit_price": int(BUSINESS_TYPES[biz["type"]]
                                  ["unit_price"]
                                  * biz["price_level"])}

    def business_status(self, tenant, member, business_id=None):
        st = self.state(tenant)
        key = canonical_member_key(member)
        try:
            biz = self._business(st, key, business_id)
        except Refuse as r:
            return {"ok": False, "reason": r.reason, **r.extra}
        return {"ok": True, "business": self._biz_view(st, biz),
                "mine": [self._biz_view(st, b) for b in
                         st["businesses"].values()
                         if b["owner"] == key]}

    def hire_staff(self, tenant, member, count=1, business_id=None,
                   *, now=None, op_id=""):
        def fn(st, key, moment):
            biz = self._business(st, key, business_id)
            if biz["owner"] != key:
                raise Refuse("not_owner")
            n = int(count)
            if n == 0 or biz["staff"] + n < 0:
                raise Refuse("bad_staff_count", staff=biz["staff"])
            biz["staff"] += n
            # Staff wage honours the governor's wage law.
            biz["staff_wage"] = max(
                BUSINESS_TYPES[biz["type"]]["staff_wage"],
                st["politics"]["min_wage"])
            return {"business": self._biz_view(st, biz)}
        return self._op(tenant, member, op_id, now, "hire", fn,
                        fp=f"{business_id}:{count}")

    def set_price(self, tenant, member, price_level,
                  business_id=None, *, now=None, op_id=""):
        def fn(st, key, moment):
            biz = self._business(st, key, business_id)
            if biz["owner"] != key:
                raise Refuse("not_owner")
            level = float(price_level)
            if not 0.5 <= level <= 2.5:
                raise Refuse("price_level_out_of_range",
                             allowed=[0.5, 2.5])
            biz["price_level"] = round(level, 2)
            return {"business": self._biz_view(st, biz)}
        return self._op(tenant, member, op_id, now, "price", fn,
                        fp=f"{business_id}:{price_level}")

    def stock_business(self, tenant, member, units,
                       business_id=None, *, now=None, op_id=""):
        def fn(st, key, moment):
            biz = self._business(st, key, business_id)
            if biz["owner"] != key:
                raise Refuse("not_owner")
            n = int(units)
            if n <= 0:
                raise Refuse("bad_units")
            cost = BUSINESS_TYPES[biz["type"]]["stock_cost"] * n
            self._transfer(st, self._cash(key), "market_float", cost,
                           "business stock", moment)
            biz["stock"] += n
            return {"business": self._biz_view(st, biz), "cost": cost}
        return self._op(tenant, member, op_id, now, "stock", fn,
                        fp=f"{business_id}:{units}")

    def _serve_business(self, st, tenant, biz, day, moment):
        """One trading session/day: demand from price, staff,
        footfall, condition; revenue lands in the till, stock is
        consumed.  Deterministic per (tenant, biz, day, serves)."""
        spec = BUSINESS_TYPES[biz["type"]]
        rng = _rng("serve", tenant, biz["id"], day, biz["serves"])
        demand = (14 * biz["footfall"] * (1 + 0.45 * biz["staff"])
                  * (1.6 - 0.6 * biz["price_level"])
                  * (0.5 + biz["condition"] / 200)
                  * rng.uniform(0.8, 1.25))
        customers = max(0, min(biz["stock"], int(round(demand))))
        unit = max(1, int(spec["unit_price"] * biz["price_level"]))
        revenue_due = customers * unit
        # NPC customers pay what their account actually holds: a
        # drained float caps revenue, it never refuses the whole
        # trading day (or mints the difference).
        revenue = min(revenue_due,
                      self._acct_balance(st, "npc_customers"))
        if revenue:
            self._transfer(st, "npc_customers", biz["till_account"],
                           revenue, "business sales", moment)
        biz["stock"] -= customers
        biz["serves"] += 1
        biz["revenue"] += revenue
        biz["condition"] = max(0, biz["condition"] - 2)
        return {"customers": customers, "unit_price": unit,
                "revenue": revenue, "revenue_due": revenue_due,
                "stock_left": biz["stock"]}

    def serve_business(self, tenant, member, business_id=None, *,
                       now=None, op_id=""):
        def fn(st, key, moment):
            biz = self._business(st, key, business_id)
            if biz["owner"] != key:
                raise Refuse("not_owner")
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            if biz["stock"] <= 0:
                raise Refuse("out_of_stock")
            self._cooldown(rec, f"serve:{biz['id']}", 6, moment)
            day = local_date(self._cfg(tenant)["timezone"], moment)
            result = self._serve_business(st, tenant, biz, day, moment)
            rec["needs"]["energy"] = max(
                0.0, rec["needs"]["energy"] - 8)
            self._progress(st, tenant, key, rec, "business", moment)
            return {**result, "business": self._biz_view(st, biz)}
        return self._op(tenant, member, op_id, now, "serve", fn,
                        fp=str(business_id))

    def collect_till(self, tenant, member, business_id=None, *,
                     now=None, op_id=""):
        def fn(st, key, moment):
            biz = self._business(st, key, business_id)
            if biz["owner"] != key:
                raise Refuse("not_owner")
            amount = self._acct_balance(st, biz["till_account"])
            if amount <= 0:
                # Crash replay: the collect legs already landed
                # and drained the till; heal state/result from
                # them instead of refusing a paid operation.
                collected = self._applied_leg_amount(
                    st, biz["till_account"], self._cash(key),
                    "till collect")
                wages = self._applied_leg_amount(
                    st, biz["till_account"], "npc_customers",
                    "staff wages")
                if collected or wages:
                    biz["wage_debt"] = max(
                        0, biz["wage_debt"] - wages)
                    return {"collected": collected,
                            "wages_paid": wages,
                            "business": self._biz_view(st, biz),
                            "balance": self.balance(tenant, key)}
                raise Refuse("till_empty")
            # Staff wage debt is settled from the till first.
            debt_paid = min(amount, biz["wage_debt"])
            if debt_paid:
                self._transfer(st, biz["till_account"],
                               "npc_customers", debt_paid,
                               "staff wages", moment)
                biz["wage_debt"] -= debt_paid
                amount -= debt_paid
            if amount:
                self._transfer(st, biz["till_account"],
                               self._cash(key), amount,
                               "till collect", moment)
            return {"collected": amount, "wages_paid": debt_paid,
                    "business": self._biz_view(st, biz),
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "collect", fn,
                        fp=str(business_id))

    # ── transport companies ─────────────────────────────────────
    def transport(self, tenant):
        st = self.state(tenant)
        return {"ok": True,
                "districts": copy.deepcopy(st["world"]["districts"]),
                "companies": [{**copy.deepcopy(c),
                               "till": self._acct_balance(
                                   st, c["till_account"])}
                              for c in st["companies"].values()],
                "vehicles": copy.deepcopy(VEHICLE_TYPES)}

    def _company(self, st, key, company_id=None):
        if company_id:
            co = st["companies"].get(str(company_id))
            if co is None:
                raise Refuse("unknown_company", id=company_id)
            return co
        mine = [c for c in st["companies"].values()
                if c["owner"] == key]
        if not mine:
            raise Refuse("no_company")
        return mine[-1]

    def found_transport(self, tenant, member, name="", *,
                        now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._transfer(st, self._cash(key), "treasury", 3000,
                           "transport licence", moment)
            st["seq"] += 1
            cid = f"co:{st['seq']}"
            co = {"id": cid, "name": str(name)[:60] or
                  f"Transport {st['seq']}", "owner": key, "fare": 40,
                  "vehicles": [], "drivers": 0,
                  "till_account": f"transport:{cid}", "rides": 0,
                  "wage_debt": 0}
            st["companies"][cid] = co
            rec["companies"].append(cid)
            self._audit(st, "found_transport", key, cid, moment)
            return {"company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "found_co", fn,
                        fp=str(name))

    def buy_vehicle(self, tenant, member, vehicle="minibus",
                    company_id=None, *, now=None, op_id=""):
        def fn(st, key, moment):
            spec = VEHICLE_TYPES.get(str(vehicle))
            if spec is None:
                raise Refuse("unknown_vehicle", vehicle=vehicle,
                             vehicles=sorted(VEHICLE_TYPES))
            co = self._company(st, key, company_id)
            if co["owner"] != key:
                raise Refuse("not_owner")
            self._transfer(st, self._cash(key), "market_float",
                           spec["price"], f"vehicle:{vehicle}", moment)
            co["vehicles"].append({"type": vehicle, "condition": 100})
            return {"company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "vehicle", fn,
                        fp=f"{company_id}:{vehicle}")

    def hire_driver(self, tenant, member, count=1, company_id=None,
                    *, now=None, op_id=""):
        def fn(st, key, moment):
            co = self._company(st, key, company_id)
            if co["owner"] != key:
                raise Refuse("not_owner")
            n = int(count)
            if n == 0 or co["drivers"] + n < 0:
                raise Refuse("bad_driver_count")
            co["drivers"] += n
            return {"company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "driver", fn,
                        fp=f"{company_id}:{count}")

    def set_fare(self, tenant, member, fare, company_id=None, *,
                 now=None, op_id=""):
        def fn(st, key, moment):
            co = self._company(st, key, company_id)
            if co["owner"] != key:
                raise Refuse("not_owner")
            fare_i = int(fare)
            if not 5 <= fare_i <= 500:
                raise Refuse("fare_out_of_range", allowed=[5, 500])
            co["fare"] = fare_i
            return {"company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "fare", fn,
                        fp=f"{company_id}:{fare}")

    def ride(self, tenant, member, district, company_id=None, *,
             now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            districts = {d["id"]: d for d in st["world"]["districts"]}
            # Accept id or name.
            target = districts.get(str(district)) or next(
                (d for d in districts.values()
                 if d["name"].lower() == str(district).lower()), None)
            if target is None:
                raise Refuse("unknown_district", district=district,
                             districts=[d["name"] for d in
                                        districts.values()])
            if target["id"] == rec["district"]:
                raise Refuse("already_there", district=target["name"])
            if company_id:
                co = self._company(st, key, company_id)
                fleet = [v for v in co["vehicles"]
                         if v["condition"] > 0]
                if not fleet or co["drivers"] < 1:
                    raise Refuse("company_not_operating",
                                 company=co["name"])
            else:  # cheapest operating company
                operating = [c for c in st["companies"].values()
                             if c["drivers"] >= 1 and any(
                                 v["condition"] > 0
                                 for v in c["vehicles"])]
                if not operating:
                    raise Refuse("no_transport_operating")
                co = min(operating, key=lambda c: c["fare"])
            distance = abs(int(target["id"][1:])
                           - int(rec["district"][1:])) or 1
            fare = co["fare"] * distance
            self._transfer(st, self._cash(key), co["till_account"],
                           fare, "fare", moment)
            co["rides"] += 1
            rec["district"] = target["id"]
            rec["needs"]["energy"] = max(
                0.0, rec["needs"]["energy"] - 2)
            self._progress(st, tenant, key, rec, "ride", moment)
            return {"company": co["name"], "fare": fare,
                    "district": target["name"],
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "ride", fn,
                        fp=f"{district}:{company_id}")

    def walk(self, tenant, member, district, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            target = next((d for d in st["world"]["districts"]
                           if d["id"] == str(district) or
                           d["name"].lower()
                           == str(district).lower()), None)
            if target is None:
                raise Refuse("unknown_district", district=district)
            if rec["needs"]["energy"] < 12:
                raise Refuse("too_tired")
            rec["district"] = target["id"]
            rec["needs"]["energy"] -= 12
            rec["needs"]["fitness"] = min(
                100.0, rec["needs"]["fitness"] + 4)
            rec["needs"]["hygiene"] = max(
                0.0, rec["needs"]["hygiene"] - 6)
            return {"district": target["name"], "fare": 0,
                    "needs": self._needs_view(rec)}
        return self._op(tenant, member, op_id, now, "walk", fn,
                        fp=str(district))

    def collect_transport(self, tenant, member, company_id=None, *,
                          now=None, op_id=""):
        def fn(st, key, moment):
            co = self._company(st, key, company_id)
            if co["owner"] != key:
                raise Refuse("not_owner")
            amount = self._acct_balance(st, co["till_account"])
            if amount <= 0:
                collected = self._applied_leg_amount(
                    st, co["till_account"], self._cash(key),
                    "transport till")
                wages = self._applied_leg_amount(
                    st, co["till_account"], "npc_customers",
                    "driver wages")
                if collected or wages:
                    co["wage_debt"] = max(
                        0, co["wage_debt"] - wages)
                    return {"collected": collected,
                            "wages_paid": wages,
                            "company": copy.deepcopy(co)}
                raise Refuse("till_empty")
            debt = min(amount, co["wage_debt"])
            if debt:
                self._transfer(st, co["till_account"],
                               "npc_customers", debt, "driver wages",
                               moment)
                co["wage_debt"] -= debt
                amount -= debt
            if amount:
                self._transfer(st, co["till_account"],
                               self._cash(key), amount,
                               "transport till", moment)
            return {"collected": amount, "wages_paid": debt,
                    "company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "collect_co",
                        fn, fp=str(company_id))

    def repair_vehicle(self, tenant, member, company_id=None, *,
                       now=None, op_id=""):
        def fn(st, key, moment):
            co = self._company(st, key, company_id)
            if co["owner"] != key:
                raise Refuse("not_owner")
            worn = [v for v in co["vehicles"] if v["condition"] < 100]
            if not worn:
                raise Refuse("nothing_to_repair")
            cost = sum(max(20, (100 - v["condition"]) * 4)
                       for v in worn)
            self._transfer(st, self._cash(key), "npc_customers", cost,
                           "vehicle repair", moment)
            for v in worn:
                v["condition"] = 100
            return {"cost": cost, "company": copy.deepcopy(co)}
        return self._op(tenant, member, op_id, now, "repair_vehicle",
                        fn, fp=str(company_id))

    # ── bank: savings / bonds / central bank ────────────────────
    def bank_status(self, tenant, member):
        st = self.state(tenant)
        key = canonical_member_key(member)
        rec = st["members"].get(key, {})
        rate = st["politics"]["policy_rate_pct"]
        return {"ok": True, "balance": self.balance(tenant, key),
                "policy_rate_pct": rate,
                "savings_apr_pct": max(
                    0.0, rate - self._policy(tenant)
                    ["savings_spread_pct"]),
                "bond_yield_pct": rate + self._policy(tenant)
                ["bond_premium_pct"],
                "bonds": copy.deepcopy(rec.get("bonds", [])),
                "central_governor": st["politics"]["central_governor"]}

    def deposit(self, tenant, member, amount, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            amt = int(amount)
            if amt <= 0:
                raise Refuse("bad_amount")
            self._transfer(st, self._cash(key), self._savings(key),
                           amt, "savings deposit", moment)
            self._progress(st, tenant, key, rec, "save", moment)
            return {"deposited": amt,
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "deposit", fn,
                        fp=str(amount))

    def withdraw(self, tenant, member, amount, *, now=None, op_id=""):
        def fn(st, key, moment):
            self._member(st, tenant, key, moment)
            amt = int(amount)
            if amt <= 0:
                raise Refuse("bad_amount")
            self._transfer(st, self._savings(key), self._cash(key),
                           amt, "savings withdraw", moment)
            return {"withdrawn": amt,
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "withdraw", fn,
                        fp=str(amount))

    def buy_bond(self, tenant, member, amount, term_days=30, *,
                 now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            amt, term = int(amount), int(term_days)
            if amt < 100 or not 7 <= term <= 365:
                raise Refuse("bad_bond", min_amount=100,
                             term_days=[7, 365])
            yield_pct = st["politics"]["policy_rate_pct"] + \
                float(self._policy(tenant)["bond_premium_pct"])
            self._transfer(st, self._cash(key), "central_bank", amt,
                           "bond purchase", moment)
            st["seq"] += 1
            bond = {"id": f"bond:{st['seq']}", "principal": amt,
                    "yield_pct": round(yield_pct, 2),
                    "term_days": term, "bought_at": moment,
                    "matures_at": moment + term * 86400,
                    "status": "held"}
            rec["bonds"].append(bond)
            self._progress(st, tenant, key, rec, "save", moment)
            return {"bond": copy.deepcopy(bond),
                    "balance": self.balance(tenant, key)}
        return self._op(tenant, member, op_id, now, "bond", fn,
                        fp=f"{amount}:{term_days}")

    def redeem_bond(self, tenant, member, bond_id, *, now=None,
                    op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            bond = next((b for b in rec["bonds"]
                         if b["id"] == str(bond_id)
                         and b["status"] == "held"), None)
            if bond is None:
                raise Refuse("unknown_bond", bond_id=bond_id)
            matured = moment >= bond["matures_at"]
            held_days = max(0.0, (moment - bond["bought_at"]) / 86400)
            interest = int(bond["principal"] * bond["yield_pct"]
                           / 100 * min(held_days, bond["term_days"])
                           / 365)
            penalty = 0 if matured else (
                bond["principal"] * int(self._policy(tenant)
                                        ["bond_early_penalty_pct"])
                // 100)
            payout = bond["principal"] + interest - penalty
            self._transfer(st, "central_bank", self._cash(key),
                           payout, "bond redeem", moment)
            bond["status"] = "redeemed"
            bond["payout"] = payout
            return {"bond": copy.deepcopy(bond), "payout": payout,
                    "interest": interest, "penalty": penalty,
                    "matured": matured}
        return self._op(tenant, member, op_id, now, "redeem", fn,
                        fp=str(bond_id))

    # ── politics: governor wage laws / central bank ─────────────
    def _politics_view(self, st):
        pol = copy.deepcopy(st["politics"])
        for office in ("governor", "central_governor"):
            holder = pol[office]
            pol[office] = holder["member"] if holder else None
            pol[f"{office}_term_ends"] = holder["term_ends"] \
                if holder else None
        return pol

    def politics(self, tenant):
        st = self.state(tenant)
        return {"ok": True, **self._politics_view(st),
                "members": len(st["members"])}

    def nominate(self, tenant, member, office="governor", *,
                 now=None, op_id=""):
        def fn(st, key, moment):
            if office not in ("governor", "central_governor"):
                raise Refuse("unknown_office", office=office)
            self._member(st, tenant, key, moment)
            elections = st["politics"]["elections"]
            election = elections.get(office)
            if election and election["status"] == "open" and \
                    moment < election["closes_at"]:
                pass
            else:
                election = {"office": office, "status": "open",
                            "candidates": [], "votes": {},
                            "opened_at": moment,
                            "closes_at": moment + int(
                                self._policy(tenant)
                                ["election_hours"]) * 3600}
                elections[office] = election
            if key not in election["candidates"]:
                election["candidates"].append(key)
            return {"election": copy.deepcopy(election)}
        return self._op(tenant, member, op_id, now, "nominate", fn,
                        fp=str(office))

    def vote_office(self, tenant, member, office, candidate, *,
                    now=None, op_id=""):
        def fn(st, key, moment):
            self._member(st, tenant, key, moment)
            election = st["politics"]["elections"].get(str(office))
            if not election or election["status"] != "open":
                raise Refuse("no_open_election", office=office)
            cand = canonical_member_key(candidate)
            if cand not in election["candidates"]:
                raise Refuse("not_a_candidate", candidate=candidate)
            election["votes"][key] = cand  # one citizen, one vote
            return {"office": office, "voted_for": cand,
                    "votes": len(election["votes"])}
        return self._op(tenant, member, op_id, now, "vote_office",
                        fn, fp=f"{office}:{candidate}")

    def close_election(self, tenant, member, office="governor", *,
                       now=None, op_id="", force=False):
        def fn(st, key, moment):
            election = st["politics"]["elections"].get(str(office))
            if not election or election["status"] != "open":
                raise Refuse("no_open_election", office=office)
            if moment < election["closes_at"] and not force:
                raise Refuse("election_still_open",
                             closes_at=election["closes_at"])
            tally: dict[str, int] = {}
            for cand in election["votes"].values():
                tally[cand] = tally.get(cand, 0) + 1
            if not tally:
                election["status"] = "void"
                raise Refuse("no_votes", office=office)
            winner = max(sorted(tally), key=lambda c: tally[c])
            election["status"] = "closed"
            election["winner"] = winner
            st["politics"][office] = {
                "member": winner, "since": moment,
                "term_ends": moment + int(self._policy(tenant)
                                          ["term_days"]) * 86400}
            self._audit(st, "election", key,
                        f"{office}={winner}", moment)
            return {"office": office, "winner": winner,
                    "tally": tally,
                    "term_ends": st["politics"][office]["term_ends"]}
        return self._op(tenant, member, op_id, now, "close_election",
                        fn, fp=f"{office}:{force}")

    def _require_office(self, st, key, office, moment):
        holder = st["politics"].get(office)
        if not holder or holder["member"] != key:
            raise Refuse("not_office_holder", office=office,
                         holder=holder["member"] if holder else None)
        if moment > holder["term_ends"]:
            raise Refuse("term_expired", office=office)

    def set_min_wage(self, tenant, member, amount, *, now=None,
                     op_id=""):
        """Governor enacts wage law inside the band, immediately;
        out-of-band needs a passed referendum law."""
        def fn(st, key, moment):
            self._require_office(st, key, "governor", moment)
            lo, hi = self._policy(tenant)["min_wage_band"]
            amt = int(amount)
            if not lo <= amt <= hi:
                raise Refuse("wage_outside_band", band=[lo, hi],
                             hint="propose a referendum law")
            old = st["politics"]["min_wage"]
            st["politics"]["min_wage"] = amt
            st["politics"]["law_history"].append(
                {"kind": "min_wage", "from": old, "to": amt,
                 "by": key, "via": "governor_decree", "at": moment})
            self._audit(st, "wage_law", key, f"{old}->{amt}", moment)
            return {"min_wage": amt, "previous": old}
        return self._op(tenant, member, op_id, now, "min_wage", fn,
                        fp=str(amount))

    def set_policy_rate(self, tenant, member, rate_pct, *, now=None,
                        op_id=""):
        def fn(st, key, moment):
            self._require_office(st, key, "central_governor", moment)
            lo, hi = self._policy(tenant)["policy_rate_band_pct"]
            rate = float(rate_pct)
            if not lo <= rate <= hi:
                raise Refuse("rate_outside_band", band=[lo, hi],
                             hint="propose a referendum law")
            old = st["politics"]["policy_rate_pct"]
            st["politics"]["policy_rate_pct"] = round(rate, 2)
            st["politics"]["law_history"].append(
                {"kind": "policy_rate", "from": old, "to": rate,
                 "by": key, "via": "central_bank", "at": moment})
            self._audit(st, "policy_rate", key, f"{old}->{rate}",
                        moment)
            return {"policy_rate_pct": round(rate, 2),
                    "previous": old,
                    "savings_apr_pct": max(0.0, rate - float(
                        self._policy(tenant)["savings_spread_pct"]))}
        return self._op(tenant, member, op_id, now, "policy_rate",
                        fn, fp=str(rate_pct))

    def propose_law(self, tenant, member, kind, value, *, now=None,
                    op_id=""):
        """Referendum law: any citizen may propose (incl. repealing
        a governor decree / out-of-band wage or rate); quorum +
        majority enacts."""
        def fn(st, key, moment):
            self._member(st, tenant, key, moment)
            if kind not in ("min_wage", "policy_rate"):
                raise Refuse("unknown_law_kind", kind=kind)
            val = float(value)
            if kind == "min_wage" and not 0 <= val <= 5000:
                raise Refuse("law_value_out_of_range")
            if kind == "policy_rate" and not 0 <= val <= 60:
                raise Refuse("law_value_out_of_range")
            st["seq"] += 1
            lid = f"law:{st['seq']}"
            st["politics"]["laws"][lid] = {
                "id": lid, "kind": kind, "value": val,
                "proposer": key, "status": "open", "votes": {},
                "at": moment}
            return {"law": copy.deepcopy(st["politics"]["laws"][lid])}
        return self._op(tenant, member, op_id, now, "propose_law",
                        fn, fp=f"{kind}:{value}")

    def vote_law(self, tenant, member, law_id, support=True, *,
                 now=None, op_id=""):
        def fn(st, key, moment):
            self._member(st, tenant, key, moment)
            law = st["politics"]["laws"].get(str(law_id))
            if law is None or law["status"] != "open":
                raise Refuse("law_not_open", law_id=law_id)
            law["votes"][key] = bool(support)
            return {"law_id": law_id, "support": bool(support),
                    "votes": len(law["votes"])}
        return self._op(tenant, member, op_id, now, "vote_law", fn,
                        fp=f"{law_id}:{support}")

    def close_law(self, tenant, member, law_id, *, now=None,
                  op_id=""):
        def fn(st, key, moment):
            law = st["politics"]["laws"].get(str(law_id))
            if law is None or law["status"] != "open":
                raise Refuse("law_not_open", law_id=law_id)
            yes = sum(1 for v in law["votes"].values() if v)
            total = len(law["votes"])
            quorum = max(1, math.ceil(
                len(st["members"]) * int(self._policy(tenant)
                                         ["referendum_quorum_pct"])
                / 100))
            passed = total >= quorum and yes * 2 > total
            law["status"] = "passed" if passed else "failed"
            law["yes"], law["total"], law["quorum"] = yes, total, quorum
            if passed:
                if law["kind"] == "min_wage":
                    old = st["politics"]["min_wage"]
                    st["politics"]["min_wage"] = int(law["value"])
                else:
                    old = st["politics"]["policy_rate_pct"]
                    st["politics"]["policy_rate_pct"] = round(
                        law["value"], 2)
                st["politics"]["law_history"].append(
                    {"kind": law["kind"], "from": old,
                     "to": law["value"], "by": law["proposer"],
                     "via": "referendum", "at": moment})
                self._audit(st, "law_passed", key, law_id, moment)
            return {"law": copy.deepcopy(law), "passed": passed}
        return self._op(tenant, member, op_id, now, "close_law", fn,
                        fp=str(law_id))

    # ── daily hustle missions + streak ──────────────────────────
    _MISSION_POOL = (
        ("work", "Work a shift", 1, 60), ("gig", "Finish a gig", 1, 60),
        ("trade", "Trade on the market", 2, 70),
        ("train", "Train a skill", 1, 50),
        ("study", "Study a session", 1, 50),
        ("need:gym", "Hit the gym", 1, 50),
        ("need:shower", "Freshen up", 1, 30),
        ("save", "Save or buy a bond", 1, 50),
        ("ride", "Ride transport", 1, 40),
        ("business", "Serve customers", 1, 70),
        ("gem", "Dig for gems", 1, 60),
    )

    def _ensure_missions(self, st, tenant, key, rec, day):
        if rec["missions"]["date"] == day and rec["missions"]["items"]:
            return
        rng = _rng("missions", tenant, key, day)
        items = [{"event": e, "title": t, "target": n,
                  "progress": 0, "reward": r, "claimed": False}
                 for e, t, n, r in rng.sample(
                     list(self._MISSION_POOL), 3)]
        rec["missions"]["date"] = day
        rec["missions"]["items"] = items

    def missions(self, tenant, member, *, now=None):
        st = self.state(tenant)
        key = canonical_member_key(member)
        moment = float(now if now is not None else time.time())
        rec = self._member(st, tenant, key, moment)
        day = local_date(self._cfg(tenant)["timezone"], moment)
        self._ensure_missions(st, tenant, key, rec, day)
        return {"ok": True, "day": day,
                "missions": copy.deepcopy(rec["missions"])}

    def claim_missions(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            day = local_date(self._cfg(tenant)["timezone"], moment)
            self._ensure_missions(st, tenant, key, rec, day)
            claimed, total = [], 0
            for item in rec["missions"]["items"]:
                if not item["claimed"] and \
                        item["progress"] >= item["target"]:
                    item["claimed"] = True
                    claimed.append(item["event"])
                    total += item["reward"]
            if not claimed:
                raise Refuse("no_missions_complete",
                             missions=copy.deepcopy(rec["missions"]))
            bonus = 0
            if all(i["claimed"] for i in rec["missions"]["items"]):
                # Full clear: streak day (consecutive local days).
                from datetime import date, timedelta
                today = date.fromisoformat(day)
                last = rec["missions"]["last_streak_date"]
                if last == day:
                    pass
                elif last and date.fromisoformat(last) == \
                        today - timedelta(days=1):
                    rec["missions"]["streak"] += 1
                else:
                    rec["missions"]["streak"] = 1
                rec["missions"]["last_streak_date"] = day
                rec["missions"]["best_streak"] = max(
                    rec["missions"]["best_streak"],
                    rec["missions"]["streak"])
                bonus = 50 + 10 * min(rec["missions"]["streak"], 10)
            payout = total + bonus
            self._transfer(st, "treasury", self._cash(key), payout,
                           "hustle missions", moment)
            return {"claimed": claimed, "reward": total,
                    "streak_bonus": bonus, "payout": payout,
                    "streak": rec["missions"]["streak"],
                    "missions": copy.deepcopy(rec["missions"])}
        return self._op(tenant, member, op_id, now, "missions", fn)

    # ── gem hunt ────────────────────────────────────────────────
    def gem_spots(self, tenant, *, now=None):
        st = self.state(tenant)
        moment = float(now if now is not None else time.time())
        day = local_date(self._cfg(tenant)["timezone"], moment)
        return {"ok": True, "day": day,
                "spots": [{"district": d["id"], "name": d["name"]}
                          for d in st["world"]["districts"]],
                "rarities": copy.deepcopy(GEM_RARITIES)}

    def dig_gems(self, tenant, member, district, *, now=None,
                 op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            self._decay(st, rec, moment)
            day = local_date(self._cfg(tenant)["timezone"], moment)
            if rec["daily"]["date"] != day:
                rec["daily"] = {"date": day, "gigs": [], "digs": []}
            target = next((d for d in st["world"]["districts"]
                           if d["id"] == str(district) or
                           d["name"].lower()
                           == str(district).lower()), None)
            if target is None:
                raise Refuse("unknown_district", district=district)
            if target["id"] in rec["daily"]["digs"]:
                raise Refuse("spot_dug_today",
                             district=target["name"])
            if len(rec["daily"]["digs"]) >= int(
                    self._policy(tenant)["max_digs_per_day"]):
                raise Refuse("dig_daily_limit")
            if rec["district"] != target["id"]:
                raise Refuse("not_in_district",
                             district=target["name"],
                             hint="ride or walk there first")
            if rec["needs"]["energy"] < 12:
                raise Refuse("too_tired")
            rng = _rng("gem", tenant, key, day, target["id"])
            roll, found, acc = rng.random(), None, 0.0
            for rarity, spec in GEM_RARITIES.items():
                acc += spec["chance"]
                if roll < acc:
                    found = rarity
                    break
            rec["daily"]["digs"].append(target["id"])
            rec["needs"]["energy"] -= 12
            rec["needs"]["hygiene"] = max(
                0.0, rec["needs"]["hygiene"] - 10)
            if found:
                rec["gems"][found] = rec["gems"].get(found, 0) + 1
            self._progress(st, tenant, key, rec, "gem", moment)
            return {"district": target["name"], "found": found,
                    "value": GEM_RARITIES[found]["value"]
                    if found else 0,
                    "gems": dict(rec["gems"]),
                    "needs": self._needs_view(rec)}
        return self._op(tenant, member, op_id, now, "dig", fn,
                        fp=str(district))

    def sell_gem(self, tenant, member, rarity, qty=1, *, now=None,
                 op_id=""):
        def fn(st, key, moment):
            if rarity not in GEM_RARITIES:
                raise Refuse("unknown_rarity", rarity=rarity)
            rec = self._member(st, tenant, key, moment)
            n = int(qty)
            if rec["gems"].get(rarity, 0) < n or n <= 0:
                raise Refuse("not_enough_gems",
                             have=rec["gems"].get(rarity, 0))
            proceeds = GEM_RARITIES[rarity]["value"] * n
            self._transfer(st, "market_float", self._cash(key),
                           proceeds, f"gem:{rarity}", moment)
            rec["gems"][rarity] -= n
            if rec["gems"][rarity] == 0:
                del rec["gems"][rarity]
            return {"rarity": rarity, "qty": n, "proceeds": proceeds,
                    "gems": dict(rec["gems"])}
        return self._op(tenant, member, op_id, now, "sell_gem", fn,
                        fp=f"{rarity}:{qty}")

    def claim_gem_set(self, tenant, member, *, now=None, op_id=""):
        def fn(st, key, moment):
            rec = self._member(st, tenant, key, moment)
            have = [r for r in GEM_RARITIES if rec["gems"].get(r)]
            if len(have) < 4:
                raise Refuse("set_incomplete", have=have, need=4)
            for rarity in have[:4]:
                rec["gems"][rarity] -= 1
                if rec["gems"][rarity] == 0:
                    del rec["gems"][rarity]
            bonus = 1500
            self._transfer(st, "market_float", self._cash(key),
                           bonus, "gem set bonus", moment)
            return {"set": have[:4], "bonus": bonus,
                    "gems": dict(rec["gems"])}
        return self._op(tenant, member, op_id, now, "gem_set", fn)

    # ── daily tick ──────────────────────────────────────────────
    def advance(self, tenant, member="system", *, now=None,
                op_id=""):
        """Advance the living world to ``now``: needs decay, then
        one daily settlement per unprocessed tenant-local day
        (rent/arrears/eviction, savings interest at the central
        bank's rate, staff/driver wages from tills, business +
        transport trading, market drift/spoilage, furniture/home
        wear, expired terms).  Day-bucketed + receipt-idempotent:
        a duplicate firing settles nothing twice."""
        def fn(st, key, moment):
            cfg = self._cfg(tenant)
            pol = self._policy(tenant)
            if st["members"]:
                self._ensure_float(st, tenant, moment)
            today = local_date(cfg["timezone"], moment)
            for rec in st["members"].values():
                self._decay(st, rec, moment)
            settled = []
            # Settle each day after the last processed one, capped
            # at 31 days of catch-up per firing.
            from datetime import date, timedelta
            processed = st["processed_days"]
            if processed:
                start = date.fromisoformat(processed[-1]) + \
                    timedelta(days=1)
            else:
                start = date.fromisoformat(today)
            day = start
            summary = {"rent": 0, "evictions": 0, "interest": 0,
                       "wages": 0, "business_revenue": 0,
                       "transport_revenue": 0, "spoiled": 0}
            while day <= date.fromisoformat(today) and \
                    len(settled) < 31:
                day_s = day.isoformat()
                if day_s not in processed:
                    self._settle_day(st, tenant, day_s, moment,
                                     summary)
                    processed.append(day_s)
                    settled.append(day_s)
                day += timedelta(days=1)
            st["processed_days"] = processed[-400:]
            st["last_tick_at"] = moment
            # Expired office terms vacate.
            for office in ("governor", "central_governor"):
                holder = st["politics"][office]
                if holder and moment > holder["term_ends"]:
                    st["politics"][office] = None
            if settled:
                self._audit(st, "tick", key,
                            f"settled {settled}", moment)
            return {"settled_days": settled, "today": today,
                    **summary,
                    "conservation": self.conservation(tenant)}
        return self._op(tenant, member, op_id, now, "advance", fn)

    def _settle_day(self, st, tenant, day, moment, summary):
        pol = self._policy(tenant)
        if self._stage is not None:
            # Day-keyed ledger leg ids for everything this
            # settlement moves (see _leg_id).
            self._stage["day"] = day
        # Market drift (mean-reverting, seeded) + demand reset.
        for good in st["world"]["goods"]:
            rng = _rng("drift", tenant, day, good["id"])
            drift = rng.uniform(-0.08, 0.08) + 0.002 * good["demand"]
            revert = (good["base_price"] - good["price"]) \
                / max(1, good["base_price"]) * 0.1
            good["price"] = max(5, int(round(
                good["price"] * (1 + drift + revert))))
            good["demand"] = 0
        rate = st["politics"]["policy_rate_pct"]
        savings_apr = max(0.0, rate - float(pol["savings_spread_pct"]))
        for key, rec in st["members"].items():
            # Rent / arrears / eviction.
            home = next(h for h in st["world"]["homes"]
                        if h["id"] == rec["home"]["tier"])
            if home["rent"] > 0:
                cash = self._acct_balance(st, self._cash(key))
                if cash >= home["rent"] and rec["home"]["arrears"] == 0:
                    self._transfer(st, self._cash(key), "landlord",
                                   home["rent"], "daily rent", moment)
                    summary["rent"] += home["rent"]
                else:
                    rec["home"]["arrears"] += home["rent"]
                    rec["home"]["arrears_days"] = \
                        rec["home"].get("arrears_days", 0) + 1
                    if rec["home"]["arrears_days"] > int(
                            pol["rent_grace_days"]):
                        rec["home"]["tier"] = "street"
                        rec["home"]["arrears"] = 0
                        rec["home"]["arrears_days"] = 0
                        summary["evictions"] += 1
                        self._audit(st, "evict", key, day, moment)
            else:
                rec["home"]["arrears_days"] = 0
            # Wear.
            rec["home"]["condition"] = max(
                0, rec["home"]["condition"] - 1)
            for furn in rec["home"]["furniture"].values():
                furn["condition"] = max(0, furn["condition"] - 1)
            # Savings interest from the central bank, capped at
            # what it holds.  A bank-blacklisted vault cannot
            # receive deposits (canonical law), so interest lands
            # in the wallet instead of refusing the whole tick.
            savings = self._acct_balance(st, self._savings(key))
            if savings > 0 and savings_apr > 0:
                interest = min(
                    int(savings * savings_apr / 100 / 365),
                    self._acct_balance(st, "central_bank"))
                if interest > 0:
                    dst, reason = self._savings(key), \
                        "savings interest"
                    if self.bound:
                        check = getattr(self.economy,
                                        "bank_blacklist", None)
                        if check is not None and check(
                                tenant, key,
                                now=moment) is not None:
                            dst, reason = self._cash(key), \
                                "savings interest (vault " \
                                "blacklisted)"
                    self._transfer(st, "central_bank", dst,
                                   interest, reason, moment)
                    summary["interest"] += interest
            # Perishable spoilage.
            for good in st["world"]["goods"]:
                if not good["perishable"]:
                    continue
                inv = rec["inventory"].get(good["id"])
                if inv and inv["qty"] > 0:
                    spoiled = inv["qty"] // 10
                    if spoiled:
                        inv["qty"] -= spoiled
                        summary["spoiled"] += spoiled
                        if inv["qty"] == 0:
                            rec["inventory"].pop(good["id"], None)
        # Businesses trade + pay staff from the till.
        for biz in st["businesses"].values():
            if biz["stock"] > 0:
                result = self._serve_business(st, tenant, biz, day,
                                              moment)
                summary["business_revenue"] += result["revenue"]
            wage = max(BUSINESS_TYPES[biz["type"]]["staff_wage"],
                       st["politics"]["min_wage"]) * biz["staff"]
            biz["staff_wage"] = wage // biz["staff"] \
                if biz["staff"] else biz["staff_wage"]
            if wage:
                till = self._acct_balance(st, biz["till_account"])
                paid = min(till, wage + biz["wage_debt"])
                if paid:
                    self._transfer(st, biz["till_account"],
                                   "npc_customers", paid,
                                   "staff wages", moment)
                    summary["wages"] += paid
                biz["wage_debt"] = wage + biz["wage_debt"] - paid
                if biz["wage_debt"] > wage * 3 and biz["staff"]:
                    biz["staff"] -= 1  # unpaid staff walk
                    self._audit(st, "staff_quit", biz["owner"],
                                biz["id"], moment)
        # Transport companies run routes + pay drivers/upkeep.
        for co in st["companies"].values():
            fleet = [v for v in co["vehicles"] if v["condition"] > 0]
            if fleet and co["drivers"] >= 1:
                rng = _rng("routes", tenant, co["id"], day)
                capacity = sum(VEHICLE_TYPES[v["type"]]["capacity"]
                               for v in fleet)
                demand_factor = max(0.2, 1.4 - co["fare"] / 100)
                riders = int(min(capacity * min(co["drivers"],
                                                 len(fleet)) * 3,
                                 capacity * demand_factor
                                 * rng.uniform(0.7, 1.2)))
                revenue = min(
                    riders * co["fare"],
                    self._acct_balance(st, "npc_customers"))
                if revenue:
                    self._transfer(st, "npc_customers",
                                   co["till_account"], revenue,
                                   "route revenue", moment)
                    summary["transport_revenue"] += revenue
                    co["rides"] += riders
                for v in fleet:
                    v["condition"] = max(0, v["condition"] - 3)
            upkeep = sum(VEHICLE_TYPES[v["type"]]["upkeep"]
                         for v in co["vehicles"])
            driver_wage = max(80, st["politics"]["min_wage"]) \
                * co["drivers"]
            due = upkeep + driver_wage
            if due and co["owner"] is not None:
                till = self._acct_balance(st, co["till_account"])
                paid = min(till, due + co["wage_debt"])
                if paid:
                    self._transfer(st, co["till_account"],
                                   "npc_customers", paid,
                                   "transport costs", moment)
                    summary["wages"] += paid
                co["wage_debt"] = due + co["wage_debt"] - paid
            elif due:  # NPC companies settle from their own till
                till = self._acct_balance(st, co["till_account"])
                paid = min(till, due)
                if paid:
                    self._transfer(st, co["till_account"],
                                   "npc_customers", paid,
                                   "transport costs", moment)

    # ── menus / intents / dispatch ──────────────────────────────
    def menu(self, tenant, member, *, now=None):
        st = self.state(tenant)
        key = canonical_member_key(member)
        moment = float(now if now is not None else time.time())
        rec = self._member(st, tenant, key, moment)
        self._decay(st, rec, moment)
        cfg = self._cfg(tenant)
        world = (cfg.get("theme") or {}).get("world_name", "The Arena")
        n = self._needs_view(rec)
        bal = self.balance(tenant, key)
        menu = Menu(
            id="life_menu", title=f"🏙 {world} Life",
            body=(f"⚡{n['energy']:.0f} 🧼{n['hygiene']:.0f} "
                  f"🎉{n['fun']:.0f} 💪{n['fitness']:.0f} · "
                  f"cash {bal['cash']} · {rec['home']['tier']} · "
                  f"min wage {st['politics']['min_wage']} · "
                  f"rate {st['politics']['policy_rate_pct']}%"),
            actions=[
                MenuAction("life_needs", "❤️ Needs", "arena_life_needs"),
                MenuAction("life_career", "💼 Career", "arena_life_career"),
                MenuAction("life_gigs", "🧰 Gigs", "arena_life_gigs"),
                MenuAction("life_market", "🛒 Market", "arena_life_market"),
                MenuAction("life_home", "🏠 Home", "arena_life_home"),
                MenuAction("life_business", "🏪 Business",
                           "arena_life_business"),
                MenuAction("life_transport", "🚌 Transport",
                           "arena_life_transport"),
                MenuAction("life_bank", "🏦 Bank", "arena_life_bank"),
                MenuAction("life_missions", "🔥 Hustle missions",
                           "arena_life_missions"),
                MenuAction("life_gems", "💎 Gem hunt", "arena_life_gems"),
            ])
        return {"ok": True, **menu_payloads(menu),
                "status": self.status(tenant, key, now=moment)}

    def dispatch(self, tenant, member, intent, args=None, *,
                 now=None, op_id=""):
        """Route a declared intent (or menu action id) + args to
        the department.  This is the one seam an integrator wires
        to commands/buttons; every route lands in the same code."""
        args = list(args or [])
        name = str(intent).strip().lower()
        aliases = {}
        for entry in LIFE_SIM_INTENTS:
            aliases[entry["name"]] = entry["name"]
            for alias in entry["aliases"]:
                aliases[alias] = entry["name"]
        name = aliases.get(name, name)
        a = lambda i, default="": args[i] if i < len(args) else default
        kw = {"now": now, "op_id": op_id}
        try:
            if name == "arena_life":
                return self.menu(tenant, member, now=now)
            if name == "arena_life_needs":
                return self.needs_action(tenant, member, a(0, "eat"),
                                         **kw) if args else \
                    {"ok": True, "needs": self.status(
                        tenant, member, now=now)["needs"],
                     "actions": copy.deepcopy(NEED_ACTIONS)}
            if name == "arena_life_career":
                verb = a(0, "status")
                if verb == "apply":
                    return self.apply_career(tenant, member, a(1), **kw)
                if verb == "work":
                    return self.work_shift(tenant, member, **kw)
                if verb == "promote":
                    return self.promote(tenant, member, **kw)
                return {"ok": True, "tracks": copy.deepcopy(
                    CAREER_TRACKS), "career": self.status(
                        tenant, member, now=now)["career"]}
            if name == "arena_life_study":
                verb = a(0, "status")
                if verb == "train":
                    return self.train(tenant, member, a(1), **kw)
                if verb == "enroll":
                    return self.enroll(tenant, member, a(1),
                                       a(2, "general"), **kw)
                if verb == "study":
                    return self.study(tenant, member, **kw)
                return {"ok": True, "skills": list(SKILLS),
                        "degrees": copy.deepcopy(DEGREES)}
            if name == "arena_life_gigs":
                verb = a(0, "board")
                if verb == "do":
                    return self.do_gig(tenant, member, a(1), **kw)
                if verb == "post":
                    return self.post_gig(tenant, member,
                                         " ".join(args[2:]) or "Gig",
                                         int(a(1, "0")), **kw)
                if verb == "take":
                    return self.take_posted_gig(tenant, member, a(1),
                                                **kw)
                return self.gig_board(tenant, member, now=now)
            if name == "arena_life_market":
                verb = a(0, "list")
                if verb == "buy":
                    return self.buy_good(tenant, member, a(1),
                                         int(a(2, "1")), **kw)
                if verb == "sell":
                    return self.sell_good(tenant, member, a(1),
                                          int(a(2, "1")), **kw)
                return self.market(tenant, member, now=now)
            if name == "arena_life_home":
                verb = a(0, "status")
                if verb == "move":
                    return self.move_home(tenant, member, a(1), **kw)
                if verb == "rent":
                    return self.pay_rent(tenant, member, **kw)
                if verb == "furniture":
                    return self.buy_furniture(tenant, member, a(1),
                                              **kw)
                if verb == "repair":
                    return self.repair(tenant, member, a(1, "home"),
                                       **kw)
                return {**self.homes(tenant), "mine": self.status(
                    tenant, member, now=now)["home"]}
            if name == "arena_life_business":
                verb = a(0, "status")
                if verb == "found":
                    return self.found_business(tenant, member, a(1),
                                               " ".join(args[2:]),
                                               **kw)
                if verb == "hire":
                    return self.hire_staff(tenant, member,
                                           int(a(1, "1")), **kw)
                if verb == "price":
                    return self.set_price(tenant, member,
                                          float(a(1, "1")), **kw)
                if verb == "stock":
                    return self.stock_business(tenant, member,
                                               int(a(1, "10")), **kw)
                if verb == "serve":
                    return self.serve_business(tenant, member, **kw)
                if verb == "collect":
                    return self.collect_till(tenant, member, **kw)
                return self.business_status(tenant, member)
            if name == "arena_life_transport":
                verb = a(0, "list")
                if verb == "ride":
                    return self.ride(tenant, member,
                                     " ".join(args[1:]), **kw)
                if verb == "walk":
                    return self.walk(tenant, member,
                                     " ".join(args[1:]), **kw)
                if verb == "found":
                    return self.found_transport(
                        tenant, member, " ".join(args[1:]), **kw)
                if verb == "vehicle":
                    return self.buy_vehicle(tenant, member,
                                            a(1, "minibus"), **kw)
                if verb == "driver":
                    return self.hire_driver(tenant, member,
                                            int(a(1, "1")), **kw)
                if verb == "fare":
                    return self.set_fare(tenant, member,
                                         int(a(1, "40")), **kw)
                if verb == "collect":
                    return self.collect_transport(tenant, member, **kw)
                if verb == "repair":
                    return self.repair_vehicle(tenant, member, **kw)
                return self.transport(tenant)
            if name == "arena_life_bank":
                verb = a(0, "status")
                if verb == "deposit":
                    return self.deposit(tenant, member, int(a(1, "0")),
                                        **kw)
                if verb == "withdraw":
                    return self.withdraw(tenant, member, int(a(1, "0")),
                                         **kw)
                if verb == "bond":
                    return self.buy_bond(tenant, member, int(a(1, "0")),
                                         int(a(2, "30")), **kw)
                if verb == "redeem":
                    return self.redeem_bond(tenant, member, a(1), **kw)
                return self.bank_status(tenant, member)
            if name == "arena_life_missions":
                if a(0) == "claim":
                    return self.claim_missions(tenant, member, **kw)
                return self.missions(tenant, member, now=now)
            if name == "arena_life_gems":
                verb = a(0, "spots")
                if verb == "dig":
                    return self.dig_gems(tenant, member,
                                         " ".join(args[1:]), **kw)
                if verb == "sell":
                    return self.sell_gem(tenant, member, a(1),
                                         int(a(2, "1")), **kw)
                if verb == "set":
                    return self.claim_gem_set(tenant, member, **kw)
                return self.gem_spots(tenant, now=now)
            if name == "arena_life_politics":
                verb = a(0, "status")
                if verb == "nominate":
                    return self.nominate(tenant, member,
                                         a(1, "governor"), **kw)
                if verb == "vote":
                    return self.vote_office(tenant, member, a(1), a(2),
                                            **kw)
                if verb == "close":
                    # No force from the member surface: an
                    # election closes when its window ends.
                    return self.close_election(tenant, member,
                                               a(1, "governor"), **kw)
                if verb == "wage":
                    return self.set_min_wage(tenant, member,
                                             int(a(1, "0")), **kw)
                if verb == "rate":
                    return self.set_policy_rate(tenant, member,
                                                float(a(1, "0")), **kw)
                if verb == "law":
                    return self.propose_law(tenant, member, a(1),
                                            float(a(2, "0")), **kw)
                if verb == "vote_law":
                    return self.vote_law(tenant, member, a(1),
                                         a(2, "yes") != "no", **kw)
                if verb == "close_law":
                    return self.close_law(tenant, member, a(1), **kw)
                return self.politics(tenant)
        except (ValueError, TypeError) as exc:
            return {"ok": False, "reason": "bad_args",
                    "detail": str(exc)[:160]}
        return {"ok": False, "reason": "unknown_intent",
                "intent": intent,
                "intents": [i["name"] for i in LIFE_SIM_INTENTS]}


# -- wave-49 naming: legacy aliases (hidden, not catalogued) -------
import sys as _sys

_sys.modules.setdefault(__package__ + ".lagos_life",
                        _sys.modules[__name__])
_LEGACY_NAMES = {"LagosLife": LifeSim,
                 "LAGOS_LIFE_INTENTS": LIFE_SIM_INTENTS,
                 "lagos_canonical_account": life_canonical_account}


def __getattr__(name: str):  # PEP 562 legacy name aliases
    if name in _LEGACY_NAMES:
        return _LEGACY_NAMES[name]
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")
