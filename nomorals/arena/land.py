"""Land department: districts, plots, buildings, rent, blackmarket.

Wave 29 (builder B).  The living-world-class surface has land districts
with finite plots that sell out, buildings (gem mine, oil rig,
bungalow, duplex, mansion, safehouse, nightclub, hotel), bulk
buy/build-all, gift/sell land, my-plots, rent collection and a
blackmarket.  This module is that whole department as a standalone
system, built to Devon's terms:

* **Global, multi-tenant, presets not law.**  Districts are seeded
  per arena preset (Lagos, London, New York, Tokyo, Dubai, Sao
  Paulo, Mumbai, fantasy, cyberpunk, a neutral global default) and
  a tenant admin can replace districts, taxes, stamp duty, caps and
  every rate, or simply rename regions and get districts generated
  from them.  Nothing is hardcoded to one country; currency/locale/
  timezone come from the tenant's arena config (display + local
  rent days), money itself is canonical sparks.
* **Real scarcity.**  Each district has a finite plot supply.
  Plots are seeded (size, quality, trait, price/rent multipliers
  are a pure function of tenant+district+index), price escalates
  as the district fills (sequentially, even inside one bulk buy),
  districts sell out, and a seeded daily market index moves prices
  and rent.  Admins can release a new phase of plots; the
  blackmarket can subdivide off-books, capped, at a risk.
* **One money supply, exactly once.**  Sparks move only through
  the canonical :class:`GroupEconomy` ledger with derived op_ids;
  every mutation is receipt-idempotent (retry returns the original
  result, moves nothing twice), serialized per tenant under a file
  lock, and validated fully before any money leg runs.  Bulk buys
  are atomic; build-all/buy-all-affordable are deterministic
  best-effort with per-plot skip reasons, still one debit leg.
  Stamp duty and taxes land in the group treasury.
* **Clean/dirty + heat compose, never fork.**  Land purchases can
  require clean money via an injected ``clean_balance_hook`` (the
  integrator wires the arena wallet); rent/blackmarket results
  carry ``effects`` intents (dirty amount, heat) for the arena to
  apply under the same op_id.  Standalone, the amounts are still
  reported honestly; no second dirty ledger is invented here.
* **Buttons + numbered fallback.**  Declared command catalog and
  dynamic menus (districts, buildings, my plots, blackmarket,
  listings) render through the arena menu model: WhatsApp
  buttons/list, Telegram inline keyboard, numbered text always.
  A text dispatch surface parses every verb for the integrator.

State is one ``land.json`` per tenant beside ``arena.json`` (same
collision-proof stem, tenant stamped inside).  No network anywhere;
fake transport only in tests.  Integrator wiring (shared command
registries, arena dirty/heat application, tick notifications) is
documented in git history — this module edits no shared
file and needs none to operate standalone.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ..community.department import safe_group_stem
from ..community.group_economy import CURRENCY_DISCLAIMER, GroupEconomy, canonical_member_key
from ..community.tenancy import Principal, can, tenant_id_of
from .clock import local_date
from .config import format_money, resolve_config, validate_patch
from .menus import Menu, MenuAction, render_numbered, render_telegram, render_whatsapp

__all__ = [
    "BUILDINGS", "DISTRICT_PRESETS", "DISTRICT_TIERS",
    "LAND_COMMANDS", "LAND_DEFAULTS", "LAND_MENUS",
    "LandError", "LandOffice", "build_land_menu",
    "catalog_entries", "dispatch_land", "dispatch_land_action",
    "land_menu", "resolve_land_command",
    "parse_land_reply", "seeded_market_index",
]

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host
    fcntl = None  # type: ignore[assignment]

_DATA_DIR = Path.home() / ".devon" / "arena"
_ADMIN_ALIASES = {"admin": "group_admin",
                  "group_owner": "group_owner",
                  "group_admin": "group_admin",
                  "moderator": "moderator", "member": "member",
                  "system_owner": "system_owner"}


class LandError(RuntimeError):
    """Malformed land call (bad tenant, unreadable state...)."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


# ── catalog data ─────────────────────────────────────────────────
# zone: residential | commercial | industrial | nightlife | any
# dirty_share: fraction of this building's rent that arrives dirty
# volatility: seeded daily yield variance (occupancy / extraction)
BUILDINGS: tuple[dict[str, Any], ...] = (
    {"id": "bungalow", "name": "Bungalow", "icon": "🏡",
     "cost": 1200, "rent_per_day": 45, "upkeep_per_day": 4,
     "prestige": 5, "zone": "residential", "build_hours": 2,
     "dirty_share": 0.0, "heat_per_day": 0.0, "volatility": 0.03,
     "district_cap": None, "aliases": ["bung", "house"],
     "blurb": "Steady starter home; tenants pay like clockwork."},
    {"id": "duplex", "name": "Duplex", "icon": "🏘️",
     "cost": 3000, "rent_per_day": 110, "upkeep_per_day": 12,
     "prestige": 12, "zone": "residential", "build_hours": 4,
     "dirty_share": 0.0, "heat_per_day": 0.0, "volatility": 0.03,
     "district_cap": None, "aliases": ["dup"],
     "blurb": "Two units, two rents, one roof."},
    {"id": "mansion", "name": "Mansion", "icon": "🏰",
     "cost": 9000, "rent_per_day": 320, "upkeep_per_day": 40,
     "prestige": 40, "zone": "residential", "build_hours": 12,
     "dirty_share": 0.0, "heat_per_day": 0.0, "volatility": 0.05,
     "district_cap": 6, "aliases": ["mans"],
     "blurb": "Prestige address; rich tenants, richer rent."},
    {"id": "gemmine", "name": "Gem Mine", "icon": "💎",
     "cost": 6000, "rent_per_day": 260, "upkeep_per_day": 30,
     "prestige": 18, "zone": "industrial", "build_hours": 8,
     "dirty_share": 0.25, "heat_per_day": 0.2, "volatility": 0.35,
     "district_cap": 8, "aliases": ["gem", "mine", "gem_mine"],
     "blurb": "Volatile extraction; some stones never see a ledger."},
    {"id": "oilrig", "name": "Oil Rig", "icon": "🛢️",
     "cost": 12000, "rent_per_day": 520, "upkeep_per_day": 70,
     "prestige": 30, "zone": "industrial", "build_hours": 16,
     "dirty_share": 0.15, "heat_per_day": 0.3, "volatility": 0.28,
     "district_cap": 6, "aliases": ["oil", "rig", "oil_rig"],
     "blurb": "Black gold; big yield, bigger variance."},
    {"id": "safehouse", "name": "Safehouse", "icon": "🕶️",
     "cost": 4000, "rent_per_day": 90, "upkeep_per_day": 8,
     "prestige": 8, "zone": "any", "build_hours": 3,
     "dirty_share": 0.8, "heat_per_day": -0.5, "volatility": 0.08,
     "district_cap": None, "aliases": ["safe", "safe_house"],
     "blurb": "Quiet tenants, cash rent, heat cools around it."},
    {"id": "nightclub", "name": "Nightclub", "icon": "🪩",
     "cost": 8000, "rent_per_day": 380, "upkeep_per_day": 45,
     "prestige": 35, "zone": "nightlife", "build_hours": 10,
     "dirty_share": 0.5, "heat_per_day": 0.6, "volatility": 0.22,
     "district_cap": 5, "aliases": ["club", "night_club"],
     "blurb": "Door money and bottle money; half of it dirty."},
    {"id": "hotel", "name": "Hotel", "icon": "🏨",
     "cost": 20000, "rent_per_day": 850, "upkeep_per_day": 110,
     "prestige": 60, "zone": "commercial", "build_hours": 24,
     "dirty_share": 0.05, "heat_per_day": 0.0, "volatility": 0.15,
     "district_cap": 4, "aliases": ["hot"],
     "blurb": "Occupancy swings, but the house always collects."},
)
_BUILDING_BY_ID = {b["id"]: b for b in BUILDINGS}

#: District tiers: base plot price + rent multiplier at index 1.0.
DISTRICT_TIERS: dict[str, dict[str, Any]] = {
    "prime": {"base_price": 10000, "rent_mult": 1.8},
    "standard": {"base_price": 4000, "rent_mult": 1.25},
    "emerging": {"base_price": 1500, "rent_mult": 1.0},
    "frontier": {"base_price": 600, "rent_mult": 0.8},
}

_R = ("residential", "commercial", "nightlife")
_M = ("residential", "commercial", "industrial", "nightlife")
_I = ("industrial", "commercial")
_H = ("residential",)


def _d(name: str, tier: str, plots: int,
       zones: tuple[str, ...]) -> dict[str, Any]:
    return {"name": name, "tier": tier, "plots": plots,
            "zones": list(zones)}


#: District seeds per arena preset.  A starting map a tenant admin
#: edits or replaces; the neutral "global" set is the default and
#: no preset is privileged in code.
DISTRICT_PRESETS: dict[str, tuple[dict[str, Any], ...]] = {
    "global": (
        _d("Harbourfront", "prime", 12, _R),
        _d("Old Town", "standard", 20, _M),
        _d("Uptown", "emerging", 28, _H),
        _d("Outskirts", "frontier", 40, _I)),
    "empire_wat": (
        _d("Victoria Island", "prime", 12, _R),
        _d("Lekki", "standard", 20, _M),
        _d("Ikeja", "emerging", 28, _H),
        _d("Apapa", "frontier", 40, _I)),
    "nigeria_gta": (
        _d("Lagos Island", "prime", 12, _R),
        _d("Mainland", "standard", 20, _M),
        _d("Abuja", "emerging", 28, _H),
        _d("PH City", "frontier", 40, _I)),
    "london": (
        _d("Westminster", "prime", 12, _R),
        _d("Camden", "standard", 20, _M),
        _d("Greenwich", "emerging", 28, _H),
        _d("Docklands", "frontier", 40, _I)),
    "new_york": (
        _d("Manhattan", "prime", 12, _R),
        _d("Brooklyn", "standard", 20, _M),
        _d("Queens", "emerging", 28, _H),
        _d("The Bronx", "frontier", 40, _I)),
    "tokyo": (
        _d("Ginza", "prime", 12, _R),
        _d("Shinjuku", "standard", 20, _M),
        _d("Asakusa", "emerging", 28, _H),
        _d("Akihabara", "frontier", 40, _I)),
    "dubai": (
        _d("Downtown", "prime", 12, _R),
        _d("Marina", "standard", 20, _M),
        _d("Jumeirah", "emerging", 28, _H),
        _d("Deira", "frontier", 40, _I)),
    "sao_paulo": (
        _d("Jardins", "prime", 12, _R),
        _d("Centro", "standard", 20, _M),
        _d("Zona Sul", "emerging", 28, _H),
        _d("Zona Leste", "frontier", 40, _I)),
    "mumbai": (
        _d("Bandra", "prime", 12, _R),
        _d("Colaba", "standard", 20, _M),
        _d("Andheri", "emerging", 28, _H),
        _d("Powai", "frontier", 40, _I)),
    "fantasy_realm": (
        _d("High Keep", "prime", 12, _R),
        _d("Market Town", "standard", 20, _M),
        _d("Elvenwood Edge", "emerging", 28, _H),
        _d("Dwarven Deep", "frontier", 40, _I)),
    "cyberpunk": (
        _d("Corporate Plaza", "prime", 12, _R),
        _d("Neon Mile", "standard", 20, _M),
        _d("Old Town", "emerging", 28, _H),
        _d("The Docks", "frontier", 40, _I)),
}

#: Land rates.  ``None`` tax = follow tenant governance tax;
#: ``None`` cap = unlimited (standing economy rule).
LAND_DEFAULTS: dict[str, Any] = {
    "stamp_duty_pct": 2.0,        # on plot purchase / listed buy
    "gift_stamp_pct": 1.0,        # giver pays, on valuation
    "transfer_tax_pct": None,     # seller tax on listed sale
    "rent_tax_pct": None,         # on rent net of upkeep
    "buyback_pct": 70.0,          # instant house buyback of value
    "scarcity_slope": 1.5,        # price += slope * sold_frac^2
    "market_volatility": 0.18,    # seeded daily index swing
    "ground_rent_pct": 0.4,       # vacant plot rent, % price/day
    "rent_catchup_max_days": 30,  # bounded accrual; excess stated
    "register_penalty_pct": 10.0,  # legalising an off-books plot
    "blackmarket_heat": 8.0,
    "blackmarket_dirty_share": 0.6,
    "subdivision_cap_pct": 25.0,  # off-books plots vs supply
    "per_member_plot_cap": None,
    "district_owner_share_cap_pct": None,
    "require_clean_money": True,  # when a clean hook is wired
    "districts": None,            # explicit district list override
    "building_overrides": {},     # {building_id: {field: value}}
}

