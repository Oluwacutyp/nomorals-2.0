"""Devon Arena Empire: the whole living-world surface, one system.

Wave 48 (builder A), renamed wave 49 (git history).
This is Devon's own empire department, extending the arena modules that already own pieces (careers
promotion, justice council/jail/bail/pardon/decree, vaults
bunker/safe, land rent, life_sim transport, board, quests)
instead of duplicating them: one tenant-isolated world state, one
exactly-once receipt ledger, one conserved-money audit, and every
reply carrying buttons *and* a numbered fallback from the one
menu model (:mod:`nomorals.arena.menus`).

Surfaces, each generated (seeded per tenant/day, never a preset
table pretending to live), multi-tenant, exactly-once by ``op_id``:

* **Work / tax / transport / garage / promotion / quest buttons**
  — hub menus whose taps actually execute: a generated shift pays
  a wage and accrues tax, transport routes collect fares into a
  pending till, the garage buys/upgrades vehicles (each level
  raises the owner's transport fare share) and renews the
  vehicle licence that keeps that share flowing, promotion is
  an exam gate on XP, quests are generated objectives with
  progress.  Daytime gates apply (work/transport/garage by day).
* **Global land: sold-out, restock, auction** — one global pool
  across tenants (ownership stays tenant-scoped), districts with
  finite plots, an honest ``sold_out`` state, generated restock
  waves, and escrowed auctions that settle exactly once.
* **Bulk buy/build shortfall math** — tiered unit pricing, total,
  affordable quantity, exact money/material shortfall, and
  all-or-nothing or partial execution that never overdraws.
* **Collect / paytax / deposit / vault withdraw** — pending
  earnings collect to the Àpò Purse pocket (wallet), accrued tax
  pays to treasury (partial allowed, exact remainder), deposits
  move pocket -> Personal Vault (the bank balance) and vault
  withdrawals move it back to the pocket, each
  ``amount|all|half|percent``, exactly-once by ``op_id``.  The
  old Ìpamọ Safe was a duplicate beside that bank vault: it
  folds lazily into bank exactly once (``safe_folded`` marker,
  legacy ``safe`` drained to 0, counted once), and every safe
  door/button/plain word is now a plain alias for the Personal
  Vault bank deposit/withdraw/statement.  No tier, no cap, no
  upgrade charge — the upgrade alias explains that and moves
  nothing.  Ordinary rob cannot touch the Personal Vault; only
  the owner's withdraw moves it back to the pocket.
* **Hidden objective, world-first** — a generated secret objective
  per tenant-season; progress is tracked silently, the first
  completer claims the world-first title exactly once, and only
  then is the objective revealed.
* **Pass + Paystack checkout, numbered fallback** — pass tiers
  with a checkout session rendered as buttons and numbered
  options.  The provider leg is **fake/sandbox by construction**:
  no network, no real payment, labelled ``fake`` in every payload;
  confirmation is idempotent like a webhook replay.
* **Diamond Strongroom / rob / gun / diamonds** — diamonds stash in the strongroom (not the Shelter Bunker airlock),
  robbery targets wallet+diamonds, a gun raises defence (and a
  robber's gun raises attack); every spark/diamond moves, none
  is created by violence.
* **Devon Deep Ore loop + unified arms** — mining yields ore
  (Ember/River/Star) beside diamonds; the Devon Ore Exchange
  buys it back at a seeded daily price (treasury first, tracked
  mint for the rest), so mine -> hold/risk -> sell is one loop
  in this wallet.  Guns carry ammo (combat-catalogue packs,
  starter rounds on purchase): an armed rob/shoot spends a
  round, and one defence law — gun + mercenaries + vest charges
  + stance (combat stances) — answers both, instead of the
  floor/combat/empire split.  Loose ore is rob-exposed like
  loose diamonds; the Personal Vault/strongroom stay untouched.
* **Council / jail / decree / bail / pardon** — council seats,
  decrees proposed/voted/enacted (tax rate, rent cap, amnesty),
  jail sentences, bail escrow to treasury, pardon by council.
* **Personal Vault, billions** — vault (bank) balances are
  exact big integers (billions and beyond, no float anywhere),
  uncapped, formatted compactly without losing the exact
  figure.
* **Rentinfo breakdown / district hold / pass / daytime** —
  per-plot rent decomposed (base, district-hold multiplier, pass
  boost, tax, upkeep, net), collectable by day.

Money is conserved and auditable.  Bound to the canonical
GroupEconomy ledger (the hub always binds), pocket / Personal
Vault bank / treasury are mirrors of the one ledger — legacy
empire balances migrate in exactly once, every operation
journals its exact account deltas through the one bank door
(blacklist + clean-money + frozen-vault rule), and there is
no second empire money supply; pending/escrow/vault_held are
named local claims.  Unbound standalone, ``minted - burned``
equals wallets+banks+pending+treasury+escrow
(:meth:`EmpireWorld.audit_conservation` both ways).  Display
names are phone/JID-redacted; member keys never appear in
replies.  No shared registries are edited; the integrator plugs
:func:`empire_integrator_bundle` in.
"""
from __future__ import annotations

import copy
import hashlib
import secrets
import re
import time
from datetime import datetime, timezone
from typing import Any

from ..community.group_economy import canonical_member_key
from .menus import Menu, MenuAction, render_numbered, render_telegram, render_whatsapp

__all__ = [
    "EmpireError", "EmpireWorld", "PASS_TIERS", "VEHICLES",
    "GUNS", "DISTRICTS", "DECREE_KINDS", "bulk_quote",
    "format_big", "redact_phones", "safe_name", "day_phase",
    "SAFE_LABEL", "VAULT_LABEL", "LEGACY_SAFE_LABEL",
    "PURSE_LABEL", "SAFE_PROTECTION", "VAULT_PROTECTION",
    "resolve_safe_amount", "resolve_vault_amount",
    "GARAGE_MAX_LEVEL", "LICENCE_TERM_DAYS",
    "garage_upgrade_cost", "licence_renewal_fee",
    "vehicle_fare_bps",
    "catalog_entries", "control_entries", "parity_cells",
    "WORK_DAILY_CAP", "HUB_CONTRACTS", "ROB_COOLDOWN_S",
    "ORES", "ORE_ALIASES", "AMMO_PACKS", "DEFENCE_STANCES",
    "SHOOT_COOLDOWN_S", "AMMO_CAP_PER_TYPE",
    "INDEX_MAX_LEVERAGE", "INDEX_STALE_S",
    "EXAM_MAX_WRONG", "EXAM_LOCK_S", "RIDE_COOLDOWN_S",
    "TAX_CLEARANCE_GATES",
    "empire_integrator_bundle", "audit_empire",
    "STRONGROOM_LABEL", "SHELTER_BUNKER_LABEL",
    "journal_account_deltas",
]

_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{6,}\d")
_JID_RE = re.compile(r"\S+@(?:s\.whatsapp\.net|c\.us|lid|g\.us)\b", re.I)

#: Empire pass law: a pass is not rent-boost only — each tier
#: also raises the empire daily shift cap (free 4 = careers
#: parity, silver 8, gold 12, diamond 20).  Bounded on purpose:
#: the world/careers 35-700+ limits belong to those doors, the
#: empire hub is not an unbounded farm.
PASS_TIERS: dict[str, dict[str, Any]] = {
    "free": {"price_kobo": 0, "rent_boost_bps": 0,
             "shift_limit": 4, "label": "Free"},
    "silver": {"price_kobo": 150_000, "rent_boost_bps": 500,
               "shift_limit": 8, "label": "Silver Pass"},
    "gold": {"price_kobo": 400_000, "rent_boost_bps": 1200,
             "shift_limit": 12, "label": "Gold Pass"},
    "diamond": {"price_kobo": 1_000_000, "rent_boost_bps": 2500,
                "shift_limit": 20, "label": "Diamond Pass"},
}
VEHICLES: dict[str, dict[str, Any]] = {
    "okada": {"price": 8_000, "fare_bps": 300, "label": "Okada"},
    "keke": {"price": 25_000, "fare_bps": 600, "label": "Keke"},
    "bus": {"price": 120_000, "fare_bps": 1100, "label": "Bus"},
    "truck": {"price": 350_000, "fare_bps": 1700, "label": "Truck"},
}
GUNS: dict[str, dict[str, Any]] = {
    "pistol": {"price": 15_000, "power": 2, "label": "Pistol"},
    "shotgun": {"price": 45_000, "power": 4, "label": "Shotgun"},
    "rifle": {"price": 120_000, "power": 7, "label": "Rifle"},
}
#: Hub contracts: base-price parity with combat
#: CONTRACT_CATALOG (mercenary per contract-day, vest per unit);
#: combat's seeded market drift stays combat-side, named here.
HUB_CONTRACTS: dict[str, dict[int, dict[str, Any]]] = {
    "mercenary": {1: {"price": 70, "skill": 14},
                  2: {"price": 160, "skill": 30},
                  3: {"price": 360, "skill": 55}},
    "vest": {1: {"price": 90, "charges": 3, "absorb_pct": 40},
             2: {"price": 220, "charges": 6, "absorb_pct": 60},
             3: {"price": 520, "charges": 10, "absorb_pct": 80}},
}
VEST_CHARGE_CAP = 30
#: Garage law: a vehicle upgrades to level 5; every level adds
#: 100bps (1%) to the owner's share of each transport fare.
#: Buying a vehicle includes a 30-day licence; fare share only
#: flows while the licence is live, renewal stacks 30 more days
#: from the later of now/expiry (early renewal loses nothing).
#: Legacy vehicles with no licence stamp are grandfathered
#: until their first renewal sets an expiry.
GARAGE_MAX_LEVEL = 5
GARAGE_LEVEL_BPS = 100
LICENCE_TERM_DAYS = 30


def vehicle_fare_bps(vehicle: str, level: int) -> int:
    spec = VEHICLES.get(str(vehicle)) or {}
    return int(spec.get("fare_bps") or 0) \
        + max(0, int(level)) * GARAGE_LEVEL_BPS


def garage_upgrade_cost(vehicle: str, level: int) -> int:
    """Cost of the next level: half the vehicle price, rising
    with each level already fitted."""
    spec = VEHICLES.get(str(vehicle)) or {}
    return int(spec.get("price") or 0) * (max(0, int(level)) + 1) // 2


