"""Arena combat department: boss raids, contracts, citizen
clashes, scammer-ring busts and heist defence (wave 29, builder C).

living-world-class arena bots ship these as separate shallow verbs.
Devon's version is one composed department inside the arena
state, so it inherits everything the arena already guarantees
instead of re-inventing it:

* **Multi-tenant** — all state lives in ``state["combat"]`` of
  the tenant's own arena record; seeds include the tenant, so
  two rooms live different worlds and can never see, strike or
  settle each other's bosses, rings or threats.
* **One money supply** — bounties, contract fees, loot and
  fines move through the arena's ledger legs (clean bounty /
  dirty loot, heat, score, audit, notify intents).  Combat
  tracks people, troops and gear, never a second currency.
* **Exactly-once** — every mutation runs through
  ``Arena._run`` (receipt-idempotent on ``op_id``, money legs
  carry derived op ids), and every settlement is also guarded
  by a status transition, so a *different* op id cannot settle
  a dead boss / busted ring / resolved threat twice.
* **Seeded living generation** — boss, bodyguard, mercenary,
  PMC firm, scammer ring, heist crew and contract-market names
  are COMPOSED from phoneme banks (locale-flavoured, themed by
  the tenant's regions/institutions), never picked from a cast
  list.  Generation is a pure function of (tenant, seed,
  counter, locale) with novelty against the tenant's name
  history: replay reproduces the same world, a different room
  or day lives a different one.  Bosses enrage through phases,
  rings relocate and grow after a failed bust, contract prices
  drift daily, personnel gain/lose morale in battle.
* **Buttons first** — declared menu model rendered through the
  arena menu machinery (WhatsApp buttons/list + bound wire ids,
  Telegram inline keyboard, numbered fallback always), plus a
  dispatch surface and command intents for the integrator.
  Every leaf also works as plain text/number: parity is a gate.

The integrator wires :data:`COMBAT_COMMAND_INTENTS` into the
control/WA/parity catalogues and routes ``arena:combat_*``
button payloads (or bare numbers against a combat menu) to
:func:`dispatch_combat`; ``advance`` joins the arena tick.
Nothing here opens a socket or moves money outside the arena
ledger legs.  See git history.
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import re
import uuid
from typing import Any, Callable

from ..community.group_economy import canonical_member_key
from .clock import local_date
from .config import format_money
from .engine import Arena, _Refuse
from .menus import (Menu, MenuAction, bind_menu, render_numbered,
                    render_telegram, render_whatsapp)

__all__ = [
    "ArenaCombat", "CombatDepartment", "COMBAT_COMMAND_INTENTS",
    "COMBAT_MENUS", "CONTRACT_CATALOG", "build_combat_menu",
    "combat_menu_reply", "dispatch_combat", "generate_name",
    "seeded_rng",
]

# ── seeded generation ────────────────────────────────────────────
# Phoneme banks are sound palettes by locale, not cast lists and
# not claims about real people (same law as .living).
_BANKS: dict[str, dict[str, tuple[str, ...]]] = {
    "global": {
        "onset": ("Al", "Be", "Cor", "Da", "El", "Fen", "Gar",
                   "Hal", "Is", "Jor", "Ka", "Lu", "Mar", "No",
                   "Or", "Pal", "Quin", "Ren", "Sel", "Tor",
                   "Ul", "Val", "Wren", "Yas", "Zel", "Bran",
                   "Cas", "Dra", "Es", "Fal", "Gra", "Hel"),
        "mid": ("a", "e", "i", "o", "ia", "ea", "ou", "ai"),
        "coda": ("den", "lia", "mar", "nis", "ra", "son", "ta",
                 "ven", "wick", "ya", "dor", "lis", "mon",
                 "rey", "gard", "helm", "shaw", "thorne"),
        "family": ("Ash", "Brook", "Cedar", "Dune", "Ember",
                   "Flint", "Grove", "Harbor", "Ivy", "Juniper",
                   "Keel", "Lark", "Moss", "North", "Onyx",
                   "Pine", "Quill", "Reed", "Stone", "Thorn",
                   "Vale", "West", "Yard", "Zephyr", "Vane"),
    },
    "en-NG": {
        "onset": ("Ad", "Ay", "Ch", "Eb", "Fun", "Gb", "Ife",
                   "Keh", "Mor", "Ngo", "Ob", "Olu", "Seg", "Tem",
                   "Tol", "Yet", "Zain", "Bim", "Day", "Fol"),
        "mid": ("a", "e", "i", "o", "u"),
        "coda": ("de", "fun", "ke", "le", "mi", "na", "ola",
                 "rayo", "se", "tola", "wa", "yemi", "bayo"),
        "family": ("Ade", "Bala", "Chuk", "Dara", "Eze", "Fala",
                   "Gbad", "Ibra", "Kola", "Law", "Musa", "Nwa",
                   "Oka", "Ola", "Sani", "Tij", "Ume", "Yus"),
    },
    "ja-JP": {
        "onset": ("Ak", "Har", "Hik", "Kae", "Ken", "Mar", "Ren",
                   "Rin", "Sak", "Sor", "Tak", "Yuk", "Yum"),
        "mid": ("a", "i", "u", "e", "o"),
        "coda": ("ari", "ena", "iko", "iro", "ka", "mi", "na",
                 "ra", "shi", "ta", "ya", "yo"),
        "family": ("Aoki", "Hara", "Ishi", "Kawa", "Mori",
                   "Naka", "Sato", "Taka", "Ueda", "Yama"),
    },
    "pt-BR": {
        "onset": ("Al", "Beat", "Cai", "Clar", "Dieg", "Fern",
                   "Gab", "Hel", "Ig", "Jul", "Lar", "Mar",
                   "Pedr", "Raf", "Thiag", "Vin"),
        "mid": ("a", "e", "i", "o"),
        "coda": ("ana", "ardo", "ela", "ena", "ia", "ina",
                 "o", "osa", "son", "ta"),
        "family": ("Alme", "Barb", "Card", "Dias", "Ferr",
                   "Gome", "Lima", "Melo", "Nasc", "Pint",
                   "Roch", "Sant", "Teix", "Viei"),
    },
    "ar-AE": {
        "onset": ("Am", "Far", "Ham", "Jas", "Kar", "Lay", "Mar",
                   "Nas", "Om", "Ras", "Sal", "Tar", "Yas", "Zay"),
        "mid": ("a", "i", "u", "aa", "ia"),
        "coda": ("an", "ar", "im", "in", "ir", "la", "ma", "ra",
                 "sa", "ya"),
        "family": ("Aziz", "Farouk", "Haddad", "Khalil", "Mansour",
                   "Nasser", "Qasim", "Rashid", "Saleh", "Tariq"),
    },
}

_EPITHETS = ("the Ledger-Eater", "the Quiet Storm",
             "the Vaultbreaker", "the Night Auditor",
             "the Iron Usher", "the Glass Hammer",
             "the Toll Collector", "the Velvet Siege",
             "the Last Creditor", "the Ash Broker",
             "the Door That Knocks Back", "the Patient Fire",
             "the Crownless", "the Debt Shepherd",
             "the Mirror Tyrant", "the Hollow Kingpin")
_BOSS_KINDS = ("warlord", "syndicate head", "rogue enforcer",
               "vault titan", "street sovereign", "arms baron",
               "shadow creditor", "siege captain")
_RING_KINDS = ("advance-fee ring", "phantom invoice crew",
               "SIM-swap syndicate", "crypto-doubling ring",
               "fake grant office", "romance-scam cell",
               "parcel-fee ring", "investment mirage crew")
_CREW_KINDS = ("vault crew", "rooftop crew", "getaway syndicate",
               "inside-job crew", "tunnel crew", "mask crew")
_ORG_SUFFIX = ("Security", "Shieldworks", "Vigil", "Aegis",
               "Sentinel Group", "Wardens", "Bulwark",
               "Nightwatch", "Ironclad", "Perimeter")
_AFFIXES = ("armoured", "vengeful", "swift", "iron-skinned",
            "gold-hoarding", "rage-fed", "shadow-stepping",
            "iron-willed", "storm-crowned", "debt-hungry")
_WEAKNESSES = ("precise", "heavy", "support", "standard")


def seeded_rng(*parts: Any) -> random.Random:
    """Deterministic RNG from any seed parts (tenant included by
    callers, so worlds differ per room and replay identically)."""
    material = "|".join(str(p) for p in parts)
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _bank(locale: str) -> dict[str, tuple[str, ...]]:
    loc = str(locale or "en")
    if loc in _BANKS:
        return _BANKS[loc]
    prefix = loc.split("-")[0]
    for key, bank in _BANKS.items():
        if key.split("-")[0] == prefix and "-" in key:
            return bank
    return _BANKS["global"]


def generate_name(rng: random.Random, locale: str = "en",
                  kind: str = "person") -> str:
    """Compose one living name.  ``kind``: person | boss | ring |
    crew | firm.  Pure function of the RNG state."""
    bank = _bank(locale)
    first = (rng.choice(bank["onset"]) + rng.choice(bank["mid"])
             + rng.choice(bank["coda"]))
    family = rng.choice(bank["family"])
    if kind == "person":
        return f"{first} {family}"
    if kind == "boss":
        return f"{first} {family}, {rng.choice(_EPITHETS)}"
    if kind == "firm":
        return f"{family} {rng.choice(_ORG_SUFFIX)}"
    if kind == "ring":
        suffix = rng.choice(('Circle', 'Ledger', 'Web',
                             'Syndicate', 'Exchange', 'Mirage'))
        return f"The {family} {suffix}"
    if kind == "crew":
        suffix = rng.choice(('Masks', 'Runners', 'Ghosts',
                             'Hounds', 'Keys', 'Shadows'))
        return f"{first}'s {suffix}"
    return f"{first} {family}"


# ── contract catalogue (base economics; market drift is seeded) ──
# kind -> tier -> base.  Prices are sparks; personnel/PMC/
# safecracker prices are per contract-day, vest per unit,
# ammo per pack.
CONTRACT_CATALOG: dict[str, dict[int, dict[str, Any]]] = {
    "bodyguard": {
        1: {"price": 60, "skill": 12, "hp": 60},
        2: {"price": 140, "skill": 26, "hp": 110},
        3: {"price": 320, "skill": 48, "hp": 190},
    },
    "mercenary": {
        1: {"price": 70, "skill": 14, "hp": 55},
        2: {"price": 160, "skill": 30, "hp": 100},
        3: {"price": 360, "skill": 55, "hp": 175},
    },
    "vest": {
        1: {"price": 90, "charges": 3, "absorb_pct": 40},
        2: {"price": 220, "charges": 6, "absorb_pct": 60},
        3: {"price": 520, "charges": 10, "absorb_pct": 80},
    },
    "ammo": {
        1: {"price": 40, "rounds": 10, "ammo_type": "standard",
            "dmg_mult": 1.0},
        2: {"price": 110, "rounds": 10, "ammo_type": "ap",
            "dmg_mult": 1.35},
        3: {"price": 260, "rounds": 10, "ammo_type": "incendiary",
            "dmg_mult": 1.7},
    },
    "pmc": {
        1: {"price": 180, "mult": 1.15, "troops": 6},
        2: {"price": 420, "mult": 1.35, "troops": 14},
        3: {"price": 950, "mult": 1.65, "troops": 30},
    },
    "safecracker": {
        1: {"price": 150, "level": 1},
        2: {"price": 380, "level": 2},
        3: {"price": 850, "level": 3},
    },
}
_TROOP_PRICE = {"atk": 45, "def": 40}
_TROOP_MAX = 500
_STANCES = {
    "balanced": {"def_mult": 1.0, "loot_mult": 1.0,
                 "counter_mult": 1.0},
    "fortress": {"def_mult": 1.35, "loot_mult": 0.6,
                 "counter_mult": 0.7},
    "vault": {"def_mult": 1.1, "loot_mult": 0.35,
              "counter_mult": 0.5},
    "ambush": {"def_mult": 0.9, "loot_mult": 1.1,
               "counter_mult": 1.8},
}
_DEFAULT_CFG = {
    "enabled": True,
    "boss_max_team": 12, "boss_hours": 12.0,
    "boss_hp_scale": 1.0, "boss_bounty_scale": 1.0,
    "price_scale": 1.0, "clash_cooldown_h": 3.0,
    "clash_protection_h": 6.0, "ring_hours": 24.0,
    "threat_hours": 6.0,
    # tenant loot ceilings per settlement (sparks); 0 = uncapped
    "clash_loot_cap": 10000, "crack_cap": 5000,
}
# Gear ceilings: a vest is worn, not warehoused; ammo is carried.
_VEST_CHARGE_CAP = 30
_AMMO_CAP_PER_TYPE = 500
# Plain-word / benchmark-surface aliases -> canonical contract kind.
# Devon names stay canonical in state, receipts and audit.
_KIND_ALIASES = {
    "militant": "mercenary", "militants": "mercenary",
    "mercenaries": "mercenary", "merc": "mercenary",
    "mercs": "mercenary", "guard": "bodyguard",
    "guards": "bodyguard", "bodyguards": "bodyguard",
    "armour": "vest", "armor": "vest", "vests": "vest",
    "bullets": "ammo", "rounds": "ammo",
    "cracker": "safecracker", "safecrackers": "safecracker",
    "pmcs": "pmc",
}


def _canonical_kind(kind: Any) -> str:
    raw = str(kind or "").strip().lower().replace("-", "_")
    return _KIND_ALIASES.get(raw, raw)


def _capped(amount: int, cap: Any) -> int:
    """Apply a tenant ceiling; cap <= 0 means uncapped."""
    ceiling = int(cap or 0)
    return min(int(amount), ceiling) if ceiling > 0 else int(amount)



def _empty_combat() -> dict[str, Any]:
    return {"cfg": {}, "members": {}, "bosses": {}, "rings": {},
            "threats": {}, "counters": {}, "name_history": [],
            "history": []}


def _profile() -> dict[str, Any]:
    return {
        "hp": 100.0, "hp_at": 0.0, "downed_until": 0.0,
        # welcome kit: playable on first tap, no dead end
        "ammo": {"standard": 5, "ap": 0, "incendiary": 0},
        "vest": None, "bodyguards": [], "mercenaries": [],
        "pmc": None, "safecracker": None,
        "troops": {"atk": 0, "def": 0},
        "defense": {"stance": "balanced", "armed": False,
                    "armed_at": 0.0},
        "protected_until": 0.0, "revenge_on": "",
        "stats": {"boss_damage": 0, "boss_kills": 0, "mvp": 0,
                  "clash_wins": 0, "clash_losses": 0,
                  "ring_busts": 0, "defense_wins": 0,
                  "defense_losses": 0, "troops_lost": 0,
                  "earned": 0},
    }


class CombatDepartment:
    """Boss raids + contracts + clashes + ring busts + heist
    defence, composed over one :class:`Arena`."""

    def __init__(self, arena: Arena):
        self.arena = arena

    # ── state plumbing ───────────────────────────────────────────
    def _combat(self, state: dict[str, Any]) -> dict[str, Any]:
        combat = state.setdefault("combat", _empty_combat())
        for key, default in _empty_combat().items():
            combat.setdefault(key, copy.deepcopy(default))
        return combat

    def _cfg(self, combat: dict[str, Any]) -> dict[str, Any]:
        cfg = dict(_DEFAULT_CFG)
        cfg.update(combat.get("cfg") or {})
        return cfg

    def _member(self, state, combat, member, now):
        key, record = self.arena._member(state, member)
        profile = combat["members"].setdefault(key, _profile())
        for field_name, default in _profile().items():
            profile.setdefault(field_name, copy.deepcopy(default))
        self._refresh(profile, now)
        return key, record, profile

    def _refresh(self, profile: dict[str, Any], now: float) -> None:
        """HP regen + expired-contract pruning (lazy, on touch)."""
        last = float(profile.get("hp_at") or 0)
        if last and now > last:
            profile["hp"] = min(
                100.0, float(profile.get("hp") or 0)
                + 10.0 * (now - last) / 3600.0)
        profile["hp_at"] = now
        for kind in ("bodyguards", "mercenaries"):
            profile[kind] = [
                p for p in profile.get(kind) or []
                if float(p.get("until") or 0) > now
                and float(p.get("hp") or 0) > 0]
        for kind in ("pmc", "safecracker"):
            held = profile.get(kind)
            if held and float(held.get("until") or 0) <= now:
                profile[kind] = None
        if profile.get("vest"):
            self._sync_vest(profile)

    @staticmethod
    def _vest_pools(vest: dict[str, Any] | None) -> dict[int, int]:
        """Charges by the tier they were BOUGHT at.  Legacy vests
        (single tier/charges, no pools) migrate as that tier.
        Pooling is what stops the upgrade exploit: cheap tier-1
        charges never become tier-3 absorb because one tier-3
        vest was bought on top."""
        if not vest:
            return {}
        pools: dict[int, int] = {}
        raw = vest.get("pools")
        if isinstance(raw, dict) and raw:
            for tier, charges in raw.items():
                try:
                    tier_i, charges_i = int(tier), int(charges)
                except (TypeError, ValueError):
                    continue
                if tier_i in CONTRACT_CATALOG["vest"] \
                        and charges_i > 0:
                    pools[tier_i] = pools.get(tier_i, 0) + charges_i
        elif int(vest.get("charges") or 0) > 0:
            tier_i = int(vest.get("tier") or 1)
            if tier_i not in CONTRACT_CATALOG["vest"]:
                tier_i = 1
            pools[tier_i] = int(vest["charges"])
        # stacking cap also trims legacy over-stacks, cheapest
        # (lowest-absorb) charges first
        excess = sum(pools.values()) - _VEST_CHARGE_CAP
        for tier_i in sorted(pools):
            if excess <= 0:
                break
            cut = min(pools[tier_i], excess)
            pools[tier_i] -= cut
            excess -= cut
            if pools[tier_i] <= 0:
                del pools[tier_i]
        return pools

    def _sync_vest(self, profile: dict[str, Any]) -> None:
        """Rewrite profile["vest"] from its pools: total charges,
        top live tier/absorb for display, pools for settlement.
        No charges left = no vest."""
        pools = self._vest_pools(profile.get("vest"))
        if not pools:
            profile["vest"] = None
            return
        top = max(pools)
        profile["vest"] = {
            "tier": top,
            "charges": sum(pools.values()),
            "absorb_pct": CONTRACT_CATALOG["vest"][top][
                "absorb_pct"],
            "pools": {str(t): pools[t] for t in sorted(pools)},
        }

    def _fresh_name(self, combat, tenant, seed, locale, kind):
        """Seeded name, novel against this tenant's history."""
        history = combat.setdefault("name_history", [])
        seen = set(history)
        for attempt in range(24):
            rng = seeded_rng(tenant, "combat-name", kind, seed,
                             attempt)
            name = generate_name(rng, locale, kind)
            if name not in seen:
                history.append(name)
                combat["name_history"] = history[-400:]
                return name
        name = generate_name(
            seeded_rng(tenant, kind, seed, uuid.uuid4().hex),
            locale, kind)
        history.append(name)
        combat["name_history"] = history[-400:]
        return name

    def _counter(self, combat, name: str) -> int:
        counters = combat.setdefault("counters", {})
        counters[name] = int(counters.get(name) or 0) + 1
        return counters[name]

    def _market(self, tenant, cfg, combat_cfg, now):
        """Daily seeded contract market: price drift + the firms
        on offer today.  Same tenant+day = same market."""
        day = local_date(cfg["timezone"], now)
        rng = seeded_rng(tenant, "combat-market", day)
        drift = {kind: round(rng.uniform(0.85, 1.25), 3)
                 for kind in CONTRACT_CATALOG}
        firms = [generate_name(rng, cfg.get("locale", "en"),
                               "firm") for _ in range(3)]
        return {"day": day, "drift": drift, "firms": firms,
                "price_scale": float(combat_cfg["price_scale"])}

    def _price(self, market, kind, tier, qty=1, days=1):
        base = CONTRACT_CATALOG[kind][tier]["price"]
        per_day = kind in ("bodyguard", "mercenary", "pmc",
                           "safecracker")
        total = base * market["drift"][kind] \
            * market["price_scale"] * qty
        if per_day:
            total *= days
        return max(1, int(round(total)))

    # ── power / damage / losses ──────────────────────────────────
    def _personnel_power(self, profile, kind):
        return sum(float(p.get("skill") or 0)
                   * (0.7 + 0.3 * float(p.get("morale") or 50)
                      / 100.0)
                   for p in profile.get(kind) or [])

    def attack_power(self, profile, committed=None) -> float:
        troops = int(profile["troops"].get("atk") or 0)
        if committed is not None:
            troops = min(troops, max(0, int(committed)))
        power = 20.0 + math.sqrt(troops) * 14.0 \
            + self._personnel_power(profile, "mercenaries")
        pmc = profile.get("pmc")
        if pmc:
            power = power * float(pmc.get("mult") or 1.0) \
                + math.sqrt(int(pmc.get("troops") or 0)) * 10.0
        return round(power, 2)

    def defense_power(self, profile, *, stance=True) -> float:
        troops = int(profile["troops"].get("def") or 0)
        power = 20.0 + math.sqrt(troops) * 14.0 \
            + self._personnel_power(profile, "bodyguards")
        pmc = profile.get("pmc")
        if pmc:
            power = power * float(pmc.get("mult") or 1.0) \
                + math.sqrt(int(pmc.get("troops") or 0)) * 10.0
        if stance and (profile.get("defense") or {}).get("armed"):
            name = profile["defense"].get("stance", "balanced")
            power *= _STANCES.get(name, _STANCES["balanced"])[
                "def_mult"]
        return round(power, 2)

    def _absorb(self, profile, damage, rng):
        """Vest charges first, then a bodyguard steps in, then
        HP.  Returns the loss breakdown; mutates the profile."""
        damage = max(0.0, float(damage))
        out = {"incoming": round(damage, 1), "vest_absorbed": 0.0,
               "bodyguard_absorbed": 0.0, "bodyguard_down": "",
               "hp_lost": 0.0, "downed": False}
        if profile.get("vest"):
            self._sync_vest(profile)
        vest = profile.get("vest")
        if vest and damage > 0 and int(vest["charges"]) > 0:
            # best plate first, at the absorb that charge was
            # bought with — never a pooled/upgraded rate
            pools = self._vest_pools(vest)
            tier_used = max(pools)
            absorb_pct = CONTRACT_CATALOG["vest"][tier_used][
                "absorb_pct"]
            absorbed = damage * float(absorb_pct) / 100.0
            pools[tier_used] -= 1
            if pools[tier_used] <= 0:
                del pools[tier_used]
            vest["pools"] = {str(t): pools[t]
                             for t in sorted(pools)}
            vest["charges"] = sum(pools.values())
            self._sync_vest(profile)
            out["vest_absorbed"] = round(absorbed, 1)
            out["vest_tier_used"] = tier_used
            out["vest_absorb_pct"] = absorb_pct
            out["vest_charges_left"] = sum(pools.values())
            damage -= absorbed
        guards = profile.get("bodyguards") or []
        if guards and damage > 0:
            guard = max(guards,
                        key=lambda p: float(p.get("skill") or 0))
            taken = min(float(guard["hp"]), damage * 0.7)
            guard["hp"] = round(float(guard["hp"]) - taken, 1)
            guard["morale"] = max(
                0, int(guard.get("morale") or 50) - 4)
            out["bodyguard_absorbed"] = round(taken, 1)
            damage -= taken
            if guard["hp"] <= 0:
                out["bodyguard_down"] = guard.get("name", "")
                profile["bodyguards"] = [
                    p for p in guards if p is not guard]
        if damage > 0:
            profile["hp"] = max(
                0.0, float(profile.get("hp") or 0) - damage)
            out["hp_lost"] = round(damage, 1)
            if profile["hp"] <= 0:
                out["downed"] = True
        out["hp_left"] = round(float(profile.get("hp") or 0), 1)
        return out

    def _troop_losses(self, profile, side, intensity, rng):
        """Casualties scale with intensity (0..1) and force size;
        small forces can lose nobody, big ones bleed.  PMC troops
        are the firm's problem, not permanent losses."""
        held = int(profile["troops"].get(side) or 0)
        if held <= 0 or intensity <= 0:
            return 0
        expected = held * min(0.45, intensity * 0.35) \
            * rng.uniform(0.4, 1.3)
        lost = min(held, int(round(expected)))
        if lost:
            profile["troops"][side] = held - lost
            profile["stats"]["troops_lost"] += lost
        return lost

    def _personnel_morale(self, profile, kind, delta):
        for person in profile.get(kind) or []:
            person["morale"] = max(
                0, min(100, int(person.get("morale") or 50)
                       + delta))

    def _spend_ammo(self, profile, ammo_type, rounds):
        ammo = profile.setdefault("ammo", {})
        if ammo_type not in ("standard", "ap", "incendiary"):
            raise _Refuse("unknown_ammo", ammo_type=ammo_type,
                          types=["standard", "ap", "incendiary"])
        if int(ammo.get(ammo_type) or 0) < rounds:
            raise _Refuse(
                "no_ammo", ammo_type=ammo_type,
                have=int(ammo.get(ammo_type) or 0), need=rounds,
                detail="buy an ammo contract first")
        ammo[ammo_type] = int(ammo[ammo_type]) - rounds
        mult = {"standard": 1.0, "ap": 1.35,
                "incendiary": 1.7}[ammo_type]
        return mult

    def _require_standing(self, profile, now):
        if float(profile.get("downed_until") or 0) > now:
            raise _Refuse(
                "downed",
                downed_until=float(profile["downed_until"]),
                detail="you are down; HP regenerates, or wait "
                       "out the timer")
        if float(profile.get("hp") or 0) <= 5:
            raise _Refuse("too_hurt", hp=profile.get("hp"),
                          detail="HP too low; it regenerates "
                                 "10/hour")

    def _history(self, combat, kind, detail, now):
        combat.setdefault("history", []).append(
            {"kind": kind, "detail": str(detail)[:240],
             "at": now})
        combat["history"] = combat["history"][-200:]

    def _prune(self, combat, now):
        for store in ("bosses", "rings", "threats"):
            items = combat.get(store) or {}
            settled = [k for k, v in items.items()
                       if v.get("status") not in
                       ("active", "pending", "open")]
            for key in settled[:-40]:
                items.pop(key, None)

    # ── config / catalogue / status (reads + admin) ──────────────
    def configure(self, tenant, actor, role, patch, *,
                  now=None, op_id=""):
        """Tenant-admin combat tuning (the room's own principals
        only — same law as arena config)."""
        def fn(state, cfg, moment, base_op):
            self.arena._require_admin(tenant, actor, role)
            combat = self._combat(state)
            clean = {}
            for key, value in (patch or {}).items():
                if key not in _DEFAULT_CFG:
                    raise _Refuse("unknown_combat_config",
                                  key=key,
                                  keys=sorted(_DEFAULT_CFG))
                if key == "enabled":
                    clean[key] = bool(value)
                elif key == "boss_max_team":
                    clean[key] = max(1, min(50, int(value)))
                elif key in ("clash_loot_cap", "crack_cap"):
                    # sparks per settlement; 0 lifts the ceiling
                    cap = int(value)
                    if not 0 <= cap <= 10_000_000:
                        raise _Refuse("bad_combat_config",
                                      key=key, value=value)
                    clean[key] = cap
                else:
                    number = float(value)
                    if not 0 < number <= 100:
                        raise _Refuse("bad_combat_config",
                                      key=key, value=value)
                    clean[key] = number
            combat["cfg"].update(clean)
            self.arena._audit(state, "combat_configure", actor,
                              f"keys={sorted(clean)}", moment)
            return {"ok": True, "combat_config": self._cfg(combat)}
        return self.arena._run(tenant, op_id, now, fn)

    def catalog(self, tenant, *, now=None):
        def fn(state, cfg, moment):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            market = self._market(tenant, cfg, ccfg, moment)
            offers = {}
            for kind, tiers in CONTRACT_CATALOG.items():
                offers[kind] = [
                    {"tier": tier, **spec,
                     "price_today": self._price(market, kind,
                                                 tier)}
                    for tier, spec in sorted(tiers.items())]
            world = (cfg.get("theme") or {}).get(
                "world_name", "The Arena")
            return {"ok": True, "market": market, "offers": offers,
                    "title": f"🛡️ {world} Armoury",
                    "world": world,
                    "troop_price": dict(_TROOP_PRICE),
                    "troop_price_today": {
                        side: max(1, int(round(
                            price * market["drift"]["mercenary"]
                            * market["price_scale"])))
                        for side, price in _TROOP_PRICE.items()},
                    "caps": self._caps(ccfg),
                    "stances": sorted(_STANCES),
                    "currency": cfg["currency"]}
        return self.arena._read(tenant, now, fn)

    @staticmethod
    def _caps(ccfg: dict[str, Any]) -> dict[str, Any]:
        return {
            "vest_charges": _VEST_CHARGE_CAP,
            "ammo_per_type": _AMMO_CAP_PER_TYPE,
            "troops_per_side": _TROOP_MAX,
            "clash_loot_cap": int(ccfg.get("clash_loot_cap") or 0),
            "crack_cap": int(ccfg.get("crack_cap") or 0),
        }

    def _expiry(self, profile, now):
        """Every timed contract the member holds, soonest first,
        with seconds/days left — the armoury/loadout expiry read.
        Vest/ammo are charge/round stock, not timed, so they ride
        as stock entries with their caps."""
        entries = []
        for kind in ("bodyguards", "mercenaries"):
            for person in profile.get(kind) or []:
                until = float(person.get("until") or 0)
                entries.append({
                    "kind": kind[:-1], "name": person.get("name"),
                    "tier": person.get("tier"), "until": until,
                    "seconds_left": max(0, int(until - now)),
                    "days_left": round(
                        max(0.0, until - now) / 86400, 2)})
        for kind in ("pmc", "safecracker"):
            held = profile.get(kind)
            if held:
                until = float(held.get("until") or 0)
                entries.append({
                    "kind": kind,
                    "name": held.get("firm") or held.get("name"),
                    "tier": held.get("tier",
                                     held.get("level")),
                    "until": until,
                    "seconds_left": max(0, int(until - now)),
                    "days_left": round(
                        max(0.0, until - now) / 86400, 2)})
        entries.sort(key=lambda e: e["until"])
        return entries

    def armoury(self, tenant, member, *, now=None):
        """The armoury read: today's prices for every contract
        tier + troops, the member's ATK/DEF and full loadout,
        contract expiry, vest/ammo stock and every cap that
        binds a purchase or a loot settlement.  Pure read."""
        def fn(state, cfg, moment):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            key, _record, profile = self._member(
                state, combat, member, moment)
            market = self._market(tenant, cfg, ccfg, moment)
            offers = {}
            for kind, tiers in CONTRACT_CATALOG.items():
                unit = ("per_day" if kind in (
                            "bodyguard", "mercenary", "pmc",
                            "safecracker")
                        else "per_pack" if kind == "ammo"
                        else "per_unit")
                offers[kind] = [
                    {"tier": tier, **spec, "unit": unit,
                     "price_today": self._price(market, kind,
                                                 tier)}
                    for tier, spec in sorted(tiers.items())]
            world = (cfg.get("theme") or {}).get(
                "world_name", "The Arena")
            loadout = self._loadout(profile, moment)
            ammo = dict(profile.get("ammo") or {})
            return {
                "ok": True, "member": key,
                "title": f"🛡️ {world} Armoury", "world": world,
                "currency": cfg["currency"], "market": market,
                "offers": offers,
                "troop_price": dict(_TROOP_PRICE),
                "troop_price_today": {
                    side: max(1, int(round(
                        price * market["drift"]["mercenary"]
                        * market["price_scale"])))
                    for side, price in _TROOP_PRICE.items()},
                "attack_power": loadout["attack_power"],
                "defense_power": loadout["defense_power"],
                "atk": loadout["attack_power"],
                "def": loadout["defense_power"],
                "loadout": loadout,
                "expiry": self._expiry(profile, moment),
                "vest_stock": {
                    "vest": copy.deepcopy(profile.get("vest")),
                    "charges": int((profile.get("vest") or {})
                                   .get("charges") or 0),
                    "cap": _VEST_CHARGE_CAP},
                "ammo_stock": {
                    "ammo": ammo, "cap_per_type":
                    _AMMO_CAP_PER_TYPE,
                    "room": {t: max(0, _AMMO_CAP_PER_TYPE
                                    - int(ammo.get(t) or 0))
                             for t in ("standard", "ap",
                                       "incendiary")}},
                "caps": self._caps(ccfg),
                "combat_config": ccfg,
                "stances": sorted(_STANCES),
            }
        return self.arena._read(tenant, now, fn)

    #: Spelling alias; Devon surface name stays "armoury".
    def armory(self, tenant, member, *, now=None):
        return self.armoury(tenant, member, now=now)

    def _loadout(self, profile, now):
        return {
            "hp": round(float(profile.get("hp") or 0), 1),
            "downed_until": float(profile.get("downed_until")
                                  or 0),
            "ammo": dict(profile.get("ammo") or {}),
            "vest": copy.deepcopy(profile.get("vest")),
            "bodyguards": copy.deepcopy(
                profile.get("bodyguards") or []),
            "mercenaries": copy.deepcopy(
                profile.get("mercenaries") or []),
            "pmc": copy.deepcopy(profile.get("pmc")),
            "safecracker": copy.deepcopy(
                profile.get("safecracker")),
            "troops": dict(profile.get("troops") or {}),
            "defense": dict(profile.get("defense") or {}),
            "attack_power": self.attack_power(profile),
            "defense_power": self.defense_power(profile),
            "expiry": self._expiry(profile, now),
            "stats": dict(profile.get("stats") or {}),
        }

    def _active(self, combat, store):
        for item in (combat.get(store) or {}).values():
            if item.get("status") in ("active", "open"):
                return item
        return None

    def status(self, tenant, member, *, now=None):
        def fn(state, cfg, moment):
            combat = self._combat(state)
            key, _record, profile = self._member(
                state, combat, member, moment)
            boss = self._active(combat, "bosses")
            ring = self._active(combat, "rings")
            threats = [t for t in
                       (combat.get("threats") or {}).values()
                       if t.get("status") == "pending"
                       and t.get("defender") == key]
            return {
                "ok": True, "member": key,
                "world": cfg["theme"]["world_name"],
                "loadout": self._loadout(profile, moment),
                "boss": self._boss_view(boss, moment)
                        if boss else None,
                "ring": self._ring_view(ring, moment)
                        if ring else None,
                "threats": [self._threat_view(t) for t in threats],
                "history": list(combat.get("history") or [])[-10:],
            }
        return self.arena._read(tenant, now, fn)

    # ── contracts: bodyguard / mercenary / vest / ammo / PMC /
    #    safecracker, plus troop recruitment ─────────────────────
    def buy_contract(self, tenant, member, kind, tier=1, *,
                     qty=1, days=7, now=None, op_id=""):
        """Hire/buy one contract at today's seeded market price.
        Personnel and firms are generated named individuals;
        re-hiring extends/replaces sensibly, never silently."""
        kind = _canonical_kind(kind)
        tier = int(tier)
        qty = max(1, min(20, int(qty)))
        days = max(1, min(30, int(days)))
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            if not ccfg["enabled"]:
                raise _Refuse("combat_disabled")
            if kind not in CONTRACT_CATALOG:
                raise _Refuse("unknown_contract", kind=kind,
                              kinds=sorted(CONTRACT_CATALOG))
            if tier not in CONTRACT_CATALOG[kind]:
                raise _Refuse("unknown_tier", kind=kind, tier=tier,
                              tiers=sorted(
                                  CONTRACT_CATALOG[kind]))
            key, record, profile = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            market = self._market(tenant, cfg, ccfg, moment)
            # PMC/safecracker rehire keeps the held tier/level
            # (never downgrades), so it is PRICED at that kept
            # tier too — asking for tier 1 while a live tier-2
            # firm/cracker extends must not buy tier-2 cover
            # at the tier-1 rate.  Expired contracts were
            # pruned by _refresh, so a fresh hire prices at
            # the requested tier.
            price_tier = tier
            if kind in ("pmc", "safecracker"):
                held = profile.get(kind)
                if held:
                    kept = int(held.get(
                        "tier" if kind == "pmc" else "level")
                        or 0)
                    price_tier = max(
                        tier, min(kept,
                                  max(CONTRACT_CATALOG[kind])))
            price = self._price(market, kind, price_tier,
                                qty, days)
            spec = CONTRACT_CATALOG[kind][tier]
            if kind == "vest":
                held = int((profile.get("vest") or {})
                           .get("charges") or 0)
                adding = int(spec["charges"]) * qty
                if held + adding > _VEST_CHARGE_CAP:
                    raise _Refuse(
                        "vest_cap", held=held, adding=adding,
                        max=_VEST_CHARGE_CAP,
                        detail="vest charge cap; spend charges "
                               "before stacking more")
            if kind == "ammo":
                held = int((profile.get("ammo") or {}).get(
                    spec["ammo_type"]) or 0)
                adding = int(spec["rounds"]) * qty
                if held + adding > _AMMO_CAP_PER_TYPE:
                    raise _Refuse(
                        "ammo_cap", ammo_type=spec["ammo_type"],
                        held=held, adding=adding,
                        max=_AMMO_CAP_PER_TYPE,
                        detail="ammo cap per type reached")
            if price > self.arena._wallet(tenant, key):
                raise _Refuse("funds", price=price,
                              wallet=self.arena._wallet(
                                  tenant, key))
            self.arena._debit_house(
                tenant, key, record, price, moment,
                base_op + f":contract:{kind}", dirty_first=False,
                clean_only=True)
            locale = cfg.get("locale", "en")
            bought: dict[str, Any] = {
                "kind": kind, "tier": price_tier,
                "requested_tier": tier, "price": price}
            if kind in ("bodyguard", "mercenary"):
                store = "bodyguards" if kind == "bodyguard" \
                    else "mercenaries"
                people = []
                for _ in range(qty):
                    n = self._counter(combat, kind)
                    rng = seeded_rng(tenant, kind, n, base_op)
                    person = {
                        "name": self._fresh_name(
                            combat, tenant, f"{kind}-{n}",
                            locale, "person"),
                        "tier": tier,
                        "skill": int(spec["skill"]
                                     * rng.uniform(0.85, 1.2)),
                        "hp": float(spec["hp"]),
                        "max_hp": float(spec["hp"]),
                        "morale": rng.randint(45, 80),
                        "hired_at": moment,
                        "until": moment + days * 86400,
                    }
                    profile[store].append(person)
                    people.append(copy.deepcopy(person))
                bought["people"] = people
            elif kind == "vest":
                # charges pool at the tier bought; a later tier
                # never upgrades earlier charges (no exploit)
                pools = self._vest_pools(profile.get("vest"))
                pools[tier] = pools.get(tier, 0) \
                    + int(spec["charges"]) * qty
                profile["vest"] = {
                    "pools": {str(t): pools[t]
                              for t in sorted(pools)}}
                self._sync_vest(profile)
                bought["vest"] = copy.deepcopy(profile["vest"])
            elif kind == "ammo":
                ammo_type = spec["ammo_type"]
                profile["ammo"][ammo_type] = int(
                    profile["ammo"].get(ammo_type) or 0) \
                    + int(spec["rounds"]) * qty
                bought["ammo"] = dict(profile["ammo"])
                bought["ammo_type"] = ammo_type
            elif kind == "pmc":
                held = profile.get("pmc")
                if held:
                    # rehire EXTENDS the live contract: same
                    # firm, remaining days kept, tier only ever
                    # upgrades — never a silent reset/replace
                    firm = held.get("firm")
                    tier_out = max(int(held.get("tier") or 0),
                                   tier)
                    spec_out = CONTRACT_CATALOG["pmc"][tier_out]
                    base_until = max(
                        moment, float(held.get("until") or 0))
                else:
                    n = self._counter(combat, "pmc")
                    firm = self._fresh_name(
                        combat, tenant, f"pmc-{n}", locale, "firm")
                    tier_out, spec_out = tier, spec
                    base_until = moment
                profile["pmc"] = {
                    "firm": firm, "tier": tier_out,
                    "mult": spec_out["mult"],
                    "troops": spec_out["troops"],
                    "until": base_until + days * 86400}
                bought["pmc"] = copy.deepcopy(profile["pmc"])
                bought["rehired"] = bool(held)
                bought["extended_days"] = days if held else 0
            elif kind == "safecracker":
                held = profile.get("safecracker")
                if held:
                    # rehire extends the same cracker: name, xp
                    # and remaining days survive; level upgrades
                    name = held.get("name")
                    base_until = max(
                        moment, float(held.get("until") or 0))
                else:
                    n = self._counter(combat, "safecracker")
                    name = self._fresh_name(
                        combat, tenant, f"safecracker-{n}",
                        locale, "person")
                    base_until = moment
                profile["safecracker"] = {
                    "name": name,
                    "level": max(
                        int((held or {}).get("level") or 0),
                        int(spec["level"])),
                    "xp": int((held or {}).get("xp") or 0),
                    "until": base_until + days * 86400}
                bought["safecracker"] = copy.deepcopy(
                    profile["safecracker"])
                bought["rehired"] = bool(held)
                bought["extended_days"] = days if held else 0
            self.arena._audit(
                state, "combat_contract", key,
                f"kind={kind} tier={price_tier} "
                f"requested_tier={tier} qty={qty} days={days} "
                f"price={price}", moment)
            return {"ok": True, **bought, "market_day":
                    market["day"],
                    "loadout": self._loadout(profile, moment),
                    "wallet": self.arena._wallet(tenant, key)}
        return self.arena._run(tenant, op_id, now, fn)

    def recruit_troops(self, tenant, member, side, count, *,
                       now=None, op_id=""):
        """Recruit attack/defence troops (permanent until lost in
        battle; PMC troops are separate and temporary)."""
        side = str(side or "").strip().lower()
        side = {"attack": "atk", "defense": "def",
                "defence": "def"}.get(side, side)
        count = int(count)
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            if side not in _TROOP_PRICE:
                raise _Refuse("unknown_troop_side", side=side,
                              sides=sorted(_TROOP_PRICE))
            if count <= 0:
                raise _Refuse("bad_count", count=count)
            key, record, profile = self._member(
                state, combat, member, moment)
            held = int(profile["troops"].get(side) or 0)
            if held + count > _TROOP_MAX:
                raise _Refuse("troop_cap", side=side, held=held,
                              max=_TROOP_MAX)
            market = self._market(tenant, cfg,
                                  self._cfg(combat), moment)
            price = max(1, int(round(
                _TROOP_PRICE[side] * count
                * market["drift"]["mercenary"]
                * market["price_scale"])))
            if price > self.arena._wallet(tenant, key):
                raise _Refuse("funds", price=price,
                              wallet=self.arena._wallet(
                                  tenant, key))
            self.arena._debit_house(
                tenant, key, record, price, moment,
                base_op + f":troops:{side}", dirty_first=False,
                clean_only=True)
            profile["troops"][side] = held + count
            self.arena._audit(state, "combat_recruit", key,
                              f"side={side} count={count} "
                              f"price={price}", moment)
            return {"ok": True, "side": side, "recruited": count,
                    "price": price,
                    "troops": dict(profile["troops"]),
                    "attack_power": self.attack_power(profile),
                    "defense_power": self.defense_power(profile)}
        return self.arena._run(tenant, op_id, now, fn)

    # ── boss raids ───────────────────────────────────────────────
    def _boss_view(self, boss, now):
        if not boss:
            return None
        view = {k: copy.deepcopy(boss.get(k)) for k in
                ("id", "name", "kind", "tier", "affixes",
                 "weakness", "region", "status", "hp", "max_hp",
                 "bounty", "spawned_at", "expires_at", "phase",
                 "mvp", "killing_blow", "settled_at")}
        view["hp_pct"] = round(
            100.0 * float(boss.get("hp") or 0)
            / max(1.0, float(boss.get("max_hp") or 1)), 1)
        view["team"] = sorted((boss.get("team") or {}).keys())
        view["damage"] = dict(boss.get("damage") or {})
        view["seconds_left"] = max(
            0, int(float(boss.get("expires_at") or 0) - now)) \
            if boss.get("status") == "active" else 0
        return view

    def _create_boss(self, tenant, state, combat, cfg, tier,
                     seed_material, moment, spawned_by):
        """Generate + register one boss.  Shared by member
        scouting and the tick's pressure spawn (spawned_by=
        "system" — no fake member record is created for it)."""
        ccfg = self._cfg(combat)
        n = self._counter(combat, "boss")
        seed_material = seed_material or f"boss-{n}"
        rng = seeded_rng(tenant, "boss", seed_material, tier)
        locale = cfg.get("locale", "en")
        name = self._fresh_name(combat, tenant,
                                seed_material, locale, "boss")
        members = max(1, len(state.get("members") or {}))
        max_hp = int(round(
            650 * (tier ** 1.55)
            * (1 + min(2.0, members * 0.04))
            * rng.uniform(0.85, 1.2)
            * float(ccfg["boss_hp_scale"])))
        bounty = int(round(
            max_hp * rng.uniform(0.75, 1.05)
            * float(ccfg["boss_bounty_scale"])))
        boss_id = "boss-" + hashlib.sha256(
            f"{tenant}|{seed_material}|{n}".encode()
        ).hexdigest()[:10]
        boss = {
            "id": boss_id, "name": name,
            "kind": rng.choice(_BOSS_KINDS), "tier": tier,
            "affixes": rng.sample(
                _AFFIXES, k=min(3, 1 + tier // 2)),
            "weakness": rng.choice(_WEAKNESSES),
            "region": rng.choice(cfg["regions"]),
            "status": "active", "hp": float(max_hp),
            "max_hp": float(max_hp), "bounty": bounty,
            "team": {}, "damage": {}, "strikes": 0,
            "phase": 1, "spawned_by": spawned_by,
            "spawned_at": moment,
            "expires_at": moment
            + float(ccfg["boss_hours"]) * 3600,
            "seed": str(seed_material),
        }
        combat["bosses"][boss_id] = boss
        self._prune(combat, moment)
        self._history(combat, "boss_spawn",
                      f"{name} tier={tier} hp={max_hp} "
                      f"bounty={bounty}", moment)
        return boss

    def _boss_notify(self, cfg, boss):
        return self.arena._notify(
            "group", "arena_combat_boss",
            f"👹 {boss['name']} ({boss['kind']}) has taken "
            f"{boss['region']}! HP {int(boss['max_hp'])}, bounty "
            f"{format_money(cfg, boss['bounty'])}. Weak to "
            f"{boss['weakness']} strikes. Join the "
            f"raid team and strike together.",
            f"arena:combat_boss:{boss['id']}")

    def spawn_boss(self, tenant, member, tier=1, *, seed="",
                   now=None, op_id=""):
        """Scout a generated boss into the tenant.  One active
        boss per room; HP/bounty scale with tier and the room's
        real member count; name/affixes/weakness are seeded and
        novel in this tenant."""
        tier = int(tier)
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            if not ccfg["enabled"]:
                raise _Refuse("combat_disabled")
            if not 1 <= tier <= 5:
                raise _Refuse("bad_tier", tier=tier,
                              detail="boss tier 1..5")
            key, record, _profile_ = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            active = self._active(combat, "bosses")
            if active:
                if float(active["expires_at"]) > moment:
                    raise _Refuse(
                        "boss_active", boss=self._boss_view(
                            active, moment))
                self._expire_boss(state, combat, cfg, active,
                                  moment)
            boss = self._create_boss(
                tenant, state, combat, cfg, tier, seed, moment,
                key)
            self.arena._audit(state, "combat_boss_spawn", key,
                              f"boss={boss['id']} tier={tier}",
                              moment)
            return {"ok": True,
                    "boss": self._boss_view(boss, moment),
                    "notify": [self._boss_notify(cfg, boss)]}
        return self.arena._run(tenant, op_id, now, fn)

    def _get_boss(self, combat, boss_id, moment):
        boss = None
        if boss_id:
            boss = (combat.get("bosses") or {}).get(str(boss_id))
        else:
            boss = self._active(combat, "bosses")
        if not boss:
            raise _Refuse("no_boss", boss=boss_id,
                          detail="scout a boss first")
        if boss.get("status") != "active":
            raise _Refuse("boss_closed", boss=boss["id"],
                          status=boss.get("status"))
        if float(boss["expires_at"]) <= moment:
            raise _Refuse("boss_escaped", boss=boss["id"],
                          detail="the boss escaped; scout "
                                 "another")
        return boss

    def join_boss(self, tenant, member, boss_id="", *,
                  now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, record, profile = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            self._require_standing(profile, moment)
            boss = self._get_boss(combat, boss_id, moment)
            team = boss.setdefault("team", {})
            if key not in team:
                if len(team) >= int(
                        self._cfg(combat)["boss_max_team"]):
                    raise _Refuse("team_full", boss=boss["id"],
                                  max=len(team))
                team[key] = {"joined_at": moment, "strikes": 0}
                boss.setdefault("damage", {}).setdefault(key, 0)
            return {"ok": True,
                    "boss": self._boss_view(boss, moment),
                    "team_size": len(team)}
        return self.arena._run(tenant, op_id, now, fn)

    def leave_boss(self, tenant, member, boss_id="", *,
                   now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, _r, _p = self._member(state, combat, member,
                                       moment)
            boss = self._get_boss(combat, boss_id, moment)
            # damage already dealt still earns its share; leaving
            # only stops further strikes
            boss.get("team", {}).pop(key, None)
            return {"ok": True,
                    "boss": self._boss_view(boss, moment)}
        return self.arena._run(tenant, op_id, now, fn)

    def strike_boss(self, tenant, member, boss_id="", *,
                    style="standard", ammo_type="standard",
                    rng=None, now=None, op_id=""):
        """One team strike: consumes ammo, damage from attack
        power + mercenaries + style vs the boss's weakness, boss
        counterattacks through vest/bodyguard/HP, phases enrage
        as HP falls, and the killing strike settles the bounty
        damage-weighted with an MVP bonus — exactly once."""
        style = str(style or "standard").strip().lower()
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, record, profile = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            self._require_standing(profile, moment)
            boss = self._get_boss(combat, boss_id, moment)
            if key not in (boss.get("team") or {}):
                raise _Refuse("not_on_team", boss=boss["id"],
                              detail="join the raid team first")
            if style not in ("standard", "heavy", "precise",
                             "support"):
                raise _Refuse("unknown_style", style=style,
                              styles=["standard", "heavy",
                                      "precise", "support"])
            roll = rng or seeded_rng(
                tenant, "boss-strike", boss["id"], base_op)
            rounds = 2 if style == "heavy" else 1
            ammo_mult = self._spend_ammo(profile, ammo_type,
                                         rounds)
            team = boss["team"]
            synergy = 1.0 + min(0.3, 0.04 * (len(team) - 1))
            style_mult = {"standard": 1.0, "heavy": 1.55,
                          "precise": 1.15, "support": 0.45}[style]
            weak_mult = 1.4 if style == boss.get("weakness") \
                else 1.0
            crit = style == "precise" and roll.random() < 0.3
            damage = (28 + self.attack_power(profile) * 0.55) \
                * style_mult * ammo_mult * synergy * weak_mult \
                * roll.uniform(0.8, 1.25)
            if crit:
                damage *= 1.8
            damage = max(1, int(round(damage)))
            dealt = min(damage, int(math.ceil(boss["hp"])))
            boss["hp"] = max(0.0, float(boss["hp"]) - dealt)
            boss["damage"][key] = int(
                boss["damage"].get(key) or 0) + dealt
            boss["strikes"] = int(boss.get("strikes") or 0) + 1
            team[key]["strikes"] = int(
                team[key].get("strikes") or 0) + 1
            profile["stats"]["boss_damage"] += dealt
            # living phases: enrage at 60% / 30% HP
            pct = boss["hp"] / max(1.0, boss["max_hp"])
            phase = 3 if pct <= 0.3 else 2 if pct <= 0.6 else 1
            enraged = phase > int(boss.get("phase") or 1)
            boss["phase"] = phase
            healed = {}
            if style == "support":
                for mate in team:
                    _k, _r, mp = self._member(state, combat, mate,
                                              moment)
                    before = float(mp.get("hp") or 0)
                    mp["hp"] = min(100.0, before + 14)
                    if mp["hp"] > before:
                        healed[mate] = round(mp["hp"] - before, 1)
            losses = None
            if boss["hp"] > 0:
                counter_chance = 0.35 + 0.15 * (phase - 1) \
                    + (0.2 if style == "heavy" else 0)
                if roll.random() < counter_chance:
                    counter = (10 + boss["tier"] * 7
                               + phase * 5) \
                        * roll.uniform(0.7, 1.3)
                    losses = self._absorb(profile, counter, roll)
                    if losses["downed"]:
                        profile["downed_until"] = moment + 1800
                        profile["hp"] = 20.0
            self.arena._score(state, key, record,
                              2 + dealt // 50)
            out = {"ok": True, "boss": self._boss_view(boss,
                                                       moment),
                   "damage": dealt, "crit": crit,
                   "weakness_hit": weak_mult > 1,
                   "style": style, "ammo_type": ammo_type,
                   "ammo_left": dict(profile["ammo"]),
                   "phase": phase, "enraged": enraged,
                   "healed": healed, "losses": losses,
                   "killed": boss["hp"] <= 0}
            if boss["hp"] <= 0:
                out.update(self._settle_boss(
                    tenant, state, combat, cfg, boss, key,
                    moment, base_op))
            self.arena._audit(
                state, "combat_boss_strike", key,
                f"boss={boss['id']} dmg={dealt} "
                f"hp={boss['hp']:.0f}", moment)
            return out
        return self.arena._run(tenant, op_id, now, fn)

    def _settle_boss(self, tenant, state, combat, cfg, boss,
                     killer, moment, base_op):
        """Bounty split: 85% damage-weighted, 15% MVP bonus
        (ties: earliest joiner), killing blow named.  Status
        transition first — settlement can never run twice."""
        if boss.get("status") != "active":
            return {"settled": False}
        boss["status"] = "defeated"
        boss["settled_at"] = moment
        boss["killing_blow"] = killer
        damage = {m: int(d) for m, d in
                  (boss.get("damage") or {}).items() if int(d) > 0}
        total = sum(damage.values()) or 1
        team = boss.get("team") or {}
        mvp = max(damage, key=lambda m: (
            damage[m],
            -float((team.get(m) or {}).get("joined_at") or 0))) \
            if damage else killer
        boss["mvp"] = mvp
        bounty = int(boss.get("bounty") or 0)
        mvp_bonus = int(bounty * 0.15)
        pool = bounty - mvp_bonus
        shares: dict[str, int] = {}
        for mate, dealt in damage.items():
            shares[mate] = pool * dealt // total
        shares[mvp] = shares.get(mvp, 0) + mvp_bonus
        # integer remainder to the MVP, never lost to rounding
        shares[mvp] += bounty - sum(shares.values())
        for mate, share in shares.items():
            if share <= 0:
                continue
            _k, mrec, mprof = self._member(state, combat, mate,
                                           moment)
            self.arena._credit_payout(
                tenant, mate, share,
                f"boss bounty: {boss['name']}", "arena:combat",
                moment, base_op + f":boss_bounty:{mate}")
            mprof["stats"]["earned"] += share
            mprof["stats"]["boss_kills"] += 1
            self._personnel_morale(mprof, "mercenaries", 6)
            self.arena._score(state, mate, mrec, 30)
        _k, _r, mvp_prof = self._member(state, combat, mvp, moment)
        mvp_prof["stats"]["mvp"] += 1
        self._history(combat, "boss_defeated",
                      f"{boss['name']} bounty={bounty} "
                      f"mvp={mvp}", moment)
        notify = [self.arena._notify(
            mate, "arena_combat_boss_down",
            f"🏆 {boss['name']} is down! Your bounty share: "
            f"{format_money(cfg, share)}"
            + (" — MVP! 👑" if mate == mvp else ""),
            f"arena:combat_boss_down:{boss['id']}:{mate}")
            for mate, share in shares.items()]
        return {"settled": True, "bounty": bounty,
                "shares": shares, "mvp": mvp,
                "mvp_bonus": mvp_bonus, "killing_blow": killer,
                "notify": notify}

    def _expire_boss(self, state, combat, cfg, boss, moment):
        if boss.get("status") != "active":
            return None
        boss["status"] = "escaped"
        boss["settled_at"] = moment
        self._history(combat, "boss_escaped",
                      f"{boss['name']} escaped at "
                      f"{boss['hp']:.0f} HP", moment)
        return self.arena._notify(
            "group", "arena_combat_boss_escaped",
            f"💨 {boss['name']} escaped with "
            f"{boss['hp']:.0f} HP left. The bounty walks free… "
            f"for now.", f"arena:combat_boss_escaped:{boss['id']}")

    # ── citizen clash ────────────────────────────────────────────
    def clash(self, tenant, attacker, defender, *,
              troops=None, seed="", rng=None, now=None,
              op_id=""):
        """Citizen vs citizen: attack troops + mercenaries + PMC
        against defence troops + bodyguards + PMC + stance.
        Winner loots the wallet (shield/stance cut it); a hired
        safecracker may crack the bank vault on a win.  Both
        sides take real losses — troops, vest charges, bodyguard
        HP, member HP — reported in full."""
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            if not self._cfg(combat)["enabled"]:
                raise _Refuse("combat_disabled")
            akey, arec, aprof = self._member(
                state, combat, attacker, moment)
            dkey, drec, dprof = self._member(
                state, combat, defender, moment)
            if akey == dkey:
                raise _Refuse("self_target")
            self.arena._require_phase(cfg, moment, "night")
            self.arena._require_free(arec, moment)
            self._require_standing(aprof, moment)
            # citizens clash: both must hold citizenship here
            self.arena._require_citizen(cfg, arec, moment)
            if not drec.get("citizen"):
                raise _Refuse(
                    "target_not_citizen", target=dkey,
                    detail="only citizens can be clashed; the "
                           "target has not registered")
            ccfg = self._cfg(combat)
            self.arena._cooldown(
                arec, "combat_clash",
                float(ccfg["clash_cooldown_h"]), moment)
            revenge = aprof.get("revenge_on") == dkey
            if float(dprof.get("protected_until") or 0) > moment \
                    and not revenge:
                raise _Refuse(
                    "target_protected", target=dkey,
                    protected_until=float(
                        dprof["protected_until"]),
                    detail="recently clashed; protection window "
                           "running (revenge bypasses it)")
            committed = int(aprof["troops"].get("atk") or 0) \
                if troops is None else max(0, int(troops))
            committed = min(committed,
                            int(aprof["troops"].get("atk") or 0))
            roll = rng or seeded_rng(
                tenant, "clash", akey, dkey,
                seed or base_op)
            atk = self.attack_power(aprof, committed)
            dfn = self.defense_power(dprof)
            odds = atk / (atk + dfn)
            odds = max(0.08, min(0.92, odds))
            win = roll.random() < odds
            intensity = min(1.0, (atk + dfn) / 220.0)
            arec["cooldowns"]["combat_clash"] = moment
            dprof["protected_until"] = moment + float(
                ccfg["clash_protection_h"]) * 3600
            if revenge:
                aprof["revenge_on"] = ""
            dprof["revenge_on"] = akey
            # ammo: a clash burns a round if the attacker has one
            ammo_used = ""
            for ammo_type in ("standard", "ap", "incendiary"):
                if int(aprof["ammo"].get(ammo_type) or 0) > 0:
                    aprof["ammo"][ammo_type] -= 1
                    ammo_used = ammo_type
                    break
            losses = {
                "attacker_troops": self._troop_losses(
                    aprof, "atk",
                    intensity * (0.5 if win else 1.0), roll),
                "defender_troops": self._troop_losses(
                    dprof, "def",
                    intensity * (1.0 if win else 0.5), roll),
            }
            losses["attacker"] = self._absorb(
                aprof, (8 + dfn * 0.12) * roll.uniform(0.6, 1.2)
                * (0.5 if win else 1.0), roll)
            losses["defender"] = self._absorb(
                dprof, (8 + atk * 0.12) * roll.uniform(0.6, 1.2)
                * (1.0 if win else 0.5), roll)
            for prof, downed_key in ((aprof, "attacker"),
                                     (dprof, "defender")):
                if losses[downed_key]["downed"]:
                    prof["downed_until"] = moment + 1800
                    prof["hp"] = 20.0
            loot = 0
            cracked = 0
            if win:
                wallet = self.arena._wallet(tenant, dkey)
                stance = _STANCES.get(
                    (dprof.get("defense") or {}).get(
                        "stance", "balanced"),
                    _STANCES["balanced"])
                loot_pct = roll.uniform(8, 20)
                if float(drec.get("shield_until") or 0) > moment:
                    loot_pct *= 1 - float(
                        cfg["rob"]["shield_pct"]) / 100.0
                if (dprof.get("defense") or {}).get("armed"):
                    loot_pct *= stance["loot_mult"]
                loot = _capped(int(wallet * loot_pct / 100),
                               ccfg.get("clash_loot_cap"))
                if loot > 0:
                    self.arena._transfer(
                        tenant, dkey, drec, akey, loot, moment,
                        base_op + ":clash_loot", dirty_first=True)
                    arec["dirty"] = int(arec.get("dirty") or 0) \
                        + loot
                cracker = aprof.get("safecracker")
                bank = self.arena.economy.bank_balance(tenant,
                                                       dkey)
                if cracker and bank > 0:
                    level = int(cracker.get("level") or 1)
                    crack_odds = 0.18 + 0.14 * level
                    if dprof.get("pmc"):
                        crack_odds *= 0.55
                    if roll.random() < crack_odds:
                        cracked = _capped(int(bank * roll.uniform(
                            0.05, 0.10 + 0.05 * level)),
                            ccfg.get("crack_cap"))
                        if cracked > 0 and \
                                self.arena.economy.bank_withdraw(
                                    tenant, dkey, cracked,
                                    now=moment,
                                    op_id=base_op
                                    + ":clash_crack_out"):
                            self.arena._transfer(
                                tenant, dkey, drec, akey, cracked,
                                moment,
                                base_op + ":clash_crack_loot",
                                dirty_first=True)
                            arec["dirty"] = int(
                                arec.get("dirty") or 0) + cracked
                            cracker["xp"] = int(
                                cracker.get("xp") or 0) + 1
                        else:
                            cracked = 0
                aprof["stats"]["clash_wins"] += 1
                dprof["stats"]["clash_losses"] += 1
                aprof["stats"]["earned"] += loot + cracked
                self._personnel_morale(aprof, "mercenaries", 5)
                self._personnel_morale(dprof, "bodyguards", -5)
                self.arena._score(state, akey, arec, 15)
            else:
                aprof["stats"]["clash_losses"] += 1
                dprof["stats"]["clash_wins"] += 1
                self._personnel_morale(aprof, "mercenaries", -5)
                self._personnel_morale(dprof, "bodyguards", 5)
                self.arena._score(state, dkey, drec, 10)
            heat = self.arena._add_heat(cfg, arec, 6, moment)
            self._history(
                combat, "clash",
                f"{akey} vs {dkey} win={win} loot={loot} "
                f"cracked={cracked}", moment)
            self.arena._audit(
                state, "combat_clash", akey,
                f"target={dkey} win={win} atk={atk} def={dfn} "
                f"loot={loot} cracked={cracked}", moment)
            return {
                "ok": True, "win": win, "odds": round(odds, 3),
                "attack_power": atk, "defense_power": dfn,
                "troops_committed": committed,
                "ammo_used": ammo_used, "loot": loot,
                "bank_cracked": cracked, "losses": losses,
                "clash_loot_cap": int(
                    ccfg.get("clash_loot_cap") or 0),
                "crack_cap": int(ccfg.get("crack_cap") or 0),
                "heat": heat, "revenge": revenge,
                "attacker_loadout": self._loadout(aprof, moment),
                "notify": [self.arena._notify(
                    dkey, "arena_combat_clash",
                    (f"⚔️ {akey} clashed you and "
                     + (f"took {loot} from your wallet"
                        + (f" and cracked {cracked} from your "
                           f"bank" if cracked else "")
                        if win else
                        "was driven off by your defence")
                     + f". Losses: {losses['defender_troops']} "
                       f"defence troops. Revenge is open."),
                    f"arena:combat_clash:{base_op}")]}
        return self.arena._run(tenant, op_id, now, fn)

    # ── scammer ring raid / bust ─────────────────────────────────
    def _ring_view(self, ring, now):
        if not ring:
            return None
        view = {k: copy.deepcopy(ring.get(k)) for k in
                ("id", "name", "kind", "status", "region",
                 "stash", "defense", "members", "heat",
                 "spawned_at", "expires_at", "relocations",
                 "arrested", "settled_at")}
        view["team"] = sorted((ring.get("team") or {}).keys())
        view["seconds_left"] = max(
            0, int(float(ring.get("expires_at") or 0) - now)) \
            if ring.get("status") == "active" else 0
        return view

    def _create_ring(self, tenant, state, combat, cfg, tier,
                     seed_material, moment, spawned_by):
        """Generate + register one ring (member intel or tick
        pressure spawn; see _create_boss)."""
        ccfg = self._cfg(combat)
        n = self._counter(combat, "ring")
        seed_material = seed_material or f"ring-{n}"
        rng = seeded_rng(tenant, "ring", seed_material, tier)
        locale = cfg.get("locale", "en")
        name = self._fresh_name(combat, tenant,
                                seed_material, locale, "ring")
        aliases = []
        for i in range(rng.randint(3, 6)):
            aliases.append(self._fresh_name(
                combat, tenant, f"{seed_material}-alias-{i}",
                locale, "person"))
        ring_id = "ring-" + hashlib.sha256(
            f"{tenant}|{seed_material}|{n}".encode()
        ).hexdigest()[:10]
        ring = {
            "id": ring_id, "name": name,
            "kind": rng.choice(_RING_KINDS), "tier": tier,
            "status": "active",
            "region": rng.choice(cfg["regions"]),
            "stash": int(500 * (tier ** 1.4)
                         * rng.uniform(0.8, 1.4)),
            "defense": round(35 * (tier ** 1.3)
                             * rng.uniform(0.85, 1.2), 1),
            "members": aliases, "heat": rng.randint(20, 80),
            "team": {}, "relocations": 0, "arrested": 0,
            "spawned_by": spawned_by, "spawned_at": moment,
            "expires_at": moment
            + float(ccfg["ring_hours"]) * 3600,
            "seed": str(seed_material),
        }
        combat["rings"][ring_id] = ring
        self._prune(combat, moment)
        self._history(combat, "ring_spawn",
                      f"{name} stash={ring['stash']} "
                      f"region={ring['region']}", moment)
        return ring

    def _ring_notify(self, cfg, ring):
        return self.arena._notify(
            "group", "arena_combat_ring",
            f"🕵️ Intel: {ring['name']} ({ring['kind']}) is "
            f"running out of {ring['region']} with a "
            f"stash of {format_money(cfg, ring['stash'])}. "
            f"Form a raid team and bust them.",
            f"arena:combat_ring:{ring['id']}")

    def spawn_ring(self, tenant, member, tier=1, *, seed="",
                   now=None, op_id=""):
        """Intel surfaces a generated scammer ring: named aliases,
        a hideout region, a stash worth busting, real defence."""
        tier = int(tier)
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            if not ccfg["enabled"]:
                raise _Refuse("combat_disabled")
            if not 1 <= tier <= 5:
                raise _Refuse("bad_tier", tier=tier)
            key, record, _p = self._member(state, combat, member,
                                           moment)
            self.arena._require_free(record, moment)
            active = self._active(combat, "rings")
            if active and float(active["expires_at"]) > moment:
                raise _Refuse("ring_active",
                              ring=self._ring_view(active, moment))
            if active:
                active["status"] = "gone_to_ground"
                active["settled_at"] = moment
            ring = self._create_ring(
                tenant, state, combat, cfg, tier, seed, moment,
                key)
            self.arena._audit(state, "combat_ring_spawn", key,
                              f"ring={ring['id']} tier={tier}",
                              moment)
            return {"ok": True,
                    "ring": self._ring_view(ring, moment),
                    "notify": [self._ring_notify(cfg, ring)]}
        return self.arena._run(tenant, op_id, now, fn)

    def _get_ring(self, combat, ring_id, moment):
        ring = (combat.get("rings") or {}).get(str(ring_id)) \
            if ring_id else self._active(combat, "rings")
        if not ring:
            raise _Refuse("no_ring", ring=ring_id,
                          detail="no scammer ring on intel")
        if ring.get("status") != "active":
            raise _Refuse("ring_closed", ring=ring["id"],
                          status=ring.get("status"))
        if float(ring["expires_at"]) <= moment:
            raise _Refuse("ring_gone", ring=ring["id"],
                          detail="the ring went to ground")
        return ring

    def join_ring(self, tenant, member, ring_id="", *,
                  now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, record, profile = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            self._require_standing(profile, moment)
            ring = self._get_ring(combat, ring_id, moment)
            ring.setdefault("team", {}).setdefault(
                key, {"joined_at": moment})
            return {"ok": True,
                    "ring": self._ring_view(ring, moment),
                    "team_size": len(ring["team"])}
        return self.arena._run(tenant, op_id, now, fn)

    def bust_ring(self, tenant, member, ring_id="", *,
                  seed="", rng=None, now=None, op_id=""):
        """Team raid on the ring.  Power = sum of attack power;
        every raider burns a round.  Bust: stash seized and
        split clean + arrests.  Near miss: partial seizure, ring
        relocates stronger.  Failure: losses, heat, ring grows."""
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, record, profile = self._member(
                state, combat, member, moment)
            self.arena._require_free(record, moment)
            self._require_standing(profile, moment)
            ring = self._get_ring(combat, ring_id, moment)
            team = ring.get("team") or {}
            if key not in team:
                raise _Refuse("not_on_team", ring=ring["id"],
                              detail="join the raid team first")
            roll = rng or seeded_rng(
                tenant, "ring-bust", ring["id"],
                seed or base_op, ring.get("relocations", 0))
            raiders = []
            power = 0.0
            for mate in team:
                _k, _r, mp = self._member(state, combat, mate,
                                          moment)
                power += self.attack_power(mp)
                raiders.append((mate, mp))
            odds = power / (power + float(ring["defense"]))
            odds = max(0.05, min(0.95, odds))
            outcome_roll = roll.random()
            bust = outcome_roll < odds
            partial = not bust and outcome_roll < odds + 0.18
            losses: dict[str, Any] = {}
            for mate, mp in raiders:
                ammo_used = ""
                for ammo_type in ("standard", "ap",
                                  "incendiary"):
                    if int(mp["ammo"].get(ammo_type) or 0) > 0:
                        mp["ammo"][ammo_type] -= 1
                        ammo_used = ammo_type
                        break
                intensity = 0.25 if bust else 0.6 if partial \
                    else 1.0
                hurt = self._absorb(
                    mp, (6 + ring["tier"] * 6)
                    * roll.uniform(0.6, 1.3) * intensity, roll)
                if hurt["downed"]:
                    mp["downed_until"] = moment + 1800
                    mp["hp"] = 20.0
                losses[mate] = {
                    "ammo_used": ammo_used, "hurt": hurt,
                    "troops": self._troop_losses(
                        mp, "atk", intensity * 0.5, roll)}
            shares: dict[str, int] = {}
            seized = 0
            arrested = 0
            if bust or partial:
                seized = int(ring["stash"]
                             * (1.0 if bust else
                                roll.uniform(0.25, 0.45)))
                arrested = len(ring["members"]) if bust else \
                    max(1, len(ring["members"]) // 3)
                weights = {mate: max(1.0,
                                     self.attack_power(mp))
                           for mate, mp in raiders}
                total_w = sum(weights.values())
                for mate, weight in weights.items():
                    shares[mate] = int(seized * weight / total_w)
                shares[key] = shares.get(key, 0) \
                    + seized - sum(shares.values())
                for mate, share in shares.items():
                    if share <= 0:
                        continue
                    _k, mrec, mp = self._member(
                        state, combat, mate, moment)
                    self.arena._credit_payout(
                        tenant, mate, share,
                        f"ring bust seizure: {ring['name']}",
                        "arena:combat", moment,
                        base_op + f":ring_seizure:{mate}")
                    mp["stats"]["earned"] += share
                    if bust:
                        mp["stats"]["ring_busts"] += 1
                    self.arena._score(state, mate, mrec,
                                      25 if bust else 10)
            if bust:
                ring["status"] = "busted"
                ring["settled_at"] = moment
                ring["arrested"] = arrested
                ring["stash"] = 0
            else:
                # living ring: relocates, renames its front,
                # grows the stash, hardens the hideout
                ring["relocations"] = int(
                    ring.get("relocations") or 0) + 1
                ring["stash"] = int(
                    (ring["stash"] - seized)
                    * roll.uniform(1.05, 1.25)) + 100
                ring["defense"] = round(
                    float(ring["defense"]) * 1.12, 1)
                regions = [r for r in cfg["regions"]
                           if r != ring["region"]] \
                    or list(cfg["regions"])
                ring["region"] = roll.choice(regions)
                ring["expires_at"] = moment + float(
                    self._cfg(combat)["ring_hours"]) * 3600
                ring["team"] = {}
                for mate, mp in raiders:
                    _k, mrec, _mp = self._member(
                        state, combat, mate, moment)
                    self.arena._add_heat(cfg, mrec, 3, moment)
            self._history(
                combat, "ring_bust",
                f"{ring['name']} bust={bust} partial={partial} "
                f"seized={seized} arrested={arrested}", moment)
            self.arena._audit(
                state, "combat_ring_bust", key,
                f"ring={ring['id']} bust={bust} "
                f"partial={partial} seized={seized}", moment)
            notify = [self.arena._notify(
                mate, "arena_combat_ring_result",
                (f"🚔 {ring['name']} BUSTED — {arrested} "
                 f"arrested, your seizure share "
                 f"{format_money(cfg, shares.get(mate, 0))}."
                 if bust else
                 f"🕵️ The raid on {ring['name']} "
                 + (f"seized {seized} but the ring slipped "
                    f"to {ring['region']}."
                    if partial else
                    f"failed — they relocated to "
                    f"{ring['region']} and hardened up.")),
                f"arena:combat_ring_result:{ring['id']}:"
                f"{ring.get('relocations', 0)}:{mate}")
                for mate, _mp in raiders]
            return {"ok": True, "bust": bust, "partial": partial,
                    "odds": round(odds, 3),
                    "team_power": round(power, 1),
                    "seized": seized, "shares": shares,
                    "arrested": arrested, "losses": losses,
                    "ring": self._ring_view(ring, moment),
                    "notify": notify}
        return self.arena._run(tenant, op_id, now, fn)

    # ── heist defence ────────────────────────────────────────────
    def arm_defense(self, tenant, member, stance="balanced", *,
                    now=None, op_id=""):
        """Arm a defence posture.  Defence power is whatever the
        member actually fields — defence troops, bodyguards,
        PMC, vest — bent by stance; nothing is conjured."""
        stance = str(stance or "balanced").strip().lower()
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            if stance not in _STANCES:
                raise _Refuse("unknown_stance", stance=stance,
                              stances=sorted(_STANCES))
            key, record, profile = self._member(
                state, combat, member, moment)
            profile["defense"] = {"stance": stance,
                                  "armed": True,
                                  "armed_at": moment}
            self.arena._audit(state, "combat_arm_defense", key,
                              f"stance={stance}", moment)
            return {"ok": True, "stance": stance,
                    "defense_power": self.defense_power(profile),
                    "loadout": self._loadout(profile, moment)}
        return self.arena._run(tenant, op_id, now, fn)

    def _threat_view(self, threat):
        if not threat:
            return None
        return {k: copy.deepcopy(threat.get(k)) for k in
                ("id", "crew_name", "kind", "tier", "status",
                 "defender", "attacker", "power", "safecracker",
                 "spawned_at", "expires_at", "resolved_at",
                 "outcome")}

    def spawn_heist_threat(self, tenant, member, tier=1, *,
                           seed="", now=None, op_id=""):
        """A generated crew cases the member.  Living pressure:
        the tick can spawn these; members can also drill.  The
        member resolves it with their armed defence — or it
        expires and the crew strikes unopposed at reduced loot
        via advance()."""
        tier = int(tier)
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            if not ccfg["enabled"]:
                raise _Refuse("combat_disabled")
            if not 1 <= tier <= 5:
                raise _Refuse("bad_tier", tier=tier)
            key, record, _p = self._member(state, combat, member,
                                           moment)
            for threat in (combat.get("threats") or {}).values():
                if threat.get("status") == "pending" \
                        and threat.get("defender") == key:
                    raise _Refuse(
                        "threat_pending",
                        threat=self._threat_view(threat))
            n = self._counter(combat, "threat")
            seed_material = seed or f"threat-{n}"
            rng = seeded_rng(tenant, "threat", seed_material,
                             tier)
            crew = self._fresh_name(combat, tenant,
                                    seed_material,
                                    cfg.get("locale", "en"),
                                    "crew")
            threat_id = "threat-" + hashlib.sha256(
                f"{tenant}|{seed_material}|{n}".encode()
            ).hexdigest()[:10]
            threat = {
                "id": threat_id, "crew_name": crew,
                "kind": rng.choice(_CREW_KINDS), "tier": tier,
                "status": "pending", "defender": key,
                "attacker": "",
                "power": round(30 * (tier ** 1.35)
                               * rng.uniform(0.85, 1.25), 1),
                "safecracker": rng.random() < 0.25 + 0.1 * tier,
                "spawned_at": moment,
                "expires_at": moment
                + float(ccfg["threat_hours"]) * 3600,
                "seed": str(seed_material),
            }
            combat["threats"][threat_id] = threat
            self._prune(combat, moment)
            self.arena._audit(state, "combat_threat", key,
                              f"threat={threat_id} tier={tier}",
                              moment)
            return {"ok": True,
                    "threat": self._threat_view(threat),
                    "notify": [self.arena._notify(
                        key, "arena_combat_threat",
                        f"🚨 {crew} ({threat['kind']}) is casing "
                        f"you. Arm your defence and resolve it "
                        f"before they strike.",
                        f"arena:combat_threat:{threat_id}")]}
        return self.arena._run(tenant, op_id, now, fn)

    def _resolve_defense(self, tenant, state, combat, cfg,
                         threat, moment, base_op, roll, *,
                         unopposed=False):
        """Shared settlement for generated crews and member-led
        heists.  Status flips first: exactly once."""
        if threat.get("status") != "pending":
            return {"settled": False}
        threat["status"] = "resolved"
        threat["resolved_at"] = moment
        dkey = threat["defender"]
        _k, drec, dprof = self._member(state, combat, dkey,
                                       moment)
        dfn = self.defense_power(dprof) \
            if not unopposed else \
            self.defense_power(dprof) * 0.35
        atk = float(threat["power"])
        odds = dfn / (dfn + atk) if dfn + atk else 0.5
        odds = max(0.05, min(0.95, odds))
        held = roll.random() < odds
        stance = _STANCES.get(
            (dprof.get("defense") or {}).get("stance",
                                             "balanced"),
            _STANCES["balanced"])
        armed = bool((dprof.get("defense") or {}).get("armed"))
        intensity = min(1.0, (atk + dfn) / 240.0)
        losses = {
            "defender_troops": self._troop_losses(
                dprof, "def", intensity * (0.4 if held else 1.0),
                roll),
            "defender": self._absorb(
                dprof, (7 + atk * 0.1) * roll.uniform(0.6, 1.2)
                * (0.4 if held else 1.0), roll),
        }
        if losses["defender"]["downed"]:
            dprof["downed_until"] = moment + 1800
            dprof["hp"] = 20.0
        # defence burns a round if one is chambered
        for ammo_type in ("standard", "ap", "incendiary"):
            if int(dprof["ammo"].get(ammo_type) or 0) > 0:
                dprof["ammo"][ammo_type] -= 1
                losses["ammo_used"] = ammo_type
                break
        loot = 0
        cracked = 0
        bounty = 0
        attacker = threat.get("attacker") or ""
        if held:
            bounty = int((120 + atk * 2.2)
                         * (stance["counter_mult"] if armed
                            else 0.6))
            self.arena._credit_payout(
                tenant, dkey, bounty,
                f"heist defence bounty: {threat['crew_name']}",
                "arena:combat", moment,
                base_op + ":defense_bounty")
            dprof["stats"]["defense_wins"] += 1
            dprof["stats"]["earned"] += bounty
            self._personnel_morale(dprof, "bodyguards", 6)
            self.arena._score(state, dkey, drec, 20)
        else:
            wallet = self.arena._wallet(tenant, dkey)
            loot_pct = roll.uniform(10, 24)
            if float(drec.get("shield_until") or 0) > moment:
                loot_pct *= 1 - float(
                    cfg["rob"]["shield_pct"]) / 100.0
            if armed:
                loot_pct *= stance["loot_mult"]
            if unopposed:
                loot_pct *= 0.6
            loot = int(wallet * loot_pct / 100)
            bank = self.arena.economy.bank_balance(tenant, dkey)
            if threat.get("safecracker") and bank > 0:
                crack_odds = 0.45 if not dprof.get("pmc") else 0.2
                if roll.random() < crack_odds:
                    cracked = _capped(
                        int(bank * roll.uniform(0.04, 0.12)),
                        self._cfg(combat).get("crack_cap"))
            total = loot + cracked
            if cracked > 0 and not \
                    self.arena.economy.bank_withdraw(
                        tenant, dkey, cracked, now=moment,
                        op_id=base_op + ":defense_crack_out"):
                cracked = 0
                total = loot
            if total > 0:
                if attacker:
                    _ak, arec, aprof = self._member(
                        state, combat, attacker, moment)
                    self.arena._transfer(
                        tenant, dkey, drec, attacker, total,
                        moment, base_op + ":defense_loot",
                        dirty_first=True)
                    arec["dirty"] = int(arec.get("dirty") or 0) \
                        + total
                    aprof["stats"]["earned"] += total
                else:
                    self.arena._debit_house(
                        tenant, dkey, drec, total, moment,
                        base_op + ":defense_loot",
                        dirty_first=True)
            dprof["stats"]["defense_losses"] += 1
            self._personnel_morale(dprof, "bodyguards", -6)
        threat["outcome"] = {"held": held, "loot": loot,
                             "bank_cracked": cracked,
                             "bounty": bounty,
                             "unopposed": unopposed}
        self._history(
            combat, "heist_defense",
            f"{threat['crew_name']} vs {dkey} held={held} "
            f"loot={loot} cracked={cracked} bounty={bounty}",
            moment)
        return {"settled": True, "held": held,
                "odds": round(odds, 3), "defense_power": dfn,
                "attack_power": atk, "loot": loot,
                "bank_cracked": cracked, "bounty": bounty,
                "losses": losses,
                "threat": self._threat_view(threat)}

    def resolve_defense(self, tenant, member, threat_id="", *,
                        seed="", rng=None, now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            key, record, profile = self._member(
                state, combat, member, moment)
            threat = None
            if threat_id:
                threat = (combat.get("threats") or {}).get(
                    str(threat_id))
            else:
                for cand in (combat.get("threats")
                             or {}).values():
                    if cand.get("status") == "pending" \
                            and cand.get("defender") == key:
                        threat = cand
                        break
            if not threat:
                raise _Refuse("no_threat", threat=threat_id,
                              detail="no crew is casing you")
            if threat.get("defender") != key:
                raise _Refuse("not_your_threat",
                              threat=threat["id"])
            if threat.get("status") != "pending":
                raise _Refuse("threat_resolved",
                              threat=threat["id"],
                              outcome=threat.get("outcome"))
            roll = rng or seeded_rng(
                tenant, "defense", threat["id"],
                seed or base_op)
            out = self._resolve_defense(
                tenant, state, combat, cfg, threat, moment,
                base_op, roll)
            self.arena._audit(
                state, "combat_defense", key,
                f"threat={threat['id']} held={out.get('held')}",
                moment)
            return {"ok": True, **out,
                    "loadout": self._loadout(profile, moment)}
        return self.arena._run(tenant, op_id, now, fn)

    def attack_defense(self, tenant, attacker, defender, *,
                       seed="", rng=None, now=None, op_id=""):
        """Member-led heist against a member's armed defence:
        the attacker's real attack power + safecracker vs the
        defender's real defence.  Loot lands dirty."""
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            akey, arec, aprof = self._member(
                state, combat, attacker, moment)
            dkey, _drec, _dprof = self._member(
                state, combat, defender, moment)
            if akey == dkey:
                raise _Refuse("self_target")
            self.arena._require_phase(cfg, moment, "night")
            self.arena._require_free(arec, moment)
            self._require_standing(aprof, moment)
            self.arena._cooldown(arec, "combat_heist", 4.0,
                                 moment)
            arec["cooldowns"]["combat_heist"] = moment
            n = self._counter(combat, "threat")
            threat_id = "threat-" + hashlib.sha256(
                f"{tenant}|member-heist|{n}|{base_op}".encode()
            ).hexdigest()[:10]
            cracker = aprof.get("safecracker")
            threat = {
                "id": threat_id,
                "crew_name": f"{akey}'s crew",
                "kind": "member-led heist", "tier": 0,
                "status": "pending", "defender": dkey,
                "attacker": akey,
                "power": self.attack_power(aprof),
                "safecracker": bool(cracker),
                "spawned_at": moment, "expires_at": moment,
            }
            combat["threats"][threat_id] = threat
            roll = rng or seeded_rng(
                tenant, "member-heist", threat_id,
                seed or base_op)
            # attacker losses mirror the defence intensity
            losses_atk = {
                "troops": self._troop_losses(aprof, "atk", 0.35,
                                             roll),
                "hurt": self._absorb(
                    aprof, 9 * roll.uniform(0.6, 1.2), roll)}
            if losses_atk["hurt"]["downed"]:
                aprof["downed_until"] = moment + 1800
                aprof["hp"] = 20.0
            out = self._resolve_defense(
                tenant, state, combat, cfg, threat, moment,
                base_op, roll)
            heat = self.arena._add_heat(cfg, arec, 8, moment)
            self.arena._audit(
                state, "combat_member_heist", akey,
                f"target={dkey} held={out.get('held')}", moment)
            return {"ok": True, **out,
                    "attacker_losses": losses_atk, "heat": heat,
                    "notify": [self.arena._notify(
                        dkey, "arena_combat_heist",
                        f"🦹 {akey} hit your defence and "
                        + ("was driven off." if out.get("held")
                           else f"got away with "
                                f"{out.get('loot', 0)}"
                                + (f" + {out['bank_cracked']} "
                                   f"cracked from your bank."
                                   if out.get("bank_cracked")
                                   else ".")),
                        f"arena:combat_heist:{threat_id}")]}
        return self.arena._run(tenant, op_id, now, fn)

    # ── living tick ──────────────────────────────────────────────
    def advance(self, tenant, *, now=None, op_id="",
                spawn_pressure=False):
        """Tick hook: expire bosses (escape), rings (go to
        ground), threats (strike unopposed at reduced loot),
        prune settled records.  ``spawn_pressure`` lets the
        living world occasionally surface a boss/ring on its
        own — seeded by tenant+day, so a replayed tick agrees.
        Exactly-once via the arena receipt on ``op_id``."""
        def fn(state, cfg, moment, base_op):
            combat = self._combat(state)
            ccfg = self._cfg(combat)
            notify: list[dict[str, Any]] = []
            events: list[str] = []
            if not ccfg["enabled"]:
                return {"ok": True, "events": [], "notify": []}
            boss = self._active(combat, "bosses")
            if boss and float(boss["expires_at"]) <= moment:
                note = self._expire_boss(state, combat, cfg,
                                         boss, moment)
                if note:
                    notify.append(note)
                events.append(f"boss_escaped:{boss['id']}")
            ring = self._active(combat, "rings")
            if ring and float(ring["expires_at"]) <= moment:
                ring["status"] = "gone_to_ground"
                ring["settled_at"] = moment
                events.append(f"ring_gone:{ring['id']}")
                notify.append(self.arena._notify(
                    "group", "arena_combat_ring_gone",
                    f"💨 {ring['name']} went to ground before "
                    f"the bust. Intel will surface again.",
                    f"arena:combat_ring_gone:{ring['id']}"))
            for threat in list(
                    (combat.get("threats") or {}).values()):
                if threat.get("status") == "pending" \
                        and float(threat["expires_at"]) <= moment \
                        and not threat.get("attacker"):
                    roll = seeded_rng(tenant, "defense-expire",
                                      threat["id"])
                    out = self._resolve_defense(
                        tenant, state, combat, cfg, threat,
                        moment,
                        base_op + f":expire:{threat['id']}",
                        roll, unopposed=True)
                    events.append(
                        f"threat_struck:{threat['id']}:"
                        f"held={out.get('held')}")
                    notify.append(self.arena._notify(
                        threat["defender"],
                        "arena_combat_threat_struck",
                        f"🚨 {threat['crew_name']} struck while "
                        f"you were away: "
                        + ("your defence held!"
                           if out.get("held") else
                           f"they took {out.get('loot', 0)}"
                           + (f" + {out['bank_cracked']} from "
                              f"your bank."
                              if out.get("bank_cracked")
                              else ".")),
                        f"arena:combat_threat_struck:"
                        f"{threat['id']}"))
            # clash upkeep: expired personnel/gear prune on the
            # tick, not only when the member next touches combat
            pruned = 0
            for profile in (combat.get("members") or {}).values():
                before = sum(len(profile.get(kind) or [])
                             for kind in ("bodyguards",
                                          "mercenaries")) + sum(
                    1 for kind in ("pmc", "safecracker", "vest")
                    if profile.get(kind))
                self._refresh(profile, moment)
                after = sum(len(profile.get(kind) or [])
                            for kind in ("bodyguards",
                                         "mercenaries")) + sum(
                    1 for kind in ("pmc", "safecracker", "vest")
                    if profile.get(kind))
                pruned += max(0, before - after)
            if pruned:
                events.append(f"personnel_pruned:{pruned}")
            if spawn_pressure and state.get("members"):
                day = local_date(cfg["timezone"], moment)
                roll = seeded_rng(tenant, "combat-pressure", day)
                # at most one pressure spawn per kind per
                # tenant-day: day-seeded roll + active check +
                # day marker, so a boss killed by noon does not
                # respawn on the next tick and replays converge
                pressure = combat.setdefault("pressure", {})
                tier_roll = seeded_rng(
                    tenant, "combat-pressure-tier", day)
                if not self._active(combat, "bosses") \
                        and pressure.get("boss_day") != day \
                        and roll.random() < 0.35:
                    boss = self._create_boss(
                        tenant, state, combat, cfg,
                        tier_roll.randint(1, 3),
                        f"pressure:{day}", moment, "system")
                    pressure["boss_day"] = day
                    events.append(f"boss_spawned:{boss['id']}")
                    notify.append(self._boss_notify(cfg, boss))
                    self.arena._audit(
                        state, "combat_boss_spawn", "system",
                        f"boss={boss['id']} pressure day={day}",
                        moment)
                if not self._active(combat, "rings") \
                        and pressure.get("ring_day") != day \
                        and roll.random() < 0.35:
                    ring = self._create_ring(
                        tenant, state, combat, cfg,
                        tier_roll.randint(1, 3),
                        f"pressure:{day}", moment, "system")
                    pressure["ring_day"] = day
                    events.append(f"ring_spawned:{ring['id']}")
                    notify.append(self._ring_notify(cfg, ring))
                    self.arena._audit(
                        state, "combat_ring_spawn", "system",
                        f"ring={ring['id']} pressure day={day}",
                        moment)
            self._prune(combat, moment)
            return {"ok": True, "events": events,
                    "notify": notify}
        return self.arena._run(tenant, op_id, now, fn)

    # ── integrator helpers (pure reads over a profile) ───────────
    def defense_profile(self, state, member, now):
        """What rob/heist resolution should ask combat: defence
        power, stance loot cut, bodyguard presence.  Read-only
        over an already-loaded arena state."""
        combat = self._combat(state)
        key = canonical_member_key(member)
        profile = (combat.get("members") or {}).get(key)
        if not profile:
            return {"member": key, "defense_power": 0.0,
                    "armed": False, "stance": "balanced",
                    "loot_mult": 1.0, "bodyguards": 0,
                    "vest_charges": 0}
        self._refresh(profile, now)
        stance_name = (profile.get("defense") or {}).get(
            "stance", "balanced")
        armed = bool((profile.get("defense") or {}).get("armed"))
        stance = _STANCES.get(stance_name, _STANCES["balanced"])
        return {
            "member": key,
            "defense_power": self.defense_power(profile),
            "attack_power": self.attack_power(profile),
            "armed": armed, "stance": stance_name,
            "loot_mult": stance["loot_mult"] if armed else 1.0,
            "bodyguards": len(profile.get("bodyguards") or []),
            "mercenaries": len(profile.get("mercenaries") or []),
            "vest_charges": int((profile.get("vest") or {})
                                .get("charges") or 0),
            "pmc": copy.deepcopy(profile.get("pmc")),
        }


#: Back-compat / integrator alias.
ArenaCombat = CombatDepartment


# ── buttons: declared menu model + dispatch ──────────────────────
def _a(action_id, label, command, phase="any", hint="",
       args=()):
    # args ride the tap itself (e.g. the tier a hire button buys)
    return MenuAction(action_id, label, command, phase, hint,
                      tuple(args))


COMBAT_MENUS: dict[str, dict[str, Any]] = {
    "combat_home": {"title": "⚔️ Combat", "actions": [
        _a("combat_boss_menu", "👹 Boss raid", "arena_boss"),
        _a("combat_contracts_menu", "📜 Contracts",
           "arena_contracts"),
        _a("combat_clash_menu", "⚔️ Citizen clash",
           "arena_clash", "night"),
        _a("combat_ring_menu", "🕵️ Scammer ring", "arena_ring"),
        _a("combat_defense_menu", "🛡️ Heist defence",
           "arena_defense"),
        _a("combat_armoury", "🛡️ Armoury", "arena_armoury"),
        _a("combat_status", "🎖️ My loadout", "arena_combat"),
    ]},
    "combat_boss_menu": {"title": "👹 Boss raid", "actions": [
        _a("combat_boss_spawn", "Scout a boss", "arena_boss"),
        _a("combat_boss_join", "Join raid team",
           "arena_boss_join"),
        _a("combat_boss_strike", "Strike", "arena_boss_strike"),
        _a("combat_boss_heavy", "Heavy strike (2 ammo)",
           "arena_boss_strike"),
        _a("combat_boss_precise", "Precise strike",
           "arena_boss_strike"),
        _a("combat_boss_support", "Support (heal team)",
           "arena_boss_strike"),
        _a("combat_home", "⬅ Back", "arena_combat"),
    ]},
    "combat_contracts_menu": {"title": "📜 Contracts",
                              "actions": [
        _a("combat_hire_bodyguard", "Hire bodyguard",
           "arena_contracts", args=("1",)),
        _a("combat_hire_mercenary", "Hire mercenary",
           "arena_contracts", args=("1",)),
        _a("combat_buy_vest", "Buy vest", "arena_contracts",
           args=("1",)),
        _a("combat_buy_ammo", "Buy ammo", "arena_contracts",
           args=("1",)),
        _a("combat_hire_pmc", "Hire PMC", "arena_contracts",
           args=("1",)),
        _a("combat_hire_safecracker", "Hire safecracker",
           "arena_contracts", args=("1",)),
        _a("combat_recruit_atk", "Recruit attack troops",
           "arena_troops"),
        _a("combat_recruit_def", "Recruit defence troops",
           "arena_troops"),
        _a("combat_armoury", "🛡️ Armoury prices",
           "arena_armoury"),
        _a("combat_home", "⬅ Back", "arena_combat"),
    ]},
    "combat_clash_menu": {"title": "⚔️ Citizen clash",
                          "actions": [
        _a("combat_clash", "Clash a citizen <member>",
           "arena_clash", "night"),
        _a("combat_status", "My loadout", "arena_combat"),
        _a("combat_home", "⬅ Back", "arena_combat"),
    ]},
    "combat_ring_menu": {"title": "🕵️ Scammer ring", "actions": [
        _a("combat_ring_spawn", "Work intel (find ring)",
           "arena_ring"),
        _a("combat_ring_join", "Join raid team",
           "arena_ring_join"),
        _a("combat_ring_bust", "Bust the ring",
           "arena_ring_bust"),
        _a("combat_home", "⬅ Back", "arena_combat"),
    ]},
    "combat_defense_menu": {"title": "🛡️ Heist defence",
                            "actions": [
        _a("combat_arm_defense", "Arm defence",
           "arena_defense"),
        _a("combat_arm_fortress", "Arm: fortress",
           "arena_defense"),
        _a("combat_arm_vault", "Arm: vault", "arena_defense"),
        _a("combat_arm_ambush", "Arm: ambush", "arena_defense"),
        _a("combat_resolve_defense", "Resolve threat",
           "arena_defense"),
        _a("combat_home", "⬅ Back", "arena_combat"),
    ]},
}

#: Declared command intents for the integrator catalogue
#: (control / WA routes / parity), same shape as menus.
COMBAT_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_combat", "aliases": ["combat"],
     "args": "", "phase": "any", "menu": "combat_home",
     "blurb": "Combat menu: boss, contracts, clash, ring, "
              "defence"},
    {"name": "arena_boss", "aliases": ["boss"],
     "args": "[tier]", "phase": "any",
     "menu": "combat_boss_menu",
     "blurb": "Boss raid: scout a generated boss (HP/bounty)"},
    {"name": "arena_boss_join", "aliases": [],
     "args": "", "phase": "any", "menu": "combat_boss_menu",
     "blurb": "Join the boss raid team"},
    {"name": "arena_boss_strike", "aliases": ["strike"],
     "args": "[standard|heavy|precise|support] [ammo]",
     "phase": "any", "menu": "combat_boss_menu",
     "blurb": "Strike the boss (ammo, team synergy, MVP)"},
    {"name": "arena_contracts", "aliases": ["contracts"],
     "args": "[bodyguard|mercenary|vest|ammo|pmc|"
             "safecracker] [tier] [qty] [days]",
     "phase": "any", "menu": "combat_contracts_menu",
     "blurb": "Hire bodyguards/mercenaries/PMC/safecracker, "
              "buy vest/ammo"},
    {"name": "arena_armoury",
     "aliases": ["armoury", "armory"],
     "args": "", "phase": "any",
     "menu": "combat_contracts_menu",
     "blurb": "Armoury: today's prices, ATK/DEF loadout, "
              "expiry, vest/ammo stock and caps"},
    {"name": "arena_hire", "aliases": ["hire", "militant"],
     "args": "[bodyguard|mercenary|militant|vest|ammo|pmc|"
             "safecracker] [tier] [qty] [days]",
     "phase": "any", "menu": "combat_contracts_menu",
     "blurb": "Hire/buy a contract (militant = mercenary); "
              "no kind opens the contracts menu"},
    {"name": "arena_troops", "aliases": ["troops"],
     "args": "<atk|def> <count>", "phase": "any",
     "menu": "combat_contracts_menu",
     "blurb": "Recruit attack/defence troops"},
    {"name": "arena_clash", "aliases": ["clash"],
     "args": "<member> [troops]", "phase": "night",
     "menu": "combat_clash_menu",
     "blurb": "Citizen clash: troops/PMC/safecracker, losses"},
    {"name": "arena_ring", "aliases": ["ring"],
     "args": "[tier]", "phase": "any",
     "menu": "combat_ring_menu",
     "blurb": "Scammer ring intel: surface a generated ring"},
    {"name": "arena_ring_join", "aliases": [],
     "args": "", "phase": "any", "menu": "combat_ring_menu",
     "blurb": "Join the ring raid team"},
    {"name": "arena_ring_bust", "aliases": ["bust"],
     "args": "", "phase": "any", "menu": "combat_ring_menu",
     "blurb": "Bust the scammer ring with your raid team"},
    {"name": "arena_defense", "aliases": ["defense", "defence"],
     "args": "[balanced|fortress|vault|ambush|resolve]",
     "phase": "any", "menu": "combat_defense_menu",
     "blurb": "Heist defence: arm a stance, resolve threats"},
)


def build_combat_menu(menu_id: str = "combat_home",
                      body: str = "", title: str = "") -> Menu:
    spec = COMBAT_MENUS.get(menu_id) or COMBAT_MENUS["combat_home"]
    return Menu(id=menu_id if menu_id in COMBAT_MENUS
                else "combat_home",
                title=title or spec["title"], body=body,
                actions=list(spec["actions"]))


def combat_menu_reply(text: Any, menu: Menu) -> str | None:
    """Resolve a reply against a combat menu: button payload
    (``arena:combat_boss_strike``), bare number, action id or
    label.  ``ix:`` bound wire ids resolve by their action tail
    (the registry owns binding).  None = not a combat reply."""
    raw = str(text or "").strip().lstrip("/")
    if not raw:
        return None
    if raw.startswith("ix:"):
        from ..social.chat.interactive import (
            resolve_wire_action_id)
        action_id = resolve_wire_action_id(raw)
        if action_id in menu.action_ids():
            return action_id
        return None
    if raw.startswith("arena:"):
        action_id = raw.split(":", 1)[1].strip()
        return action_id if action_id in menu.action_ids() \
            else None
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


def _menu_result(menu_id: str, body: str = "",
                 title: str = "") -> dict[str, Any]:
    menu = build_combat_menu(menu_id, body, title=title)
    return {"ok": True, "menu_id": menu.id, "title": menu.title,
            "text": render_numbered(menu),
            "whatsapp": render_whatsapp(menu),
            "telegram": render_telegram(menu)}


def dispatch_combat(dept: CombatDepartment, tenant: str,
                    member: str, action: str,
                    args: list[str] | None = None, *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
    """One entry for buttons/numbers/commands.  Menu actions
    return renders (WA buttons/list + TG keyboard + numbered);
    leaf actions run for real through the department (exactly-
    once on ``op_id``) and carry the follow-up menu."""
    args = [str(a) for a in (args or [])]
    action = str(action or "").strip().lower().lstrip("/")
    action = re.sub(r"^arena:", "", action)
    # tenant theme rides the menu title (world name is the
    # tenant's own label; combat verbs stay Devon-named)
    world = ""
    try:
        cfg = dept.arena.config(tenant, now=now)["config"]
        world = (cfg.get("theme") or {}).get("world_name", "")
    except Exception:
        world = ""

    def themed(menu_id: str) -> dict[str, Any]:
        spec = COMBAT_MENUS.get(menu_id) or {}
        title = spec.get("title", "")
        if world and world not in title:
            title = f"{title} · {world}"
        return _menu_result(menu_id, title=title)

    if action in COMBAT_MENUS:
        return themed(action)
    def _int(idx, default):
        try:
            return int(args[idx])
        except (IndexError, ValueError):
            return default
    leaf: Callable[[], dict[str, Any]] | None = None
    follow = "combat_home"
    # plain-word aliases at dispatch level: armoury read,
    # hire <kind> [tier] [qty] [days], militant (= mercenary),
    # bare kind words, and tier-suffix buttons
    # (combat_buy_vest_2 buys tier 2 when no arg overrides)
    tier_suffix = None
    m = re.fullmatch(
        r"combat_(?:hire|buy)_([a-z]+)(?:_([123]))?", action)
    if action in ("armoury", "armory", "arena_armoury",
                  "arena_armory", "combat_armoury",
                  "combat_armory"):
        follow = "combat_contracts_menu"
        leaf = lambda: dept.armoury(tenant, member, now=now)
    elif action in ("militant", "militants", "arena_militant",
                    "combat_militant", "hire_militant",
                    "combat_hire_militant"):
        follow = "combat_contracts_menu"
        leaf = lambda: dept.buy_contract(
            tenant, member, "mercenary", _int(0, 1),
            qty=_int(1, 1), days=_int(2, 7), now=now,
            op_id=op_id)
    elif action in ("hire", "arena_hire", "contracts",
                    "arena_contracts", "combat_contracts"):
        follow = "combat_contracts_menu"
        if args and _canonical_kind(args[0]) in CONTRACT_CATALOG:
            kind = _canonical_kind(args[0])
            leaf = lambda: dept.buy_contract(
                tenant, member, kind,
                _int(1, 1), qty=_int(2, 1), days=_int(3, 7),
                now=now, op_id=op_id)
        else:
            return themed(follow)
    elif _canonical_kind(action) in CONTRACT_CATALOG:
        follow = "combat_contracts_menu"
        kind = _canonical_kind(action)
        leaf = lambda: dept.buy_contract(
            tenant, member, kind, _int(0, 1), qty=_int(1, 1),
            days=_int(2, 7), now=now, op_id=op_id)
    elif m and _canonical_kind(m.group(1)) in CONTRACT_CATALOG:
        follow = "combat_contracts_menu"
        kind = _canonical_kind(m.group(1))
        tier_suffix = int(m.group(2)) if m.group(2) else None
        leaf = lambda: dept.buy_contract(
            tenant, member, kind,
            _int(0, tier_suffix or 1), qty=_int(1, 1),
            days=_int(2, 7), now=now, op_id=op_id)
    elif action == "combat_status":
        leaf = lambda: dept.status(tenant, member, now=now)
    elif action == "combat_boss_spawn":
        follow = "combat_boss_menu"
        leaf = lambda: dept.spawn_boss(
            tenant, member, _int(0, 1), now=now, op_id=op_id)
    elif action == "combat_boss_join":
        follow = "combat_boss_menu"
        leaf = lambda: dept.join_boss(tenant, member, now=now,
                                      op_id=op_id)
    elif action in ("combat_boss_strike", "combat_boss_heavy",
                    "combat_boss_precise",
                    "combat_boss_support"):
        follow = "combat_boss_menu"
        style = {"combat_boss_strike": args[0] if args
                 else "standard",
                 "combat_boss_heavy": "heavy",
                 "combat_boss_precise": "precise",
                 "combat_boss_support": "support"}[action]
        ammo = args[1] if len(args) > 1 else "standard"
        leaf = lambda: dept.strike_boss(
            tenant, member, style=style, ammo_type=ammo,
            now=now, op_id=op_id)
    elif action in ("combat_recruit_atk",
                    "combat_recruit_def"):
        follow = "combat_contracts_menu"
        side = action.rsplit("_", 1)[1]
        leaf = lambda: dept.recruit_troops(
            tenant, member, side, _int(0, 5), now=now,
            op_id=op_id)
    elif action == "combat_clash":
        follow = "combat_clash_menu"
        if not args:
            return {"ok": False, "reason": "needs_target",
                    "detail": "clash needs a citizen member id",
                    **themed(follow)}
        target = args[0]
        troops = _int(1, -1)
        leaf = lambda: dept.clash(
            tenant, member, target,
            troops=None if troops < 0 else troops,
            now=now, op_id=op_id)
    elif action == "combat_ring_spawn":
        follow = "combat_ring_menu"
        leaf = lambda: dept.spawn_ring(
            tenant, member, _int(0, 1), now=now, op_id=op_id)
    elif action == "combat_ring_join":
        follow = "combat_ring_menu"
        leaf = lambda: dept.join_ring(tenant, member, now=now,
                                      op_id=op_id)
    elif action == "combat_ring_bust":
        follow = "combat_ring_menu"
        leaf = lambda: dept.bust_ring(tenant, member, now=now,
                                      op_id=op_id)
    elif action.startswith("combat_arm_"):
        follow = "combat_defense_menu"
        stance = action.rsplit("_", 1)[1]
        stance = "balanced" if stance == "defense" else stance
        leaf = lambda: dept.arm_defense(
            tenant, member, stance, now=now, op_id=op_id)
    elif action == "combat_resolve_defense":
        follow = "combat_defense_menu"
        leaf = lambda: dept.resolve_defense(
            tenant, member, now=now, op_id=op_id)
    if leaf is None:
        return {"ok": False, "reason": "unknown_combat_action",
                "action": action,
                "actions": sorted(
                    {a.id for spec in COMBAT_MENUS.values()
                     for a in spec["actions"]}
                    | {"armoury", "hire", "militant"})}
    result = leaf()
    result = dict(result)
    result.setdefault("menu", themed(follow))
    return result