#: Declared command catalog for the integrator (shared registries
#: are theirs; this is the contract, same shape as arena commands).
LAND_COMMANDS: tuple[dict[str, Any], ...] = (
    {"name": "arena_land", "aliases": ["land", "landmenu"],
     "args": "", "phase": "24/7", "menu": "land_home",
     "blurb": "Land office menu: districts, plots, rent"},
    {"name": "arena_districts", "aliases": ["districts"],
     "args": "", "phase": "24/7", "menu": "land_districts",
     "blurb": "Districts, scarcity, sold-out state, prices"},
    {"name": "arena_plots", "aliases": ["plots"],
     "args": "[district]", "phase": "24/7",
     "menu": "land_districts",
     "blurb": "Available plots in a district"},
    {"name": "arena_buyland", "aliases": ["buyland", "buyplot"],
     "args": "<district|plot> [count|all|all_affordable]",
     "phase": "24/7", "menu": "land_districts",
     "blurb": "Buy a plot (or bulk/all) + stamp duty"},
    {"name": "arena_build", "aliases": ["build"],
     "args": "<building> [plot]", "phase": "24/7",
     "menu": "land_buildings",
     "blurb": "Build/upgrade gemmine/oilrig/bungalow/duplex/"
              "mansion/safehouse/nightclub/hotel"},
    {"name": "arena_buildall", "aliases": ["buildall"],
     "args": "<building>", "phase": "24/7",
     "menu": "land_buildings",
     "blurb": "Build on every eligible empty plot you own"},
    {"name": "arena_giftland", "aliases": ["giftland"],
     "args": "<plot> <member>", "phase": "24/7",
     "menu": "land_myplots", "blurb": "Gift a plot (stamp duty)"},
    {"name": "arena_sellland", "aliases": ["sellland"],
     "args": "<plot> [price]", "phase": "24/7",
     "menu": "land_myplots",
     "blurb": "List a plot for sale, or instant house buyback"},
    {"name": "arena_buylisted", "aliases": ["buylisted"],
     "args": "<plot>", "phase": "24/7", "menu": "land_listings",
     "blurb": "Buy a member's listed plot (tax + stamp duty)"},
    {"name": "arena_myplots", "aliases": ["myplots"],
     "args": "", "phase": "24/7", "menu": "land_myplots",
     "blurb": "Your plots, buildings, valuation, rent due"},
    {"name": "arena_collectrent", "aliases": ["collectrent"],
     "args": "", "phase": "24/7", "menu": "land_home",
     "blurb": "Collect accrued rent (upkeep + tax withheld)"},
    {"name": "arena_blackmarket", "aliases": ["blackmarket"],
     "args": "[buy <offer>|sell <plot>|register <plot>]",
     "phase": "24/7", "menu": "land_blackmarket",
     "blurb": "Off-books deeds, permits, fence sales (heat)"},
    {"name": "arena_landbarons", "aliases": ["landbarons"],
     "args": "", "phase": "24/7", "menu": "land_home",
     "blurb": "Biggest landlords by valuation"},
    {"name": "arena_landconfig", "aliases": ["landconfig"],
     "args": "<json patch>", "phase": "24/7", "menu": "land_home",
     "blurb": "Group-admin land config (districts/tax/stamp)"},
)

#: Static menu tree; dynamic menus (districts/buildings/myplots/
#: blackmarket/listings) are built from live state by the office.
LAND_MENUS: dict[str, dict[str, Any]] = {
    "land_home": {"title": "🏗️ Land office — {world_name}",
                  "actions": [
        ("land_districts", "🗺️ Districts & plots"),
        ("land_myplots", "📜 My plots"),
        ("land_collect", "💰 Collect rent"),
        ("land_buildings", "🏢 Build"),
        ("land_listings", "🏷️ Plots for sale"),
        ("land_blackmarket", "🕵️ Blackmarket"),
        ("land_leaderboard", "👑 Land barons"),
    ]},
}


def _slug(text: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower())
    return slug.strip("-") or "district"


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def seeded_market_index(tenant: str, district_id: str,
                        day: str, volatility: float = 0.18) -> float:
    """Seeded district market index for one local day.

    A decaying sum of the last 14 days' seeded shocks: smooth,
    bounded, a pure function of (tenant, district, day) so every
    surface and replay agrees, and different tenants/districts
    live in different markets.
    """
    try:
        anchor = date.fromisoformat(str(day))
    except ValueError:
        anchor = date(2026, 1, 1)
    total = weight_sum = 0.0
    for back in range(14):
        d = (anchor - timedelta(days=back)).isoformat()
        shock = _rng(tenant, "land-market", district_id, d) \
            .gauss(0.0, 1.0)
        weight = 0.82 ** back
        total += shock * weight
        weight_sum += weight
    index = 1.0 + float(volatility) * (total / weight_sum) * 1.6
    return round(max(0.65, min(1.6, index)), 4)


_TRAITS = ("corner plot", "waterfront", "hill view", "near market",
           "quiet street", "main road frontage", "fertile soil",
           "rocky ground", "old trees", "near transit")


def _plot_spec(tenant: str, district: dict[str, Any],
               index: int) -> dict[str, Any]:
    """Seeded plot identity: same tenant+district+index, same plot
    on every surface, forever; another tenant, another map."""
    rng = _rng(tenant, "land-plot", district["id"], index)
    quality = round(rng.uniform(0.8, 1.45), 3)
    return {
        "plot_id": f"{district['id']}-{index:03d}",
        "district_id": district["id"],
        "district_name": district["name"],
        "index": index,
        "size_sqm": int(rng.uniform(300, 2400)),
        "quality": quality,
        "price_mult": round(quality * rng.uniform(0.92, 1.1), 3),
        "rent_mult": round(quality * rng.uniform(0.9, 1.12), 3),
        "trait": rng.choice(_TRAITS),
    }


def _empty_state() -> dict[str, Any]:
    return {"arena_overrides": {}, "land_overrides": {},
            "plots": {}, "permits": {}, "released": {},
            "blackmarket_consumed": {}, "receipts": {},
            "audit": [], "counters": {}}