def licence_renewal_fee(vehicle: str) -> int:
    spec = VEHICLES.get(str(vehicle)) or {}
    return max(400, int(spec.get("price") or 0) // 25)
MINE_COOLDOWN_S = 3600.0
MINE_DIAMONDS = 1
#: Devon Deep Ore: mined beside diamonds, sold to the Devon
#: Ore Exchange at a seeded daily price (tenant/day/ore drift
#: +-20% of base, replayable on every surface).  ``yield`` is
#: the inclusive per-mine range when the seam hits.
ORES: dict[str, dict[str, Any]] = {
    "ember": {"label": "Ember Ore", "base_price": 120,
              "yield": (2, 5), "seam_pct": 100},
    "river": {"label": "River Ore", "base_price": 320,
              "yield": (1, 3), "seam_pct": 55},
    "star": {"label": "Star Ore", "base_price": 950,
             "yield": (1, 2), "seam_pct": 22},
}
ORE_ALIASES = {"ember_ore": "ember", "river_ore": "river",
               "star_ore": "star", "ore": "ember"}
#: Ammo packs: base-price parity with combat CONTRACT_CATALOG
#: ``ammo`` (tier -> pack); combat's seeded drift stays there.
AMMO_PACKS: dict[int, dict[str, Any]] = {
    1: {"price": 40, "rounds": 10, "ammo_type": "standard",
        "dmg": 1},
    2: {"price": 110, "rounds": 10, "ammo_type": "ap",
        "dmg": 2},
    3: {"price": 260, "rounds": 10, "ammo_type": "incendiary",
        "dmg": 3},
}
AMMO_TYPES = tuple(p["ammo_type"] for p in AMMO_PACKS.values())
AMMO_CAP_PER_TYPE = 500  # combat carried-ammo ceiling
GUN_STARTER_ROUNDS = 3    # floor .buy gun parity
SHOOT_COOLDOWN_S = 600.0
#: Defence stances: combat _STANCES law, empire spelling.
#: def_mult scales defence power; loot_mult scales what a
#: successful rob actually carries away from this member.
DEFENCE_STANCES: dict[str, dict[str, float]] = {
    "balanced": {"def_mult": 1.0, "loot_mult": 1.0},
    "fortress": {"def_mult": 1.35, "loot_mult": 0.6},
    "vault": {"def_mult": 1.1, "loot_mult": 0.35},
    "ambush": {"def_mult": 0.9, "loot_mult": 1.1},
}
#: Global districts: finite plots is what makes sold-out real.
DISTRICTS: dict[str, dict[str, Any]] = {
    "ikeja": {"label": "Ikeja", "plots": 12, "base_price": 50_000,
              "base_rent": 2_500},
    "lekki": {"label": "Lekki", "plots": 8, "base_price": 180_000,
              "base_rent": 9_000},
    "surulere": {"label": "Surulere", "plots": 16,
                 "base_price": 30_000, "base_rent": 1_400},
    "abuja_central": {"label": "Abuja Central", "plots": 6,
                      "base_price": 400_000, "base_rent": 20_000},
    "accra_osu": {"label": "Accra Osu", "plots": 10,
                  "base_price": 90_000, "base_rent": 4_200},
    "nairobi_westlands": {"label": "Nairobi Westlands", "plots": 10,
                          "base_price": 110_000, "base_rent": 5_100},
}
DECREE_KINDS = ("tax_rate", "rent_cap", "amnesty", "restock")
_JOBS = ("dispatcher", "market runner", "generator tech",
         "estate agent", "studio hand", "logistics lead",
         "data clerk", "event usher")
_QUESTS = ("deliver {n} parcels", "collect rent {n} times",
           "work {n} shifts", "win {n} auctions",
           "deposit {n} times", "ride transport {n} times")
_HIDDEN = ("work_shifts", "collects", "deposits", "auctions_won",
           "quests_done", "rent_collects")
DAY_START, DAY_END = 6, 18
#: Empire base shift cap: parity with the careers default
#: (``max_shifts_per_day`` 4); empire pass tiers raise it
#: (see PASS_TIERS).  One law for single shifts and batches
#: alike — the hub is not a farm around careers.
WORK_DAILY_CAP = 4
#: Tax-clearance law: arrears gate promotion, land purchase
#: and transport rides (Merlin seam condition)
#: (``tax_clearance_required``) — work and paytax are never
#: gated, so arrears can always be earned and paid down; the
#: gate is a consequence, never a trap.
TAX_CLEARANCE_GATES = ("promotion", "land_buy",
                       "transport_ride")
#: Rob law: one attempt per hour per attacker; heat builds per
#: attempt and jails at 5 (server-side salt seed, never op_id).
ROB_COOLDOWN_S = 3600.0
ROB_HEAT_JAIL = 5
#: Devon Index (paper sparks only): leveraged long/short on an
#: injectable live oracle; stale/unverified quotes refuse by
#: name, seeded prices are never labelled live.
INDEX_MAX_LEVERAGE = 10
INDEX_STALE_S = 120.0
INDEX_MAINTENANCE_BPS = 1000  # liquidate at <=10% equity left
#: Promotion exam law: three wrong answers lock the exam for
#: a day — the question is seeded per rank, so unlimited
#: guesses brute-force it (proven: won on guess 60).
EXAM_MAX_WRONG = 3
EXAM_LOCK_S = 86400.0
#: Transport law: one ride per five minutes per rider, and a
#: rider never earns their own fare share (same-instant ride
#: spam farmed quest progress + pending, proven).
RIDE_COOLDOWN_S = 300.0
#: Pass checkout law: a checkout lives one hour; garbage
#: replies never default to pay, cancelled never revives,
#: and a lower tier never overwrites a higher pass.
PASS_CHECKOUT_TTL_S = 3600.0
_PASS_RANK = {"free": 0, "silver": 1, "gold": 2, "diamond": 3}
#: One vault, one name: the bank balance IS the Personal
#: Vault.  The old Ìpamọ Safe duplicated it beside the bank;
#: it folded in (see EmpireWorld._fold_safe) and "safe" is
#: now only a plain alias door, never a second balance.
VAULT_LABEL = "Personal Vault"
SAFE_LABEL = VAULT_LABEL  # legacy import name, vault label
LEGACY_SAFE_LABEL = "Ìpamọ Safe"
PURSE_LABEL = "Àpò Purse"
#: Honest protection line: rob loots the pocket only; the
#: Personal Vault (bank) is untouched by robbery.
VAULT_PROTECTION = (
    "Ordinary rob cannot touch your Personal Vault (bank) "
    "money — only your own withdraw moves it back to your "
    "Àpò Purse. The old Ìpamọ Safe folded into this vault; "
    "'safe' is now a plain alias for it, with no tier, cap "
    "or upgrade charge.")
SAFE_PROTECTION = VAULT_PROTECTION  # legacy import name
#: Bunker naming, converged: three different things wore one
#: name.  The vaults airlock shelter is the Shelter Bunker
#: (plain word ``bunker``); the empire diamond stash is the
#: Diamond Strongroom (``arena_empire_bunker`` /
#: ``empire_bunker`` ids stay as delivered aliases, state
#: field ``bunker_diamonds`` unchanged); the floor HP shelter
#: is the Fallout Shelter.  No surface calls two of them
#: just "Bunker" any more.
STRONGROOM_LABEL = "Diamond Strongroom"
SHELTER_BUNKER_LABEL = "Shelter Bunker"


def resolve_safe_amount(raw: Any, available: int) -> int | None:
    """``amount|all|half|percent`` against ``available``.

    Returns the exact integer to move, or ``None`` for an
    unparseable/out-of-range spec.  Zero/negative results are
    returned as-is so callers refuse them loudly (never a
    silent no-op success).  Percent floors (``25%``/``25
    percent`` of 101 is 25); ``half`` floors too."""
    available = int(available)
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    text = str(raw if raw is not None else "").strip().lower()
    text = text.replace(",", "").replace("₦", "").strip()
    if text == "all":
        return available
    if text == "half":
        return available // 2
    pct = None
    if text.endswith("%"):
        pct = text[:-1].strip()
    elif text.endswith("percent"):
        pct = text[:-len("percent")].strip()
    if pct is not None:
        try:
            value = float(pct)
        except ValueError:
            return None
        if value <= 0 or value > 100:
            return None
        return int(available * value // 100)
    try:
        return int(text)
    except ValueError:
        return None


#: Vault spelling of the same amount law (safe = alias).
resolve_vault_amount = resolve_safe_amount


class EmpireError(ValueError):
    """Refused loudly, never silently defaulted."""


def redact_phones(text: Any) -> str:
    out = _JID_RE.sub("[hidden]", str(text or ""))
    return _PHONE_RE.sub("[hidden]", out)


def safe_name(name: Any, fallback: str = "Citizen") -> str:
    cleaned = redact_phones(name).strip()
    cleaned = re.sub(r"\[hidden\]", "", cleaned).strip(" -|")
    return cleaned[:40] or fallback


def format_big(amount: int) -> str:
    """Exact big-int formatting: compact + full figure, no float."""
    n = int(amount)
    sign = "-" if n < 0 else ""
    a = abs(n)
    for suffix, scale in (("T", 10**12), ("B", 10**9),
                          ("M", 10**6), ("K", 10**3)):
        if a >= scale:
            whole, rem = divmod(a, scale)
            frac = (rem * 100) // scale
            return f"{sign}{whole}.{frac:02d}{suffix} ({n:,})"
    return f"{n:,}"


def day_phase(now: float, tz_offset_hours: float = 0.0) -> str:
    hour = (datetime.fromtimestamp(now, timezone.utc).hour
            + tz_offset_hours) % 24
    return "day" if DAY_START <= hour < DAY_END else "night"


def bulk_quote(*, unit_price: int, qty: int, balance: int,
               materials: dict[str, int] | None = None,
               per_unit_materials: dict[str, int] | None = None,
               tiers: list[tuple[int, int]] | None = None,
               ) -> dict[str, Any]:
    """Bulk buy/build math: tiered pricing, exact shortfalls.

    ``tiers`` = [(min_qty, discount_bps), ...]; best applicable
    discount wins.  Returns total, affordable qty (money *and*
    materials), money shortfall for the full qty, and per-material
    shortfall.  Pure integer math."""
    if qty <= 0 or unit_price < 0 or balance < 0:
        raise EmpireError("qty>0, unit_price>=0, balance>=0 required")
    discount = 0
    for min_qty, bps in (tiers or [(10, 500), (50, 1000),
                                   (100, 1500)]):
        if qty >= min_qty:
            discount = max(discount, int(bps))
    eff_unit = unit_price - (unit_price * discount) // 10_000
    total = eff_unit * qty
    afford_money = qty if eff_unit == 0 else min(qty, balance // eff_unit)
    mats = materials or {}
    per = per_unit_materials or {}
    afford = afford_money
    mat_short: dict[str, int] = {}
    for name, need_per in per.items():
        have = int(mats.get(name, 0))
        if need_per > 0:
            afford = min(afford, have // need_per)
            short = need_per * qty - have
            if short > 0:
                mat_short[name] = short
    return {
        "qty": qty, "unit_price": unit_price,
        "effective_unit": eff_unit, "discount_bps": discount,
        "total": total, "balance": balance,
        "affordable_qty": max(0, afford),
        "money_shortfall": max(0, total - balance),
        "material_shortfall": mat_short,
        "can_afford_all": total <= balance and not mat_short,
    }


def _seeded(*parts: Any) -> int:
    return int(hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()[:16], 16)



def journal_account_deltas(economy: Any, tenant: str,
                           deltas: dict[str, int], *,
                           op_id: str, reason: str,
                           actor: str = "") -> list[dict]:
    """Journal mirror deltas onto the canonical ledger.

    THE one money door for bound departments (empire, floor):
    account keys are ledger members (``""`` treasury, a member
    key for the pocket, ``bank:<member>`` for the Personal
    Vault).  Negative and positive deltas pair into
    ``paired_move`` legs first — same-member pocket<->vault
    pairs journal as ``bank_deposit`` / ``bank_withdraw`` so
    the bank-deposit blacklist binds at the operation, every
    door alike — and only the unpaired remainder is issuance
    (``convert_credit``) or sink (``convert_debit``, routed
    through the pocket for vault/treasury accounts).  A credit
    into a blacklisted vault raises the ledger's
    ``BankBlacklistedError``; callers pre-check and refuse by
    name before mutating.  Legs carry deterministic op ids
    under ``op_id`` so a crash-retry replays receipts and
    moves nothing twice.  Returns the legs journaled."""
    work = {str(k): int(v) for k, v in deltas.items() if int(v)}
    legs: list[dict] = []
    seq = 0

    def leg_id(kind: str) -> str:
        nonlocal seq
        seq += 1
        return f"{op_id}:{kind}:{seq}"

    def pair(src: str, dst: str, amount: int) -> None:
        if src and dst == f"bank:{src}":
            kind = "bank_deposit"
        elif dst and src == f"bank:{dst}":
            kind = "bank_withdraw"
        else:
            kind = "empire_move"
        ok = economy.paired_move(
            tenant, src, dst, amount, kind, reason[:300],
            op_id=leg_id(kind))
        if not ok:
            raise EmpireError(
                f"canonical ledger refused {kind} leg "
                f"({amount}) for {reason}; mirrors resync "
                "from the ledger, nothing forks")
        legs.append({"src": src, "dst": dst,
                     "amount": amount, "kind": kind})
        work[src] += amount
        work[dst] -= amount

    # Same-member pocket<->vault first: the bank door law.
    for account in sorted(list(work)):
        if account.startswith("bank:"):
            member = account[len("bank:"):]
            if work.get(member, 0) < 0 < work.get(account, 0):
                pair(member, account, min(-work[member],
                                          work[account]))
            elif work.get(account, 0) < 0 < work.get(member, 0):
                pair(account, member, min(-work[account],
                                          work[member]))
    # Then any remaining paired moves (charges to treasury,
    # rob loot, auction escrow release, ...).
    for src in sorted(list(work)):
        while work.get(src, 0) < 0:
            dst = next((d for d in sorted(work)
                        if work[d] > 0), None)
            if dst is None:
                break
            pair(src, dst, min(-work[src], work[dst]))
    # Unpaired remainder: tracked issuance / sink.
    for account in sorted(list(work)):
        amount = work[account]
        if amount > 0:
            entry = economy.convert_credit(
                tenant, account, amount, reason[:300],
                ref="arena:canonical", op_id=leg_id("issue"))
            if entry is None:
                raise EmpireError(
                    f"canonical issuance refused ({amount}) "
                    f"for {reason}")
            legs.append({"src": "", "dst": account,
                         "amount": amount, "kind": "issue"})
        elif amount < 0:
            sink = -amount
            if account.startswith("bank:"):
                member = account[len("bank:"):]
                if not economy.bank_withdraw(
                        tenant, member, sink,
                        op_id=leg_id("bank_withdraw")):
                    raise EmpireError(
                        "canonical vault sink refused for "
                        f"{reason}")
                if economy.convert_debit(
                        tenant, member, sink, reason[:300],
                        ref="arena:canonical",
                        op_id=leg_id("sink")) is None:
                    raise EmpireError(
                        f"canonical sink refused for {reason}")
            elif account == "":
                route = actor or next(
                    (a for a in sorted(deltas)
                     if a and not a.startswith("bank:")),
                    "")
                if not route:
                    raise EmpireError(
                        "canonical treasury sink has no "
                        f"routing member for {reason}")
                if not economy.paired_move(
                        tenant, "", route, sink,
                        "empire_move", reason[:300],
                        op_id=leg_id("empire_move")):
                    raise EmpireError(
                        "canonical treasury sink refused "
                        f"for {reason}")
                if economy.convert_debit(
                        tenant, route, sink, reason[:300],
                        ref="arena:canonical",
                        op_id=leg_id("sink")) is None:
                    raise EmpireError(
                        f"canonical sink refused for {reason}")
            else:
                if economy.convert_debit(
                        tenant, account, sink, reason[:300],
                        ref="arena:canonical",
                        op_id=leg_id("sink")) is None:
                    raise EmpireError(
                        f"canonical sink refused for {reason}")
            legs.append({"src": account, "dst": "",
                         "amount": sink, "kind": "sink"})
    return legs


class EmpireWorld:
    """One world, many tenants, conserved money, exactly-once."""

    def __init__(self, state: dict[str, Any] | None = None,
                 price_fn: Any = None, economy: Any = None,
                 bank_gate: Any = None):
        # Injectable oracle: price_fn("BTC") -> {price, quote_ts,
        # freshness}; None = lazy market_data.quote (real feed).
        self.price_fn = price_fn
        self.state: dict[str, Any] = state or {}
        self.state.setdefault("tenants", {})
        self.state.setdefault("global_land", {})
        self.state.setdefault("minted", 0)
        self.state.setdefault("burned", 0)
        self._ensure_global_land()
        # Canonical ledger binding (convergence lane): bound,
        # pocket/bank/treasury are mirrors of the one
        # GroupEconomy ledger — no second money supply.
        # Unbound (standalone tests/tools) the world keeps its
        # own conserved books, exactly as before.  bank_gate
        # is the hub-wired one-bank-rule checker:
        # (tenant, member, verb, amount) -> refusal dict|None
        # for clean-money deposit / frozen-vault withdraw.
        self.economy = None
        self.bank_gate = bank_gate
        self._txn_depth = 0
        self._baseline: dict[str, int] = {}
        self._synced: set[str] = set()
        self._wrap_public()
        if economy is not None:
            self.bind_economy(economy)

    @property
    def bound(self) -> bool:
        return self.economy is not None

    def bind_economy(self, economy: Any,
                     bank_gate: Any = None) -> "EmpireWorld":
        """Bind to the canonical GroupEconomy ledger.

        Legacy empire pocket/bank/treasury balances migrate
        into the ledger exactly once per tenant (deterministic
        op ids; a crash before the snapshot persists re-runs
        and skips legs already journaled).  A bank balance
        under an active deposit blacklist is held in the
        treasury, named ``vault_held``, and lands in the
        Personal Vault when the blacklist lifts — never
        evaporated, never double-counted.  Rebinding to a
        different economy is refused: silently re-pointing
        money is how purses fork."""
        if self.economy is economy:
            if bank_gate is not None:
                self.bank_gate = bank_gate
            return self
        if self.economy is not None:
            raise ValueError(
                "EmpireWorld already bound to another economy")
        self.economy = economy
        if bank_gate is not None:
            self.bank_gate = bank_gate
        for tenant in list(self.state["tenants"]):
            self._sync_in(tenant)
        return self

    # -- canonical ledger sync / migration --------------------
    def _ledger_map(self, tenant: str) -> dict[str, int]:
        return {str(k): int(v) for k, v in
                self.economy.balances(tenant).items()}

    def _migrate_tenant(self, tenant: str, t: dict) -> None:
        if t.get("canonical_migrated"):
            return
        th = hashlib.sha256(
            str(tenant).encode()).hexdigest()[:16]
        shortfall: dict[str, int] = {}

        def issue(account: str, amount: int, label: str) -> None:
            if amount > 0:
                op = f"empire:migrate:{th}:{label}"
                if not self.economy.receipt_exists(
                        tenant, op, 1):
                    entry = self.economy.convert_credit(
                        tenant, account, amount,
                        "empire legacy balance migration",
                        ref="arena:empire:migrate", op_id=op)
                    if entry is None:
                        raise EmpireError(
                            "empire migration issuance "
                            f"refused for {label}")
            elif amount < 0:
                # A negative legacy balance cannot be debited
                # into existence; name it, never invent money.
                shortfall[label] = amount

        for key in sorted(t["members"]):
            m = t["members"][key]
            self._fold_safe(m)
            issue(key, int(m.get("wallet") or 0),
                  f"wallet:{key}")
            bank = int(m.get("bank") or 0)
            if bank > 0 and self.economy.bank_blacklist(
                    tenant, key) is not None:
                # Held in treasury, earmarked, released by
                # _release_held when the blacklist lifts.
                issue("", bank, f"held:{key}")
                m["vault_held"] = int(
                    m.get("vault_held") or 0) + bank
            else:
                issue(f"bank:{key}", bank, f"bank:{key}")
        issue("", int(t.get("treasury") or 0), "treasury")
        if shortfall:
            t["canonical_shortfall"] = shortfall
        t["canonical_migrated"] = True

    def _release_held(self, tenant: str, t: dict) -> None:
        for key in sorted(t["members"]):
            m = t["members"][key]
            held = int(m.get("vault_held") or 0)
            if held <= 0:
                continue
            th = hashlib.sha256(
                str(tenant).encode()).hexdigest()[:16]
            try:
                moved = self.economy.treasury_to_bank_vault(
                    tenant, key, held,
                    op_id=f"empire:held-release:{th}:{key}:"
                          f"{held}")
            except Exception:  # noqa: BLE001 - blacklist holds
                moved = False
            if moved:
                m["vault_held"] = 0
                m["vault_held_released"] = int(
                    m.get("vault_held_released") or 0) + held

    def _sync_in(self, tenant: str) -> dict:
        """Mirrors := canonical ledger (after one-time legacy
        migration).  Baseline for the journal is recorded
        here; members first touched mid-operation baseline
        in _member."""
        t = self._tenant(tenant)
        if not self.bound:
            return t
        self._migrate_tenant(tenant, t)
        self._release_held(tenant, t)
        balances = self._ledger_map(tenant)
        self._baseline = {"": balances.get("", 0)}
        self._synced = set()
        t["treasury"] = balances.get("", 0)
        for key, m in t["members"].items():
            self._fold_safe(m)
            m["wallet"] = balances.get(key, 0)
            m["bank"] = balances.get(f"bank:{key}", 0)
            self._baseline[key] = m["wallet"]
            self._baseline[f"bank:{key}"] = m["bank"]
            self._synced.add(key)
        return t

    def _journal_out(self, tenant: str, t: dict, op_id: str,
                     reason: str, actor: str = "") -> None:
        deltas: dict[str, int] = {
            "": int(t.get("treasury") or 0)
            - self._baseline.get("", 0)}
        for key, m in t["members"].items():
            deltas[key] = int(m.get("wallet") or 0) \
                - self._baseline.get(key, 0)
            deltas[f"bank:{key}"] = int(m.get("bank") or 0) \
                - self._baseline.get(f"bank:{key}", 0)
        journal_account_deltas(
            self.economy, tenant, deltas, op_id=op_id,
            reason=reason, actor=actor)
        # Mirrors resync from the ledger: the ledger is truth,
        # a reply built on mirrors can never fork from it.
        self._sync_in(tenant)

    _PUBLIC_OPS = (
        "grant", "balance", "treasury_read", "work",
        "work_batch", "paytax", "transport_ride", "garage_buy",
        "garage_status", "garage_upgrade", "licence_renew",
        "promotion", "quest", "quest_claim", "collect",
        "deposit", "vault_withdraw", "safe_withdraw",
        "bank_withdraw", "vault_statement", "safe_statement",
        "bank_statement", "vault_upgrade", "safe_upgrade",
        "bunker_stash", "strongroom_stash", "grant_diamonds",
        "buy_gun", "hub_board", "hire_mercenary", "buy_vest",
        "mine", "ore_board", "sell_ore", "buy_ammo",
        "set_defence", "shoot", "index_board", "index_open",
        "index_close", "index_check", "rob", "land_board",
        "land_buy", "bulk_build", "auction_open",
        "auction_bid", "auction_settle", "rentinfo",
        "pass_checkout", "pass_confirm", "council_appoint",
        "decree_propose", "decree_vote", "jail", "bail",
        "pardon", "hidden_status", "dispatch",
        "audit_conservation")

    def _wrap_public(self) -> None:
        """Every public op is one canonical transaction when
        bound: sync mirrors in, run the department law,
        journal the exact account deltas out.  Nested calls
        (safe alias -> vault, dispatch -> leaf) ride the
        outermost transaction, so money journals once."""
        import functools
        for name in self._PUBLIC_OPS:
            fn = getattr(self, name, None)
            if fn is None or getattr(fn, "_canonical_wrapped",
                                     False):
                continue

            @functools.wraps(fn)
            def wrapped(*args, _fn=fn, _name=name, **kwargs):
                if not self.bound or self._txn_depth:
                    return _fn(*args, **kwargs)
                if _name == "audit_conservation":
                    return _fn(*args, **kwargs)
                tenant = str(args[0]) if args else str(
                    kwargs.get("tenant") or "")
                actor = ""
                if len(args) > 1 and isinstance(args[1], str):
                    actor = canonical_member_key(args[1])
                op_id = str(kwargs.get("op_id") or "")
                journal_op = (
                    f"empire:{op_id}" if op_id else
                    f"empire:anon:{secrets.token_hex(12)}")
                t = self._sync_in(tenant)
                self._txn_depth += 1
                try:
                    return _fn(*args, **kwargs)
                finally:
                    self._txn_depth -= 1
                    self._journal_out(
                        tenant, t, journal_op,
                        f"empire {_name}", actor=actor)

            wrapped._canonical_wrapped = True  # type: ignore
            setattr(self, name, wrapped)

    # -- plumbing -------------------------------------------------
    def _ensure_global_land(self) -> None:
        land = self.state["global_land"]
        for did, spec in DISTRICTS.items():
            land.setdefault(did, {
                "available": spec["plots"], "owners": {},
                "restock_at": 0.0, "auctions": {}})

    def _tenant(self, tenant: str) -> dict[str, Any]:
        t = self.state["tenants"].setdefault(str(tenant), {
            "members": {}, "treasury": 0, "escrow": 0,
            "receipts": {}, "council": [], "decrees": {},
            "jail": {}, "tax_rate_bps": 1000, "rent_cap_bps": 0,
            "tz_offset": 1.0, "season": 1, "hidden": None,
            "world_first": None, "checkouts": {}, "seq": 0})
        return t

    def _member(self, t: dict, member: str,
                name: str = "") -> dict[str, Any]:
        key = canonical_member_key(member)
        if not key:
            raise EmpireError("member required")
        m = t["members"].setdefault(key, {
            "name": safe_name(name), "wallet": 0, "bank": 0,
            "safe": 0, "safe_folded": True,
            "safe_folded_amount": 0, "pending": 0, "diamonds": 0,
            "bunker_diamonds": 0, "tax_due": 0, "xp": 0, "rank": 0,
            "vehicle": "", "vehicle_level": 0,
            "licence_until": 0.0, "gun": "",
            "pass": "free", "plots": [], "quest": None,
            "work_day": -1, "shifts_today": 0,
            "counters": {}, "materials": {},
            "mercenaries": [], "vest": None, "mine_at": 0.0,
            "rob_at": 0.0, "rob_heat": 0, "index_positions": [],
            "ore": {}, "ammo": {}, "defence_stance": "balanced",
            "shoot_at": 0.0, "downed_until": 0.0})
        m.setdefault("mercenaries", [])
        m.setdefault("vest", None)
        m.setdefault("mine_at", 0.0)
        m.setdefault("rob_at", 0.0)
        m.setdefault("rob_heat", 0)
        m.setdefault("index_positions", [])
        m.setdefault("vehicle", "")
        m.setdefault("vehicle_level", 0)
        m.setdefault("licence_until", 0.0)
        # Legacy members predate ore/ammo/stance: start empty/
        # balanced, never at a guessed holding.
        if not isinstance(m.get("ore"), dict):
            m["ore"] = {}
        if not isinstance(m.get("ammo"), dict):
            m["ammo"] = {}
        if m.get("defence_stance") not in DEFENCE_STANCES:
            m["defence_stance"] = "balanced"
        m.setdefault("shoot_at", 0.0)
        m.setdefault("downed_until", 0.0)
        if name:
            m["name"] = safe_name(name, m["name"])
        self._fold_safe(m)
        m.setdefault("vault_held", 0)
        if self.bound and key not in self._synced:
            # First touch of a member the sync-in had not seen
            # (new to empire, maybe rich on the canonical
            # ledger): mirrors and journal baseline come from
            # the ledger, never from a guessed zero.  Tenant
            # is recovered from the tenant dict identity.
            tenant = next(
                (name_ for name_, tt in
                 self.state["tenants"].items() if tt is t), "")
            if tenant:
                if not t.get("canonical_migrated"):
                    self._sync_in(tenant)
                else:
                    balances = self._ledger_map(tenant)
                    m["wallet"] = balances.get(key, 0)
                    m["bank"] = balances.get(f"bank:{key}", 0)
                    self._baseline.setdefault(key, m["wallet"])
                    self._baseline.setdefault(
                        f"bank:{key}", m["bank"])
                    self._synced.add(key)
        return m

    @staticmethod
    def _fold_safe(m: dict) -> int:
        """Lazy exactly-once fold: legacy ``safe`` -> ``bank``
        (the Personal Vault), drained to 0 under the
        ``safe_folded`` marker.  The original balance can
        never fold twice (it is zeroed as it moves, so a
        second touch moves 0); a legacy balance that somehow
        reappears after the marker still folds rather than
        stranding money outside conservation.  Returns the
        amount folded by this touch."""
        m.setdefault("wallet", 0)
        m.setdefault("bank", 0)
        m.setdefault("pending", 0)
        legacy = int(m.get("safe") or 0)
        if legacy:
            m["bank"] = int(m["bank"]) + legacy
            m["safe"] = 0
            m["safe_folded_amount"] = int(
                m.get("safe_folded_amount") or 0) + legacy
        m["safe"] = 0
        m["safe_folded"] = True
        return legacy

    def _once(self, t: dict, op_id: str) -> dict | None:
        if op_id and op_id in t["receipts"]:
            dup = copy.deepcopy(t["receipts"][op_id])
            dup["duplicate"] = True
            return dup
        return None

    def _record(self, t: dict, op_id: str,
                result: dict) -> dict:
        result.setdefault("duplicate", False)
        if op_id:
            t["receipts"][op_id] = copy.deepcopy(result)
            if len(t["receipts"]) > 5000:  # bounded, oldest out
                for k in list(t["receipts"])[:1000]:
                    del t["receipts"][k]
        return result

    def _mint(self, amount: int) -> None:
        self.state["minted"] += int(amount)

    def _menu(self, menu_id: str, title: str, body: str,
              actions: list[tuple]) -> dict[str, Any]:
        # Actions are (id, label, command[, args]) — args ride
        # the tap itself so Deposit All really deposits all.
        menu = Menu(id=menu_id, title=title, body=redact_phones(body),
                    actions=[MenuAction(
                        a[0], a[1], a[2],
                        args=tuple(a[3]) if len(a) > 3 else ())
                        for a in actions])
        return {"whatsapp": render_whatsapp(menu),
                "telegram": render_telegram(menu),
                "numbered": render_numbered(menu),
                "actions": [a.id for a in menu.actions],
                "action_args": {a.id: list(a.args)
                                for a in menu.actions if a.args}}

    def _vault_menu(self) -> dict[str, Any]:
        # Buttons say Vault, never Safe; the command primary
        # keeps its catalog name (arena_empire_safe) so every
        # delivered card/session still resolves, and old
        # empire_safe_* button ids still dispatch as aliases.
        return self._menu(
            "empire_vault", f"🔐 {VAULT_LABEL}",
            VAULT_PROTECTION, [
                ("empire_vault_deposit_all", "Deposit All",
                 "arena_empire_safe", ("deposit", "all")),
                ("empire_vault_deposit_half", "Deposit Half",
                 "arena_empire_safe", ("deposit", "half")),
                ("empire_vault_withdraw_all", "Withdraw All",
                 "arena_empire_safe", ("withdraw", "all")),
                ("empire_vault_withdraw_half", "Withdraw Half",
                 "arena_empire_safe", ("withdraw", "half")),
                ("empire_vault_statement", "Statement",
                 "arena_empire_safe", ("statement",))])

    def _safe_menu(self) -> dict[str, Any]:
        """Legacy name; mints the Personal Vault menu."""
        return self._vault_menu()

    def _result(self, t: dict, op_id: str, ok: bool, reply: str,
                menu: dict | None = None,
                **extra: Any) -> dict[str, Any]:
        out = {"ok": ok, "reply": redact_phones(reply), **extra}
        if menu is not None:
            out.update(menu)
        return self._record(t, op_id, out)

    def _hub_menu(self, hub: str) -> dict[str, Any]:
        hubs = {
            "work": ("💼 Work & Tax", [
                ("empire_work", "Work all shifts",
                 "arena_empire_work", ("all",)),
                ("empire_paytax", "Pay tax", "arena_empire_paytax"),
                ("empire_promotion", "Promotion", "arena_empire_promotion")]),
            "transport": ("🚌 Transport & Garage", [
                ("empire_transport", "Ride / routes", "arena_empire_transport"),
                ("empire_garage", "Garage", "arena_empire_garage"),
                ("empire_garage_upgrade", "⬆ Upgrade garage",
                 "arena_empire_garage", ("upgrade",)),
                ("empire_licence_renew", "🪪 Renew licence",
                 "arena_empire_garage", ("renew",)),
                ("empire_collect", "Collect fares", "arena_empire_collect")]),
            "quest": ("🗺 Quests", [
                ("empire_quest", "My quest", "arena_empire_quest"),
                ("empire_quest_claim", "Claim quest", "arena_empire_quest_claim"),
                ("empire_home", "Home", "arena_empire")]),
            "land": ("🏞 Global Land", [
                ("empire_land", "Districts", "arena_empire_land"),
                ("empire_auction", "Auctions", "arena_empire_auction"),
                ("empire_rentinfo", "Rent info", "arena_empire_rentinfo")]),
            "vault": (f"🔐 {VAULT_LABEL} & {STRONGROOM_LABEL}", [
                ("empire_vault", VAULT_LABEL, "arena_empire_safe",
                 ("statement",)),
                ("empire_bunker", STRONGROOM_LABEL,
                 "arena_empire_bunker"),
                ("empire_deposit", "Deposit amount|all",
                 "arena_empire_deposit")]),
            "gov": ("🏛 Council & Justice", [
                ("empire_council", "Council", "arena_empire_council"),
                ("empire_decree", "Decrees", "arena_empire_decree"),
                ("empire_bail", "Bail / pardon", "arena_empire_bail")]),
            "hub": ("🛡 Contracts, Mine & Arms", [
                ("empire_mercenary", "Hire mercenary",
                 "arena_empire_mercenary", ("1", "1")),
                ("empire_vest", "Buy vest",
                 "arena_empire_vest", ("1",)),
                ("empire_mine", "Mine ore + diamonds",
                 "arena_empire_mine"),
                ("empire_sell_ore", "Sell all ore",
                 "arena_empire_mine", ("sell", "all", "all")),
                ("empire_ammo", "Buy ammo pack",
                 "arena_empire_hub", ("ammo", "1")),
                ("empire_gun", "Buy pistol",
                 "arena_empire_hub", ("gun", "pistol")),
                ("empire_defence", "Defence stance",
                 "arena_empire_hub", ("defence",)),
                ("empire_index", "Devon Index (paper)",
                 "arena_empire_index")]),
            "pass": ("🎟 Pass", [
                ("empire_pass", "Pass tiers", "arena_empire_pass"),
                ("empire_checkout", "Checkout (fake)", "arena_empire_checkout"),
                ("empire_home", "Home", "arena_empire")]),
        }
        title, actions = hubs.get(hub, ("🌍 Empire", [
            ("empire_work", "Work", "arena_empire_work"),
            ("empire_land", "Land", "arena_empire_land"),
            ("empire_pass", "Pass", "arena_empire_pass")]))
        return self._menu(f"empire_{hub}", title, "", actions)

    def _bump(self, t: dict, m: dict, counter: str,
              now: float, tenant: str = "") -> dict | None:
        m["counters"][counter] = m["counters"].get(counter, 0) + 1
        return self._check_hidden(t, m, now, tenant)

    def _hidden(self, t: dict, tenant: str) -> dict:
        if not t["hidden"]:
            seed = _seeded(tenant, t["season"], "hidden")
            t["hidden"] = {
                "counter": _HIDDEN[seed % len(_HIDDEN)],
                "target": 3 + seed % 5, "revealed": False}
        return t["hidden"]

    def _check_hidden(self, t: dict, m: dict,
                      now: float, tenant: str = "") -> dict | None:
        h = self._hidden(t, tenant)
        if t["world_first"] or h["revealed"]:
            return None
        if m["counters"].get(h["counter"], 0) >= h["target"]:
            h["revealed"] = True
            t["world_first"] = {"name": m["name"], "at": now,
                                "counter": h["counter"],
                                "target": h["target"]}
            prize = 25_000
            m["wallet"] += prize
            self._mint(prize)
            return {"world_first": True, "prize": prize,
                    "objective": f"{h['counter']} x{h['target']}"}
        return None

    def _jailed(self, t: dict, member: str, now: float) -> bool:
        rec = t["jail"].get(canonical_member_key(member))
        return bool(rec and rec["until"] > now
                    and not rec.get("released"))

    # -- genesis / audit ------------------------------------------
    def grant(self, tenant: str, member: str, amount: int, *,
              name: str = "", op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        """Genesis/onboarding grant — the tracked money source."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if int(amount) <= 0:
            raise EmpireError("grant amount must be positive")
        m = self._member(t, member, name)
        m["wallet"] += int(amount)
        self._mint(int(amount))
        return self._result(t, op_id, True,
                            f"Granted {format_big(amount)} sparks.",
                            self._hub_menu("home"),
                            wallet=m["wallet"])

    def audit_conservation(self) -> dict[str, Any]:
        if self.bound:
            # Bound proof from the canonical ledger itself:
            # every tenant mirror resyncs to the ledger, local
            # claims (pending/escrow/vault_held) are named,
            # and there is no empire money supply beside it.
            tenants = {}
            for tenant in list(self.state["tenants"]):
                t = self._sync_in(tenant)
                balances = self._ledger_map(tenant)
                tenants[tenant] = {
                    "treasury": balances.get("", 0),
                    "members": {
                        k: {"wallet": balances.get(k, 0),
                            "bank": balances.get(
                                f"bank:{k}", 0),
                            "pending": int(
                                m.get("pending") or 0),
                            "vault_held": int(
                                m.get("vault_held") or 0)}
                        for k, m in t["members"].items()},
                    "escrow": int(t.get("escrow") or 0),
                    "canonical_migrated": bool(
                        t.get("canonical_migrated")),
                    "shortfall": dict(
                        t.get("canonical_shortfall") or {})}
            return {"ok": True, "canonical": True,
                    "tenants": tenants,
                    "minted": self.state["minted"],
                    "burned": self.state["burned"]}
        held = 0
        for t in self.state["tenants"].values():
            held += t["treasury"] + t["escrow"]
            for m in t["members"].values():
                # Fold first, then count the vault once: the
                # legacy safe is drained into bank, never a
                # second holding beside it.
                self._fold_safe(m)
                held += (m["wallet"] + m["bank"]
                         + m["pending"])
        expected = self.state["minted"] - self.state["burned"]
        return {"ok": held == expected, "held": held,
                "expected": expected, "minted": self.state["minted"],
                "burned": self.state["burned"],
                "tenants": len(self.state["tenants"])}

    def balance(self, tenant: str, member: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        m = self._member(t, member)
        return {"name": m["name"], "wallet": m["wallet"],
                "pocket": m["wallet"], "purse": m["wallet"],
                "bank": m["bank"], "vault": m["bank"],
                "personal_vault": m["bank"],
                "vault_fmt": format_big(m["bank"]),
                # One balance snapshot, every door: safe/locked
                # are alias reads of the one bank vault (the
                # vaults-department law), counted ONCE in
                # total — never bank + safe as two holdings.
                "safe": m["bank"], "locked": m["bank"],
                "canonical": self.bound,
                "vault_held": int(m.get("vault_held") or 0),
                "total": m["wallet"] + m["bank"],
                "total_with_pending": (
                    m["wallet"] + m["bank"] + m["pending"]),
                "safe_fmt": format_big(m["bank"]),
                "safe_folded": True,
                "safe_folded_amount": int(
                    m.get("safe_folded_amount") or 0),
                "pending": m["pending"], "diamonds": m["diamonds"],
                "bunker_diamonds": m["bunker_diamonds"],
                "strongroom_diamonds": m["bunker_diamonds"],
                "ore": {k: int(m["ore"].get(k) or 0)
                        for k in ORES},
                "ammo": {k: int(m["ammo"].get(k) or 0)
                         for k in AMMO_TYPES},
                "gun": m.get("gun") or "",
                "defence_stance": m["defence_stance"],
                "tax_due": m["tax_due"], "pass": m["pass"],
                "rank": m["rank"], "xp": m["xp"],
                "vehicle": str(m.get("vehicle") or ""),
                "vehicle_level": int(
                    m.get("vehicle_level") or 0),
                "licence_until": float(
                    m.get("licence_until") or 0)}

    @staticmethod
    def _licence_valid(m: dict, now: float) -> bool:
        until = float(m.get("licence_until") or 0)
        # No stamp = pre-licence legacy vehicle: grandfathered
        # until a renewal sets a real expiry.
        return until == 0 or until > now

    @staticmethod
    def _licence_line(m: dict, now: float) -> str:
        until = float(m.get("licence_until") or 0)
        if not m.get("vehicle"):
            return "no vehicle yet — say empire garage"
        if until == 0:
            return ("licence grandfathered (legacy) — renew "
                    "any time: empire garage renew")
        when = datetime.fromtimestamp(
            until, timezone.utc).strftime("%Y-%m-%d")
        if until > now:
            days = max(0, int((until - now) // 86400))
            return f"licence live to {when} ({days}d left)"
        return (f"licence EXPIRED {when} — fare share paused; "
                "renew: empire garage renew")

    def _charge(self, t: dict, m: dict, amount: int) -> None:
        """Wallet-then-vault charge into treasury (conserved).
        Caller checked funds first."""
        from_wallet = min(int(amount), m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= int(amount) - from_wallet
        t["treasury"] += int(amount)

    def treasury_read(self, tenant: str, member: str
                      ) -> dict[str, Any]:
        """Wave-282 Treasury Card read: pending till, vault,
        tax due, diamonds and luxury-garage value/upkeep
        estimate (disclosed estimate, never a hidden charge).
        Read-only; unknown vehicle = named corrupt error."""
        out = dict(self.balance(tenant, member))
        t = self._tenant(tenant)
        m = self._member(t, member)
        vehicle = str(m.get("vehicle") or "")
        if vehicle and vehicle not in VEHICLES:
            raise EmpireError(
                f"empire garage corrupt: unknown vehicle "
                f"{vehicle!r}; kept, read refused")
        spec = VEHICLES.get(vehicle) or {}
        level = int(m.get("vehicle_level") or 0)
        value = int(spec.get("price") or 0) * (1 + level)
        out.update({
            "garage_value": value,
            "garage_upkeep_per_day": int(value * 0.001),
            "garage_detail": (
                f"{spec.get('label')} lvl {level} · fare share "
                f"{vehicle_fare_bps(vehicle, level) / 100:.0f}% · "
                f"upkeep est {int(value * 0.001):,}/day · "
                + self._licence_line(m, time.time())
                if vehicle
                else "no vehicle yet — say empire garage"),
            "vehicle": vehicle, "vehicle_level": level,
            "fare_bps": vehicle_fare_bps(vehicle, level),
            "licence_until": float(
                m.get("licence_until") or 0),
            "licence_valid": bool(vehicle) and
            self._licence_valid(m, time.time())})
        return out

    # -- work / tax / transport / garage / promotion / quest ------
    def _work_day(self, t: dict, m: dict, now: float) -> int:
        """Tenant-local day window for the shift cap; a new
        local day resets today's count (legacy members without
        the fields start at zero, never at a guessed count)."""
        day = int((now + float(t.get("tz_offset") or 0) * 3600)
                  // 86400)
        if int(m.get("work_day", -1)) != day:
            m["work_day"] = day
            m["shifts_today"] = 0
        return day

    def _apply_shift(self, t: dict, m: dict, tenant: str,
                     member: str, now: float) -> dict[str, Any]:
        """One generated shift: wage, tax withheld, XP, quest
        and hidden-objective progress.  Caller owns the cap,
        jail and daytime gates."""
        day = int(now // 86400)
        seed = _seeded(tenant, canonical_member_key(member), day,
                       m["counters"].get("work_shifts", 0))
        job = _JOBS[seed % len(_JOBS)]
        wage = 800 + seed % 2400 + m["rank"] * 500
        tax = wage * t["tax_rate_bps"] // 10_000
        xp_gain = 10 + seed % 15
        m["wallet"] += wage - tax
        m["tax_due"] += tax
        m["xp"] += xp_gain
        m["shifts_today"] = int(m.get("shifts_today") or 0) + 1
        self._mint(wage - tax)  # net wage is the tracked source;
        # tax portion is owed to treasury, minted on payment
        m["_tax_minted"] = m.get("_tax_minted", 0)
        wf = self._bump(t, m, "work_shifts", now, tenant)
        self._quest_progress(m, "work_shifts")
        return {"job": job, "wage": wage, "tax": tax,
                "net": wage - tax, "xp_gain": xp_gain,
                "world_first": wf}

    @staticmethod
    def _shift_cap(m: dict) -> int:
        """Daily empire shift cap for this member's pass tier."""
        tier = PASS_TIERS.get(str(m.get("pass") or "free")) or {}
        return int(tier.get("shift_limit") or WORK_DAILY_CAP)

    def _tax_gate(self, t: dict, m: dict, menu: str,
                  what: str) -> dict[str, Any] | None:
        """Tax-clearance refusal, or None when clear.  Op is
        never consumed; work/paytax stay open to clear it."""
        due = int(m.get("tax_due") or 0)
        if due <= 0:
            return None
        return self._result(
            t, "", False,
            f"Tax clearance required before {what} — "
            f"{format_big(due)} tax due. Pay it with "
            f"empire_paytax (work stays open to earn it).",
            self._hub_menu(menu),
            reason="tax_clearance_required", tax_due=due)

    def _work_refusal(self, t: dict, op_id: str, m: dict,
                      reason: str, reply: str,
                      **extra: Any) -> dict[str, Any]:
        return self._result(
            t, op_id, False, reply, self._hub_menu("work"),
            reason=reason, worked=0,
            shifts_today=int(m.get("shifts_today") or 0),
            daily_shift_limit=self._shift_cap(m),
            shifts_remaining=max(
                0, self._shift_cap(m)
                - int(m.get("shifts_today") or 0)),
            **extra)

    def work(self, tenant: str, member: str, *, name: str = "",
             op_id: str = "", now: float | None = None,
             ) -> dict[str, Any]:
        """Work one shift under the daily cap (parity with
        careers): tap-by-tap farming past the cap is refused
        by name, exactly like a batch."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member, name)
        self._work_day(t, m, now)
        if self._jailed(t, member, now):
            return self._work_refusal(
                t, op_id, m, "jailed",
                "You are in jail — no shifts.")
        if day_phase(now, t["tz_offset"]) != "day":
            return self._work_refusal(
                t, op_id, m, "closed",
                "Work is daytime only. Rest, then return at dawn.",
                phase="night")
        cap = self._shift_cap(m)
        if int(m["shifts_today"]) >= cap:
            return self._work_refusal(
                t, op_id, m, "daily_shift_limit",
                f"Daily shift limit reached "
                f"({cap}/{cap} today, {m['pass']} pass) — "
                f"return tomorrow, or tap Promotion.")
        row = self._apply_shift(t, m, tenant, member, now)
        return self._result(
            t, op_id, True,
            f"Shift done as {row['job']}: "
            f"+{format_big(row['net'])} sparks "
            f"(tax due {format_big(m['tax_due'])}; "
            f"{m['shifts_today']}/{cap} shifts today).",
            self._hub_menu("work"), job=row["job"],
            wage=row["wage"], tax=row["tax"], net=row["net"],
            xp_gain=row["xp_gain"], worked=1, requested=1,
            shifts_today=int(m["shifts_today"]),
            daily_shift_limit=cap,
            shifts_remaining=cap - int(m["shifts_today"]),
            wallet=m["wallet"], xp=m["xp"],
            world_first=row["world_first"])

    def work_batch(self, tenant: str, member: str,
                   count: Any = "all", *, name: str = "",
                   op_id: str = "",
                   now: float | None = None,
                   ) -> dict[str, Any]:
        """Work many shifts as ONE receipt: ``count="all"``
        works every shift left today under the daily cap, an
        int works up to that many.  Partial batches are named
        (worked k of n, cap hit), never silent; garbage counts
        refuse by name; replaying ``op_id`` returns the stored
        receipt — exactly once.  One payslip line per shift."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member, name)
        self._work_day(t, m, now)
        if isinstance(count, str) \
                and count.strip().lower() == "all":
            requested: Any = "all"
        elif isinstance(count, bool):
            return self._work_refusal(
                t, op_id, m, "bad_count",
                "Work how many? Say work all or work <n> "
                "with n >= 1.")
        else:
            try:
                requested = int(str(count).strip())
            except (TypeError, ValueError):
                return self._work_refusal(
                    t, op_id, m, "bad_count",
                    "Work how many? Say work all or work <n> "
                    "with n >= 1.")
            if requested < 1:
                return self._work_refusal(
                    t, op_id, m, "bad_count",
                    "Work how many? Say work all or work <n> "
                    "with n >= 1.")
        if self._jailed(t, member, now):
            return self._work_refusal(
                t, op_id, m, "jailed",
                "You are in jail — no shifts.",
                requested=requested)
        if day_phase(now, t["tz_offset"]) != "day":
            return self._work_refusal(
                t, op_id, m, "closed",
                "Work is daytime only. Rest, then return at dawn.",
                phase="night", requested=requested)
        cap = self._shift_cap(m)
        remaining = max(0, cap - int(m["shifts_today"]))
        if remaining == 0:
            return self._work_refusal(
                t, op_id, m, "daily_shift_limit",
                f"Daily shift limit reached "
                f"({cap}/{cap} today, {m['pass']} pass) — "
                f"return tomorrow, or tap Promotion.",
                requested=requested)
        target = remaining if requested == "all" else min(
            requested, remaining)
        lines: list[dict[str, Any]] = []
        world_first = None
        for _ in range(target):
            row = self._apply_shift(t, m, tenant, member, now)
            world_first = world_first or row["world_first"]
            lines.append({k: row[k] for k in
                          ("job", "wage", "tax", "net",
                           "xp_gain")})
        worked = len(lines)
        wage = sum(r["wage"] for r in lines)
        tax = sum(r["tax"] for r in lines)
        net = wage - tax
        xp_gain = sum(r["xp_gain"] for r in lines)
        stopped = ""
        if requested != "all" and worked < requested:
            stopped = "daily_shift_limit"
        payslip = "; ".join(
            f"{r['job']} +{format_big(r['net'])}"
            for r in lines)
        asked = worked if requested == "all" else requested
        cap_note = (f" — daily cap {cap} reached"
                    if stopped else "")
        return self._result(
            t, op_id, True,
            f"Worked {worked} of {asked} shifts{cap_note}: "
            f"+{format_big(net)} sparks "
            f"(tax due {format_big(m['tax_due'])}; "
            f"{m['shifts_today']}/{cap} today). "
            f"Payslip: {payslip}.",
            self._hub_menu("work"), worked=worked,
            requested=requested, stopped_reason=stopped,
            wage=wage, tax=tax, net=net, xp_gain=xp_gain,
            lines=lines,
            shifts_today=int(m["shifts_today"]),
            daily_shift_limit=cap,
            shifts_remaining=cap - int(m["shifts_today"]),
            wallet=m["wallet"], xp=m["xp"],
            world_first=world_first)

    def paytax(self, tenant: str, member: str, amount: Any = 0, *,
               op_id: str = "", now: float | None = None,
               ) -> dict[str, Any]:
        """Pay accrued tax: ``amount=0`` pays all due, a
        positive int pays that much (capped at due, remainder
        named).  Garbage, bool, float and negative amounts
        refuse ``bad_amount`` and move nothing — a negative
        amount used to silently pay everything, a string
        crashed the door."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        if isinstance(amount, bool) or not isinstance(
                amount, (int, str)):
            return self._result(
                t, "", False,
                "Tax amount must be a whole number of sparks "
                "(0 pays all due).",
                self._hub_menu("work"), reason="bad_amount",
                tax_due=m["tax_due"])
        try:
            amount = int(str(amount).strip())
        except ValueError:
            return self._result(
                t, "", False,
                "Tax amount must be a whole number of sparks "
                "(0 pays all due).",
                self._hub_menu("work"), reason="bad_amount",
                tax_due=m["tax_due"])
        if amount < 0:
            return self._result(
                t, "", False,
                "Tax amount cannot be negative — say 0 to pay "
                "all due, or a positive amount for part.",
                self._hub_menu("work"), reason="bad_amount",
                tax_due=m["tax_due"])
        due = m["tax_due"]
        if due <= 0:
            return self._result(t, op_id, True, "No tax due. 🎉",
                                self._hub_menu("work"), tax_due=0)
        pay = due if amount <= 0 else min(int(amount), due)
        pay = min(pay, m["wallet"] + m["bank"])
        if pay <= 0:
            return self._result(t, op_id, False,
                                f"Tax due {format_big(due)} but no "
                                "funds to pay with.",
                                self._hub_menu("work"), tax_due=due,
                                shortfall=due)
        from_wallet = min(pay, m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= pay - from_wallet
        m["tax_due"] -= pay
        t["treasury"] += pay  # withheld pre-mint; held->treasury
        return self._result(t, op_id, True,
                            f"Paid {format_big(pay)} tax. "
                            f"Remaining {format_big(m['tax_due'])}.",
                            self._hub_menu("work"), paid=pay,
                            tax_due=m["tax_due"])

    def transport_ride(self, tenant: str, member: str, *,
                       op_id: str = "", now: float | None = None,
                       ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        if (gate := self._tax_gate(t, m, "transport",
                                   "riding transport")) is not None:
            return gate
        if day_phase(now, t["tz_offset"]) != "day":
            return self._result(t, op_id, False,
                                "Transport runs by day.",
                                self._hub_menu("transport"),
                                phase="night",
                                reason="closed")
        last_ride = float(m.get("last_ride_at") or 0)
        if last_ride and now - last_ride < RIDE_COOLDOWN_S:
            retry = int(RIDE_COOLDOWN_S - (now - last_ride))
            return self._result(
                t, "", False,
                f"Transport cooldown — next ride in "
                f"{retry}s. One ride per "
                f"{int(RIDE_COOLDOWN_S // 60)} minutes.",
                self._hub_menu("transport"),
                reason="ride_cooldown", retry_in_s=retry)
        fare = 120 + _seeded(tenant, now // 3600) % 380
        if m["wallet"] < fare:
            return self._result(t, op_id, False,
                                f"Fare is {fare}; shortfall "
                                f"{fare - m['wallet']}.",
                                self._hub_menu("transport"),
                                fare=fare,
                                shortfall=fare - m["wallet"])
        m["wallet"] -= fare
        t["treasury"] += fare
        # Vehicle owners earn a share of the route into
        # pending — level raises the share, an expired
        # licence pauses it (named in the reply, never a
        # silent zero for the rider who owns the vehicle).
        remaining = fare
        paid_owners = 0
        licence_paused = False
        for other in t["members"].values():
            if other is m:
                continue  # a rider never earns own fare share
            if other.get("vehicle") in VEHICLES \
                    and remaining > 0:
                if not self._licence_valid(other, now):
                    continue
                bps = vehicle_fare_bps(
                    other["vehicle"],
                    int(other.get("vehicle_level") or 0))
                share = min(remaining, fare * bps // 10_000)
                if share:
                    other["pending"] += share
                    t["treasury"] -= share
                    remaining -= share
                    paid_owners += 1
        m["last_ride_at"] = now
        self._bump(t, m, "rides", now, tenant)
        self._quest_progress(m, "rides")
        note = (" Your licence is expired — fare share from "
                "other riders is paused until you renew "
                "(empire garage renew)."
                if m.get("vehicle") in VEHICLES
                and not self._licence_valid(m, now) else "")
        return self._result(t, op_id, True,
                            f"Ride done, fare {fare} sparks."
                            + note,
                            self._hub_menu("transport"), fare=fare,
                            wallet=m["wallet"],
                            fare_owners_paid=paid_owners,
                            licence_paused=licence_paused)

    def garage_buy(self, tenant: str, member: str, vehicle: str, *,
                   op_id: str = "", now: float | None = None,
                   ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if vehicle not in VEHICLES:
            raise EmpireError(f"unknown vehicle {vehicle!r}")
        m = self._member(t, member)
        if day_phase(now, t["tz_offset"]) != "day":
            return self._result(t, op_id, False,
                                "Garage is daytime only.",
                                self._hub_menu("transport"))
        cur_v = m.get("vehicle") or ""
        if cur_v in VEHICLES and VEHICLES[vehicle]["price"] \
                <= VEHICLES[cur_v]["price"]:
            return self._result(t, op_id, False,
                f"Downgrade refused: {VEHICLES[cur_v]['label']} "
                f"already owned; {VEHICLES[vehicle]['label']} "
                f"would replace it and reset its level.",
                self._hub_menu("transport"),
                reason="downgrade_refused")
        price = VEHICLES[vehicle]["price"]
        if m["wallet"] + m["bank"] < price:
            return self._result(t, op_id, False,
                                f"{VEHICLES[vehicle]['label']} costs "
                                f"{format_big(price)}; shortfall "
                                f"{format_big(price - m['wallet'] - m['bank'])}.",
                                self._hub_menu("transport"),
                                shortfall=price - m["wallet"] - m["bank"])
        self._charge(t, m, price)
        m["vehicle"] = vehicle
        m["vehicle_level"] = 0
        m["licence_until"] = now + LICENCE_TERM_DAYS * 86400
        bps = vehicle_fare_bps(vehicle, 0)
        return self._result(
            t, op_id, True,
            f"Garage: {VEHICLES[vehicle]['label']} is yours — "
            f"{bps / 100:.0f}% of every fare accrues to your "
            f"pending till. {LICENCE_TERM_DAYS}-day licence "
            "included; upgrade (empire garage upgrade) raises "
            "the share, renew (empire garage renew) keeps it "
            "flowing. Collect fares any time!",
            self._hub_menu("transport"), vehicle=vehicle,
            vehicle_level=0, fare_bps=bps,
            licence_until=m["licence_until"])

    def garage_status(self, tenant: str, member: str, *,
                      now: float | None = None) -> dict[str, Any]:
        """Read-only garage card: vehicle, level, fare share,
        next upgrade cost, licence state and renewal fee."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        m = self._member(t, member)
        vehicle = str(m.get("vehicle") or "")
        level = int(m.get("vehicle_level") or 0)
        return {
            "vehicle": vehicle, "vehicle_level": level,
            "fare_bps": vehicle_fare_bps(vehicle, level),
            "max_level": GARAGE_MAX_LEVEL,
            "upgrade_cost": (garage_upgrade_cost(vehicle, level)
                             if vehicle
                             and level < GARAGE_MAX_LEVEL
                             else None),
            "licence_until": float(m.get("licence_until") or 0),
            "licence_valid": bool(vehicle)
            and self._licence_valid(m, now),
            "licence_line": self._licence_line(m, now),
            "renewal_fee": (licence_renewal_fee(vehicle)
                            if vehicle else None),
            "wallet": m["wallet"], "bank": m["bank"]}

    def garage_upgrade(self, tenant: str, member: str, *,
                       op_id: str = "",
                       now: float | None = None,
                       ) -> dict[str, Any]:
        """Fit the next garage level: +100bps transport fare
        share per level, to level 5.  Daytime like the garage;
        no vehicle / max level / shortfall refuse by name and
        move nothing; replaying ``op_id`` returns the stored
        receipt — charged exactly once."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        vehicle = str(m.get("vehicle") or "")
        level = int(m.get("vehicle_level") or 0)
        if day_phase(now, t["tz_offset"]) != "day":
            return self._result(
                t, op_id, False, "Garage is daytime only.",
                self._hub_menu("transport"), reason="closed",
                phase="night")
        if vehicle not in VEHICLES:
            return self._result(
                t, op_id, False,
                "No vehicle to upgrade yet — buy one first: "
                "empire garage <okada|keke|bus|truck>.",
                self._hub_menu("transport"),
                reason="no_vehicle")
        if level >= GARAGE_MAX_LEVEL:
            return self._result(
                t, op_id, False,
                f"{VEHICLES[vehicle]['label']} is already "
                f"level {level} (max) — fare share "
                f"{vehicle_fare_bps(vehicle, level) / 100:.0f}%.",
                self._hub_menu("transport"),
                reason="max_level", vehicle=vehicle,
                vehicle_level=level)
        cost = garage_upgrade_cost(vehicle, level)
        funds = m["wallet"] + m["bank"]
        if funds < cost:
            return self._result(
                t, op_id, False,
                f"Level {level + 1} costs {format_big(cost)}; "
                f"shortfall {format_big(cost - funds)}.",
                self._hub_menu("transport"),
                reason="shortfall", cost=cost,
                shortfall=cost - funds, vehicle=vehicle,
                vehicle_level=level)
        before = vehicle_fare_bps(vehicle, level)
        self._charge(t, m, cost)
        m["vehicle_level"] = level + 1
        after = vehicle_fare_bps(vehicle, level + 1)
        warn = ("" if self._licence_valid(m, now) else
                " Licence expired though — renew (empire "
                "garage renew) or the share stays paused.")
        return self._result(
            t, op_id, True,
            f"⬆ {VEHICLES[vehicle]['label']} upgraded to "
            f"level {level + 1} for {format_big(cost)} — "
            f"transport fare share {before / 100:.0f}% → "
            f"{after / 100:.0f}%.{warn}",
            self._hub_menu("transport"), vehicle=vehicle,
            vehicle_level=level + 1, cost=cost,
            fare_bps=after, fare_bps_before=before,
            licence_valid=self._licence_valid(m, now),
            licence_until=float(m.get("licence_until") or 0),
            wallet=m["wallet"])

    def licence_renew(self, tenant: str, member: str, *,
                      op_id: str = "",
                      now: float | None = None,
                      ) -> dict[str, Any]:
        """Renew the vehicle licence for another 30 days,
        stacked from the later of now/expiry so early renewal
        loses nothing.  An expired licence resumes fare share
        at once.  Exactly-once by ``op_id``; shortfall and
        no-vehicle refuse by name, moving nothing."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        vehicle = str(m.get("vehicle") or "")
        if day_phase(now, t["tz_offset"]) != "day":
            return self._result(
                t, op_id, False,
                "Licence office is daytime only.",
                self._hub_menu("transport"), reason="closed",
                phase="night")
        if vehicle not in VEHICLES:
            return self._result(
                t, op_id, False,
                "No vehicle, no licence to renew — buy one "
                "first: empire garage <okada|keke|bus|truck> "
                f"(a {LICENCE_TERM_DAYS}-day licence is "
                "included).",
                self._hub_menu("transport"),
                reason="no_vehicle")
        fee = licence_renewal_fee(vehicle)
        funds = m["wallet"] + m["bank"]
        if funds < fee:
            return self._result(
                t, op_id, False,
                f"Licence renewal costs {format_big(fee)}; "
                f"shortfall {format_big(fee - funds)}.",
                self._hub_menu("transport"),
                reason="shortfall", fee=fee,
                shortfall=fee - funds, vehicle=vehicle)
        until = float(m.get("licence_until") or 0)
        was_expired = bool(until) and until <= now
        self._charge(t, m, fee)
        m["licence_until"] = max(now, until) \
            + LICENCE_TERM_DAYS * 86400
        when = datetime.fromtimestamp(
            m["licence_until"], timezone.utc).strftime(
                "%Y-%m-%d")
        level = int(m.get("vehicle_level") or 0)
        return self._result(
            t, op_id, True,
            f"🪪 Licence renewed for {format_big(fee)} — "
            f"{VEHICLES[vehicle]['label']} (level {level}) is "
            f"licensed to {when}; "
            f"{vehicle_fare_bps(vehicle, level) / 100:.0f}% "
            "fare share "
            + ("resumes now." if was_expired else "keeps "
               "flowing."),
            self._hub_menu("transport"), vehicle=vehicle,
            vehicle_level=level, fee=fee,
            licence_until=m["licence_until"],
            licence_valid=True, was_expired=was_expired,
            term_days=LICENCE_TERM_DAYS, wallet=m["wallet"])

    def _exam(self, tenant, member, rank):
        seed = _seeded(tenant, canonical_member_key(member), rank,
                       "promotion-exam")
        a, b = seed % 40 + 11, (seed // 40) % 30 + 7
        return a, b, a + b

    def promotion(self, tenant: str, member: str, *,
                  answer: Any = None,
                  op_id: str = "", now: float | None = None,
                  ) -> dict[str, Any]:
        """XP gate + real exam: no answer presents the question
        (op_id not consumed); wrong answer refuses by name;
        only a correct answer ranks up and pays the bonus."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        if (gate := self._tax_gate(t, m, "work",
                                   "promotion")) is not None:
            return gate
        if int(m.get("exam_rank", -1)) != m["rank"]:
            m["exam_rank"] = m["rank"]
            m["exam_wrong"] = 0
            m["exam_locked_until"] = 0.0
        locked_until = float(m.get("exam_locked_until") or 0)
        if locked_until > now:
            retry = int(locked_until - now)
            return self._result(
                t, "", False,
                f"Promotion exam locked after "
                f"{EXAM_MAX_WRONG} wrong answers — retry in "
                f"{retry}s. Rank held at {m['rank']}.",
                self._hub_menu("work"), reason="exam_locked",
                retry_in_s=retry, rank=m["rank"])
        if locked_until:
            m["exam_locked_until"] = 0.0
            m["exam_wrong"] = 0
        need = (m["rank"] + 1) * 100
        if m["xp"] < need:
            return self._result(t, op_id, False,
                                f"Promotion needs {need} XP; you "
                                f"have {m['xp']} (short {need - m['xp']}).",
                                self._hub_menu("work"),
                                xp=m["xp"], need=need,
                                shortfall=need - m["xp"])
        a, b, expected = self._exam(tenant, member, m["rank"])
        if answer is None or str(answer).strip() == "":
            return self._result(t, "", False,
                f"Promotion exam: what is {a} + {b}? Answer with "
                f"/arena empire_promotion <answer>. XP gate met "
                f"({m['xp']}/{need}); no rank yet.",
                self._hub_menu("work"), reason="exam_required",
                question=f"{a} + {b}", xp=m["xp"], need=need)
        try:
            given = int(str(answer).strip())
        except ValueError:
            given = None
        if given != expected:
            m["exam_wrong"] = int(m.get("exam_wrong") or 0) + 1
            left = EXAM_MAX_WRONG - m["exam_wrong"]
            if left <= 0:
                m["exam_locked_until"] = now + EXAM_LOCK_S
                return self._result(
                    t, "", False,
                    f"Exam answer wrong — {EXAM_MAX_WRONG} "
                    f"wrong answers, exam locked for a day. "
                    f"Promotion held at rank {m['rank']}.",
                    self._hub_menu("work"),
                    reason="exam_locked",
                    retry_in_s=int(EXAM_LOCK_S),
                    rank=m["rank"])
            return self._result(t, "", False,
                f"Exam answer wrong — promotion held at rank "
                f"{m['rank']} ({left} tries left before a "
                f"day lock). Question: what is {a} + {b}?",
                self._hub_menu("work"), reason="exam_wrong",
                question=f"{a} + {b}", tries_left=left)
        m["rank"] += 1
        m["exam_wrong"] = 0
        m["exam_locked_until"] = 0.0
        m["exam_rank"] = m["rank"]
        bonus = 2_000 * m["rank"]
        m["wallet"] += bonus
        self._mint(bonus)
        return self._result(t, op_id, True,
                            f"Exam passed — rank {m['rank']}! "
                            f"Bonus {format_big(bonus)}.",
                            self._hub_menu("work"), rank=m["rank"],
                            bonus=bonus)

    def _quest_progress(self, m: dict, counter: str) -> None:
        q = m.get("quest")
        if q and not q["done"] and q["counter"] == counter:
            q["progress"] += 1
            q["done"] = q["progress"] >= q["target"]

    def quest(self, tenant: str, member: str, *,
              op_id: str = "", now: float | None = None,
              ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        if not m["quest"] or m["quest"].get("claimed"):
            seed = _seeded(tenant, canonical_member_key(member),
                           int(now // 86400), "quest")
            pool = [c for c in _HIDDEN if c != "quests_done"]
            counter = pool[seed % len(pool)]
            target = 2 + seed % 4
            m["quest"] = {"counter": counter, "target": target,
                          "progress": 0, "done": False,
                          "claimed": False,
                          "reward": 1_500 + seed % 4_000,
                          "text": _QUESTS[seed % len(_QUESTS)]
                          .format(n=target)}
        q = m["quest"]
        return self._result(t, op_id, True,
                            f"Quest: {q['text']} "
                            f"({q['progress']}/{q['target']}) "
                            f"reward {format_big(q['reward'])}.",
                            self._hub_menu("quest"), quest=dict(q))

    def quest_claim(self, tenant: str, member: str, *,
                    op_id: str = "", now: float | None = None,
                    ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        q = m.get("quest")
        if not q or not q["done"] or q["claimed"]:
            return self._result(t, op_id, False,
                                "No completed quest to claim.",
                                self._hub_menu("quest"))
        q["claimed"] = True
        m["wallet"] += q["reward"]
        self._mint(q["reward"])
        wf = self._bump(t, m, "quests_done", now, tenant)
        return self._result(t, op_id, True,
                            f"Quest reward {format_big(q['reward'])} "
                            "paid.", self._hub_menu("quest"),
                            reward=q["reward"], world_first=wf)

    # -- collect / deposit / vault / bunker -----------------------
    def collect(self, tenant: str, member: str, *,
                op_id: str = "", now: float | None = None,
                ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        rent = self._accrue_rent(t, m, now)
        amount = m["pending"]
        m["pending"] = 0
        m["wallet"] += amount
        wf = self._bump(t, m, "collects", now, tenant) if amount else None
        if rent:
            self._bump(t, m, "rent_collects", now, tenant)
            self._quest_progress(m, "rent_collects")
        self._quest_progress(m, "collects")
        return self._result(t, op_id, True,
                            f"Collected {format_big(amount)} sparks"
                            + (f" (rent {format_big(rent)})." if rent
                               else "."),
                            self._hub_menu("transport"),
                            collected=amount, rent=rent,
                            wallet=m["wallet"], world_first=wf)

    def _bank_refusal(self, tenant: str, member: str,
                      verb: str, amount: int,
                      now: float) -> dict | None:
        """THE one bank rule, every door: deposit blacklist
        (ledger law) + hub-wired clean-money / frozen-vault
        gate.  A refusal moves nothing and names itself."""
        key = canonical_member_key(member)
        if verb == "deposit" and self.bound:
            active = self.economy.bank_blacklist(
                tenant, key, now=now)
            if active is not None:
                return {
                    "reason": "bank_blacklisted",
                    "case_id": active["case_id"],
                    "until": active["until"],
                    "reply": (
                        "🚫 Personal Vault deposit blacklist "
                        f"under case {active['case_id']} until "
                        f"{active['until']}; nothing moved. "
                        "Withdrawals and pocket money are "
                        "untouched.")}
        if self.bank_gate is not None:
            refusal = self.bank_gate(tenant, key, verb, amount)
            if refusal:
                return dict(refusal)
        return None

    def deposit(self, tenant: str, member: str,
                amount: int | str, *,
                to: str = "bank", op_id: str = "",
                now: float | None = None) -> dict[str, Any]:
        """Pocket -> Personal Vault (bank),
        ``amount|all|half|percent`` of the Àpò Purse pocket.
        ``to`` bank|vault|safe|locked|ipamo all land in the
        one vault — safe is a plain alias, never a second
        balance, and there is no tier cap.  Exactly-once by
        ``op_id``; zero/unparseable amounts refuse loudly and
        shortfall refusals move nothing."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        dest = str(to).strip().lower()
        if dest not in ("bank", "vault", "safe", "locked",
                        "ipamo", "ìpamọ"):
            raise EmpireError(
                "deposit <amount|all|half|percent> to "
                "bank|vault (safe is a plain alias for the "
                "Personal Vault)")
        m = self._member(t, member)  # folds legacy safe in
        resolved = resolve_safe_amount(amount, m["wallet"])
        if resolved is None or resolved <= 0:
            raise EmpireError(
                "deposit <amount|all|half|percent> to "
                "bank|vault (safe is a plain alias; "
                f"pocket {format_big(m['wallet'])}; zero or "
                "unknown amounts move nothing)")
        amount = resolved
        menu = self._vault_menu()
        if m["wallet"] < amount:
            return self._result(
                t, op_id, False,
                f"Shortfall {format_big(amount - m['wallet'])} "
                f"— {PURSE_LABEL} pocket holds "
                f"{format_big(m['wallet'])}. Nothing moved.",
                menu, shortfall=amount - m["wallet"],
                pocket=m["wallet"], wallet=m["wallet"],
                bank=m["bank"], vault=m["bank"],
                locked=m["bank"], safe=m["bank"])
        refusal = self._bank_refusal(
            tenant, member, "deposit", amount, now)
        if refusal is not None:
            return self._result(
                t, op_id, False, refusal["reply"], menu,
                reason=refusal["reason"],
                pocket=m["wallet"], wallet=m["wallet"],
                bank=m["bank"], vault=m["bank"],
                locked=m["bank"], safe=m["bank"],
                **{k: v for k, v in refusal.items()
                   if k not in ("reply", "reason")})
        m["wallet"] -= amount
        m["bank"] += amount
        wf = self._bump(t, m, "deposits", now, tenant)
        self._quest_progress(m, "deposits")
        reply = "\n".join([f"🔐 Deposited {format_big(amount)} to your "
                 f"{VAULT_LABEL} (bank). {PURSE_LABEL} pocket: "
                 f"{format_big(m['wallet'])} · {VAULT_LABEL}: "
                 f"{format_big(m['bank'])}.", VAULT_PROTECTION])
        return self._result(t, op_id, True, reply, menu,
                            to="bank", dest="bank",
                            amount=amount,
                            balance=m["bank"],
                            pocket=m["wallet"],
                            wallet=m["wallet"], bank=m["bank"],
                            vault=m["bank"],
                            locked=m["bank"], safe=m["bank"],
                            world_first=wf)

    def vault_withdraw(self, tenant: str, member: str,
                       amount: int | str, *,
                       op_id: str = "",
                       now: float | None = None,
                       ) -> dict[str, Any]:
        """Personal Vault (bank) -> Àpò Purse pocket,
        ``amount|all|half|percent`` of the vault balance
        (legacy safe money already folded in).  Exactly-once
        by ``op_id`` (a replayed tap returns the recorded
        receipt, money moves once); conservation is
        structural — sparks only change pocket.  Zero/unknown
        amounts raise, overdraw refuses and moves nothing."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)  # folds legacy safe in
        resolved = resolve_safe_amount(amount, m["bank"])
        if resolved is None or resolved <= 0:
            raise EmpireError(
                "vault withdraw <amount|all|half|percent> "
                "(safe withdraw is a plain alias; "
                f"{VAULT_LABEL} {format_big(m['bank'])}; zero "
                "or unknown amounts move nothing)")
        if resolved > m["bank"]:
            return self._result(
                t, op_id, False,
                f"Shortfall {format_big(resolved - m['bank'])} "
                f"— {VAULT_LABEL} (bank) holds "
                f"{format_big(m['bank'])}; {PURSE_LABEL} "
                f"pocket {format_big(m['wallet'])}. "
                "Nothing moved.",
                self._vault_menu(),
                shortfall=resolved - m["bank"],
                pocket=m["wallet"], wallet=m["wallet"],
                bank=m["bank"], vault=m["bank"],
                locked=m["bank"], safe=m["bank"])
        refusal = self._bank_refusal(
            tenant, member, "withdraw", resolved, now)
        if refusal is not None:
            return self._result(
                t, op_id, False, refusal["reply"],
                self._vault_menu(), reason=refusal["reason"],
                pocket=m["wallet"], wallet=m["wallet"],
                bank=m["bank"], vault=m["bank"],
                locked=m["bank"], safe=m["bank"],
                **{k: v for k, v in refusal.items()
                   if k not in ("reply", "reason")})
        m["bank"] -= resolved
        m["wallet"] += resolved
        wf = self._bump(t, m, "vault_withdraws", now, tenant)
        return self._result(
            t, op_id, True,
            f"🔓 Withdrew {format_big(resolved)} from your "
            f"{VAULT_LABEL} (bank) to your {PURSE_LABEL} "
            f"pocket. Pocket: {format_big(m['wallet'])} · "
            f"{VAULT_LABEL}: {format_big(m['bank'])}.",
            self._vault_menu(), amount=resolved,
            withdrawn=resolved, balance=m["wallet"],
            pocket=m["wallet"], wallet=m["wallet"],
            bank=m["bank"], vault=m["bank"],
            locked=m["bank"], safe=m["bank"],
            world_first=wf)

    def safe_withdraw(self, tenant: str, member: str,
                      amount: int | str, *,
                      op_id: str = "",
                      now: float | None = None,
                      ) -> dict[str, Any]:
        """Plain alias: safe withdraw = Personal Vault bank
        withdraw (the safe folded into the vault)."""
        return self.vault_withdraw(tenant, member, amount,
                                   op_id=op_id, now=now)

    def bank_withdraw(self, tenant: str, member: str,
                      amount: int | str, *,
                      op_id: str = "",
                      now: float | None = None,
                      ) -> dict[str, Any]:
        """Bank spelling of the same Personal Vault withdraw."""
        return self.vault_withdraw(tenant, member, amount,
                                   op_id=op_id, now=now)

    def vault_statement(self, tenant: str, member: str,
                        ) -> dict[str, Any]:
        """Read-only Personal Vault statement: pocket vs
        vault (bank), honest protection line, tappable
        deposit/withdraw menu (Deposit All/Half, Withdraw
        All/Half, Statement).  No tier, no cap."""
        t = self._tenant(tenant)
        m = self._member(t, member)  # folds legacy safe in
        reply = "\n".join([
            f"🔐 {VAULT_LABEL} statement",
            f"👛 {PURSE_LABEL} pocket: "
            f"{format_big(m['wallet'])}",
            f"🔐 {VAULT_LABEL} (bank): "
            f"{format_big(m['bank'])}",
            f"🛡️ {VAULT_PROTECTION}",
            "Move money: vault deposit "
            "<amount|all|half|percent> · vault withdraw "
            "<amount|all|half|percent> "
            "(safe deposit/withdraw are plain aliases)"])
        return self._result(
            t, "", True, reply, self._vault_menu(),
            pocket=m["wallet"], wallet=m["wallet"],
            purse=m["wallet"], bank=m["bank"],
            vault=m["bank"], locked=m["bank"], safe=m["bank"],
            safe_folded=True,
            safe_folded_amount=int(
                m.get("safe_folded_amount") or 0),
            protection=VAULT_PROTECTION)

    def safe_statement(self, tenant: str, member: str,
                       ) -> dict[str, Any]:
        """Plain alias: safe statement = Personal Vault
        bank statement."""
        return self.vault_statement(tenant, member)

    def bank_statement(self, tenant: str, member: str,
                       ) -> dict[str, Any]:
        """Bank spelling of the Personal Vault statement."""
        return self.vault_statement(tenant, member)

    def vault_upgrade(self, tenant: str, member: str, *,
                      op_id: str = "") -> dict[str, Any]:
        """Retired: tier/cap/upgrade charge are gone.  The
        alias explains, charges nothing, moves nothing —
        the Personal Vault (bank) is uncapped."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)  # folds legacy safe in
        return self._result(
            t, op_id, True,
            f"No upgrade needed — the old {LEGACY_SAFE_LABEL} "
            f"folded into your {VAULT_LABEL} (bank), which "
            "has no tier and no cap. Nothing was charged. "
            f"{VAULT_LABEL}: {format_big(m['bank'])} · "
            f"{PURSE_LABEL} pocket: "
            f"{format_big(m['wallet'])}.",
            self._vault_menu(), retired=True, charged=0,
            cost=0, pocket=m["wallet"], wallet=m["wallet"],
            bank=m["bank"], vault=m["bank"],
            locked=m["bank"], safe=m["bank"])

    def safe_upgrade(self, tenant: str, member: str, *,
                     op_id: str = "") -> dict[str, Any]:
        """Plain alias for the retired upgrade: explains the
        fold, charges nothing (see :meth:`vault_upgrade`)."""
        return self.vault_upgrade(tenant, member,
                                  op_id=op_id)

    def bunker_stash(self, tenant: str, member: str, diamonds: int,
                     *, op_id: str = "") -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        diamonds = int(diamonds)
        if diamonds > 0:  # stash
            if m["diamonds"] < diamonds:
                return self._result(t, op_id, False,
                                    "Not enough diamonds on hand.",
                                    self._hub_menu("vault"),
                                    shortfall=diamonds - m["diamonds"])
            m["diamonds"] -= diamonds
            m["bunker_diamonds"] += diamonds
        elif diamonds < 0:  # retrieve
            take = min(-diamonds, m["bunker_diamonds"])
            m["bunker_diamonds"] -= take
            m["diamonds"] += take
            diamonds = -take
        return self._result(
            t, op_id, True,
            f"💎 {STRONGROOM_LABEL} holds "
            f"{m['bunker_diamonds']} diamonds; on hand "
            f"{m['diamonds']}. (The Shelter Bunker is the "
            "airlock shelter — say bunker for that.)",
            self._hub_menu("vault"),
            bunker_diamonds=m["bunker_diamonds"],
            strongroom_diamonds=m["bunker_diamonds"],
            diamonds=m["diamonds"])

    def strongroom_stash(self, tenant: str, member: str,
                         diamonds: int, *,
                         op_id: str = "") -> dict[str, Any]:
        """Diamond Strongroom door (``bunker_stash`` is the
        delivered alias id; same stash, one balance)."""
        return self.bunker_stash(tenant, member, diamonds,
                                 op_id=op_id)

    def grant_diamonds(self, tenant: str, member: str, amount: int,
                       *, op_id: str = "") -> dict[str, Any]:
        """Mining/event source for diamonds (tracked separately
        from sparks; diamonds move, they are never rob-minted)."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        try:
            amount_i = int(amount)
        except (TypeError, ValueError):
            amount_i = 0
        if amount_i <= 0:
            return self._result(t, op_id, False,
                "Diamond grant must be positive.",
                self._hub_menu("vault"), reason="bad_amount")
        m = self._member(t, member)
        m["diamonds"] += amount_i
        return self._result(t, op_id, True,
                            f"+{amount_i} diamonds.",
                            self._hub_menu("vault"),
                            diamonds=m["diamonds"])

    def buy_gun(self, tenant: str, member: str, gun: str, *,
                op_id: str = "") -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if gun not in GUNS:
            raise EmpireError(f"unknown gun {gun!r}")
        m = self._member(t, member)
        cur_g = m.get("gun") or ""
        if cur_g in GUNS and GUNS[gun]["power"] \
                <= GUNS[cur_g]["power"]:
            return self._result(t, op_id, False,
                f"Downgrade refused: {GUNS[cur_g]['label']} "
                f"already owned.",
                self._hub_menu("vault"),
                reason="downgrade_refused")
        price = GUNS[gun]["price"]
        if m["wallet"] < price:
            return self._result(t, op_id, False,
                                f"{GUNS[gun]['label']} costs "
                                f"{format_big(price)}; shortfall "
                                f"{format_big(price - m['wallet'])}.",
                                self._hub_menu("vault"),
                                shortfall=price - m["wallet"])
        m["wallet"] -= price
        t["treasury"] += price
        m["gun"] = gun
        # Starter rounds ride every gun purchase (floor law),
        # so a fresh gun can rob/shoot on the first tap.
        m["ammo"]["standard"] = min(
            AMMO_CAP_PER_TYPE,
            int(m["ammo"].get("standard") or 0)
            + GUN_STARTER_ROUNDS)
        return self._result(t, op_id, True,
                            f"{GUNS[gun]['label']} acquired "
                            f"(power {GUNS[gun]['power']}, "
                            f"+{GUN_STARTER_ROUNDS} standard "
                            f"rounds; ammo "
                            f"{self._ammo_total(m)}).",
                            self._hub_menu("hub"), gun=gun,
                            ammo=dict(m["ammo"]),
                            starter_rounds=GUN_STARTER_ROUNDS)

    def _hub_status(self, m: dict, now: float) -> dict[str, Any]:
        live = [x for x in m["mercenaries"]
                if float(x.get("expires_at") or 0) > now]
        m["mercenaries"] = live
        vest = m.get("vest") or {}
        return {"mercenaries": len(live),
                "merc_skill": sum(int(x["skill"]) for x in live),
                "vest_charges": int(vest.get("charges") or 0),
                "vest_absorb_pct": int(vest.get("absorb_pct") or 0),
                "gun": m.get("gun") or "",
                "ammo": {k: int(m["ammo"].get(k) or 0)
                         for k in AMMO_TYPES},
                "ammo_total": self._ammo_total(m),
                "ore": {k: int(m["ore"].get(k) or 0)
                        for k in ORES},
                "defence_stance": m["defence_stance"],
                "defence_power": self._defence_power(m, now),
                "downed_until": float(m.get("downed_until") or 0),
                "mine_ready_in_s": max(0.0, MINE_COOLDOWN_S
                                       - (now - float(m["mine_at"] or 0)))
                if m["mine_at"] else 0.0}

    @staticmethod
    def _ammo_total(m: dict) -> int:
        return sum(int(m["ammo"].get(k) or 0)
                   for k in AMMO_TYPES)

    def _defence_power(self, m: dict, now: float) -> float:
        """One defence law for rob + shoot: gun + mercenary
        skill + vest presence, scaled by stance (combat law).
        Vest absorb/charge spend is applied at settlement."""
        live = [x for x in m["mercenaries"]
                if float(x.get("expires_at") or 0) > now]
        vest = m.get("vest") or {}
        base = (GUNS.get(m.get("gun") or "", {}).get("power", 0)
                + sum(int(x["skill"]) for x in live) // 10
                + (2 if int(vest.get("charges") or 0) else 0))
        stance = DEFENCE_STANCES[m["defence_stance"]]
        return round(base * stance["def_mult"], 2)

    def _spend_round(self, m: dict) -> tuple[str, int] | None:
        """Spend the weakest loaded round first (standard ->
        ap -> incendiary); (ammo_type, dmg) or None unloaded."""
        for pack in AMMO_PACKS.values():
            kind = pack["ammo_type"]
            if int(m["ammo"].get(kind) or 0) > 0:
                m["ammo"][kind] = int(m["ammo"][kind]) - 1
                return kind, int(pack["dmg"])
        return None

    def hub_board(self, tenant: str, member: str, *,
                  now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant); m = self._member(t, member)
        st = self._hub_status(m, now)
        ore_line = " · ".join(
            f"{ORES[k]['label']} {v}"
            for k, v in st["ore"].items() if v) or "no ore yet"
        return self._result(t, "", True,
            "🛡 Contracts, Mine & Arms — one Empire wallet.\n"
            f"Mercenaries {st['mercenaries']} (skill "
            f"{st['merc_skill']}) · vest {st['vest_charges']} "
            f"charges ({st['vest_absorb_pct']}% absorb) · "
            f"diamonds {m['diamonds']} · mine "
            + ("ready" if not st["mine_ready_in_s"] else
               f"ready in {int(st['mine_ready_in_s'])}s")
            + f"\n⛏ {ore_line} — sell: empire_mine sell "
              f"<ore|all> <qty|all>"
            + f"\n🔫 {st['gun'] or 'no gun'} · ammo "
              f"{st['ammo_total']} {st['ammo']} · defence "
              f"{st['defence_power']} ({st['defence_stance']})"
              f" — empire_hub gun|ammo|rob|shoot|defence"
            + f"\n👛 {format_big(m['wallet'])} sparks",
            self._hub_menu("hub"), **st)

    def hire_mercenary(self, tenant: str, member: str,
                       tier: Any = 1, days: Any = 1, *,
                       op_id: str = "",
                       now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        try:
            tier_i, days_i = int(tier), int(days)
        except (TypeError, ValueError):
            tier_i = days_i = 0
        spec = HUB_CONTRACTS["mercenary"].get(tier_i)
        if spec is None or not 1 <= days_i <= 30:
            return self._result(t, op_id, False,
                "Mercenary tier 1-3, days 1-30.",
                self._hub_menu("hub"), reason="bad_contract")
        m = self._member(t, member)
        price = spec["price"] * days_i
        if m["wallet"] < price:
            return self._result(t, op_id, False,
                f"Mercenary tier {tier_i} x{days_i}d costs "
                f"{price}; shortfall {price - m['wallet']}.",
                self._hub_menu("hub"),
                shortfall=price - m["wallet"])
        m["wallet"] -= price; t["treasury"] += price
        m["mercenaries"].append({"tier": tier_i,
            "skill": spec["skill"],
            "expires_at": now + days_i * 86400.0})
        st = self._hub_status(m, now)
        return self._result(t, op_id, True,
            f"Mercenary tier {tier_i} hired {days_i}d "
            f"(skill {spec['skill']}, expires named in "
            f"status). Active {st['mercenaries']}.",
            self._hub_menu("hub"), price=price, **st)

    def buy_vest(self, tenant: str, member: str, tier: Any = 1,
                 *, op_id: str = "",
                 now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        try:
            tier_i = int(tier)
        except (TypeError, ValueError):
            tier_i = 0
        spec = HUB_CONTRACTS["vest"].get(tier_i)
        if spec is None:
            return self._result(t, op_id, False,
                "Vest tier 1-3.", self._hub_menu("hub"),
                reason="bad_contract")
        m = self._member(t, member)
        cur = int((m.get("vest") or {}).get("charges") or 0)
        if cur + spec["charges"] > VEST_CHARGE_CAP:
            return self._result(t, op_id, False,
                f"Vest charge cap {VEST_CHARGE_CAP}; "
                f"have {cur}.", self._hub_menu("hub"),
                reason="vest_cap")
        if m["wallet"] < spec["price"]:
            return self._result(t, op_id, False,
                f"Vest tier {tier_i} costs {spec['price']}; "
                f"shortfall {spec['price'] - m['wallet']}.",
                self._hub_menu("hub"),
                shortfall=spec["price"] - m["wallet"])
        m["wallet"] -= spec["price"]; t["treasury"] += spec["price"]
        # Top absorb tier wins while its charges last (combat law
        # simplified to one pool, named): keep max absorb.
        absorb = max(spec["absorb_pct"],
                     int((m.get("vest") or {}).get("absorb_pct") or 0))
        m["vest"] = {"tier": tier_i, "charges": cur + spec["charges"],
                     "absorb_pct": absorb}
        st = self._hub_status(m, now)
        return self._result(t, op_id, True,
            f"Vest tier {tier_i}: {st['vest_charges']} charges, "
            f"{absorb}% absorb.", self._hub_menu("hub"),
            price=spec["price"], **st)

    def mine(self, tenant: str, member: str, *,
             op_id: str = "",
             now: float | None = None) -> dict[str, Any]:
        """Empire mine door: diamonds + Devon Deep Ore, cooldown,
        exactly-once. Yield is seeded from the tenant's server
        salt + sequence (never op_id, so grinding ids cannot
        precompute a seam). Group-economy mining points stay
        separate and are never converted silently."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        if float(m.get("downed_until") or 0) > now:
            return self._result(t, op_id, False,
                "Downed — no mining until you are back up.",
                self._hub_menu("hub"), reason="downed",
                downed_until=float(m["downed_until"]))
        left = MINE_COOLDOWN_S - (now - float(m["mine_at"] or 0)) \
            if m["mine_at"] else 0.0
        if left > 0:
            return self._result(t, op_id, False,
                f"Mine cooling down: {int(left)}s left.",
                self._hub_menu("hub"), reason="mine_cooldown",
                cooldown_left_s=left)
        salt = t.setdefault("rob_salt", secrets.token_hex(16))
        t["seq"] = int(t.get("seq") or 0) + 1
        seed = _seeded(tenant, salt, t["seq"], "mine",
                       canonical_member_key(member))
        gained: dict[str, int] = {}
        for i, (kind, spec) in enumerate(ORES.items()):
            roll = (seed >> (i * 8)) % 100
            if roll < spec["seam_pct"]:
                lo, hi = spec["yield"]
                qty = lo + (seed >> (i * 8 + 3)) % (hi - lo + 1)
                gained[kind] = qty
                m["ore"][kind] = int(m["ore"].get(kind) or 0) + qty
        m["mine_at"] = now
        m["diamonds"] += MINE_DIAMONDS
        self._bump(t, m, "ore_mined", now, tenant)
        ore_line = ", ".join(
            f"{qty} {ORES[k]['label']}"
            for k, qty in gained.items()) or "no ore seam"
        return self._result(t, op_id, True,
            f"Mined {MINE_DIAMONDS} diamond(s) + {ore_line}; "
            f"diamonds on hand {m['diamonds']}. Sell ore at "
            f"the Devon Ore Exchange (empire_mine sell all "
            f"all) or risk the night — loose ore/diamonds are "
            f"rob-exposed, strongroom/vault are not.",
            self._hub_menu("hub"), diamonds=m["diamonds"],
            mined=MINE_DIAMONDS, ore_gained=gained,
            ore={k: int(m["ore"].get(k) or 0) for k in ORES})

    # -- Devon Ore Exchange: mine -> sell loop -------------------
    @staticmethod
    def ore_price(tenant: str, kind: str, now: float) -> int:
        """Seeded daily exchange price: base +-20% drift by
        (tenant, day, ore) — same price every surface today."""
        day = int(now // 86400)
        drift = _seeded(tenant, day, "ore_price", kind) % 41 - 20
        base = int(ORES[kind]["base_price"])
        return max(1, base * (100 + drift) // 100)

    def ore_board(self, tenant: str, member: str, *,
                  now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant); m = self._member(t, member)
        prices = {k: self.ore_price(tenant, k, now) for k in ORES}
        held = {k: int(m["ore"].get(k) or 0) for k in ORES}
        value = sum(prices[k] * held[k] for k in ORES)
        lines = ["⛏ Devon Ore Exchange — today's prices:"]
        lines += [f"• {ORES[k]['label']}: {prices[k]:,} sparks "
                  f"(held {held[k]})" for k in ORES]
        lines.append(f"Held value {format_big(value)} sparks — "
                     f"sell: empire_mine sell <ore|all> "
                     f"<qty|all>")
        return self._result(t, "", True, "\n".join(lines),
                            self._hub_menu("hub"), prices=prices,
                            ore=held, ore_value=value)

    def sell_ore(self, tenant: str, member: str,
                 ore: Any = "all", qty: Any = "all", *,
                 op_id: str = "",
                 now: float | None = None) -> dict[str, Any]:
        """Sell held ore to the exchange, exactly-once. The
        tenant treasury pays first; any remainder is a tracked
        mint (exchange money entering the tenant, like a wage),
        named in the receipt — conservation always audits."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        raw = str(ore or "all").strip().lower().replace("-", "_")
        kind = ORE_ALIASES.get(raw, raw)
        kinds = list(ORES) if kind == "all" else [kind]
        if any(k not in ORES for k in kinds):
            return self._result(t, op_id, False,
                f"Unknown ore {ore!r}. Ores: "
                + ", ".join(ORES) + ", all.",
                self._hub_menu("hub"), reason="unknown_ore")
        want_all = str(qty).strip().lower() in ("all", "")
        try:
            want = None if want_all else int(qty)
        except (TypeError, ValueError):
            want = 0
        if want is not None and want <= 0:
            return self._result(t, op_id, False,
                "Sell qty must be positive or all.",
                self._hub_menu("hub"), reason="bad_qty")
        sold: dict[str, int] = {}
        prices: dict[str, int] = {}
        total = 0
        for k in kinds:
            held = int(m["ore"].get(k) or 0)
            take = held if want is None else min(want, held)
            if take:
                sold[k] = take
                prices[k] = self.ore_price(tenant, k, now)
                total += take * prices[k]
        if not sold:
            return self._result(t, op_id, False,
                "No ore to sell — mine first (empire_mine).",
                self._hub_menu("hub"), reason="no_ore",
                ore={k: int(m["ore"].get(k) or 0) for k in ORES})
        if want is not None and kind != "all" \
                and sold.get(kind, 0) < want:
            return self._result(t, op_id, False,
                f"Only {sold.get(kind, 0)} {ORES[kind]['label']} "
                f"held; shortfall {want - sold.get(kind, 0)}.",
                self._hub_menu("hub"), reason="ore_shortfall",
                shortfall=want - sold.get(kind, 0))
        for k, take in sold.items():
            m["ore"][k] = int(m["ore"].get(k) or 0) - take
        from_treasury = min(int(t["treasury"]), total)
        t["treasury"] -= from_treasury
        minted = total - from_treasury
        if minted:
            self._mint(minted)
        m["wallet"] += total
        self._bump(t, m, "ore_sold", now, tenant)
        sold_line = ", ".join(
            f"{n} {ORES[k]['label']} @ {prices[k]:,}"
            for k, n in sold.items())
        return self._result(t, op_id, True,
            f"Sold {sold_line} = {format_big(total)} sparks "
            f"to your Àpò Purse (treasury {from_treasury:,}, "
            f"exchange mint {minted:,}).",
            self._hub_menu("hub"), sold=sold, prices=prices,
            total=total, wallet=m["wallet"],
            from_treasury=from_treasury, minted=minted,
            ore={k: int(m["ore"].get(k) or 0) for k in ORES})

    # -- unified arms: ammo / defence / shoot --------------------
    def buy_ammo(self, tenant: str, member: str,
                 tier: Any = 1, packs: Any = 1, *,
                 op_id: str = "",
                 now: float | None = None) -> dict[str, Any]:
        """Ammo pack by tier (1 standard/2 ap/3 incendiary) or
        type name; combat-catalogue base prices, carried cap."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        tier_i = next((i for i, p in AMMO_PACKS.items()
                       if p["ammo_type"] == str(tier).lower()),
                      None)
        if tier_i is None:
            try:
                tier_i = int(tier)
            except (TypeError, ValueError):
                tier_i = 0
        try:
            packs_i = int(packs)
        except (TypeError, ValueError):
            packs_i = 0
        spec = AMMO_PACKS.get(tier_i)
        if spec is None or not 1 <= packs_i <= 50:
            return self._result(t, op_id, False,
                "Ammo tier 1-3 (standard|ap|incendiary), "
                "packs 1-50.", self._hub_menu("hub"),
                reason="bad_ammo")
        rounds = spec["rounds"] * packs_i
        held = int(m["ammo"].get(spec["ammo_type"]) or 0)
        if held + rounds > AMMO_CAP_PER_TYPE:
            return self._result(t, op_id, False,
                f"Ammo cap {AMMO_CAP_PER_TYPE} per type; "
                f"have {held} {spec['ammo_type']}.",
                self._hub_menu("hub"), reason="ammo_cap")
        price = spec["price"] * packs_i
        if m["wallet"] < price:
            return self._result(t, op_id, False,
                f"Ammo x{packs_i} costs {price}; shortfall "
                f"{price - m['wallet']}.",
                self._hub_menu("hub"),
                shortfall=price - m["wallet"])
        m["wallet"] -= price; t["treasury"] += price
        m["ammo"][spec["ammo_type"]] = held + rounds
        return self._result(t, op_id, True,
            f"+{rounds} {spec['ammo_type']} rounds "
            f"({price} sparks); ammo {self._ammo_total(m)}.",
            self._hub_menu("hub"), price=price, rounds=rounds,
            ammo_type=spec["ammo_type"], ammo=dict(m["ammo"]))

    def set_defence(self, tenant: str, member: str,
                    stance: Any = "", *,
                    op_id: str = "",
                    now: float | None = None) -> dict[str, Any]:
        """Read or set the defence stance answering rob+shoot."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        want = str(stance or "").strip().lower()
        if want and want not in DEFENCE_STANCES:
            return self._result(t, op_id, False,
                "Stance: " + "|".join(DEFENCE_STANCES) + ".",
                self._hub_menu("hub"), reason="bad_stance")
        if want:
            m["defence_stance"] = want
        st = self._hub_status(m, now)
        return self._result(t, op_id, True,
            f"Defence {st['defence_power']} "
            f"({m['defence_stance']} stance) — gun "
            f"{st['gun'] or 'none'}, mercenaries "
            f"{st['mercenaries']}, vest {st['vest_charges']} "
            f"charges. Stances: "
            + ", ".join(DEFENCE_STANCES) + ".",
            self._hub_menu("hub"), **st)

    def shoot(self, tenant: str, member: str, target: str, *,
              op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        """Shoot a member: needs gun + a round (spent either
        way), shared heat/jail law with rob, one defence law
        answers. A hit moves sparks victim -> shooter/treasury
        (conserved; nothing vanishes) and downs the victim."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        atk = self._member(t, member)
        vic = self._member(t, target)
        if canonical_member_key(member) == canonical_member_key(target):
            return self._result(t, op_id, False,
                                "You cannot shoot yourself.",
                                self._hub_menu("hub"),
                                reason="self_target")
        if not atk.get("gun"):
            return self._result(t, op_id, False,
                "No gun — empire_hub gun pistol first.",
                self._hub_menu("hub"), reason="no_gun")
        if self._ammo_total(atk) <= 0:
            return self._result(t, op_id, False,
                "No ammo — empire_hub ammo 1 first.",
                self._hub_menu("hub"), reason="no_ammo")
        left = SHOOT_COOLDOWN_S - (now - float(atk["shoot_at"] or 0)) \
            if atk["shoot_at"] else 0.0
        if left > 0:
            return self._result(t, op_id, False,
                f"Shoot cooling down: {int(left)}s left "
                f"(heat {atk['rob_heat']}).",
                self._hub_menu("hub"), reason="shoot_cooldown",
                cooldown_left_s=left, heat=atk["rob_heat"])
        spent = self._spend_round(atk)
        ammo_type, dmg = spent or ("standard", 1)
        atk["shoot_at"] = now
        atk["rob_heat"] = int(atk["rob_heat"]) + 1
        jailed = atk["rob_heat"] >= ROB_HEAT_JAIL
        if jailed:
            t["jail"][canonical_member_key(member)] = {
                "until": now + 3600.0, "released": False,
                "reason": "shoot_heat"}
            atk["rob_heat"] = 0
        salt = t.setdefault("rob_salt", secrets.token_hex(16))
        t["seq"] = int(t.get("seq") or 0) + 1
        seed = _seeded(tenant, salt, t["seq"], "shoot",
                       canonical_member_key(member),
                       canonical_member_key(target))
        atk_power = GUNS[atk["gun"]]["power"] + dmg
        def_power = self._defence_power(vic, now)
        vest = vic.get("vest") or {}
        blocked = ""
        if int(vest.get("charges") or 0) > 0 \
                and (seed % 10) + atk_power <= 6 + def_power:
            vic["vest"]["charges"] -= 1
            if vic["vest"]["charges"] <= 0:
                vic["vest"] = None
            blocked = "vest"
        elif (seed % 10) + atk_power <= 4 + def_power:
            blocked = "defence"
        if blocked:
            return self._result(t, op_id, False,
                f"🛡 {vic['name']}'s {blocked} stopped the "
                f"shot ({ammo_type} round spent).",
                self._hub_menu("hub"), blocked_by=blocked,
                ammo_type=ammo_type, heat=atk["rob_heat"],
                jailed=jailed)
        fine = min(int(vic["wallet"]), 5_000 * atk_power)
        share = fine // 2
        vic["wallet"] -= fine
        atk["wallet"] += share
        t["treasury"] += fine - share
        vic["downed_until"] = now + 1800.0
        return self._result(t, op_id, True,
            f"🔫 Hit {vic['name']} ({ammo_type}): lost "
            f"{format_big(fine)} sparks, downed 30m. "
            f"(Personal Vault/strongroom untouched.)",
            self._hub_menu("hub"), fine=fine, share=share,
            ammo_type=ammo_type, heat=atk["rob_heat"],
            jailed=jailed, downed_until=vic["downed_until"],
            vault_untouched=True)


    # -- Devon Index: leveraged paper on a live oracle ----------
    def _index_quote(self, now):
        """(price, age_s) or (None, reason): fresh oracle quote
        only; stale/unverified/bare quotes refuse by name and
        no seeded price is ever labelled live."""
        try:
            if self.price_fn is not None:
                raw = self.price_fn("BTC")
            else:
                from ..integrations import market_data
                raw = market_data.quote("BTC/USDT")
        except Exception:
            return None, "oracle_unavailable"
        if not isinstance(raw, dict):
            return None, "oracle_unverified"
        try:
            price = float(raw.get("price"))
            ts = float(raw.get("quote_ts"))
        except (TypeError, ValueError):
            return None, "oracle_unverified"
        if price <= 0:
            return None, "oracle_unverified"
        age = now - ts
        if age > INDEX_STALE_S or age < -30:
            return None, "oracle_stale"
        return (price, age), None

    def _index_settle(self, t, m, pos, price):
        direction = 1 if pos["side"] == "long" else -1
        pnl = int(pos["margin"] * pos["leverage"]
                  * (price / pos["entry_price"] - 1) * direction)
        payout = max(0, pos["margin"] + pnl)
        t["escrow"] -= pos["margin"]
        if payout <= pos["margin"]:
            t["treasury"] += pos["margin"] - payout
        else:
            profit = payout - pos["margin"]
            from_t = min(t["treasury"], profit)
            t["treasury"] -= from_t
            if profit > from_t:
                self._mint(profit - from_t)
        m["wallet"] += payout
        return pnl, payout

    def index_board(self, tenant, member, *, now=None):
        now = time.time() if now is None else now
        t = self._tenant(tenant); m = self._member(t, member)
        quote, reason = self._index_quote(now)
        positions = [dict(x) for x in m["index_positions"]]
        if quote is None:
            body = (f"📈 Devon Index (paper sparks): oracle "
                    f"{reason} — no trade on an unverified "
                    f"price. Open positions {len(positions)}.")
            return self._result(t, "", False, body,
                self._hub_menu("hub"), reason=reason,
                positions=positions, paper=True)
        price, age = quote
        lines = [f"📈 Devon Index (paper): BTC {price:,.2f} "
                 f"(feed age {int(age)}s, live oracle)"]
        for x in positions:
            lines.append(
                f"#{x['id']} {x['side']} margin {x['margin']} "
                f"x{x['leverage']} @ {x['entry_price']:,.2f} "
                f"liq {x['liquidation_price']:,.2f}")
        lines.append("Open: /arena empire_index "
                     "long|short <margin> <leverage> · close <id>")
        return self._result(t, "", True, "\n".join(lines),
            self._hub_menu("hub"), price=price, feed_age_s=age,
            positions=positions, paper=True)

    def index_open(self, tenant, member, side, margin, leverage,
                   *, op_id="", now=None):
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        side = str(side or "").strip().lower()
        try:
            margin_i, lev_i = int(margin), int(leverage)
        except (TypeError, ValueError):
            margin_i = lev_i = 0
        if side not in ("long", "short") or margin_i <= 0 \
                or not 1 <= lev_i <= INDEX_MAX_LEVERAGE:
            return self._result(t, op_id, False,
                f"Index: long|short, margin > 0, leverage "
                f"1-{INDEX_MAX_LEVERAGE}.",
                self._hub_menu("hub"), reason="bad_index_order")
        quote, reason = self._index_quote(now)
        if quote is None:
            return self._result(t, op_id, False,
                f"Devon Index refused: oracle {reason}; "
                f"nothing moved.", self._hub_menu("hub"),
                reason=reason, paper=True)
        price, age = quote
        m = self._member(t, member)
        if m["wallet"] < margin_i:
            return self._result(t, op_id, False,
                f"Margin {margin_i}; shortfall "
                f"{margin_i - m['wallet']}.",
                self._hub_menu("hub"),
                shortfall=margin_i - m["wallet"])
        m["wallet"] -= margin_i
        t["escrow"] += margin_i
        t["seq"] = int(t.get("seq") or 0) + 1
        move = (1 - INDEX_MAINTENANCE_BPS / 10000) / lev_i
        liq = price * (1 - move) if side == "long" \
            else price * (1 + move)
        pos = {"id": t["seq"], "side": side, "margin": margin_i,
               "leverage": lev_i, "entry_price": price,
               "liquidation_price": liq, "opened_at": now}
        m["index_positions"].append(pos)
        return self._result(t, op_id, True,
            f"📈 Paper {side} #{pos['id']}: margin {margin_i} "
            f"x{lev_i} @ {price:,.2f} (feed age {int(age)}s), "
            f"liquidation {liq:,.2f}. Sparks only, no real money.",
            self._hub_menu("hub"), position=dict(pos),
            price=price, feed_age_s=age, paper=True)

    def index_close(self, tenant, member, position_id=None, *,
                    op_id="", now=None):
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        pos = None
        for x in m["index_positions"]:
            if position_id is None or str(x["id"]) == str(position_id):
                pos = x; break
        if pos is None:
            return self._result(t, op_id, False,
                "No such open index position.",
                self._hub_menu("hub"), reason="no_position")
        quote, reason = self._index_quote(now)
        if quote is None:
            return self._result(t, op_id, False,
                f"Close refused: oracle {reason}; position "
                f"#{pos['id']} stays open.",
                self._hub_menu("hub"), reason=reason, paper=True)
        price, age = quote
        m["index_positions"].remove(pos)
        pnl, payout = self._index_settle(t, m, pos, price)
        return self._result(t, op_id, True,
            f"📈 Closed #{pos['id']} {pos['side']} @ "
            f"{price:,.2f}: PnL {pnl:+}, payout {payout} sparks.",
            self._hub_menu("hub"), pnl=pnl, payout=payout,
            price=price, paper=True)

    def index_check(self, tenant, member, *, op_id="", now=None):
        """Liquidation sweep: equity <=10% margin settles
        exactly once (position removed before settle)."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        quote, reason = self._index_quote(now)
        if quote is None:
            return self._result(t, op_id, False,
                f"Liquidation check refused: oracle {reason}.",
                self._hub_menu("hub"), reason=reason, paper=True)
        price, age = quote
        liquidated = []
        for pos in list(m["index_positions"]):
            direction = 1 if pos["side"] == "long" else -1
            equity = pos["margin"] + pos["margin"] \
                * pos["leverage"] \
                * (price / pos["entry_price"] - 1) * direction
            if equity <= pos["margin"] \
                    * INDEX_MAINTENANCE_BPS / 10000:
                m["index_positions"].remove(pos)
                pnl, payout = self._index_settle(t, m, pos, price)
                liquidated.append({"id": pos["id"], "pnl": pnl,
                                   "payout": payout})
        return self._result(t, op_id, True,
            f"📈 Liquidation check @ {price:,.2f}: "
            f"{len(liquidated)} liquidated, "
            f"{len(m['index_positions'])} open.",
            self._hub_menu("hub"), liquidated=liquidated,
            price=price, paper=True)

    def rob(self, tenant: str, member: str, target: str, *,
            op_id: str = "", now: float | None = None,
            ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        atk = self._member(t, member)
        vic = self._member(t, target)
        if canonical_member_key(member) == canonical_member_key(target):
            return self._result(t, op_id, False,
                                "You cannot rob yourself.",
                                self._hub_menu("vault"))
        left = ROB_COOLDOWN_S - (now - float(atk["rob_at"] or 0)) \
            if atk["rob_at"] else 0.0
        if left > 0:
            return self._result(t, op_id, False,
                f"Rob cooling down: {int(left)}s left "
                f"(heat {atk['rob_heat']}).",
                self._hub_menu("vault"), reason="rob_cooldown",
                cooldown_left_s=left, heat=atk["rob_heat"])
        if day_phase(now, t["tz_offset"]) == "day":
            return self._result(t, op_id, False,
                                "Robbery is a night game.",
                                self._hub_menu("vault"), phase="day")
        # Armed rob spends a round for its damage bonus;
        # unarmed rob stays legal at base power (empire law —
        # a gun raises attack, it is not a licence gate).
        spent = self._spend_round(atk) if atk.get("gun") else None
        ammo_type = spent[0] if spent else ""
        atk_power = GUNS.get(atk["gun"], {}).get("power", 0) \
            + (spent[1] if spent else 0)
        vic_st = self._hub_status(vic, now)
        def_power = self._defence_power(vic, now)
        # Strongroom diamonds are untouchable; wallet + loose
        # diamonds/ore are exposed, the Personal Vault (bank,
        # legacy safe folded in by _member) is not.
        # Server-side salt (persisted, never caller-chosen):
        # grinding op_id cannot precompute a win.
        salt = t.setdefault("rob_salt", secrets.token_hex(16))
        t["seq"] = int(t.get("seq") or 0) + 1
        atk["rob_at"] = now
        atk["rob_heat"] = int(atk["rob_heat"]) + 1
        jailed = atk["rob_heat"] >= ROB_HEAT_JAIL
        if jailed:
            t["jail"][canonical_member_key(member)] = {
                "until": now + 3600.0, "released": False,
                "reason": "rob_heat"}
            atk["rob_heat"] = 0
        seed = _seeded(tenant, salt, t["seq"],
                       canonical_member_key(member),
                       canonical_member_key(target))
        success = (seed % 10) + atk_power > 4 + def_power
        if not success:
            if vic_st["vest_charges"]:
                vic["vest"]["charges"] -= 1
                if vic["vest"]["charges"] <= 0:
                    vic["vest"] = None
            fine = min(atk["wallet"], 1_000)
            atk["wallet"] -= fine
            t["treasury"] += fine
            return self._result(t, op_id, False,
                                f"Robbery failed — {vic['name']}'s "
                                f"defence held. Fine {fine}.",
                                self._hub_menu("hub"), fine=fine,
                                ammo_type=ammo_type,
                                heat=atk["rob_heat"], jailed=jailed)
        loot = vic["wallet"] // 4
        # Stance + vest absorb scale what is carried away;
        # the vest charge that absorbed is spent.
        loot = int(loot * DEFENCE_STANCES[
            vic["defence_stance"]]["loot_mult"])
        absorb_pct = 0
        if vic_st["vest_charges"]:
            absorb_pct = vic_st["vest_absorb_pct"]
            loot -= loot * absorb_pct // 100
            vic["vest"]["charges"] -= 1
            if vic["vest"]["charges"] <= 0:
                vic["vest"] = None
        dia = vic["diamonds"] // 3
        ore_loot = {k: int(vic["ore"].get(k) or 0) // 3
                    for k in ORES}
        ore_loot = {k: n for k, n in ore_loot.items() if n}
        vic["wallet"] -= loot
        atk["wallet"] += loot
        vic["diamonds"] -= dia
        atk["diamonds"] += dia
        for k, n in ore_loot.items():
            vic["ore"][k] = int(vic["ore"].get(k) or 0) - n
            atk["ore"][k] = int(atk["ore"].get(k) or 0) + n
        ore_line = (", " + ", ".join(
            f"{n} {ORES[k]['label']}"
            for k, n in ore_loot.items())) if ore_loot else ""
        return self._result(t, op_id, True,
                            f"Robbed {vic['name']}: "
                            f"{format_big(loot)} sparks, {dia} "
                            f"diamonds{ore_line}. "
                            "(Strongroom/Personal Vault "
                            "untouched.)",
                            self._hub_menu("hub"), loot=loot,
                            diamonds=dia, ore_loot=ore_loot,
                            ammo_type=ammo_type,
                            vest_absorb_pct=absorb_pct,
                            heat=atk["rob_heat"],
                            jailed=jailed, vault_untouched=True,
                            bank_untouched=True)

    # -- global land: sold-out / restock / auction ----------------
    def land_board(self, tenant: str, *,
                   now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        self._maybe_restock(now)
        rows = []
        for did, spec in DISTRICTS.items():
            pool = self.state["global_land"][did]
            rows.append({"district": did, "label": spec["label"],
                         "available": pool["available"],
                         "total": spec["plots"],
                         "sold_out": pool["available"] <= 0,
                         "price": spec["base_price"],
                         "restock_at": pool["restock_at"]})
        lines = [f"{r['label']}: "
                 + ("SOLD OUT" if r["sold_out"]
                    else f"{r['available']}/{r['total']} plots")
                 + f" @ {format_big(r['price'])}" for r in rows]
        return self._result(t, "", True,
                            "🌍 Global land\n" + "\n".join(lines),
                            self._hub_menu("land"), districts=rows)

    def _maybe_restock(self, now: float) -> list[str]:
        restocked = []
        for did, spec in DISTRICTS.items():
            pool = self.state["global_land"][did]
            if pool["available"] <= 0 and pool["restock_at"] \
                    and now >= pool["restock_at"]:
                wave = 1 + _seeded(did, int(now // 86400)) % 3
                pool["available"] = min(spec["plots"], wave)
                pool["restock_at"] = 0.0
                restocked.append(did)
        return restocked

    def land_buy(self, tenant: str, member: str, district: str,
                 qty: int = 1, *, bulk: bool = False,
                 op_id: str = "", now: float | None = None,
                 ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if district not in DISTRICTS:
            raise EmpireError(f"unknown district {district!r}")
        self._maybe_restock(now)
        pool = self.state["global_land"][district]
        spec = DISTRICTS[district]
        m = self._member(t, member)
        if (gate := self._tax_gate(t, m, "land",
                                   "buying land")) is not None:
            return gate
        if pool["available"] <= 0:
            if not pool["restock_at"]:
                pool["restock_at"] = now + 3600 * (
                    6 + _seeded(district, int(now // 86400)) % 18)
            return self._result(t, op_id, False,
                                f"{spec['label']} is SOLD OUT "
                                f"globally. Restock wave lands "
                                f"around {datetime.fromtimestamp(pool['restock_at'], timezone.utc):%H:%M} UTC — or bid at auction.",
                                self._hub_menu("land"),
                                sold_out=True,
                                restock_at=pool["restock_at"])
        qty = max(1, int(qty))
        quote = bulk_quote(unit_price=spec["base_price"], qty=qty,
                           balance=m["wallet"] + m["bank"])
        buy_qty = qty
        if quote["affordable_qty"] < qty:
            if not bulk or quote["affordable_qty"] <= 0:
                return self._result(
                    t, op_id, False,
                    f"Bulk math: {qty} plots = "
                    f"{format_big(quote['total'])}; shortfall "
                    f"{format_big(quote['money_shortfall'])}; "
                    f"affordable {quote['affordable_qty']}.",
                    self._hub_menu("land"), quote=quote)
            buy_qty = quote["affordable_qty"]
        buy_qty = min(buy_qty, pool["available"])
        quote = bulk_quote(unit_price=spec["base_price"], qty=buy_qty,
                           balance=m["wallet"] + m["bank"])
        total = quote["total"]
        from_wallet = min(total, m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= total - from_wallet
        t["treasury"] += total
        pool["available"] -= buy_qty
        key = f"{tenant}|{canonical_member_key(member)}"
        pool["owners"][key] = pool["owners"].get(key, 0) + buy_qty
        for _ in range(buy_qty):
            m["plots"].append({"district": district,
                               "bought_at": now,
                               "last_rent_at": now})
        if pool["available"] <= 0 and not pool["restock_at"]:
            pool["restock_at"] = now + 3600 * (
                6 + _seeded(district, int(now // 86400)) % 18)
        return self._result(t, op_id, True,
                            f"Bought {buy_qty} plot(s) in "
                            f"{spec['label']} for "
                            f"{format_big(total)}.",
                            self._hub_menu("land"), bought=buy_qty,
                            total=total, quote=quote,
                            available=pool["available"])

    def bulk_build(self, tenant: str, member: str, qty: int, *,
                   unit_price: int = 5_000, partial: bool = False,
                   op_id: str = "") -> dict[str, Any]:
        """Bulk build with material shortfall math (cement/steel)."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member)
        quote = bulk_quote(
            unit_price=int(unit_price), qty=int(qty),
            balance=m["wallet"] + m["bank"],
            materials=m["materials"],
            per_unit_materials={"cement": 2, "steel": 1})
        build = int(qty)
        if not quote["can_afford_all"]:
            if not partial or quote["affordable_qty"] <= 0:
                return self._result(
                    t, op_id, False,
                    f"Build {qty}: {format_big(quote['total'])}; "
                    f"money shortfall "
                    f"{format_big(quote['money_shortfall'])}; "
                    f"materials short {quote['material_shortfall']}; "
                    f"affordable {quote['affordable_qty']}.",
                    self._hub_menu("land"), quote=quote)
            build = quote["affordable_qty"]
            quote = bulk_quote(
                unit_price=int(unit_price), qty=build,
                balance=m["wallet"] + m["bank"],
                materials=m["materials"],
                per_unit_materials={"cement": 2, "steel": 1})
        total = quote["total"]
        from_wallet = min(total, m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= total - from_wallet
        t["treasury"] += total
        m["materials"]["cement"] = m["materials"].get("cement", 0) \
            - 2 * build
        m["materials"]["steel"] = m["materials"].get("steel", 0) \
            - build
        m["counters"]["built"] = m["counters"].get("built", 0) + build
        return self._result(t, op_id, True,
                            f"Built {build} unit(s) for "
                            f"{format_big(total)}.",
                            self._hub_menu("land"), built=build,
                            quote=quote)

    def auction_open(self, tenant: str, member: str, district: str,
                     *, op_id: str = "", now: float | None = None,
                     duration: float = 3600) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if district not in DISTRICTS:
            raise EmpireError(f"unknown district {district!r}")
        pool = self.state["global_land"][district]
        t["seq"] += 1
        aid = f"auc-{district}-{t['seq']}"
        pool["auctions"][aid] = {
            "id": aid, "district": district, "tenant": tenant,
            "seller": canonical_member_key(member),
            "reserve": DISTRICTS[district]["base_price"],
            "high_bid": 0, "high_bidder": "", "high_tenant": "",
            "ends_at": now + duration, "settled": False}
        return self._result(t, op_id, True,
                            f"Auction {aid} open for "
                            f"{DISTRICTS[district]['label']} "
                            f"(reserve {format_big(DISTRICTS[district]['base_price'])}).",
                            self._hub_menu("land"), auction_id=aid)

    def _auction(self, auction_id: str) -> tuple[dict, dict]:
        for pool in self.state["global_land"].values():
            if auction_id in pool["auctions"]:
                return pool, pool["auctions"][auction_id]
        raise EmpireError(f"unknown auction {auction_id!r}")

    def auction_bid(self, tenant: str, member: str, auction_id: str,
                    amount: int, *, op_id: str = "",
                    now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pool, auc = self._auction(auction_id)
        m = self._member(t, member)
        amount = int(amount)
        if auc["settled"] or now >= auc["ends_at"]:
            return self._result(t, op_id, False,
                                "Auction closed.", self._hub_menu("land"))
        floor = max(auc["reserve"], auc["high_bid"] + 1)
        if amount < floor:
            return self._result(t, op_id, False,
                                f"Bid must beat {format_big(floor - 1)}; "
                                f"shortfall {format_big(floor - amount)}.",
                                self._hub_menu("land"),
                                shortfall=floor - amount)
        if m["wallet"] + m["bank"] < amount:
            return self._result(t, op_id, False,
                                f"Shortfall {format_big(amount - m['wallet'] - m['bank'])}.",
                                self._hub_menu("land"),
                                shortfall=amount - m["wallet"] - m["bank"])
        # Refund previous high bidder from escrow, exactly.
        if auc["high_bidder"]:
            prev_t = self._tenant(auc["high_tenant"])
            prev = self._member(prev_t, auc["high_bidder"])
            prev_t["escrow"] -= auc["high_bid"]
            prev["wallet"] += auc["high_bid"]
        from_wallet = min(amount, m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= amount - from_wallet
        t["escrow"] += amount
        auc["high_bid"] = amount
        auc["high_bidder"] = canonical_member_key(member)
        auc["high_tenant"] = tenant
        return self._result(t, op_id, True,
                            f"High bid {format_big(amount)} on "
                            f"{auction_id}.", self._hub_menu("land"),
                            high_bid=amount)

    def auction_settle(self, tenant: str, auction_id: str, *,
                       op_id: str = "", now: float | None = None,
                       force: bool = False) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pool, auc = self._auction(auction_id)
        if auc["settled"]:
            return self._result(t, op_id, True,
                                "Already settled — exactly once.",
                                self._hub_menu("land"),
                                settled=True, duplicate_settle=True)
        if now < auc["ends_at"] and not force:
            return self._result(t, op_id, False,
                                "Auction still running.",
                                self._hub_menu("land"))
        auc["settled"] = True
        if not auc["high_bidder"]:
            return self._result(t, op_id, True,
                                "No bids — plot returns to pool.",
                                self._hub_menu("land"), settled=True)
        win_t = self._tenant(auc["high_tenant"])
        winner = self._member(win_t, auc["high_bidder"])
        win_t["escrow"] -= auc["high_bid"]
        seller_t = self._tenant(auc["tenant"])
        seller_t["treasury"] += auc["high_bid"]
        winner["plots"].append({"district": auc["district"],
                                "bought_at": now,
                                "last_rent_at": now})
        key = f"{auc['high_tenant']}|{auc['high_bidder']}"
        pool["owners"][key] = pool["owners"].get(key, 0) + 1
        wf = self._bump(win_t, winner, "auctions_won", now, auc["high_tenant"])
        self._quest_progress(winner, "auctions_won")
        return self._result(t, op_id, True,
                            f"{winner['name']} wins "
                            f"{DISTRICTS[auc['district']]['label']} "
                            f"for {format_big(auc['high_bid'])}.",
                            self._hub_menu("land"), settled=True,
                            winner=winner["name"],
                            price=auc["high_bid"], world_first=wf)

    # -- rentinfo / district hold / pass / daytime ------------
    def rent_breakdown(self, t: dict, m: dict, plot: dict,
                       now: float) -> dict[str, Any]:
        spec = DISTRICTS[plot["district"]]
        owned = sum(1 for p in m["plots"]
                    if p["district"] == plot["district"])
        district_hold = owned >= max(2, spec["plots"] // 3)
        days = max(0.0, (now - plot["last_rent_at"]) / 86400)
        base = int(spec["base_rent"] * days)
        hold_bonus = base // 2 if district_hold else 0
        pass_bps = PASS_TIERS[m["pass"]]["rent_boost_bps"]
        pass_bonus = (base + hold_bonus) * pass_bps // 10_000
        gross = base + hold_bonus + pass_bonus
        if t["rent_cap_bps"]:
            gross = min(gross, base * (10_000 + t["rent_cap_bps"])
                        // 10_000)
        tax = gross * t["tax_rate_bps"] // 10_000
        upkeep = gross * 500 // 10_000
        return {"district": plot["district"], "label": spec["label"],
                "days": round(days, 3), "base": base,
                "district_hold": district_hold,
                "district_hold_bonus": hold_bonus,
                "pass": m["pass"], "pass_bonus": pass_bonus,
                "gross": gross, "tax": tax, "upkeep": upkeep,
                "net": gross - tax - upkeep}

    def rentinfo(self, tenant: str, member: str, *,
                 now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        m = self._member(t, member)
        rows = [self.rent_breakdown(t, m, p, now) for p in m["plots"]]
        total_net = sum(r["net"] for r in rows)
        lines = [f"{r['label']}: base {format_big(r['base'])}"
                 + (f" +district hold "
                       f"{format_big(r['district_hold_bonus'])}"
                    if r["district_hold"] else "")
                 + (f" +pass {format_big(r['pass_bonus'])}"
                    if r["pass_bonus"] else "")
                 + f" -tax {format_big(r['tax'])}"
                   f" -upkeep {format_big(r['upkeep'])}"
                   f" = net {format_big(r['net'])}" for r in rows]
        phase = day_phase(now, t["tz_offset"])
        return self._result(
            t, "", True,
            "🧾 Rent info (" + phase + ")\n"
            + ("\n".join(lines) or "No plots yet — buy global land.")
            + f"\nTotal net due: {format_big(total_net)}"
            + ("" if phase == "day" else " (collect by day)"),
            self._hub_menu("land"), rows=rows, total_net=total_net,
            phase=phase)

    def _accrue_rent(self, t: dict, m: dict, now: float) -> int:
        if day_phase(now, t["tz_offset"]) != "day" or not m["plots"]:
            return 0
        total = 0
        for plot in m["plots"]:
            row = self.rent_breakdown(t, m, plot, now)
            if row["net"] > 0:
                total += row["net"]
                m["tax_due"] += row["tax"]
                plot["last_rent_at"] = now
        if total:
            m["pending"] += total
            self._mint(total)
        return total

    # -- pass + fake Paystack checkout, numbered fallback ---------
    def pass_checkout(self, tenant: str, member: str, tier: str, *,
                      op_id: str = "", now: float | None = None,
                      ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if tier not in PASS_TIERS or tier == "free":
            raise EmpireError("choose silver|gold|diamond")
        m = self._member(t, member)
        if _PASS_RANK[tier] <= _PASS_RANK.get(m["pass"], 0):
            return self._result(
                t, "", False,
                f"{PASS_TIERS[m['pass']]['label']} already "
                f"active — {PASS_TIERS[tier]['label']} would "
                f"not upgrade it. Downgrade refused, nothing "
                f"charged (fake).",
                self._hub_menu("pass"),
                reason="pass_downgrade_refused",
                **{"pass": m["pass"], "tier": tier,
                   "mode": "fake"})
        t["seq"] += 1
        ref = f"fake-paystack-{_seeded(tenant, member, t['seq']):x}"[:32]
        t["checkouts"][ref] = {
            "ref": ref, "member": canonical_member_key(member),
            "tier": tier, "amount_kobo": PASS_TIERS[tier]["price_kobo"],
            "provider": "paystack", "mode": "fake",
            "status": "pending", "created_at": now}
        menu = self._menu(
            "empire_checkout",
            f"🎟 {PASS_TIERS[tier]['label']} checkout",
            f"₦{PASS_TIERS[tier]['price_kobo'] / 100:,.2f} via "
            "Paystack (FAKE/sandbox — no real payment). "
            f"Ref {ref}",
            [("empire_pay_fake", "Pay (fake)", "arena_empire_pay"),
             ("empire_pay_cancel", "Cancel", "arena_empire_pass"),
             ("empire_pass", "Other tiers", "arena_empire_pass")])
        return self._result(t, op_id, True,
                            menu["numbered"], menu, ref=ref,
                            provider="paystack", mode="fake",
                            amount_kobo=PASS_TIERS[tier]["price_kobo"],
                            tier=tier, status="pending")

    def pass_confirm(self, tenant: str, ref: str, *,
                     member: str = "", reply: str = "",
                     op_id: str = "",
                     now: float | None = None) -> dict[str, Any]:
        """Confirm fake checkout, member-bound at the world
        door: ``member`` is required and must own the checkout
        (empty -> ``member_required``, another member ->
        ``not_your_checkout``; nothing charged, op not
        consumed).  ``reply`` accepts the numbered fallback
        (\"1\" = pay fake, \"2\" = cancel) or button ids.
        Owner replays are idempotent."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        co = t["checkouts"].get(ref)
        if not co:
            raise EmpireError("unknown checkout ref")
        if not str(member or "").strip():
            return self._result(
                t, "", False,
                "Checkout confirm needs the owning member — "
                "nothing charged (fake).",
                self._hub_menu("pass"),
                reason="member_required",
                status=co["status"], tier=co["tier"],
                mode="fake")
        if canonical_member_key(member) != co["member"]:
            return self._result(
                t, "", False,
                "That fake checkout belongs to another "
                "member — only they can confirm it. "
                "Nothing charged.",
                self._hub_menu("pass"),
                reason="not_your_checkout",
                status=co["status"], tier=co["tier"],
                mode="fake")
        action = {"1": "pay", "empire_pay_fake": "pay",
                  "arena:empire_pay_fake": "pay", "pay": "pay",
                  "2": "cancel", "empire_pay_cancel": "cancel",
                  "arena:empire_pay_cancel": "cancel",
                  "cancel": "cancel"}.get(
                      str(reply).strip().lower())
        if action is None:
            return self._result(
                t, "", False,
                "Checkout reply not understood — reply 1 to "
                "pay (fake) or 2 to cancel. Nothing charged.",
                self._hub_menu("pass"), reason="bad_reply",
                status=co["status"], tier=co["tier"],
                mode="fake")
        if co["status"] == "cancelled":
            return self._result(
                t, "", False,
                "That checkout was cancelled — it cannot be "
                "paid. Open a fresh tier checkout (fake).",
                self._hub_menu("pass"),
                reason="checkout_cancelled",
                status="cancelled", tier=co["tier"],
                mode="fake")
        if co["status"] == "pending" and now - float(
                co.get("created_at") or now) \
                > PASS_CHECKOUT_TTL_S:
            co["status"] = "expired"
            return self._result(
                t, "", False,
                "That checkout expired — open a fresh tier "
                "checkout (fake). Nothing charged.",
                self._hub_menu("pass"),
                reason="checkout_expired", status="expired",
                tier=co["tier"], mode="fake")
        if co["status"] == "paid":
            return self._result(t, op_id, True,
                                "Already paid (fake) — pass active, "
                                "replay ignored.",
                                self._hub_menu("pass"), status="paid",
                                tier=co["tier"], mode="fake",
                                duplicate_confirm=True)
        if action == "cancel":
            co["status"] = "cancelled"
            return self._result(t, op_id, True,
                                "Checkout cancelled. No charge "
                                "(fake).", self._hub_menu("pass"),
                                status="cancelled", mode="fake")
        m = self._member(t, co["member"])
        if _PASS_RANK[co["tier"]] <= _PASS_RANK.get(
                m["pass"], 0):
            return self._result(
                t, "", False,
                f"{PASS_TIERS[m['pass']]['label']} already "
                f"active — this checkout would not upgrade "
                f"it. Downgrade refused, nothing charged "
                f"(fake).",
                self._hub_menu("pass"),
                reason="pass_downgrade_refused",
                status=co["status"], tier=co["tier"],
                mode="fake")
        co["status"] = "paid"
        co["paid_at"] = now
        m["pass"] = co["tier"]
        return self._result(t, op_id, True,
                            f"{PASS_TIERS[co['tier']]['label']} "
                            "active! (Fake Paystack — no real "
                            "payment taken.)",
                            self._hub_menu("pass"), status="paid",
                            tier=co["tier"], mode="fake")

    # -- council / jail / decree / bail / pardon ------------------
    def council_appoint(self, tenant: str, member: str, *,
                        name: str = "", op_id: str = "",
                        ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        m = self._member(t, member, name)
        key = canonical_member_key(member)
        if key not in t["council"]:
            if len(t["council"]) >= 6:
                return self._result(t, op_id, False,
                                    "Council of Six is full.",
                                    self._hub_menu("gov"))
            t["council"].append(key)
        names = [self._member(t, k)["name"] for k in t["council"]]
        return self._result(t, op_id, True,
                            "🏛 Council: " + ", ".join(names),
                            self._hub_menu("gov"), council=names)

    def decree_propose(self, tenant: str, member: str, kind: str,
                       value: int = 0, *, op_id: str = "",
                       ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if kind not in DECREE_KINDS:
            raise EmpireError(f"decree kind in {DECREE_KINDS}")
        if canonical_member_key(member) not in t["council"]:
            return self._result(t, op_id, False,
                                "Only council seats propose decrees.",
                                self._hub_menu("gov"))
        t["seq"] += 1
        did = f"decree-{t['seq']}"
        t["decrees"][did] = {"id": did, "kind": kind,
                             "value": int(value),
                             "votes": [canonical_member_key(member)],
                             "enacted": False}
        return self._result(t, op_id, True,
                            f"Decree {did} ({kind}={value}) proposed; "
                            "needs council majority.",
                            self._hub_menu("gov"), decree_id=did)

    def decree_vote(self, tenant: str, member: str, decree_id: str,
                    *, op_id: str = "",
                    now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        dec = t["decrees"].get(decree_id)
        if not dec:
            raise EmpireError("unknown decree")
        key = canonical_member_key(member)
        if key not in t["council"]:
            return self._result(t, op_id, False,
                                "Only council votes count.",
                                self._hub_menu("gov"))
        if key not in dec["votes"]:
            dec["votes"].append(key)
        threshold = len(t["council"]) // 2 + 1
        enacted = False
        if not dec["enacted"] and len(dec["votes"]) >= threshold:
            dec["enacted"] = True
            enacted = True
            if dec["kind"] == "tax_rate":
                t["tax_rate_bps"] = max(0, min(5000, dec["value"]))
            elif dec["kind"] == "rent_cap":
                t["rent_cap_bps"] = max(0, dec["value"])
            elif dec["kind"] == "amnesty":
                for rec in t["jail"].values():
                    rec["released"] = True
            elif dec["kind"] == "restock":
                for pool in self.state["global_land"].values():
                    if pool["available"] <= 0:
                        pool["restock_at"] = now
                self._maybe_restock(now)
        return self._result(t, op_id, True,
                            f"Decree {decree_id}: "
                            f"{len(dec['votes'])}/{threshold} votes"
                            + (" — ENACTED." if enacted else "."),
                            self._hub_menu("gov"), enacted=enacted,
                            votes=len(dec["votes"]),
                            threshold=threshold)

    def jail(self, tenant: str, member: str, target: str, *,
             hours: float = 12, op_id: str = "",
             now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if canonical_member_key(member) not in t["council"]:
            return self._result(t, op_id, False,
                                "Only council jails.",
                                self._hub_menu("gov"))
        vic = self._member(t, target)
        bail = 5_000 + int(hours) * 500
        t["jail"][canonical_member_key(target)] = {
            "until": now + hours * 3600, "bail": bail,
            "released": False, "bailed": False}
        return self._result(t, op_id, True,
                            f"{vic['name']} jailed {hours}h. Bail "
                            f"{format_big(bail)}.",
                            self._hub_menu("gov"), bail=bail)

    def bail(self, tenant: str, payer: str, target: str, *,
             op_id: str = "", now: float | None = None,
             ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        rec = t["jail"].get(canonical_member_key(target))
        vic = self._member(t, target)
        if not rec or rec["released"] or rec["until"] <= now:
            return self._result(t, op_id, True,
                                f"{vic['name']} is not jailed.",
                                self._hub_menu("gov"))
        m = self._member(t, payer)
        amount = rec["bail"]
        if m["wallet"] + m["bank"] < amount:
            return self._result(t, op_id, False,
                                f"Bail {format_big(amount)}; "
                                f"shortfall {format_big(amount - m['wallet'] - m['bank'])}.",
                                self._hub_menu("gov"),
                                shortfall=amount - m["wallet"]
                                - m["bank"])
        from_wallet = min(amount, m["wallet"])
        m["wallet"] -= from_wallet
        m["bank"] -= amount - from_wallet
        t["treasury"] += amount
        rec["released"] = True
        rec["bailed"] = True
        return self._result(t, op_id, True,
                            f"Bail paid — {vic['name']} walks free.",
                            self._hub_menu("gov"), paid=amount)

    def pardon(self, tenant: str, member: str, target: str, *,
               op_id: str = "", now: float | None = None,
               ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if canonical_member_key(member) not in t["council"]:
            return self._result(t, op_id, False,
                                "Only council pardons.",
                                self._hub_menu("gov"))
        vic = self._member(t, target)
        rec = t["jail"].get(canonical_member_key(target))
        if rec:
            rec["released"] = True
            rec["pardoned"] = True
        vic["tax_due"] = 0
        return self._result(t, op_id, True,
                            f"{vic['name']} pardoned — jail and "
                            "tax slate wiped.",
                            self._hub_menu("gov"))

    # -- hidden objective / world-first status --------------------
    def hidden_status(self, tenant: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        h = self._hidden(t, tenant)
        if t["world_first"]:
            return {"revealed": True, "world_first": t["world_first"],
                    "objective": f"{h['counter']} x{h['target']}"}
        return {"revealed": False,
                "hint": "A hidden objective is live this season. "
                        "First to complete it takes world-first."}

    def _vault_dispatch(self, tenant: str, member: str,
                        args: dict[str, Any], *,
                        op_id: str = "",
                        now: float | None = None,
                        ) -> dict[str, Any]:
        """``arena_empire_safe`` verbs for direct/button
        callers — every one a Personal Vault (bank) door:
        statement | deposit <amount|all|half|percent> |
        withdraw <amount|all|half|percent> | upgrade
        (retired, explains, charges nothing).  "safe" plain
        words land here too.  Unknown verbs refuse by name
        with the usage — never silent."""
        tail = [str(a) for a in (args.get("args") or [])]
        verb = str(args.get("verb") or (tail[0] if tail else "")
                   ).strip().lower() or "statement"
        amount = args.get("amount")
        if amount is None and len(tail) > 1:
            amount = " ".join(tail[1:])
        if verb in ("statement", "status", "balance"):
            return self.vault_statement(tenant, member)
        if verb == "deposit":
            return self.deposit(tenant, member,
                                amount if amount is not None else 0,
                                to="vault", op_id=op_id, now=now)
        if verb == "withdraw":
            return self.vault_withdraw(
                tenant, member,
                amount if amount is not None else 0,
                op_id=op_id, now=now)
        if verb == "upgrade":
            return self.vault_upgrade(tenant, member,
                                      op_id=op_id)
        t = self._tenant(tenant)
        return self._result(
            t, "", False,
            f"Unknown {VAULT_LABEL} verb {verb!r}. Usage: "
            "vault [statement|deposit "
            "<amount|all|half|percent>|withdraw "
            "<amount|all|half|percent>] "
            "(safe is a plain alias; upgrade is retired — "
            "no tier, cap or charge).",
            self._vault_menu())

    def _safe_dispatch(self, tenant: str, member: str,
                       args: dict[str, Any], *,
                       op_id: str = "",
                       now: float | None = None,
                       ) -> dict[str, Any]:
        """Legacy name; same Personal Vault doors."""
        return self._vault_dispatch(tenant, member, args,
                                    op_id=op_id, now=now)

    def _garage_dispatch(self, tenant: str, member: str,
                         args: dict[str, Any], *,
                         op_id: str = "",
                         now: float | None = None,
                         ) -> dict[str, Any]:
        """``arena_empire_garage`` verbs: <vehicle> buys,
        ``upgrade`` fits the next level, ``renew`` (or
        licence/license) renews the licence, bare/status
        reads the garage card.  One door, plain words and
        button args alike."""
        tail = [str(a) for a in (args.get("args") or [])]
        verb = str(args.get("vehicle") or args.get("verb")
                   or (tail[0] if tail else "")
                   ).strip().lower()
        if verb == "upgrade":
            return self.garage_upgrade(
                tenant, member, op_id=op_id, now=now)
        if verb in ("renew", "licence", "license"):
            return self.licence_renew(
                tenant, member, op_id=op_id, now=now)
        if verb in ("", "status", "show"):
            st = self.garage_status(tenant, member, now=now)
            t = self._tenant(tenant)
            lines = ["🚌 Garage — buy: empire garage "
                     "<okada|keke|bus|truck> · upgrade: empire "
                     "garage upgrade · licence: empire garage "
                     "renew"]
            lines += [
                f"• {k}: {v['label']} "
                f"{format_big(v['price'])} sparks · "
                f"{v['fare_bps'] / 100:.0f}% fare share"
                for k, v in VEHICLES.items()]
            if st["vehicle"]:
                lines.append(
                    f"Yours: {VEHICLES[st['vehicle']]['label']} "
                    f"level {st['vehicle_level']} · "
                    f"{st['fare_bps'] / 100:.0f}% fare share · "
                    + st["licence_line"]
                    + (f" · next level "
                       f"{format_big(st['upgrade_cost'])}"
                       if st["upgrade_cost"] else " · max level")
                    + f" · renewal "
                      f"{format_big(st['renewal_fee'])}")
            return self._result(
                t, "", True, "\n".join(lines),
                self._hub_menu("transport"), **st)
        return self.garage_buy(tenant, member, verb,
                               op_id=op_id, now=now)

    # -- dispatch (buttons + numbered) ----------------------------
    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "") -> dict[str, Any]:
        """One entry for button ids, numbered picks and verbs."""
        args = args or {}
        a = str(action).strip().lower()
        a = a.removeprefix("arena:")
        # Pre-rename button ids (w48_*/arena_septorch_*/septorch_*)
        # on already-delivered cards resolve to the same leaf.
        for _legacy in ("arena_septorch_", "septorch_", "w48_"):
            a = a.removeprefix(_legacy)
        a = a.removeprefix("empire_")
        routes = {
            "work": lambda: (
                self.work_batch(tenant, member, args["count"],
                                name=name, op_id=op_id, now=now)
                if "count" in args else
                self.work(tenant, member, name=name,
                          op_id=op_id, now=now)),
            "paytax": lambda: self.paytax(
                tenant, member, args.get("amount", 0),
                op_id=op_id, now=now),
            "transport": lambda: self.transport_ride(
                tenant, member, op_id=op_id, now=now),
            "garage": lambda: self._garage_dispatch(
                tenant, member, args, op_id=op_id, now=now),
            "garage_upgrade": lambda: self.garage_upgrade(
                tenant, member, op_id=op_id, now=now),
            "garage_renew": lambda: self.licence_renew(
                tenant, member, op_id=op_id, now=now),
            "licence_renew": lambda: self.licence_renew(
                tenant, member, op_id=op_id, now=now),
            "license_renew": lambda: self.licence_renew(
                tenant, member, op_id=op_id, now=now),
            "promotion": lambda: self.promotion(
                tenant, member, answer=args.get("answer"),
                op_id=op_id, now=now),
            "quest": lambda: self.quest(tenant, member,
                                        op_id=op_id, now=now),
            "quest_claim": lambda: self.quest_claim(
                tenant, member, op_id=op_id, now=now),
            "collect": lambda: self.collect(tenant, member,
                                            op_id=op_id, now=now),
            "deposit": lambda: self.deposit(
                tenant, member, args.get("amount", 0),
                to=args.get("to", "bank"), op_id=op_id, now=now),
            # Personal Vault doors; every safe_* id/word is
            # a plain alias for the same bank door, so
            # delivered empire_safe_* buttons keep working
            # beside the new empire_vault_* ones.
            "vault": lambda: self._vault_dispatch(
                tenant, member, args, op_id=op_id, now=now),
            "safe": lambda: self._vault_dispatch(
                tenant, member, args, op_id=op_id, now=now),
            "vault_statement": lambda: self.vault_statement(
                tenant, member),
            "safe_statement": lambda: self.vault_statement(
                tenant, member),
            "statement": lambda: self.vault_statement(
                tenant, member),
            "vault_deposit": lambda: self.deposit(
                tenant, member, args.get("amount", 0),
                to="vault", op_id=op_id, now=now),
            "safe_deposit": lambda: self.deposit(
                tenant, member, args.get("amount", 0),
                to="vault", op_id=op_id, now=now),
            "vault_withdraw": lambda: self.vault_withdraw(
                tenant, member, args.get("amount", 0),
                op_id=op_id, now=now),
            "safe_withdraw": lambda: self.vault_withdraw(
                tenant, member, args.get("amount", 0),
                op_id=op_id, now=now),
            "bank_withdraw": lambda: self.vault_withdraw(
                tenant, member, args.get("amount", 0),
                op_id=op_id, now=now),
            "withdraw": lambda: self.vault_withdraw(
                tenant, member, args.get("amount", 0),
                op_id=op_id, now=now),
            "vault_deposit_all": lambda: self.deposit(
                tenant, member, "all", to="vault",
                op_id=op_id, now=now),
            "safe_deposit_all": lambda: self.deposit(
                tenant, member, "all", to="vault",
                op_id=op_id, now=now),
            "vault_deposit_half": lambda: self.deposit(
                tenant, member, "half", to="vault",
                op_id=op_id, now=now),
            "safe_deposit_half": lambda: self.deposit(
                tenant, member, "half", to="vault",
                op_id=op_id, now=now),
            "vault_withdraw_all": lambda: self.vault_withdraw(
                tenant, member, "all", op_id=op_id, now=now),
            "safe_withdraw_all": lambda: self.vault_withdraw(
                tenant, member, "all", op_id=op_id, now=now),
            "vault_withdraw_half": lambda: self.vault_withdraw(
                tenant, member, "half", op_id=op_id, now=now),
            "safe_withdraw_half": lambda: self.vault_withdraw(
                tenant, member, "half", op_id=op_id, now=now),
            "vault_upgrade": lambda: self.vault_upgrade(
                tenant, member, op_id=op_id),
            "safe_upgrade": lambda: self.vault_upgrade(
                tenant, member, op_id=op_id),
            "land": lambda: self.land_board(tenant, now=now),
            "rentinfo": lambda: self.rentinfo(tenant, member,
                                              now=now),
            "pass": lambda: self._result(
                self._tenant(tenant), "", True,
                "🎟 Pass tiers: " + ", ".join(
                    f"{k} ₦{v['price_kobo'] / 100:,.0f} (fake)"
                    for k, v in PASS_TIERS.items() if k != "free"),
                self._hub_menu("pass")),
            "hub": lambda: self.hub_board(
                tenant, member, now=now),
            "mercenary": lambda: self.hire_mercenary(
                tenant, member, args.get("tier", 1),
                args.get("days", 1), op_id=op_id, now=now),
            "vest": lambda: self.buy_vest(
                tenant, member, args.get("tier", 1),
                op_id=op_id, now=now),
            "mine": lambda: self.mine(
                tenant, member, op_id=op_id, now=now),
            "ore_board": lambda: self.ore_board(
                tenant, member, now=now),
            "sell_ore": lambda: self.sell_ore(
                tenant, member, args.get("ore", "all"),
                args.get("qty", "all"), op_id=op_id, now=now),
            "ammo": lambda: self.buy_ammo(
                tenant, member, args.get("tier", 1),
                args.get("packs", 1), op_id=op_id, now=now),
            "buy_ammo": lambda: self.buy_ammo(
                tenant, member, args.get("tier", 1),
                args.get("packs", 1), op_id=op_id, now=now),
            "gun": lambda: self.buy_gun(
                tenant, member, args.get("gun", "pistol"),
                op_id=op_id),
            "buy_gun": lambda: self.buy_gun(
                tenant, member, args.get("gun", "pistol"),
                op_id=op_id),
            "rob": lambda: self.rob(
                tenant, member, str(args.get("target") or ""),
                op_id=op_id, now=now),
            "shoot": lambda: self.shoot(
                tenant, member, str(args.get("target") or ""),
                op_id=op_id, now=now),
            "defence": lambda: self.set_defence(
                tenant, member, args.get("stance", ""),
                op_id=op_id, now=now),
            "defense": lambda: self.set_defence(
                tenant, member, args.get("stance", ""),
                op_id=op_id, now=now),
            "bunker": lambda: self.bunker_stash(
                tenant, member, int(args.get("diamonds", 0)),
                op_id=op_id),
            "strongroom": lambda: self.bunker_stash(
                tenant, member, int(args.get("diamonds", 0)),
                op_id=op_id),
            "empire_bunker": lambda: self.bunker_stash(
                tenant, member, int(args.get("diamonds", 0)),
                op_id=op_id),
            "index": lambda: self.index_board(
                tenant, member, now=now),
            "index_open": lambda: self.index_open(
                tenant, member, args.get("side", "long"),
                args.get("margin", 0), args.get("leverage", 1),
                op_id=op_id, now=now),
            "index_close": lambda: self.index_close(
                tenant, member, args.get("position_id"),
                op_id=op_id, now=now),
            "index_check": lambda: self.index_check(
                tenant, member, op_id=op_id, now=now),
            "home": lambda: self._result(
                self._tenant(tenant), "", True,
                "🌍 Empire — work, land, council, pass.",
                self._hub_menu("home")),
        }
        if a.isdigit():  # numbered fallback against home hub
            picks = ["work", "land", "pass"]
            idx = int(a) - 1
            if 0 <= idx < len(picks):
                a = picks[idx]
        if a not in routes:
            t = self._tenant(tenant)
            return self._result(t, "", False,
                                f"Unknown Empire action {a!r}.",
                                self._hub_menu("home"))
        return routes[a]()


# -- integrator surface -------------------------------------------
_COMMANDS = [
    ("arena_empire", "Empire home (buttons + numbered)"),
    ("arena_empire_work",
     "Work shifts: one, all, or <n> (daily cap, daytime)"),
    ("arena_empire_paytax", "Pay accrued tax"),
    ("arena_empire_transport", "Ride transport / fares"),
    ("arena_empire_garage",
     "Garage: buy/upgrade vehicle, renew licence "
     "(transport fare share)"),
    ("arena_empire_promotion", "Promotion exam"),
    ("arena_empire_quest", "Generated quest"),
    ("arena_empire_collect", "Collect pending + rent"),
    ("arena_empire_deposit",
     "Deposit pocket to Personal Vault (bank); "
     "safe is a plain alias"),
    ("arena_empire_land", "Global land board / sold-out"),
    ("arena_empire_auction", "Land auctions (escrow)"),
    ("arena_empire_rentinfo", "Rent breakdown"),
    ("arena_empire_pass", "Pass tiers"),
    ("arena_empire_checkout", "Pass checkout (fake Paystack)"),
    ("arena_empire_bunker",
     "Diamond Strongroom: stash/retrieve diamonds"),
    ("arena_empire_safe",
     "Personal Vault (bank) vs Àpò Purse pocket; "
     "safe is a plain alias, upgrade retired"),
    ("arena_empire_council", "Council of Six"),
    ("arena_empire_decree", "Decrees"),
    ("arena_empire_hub",
     "Contracts, mine & arms board [gun|ammo|rob|shoot|"
     "defence]"),
    ("arena_empire_mercenary", "Hire mercenary from Empire wallet"),
    ("arena_empire_vest", "Buy vest from Empire wallet"),
    ("arena_empire_mine",
     "Mine ore + diamonds; sell ore [sell <ore|all> "
     "<qty|all>|board]"),
    ("arena_empire_index",
     "Devon Index paper leverage (live oracle, stale refusal)"),    ("arena_empire_bail", "Bail / pardon"),
]


#: Argument text for the money-moving primaries (the generic
#: ``/<command>`` usage hid amount|all from every catalog).
_USAGE = {
    "arena_empire_work":
        "/arena_empire_work [all|<n>] "
        "(one tap works every shift left today; "
        "daily cap named, partial batch named)",
    "arena_empire_deposit":
        "/arena_empire_deposit "
        "<amount|all|half|percent> [bank|vault|safe] "
        "(Àpò Purse pocket -> Personal Vault bank; "
        "safe is a plain alias)",
    "arena_empire_garage":
        "/arena_empire_garage "
        "[okada|keke|bus|truck|upgrade|renew] "
        "(buy a vehicle, upgrade its transport fare share, "
        "or renew its licence)",
    "arena_empire_safe":
        "/arena_empire_safe [statement|deposit "
        "<amount|all|half|percent>|withdraw "
        "<amount|all|half|percent>] "
        "(Personal Vault bank vs Àpò Purse pocket; safe is "
        "a plain alias, upgrade retired with no charge)",
    "arena_empire_mine":
        "/arena_empire_mine [sell <ember|river|star|all> "
        "<qty|all>|board] (mine ore+diamonds, sell ore to "
        "the Devon Ore Exchange at today's seeded price)",
    "arena_empire_hub":
        "/arena_empire_hub [gun <pistol|shotgun|rifle>|ammo "
        "<1|2|3> [packs]|rob <member>|shoot <member>|"
        "defence [balanced|fortress|vault|ambush]] "
        "(one gun/ammo/defence law for rob + shoot)",
}


def catalog_entries() -> list[dict[str, Any]]:
    return [{"command": c, "what": w,
             "usage": _USAGE.get(c, f"/{c}"),
             "example": _USAGE.get(c, f"/{c}"),
             "group": "empire"}
            for c, w in _COMMANDS]


def control_entries() -> list[dict[str, Any]]:
    return [{"command": c, "arity": (0, None), "admin": False,
             "help": {"what": w,
                      "usage": _USAGE.get(c, f"/{c}"),
                      "example": _USAGE.get(c, f"/{c}"),
                      "related": ["arena_empire"]}}
            for c, w in _COMMANDS]


def parity_cells() -> list[dict[str, Any]]:
    cells = []
    for command, _ in _COMMANDS:
        for surface in ("wa-whatsmeow", "wa-cloud", "telegram",
                        "numbered"):
            cells.append({
                "command": command, "surface": surface,
                "status": "works" if surface == "numbered"
                else "degraded",
                "note": "buttons code-rendered, live tap not "
                        "probed" if surface != "numbered"
                else "numbered fallback always works"})
    return cells


def empire_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "world_factory": EmpireWorld,
            "fake_payment": True,
            "note": "Paystack leg is fake/sandbox; wire a real "
                    "provider only behind explicit owner setup."}


def audit_empire(world: EmpireWorld | None = None,
                   ) -> dict[str, Any]:
    world = world or EmpireWorld()
    return {"conservation": world.audit_conservation(),
            "commands": len(_COMMANDS),
            "districts": list(DISTRICTS),
            "pass_tiers": list(PASS_TIERS),
            "fake_payment": True,
            "surfaces": ["work", "tax", "transport", "garage",
                         "promotion", "quest", "land", "auction",
                         "bulk", "collect", "paytax", "deposit",
                         "hidden", "pass", "bunker", "rob", "gun",
                         "diamonds", "council", "jail", "decree", "index",
                         "bail", "pardon", "hub", "mercenary",
                         "vest", "mine", "ore", "sell_ore",
                         "ammo", "shoot", "defence",
                         "vault", "vault_withdraw",
                         "garage_upgrade", "licence_renewal",
                         "safe_alias", "rentinfo",
                         "district_hold", "daytime"]}


# -- wave-49 naming: legacy aliases (hidden, not catalogued) -------
# Old import/name spellings resolve to the same objects so stored
# references and external callers keep working; nothing here is
# user-facing or in any catalog (git history).
import sys as _sys

_sys.modules.setdefault(__package__ + ".wave48_septorch",
                        _sys.modules[__name__])
_LEGACY_NAMES = {"SeptorchWorld": EmpireWorld,
                 "SeptorchError": EmpireError,
                 "septorch_integrator_bundle":
                     empire_integrator_bundle,
                 "audit_septorch": audit_empire}


def __getattr__(name: str):  # PEP 562 legacy name aliases
    if name in _LEGACY_NAMES:
        return _LEGACY_NAMES[name]
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")