def _deep_merge(base: dict[str, Any],
                patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class LandOffice:
    """Standalone land department over one GroupEconomy ledger.

    ``config_provider(tenant) -> arena cfg dict`` lets the
    integrator feed the live arena config (preset/timezone/theme/
    governance tax); standalone, land keeps its own arena
    overrides.  ``clean_balance_hook(tenant, member) -> int`` wires
    clean-money checks; ``tax_rate_provider(tenant, cfg) -> pct``
    wires governance/laws.  Both are read-only hooks.
    """

    def __init__(self, economy: GroupEconomy | None = None, *,
                 data_dir: Path | str | None = None,
                 economy_dir: Path | str | None = None,
                 config_provider: Callable[..., Any] | None = None,
                 clean_balance_hook: Callable[..., Any] | None = None,
                 tax_rate_provider: Callable[..., Any] | None = None
                 ) -> None:
        self.economy = economy or GroupEconomy(economy_dir)
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR
        self.config_provider = config_provider
        self.clean_balance_hook = clean_balance_hook
        self.tax_rate_provider = tax_rate_provider
        self._lock = threading.RLock()

    # ── store (same laws as the arena engine) ───────────────────
    def _path(self, tenant: str) -> Path:
        return self.data_dir / safe_group_stem(tenant) / "land.json"

    def _load(self, tenant: str) -> dict[str, Any]:
        path = self._path(tenant)
        if not path.exists():
            return _empty_state()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LandError(
                f"land state unreadable for {tenant}: {exc}") from exc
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

    def _run(self, tenant: str, op_id: str, now: float | None,
             fn: Callable[..., dict[str, Any]]) -> dict[str, Any]:
        """One serialized, receipt-idempotent land operation.
        Money legs (derived op_ids) run before the state save; a
        crash/retry replays the transition while the ledger dedupes
        every leg — exactly-once end to end."""
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        base_op = str(op_id or uuid.uuid4().hex)
        with self._lock:
            lock_path = self._path(tenant).parent / "land.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a+", encoding="utf-8") as lock_fh:
                if fcntl is not None:
                    fcntl.flock(lock_fh, fcntl.LOCK_EX)
                try:
                    state = self._load(tenant)
                    if op_id and op_id in state["receipts"]:
                        replay = copy.deepcopy(
                            state["receipts"][op_id])
                        replay["duplicate"] = True
                        return replay
                    cfg, land_cfg = self._cfgs(tenant, state)
                    if not cfg.get("enabled", True):
                        result = {"ok": False, "reason": "disabled"}
                    else:
                        try:
                            result = fn(state, cfg, land_cfg,
                                        moment, base_op)
                        except _Refuse as refuse:
                            result = {"ok": False,
                                      "reason": refuse.reason,
                                      **refuse.extra}
                    result.setdefault("ok", True)
                    if op_id:
                        state["receipts"][op_id] = \
                            copy.deepcopy(result)
                        while len(state["receipts"]) > 2000:
                            state["receipts"].pop(
                                next(iter(state["receipts"])))
                    self._save(tenant, state)
                    return result
                finally:
                    if fcntl is not None:
                        fcntl.flock(lock_fh, fcntl.LOCK_UN)

    def _read(self, tenant: str, now: float | None,
              fn: Callable[..., dict[str, Any]]) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._load(tenant)
            cfg, land_cfg = self._cfgs(tenant, state)
            try:
                return fn(state, cfg, land_cfg, moment)
            except _Refuse as refuse:
                return {"ok": False, "reason": refuse.reason,
                        **refuse.extra}

    # ── config ──────────────────────────────────────────────────
    def _cfgs(self, tenant: str, state: dict[str, Any]
              ) -> tuple[dict[str, Any], dict[str, Any]]:
        cfg = None
        if self.config_provider is not None:
            provided = self.config_provider(tenant)
            if isinstance(provided, dict):
                cfg = provided.get("config") \
                    if isinstance(provided.get("config"), dict) \
                    else provided
        if cfg is None:
            cfg = resolve_config(state.get("arena_overrides") or {})
        land_cfg = _deep_merge(
            LAND_DEFAULTS, state.get("land_overrides") or {})
        return cfg, land_cfg

    def config(self, tenant: str, *,
               now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            return {"ok": True,
                    "config": {k: v for k, v in cfg.items()
                               if not k.startswith("_")},
                    "land": land_cfg,
                    "presets": sorted(DISTRICT_PRESETS),
                    "buildings": [b["id"] for b in BUILDINGS]}
        return self._read(tenant, now, fn)

    def _require_admin(self, tenant: str, actor: str,
                       role: str) -> None:
        mapped = _ADMIN_ALIASES.get(
            str(role or "").strip().lower(), str(role or ""))
        principal = Principal(
            user_id=canonical_member_key(actor), role=mapped,
            tenant_id=tenant, source="platform_status",
            verified=True)
        decision = can(principal, "tenant.economy_admin",
                       tenant_id=tenant)
        if not decision.allowed:
            raise _Refuse("not_admin", detail=decision.reason)

    def configure(self, tenant: str, actor: str, role: str,
                  patch: dict[str, Any], *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Group-admin config: arena keys (preset/timezone/theme/
        regions/currency/governance...) plus a ``land`` section
        (districts, stamp duty, taxes, caps, building overrides).
        The tenant's own principals only; system owner refused."""
        def fn(state, cfg, land_cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            if not isinstance(patch, dict) or not patch:
                raise _Refuse("bad_config",
                              detail="patch must be an object")
            arena_patch = {k: v for k, v in patch.items()
                           if k != "land"}
            if arena_patch:
                try:
                    arena_patch = validate_patch(arena_patch)
                except ValueError as exc:
                    raise _Refuse("bad_config",
                                  detail=str(exc)) from exc
                state["arena_overrides"] = _deep_merge(
                    state.get("arena_overrides") or {}, arena_patch)
            if "land" in patch:
                clean = _validate_land_patch(patch["land"])
                state["land_overrides"] = _deep_merge(
                    state.get("land_overrides") or {}, clean)
            self._audit(state, "land_configure", actor,
                        f"keys={sorted(patch)}", moment)
            new_cfg, new_land = self._cfgs(tenant, state)
            return {"ok": True,
                    "config": {k: v for k, v in new_cfg.items()
                               if not k.startswith("_")},
                    "land": new_land,
                    "districts": self._district_rows(
                        tenant, state, new_cfg, new_land, moment)}
        return self._run(tenant, op_id, now, fn)

    def release_plots(self, tenant: str, actor: str, role: str,
                      district_id: str, count: int, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        """Admin releases a new phase: supply grows, seeded plots
        continue the district's sequence, sold-out can reopen."""
        def fn(state, cfg, land_cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            district = self._district(state, cfg, land_cfg,
                                      district_id)
            n = int(count)
            if n <= 0 or n > 1000:
                raise _Refuse("bad_count", count=n)
            released = state.setdefault("released", {})
            released[district["id"]] = int(
                released.get(district["id"]) or 0) + n
            self._audit(state, "land_release", actor,
                        f"district={district['id']} count={n}",
                        moment)
            rows = self._district_rows(tenant, state, cfg,
                                       land_cfg, moment)
            return {"ok": True, "district": next(
                r for r in rows if r["id"] == district["id"]),
                "released": n}
        return self._run(tenant, op_id, now, fn)

    # ── districts / plots / pricing ─────────────────────────────
    def _districts(self, state: dict[str, Any], cfg: dict[str, Any],
                   land_cfg: dict[str, Any]
                   ) -> list[dict[str, Any]]:
        explicit = land_cfg.get("districts")
        if explicit:
            raw = explicit
        else:
            preset = str(cfg.get("preset") or "global")
            if preset == "septorch_wat":  # pre-rename preset key
                preset = "empire_wat"
            raw = DISTRICT_PRESETS.get(preset) \
                or DISTRICT_PRESETS["global"]
            regions = [str(r) for r in (cfg.get("regions") or [])]
            preset_regions = None
            if preset in DISTRICT_PRESETS and preset != "global":
                from .config import PRESETS
                preset_regions = (PRESETS.get(preset) or {}) \
                    .get("regions")
            if regions and preset_regions is not None \
                    and regions != list(preset_regions):
                raw = None  # tenant renamed regions: generate
            elif regions and preset == "global" \
                    and regions != ["North", "South", "East",
                                    "West"]:
                raw = None
            if raw is None:
                tiers = ["prime", "standard", "emerging",
                         "frontier"]
                zones = [_R, _M, _H, _I]
                raw = [_d(name, tiers[min(i, 3)],
                          [12, 20, 28, 40][min(i, 3)],
                          zones[min(i, 3)])
                       for i, name in enumerate(regions[:32])]
        released = state.get("released") or {}
        out, seen = [], set()
        for entry in raw:
            did = _slug(entry.get("id") or entry.get("name"))
            if did in seen:
                continue
            seen.add(did)
            tier = str(entry.get("tier") or "emerging")
            if tier not in DISTRICT_TIERS:
                tier = "emerging"
            base = int(entry.get("base_price")
                       or DISTRICT_TIERS[tier]["base_price"])
            out.append({
                "id": did, "name": str(entry.get("name") or did),
                "tier": tier, "base_price": base,
                "rent_mult": float(entry.get("rent_mult")
                                   or DISTRICT_TIERS[tier]
                                   ["rent_mult"]),
                "plots": int(entry.get("plots") or 20)
                + int(released.get(did) or 0),
                "zones": list(entry.get("zones") or _M),
            })
        return out

    def _district(self, state, cfg, land_cfg,
                  token: Any) -> dict[str, Any]:
        needle = _slug(token)
        districts = self._districts(state, cfg, land_cfg)
        for district in districts:
            if needle in (district["id"], _slug(district["name"])):
                return district
        for district in districts:
            if needle and needle in district["id"]:
                return district
        raise _Refuse("unknown_district", district=str(token),
                      districts=[d["id"] for d in districts])

    def _owned_in(self, state: dict[str, Any],
                  district_id: str) -> list[dict[str, Any]]:
        return [p for p in (state.get("plots") or {}).values()
                if p.get("district_id") == district_id]

    def _scarcity_mult(self, land_cfg, district, owned_count: int
                       ) -> float:
        supply = max(1, int(district["plots"]))
        frac = min(1.0, owned_count / supply)
        return 1.0 + float(land_cfg["scarcity_slope"]) * frac ** 2

    def _price(self, tenant, state, cfg, land_cfg, district, spec,
               moment: float, owned_count: int | None = None
               ) -> int:
        if owned_count is None:
            owned_count = len(self._owned_in(state, district["id"]))
        day = local_date(cfg["timezone"], moment)
        index = seeded_market_index(
            tenant, district["id"], day,
            float(land_cfg["market_volatility"]))
        price = district["base_price"] * spec["price_mult"] \
            * self._scarcity_mult(land_cfg, district, owned_count) \
            * index
        return max(1, int(round(price)))

    def _building(self, land_cfg, token: Any) -> dict[str, Any]:
        needle = re.sub(r"[^a-z0-9]", "",
                        str(token or "").lower())
        for building in BUILDINGS:
            names = [building["id"], building["name"],
                     *building.get("aliases", [])]
            if needle in {re.sub(r"[^a-z0-9]", "", n.lower())
                          for n in names}:
                merged = dict(building)
                override = (land_cfg.get("building_overrides")
                            or {}).get(building["id"]) or {}
                merged.update(override)
                return merged
        raise _Refuse("unknown_building", building=str(token),
                      buildings=[b["id"] for b in BUILDINGS])

    def _buildings(self, land_cfg) -> list[dict[str, Any]]:
        return [self._building(land_cfg, b["id"]) for b in BUILDINGS]

    def _valuation(self, tenant, state, cfg, land_cfg, record,
                   moment: float) -> int:
        district = self._district(state, cfg, land_cfg,
                                  record["district_id"])
        spec = _plot_spec(tenant, district, int(record["index"]))
        value = self._price(tenant, state, cfg, land_cfg, district,
                            spec, moment)
        if record.get("building"):
            building = self._building(land_cfg, record["building"])
            level = int(record.get("level") or 1)
            value += int(building["cost"] * (0.7 + 0.5 * (level - 1)))
        return value

    def _plot_row(self, tenant, state, cfg, land_cfg, district,
                  index: int, moment: float) -> dict[str, Any]:
        spec = _plot_spec(tenant, district, index)
        record = (state.get("plots") or {}).get(spec["plot_id"])
        row = {**spec, "district_tier": district["tier"],
               "zones": list(district["zones"]),
               "price": self._price(tenant, state, cfg, land_cfg,
                                    district, spec, moment),
               "owner": None, "building": None, "level": 0,
               "listed_price": None, "off_books": False,
               "available": record is None}
        if record:
            row.update({
                "owner": record.get("owner"),
                "building": record.get("building"),
                "level": int(record.get("level") or 0),
                "ready_at": record.get("ready_at"),
                "listed_price": record.get("listed_price"),
                "off_books": bool(record.get("off_books")),
                "bought_at": record.get("bought_at"),
                "price_paid": record.get("price_paid"),
                "valuation": self._valuation(
                    tenant, state, cfg, land_cfg, record, moment),
                "available": False})
        row["display_price"] = format_money(cfg, row["price"])
        return row

    def _district_rows(self, tenant, state, cfg, land_cfg, moment):
        rows = []
        day = local_date(cfg["timezone"], moment)
        for district in self._districts(state, cfg, land_cfg):
            owned = self._owned_in(state, district["id"])
            supply = int(district["plots"])
            legit_owned = sum(1 for p in owned
                              if int(p["index"]) <= supply)
            available = max(0, supply - legit_owned)
            prices = [self._price(
                tenant, state, cfg, land_cfg, district,
                _plot_spec(tenant, district, i), moment)
                for i in range(1, supply + 1)
                if f"{district['id']}-{i:03d}"
                not in (state.get("plots") or {})]
            rows.append({
                **district, "owned": len(owned),
                "available": available,
                "sold_out": available == 0,
                "sold_fraction": round(
                    legit_owned / supply, 4) if supply else 1.0,
                "scarcity_mult": round(self._scarcity_mult(
                    land_cfg, district, len(owned)), 4),
                "market_index": seeded_market_index(
                    tenant, district["id"], day,
                    float(land_cfg["market_volatility"])),
                "price_from": min(prices) if prices else None,
                "price_to": max(prices) if prices else None,
                "display_price_from": format_money(
                    cfg, min(prices)) if prices else None,
                "owners": len({p.get("owner") for p in owned}),
            })
        return rows

    # ── member / money helpers ──────────────────────────────────
    def _member_key(self, member: Any) -> str:
        key = canonical_member_key(member)
        if not key or self.economy.is_pseudo_member(key):
            raise _Refuse("bad_member", member=str(member))
        return key

    def _wallet(self, tenant: str, key: str) -> int:
        return self.economy.balance(tenant, key)

    def _check_funds(self, tenant, key, amount, land_cfg,
                     clean: bool = True) -> None:
        amount = int(amount)
        if amount <= 0:
            return
        wallet = self._wallet(tenant, key)
        if amount > wallet:
            raise _Refuse("funds", wallet=wallet, needed=amount)
        if clean and land_cfg.get("require_clean_money") \
                and self.clean_balance_hook is not None:
            clean_balance = self.clean_balance_hook(tenant, key)
            if clean_balance is not None \
                    and amount > int(clean_balance):
                raise _Refuse(
                    "dirty_money",
                    detail="land needs clean money; launder first "
                           "or earn clean",
                    clean=int(clean_balance), needed=amount)

    def _debit_house(self, tenant, key, amount, moment, op):
        amount = int(amount)
        if amount <= 0:
            return
        if not self.economy.contribute_treasury(
                tenant, key, amount, now=moment, op_id=op):
            raise _Refuse("funds", wallet=self._wallet(tenant, key),
                          needed=amount)

    def _credit_payout(self, tenant, key, amount, reason, moment,
                       op):
        amount = int(amount)
        if amount <= 0:
            return
        if not self.economy.is_verified(tenant, key):
            self.economy.verify_member(tenant, key)
        self.economy.wager_credit(tenant, key, amount, reason,
                                  ref="arena:land", now=moment,
                                  op_id=op)

    def _credit_earn(self, tenant, key, amount, reason, moment, op):
        amount = int(amount)
        if amount <= 0:
            return
        if not self.economy.is_verified(tenant, key):
            self.economy.verify_member(tenant, key)
        entry = self.economy.award(tenant, key, amount, reason,
                                   ref="arena:land", now=moment,
                                   op_id=op)
        if entry is None:
            raise _Refuse("earn_cap",
                          detail="group earn cap reached")

    def _tax_pct(self, tenant, cfg, land_cfg, kind: str) -> float:
        override = land_cfg.get(kind)
        if override is not None:
            return max(0.0, min(90.0, float(override)))
        if self.tax_rate_provider is not None:
            provided = self.tax_rate_provider(tenant, cfg)
            if provided is not None:
                return max(0.0, min(90.0, float(provided)))
        rate = float((cfg.get("governance") or {})
                     .get("tax_rate_pct", 5))
        lo = float((cfg.get("governance") or {})
                   .get("tax_min_pct", 0))
        hi = float((cfg.get("governance") or {})
                   .get("tax_max_pct", 30))
        return max(lo, min(hi, rate))

    def _audit(self, state, kind, actor, detail, moment):
        state.setdefault("audit", []).append({
            "kind": kind, "actor": canonical_member_key(actor),
            "detail": str(detail)[:300], "at": moment})
        state["audit"] = state["audit"][-1000:]

    @staticmethod
    def _notify(member, kind, text, event_key):
        return {"member": member, "kind": kind, "text": text,
                "event_key": event_key}

    def _check_caps(self, state, land_cfg, key, district,
                    adding: int = 1) -> None:
        cap = land_cfg.get("per_member_plot_cap")
        owned = [p for p in (state.get("plots") or {}).values()
                 if p.get("owner") == key]
        if cap is not None and len(owned) + adding > int(cap):
            raise _Refuse("plot_cap", cap=int(cap),
                          owned=len(owned))
        share_cap = land_cfg.get("district_owner_share_cap_pct")
        if share_cap is not None and district is not None:
            mine = sum(1 for p in owned
                       if p.get("district_id") == district["id"])
            allowed = math.floor(
                int(district["plots"]) * float(share_cap) / 100)
            if mine + adding > allowed:
                raise _Refuse("district_share_cap",
                              cap_pct=float(share_cap),
                              allowed=allowed, owned=mine,
                              district=district["id"])

    def _record(self, state, plot_id: Any) -> dict[str, Any]:
        record = (state.get("plots") or {}).get(str(plot_id))
        if record is None:
            raise _Refuse("unknown_plot", plot=str(plot_id))
        return record

    def _owned_record(self, state, key, plot_id):
        record = self._record(state, plot_id)
        if record.get("owner") != key:
            raise _Refuse("not_owner", plot=str(plot_id),
                          owner=record.get("owner"))
        return record


    # ── reads ───────────────────────────────────────────────────
    def districts(self, tenant: str, *,
                  now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            return {"ok": True,
                    "world": cfg["theme"]["world_name"],
                    "currency": cfg["currency"],
                    "locale": cfg["locale"],
                    "stamp_duty_pct": land_cfg["stamp_duty_pct"],
                    "districts": self._district_rows(
                        tenant, state, cfg, land_cfg, moment),
                    "buildings": self._buildings(land_cfg),
                    "disclaimer": CURRENCY_DISCLAIMER}
        return self._read(tenant, now, fn)

    def plots(self, tenant: str, district_token: Any = "", *,
              available_only: bool = True, limit: int = 50,
              offset: int = 0,
              now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            if district_token:
                chosen = [self._district(state, cfg, land_cfg,
                                         district_token)]
            else:
                chosen = self._districts(state, cfg, land_cfg)
            rows = []
            for district in chosen:
                for i in range(1, int(district["plots"]) + 1):
                    row = self._plot_row(tenant, state, cfg,
                                         land_cfg, district, i,
                                         moment)
                    if available_only and not row["available"]:
                        continue
                    rows.append(row)
                # off-books subdivisions beyond supply stay visible
                for record in self._owned_in(state, district["id"]):
                    if int(record["index"]) > int(district["plots"]):
                        row = self._plot_row(
                            tenant, state, cfg, land_cfg, district,
                            int(record["index"]), moment)
                        if not available_only:
                            rows.append(row)
            rows.sort(key=lambda r: (r["price"], r["plot_id"]))
            total = len(rows)
            page = rows[max(0, offset):max(0, offset)
                        + max(1, min(200, int(limit)))]
            return {"ok": True, "plots": page, "total": total,
                    "offset": max(0, offset)}
        return self._read(tenant, now, fn)

    def quote_buy(self, tenant: str, member: str,
                  district_token: Any, count: Any = 1, *,
                  now: float | None = None) -> dict[str, Any]:
        """Exact bulk quote with sequential scarcity pricing."""
        def fn(state, cfg, land_cfg, moment):
            key = self._member_key(member)
            district, picks = self._pick_plots(
                tenant, state, cfg, land_cfg, district_token,
                count, moment, key)
            return {"ok": True, **self._quote(
                cfg, land_cfg, district, picks)}
        return self._read(tenant, now, fn)

    def _pick_plots(self, tenant, state, cfg, land_cfg, token,
                    count, moment, key):
        """Resolve a buy target: a plot id, or district+count
        (int | "all" | "all_affordable").  Prices escalate
        sequentially as each pick consumes supply."""
        token_text = str(token or "").strip()
        plots_state = state.get("plots") or {}
        if token_text in plots_state or re.search(
                r"-\d{3}$", token_text):
            # a specific plot id (owned or not)
            district_id = token_text.rsplit("-", 1)[0]
            district = self._district(state, cfg, land_cfg,
                                      district_id)
            index = int(token_text.rsplit("-", 1)[1])
            if index < 1 or index > int(district["plots"]):
                raise _Refuse("unknown_plot", plot=token_text)
            if token_text in plots_state:
                record = plots_state[token_text]
                if record.get("listed_price"):
                    raise _Refuse(
                        "listed", plot=token_text,
                        detail="use buylisted for a member listing",
                        listed_price=record["listed_price"])
                raise _Refuse("sold", plot=token_text,
                              owner=record.get("owner"))
            spec = _plot_spec(tenant, district, index)
            price = self._price(tenant, state, cfg, land_cfg,
                                district, spec, moment)
            return district, [{**spec, "price": price}]
        district = self._district(state, cfg, land_cfg, token_text)
        available = []
        for i in range(1, int(district["plots"]) + 1):
            spec = _plot_spec(tenant, district, i)
            if spec["plot_id"] not in plots_state:
                available.append(spec)
        if not available:
            raise _Refuse(
                "sold_out", district=district["id"],
                detail=f"{district['name']} is sold out — try "
                       "another district, a listed plot, or the "
                       "blackmarket",
                alternatives=[r["id"] for r in self._district_rows(
                    tenant, state, cfg, land_cfg, moment)
                    if not r["sold_out"]])
        owned_count = len(self._owned_in(state, district["id"]))
        # cheapest first at current scarcity, then reprice each
        # pick sequentially as supply is consumed
        available.sort(key=lambda s: (
            self._price(tenant, state, cfg, land_cfg, district, s,
                        moment, owned_count), s["plot_id"]))
        if isinstance(count, str) and count.lower() in (
                "all", "everything"):
            want = len(available)
        elif isinstance(count, str) and count.lower() in (
                "all_affordable", "affordable", "max"):
            want = None
        else:
            try:
                want = int(count)
            except (TypeError, ValueError):
                raise _Refuse("bad_count", count=str(count)) \
                    from None
            if want <= 0:
                raise _Refuse("bad_count", count=want)
            if want > len(available):
                raise _Refuse("sold_out", district=district["id"],
                              available=len(available),
                              requested=want)
        picks, running = [], 0
        wallet = self._wallet(tenant, key)
        for spec in available:
            if want is not None and len(picks) >= want:
                break
            price = self._price(
                tenant, state, cfg, land_cfg, district, spec,
                moment, owned_count + len(picks))
            stamp = int(price * float(land_cfg["stamp_duty_pct"])
                        // 100)
            if want is None and running + price + stamp > wallet:
                continue
            picks.append({**spec, "price": price})
            running += price + stamp
        if not picks:
            raise _Refuse("funds", wallet=wallet,
                          detail="cannot afford any plot here")
        return district, picks

    def _quote(self, cfg, land_cfg, district, picks):
        subtotal = sum(p["price"] for p in picks)
        stamp = sum(int(p["price"]
                        * float(land_cfg["stamp_duty_pct"]) // 100)
                    for p in picks)
        return {"district": district["id"],
                "district_name": district["name"],
                "plots": picks, "count": len(picks),
                "subtotal": subtotal, "stamp_duty": stamp,
                "stamp_duty_pct": land_cfg["stamp_duty_pct"],
                "total": subtotal + stamp,
                "display_total": format_money(
                    cfg, subtotal + stamp)}

    # ── buy ─────────────────────────────────────────────────────
    def buy_plot(self, tenant: str, member: str, target: Any,
                 count: Any = 1, *, now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        """Buy one plot, a bulk count, ``all`` remaining in a
        district (atomic), or ``all_affordable`` (best-effort).
        Price + stamp duty to treasury, clean money when wired."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            district, picks = self._pick_plots(
                tenant, state, cfg, land_cfg, target, count,
                moment, key)
            self._check_caps(state, land_cfg, key, district,
                             adding=len(picks))
            quote = self._quote(cfg, land_cfg, district, picks)
            self._check_funds(tenant, key, quote["total"], land_cfg)
            self._debit_house(tenant, key, quote["total"], moment,
                              base_op + ":land_buy")
            today = local_date(cfg["timezone"], moment)
            bought = []
            for pick in picks:
                record = {
                    "plot_id": pick["plot_id"],
                    "district_id": district["id"],
                    "index": pick["index"], "owner": key,
                    "building": None, "level": 0, "ready_at": None,
                    "bought_at": moment, "price_paid": pick["price"],
                    "off_books": False, "listed_price": None,
                    "rent_through": today, "acquired_via": "buy",
                    "transfers": 0}
                state["plots"][pick["plot_id"]] = record
                bought.append(self._plot_row(
                    tenant, state, cfg, land_cfg, district,
                    pick["index"], moment))
            self._audit(state, "land_buy", key,
                        f"district={district['id']} "
                        f"count={len(picks)} "
                        f"total={quote['total']}", moment)
            return {"ok": True, **quote, "bought": bought,
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)

    buy_bulk = buy_plot  # count/all/all_affordable are the bulk API

    # ── build ───────────────────────────────────────────────────
    def _build_plan(self, tenant, state, cfg, land_cfg, key,
                    building, records, moment, use_permit):
        """Validate a build set; returns (plan, skipped, permits)."""
        permits = int((state.get("permits") or {}).get(key) or 0)
        plan, skipped = [], []
        district_cache: dict[str, dict[str, Any]] = {}
        cap_counts: dict[str, int] = {}
        for record in records:
            plot_id = record["plot_id"]
            if record.get("building") not in (None, building["id"]):
                skipped.append({"plot_id": plot_id,
                                "reason": "occupied",
                                "building": record["building"]})
                continue
            level = int(record.get("level") or 0)
            if record.get("building") == building["id"] \
                    and level >= 3:
                skipped.append({"plot_id": plot_id,
                                "reason": "max_level"})
                continue
            district = district_cache.setdefault(
                record["district_id"],
                self._district(state, cfg, land_cfg,
                               record["district_id"]))
            zone_ok = building["zone"] == "any" \
                or building["zone"] in district["zones"]
            permit_needed = not zone_ok
            if permit_needed and not (use_permit and permits > 0):
                skipped.append({
                    "plot_id": plot_id, "reason": "zoning",
                    "district": district["id"],
                    "zones": district["zones"],
                    "building_zone": building["zone"],
                    "detail": "blackmarket permit can bypass"})
                continue
            cap = building.get("district_cap")
            if cap is not None and not record.get("building"):
                used = cap_counts.get(district["id"])
                if used is None:
                    used = sum(
                        1 for p in self._owned_in(
                            state, district["id"])
                        if p.get("building") == building["id"])
                if used >= int(cap):
                    skipped.append({"plot_id": plot_id,
                                    "reason": "district_cap",
                                    "cap": int(cap),
                                    "district": district["id"]})
                    continue
                cap_counts[district["id"]] = used + 1
            cost = int(building["cost"]) * (level if level else 1)
            if permit_needed:
                permits -= 1
            plan.append({"record": record, "cost": cost,
                         "new_level": level + 1,
                         "permit_used": permit_needed})
        return plan, skipped, permits

    def _apply_build(self, tenant, state, cfg, land_cfg, key,
                     building, plan, moment, base_op):
        total = sum(p["cost"] for p in plan)
        self._check_funds(tenant, key, total, land_cfg)
        self._debit_house(tenant, key, total, moment,
                          base_op + ":land_build")
        built = []
        for item in plan:
            record = item["record"]
            record["building"] = building["id"]
            record["level"] = item["new_level"]
            if item["new_level"] == 1:
                record["ready_at"] = moment + float(
                    building["build_hours"]) * 3600
            record["listed_price"] = None
            district = self._district(state, cfg, land_cfg,
                                      record["district_id"])
            built.append(self._plot_row(
                tenant, state, cfg, land_cfg, district,
                int(record["index"]), moment))
        permits_used = sum(1 for p in plan if p["permit_used"])
        if permits_used:
            state.setdefault("permits", {})[key] = max(
                0, int(state["permits"].get(key) or 0)
                - permits_used)
        self._audit(state, "land_build", key,
                    f"building={building['id']} "
                    f"count={len(plan)} total={total}", moment)
        return {"ok": True, "building": building, "built": built,
                "count": len(built), "total": total,
                "display_total": format_money(cfg, total),
                "permits_used": permits_used,
                "balance": self._wallet(tenant, key), "notify": []}

    def build(self, tenant: str, member: str, building_token: Any,
              plot_id: Any = "", *, use_permit: bool = False,
              now: float | None = None,
              op_id: str = "") -> dict[str, Any]:
        """Build (or upgrade to level 2/3) on one plot.  No plot
        given = your first eligible empty plot, never a guessed
        id you were not shown."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            building = self._building(land_cfg, building_token)
            if plot_id:
                records = [self._owned_record(state, key, plot_id)]
            else:
                records = sorted(
                    (p for p in (state.get("plots") or {}).values()
                     if p.get("owner") == key
                     and not p.get("building")),
                    key=lambda p: p["plot_id"])
                if not records:
                    raise _Refuse(
                        "no_empty_plot",
                        detail="buy a plot first, or name a plot "
                               "to upgrade")
            plan, skipped, _ = self._build_plan(
                tenant, state, cfg, land_cfg, key, building,
                records, moment, use_permit)
            if not plan:
                first = skipped[0] if skipped else {}
                raise _Refuse(first.get("reason", "cannot_build"),
                              **{k: v for k, v in first.items()
                                 if k != "reason"},
                              skipped=skipped)
            plan = plan[:1]
            result = self._apply_build(
                tenant, state, cfg, land_cfg, key, building, plan,
                moment, base_op)
            result["skipped"] = skipped
            return result
        return self._run(tenant, op_id, now, fn)

    def build_all(self, tenant: str, member: str,
                  building_token: Any, *,
                  district_token: Any = "",
                  use_permit: bool = False,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Build on every eligible empty plot you own (optionally
        one district), best-effort in plot order within your
        balance; every skip is named.  One debit leg, exactly
        once per op_id."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            building = self._building(land_cfg, building_token)
            records = sorted(
                (p for p in (state.get("plots") or {}).values()
                 if p.get("owner") == key
                 and not p.get("building")),
                key=lambda p: p["plot_id"])
            if district_token:
                district = self._district(state, cfg, land_cfg,
                                          district_token)
                records = [p for p in records
                           if p["district_id"] == district["id"]]
            if not records:
                raise _Refuse("no_empty_plot",
                              detail="no empty plots to build on")
            plan, skipped, _ = self._build_plan(
                tenant, state, cfg, land_cfg, key, building,
                records, moment, use_permit)
            wallet = self._wallet(tenant, key)
            affordable, running = [], 0
            for item in plan:
                if running + item["cost"] > wallet:
                    skipped.append({
                        "plot_id": item["record"]["plot_id"],
                        "reason": "funds", "cost": item["cost"]})
                    continue
                affordable.append(item)
                running += item["cost"]
            if not affordable:
                first = skipped[0] if skipped else {}
                raise _Refuse(first.get("reason", "cannot_build"),
                              skipped=skipped, wallet=wallet)
            result = self._apply_build(
                tenant, state, cfg, land_cfg, key, building,
                affordable, moment, base_op)
            result["skipped"] = skipped
            return result
        return self._run(tenant, op_id, now, fn)

    build_bulk = build_all

    def demolish(self, tenant: str, member: str, plot_id: Any, *,
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        """Demolish a building for a 25% salvage payout."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._owned_record(state, key, plot_id)
            if not record.get("building"):
                raise _Refuse("no_building", plot=str(plot_id))
            building = self._building(land_cfg, record["building"])
            salvage = int(building["cost"]
                          * int(record.get("level") or 1) * 0.25)
            self._credit_payout(tenant, key, salvage,
                                "demolition salvage", moment,
                                base_op + ":land_demolish")
            record["building"] = None
            record["level"] = 0
            record["ready_at"] = None
            self._audit(state, "land_demolish", key,
                        f"plot={plot_id} salvage={salvage}", moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "salvage": salvage,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)


    # ── gift / sell / listings ──────────────────────────────────
    def gift_plot(self, tenant: str, member: str, plot_id: Any,
                  recipient: Any, *, now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Gift a plot; giver pays gift stamp duty on valuation.
        Off-books plots must be registered first.  Accrued rent
        does not travel — collect before gifting."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            target = self._member_key(recipient)
            if target == key:
                raise _Refuse("self_gift")
            record = self._owned_record(state, key, plot_id)
            if record.get("off_books"):
                raise _Refuse(
                    "off_books", plot=str(plot_id),
                    detail="register it first (blackmarket "
                           "register) or sell it off-books")
            district = self._district(state, cfg, land_cfg,
                                      record["district_id"])
            self._check_caps(state, land_cfg, target, district)
            valuation = self._valuation(tenant, state, cfg,
                                        land_cfg, record, moment)
            stamp = int(valuation
                        * float(land_cfg["gift_stamp_pct"]) // 100)
            self._check_funds(tenant, key, stamp, land_cfg)
            self._debit_house(tenant, key, stamp, moment,
                              base_op + ":land_gift_stamp")
            record["owner"] = target
            record["listed_price"] = None
            record["rent_through"] = local_date(
                cfg["timezone"], moment)
            record["acquired_via"] = "gift"
            record["transfers"] = int(
                record.get("transfers") or 0) + 1
            self._audit(state, "land_gift", key,
                        f"plot={plot_id} to={target} "
                        f"stamp={stamp}", moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "from": key, "to": target,
                    "valuation": valuation, "stamp_duty": stamp,
                    "balance": self._wallet(tenant, key),
                    "notify": [self._notify(
                        target, "land_gift",
                        f"🎁 {key} gifted you plot {plot_id} "
                        f"in {district['name']}.",
                        f"land-gift:{base_op}")]}
        return self._run(tenant, op_id, now, fn)

    gift_land = gift_plot

    def sell_plot(self, tenant: str, member: str, plot_id: Any,
                  price: Any = None, *, now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """With ``price``: list on the open market.  Without:
        instant house buyback at ``buyback_pct`` of valuation."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._owned_record(state, key, plot_id)
            if record.get("off_books"):
                raise _Refuse(
                    "off_books", plot=str(plot_id),
                    detail="register it first, or blackmarket "
                           "sell it off-books")
            valuation = self._valuation(tenant, state, cfg,
                                        land_cfg, record, moment)
            if price is not None:
                listed = int(price)
                if listed <= 0:
                    raise _Refuse("bad_price", price=listed)
                record["listed_price"] = listed
                self._audit(state, "land_list", key,
                            f"plot={plot_id} price={listed}",
                            moment)
                return {"ok": True, "plot_id": str(plot_id),
                        "listed_price": listed,
                        "valuation": valuation,
                        "display_price": format_money(cfg, listed),
                        "notify": []}
            proceeds = int(valuation
                           * float(land_cfg["buyback_pct"]) // 100)
            self._credit_payout(tenant, key, proceeds,
                                "land buyback", moment,
                                base_op + ":land_buyback")
            state["plots"].pop(str(plot_id), None)
            self._audit(state, "land_sell_house", key,
                        f"plot={plot_id} proceeds={proceeds}",
                        moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "proceeds": proceeds, "valuation": valuation,
                    "buyback_pct": land_cfg["buyback_pct"],
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)

    sell_land = sell_plot

    def unlist_plot(self, tenant: str, member: str, plot_id: Any,
                    *, now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._owned_record(state, key, plot_id)
            was = record.get("listed_price")
            record["listed_price"] = None
            return {"ok": True, "plot_id": str(plot_id),
                    "was_listed_price": was}
        return self._run(tenant, op_id, now, fn)

    def listings(self, tenant: str, *,
                 now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            rows = []
            for record in (state.get("plots") or {}).values():
                if not record.get("listed_price"):
                    continue
                district = self._district(state, cfg, land_cfg,
                                          record["district_id"])
                row = self._plot_row(tenant, state, cfg, land_cfg,
                                     district,
                                     int(record["index"]), moment)
                row["stamp_duty"] = int(
                    row["listed_price"]
                    * float(land_cfg["stamp_duty_pct"]) // 100)
                row["total"] = row["listed_price"] \
                    + row["stamp_duty"]
                rows.append(row)
            rows.sort(key=lambda r: (r["listed_price"],
                                     r["plot_id"]))
            return {"ok": True, "listings": rows}
        return self._read(tenant, now, fn)

    def buy_listed(self, tenant: str, member: str, plot_id: Any,
                   *, now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        """Buy a member's listed plot: buyer pays price + stamp
        duty; seller receives price minus transfer tax (treasury
        keeps the tax) in one taxed-transfer ledger operation."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._record(state, plot_id)
            price = record.get("listed_price")
            if not price:
                raise _Refuse("not_listed", plot=str(plot_id))
            seller = record.get("owner")
            if seller == key:
                raise _Refuse("self_buy", plot=str(plot_id))
            district = self._district(state, cfg, land_cfg,
                                      record["district_id"])
            self._check_caps(state, land_cfg, key, district)
            price = int(price)
            stamp = int(price * float(land_cfg["stamp_duty_pct"])
                        // 100)
            tax_pct = self._tax_pct(tenant, cfg, land_cfg,
                                    "transfer_tax_pct")
            tax = int(price * tax_pct // 100)
            if tax >= price:
                tax = max(0, price - 1)
            self._check_funds(tenant, key, price + stamp, land_cfg)
            if not self.economy.transfer_taxed(
                    tenant, key, seller, price, tax,
                    note=f"land {plot_id}", now=moment,
                    op_id=base_op + ":land_listed_sale"):
                raise _Refuse("funds",
                              wallet=self._wallet(tenant, key))
            self._debit_house(tenant, key, stamp, moment,
                              base_op + ":land_listed_stamp")
            record["owner"] = key
            record["listed_price"] = None
            record["price_paid"] = price
            record["bought_at"] = moment
            record["rent_through"] = local_date(
                cfg["timezone"], moment)
            record["acquired_via"] = "listed"
            record["transfers"] = int(
                record.get("transfers") or 0) + 1
            self._audit(state, "land_buy_listed", key,
                        f"plot={plot_id} price={price} "
                        f"tax={tax} stamp={stamp}", moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "seller": seller, "price": price, "tax": tax,
                    "tax_pct": tax_pct, "stamp_duty": stamp,
                    "total": price + stamp,
                    "seller_receives": price - tax,
                    "balance": self._wallet(tenant, key),
                    "notify": [self._notify(
                        seller, "land_sold",
                        f"🏷️ Your plot {plot_id} sold for "
                        f"{format_money(cfg, price - tax)} "
                        f"(after tax).",
                        f"land-sold:{base_op}")]}
        return self._run(tenant, op_id, now, fn)

    # ── my plots / leaderboard ──────────────────────────────────
    def _rent_due(self, tenant, state, cfg, land_cfg, record,
                  moment):
        """Accrued rent facts for one plot up to tenant-local
        today.  Pure: collect_rent is the only mutation."""
        today = date.fromisoformat(local_date(cfg["timezone"],
                                              moment))
        through = record.get("rent_through") or today.isoformat()
        try:
            through_date = date.fromisoformat(str(through))
        except ValueError:
            through_date = today
        days = max(0, (today - through_date).days)
        cap = int(land_cfg["rent_catchup_max_days"])
        paid_days = min(days, cap)
        district = self._district(state, cfg, land_cfg,
                                  record["district_id"])
        spec = _plot_spec(tenant, district, int(record["index"]))
        building = None
        if record.get("building"):
            building = self._building(land_cfg, record["building"])
        level = int(record.get("level") or 0)
        level_mult = 1.0 + 0.6 * max(0, level - 1)
        ready_date = None
        if record.get("ready_at"):
            ready_date = date.fromisoformat(local_date(
                cfg["timezone"], float(record["ready_at"])))
        gross = upkeep = 0
        dirty = 0.0
        heat = 0.0
        for offset in range(1, paid_days + 1):
            day = through_date + timedelta(days=offset)
            day_text = day.isoformat()
            index = seeded_market_index(
                tenant, district["id"], day_text,
                float(land_cfg["market_volatility"]))
            ground = district["base_price"] \
                * float(land_cfg["ground_rent_pct"]) / 100 \
                * spec["rent_mult"] * district["rent_mult"]
            day_gross = ground
            day_dirty_share = 0.6 if record.get("off_books") \
                else 0.0
            if building and (ready_date is None
                             or ready_date <= day):
                variance = 1.0 + _rng(
                    tenant, "land-rent", record["plot_id"],
                    day_text).gauss(
                        0.0, float(building["volatility"]))
                variance = max(0.4, min(1.8, variance))
                rent = float(building["rent_per_day"]) \
                    * level_mult * spec["rent_mult"] \
                    * district["rent_mult"] * index * variance
                day_gross += rent
                upkeep += int(round(
                    float(building["upkeep_per_day"]) * level_mult))
                day_dirty_share = max(
                    day_dirty_share,
                    float(building["dirty_share"]))
                heat += float(building["heat_per_day"])
            day_gross_int = int(round(day_gross))
            gross += day_gross_int
            dirty += day_gross_int * day_dirty_share
        return {"days": days, "paid_days": paid_days,
                "forfeited_days": days - paid_days,
                "gross": gross, "upkeep": min(upkeep, gross),
                "dirty": int(round(dirty)),
                "heat": round(max(-20.0, min(30.0, heat)), 2),
                "through": through_date.isoformat(),
                "today": today.isoformat()}

    def myplots(self, tenant: str, member: str, *,
                now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            key = self._member_key(member)
            rows, total_value, rent_day, due = [], 0, 0, 0
            prestige = 0
            for record in sorted(
                    (p for p in (state.get("plots") or {}).values()
                     if p.get("owner") == key),
                    key=lambda p: p["plot_id"]):
                district = self._district(state, cfg, land_cfg,
                                          record["district_id"])
                row = self._plot_row(tenant, state, cfg, land_cfg,
                                     district,
                                     int(record["index"]), moment)
                accrual = self._rent_due(tenant, state, cfg,
                                         land_cfg, record, moment)
                row["rent_due"] = accrual
                row["acquired_via"] = record.get("acquired_via")
                rows.append(row)
                total_value += int(row.get("valuation") or 0)
                due += accrual["gross"]
                if record.get("building"):
                    building = self._building(
                        land_cfg, record["building"])
                    level = int(record.get("level") or 1)
                    rent_day += int(
                        building["rent_per_day"]
                        * (1.0 + 0.6 * (level - 1))
                        * district["rent_mult"])
                    prestige += int(building["prestige"]) * level
            return {"ok": True, "member": key, "plots": rows,
                    "count": len(rows),
                    "total_valuation": total_value,
                    "display_valuation": format_money(
                        cfg, total_value),
                    "rent_per_day_est": rent_day,
                    "rent_due_gross": due,
                    "prestige": prestige,
                    "permits": int((state.get("permits") or {})
                                   .get(key) or 0),
                    "wallet": self._wallet(tenant, key),
                    "currency": cfg["currency"],
                    "disclaimer": CURRENCY_DISCLAIMER}
        return self._read(tenant, now, fn)

    my_plots = myplots

    def leaderboard(self, tenant: str, *, limit: int = 10,
                    now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            by_owner: dict[str, dict[str, Any]] = {}
            for record in (state.get("plots") or {}).values():
                owner = record.get("owner")
                if not owner:
                    continue
                entry = by_owner.setdefault(owner, {
                    "member": owner, "plots": 0, "buildings": 0,
                    "valuation": 0, "prestige": 0})
                entry["plots"] += 1
                entry["valuation"] += self._valuation(
                    tenant, state, cfg, land_cfg, record, moment)
                if record.get("building"):
                    entry["buildings"] += 1
                    building = self._building(
                        land_cfg, record["building"])
                    entry["prestige"] += int(
                        building["prestige"]) * int(
                            record.get("level") or 1)
            rows = sorted(by_owner.values(),
                          key=lambda e: (-e["valuation"],
                                         e["member"]))
            return {"ok": True,
                    "land_barons": rows[:max(1, int(limit))]}
        return self._read(tenant, now, fn)

    # ── rent ────────────────────────────────────────────────────
    def collect_rent(self, tenant: str, member: str, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Collect accrued rent across all your plots: per local
        day, seeded yield/occupancy, district market index,
        upkeep + rent tax withheld, dirty share + heat returned
        as arena ``effects``.  Exactly once per plot-day via
        ``rent_through``; catch-up bounded and stated."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            records = sorted(
                (p for p in (state.get("plots") or {}).values()
                 if p.get("owner") == key),
                key=lambda p: p["plot_id"])
            if not records:
                raise _Refuse("no_plots",
                              detail="buy a plot first")
            accruals = [(record, self._rent_due(
                tenant, state, cfg, land_cfg, record, moment))
                for record in records]
            gross = sum(a["gross"] for _, a in accruals)
            upkeep = sum(a["upkeep"] for _, a in accruals)
            if gross <= 0:
                raise _Refuse(
                    "nothing_due",
                    detail="rent accrues per tenant-local day; "
                           "come back tomorrow",
                    plots=len(records))
            tax_pct = self._tax_pct(tenant, cfg, land_cfg,
                                    "rent_tax_pct")
            tax = int(max(0, gross - upkeep) * tax_pct // 100)
            self._credit_earn(tenant, key, gross, "land rent",
                              moment, base_op + ":land_rent")
            if upkeep > 0:
                self._debit_house(tenant, key, upkeep, moment,
                                  base_op + ":land_upkeep")
            if tax > 0:
                self._debit_house(tenant, key, tax, moment,
                                  base_op + ":land_rent_tax")
            today = local_date(cfg["timezone"], moment)
            for record, _accrual in accruals:
                record["rent_through"] = today
            dirty = sum(a["dirty"] for _, a in accruals)
            heat = round(max(-20.0, min(30.0, sum(
                a["heat"] for _, a in accruals))), 2)
            self._audit(state, "land_rent", key,
                        f"gross={gross} upkeep={upkeep} "
                        f"tax={tax} plots={len(records)}", moment)
            return {"ok": True, "gross": gross, "upkeep": upkeep,
                    "tax": tax, "tax_pct": tax_pct,
                    "net": gross - upkeep - tax,
                    "display_net": format_money(
                        cfg, gross - upkeep - tax),
                    "plots": len(records),
                    "days": max(a["paid_days"]
                                for _, a in accruals),
                    "forfeited_days": max(
                        a["forfeited_days"] for _, a in accruals),
                    "effects": {"dirty": dirty, "heat": heat},
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)


    # ── blackmarket ─────────────────────────────────────────────
    def _blackmarket_offers(self, tenant, state, cfg, land_cfg,
                            moment):
        """Seeded daily offers: two off-books deeds, a zoning
        permit, today's fence rate.  Same tenant+day, same board
        on every surface; consumed deeds disappear."""
        day = local_date(cfg["timezone"], moment)
        rng = _rng(tenant, "land-blackmarket", day)
        districts = self._districts(state, cfg, land_cfg)
        rows = {r["id"]: r for r in self._district_rows(
            tenant, state, cfg, land_cfg, moment)}
        consumed = state.get("blackmarket_consumed") or {}
        offers = []
        # sold-out districts are likelier deed sources: scarcity
        # is exactly what the blackmarket sells access to
        weighted = []
        for district in districts:
            weight = 3 if rows[district["id"]]["sold_out"] else 1
            weighted.extend([district] * weight)
        seen_districts = set()
        for slot in range(2):
            district = rng.choice(weighted)
            if district["id"] in seen_districts and len(districts) > 1:
                district = next(d for d in districts
                                if d["id"] not in seen_districts)
            seen_districts.add(district["id"])
            spec = _plot_spec(tenant, district,
                              rng.randint(1, 999))
            # priced off a fixed half-sold scarcity so the seeded
            # board is stable all day, whatever trades happen
            legit_price = self._price(
                tenant, state, cfg, land_cfg, district, spec,
                moment, int(district["plots"]) // 2)
            discount = rng.uniform(0.12, 0.4)
            if rows[district["id"]]["sold_out"]:
                discount = rng.uniform(-0.1, 0.15)  # premium access
            price = max(1, int(legit_price * (1 - discount)))
            offer_id = f"deed-{day}-{slot}-{district['id']}"
            offers.append({
                "offer_id": offer_id, "kind": "deed",
                "district_id": district["id"],
                "district_name": district["name"],
                "price": price,
                "display_price": format_money(cfg, price),
                "legit_price_est": legit_price,
                "discount_pct": round(discount * 100, 1),
                "sold_out_district": rows[district["id"]]
                ["sold_out"],
                "risk_pct": round(rng.uniform(8, 25), 1),
                "stamp_duty": 0,
                "detail": "Off-books subdivision deed. No stamp "
                          "duty, heat on purchase, rent arrives "
                          "mostly dirty, cannot gift/list until "
                          "registered. Contested deeds are seized.",
                "consumed": offer_id in consumed,
            })
        permit_price = int(rng.uniform(300, 900))
        offers.append({
            "offer_id": f"permit-{day}", "kind": "permit",
            "price": permit_price,
            "display_price": format_money(cfg, permit_price),
            "risk_pct": 0.0, "consumed": False,
            "detail": "One-use zoning permit: build one building "
                      "outside its zone."})
        fence_pct = round(rng.uniform(88, 115), 1)
        offers.append({
            "offer_id": f"fence-{day}", "kind": "fence",
            "fence_pct": fence_pct, "price": None,
            "risk_pct": 0.0, "consumed": False,
            "detail": f"Fence buys plots today at {fence_pct}% "
                      "of valuation, no tax, no stamp duty, "
                      "proceeds mostly dirty, heat applies."})
        return {"day": day, "offers": offers,
                "fence_pct": fence_pct}

    def blackmarket(self, tenant: str, member: str = "", *,
                    now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, land_cfg, moment):
            board = self._blackmarket_offers(
                tenant, state, cfg, land_cfg, moment)
            permits = 0
            if member:
                key = self._member_key(member)
                permits = int((state.get("permits") or {})
                              .get(key) or 0)
            return {"ok": True, **board, "permits": permits,
                    "heat_per_deal": land_cfg["blackmarket_heat"],
                    "disclaimer": CURRENCY_DISCLAIMER}
        return self._read(tenant, now, fn)

    def blackmarket_buy(self, tenant: str, member: str,
                        offer_id: Any, *,
                        now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        """Buy today's deed or permit.  Deeds: no stamp duty,
        heat + dirty effects, seeded contested-title risk (same
        member+offer always resolves the same way), subdivision
        supply capped so scarcity survives."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            board = self._blackmarket_offers(
                tenant, state, cfg, land_cfg, moment)
            offer = next((o for o in board["offers"]
                          if o["offer_id"] == str(offer_id)), None)
            if offer is None:
                raise _Refuse("unknown_offer", offer=str(offer_id),
                              offers=[o["offer_id"]
                                      for o in board["offers"]])
            if offer["kind"] == "fence":
                raise _Refuse(
                    "usage",
                    detail="fence is a sell rate: blackmarket "
                           "sell <plot>")
            if offer.get("consumed"):
                raise _Refuse("offer_gone", offer=offer["offer_id"])
            price = int(offer["price"])
            # dirty money is welcome here — that is the point
            self._check_funds(tenant, key, price, land_cfg,
                              clean=False)
            heat = float(land_cfg["blackmarket_heat"])
            if offer["kind"] == "permit":
                self._debit_house(tenant, key, price, moment,
                                  base_op + ":land_bm_permit")
                permits = state.setdefault("permits", {})
                permits[key] = int(permits.get(key) or 0) + 1
                self._audit(state, "land_bm_permit", key,
                            f"price={price}", moment)
                return {"ok": True, "offer": offer,
                        "permits": permits[key],
                        "effects": {"dirty": 0,
                                    "dirty_spent": price,
                                    "heat": round(heat / 2, 2)},
                        "balance": self._wallet(tenant, key),
                        "notify": []}
            district = self._district(state, cfg, land_cfg,
                                      offer["district_id"])
            self._check_caps(state, land_cfg, key, district)
            subdivisions = [p for p in self._owned_in(
                state, district["id"])
                if int(p["index"]) > int(district["plots"])]
            cap = math.floor(int(district["plots"]) * float(
                land_cfg["subdivision_cap_pct"]) / 100)
            if float(land_cfg["subdivision_cap_pct"]) > 0:
                cap = max(1, cap)
            if len(subdivisions) >= cap:
                raise _Refuse(
                    "subdivision_cap", district=district["id"],
                    cap=cap,
                    detail="the district is carved up enough; "
                           "even the blackmarket has limits")
            self._debit_house(tenant, key, price, moment,
                              base_op + ":land_bm_deed")
            state.setdefault("blackmarket_consumed", {})[
                offer["offer_id"]] = key
            contested_roll = _rng(
                tenant, "land-deed-risk", offer["offer_id"],
                key).random() * 100
            if contested_roll < float(offer["risk_pct"]):
                self._audit(state, "land_bm_contested", key,
                            f"offer={offer['offer_id']} "
                            f"price={price}", moment)
                return {"ok": True, "offer": offer,
                        "contested": True, "plot": None,
                        "detail": "The deed was contested and "
                                  "seized. The money is gone; "
                                  "that was the disclosed risk.",
                        "effects": {"dirty": 0,
                                    "dirty_spent": price,
                                    "heat": round(heat * 2, 2)},
                        "balance": self._wallet(tenant, key),
                        "notify": []}
            index = int(district["plots"]) + len(subdivisions) + 1
            spec = _plot_spec(tenant, district, index)
            record = {
                "plot_id": spec["plot_id"],
                "district_id": district["id"], "index": index,
                "owner": key, "building": None, "level": 0,
                "ready_at": None, "bought_at": moment,
                "price_paid": price, "off_books": True,
                "listed_price": None,
                "rent_through": local_date(cfg["timezone"],
                                           moment),
                "acquired_via": "blackmarket", "transfers": 0}
            state["plots"][spec["plot_id"]] = record
            self._audit(state, "land_bm_deed", key,
                        f"plot={spec['plot_id']} price={price}",
                        moment)
            return {"ok": True, "offer": offer, "contested": False,
                    "plot": self._plot_row(
                        tenant, state, cfg, land_cfg, district,
                        index, moment),
                    "effects": {"dirty": 0, "dirty_spent": price,
                                "heat": heat},
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)

    def blackmarket_sell(self, tenant: str, member: str,
                         plot_id: Any, *,
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
        """Sell any plot to today's fence: seeded rate, no tax or
        stamp duty, proceeds mostly dirty, heat applies.  The
        plot returns to the pool (subdivisions vanish)."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._owned_record(state, key, plot_id)
            board = self._blackmarket_offers(
                tenant, state, cfg, land_cfg, moment)
            valuation = self._valuation(tenant, state, cfg,
                                        land_cfg, record, moment)
            proceeds = int(valuation * board["fence_pct"] // 100)
            self._credit_payout(tenant, key, proceeds,
                                "blackmarket fence sale", moment,
                                base_op + ":land_bm_sell")
            state["plots"].pop(str(plot_id), None)
            dirty = int(proceeds * float(
                land_cfg["blackmarket_dirty_share"]))
            self._audit(state, "land_bm_sell", key,
                        f"plot={plot_id} proceeds={proceeds}",
                        moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "proceeds": proceeds, "valuation": valuation,
                    "fence_pct": board["fence_pct"],
                    "effects": {
                        "dirty": dirty,
                        "heat": float(
                            land_cfg["blackmarket_heat"])},
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)

    def register_plot(self, tenant: str, member: str,
                      plot_id: Any, *, now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        """Legalise an off-books plot: stamp duty + penalty on
        valuation to treasury, then it gifts/lists/rents clean
        like any other plot."""
        def fn(state, cfg, land_cfg, moment, base_op):
            key = self._member_key(member)
            record = self._owned_record(state, key, plot_id)
            if not record.get("off_books"):
                return {"ok": True, "plot_id": str(plot_id),
                        "already_registered": True, "fee": 0}
            valuation = self._valuation(tenant, state, cfg,
                                        land_cfg, record, moment)
            stamp = int(valuation
                        * float(land_cfg["stamp_duty_pct"]) // 100)
            penalty = int(valuation * float(
                land_cfg["register_penalty_pct"]) // 100)
            fee = stamp + penalty
            self._check_funds(tenant, key, fee, land_cfg)
            self._debit_house(tenant, key, fee, moment,
                              base_op + ":land_register")
            record["off_books"] = False
            self._audit(state, "land_register", key,
                        f"plot={plot_id} fee={fee}", moment)
            return {"ok": True, "plot_id": str(plot_id),
                    "valuation": valuation, "stamp_duty": stamp,
                    "penalty": penalty, "fee": fee,
                    "balance": self._wallet(tenant, key),
                    "notify": []}
        return self._run(tenant, op_id, now, fn)


# ── land config validation ───────────────────────────────────────
_LAND_RANGES = {
    "stamp_duty_pct": (0, 50), "gift_stamp_pct": (0, 50),
    "transfer_tax_pct": (0, 90), "rent_tax_pct": (0, 90),
    "buyback_pct": (0, 200), "scarcity_slope": (0, 10),
    "market_volatility": (0, 1), "ground_rent_pct": (0, 10),
    "register_penalty_pct": (0, 100),
    "blackmarket_heat": (0, 100),
    "blackmarket_dirty_share": (0, 1),
    "subdivision_cap_pct": (0, 200),
    "district_owner_share_cap_pct": (0, 100),
}


def _validate_land_patch(patch: Any) -> dict[str, Any]:
    if not isinstance(patch, dict) or not patch:
        raise _Refuse("bad_config",
                      detail="land patch must be an object")
    unknown = set(patch) - set(LAND_DEFAULTS)
    if unknown:
        raise _Refuse("bad_config",
                      detail=f"unknown land keys: {sorted(unknown)}")
    for key, (lo, hi) in _LAND_RANGES.items():
        if key in patch and patch[key] is not None:
            value = patch[key]
            if not isinstance(value, (int, float)) \
                    or isinstance(value, bool) \
                    or not lo <= float(value) <= hi:
                raise _Refuse("bad_config",
                              detail=f"land.{key} must be "
                                     f"{lo}-{hi} or null")
    if "rent_catchup_max_days" in patch:
        value = patch["rent_catchup_max_days"]
        if not isinstance(value, int) or isinstance(value, bool) \
                or not 1 <= value <= 365:
            raise _Refuse("bad_config",
                          detail="land.rent_catchup_max_days "
                                 "must be 1-365")
    if "per_member_plot_cap" in patch:
        value = patch["per_member_plot_cap"]
        if value is not None and (not isinstance(value, int)
                                  or isinstance(value, bool)
                                  or value < 0):
            raise _Refuse("bad_config",
                          detail="land.per_member_plot_cap must "
                                 "be null (unlimited) or >= 0")
    if "require_clean_money" in patch \
            and not isinstance(patch["require_clean_money"], bool):
        raise _Refuse("bad_config",
                      detail="land.require_clean_money must be bool")
    if "districts" in patch and patch["districts"] is not None:
        districts = patch["districts"]
        if not isinstance(districts, list) \
                or not 1 <= len(districts) <= 32:
            raise _Refuse("bad_config",
                          detail="land.districts must be 1-32 rows")
        for row in districts:
            if not isinstance(row, dict) \
                    or not str(row.get("name") or "").strip():
                raise _Refuse("bad_config",
                              detail="each district needs a name")
            if row.get("tier", "emerging") not in DISTRICT_TIERS:
                raise _Refuse(
                    "bad_config",
                    detail=f"district tier must be one of "
                           f"{sorted(DISTRICT_TIERS)}")
            plots = row.get("plots", 20)
            if not isinstance(plots, int) \
                    or isinstance(plots, bool) \
                    or not 1 <= plots <= 10000:
                raise _Refuse("bad_config",
                              detail="district plots must be "
                                     "1-10000")
            for field in ("base_price", "rent_mult"):
                if field in row and (not isinstance(
                        row[field], (int, float))
                        or isinstance(row[field], bool)
                        or float(row[field]) <= 0):
                    raise _Refuse("bad_config",
                                  detail=f"district {field} "
                                         "must be positive")
            zones = row.get("zones") or list(_M)
            if not isinstance(zones, list) or not zones or any(
                    z not in ("residential", "commercial",
                              "industrial", "nightlife")
                    for z in zones):
                raise _Refuse("bad_config",
                              detail="district zones invalid")
    if "building_overrides" in patch:
        overrides = patch["building_overrides"]
        if not isinstance(overrides, dict):
            raise _Refuse("bad_config",
                          detail="land.building_overrides object")
        for building_id, fields in overrides.items():
            if building_id not in _BUILDING_BY_ID \
                    or not isinstance(fields, dict):
                raise _Refuse(
                    "bad_config",
                    detail=f"unknown building override "
                           f"{building_id!r}")
            for field, value in fields.items():
                if field not in _BUILDING_BY_ID[building_id]:
                    raise _Refuse(
                        "bad_config",
                        detail=f"unknown building field {field!r}")
                if field in ("cost", "rent_per_day",
                             "upkeep_per_day", "prestige",
                             "build_hours", "volatility",
                             "heat_per_day") and (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or float(value) < 0):
                    raise _Refuse(
                        "bad_config",
                        detail=f"building {field} must be >= 0")
                if field == "dirty_share" and (
                        not isinstance(value, (int, float))
                        or not 0 <= float(value) <= 1):
                    raise _Refuse("bad_config",
                                  detail="dirty_share must be "
                                         "0-1")
                if field == "district_cap" and value is not None \
                        and (not isinstance(value, int)
                             or isinstance(value, bool)
                             or value < 0):
                    raise _Refuse("bad_config",
                                  detail="district_cap must be "
                                         "null or >= 0")
                if field == "zone" and value not in (
                        "residential", "commercial", "industrial",
                        "nightlife", "any"):
                    raise _Refuse("bad_config",
                                  detail="building zone invalid")
    return copy.deepcopy(patch)


# ── menus (buttons + numbered fallback, arena menu model) ───────
def build_land_menu(menu_id: str = "land_home",
                    theme: dict[str, Any] | None = None,
                    body: str = "") -> Menu:
    spec = LAND_MENUS.get(menu_id) or LAND_MENUS["land_home"]
    theme = theme or {}
    title = str(spec["title"])
    for key, value in theme.items():
        title = title.replace("{" + key + "}", str(value))
    title = re.sub(r"\{[a-z_]+\}", "", title).strip()
    return Menu(id=menu_id if menu_id in LAND_MENUS else "land_home",
                title=title, body=body,
                actions=[MenuAction(aid, label, f"arena_{aid}",
                                    "24/7")
                         for aid, label in spec["actions"]])


def parse_land_reply(text: Any, menu: Menu) -> str | None:
    """Button payload (``land:land_collect`` / ``arena:land_…``),
    bare number, action id or label -> action id, else None."""
    raw = str(text or "").strip().lstrip("/")
    if not raw:
        return None
    if raw.startswith("ix:"):
        from ..social.chat.interactive import (
            resolve_wire_action_id)
        raw = resolve_wire_action_id(raw)
    for prefix in ("arena:", "land:"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
            break
    if raw in menu.action_ids():
        return raw
    if raw.isdigit():
        idx = int(raw) - 1
        if 0 <= idx < len(menu.actions):
            return menu.actions[idx].id
        return None
    low = raw.lower()
    for action in menu.actions:
        if low in (action.id, action.command,
                   action.label.lower()):
            return action.id
    return None


def _menu_payload(menu: Menu) -> dict[str, Any]:
    return {"menu_id": menu.id, "title": menu.title,
            "numbered": render_numbered(menu),
            "whatsapp": render_whatsapp(menu),
            "telegram": render_telegram(menu),
            "actions": [{"id": a.id, "label": a.label,
                         "command": a.command}
                        for a in menu.actions]}


def _dynamic_menu(office: LandOffice, tenant: str, member: str,
                  menu_id: str, now: float | None) -> Menu:
    if menu_id == "land_districts":
        result = office.districts(tenant, now=now)
        actions = []
        for row in result["districts"][:9]:
            label = f"{row['name']} · {row['available']}/" \
                    f"{row['plots']} left"
            if row["sold_out"]:
                label = f"{row['name']} · SOLD OUT"
            elif row["display_price_from"]:
                label += f" · from {row['display_price_from']}"
            actions.append(MenuAction(
                f"land_district.{row['id']}", label[:60],
                "arena_plots", "24/7"))
        actions.append(MenuAction("land_home", "⬅ Back",
                                  "arena_land", "24/7"))
        return Menu(id=menu_id, title="🗺️ Districts",
                    body="Tap a district for plots and bulk buy.",
                    actions=actions)
    if menu_id.startswith("land_district:"):
        district_id = menu_id.split(":", 1)[1]
        result = office.districts(tenant, now=now)
        row = next((r for r in result["districts"]
                    if r["id"] == district_id), None)
        if row is None:
            return build_land_menu("land_home")
        actions = []
        if not row["sold_out"]:
            actions += [
                MenuAction(f"land_buy.{district_id}",
                           f"Buy 1 plot · from "
                           f"{row['display_price_from']}"[:60],
                           "arena_buyland", "24/7"),
                MenuAction(f"land_buy5.{district_id}",
                           "Buy 5 plots (bulk)", "arena_buyland",
                           "24/7"),
                MenuAction(f"land_buyall.{district_id}",
                           "Buy ALL remaining", "arena_buyland",
                           "24/7"),
                MenuAction(f"land_buyafford.{district_id}",
                           "Buy all I can afford",
                           "arena_buyland", "24/7"),
            ]
        actions += [
            MenuAction("land_listings", "🏷️ Listed plots",
                       "arena_buylisted", "24/7"),
            MenuAction("land_blackmarket", "🕵️ Blackmarket",
                       "arena_blackmarket", "24/7"),
            MenuAction("land_districts", "⬅ Districts",
                       "arena_districts", "24/7"),
        ]
        body = (f"{row['name']} ({row['tier']}): "
                f"{row['available']}/{row['plots']} plots left"
                + (" — SOLD OUT" if row["sold_out"] else "")
                + f", market ×{row['market_index']}, "
                  f"scarcity ×{row['scarcity_mult']}")
        return Menu(id=menu_id, title=f"🗺️ {row['name']}",
                    body=body, actions=actions)
    if menu_id == "land_buildings":
        result = office.districts(tenant, now=now)
        actions = [MenuAction(
            f"land_build.{b['id']}",
            f"{b['icon']} {b['name']} · {b['cost']} · "
            f"rent {b['rent_per_day']}/day"[:60],
            "arena_build", "24/7") for b in result["buildings"]]
        actions.append(MenuAction(
            "land_buildall_menu", "🏗️ Build-all…",
            "arena_buildall", "24/7"))
        actions.append(MenuAction("land_home", "⬅ Back",
                                  "arena_land", "24/7"))
        return Menu(id=menu_id, title="🏢 Build",
                    body="Tap a building to build on your first "
                         "eligible empty plot.", actions=actions)
    if menu_id == "land_buildall_menu":
        result = office.districts(tenant, now=now)
        actions = [MenuAction(
            f"land_buildall.{b['id']}",
            f"{b['icon']} Build {b['name']} everywhere"[:60],
            "arena_buildall", "24/7")
            for b in result["buildings"]]
        actions.append(MenuAction("land_buildings", "⬅ Build",
                                  "arena_build", "24/7"))
        return Menu(id=menu_id, title="🏗️ Build all",
                    body="Builds on every eligible empty plot "
                         "you can afford; skips are named.",
                    actions=actions)
    if menu_id == "land_myplots":
        mine = office.myplots(tenant, member, now=now)
        actions = [MenuAction("land_collect",
                              "💰 Collect rent",
                              "arena_collectrent", "24/7")]
        for row in mine.get("plots", [])[:7]:
            label = f"{row['plot_id']} · " \
                    f"{row['building'] or 'vacant'}"
            actions.append(MenuAction(
                f"land_plot.{row['plot_id']}", label[:60],
                "arena_myplots", "24/7"))
        actions.append(MenuAction("land_home", "⬅ Back",
                                  "arena_land", "24/7"))
        body = (f"{mine.get('count', 0)} plots · valuation "
                f"{mine.get('display_valuation')} · rent due "
                f"~{mine.get('rent_due_gross', 0)}")
        return Menu(id=menu_id, title="📜 My plots", body=body,
                    actions=actions)
    if menu_id == "land_blackmarket":
        board = office.blackmarket(tenant, member, now=now)
        actions = []
        for offer in board.get("offers", []):
            if offer["kind"] == "fence":
                continue
            label = (f"{offer['kind']}: "
                     f"{offer.get('district_name', '')} "
                     f"{offer.get('display_price', '')}").strip()
            if offer.get("consumed"):
                label += " · gone"
            actions.append(MenuAction(
                f"land_bm.{offer['offer_id']}", label[:60],
                "arena_blackmarket", "24/7"))
        actions.append(MenuAction("land_home", "⬅ Back",
                                  "arena_land", "24/7"))
        return Menu(id=menu_id, title="🕵️ Blackmarket",
                    body=f"Today's board ({board.get('day')}). "
                         "Heat applies; deed risk is disclosed.",
                    actions=actions)
    if menu_id == "land_listings":
        result = office.listings(tenant, now=now)
        actions = [MenuAction(
            f"land_buylisted.{row['plot_id']}",
            f"{row['plot_id']} · {row['listed_price']} "
            f"(+stamp {row['stamp_duty']})"[:60],
            "arena_buylisted", "24/7")
            for row in result.get("listings", [])[:9]]
        actions.append(MenuAction("land_home", "⬅ Back",
                                  "arena_land", "24/7"))
        return Menu(id=menu_id, title="🏷️ Plots for sale",
                    body="Member listings; tax + stamp duty on "
                         "purchase.", actions=actions)
    return build_land_menu("land_home", body="")


def land_menu(office: LandOffice, tenant: str, member: str,
              menu_id: str = "land_home", *,
              now: float | None = None) -> dict[str, Any]:
    """Menu render bundle: numbered + WhatsApp + Telegram."""
    if menu_id == "land_home":
        cfg = office.config(tenant, now=now)
        theme = (cfg.get("config") or {}).get("theme") or {}
        menu = build_land_menu("land_home", theme)
    else:
        menu = _dynamic_menu(office, tenant, member, menu_id, now)
    return {"ok": True, **_menu_payload(menu)}


# ── command catalog + dispatch ──────────────────────────────────
def catalog_entries() -> list[dict[str, Any]]:
    entries = []
    for intent in LAND_COMMANDS:
        name = intent["name"]
        verb = name[len("arena_"):]
        entries.append({
            "name": name, "verb": verb,
            "aliases": list(intent["aliases"]),
            "args": intent["args"], "phase": intent["phase"],
            "menu": intent["menu"], "blurb": intent["blurb"],
            "usage": f"/{name} {intent['args']}".strip(),
            "verb_usage": f"/arena {verb} {intent['args']}".strip(),
            "example": f"/arena {verb}",
            "handler": "nomorals.arena.land.dispatch_land",
            "scope": "group",
            "admin_only": name == "arena_landconfig",
            "mutating": name not in (
                "arena_land", "arena_districts", "arena_plots",
                "arena_myplots", "arena_landbarons"),
            "department": "arena-land",
        })
    return entries


_BY_TOKEN: dict[str, str] = {}
for _entry in catalog_entries():
    _BY_TOKEN[_entry["name"]] = _entry["name"]
    _BY_TOKEN[_entry["verb"]] = _entry["name"]
    for _alias in _entry["aliases"]:
        _BY_TOKEN.setdefault(_alias, _entry["name"])


def resolve_land_command(token: Any) -> dict[str, Any] | None:
    raw = str(token or "").strip().lower().lstrip("/")
    raw = raw.split("@")[0]
    name = _BY_TOKEN.get(raw)
    if not name:
        return None
    return next(e for e in catalog_entries()
                if e["name"] == name)


def _reply_for(command: str, result: dict[str, Any]) -> str:
    if not result.get("ok"):
        detail = result.get("detail") or result.get("reason")
        return f"🏗️ {detail}"
    if command == "arena_districts":
        lines = ["🗺️ Districts"]
        for row in result["districts"]:
            state = "SOLD OUT" if row["sold_out"] else \
                f"{row['available']}/{row['plots']} left · " \
                f"from {row['display_price_from']}"
            lines.append(f"• {row['name']} ({row['tier']}): "
                         f"{state} · market "
                         f"×{row['market_index']}")
        lines.append(f"Stamp duty {result['stamp_duty_pct']}%. "
                     "Buy: /arena buyland <district> [count|all]")
        return "\n".join(lines)
    if command == "arena_plots":
        lines = ["📍 Available plots"]
        for row in result["plots"][:15]:
            lines.append(
                f"• {row['plot_id']} {row['district_name']} · "
                f"{row['size_sqm']}sqm · {row['trait']} · "
                f"{row['display_price']}")
        if result["total"] > 15:
            lines.append(f"…and {result['total'] - 15} more")
        return "\n".join(lines)
    if command == "arena_buyland":
        ids = ", ".join(p["plot_id"] for p in result["bought"])
        return (f"✅ Bought {result['count']} plot(s) in "
                f"{result['district_name']}: {ids}\n"
                f"Paid {result['display_total']} "
                f"(incl. stamp duty {result['stamp_duty']}). "
                "Build: /arena build <building>")
    if command in ("arena_build", "arena_buildall"):
        building = result["building"]
        lines = [f"✅ Built {building['icon']} "
                 f"{building['name']} ×{result['count']} "
                 f"for {result['display_total']}."]
        for row in result["built"][:10]:
            lines.append(f"• {row['plot_id']} "
                         f"level {row['level']}")
        for skip in result.get("skipped", [])[:5]:
            lines.append(f"• skipped {skip['plot_id']}: "
                         f"{skip['reason']}")
        return "\n".join(lines)
    if command == "arena_myplots":
        lines = [f"📜 My plots ({result['count']}) · valuation "
                 f"{result['display_valuation']} · rent "
                 f"~{result['rent_per_day_est']}/day · due "
                 f"~{result['rent_due_gross']}"]
        for row in result["plots"]:
            lines.append(
                f"• {row['plot_id']} {row['district_name']} · "
                f"{row['building'] or 'vacant'}"
                + (f" lvl{row['level']}" if row["level"] else "")
                + (" · OFF-BOOKS" if row["off_books"] else "")
                + (f" · listed {row['listed_price']}"
                   if row["listed_price"] else ""))
        lines.append("Collect: /arena collectrent")
        return "\n".join(lines)
    if command == "arena_collectrent":
        return (f"💰 Rent collected: {result['display_net']} net "
                f"(gross {result['gross']}, upkeep "
                f"{result['upkeep']}, tax {result['tax']}) "
                f"from {result['plots']} plot(s).")
    if command == "arena_blackmarket":
        if "offers" in result:
            lines = [f"🕵️ Blackmarket — {result['day']}"]
            for offer in result["offers"]:
                if offer["kind"] == "deed":
                    lines.append(
                        f"• {offer['offer_id']}: deed in "
                        f"{offer['district_name']} for "
                        f"{offer['display_price']} "
                        f"(risk {offer['risk_pct']}%)")
                elif offer["kind"] == "permit":
                    lines.append(
                        f"• {offer['offer_id']}: zoning permit "
                        f"{offer['display_price']}")
                else:
                    lines.append(
                        f"• fence rate {offer['fence_pct']}% "
                        "of valuation")
            lines.append("Buy: /arena blackmarket buy <offer> · "
                         "Sell: /arena blackmarket sell <plot>")
            return "\n".join(lines)
        if result.get("contested"):
            return "🕵️ The deed was contested and seized. " \
                   "That was the disclosed risk."
        if "plot" in result and result["plot"]:
            return (f"🕵️ Off-books plot "
                    f"{result['plot']['plot_id']} is yours. "
                    "Register it to gift/list it legally.")
        if "proceeds" in result:
            return (f"🕵️ Fence paid {result['proceeds']} "
                    f"({result['fence_pct']}% of valuation).")
        if "fee" in result:
            return (f"📜 Plot {result['plot_id']} registered "
                    f"for {result['fee']} (stamp + penalty).")
        return "🕵️ Done."
    if command == "arena_giftland":
        return (f"🎁 Gifted {result['plot_id']} to "
                f"{result['to']} (stamp duty "
                f"{result['stamp_duty']}).")
    if command == "arena_sellland":
        if "listed_price" in result:
            return (f"🏷️ Listed {result['plot_id']} for "
                    f"{result['display_price']}.")
        return (f"✅ Sold {result['plot_id']} to the house for "
                f"{result['proceeds']}.")
    if command == "arena_buylisted":
        return (f"✅ Bought listed plot {result['plot_id']} for "
                f"{result['total']} incl. stamp duty; seller "
                f"received {result['seller_receives']} after tax.")
    if command == "arena_landbarons":
        lines = ["👑 Land barons"]
        for row in result["land_barons"]:
            lines.append(f"• {row['member']}: {row['plots']} "
                         f"plots · valuation {row['valuation']}")
        return "\n".join(lines)
    return "🏗️ Done."


def dispatch_land(office: LandOffice, tenant: str, member: str,
                  command: Any, args: Any = None, *,
                  role: str = "member", op_id: str = "",
                  now: float | None = None) -> dict[str, Any]:
    """Execute one land command (name, verb or alias) with text
    args.  Returns ``{ok, command, result, reply, menu, notify,
    effects}``; pass the platform message id as ``op_id`` for
    exactly-once redelivery."""
    argv = args.split() if isinstance(args, str) else \
        [str(a) for a in (args or [])]
    entry = resolve_land_command(command)
    if entry is None and isinstance(command, str) \
            and " " in command.strip():
        parts = command.strip().split()
        entry = resolve_land_command(parts[0])
        argv = parts[1:] + argv
    if entry is None:
        return {"ok": False, "command": None,
                "result": {"ok": False, "reason": "unknown_command",
                           "command": str(command)},
                "reply": "🏗️ Unknown land command. Try "
                         "/arena land.",
                "menu": None, "notify": [], "effects": None}
    name = entry["name"]
    menu = None
    if name == "arena_land":
        result = land_menu(office, tenant, member, "land_home",
                           now=now)
        menu = result
        reply = result["numbered"]
    elif name == "arena_districts":
        result = office.districts(tenant, now=now)
        menu = land_menu(office, tenant, member,
                         "land_districts", now=now)
        reply = _reply_for(name, result)
    elif name == "arena_plots":
        result = office.plots(tenant, " ".join(argv), now=now)
        reply = _reply_for(name, result)
    elif name == "arena_buyland":
        if not argv:
            result = {"ok": False, "reason": "usage",
                      "detail": entry["verb_usage"]}
        else:
            count: Any = 1
            target_args = argv
            if len(argv) > 1 and (argv[-1].isdigit()
                                  or argv[-1].lower() in (
                                      "all", "all_affordable",
                                      "affordable", "max")):
                count = int(argv[-1]) if argv[-1].isdigit() \
                    else argv[-1]
                target_args = argv[:-1]
            target = "-".join(target_args)
            result = office.buy_plot(tenant, member, target, count,
                                     now=now, op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_build":
        if not argv:
            result = {"ok": False, "reason": "usage",
                      "detail": entry["verb_usage"]}
            menu = land_menu(office, tenant, member,
                             "land_buildings", now=now)
        else:
            plot_arg = argv[1] if len(argv) > 1 \
                and argv[1] != "permit" else ""
            result = office.build(
                tenant, member, argv[0], plot_arg,
                use_permit="permit" in argv[1:],
                now=now, op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_buildall":
        if not argv:
            result = {"ok": False, "reason": "usage",
                      "detail": entry["verb_usage"]}
        else:
            result = office.build_all(
                tenant, member, argv[0],
                use_permit="permit" in argv[1:],
                now=now, op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_giftland":
        if len(argv) < 2:
            result = {"ok": False, "reason": "usage",
                      "detail": entry["verb_usage"]}
        else:
            result = office.gift_plot(
                tenant, member, argv[0],
                argv[1].lstrip("@"), now=now, op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_sellland":
        if not argv:
            result = {"ok": False, "reason": "usage",
                      "detail": entry["verb_usage"]}
        else:
            price = None
            if len(argv) > 1:
                price = int(argv[1]) if argv[1].isdigit() else None
                if price is None:
                    result = {"ok": False, "reason": "bad_price",
                              "detail": "price must be a number"}
                    reply = _reply_for(name, result)
                    return {"ok": False, "command": name,
                            "result": result, "reply": reply,
                            "menu": None, "notify": [],
                            "effects": None}
            result = office.sell_plot(tenant, member, argv[0],
                                      price, now=now,
                                      op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_buylisted":
        if not argv:
            result = office.listings(tenant, now=now)
            menu = land_menu(office, tenant, member,
                             "land_listings", now=now)
            reply = menu["numbered"]
        else:
            result = office.buy_listed(tenant, member, argv[0],
                                       now=now, op_id=op_id)
            reply = _reply_for(name, result)
    elif name == "arena_myplots":
        result = office.myplots(tenant, member, now=now)
        menu = land_menu(office, tenant, member, "land_myplots",
                         now=now)
        reply = _reply_for(name, result)
    elif name == "arena_collectrent":
        result = office.collect_rent(tenant, member, now=now,
                                     op_id=op_id)
        reply = _reply_for(name, result)
    elif name == "arena_blackmarket":
        if argv and argv[0].lower() == "buy" and len(argv) > 1:
            result = office.blackmarket_buy(
                tenant, member, argv[1], now=now, op_id=op_id)
        elif argv and argv[0].lower() == "sell" and len(argv) > 1:
            result = office.blackmarket_sell(
                tenant, member, argv[1], now=now, op_id=op_id)
        elif argv and argv[0].lower() == "register" \
                and len(argv) > 1:
            result = office.register_plot(
                tenant, member, argv[1], now=now, op_id=op_id)
        else:
            result = office.blackmarket(tenant, member, now=now)
            menu = land_menu(office, tenant, member,
                             "land_blackmarket", now=now)
        reply = _reply_for(name, result)
    elif name == "arena_landbarons":
        result = office.leaderboard(tenant, now=now)
        reply = _reply_for(name, result)
    elif name == "arena_landconfig":
        try:
            patch = json.loads(" ".join(argv)) if argv else {}
        except ValueError:
            patch = {}
        if not patch:
            result = {"ok": False, "reason": "usage",
                      "detail": 'landconfig {"land": '
                                '{"stamp_duty_pct": 3}}'}
        else:
            result = office.configure(tenant, member, role, patch,
                                      now=now, op_id=op_id)
        reply = _reply_for(name, result) if result.get("ok") \
            else f"🏗️ {result.get('detail') or result.get('reason')}"
    else:  # pragma: no cover - catalog is closed above
        result = {"ok": False, "reason": "unimplemented"}
        reply = _reply_for(name, result)
    return {"ok": bool(result.get("ok")), "command": name,
            "result": result, "reply": reply, "menu": menu,
            "notify": result.get("notify") or [],
            "effects": result.get("effects")}


def dispatch_land_action(office: LandOffice, tenant: str,
                         member: str, action_id: str, *,
                         role: str = "member", op_id: str = "",
                         now: float | None = None
                         ) -> dict[str, Any]:
    """Execute a menu button action; menu-to-menu actions return
    the next menu render, leaf actions run for real."""
    action = str(action_id or "")
    menu_for = {
        "land_home": "land_home",
        "land_districts": "land_districts",
        "land_buildings": "land_buildings",
        "land_buildall_menu": "land_buildall_menu",
        "land_myplots": "land_myplots",
        "land_blackmarket": "land_blackmarket",
        "land_listings": "land_listings",
    }
    if action in menu_for:
        menu = land_menu(office, tenant, member, menu_for[action],
                         now=now)
        return {"ok": True, "command": None, "result": menu,
                "reply": menu["numbered"], "menu": menu,
                "notify": [], "effects": None}
    if action.startswith("land_district."):
        menu = land_menu(office, tenant, member,
                         "land_district:" + action.split(".", 1)[1],
                         now=now)
        return {"ok": True, "command": None, "result": menu,
                "reply": menu["numbered"], "menu": menu,
                "notify": [], "effects": None}
    leaf: tuple[str, list[str]] | None = None
    if action == "land_collect":
        leaf = ("collectrent", [])
    elif action == "land_leaderboard":
        leaf = ("landbarons", [])
    elif action.startswith("land_buy."):
        leaf = ("buyland", [action.split(".", 1)[1]])
    elif action.startswith("land_buy5."):
        leaf = ("buyland", [action.split(".", 1)[1], "5"])
    elif action.startswith("land_buyall."):
        leaf = ("buyland", [action.split(".", 1)[1], "all"])
    elif action.startswith("land_buyafford."):
        leaf = ("buyland",
                [action.split(".", 1)[1], "all_affordable"])
    elif action.startswith("land_buildall."):
        leaf = ("buildall", [action.split(".", 1)[1]])
    elif action.startswith("land_build."):
        leaf = ("build", [action.split(".", 1)[1]])
    elif action.startswith("land_bm."):
        leaf = ("blackmarket",
                ["buy", action.split(".", 1)[1]])
    elif action.startswith("land_buylisted."):
        leaf = ("buylisted", [action.split(".", 1)[1]])
    elif action.startswith("land_plot."):
        leaf = ("myplots", [])
    if leaf is None:
        return {"ok": False, "command": None,
                "result": {"ok": False,
                           "reason": "unknown_action",
                           "action": action},
                "reply": "🏗️ Unknown land action.",
                "menu": None, "notify": [], "effects": None}
    return dispatch_land(office, tenant, member, leaf[0], leaf[1],
                         role=role, op_id=op_id, now=now)
