"""Wave-30 department command surface: wave-29 intents, wired.

Wave 29 built the Empire departments (quests/careers, land,
combat, justice/vaults, markets/casino, world) as standalone
systems and declared their command intents for the integrator.
This module is that integrator surface, arena-owned:

* :data:`DEPARTMENT_INTENTS` — every wave-29 intent as ONE
  deduplicated catalog (58 new primaries; overlaps such as
  ``arena_quickstart``/``arena_bail``/``arena_council``/
  ``arena_decree``/``arena_kingmakers`` are single primaries
  whose dispatch composes the departments behind them, never
  two commands fighting over one name).  Declared intents are
  imported from their departments where they exist
  (quests/careers/land/combat/world) so the catalog cannot
  drift from the departments; justice/vaults/markets/casino
  intents are declared here from their integrator docs.
* :class:`DepartmentHub` — constructs the departments beside
  the arena engine (same data dir, same canonical economy),
  persists the snapshot departments (quest/career books,
  markets/casino state) beside arena state, and dispatches
  every primary with tenant/member/role/op_id.  Money moves
  only through the group economy; no department gets a second
  money supply.  Tenant sovereignty holds: the system owner
  is a member in someone else's group (role comes from the
  room, departments enforce their own admin law).
* Buttons: menu-opening primaries return WA buttons/list +
  TG keyboard + numbered text from one model and open a
  tenant+member-bound hub menu session (persisted, expiring);
  numbered/label/id replies and ``arena:<action>`` taps
  dispatch the same leaf.  Native department payloads
  (``mkt:``/``casino:``/``world:``/``justice:``/``vault:``/
  ``land:``/``combat_``) route to their department handlers.

No silent paths: unknown subverbs, missing args and refusals
all answer with usage/reason in words; a department exception
is a named ``department_error`` reply, never a dropped turn.
Fake transports only in tests; no network here.

Wave 31 — core-verb quest feeding.  The hub is where quest
state lives (the persisted QuestBook), so it owns feeding:
:meth:`DepartmentHub.feed_quest_events` takes the events a
core verb proved (``engine.quest_events_for``) or a department
verb proved (:func:`department_quest_events`), auto-starts the
starter + today's daily quest on a member's first mutating
verb (progress banks out of order, never lost because
quickstart came second), and records each event into
``quests.record_event`` under an op_id derived from the
command op_id — a redelivered message replays the quest
receipt, a crash between verb and feed heals on redelivery,
and explore visits dedupe per distinct place per tenant-local
day.  Quest/career replies carry a DYNAMIC quest menu (claim
when claimable, the current step's own command as the next
button, daily, paycheck) instead of a static list, and
``arena_quest claim`` sweeps starter + daily claimable steps.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from ..community.group_economy import canonical_member_key
from .card_delivery import CARD_COMMAND_INTENTS
from .careers import CAREER_COMMAND_INTENTS, CareerBook
from .carnival import CARNIVAL_COMMAND_INTENTS
from .casino import CasinoEngine
from .clock import local_date
from .combat import COMBAT_COMMAND_INTENTS, CombatDepartment, dispatch_combat
from .dice import DICE_COMMAND_INTENTS, DiceTable, parse_dice_args
from .guilds import GUILD_COMMAND_INTENTS
from .justice import Justice
from .land import LAND_COMMANDS, LandOffice, dispatch_land, dispatch_land_action
from .life_sim import LIFE_SIM_INTENTS, LifeSim
from .markets import MarketEngine
from .menu_pagination import PaginatedMenuSession, paginate_menu, session_from_dict, session_to_dict
from .menus import Menu, MenuAction, render_numbered, render_telegram, render_whatsapp
from .motion_card_delivery import MOTION_COMMAND_INTENTS
from .quests import EVENT_ALIASES, QUEST_COMMAND_INTENTS, QuestBook
from .seasonal import SEASONAL_COMMAND_INTENTS
from .tournament import TOURNAMENT_COMMAND_INTENTS
from .vaults import Vaults
from .wave46_saga import SAGA_COMMAND_INTENTS
from .world import WORLD_COMMANDS, World, economy_hooks

__all__ = [
    "DEPARTMENT_INTENTS", "DEPARTMENT_KINDS", "DEPARTMENT_VERBS",
    "DEPARTMENT_MENU_KINDS", "department_catalog_entries",
    "all_catalog_entries", "resolve_department_command",
    "DepartmentHub", "resolve_departments",
    "department_quest_events",
    # wave 33: Life Sim primaries (separate tuple; the wave-29
    # DEPARTMENT_KINDS 60 stay pinned as their own surface)
    "LIFE_INTENTS", "LIFE_KINDS", "LIFE_VERBS",
    "LIFE_MENU_KINDS", "life_catalog_entries",
    # wave 49: Empire primaries (separate tuple; the wave-29
    # DEPARTMENT_KINDS 60 and wave-33 LIFE_KINDS 13 stay pinned
    # as their own surfaces)
    "EMPIRE_INTENTS", "EMPIRE_KINDS", "EMPIRE_VERBS",
    "EMPIRE_MENU_KINDS", "empire_catalog_entries",
    # wave 51: Championship primaries (separate tuple; prior
    # surfaces stay pinned as their own)
    "TOURNAMENT_INTENTS", "TOURNAMENT_KINDS",
    "TOURNAMENT_VERBS", "TOURNAMENT_MENU_KINDS",
    "tournament_catalog_entries",
    # wave 51: Card Atelier primaries (separate tuple; prior
    # surfaces stay pinned as their own)
    "CARD_INTENTS", "CARD_KINDS", "CARD_VERBS",
    "CARD_MENU_KINDS", "card_catalog_entries",
    # Dice table primary (separate tuple; prior surfaces
    # stay pinned as their own)
    "DICE_INTENTS", "DICE_KINDS", "DICE_VERBS",
    "DICE_MENU_KINDS", "dice_catalog_entries",
    # wave 54: Carnival + Guilds primaries (separate tuples;
    # prior surfaces stay pinned as their own)
    "CARNIVAL_INTENTS", "CARNIVAL_KINDS", "CARNIVAL_VERBS",
    "CARNIVAL_MENU_KINDS", "carnival_catalog_entries",
    "GUILD_INTENTS", "GUILD_KINDS", "GUILD_VERBS",
    "GUILD_MENU_KINDS", "guild_catalog_entries",
    # wave 54: Motion Card primaries
    "MOTION_INTENTS", "MOTION_KINDS", "MOTION_VERBS",
    "MOTION_MENU_KINDS", "motion_catalog_entries",
    # wave 55: Saga primaries (wave-46 department integrated)
    "SAGA_INTENTS", "SAGA_KINDS", "SAGA_VERBS",
    "SAGA_MENU_KINDS", "saga_catalog_entries",
    # wave 56: Living Seasonal primaries (wave-55 department
    # integrated)
    "SEASONAL_INTENTS", "SEASONAL_KINDS", "SEASONAL_VERBS",
    "SEASONAL_MENU_KINDS", "seasonal_catalog_entries",
    # Hack-mas canary primary (separate tuple; prior surfaces
    # stay pinned as their own)
    "CANARY_INTENTS", "CANARY_KINDS", "CANARY_VERBS",
    "CANARY_MENU_KINDS", "canary_catalog_entries",
]

# ── catalog ─────────────────────────────────────────────────────

def _intent(name, aliases, args, blurb, department, *,
            phase="any", menu="", admin_only=False,
            mutating=True, menu_opening=False):
    return {"name": name, "verb": name[len("arena_"):],
            "aliases": list(aliases), "args": args,
            "phase": phase, "menu": menu, "blurb": blurb,
            "department": department,
            "admin_only": bool(admin_only),
            "mutating": bool(mutating),
            "menu_opening": bool(menu_opening)}


def _from_declared(declared, department, *, menu_opening=(),
                   read_only=(), admin_only=()):
    out = []
    for d in declared:
        out.append(_intent(
            d["name"], d.get("aliases") or [], d.get("args") or "",
            d.get("blurb") or "", department,
            phase=d.get("phase") or "any",
            menu=d.get("menu") or "",
            admin_only=d["name"] in admin_only,
            mutating=d["name"] not in read_only,
            menu_opening=d["name"] in menu_opening))
    return out


_JUSTICE_INTENTS = (
    _intent("arena_jail", ["jail", "jailstatus"],
            "[status|sentence <member> <minutes> [fine]|"
            "charge <member> <charge>|fine <sentence>|ledger]",
            "Jail status, sentencing, charges, fines, ledger",
            "arena-justice", menu="justice_home",
            menu_opening=True),
    _intent("arena_bail", ["bail"],
            "[quote <sentence>|pay <sentence>|"
            "surrender <sentence>|flames [member]]",
            "Bail quote/pay/surrender (ally may pay); "
            "flames = council bail", "arena-justice",
            menu="justice_home"),
    _intent("arena_appeal", ["appeal2"],
            "<sentence> <grounds>|decide <sentence> "
            "<uphold|overturn|reduce [minutes]>",
            "Appeal a sentence; council decides (separation "
            "of duties)", "arena-justice", menu="justice_home"),
    _intent("arena_pardon", ["pardon"],
            "[request <sentence> [reason]|grant <sentence>|"
            "deny <sentence>]", "Request/grant/deny a pardon",
            "arena-justice", menu="justice_home"),
    _intent("arena_council", ["council"],
            "[ledger|seats|pool|spend [propose <amount> "
            "[to <member>] <purpose>|approve <id>|"
            "reject <id>]|appoint <member>|"
            "remove <member>|decrees]",
            "Council roster + Council of Six Flames "
            "ledger/seats + council pool (paycheck tax) "
            "with governed spend proposals",
            "arena-justice", menu="justice_home",
            menu_opening=True),
    _intent("arena_decree", ["decree"],
            "<kind> <member> [value]|propose <kind> [title]|"
            "vote <id> yes/no|repeal <id>|list",
            "Council decree (Six Flames) or justice decree "
            "proposal/vote", "arena-justice",
            menu="justice_home"),
    _intent("arena_ticket", ["ticket", "support2"],
            "[open <subject>|mine|queue|reply <id> <text>|"
            "resolve <id> <text>|rate <id> <1-5>|reopen <id>]",
            "Support tickets: AI triage, queue, SLA, CSAT",
            "arena-justice", menu="justice_home",
            menu_opening=True),
    _intent("arena_bunker", ["bunker"],
            "[enter|confirm|exit|waitlist|leave|lockdown on/off]",
            "Shelter Bunker: airlock, shelter, waitlist",
            "arena-vaults", menu="vault_home",
            menu_opening=True),
    _intent("arena_safe", ["safe"],
            "[deposit <amount|all|half|25%|50%|75%>|"
            "withdraw <amount|all|half|25%|50%|75%>|statement]",
            "Personal Vault (bank vault; safe alias): bank "
            "vs Àpò pocket — deposit/withdraw "
            "amount|all|half|%, no fee, protected from rob, "
            "inflation and accidental spend",
            "arena-vaults", menu="safe_home",
            menu_opening=True),
    _intent("arena_offshore", ["offshore"],
            "[deposit <amount> <jurisdiction>|withdraw "
            "<amount> [jurisdiction]|yield]",
            "Offshore accounts: jurisdictions, yield, caps",
            "arena-vaults", menu="vault_home"),
    _intent("arena_wire", ["wire"],
            "[quote <member> <amount> [rail]|<member> "
            "<amount> [rail]|list|cancel <id>]",
            "Wires: quote-pinned fees, offshore settlement",
            "arena-vaults", menu="vault_home"),
)

_MARKET_INTENTS = (
    _intent("arena_casino", ["casino"],
            "[slots|dice|odds|crash|stats|rules|limits|exclude]",
            "Casino floor menu: slots, dice, crash, odds books",
            "arena-casino", menu="casino_home",
            menu_opening=True),
    _intent("arena_slots", ["slots2"], "<stake>",
            "Spin the slots (published RTP, progressive pool)",
            "arena-casino", menu="casino_home"),
    _intent("arena_odds", ["odds"],
            "[books|bet <book> <outcome> <stake>]",
            "Odds books: disclosed overround, escrowed stakes",
            "arena-casino", menu="casino_home",
            menu_opening=True),
    _intent("arena_crash", ["crash"],
            "[open|bet <stake> [auto]|cashout|settle]",
            "Crash rounds: committed point, auto-cashout",
            "arena-casino", menu="casino_home"),
    _intent("arena_rich_list", ["rich_list", "richlist"], "",
            "Rich List wealth ranking (published edition)",
            "arena-markets", menu="markets_home",
            mutating=False, menu_opening=True),
    _intent("arena_news", ["marketnews"], "[limit]",
            "Market news feed (regimes, shocks, briefings)",
            "arena-markets", menu="markets_home",
            mutating=False, menu_opening=True),
    _intent("arena_kingmakers", ["kingmakers"], "",
            "Kingmakers + Rich List: graduates and influence",
            "arena-markets", menu="markets_home",
            mutating=False, menu_opening=True),
)

_WORLD_EXTRA = {  # world intents not already claimed above
    "arena_world": (["world2"], True, False),
    "arena_register_world": (["register_world"], False, True),
    "arena_travel": (["travel"], False, True),
    "arena_relocate": (["relocate"], False, True),
    "arena_passport2": (["passport2"], False, True),
    "arena_visa2": (["visa2"], False, True),
    "arena_pass": (["pass"], True, True),
    "arena_titles": (["titles"], False, False),
}


def _build_intents() -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}

    def add(row):
        prior = seen.get(row["name"])
        if prior is not None:
            # one primary, composed departments: merge aliases
            for alias in row["aliases"]:
                if alias not in prior["aliases"]:
                    prior["aliases"].append(alias)
            return
        seen[row["name"]] = row
        rows.append(row)

    for row in _from_declared(
            QUEST_COMMAND_INTENTS, "arena-quests",
            menu_opening={"arena_quest", "arena_quickstart"}):
        add(row)
    for row in _from_declared(
            CAREER_COMMAND_INTENTS, "arena-careers",
            read_only={"arena_paycheck", "arena_promotion"}):
        add(row)
    for row in _from_declared(
            LAND_COMMANDS, "arena-land",
            menu_opening={"arena_land", "arena_districts"},
            read_only={"arena_land", "arena_districts",
                       "arena_plots", "arena_myplots",
                       "arena_landbarons"},
            admin_only={"arena_landconfig"}):
        add(row)
    for row in _from_declared(
            COMBAT_COMMAND_INTENTS, "arena-combat",
            menu_opening={"arena_combat", "arena_boss",
                          "arena_contracts", "arena_armoury",
                          "arena_hire", "arena_ring",
                          "arena_defense"}):
        add(row)
    for row in _JUSTICE_INTENTS:
        add(dict(row))
    for row in _MARKET_INTENTS:
        add(dict(row))
    for d in WORLD_COMMANDS:
        if d["name"] not in _WORLD_EXTRA:
            continue  # council/decree/bail/kingmakers composed
        aliases, opening, mutating = _WORLD_EXTRA[d["name"]]
        add(_intent(d["name"], aliases, d.get("args") or "",
                    d.get("blurb") or "", "arena-world",
                    menu="world_home", mutating=mutating,
                    menu_opening=opening))
    return tuple(rows)


DEPARTMENT_INTENTS: tuple[dict[str, Any], ...] = _build_intents()
DEPARTMENT_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in DEPARTMENT_INTENTS)
DEPARTMENT_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in DEPARTMENT_INTENTS)
DEPARTMENT_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in DEPARTMENT_INTENTS if e["menu_opening"])
assert len(DEPARTMENT_KINDS) == len(set(DEPARTMENT_KINDS)), \
    "department primaries must be unique"
assert len(DEPARTMENT_VERBS) == len(set(DEPARTMENT_VERBS)), \
    "department verbs must be unique"

# ── Life Sim catalog (wave 33) ────────────────────────────────
# Imported from the department declaration (LIFE_SIM_INTENTS)
# so the catalog cannot drift; 13 primaries, arena_life opens
# the life menu.  Bare aliases (life/needs/study/gigs/business/
# transport…) are NOT registered as bare kinds — several collide
# with existing kinds (/life, /market…); they resolve only in
# the /arena namespace (binding._LIFE_VERBS).
LIFE_INTENTS: tuple[dict[str, Any], ...] = tuple(_from_declared(
    LIFE_SIM_INTENTS, "arena-life",
    menu_opening={"arena_life"}))
LIFE_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in LIFE_INTENTS)
LIFE_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in LIFE_INTENTS)
LIFE_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in LIFE_INTENTS if e["menu_opening"])
assert len(LIFE_KINDS) == len(set(LIFE_KINDS))
assert not (set(LIFE_KINDS) & set(DEPARTMENT_KINDS)), \
    "life primary collides with a department primary"


# ── Empire catalog (wave 49) ─────────────────────────────────
# The 19 wave-48 Empire primaries, wired the wave-33 way: a
# separate tuple pinned against empire's integrator
# bundle (catalog/control/parity) by tests, dispatched by
# DepartmentHub._empire into ONE persisted EmpireWorld per
# arena store (tenant-isolated inside the world; the global
# land pool is the one shared surface, by design).  Bare verbs
# are NOT registered (work/land/pass/council… belong to existing
# kinds); the /arena empire* namespace routes through
# arena.binding.  Every primary opens the empire menu
# (WA buttons/list + TG keyboard + numbered), so every reply
# is tappable and no surface is silent.  The Paystack leg is
# fake/sandbox by construction and labelled fake in replies.
def _empire_intent(name, args, blurb, *, phase="any",
                     mutating=True):
    return _intent(name, [], args, blurb, "arena-empire",
                   phase=phase, menu="empire_home",
                   mutating=mutating, menu_opening=True)


EMPIRE_INTENTS: tuple[dict[str, Any], ...] = (
    _empire_intent("arena_empire", "",
                     "Empire home (buttons + numbered)",
                     mutating=False),
    _empire_intent("arena_empire_work", "[all|<n>]",
                     "Work shifts: one, all, or <n> "
                     "(daily cap, daytime)",
                     phase="day"),
    _empire_intent("arena_empire_paytax", "[amount]",
                     "Pay accrued tax"),
    _empire_intent("arena_empire_transport", "",
                     "Ride transport / fares", phase="day"),
    _empire_intent("arena_empire_garage",
                     "[okada|keke|bus|truck|upgrade|renew]",
                     "Garage: buy/upgrade vehicle, renew "
                     "licence (transport fare share)",
                     phase="day"),
    _empire_intent("arena_empire_promotion", "",
                     "Promotion exam"),
    _empire_intent("arena_empire_quest", "[claim]",
                     "Generated quest"),
    _empire_intent("arena_empire_collect", "",
                     "Collect pending + rent", phase="day"),
    _empire_intent("arena_empire_deposit",
                     "<amount|all|half|percent> [bank|vault|safe]",
                     "Deposit pocket to Personal Vault (bank); "
                     "safe is a plain alias"),
    _empire_intent("arena_empire_land",
                     "[buy <district> [qty] [bulk]]",
                     "Global land board / sold-out"),
    _empire_intent(
        "arena_empire_auction",
        "[open <district>|bid <id> <amount>|settle <id>]",
        "Land auctions (escrow)"),
    _empire_intent("arena_empire_rentinfo", "",
                     "Rent breakdown", mutating=False),
    _empire_intent("arena_empire_pass",
                     "[silver|gold|diamond]", "Pass tiers",
                     mutating=False),
    _empire_intent(
        "arena_empire_checkout",
        "<silver|gold|diamond>|confirm <ref> [1|2]",
        "Pass checkout (fake Paystack)"),
    _empire_intent("arena_empire_bunker",
                     "[stash|retrieve <diamonds>]",
                     "Diamond Strongroom: stash/retrieve diamonds"),
    _empire_intent("arena_empire_safe",
                     "[deposit|withdraw <amount|all|half|percent>"
                     "|statement]",
                     "Personal Vault (bank) vs Àpò Purse pocket; "
                     "safe is a plain alias, upgrade retired"),
    _empire_intent("arena_empire_council",
                     "[appoint [member]]", "Council of Six"),
    _empire_intent(
        "arena_empire_decree",
        "[propose <tax_rate|rent_cap|amnesty|restock> "
        "[value]|vote <id>]",
        "Decrees"),
    _empire_intent("arena_empire_hub",
                     "[gun <pistol|shotgun|rifle>|ammo <1|2|3> "
                     "[packs]|rob <member>|shoot <member>|"
                     "defence [stance]]",
                     "Contracts, mine & arms board [gun|ammo|"
                     "rob|shoot|defence]"),
    _empire_intent("arena_empire_mercenary", "[tier] [days]",
                     "Hire mercenary from Empire wallet"),
    _empire_intent("arena_empire_vest", "[tier]",
                     "Buy vest from Empire wallet"),
    _empire_intent("arena_empire_mine",
                     "[sell <ember|river|star|all> "
                     "<qty|all>|board]",
                     "Mine ore + diamonds; sell ore [sell "
                     "<ore|all> <qty|all>|board]"),
    _empire_intent("arena_empire_index",
                     "[long|short <margin> <leverage>"
                     "|close <id>|check]",
                     "Devon Index paper leverage (live oracle, "
                     "stale refusal)"),
    _empire_intent(
        "arena_empire_bail",
        "[<member>|pardon <member>|jail <member> [hours]]",
        "Bail / pardon"),
)
EMPIRE_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in EMPIRE_INTENTS)
EMPIRE_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in EMPIRE_INTENTS)
EMPIRE_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in EMPIRE_INTENTS if e["menu_opening"])
assert len(EMPIRE_KINDS) == 24
assert len(set(EMPIRE_KINDS)) == 24
assert not (set(EMPIRE_KINDS) & set(DEPARTMENT_KINDS)), \
    "empire primary collides with a department primary"
assert not (set(EMPIRE_KINDS) & set(LIFE_KINDS)), \
    "empire primary collides with a life primary"


# ── Championship catalog (wave 51) ───────────────────────────
# The 8 wave-50 tournament primaries, wired the wave-33/49
# way: a separate tuple imported from the department
# declaration (TOURNAMENT_COMMAND_INTENTS) so the catalog
# cannot drift, dispatched by DepartmentHub._tournament into
# ONE persisted TournamentHall per arena store (tenant-
# isolated inside the hall, bound to the canonical ledger).
# Bare aliases (cup/cup_enter/…) resolve only in the /arena
# namespace (binding._TOURNAMENT_VERBS); every primary opens
# the championship menu (dynamic enter/back/tactic buttons +
# numbered), so every reply is tappable and never silent.
TOURNAMENT_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _from_declared(
        TOURNAMENT_COMMAND_INTENTS, "arena-tournament",
        menu_opening={c["name"]
                      for c in TOURNAMENT_COMMAND_INTENTS},
        read_only={"arena_tournament",
                   "arena_tournament_bracket",
                   "arena_tournament_honours"}))
TOURNAMENT_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in TOURNAMENT_INTENTS)
TOURNAMENT_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in TOURNAMENT_INTENTS)
TOURNAMENT_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in TOURNAMENT_INTENTS
    if e["menu_opening"])
assert len(TOURNAMENT_KINDS) == 8
assert len(set(TOURNAMENT_KINDS)) == 8
assert not (set(TOURNAMENT_KINDS) & set(DEPARTMENT_KINDS)), \
    "tournament primary collides with a department primary"
assert not (set(TOURNAMENT_KINDS) & set(LIFE_KINDS)), \
    "tournament primary collides with a life primary"
assert not (set(TOURNAMENT_KINDS) & set(EMPIRE_KINDS)), \
    "tournament primary collides with an empire primary"


# ── Card Atelier catalog (wave 51) ───────────────────────────
# The three atelier primaries, imported from card_delivery's
# declaration so the catalog cannot drift.  Read-only and
# menu-opening: every reply carries the generated card packet
# (PNG or labelled absence) + WA buttons/TG keyboard/numbered.
# Bare verbs are NOT registered (land/rich_list belong to
# existing primaries); /arena land_card|rich_list_card|
# tournament_card routes through arena.binding.
CARD_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _intent(e["name"], e["aliases"], e["args"], e["blurb"],
            "arena-card-atelier", phase=e["phase"],
            menu=e["menu"], mutating=False, menu_opening=True)
    for e in CARD_COMMAND_INTENTS)
CARD_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in CARD_INTENTS)
CARD_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in CARD_INTENTS)
CARD_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in CARD_INTENTS if e["menu_opening"])
assert len(CARD_KINDS) == 3
assert not (set(CARD_KINDS) & set(DEPARTMENT_KINDS)), \
    "card primary collides with a department primary"
assert not (set(CARD_KINDS) & set(LIFE_KINDS)), \
    "card primary collides with a life primary"
assert not (set(CARD_KINDS) & set(EMPIRE_KINDS)), \
    "card primary collides with an empire primary"
assert not (set(CARD_KINDS) & set(TOURNAMENT_KINDS)), \
    "card primary collides with a tournament primary"


# ── Dice table catalog ───────────────────────────────────────
# The one dice primary the Rich List card declared, imported
# from dice.py's declaration so the catalog cannot drift.
# Mutating and menu-opening: every reply carries stake buttons
# + numbered text; money settles on the casino house/ledger
# (DiceTable composes CasinoEngine).  Bare "dice" resolves
# only in the /arena namespace (binding._DICE_VERBS).
DICE_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _intent(e["name"], e["aliases"], e["args"], e["blurb"],
            "arena-casino", phase=e["phase"],
            menu=e["menu"], mutating=True, menu_opening=True)
    for e in DICE_COMMAND_INTENTS)
DICE_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in DICE_INTENTS)
DICE_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in DICE_INTENTS)
DICE_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in DICE_INTENTS if e["menu_opening"])
assert DICE_KINDS == ("arena_dice",)
assert not (set(DICE_KINDS) & set(DEPARTMENT_KINDS)), \
    "dice primary collides with a department primary"
assert not (set(DICE_KINDS) & set(LIFE_KINDS)), \
    "dice primary collides with a life primary"
assert not (set(DICE_KINDS) & set(EMPIRE_KINDS)), \
    "dice primary collides with an empire primary"
assert not (set(DICE_KINDS) & set(TOURNAMENT_KINDS)), \
    "dice primary collides with a tournament primary"
assert not (set(DICE_KINDS) & set(CARD_KINDS)), \
    "dice primary collides with a card primary"


# ── Carnival catalog (wave 54) ───────────────────────────────
# The 8 wave-53 carnival primaries, wired the wave-51 way: a
# separate tuple imported from the department declaration
# (CARNIVAL_COMMAND_INTENTS) so the catalog cannot drift,
# dispatched by DepartmentHub._carnival into ONE persisted
# CarnivalGrounds per arena store (tenant-isolated inside
# the grounds, bound to the canonical ledger).  Bare aliases
# (carnival/fair/fair_*) resolve only in the /arena namespace
# (binding._CARNIVAL_VERBS); every primary opens the
# carnival menu (dynamic pass/stall/game/cheer/tip buttons +
# numbered), so every reply is tappable and never silent.
CARNIVAL_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _from_declared(
        CARNIVAL_COMMAND_INTENTS, "arena-carnival",
        menu_opening={c["name"]
                      for c in CARNIVAL_COMMAND_INTENTS},
        read_only={"arena_carnival",
                   "arena_carnival_board"}))
CARNIVAL_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in CARNIVAL_INTENTS)
CARNIVAL_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in CARNIVAL_INTENTS)
CARNIVAL_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in CARNIVAL_INTENTS
    if e["menu_opening"])
assert len(CARNIVAL_KINDS) == 8
assert len(set(CARNIVAL_KINDS)) == 8
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS):
    assert not (set(CARNIVAL_KINDS) & set(_prior)), \
        "carnival primary collides with a prior primary"


# ── Guilds catalog (wave 54) ─────────────────────────────────
# The 9 wave-53 guild primaries, same discipline: imported
# from GUILD_COMMAND_INTENTS, dispatched by
# DepartmentHub._guild into ONE persisted GuildHall per
# arena store (tenant-isolated inside the hall, bound to
# the canonical ledger wave 54).  Bare aliases
# (guild/guilds/guild_*) resolve only in the /arena
# namespace (binding._GUILD_VERBS); every primary opens the
# guild menu (dynamic found/join/contribute/claim/rally
# buttons + numbered).
GUILD_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _from_declared(
        GUILD_COMMAND_INTENTS, "arena-guilds",
        menu_opening={c["name"]
                      for c in GUILD_COMMAND_INTENTS},
        read_only={"arena_guild", "arena_guild_board"}))
GUILD_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in GUILD_INTENTS)
GUILD_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in GUILD_INTENTS)
GUILD_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in GUILD_INTENTS if e["menu_opening"])
assert len(GUILD_KINDS) == 9
assert len(set(GUILD_KINDS)) == 9
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS,
               CARNIVAL_KINDS):
    assert not (set(GUILD_KINDS) & set(_prior)), \
        "guild primary collides with a prior primary"

# ── Motion Cards catalog (wave 54) ───────────────────────────
MOTION_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _intent(e["name"], e["aliases"], e["args"], e["blurb"],
            "designux-motion-cards", phase=e["phase"],
            menu=e["menu"], mutating=False, menu_opening=True)
    for e in MOTION_COMMAND_INTENTS)
MOTION_KINDS: tuple[str, ...] = tuple(e["name"] for e in MOTION_INTENTS)
MOTION_VERBS: tuple[str, ...] = tuple(e["verb"] for e in MOTION_INTENTS)
MOTION_MENU_KINDS: frozenset[str] = frozenset(MOTION_KINDS)
assert len(MOTION_KINDS) == 2
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS,
               CARNIVAL_KINDS, GUILD_KINDS):
    assert not (set(MOTION_KINDS) & set(_prior))


# ── Saga catalog (wave 55) ───────────────────────────────────
# The 5 wave-46 saga primaries, imported from the department
# declaration so the catalog cannot drift.  Binding routes
# them through wave-47 saga routing (chapter-bound stance
# taps, exactly-once); the hub delegates to the same route so
# department actions/sessions agree.  Every reply opens the
# saga menu.  Before wave 55 these primaries existed only as
# a routing bundle nobody plugged in: /arena saga fell
# through to the content arena and /arena_saga did not parse.
SAGA_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _from_declared(
        SAGA_COMMAND_INTENTS, "arena-saga",
        menu_opening={c["name"]
                      for c in SAGA_COMMAND_INTENTS},
        read_only={"arena_saga", "arena_saga_rep",
                   "arena_saga_npc", "arena_saga_history"}))
SAGA_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in SAGA_INTENTS)
SAGA_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in SAGA_INTENTS)
SAGA_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in SAGA_INTENTS if e["menu_opening"])
assert len(SAGA_KINDS) == 5
assert len(set(SAGA_KINDS)) == 5
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS,
               CARNIVAL_KINDS, GUILD_KINDS, MOTION_KINDS):
    assert not (set(SAGA_KINDS) & set(_prior)), \
        "saga primary collides with a prior primary"


# ── Living Seasonal catalog (wave 56) ────────────────────────
# The 16 seasonal primaries (9 wave-55/56 + 7 wave-57
# deep), imported from the
# department declaration (SEASONAL_COMMAND_INTENTS) so the
# catalog cannot drift, dispatched by DepartmentHub._seasonal
# into ONE persisted SeasonalGrounds per arena store
# (tenant-isolated inside the grounds; reward legs posted by
# the hub through the canonical ledger, treasury-funded,
# exactly once by leg op_id).  Bare aliases (seasonal/
# holidays/christmas_eve*) resolve only in the /arena
# namespace (binding._SEASONAL_VERBS); every primary opens
# the seasonal menu (dynamic join-the-live-observance and
# equip-an-owned-title buttons + numbered), refusals
# included, so every reply is tappable and never silent.
SEASONAL_INTENTS: tuple[dict[str, Any], ...] = tuple(
    _from_declared(
        SEASONAL_COMMAND_INTENTS, "arena-seasonal",
        menu_opening={c["name"]
                      for c in SEASONAL_COMMAND_INTENTS},
        read_only={"arena_seasonal",
                   "arena_seasonal_calendar",
                   "arena_seasonal_next",
                   "arena_seasonal_stage",
                   "arena_seasonal_board",
                   "arena_christmas_eve",
                   "arena_seasonal_economy",
                   "arena_seasonal_countdown"}))
SEASONAL_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in SEASONAL_INTENTS)
SEASONAL_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in SEASONAL_INTENTS)
SEASONAL_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in SEASONAL_INTENTS if e["menu_opening"])
assert len(SEASONAL_KINDS) == 16
assert len(set(SEASONAL_KINDS)) == 16
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS,
               CARNIVAL_KINDS, GUILD_KINDS, MOTION_KINDS,
               SAGA_KINDS):
    assert not (set(SEASONAL_KINDS) & set(_prior)), \
        "seasonal primary collides with a prior primary"


# ── Canary catalog (Hack-mas) ────────────────────────────────
# The one canary primary: the judge-sabotage demo organ
# (tools.devon_canary, already wired as registry tool + HTTP)
# finally gets its tappable departments door.  Menu-opening:
# every reply carries judge/verify/quarantine/latency buttons
# + numbered text.  The artifact is scoped per tenant+member
# at dispatch, so a group tap can never sabotage another
# member's demo.  Bare "canary" resolves only in the /arena
# namespace (binding._CANARY_VERBS).
CANARY_INTENTS: tuple[dict[str, Any], ...] = (
    _intent("arena_canary", ["canary", "judge_canary"],
            "[judge [flip_byte|truncate|swap|delete|"
            "forge_manifest|replay_receipt|tamper_vault]|"
            "seal|verify|sabotage <mode>|repair|receipts|"
            "verify_chain|latency|quarantine|status]",
            "Canary judge demo: seal, sabotage, catch, repair, "
            "reexecute identical — tappable",
            "arena-canary", menu="canary_home",
            mutating=True, menu_opening=True),
)
CANARY_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in CANARY_INTENTS)
CANARY_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in CANARY_INTENTS)
CANARY_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in CANARY_INTENTS if e["menu_opening"])
assert CANARY_KINDS == ("arena_canary",)
for _prior in (DEPARTMENT_KINDS, LIFE_KINDS, EMPIRE_KINDS,
               TOURNAMENT_KINDS, CARD_KINDS, DICE_KINDS,
               CARNIVAL_KINDS, GUILD_KINDS, MOTION_KINDS,
               SAGA_KINDS, SEASONAL_KINDS):
    assert not (set(CANARY_KINDS) & set(_prior)), \
        "canary primary collides with a prior primary"


def canary_catalog_entries() -> list[dict[str, Any]]:
    """Canary intent as integrator catalog data, same shape
    as ``department_catalog_entries``."""
    entries = []
    for e in CANARY_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def saga_catalog_entries() -> list[dict[str, Any]]:
    """Saga intents as integrator catalog data, same shape
    as ``department_catalog_entries``."""
    entries = []
    for e in SAGA_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def department_catalog_entries() -> list[dict[str, Any]]:
    """Wave-29 department intents as integrator catalog data,
    same shape as ``commands.catalog_entries``."""
    entries = []
    for e in DEPARTMENT_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def life_catalog_entries() -> list[dict[str, Any]]:
    """Life Sim intents as integrator catalog data, same shape
    as ``department_catalog_entries``."""
    entries = []
    for e in LIFE_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def empire_catalog_entries() -> list[dict[str, Any]]:
    """Empire intents as integrator catalog data, same shape
    as ``department_catalog_entries``."""
    entries = []
    for e in EMPIRE_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
            "fake_payment": True,
        })
    return entries


def tournament_catalog_entries() -> list[dict[str, Any]]:
    """Championship intents as integrator catalog data, same
    shape as ``department_catalog_entries``."""
    entries = []
    for e in TOURNAMENT_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def card_catalog_entries() -> list[dict[str, Any]]:
    """Card Atelier intents as integrator catalog data, same
    shape as ``department_catalog_entries``."""
    entries = []
    for e in CARD_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
            "fake_legs": True,
        })
    return entries


def dice_catalog_entries() -> list[dict[str, Any]]:
    """Dice table intent as integrator catalog data, same
    shape as ``department_catalog_entries``."""
    entries = []
    for e in DICE_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def carnival_catalog_entries() -> list[dict[str, Any]]:
    """Carnival intents as integrator catalog data, same
    shape as ``department_catalog_entries``."""
    entries = []
    for e in CARNIVAL_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def guild_catalog_entries() -> list[dict[str, Any]]:
    """Guild intents as integrator catalog data, same shape
    as ``department_catalog_entries``."""
    entries = []
    for e in GUILD_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries



def motion_catalog_entries() -> list[dict[str, Any]]:
    from .motion_card_delivery import catalog_entries
    return catalog_entries()


def seasonal_catalog_entries() -> list[dict[str, Any]]:
    """Seasonal intents as integrator catalog data, same
    shape as ``department_catalog_entries``."""
    entries = []
    for e in SEASONAL_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
            "example": f"/arena {e['verb']}",
            "handler": "nomorals.arena.departments."
                       "DepartmentHub.dispatch",
            "scope": "group",
        })
    return entries


def all_catalog_entries() -> list[dict[str, Any]]:
    """Core + department 58 + Life Sim 13 + Empire 19 +
    Championship 8 + Card Atelier 3 + Dice table 1 +
    Carnival 8 + Guilds 9 + Motion Cards 2 + Saga 5 +
    Living Seasonal 16 + Canary 1, one catalog."""
    from .commands import catalog_entries
    return (catalog_entries() + department_catalog_entries()
            + life_catalog_entries()
            + empire_catalog_entries()
            + tournament_catalog_entries()
            + card_catalog_entries()
            + dice_catalog_entries()
            + carnival_catalog_entries()
            + guild_catalog_entries()
            + motion_catalog_entries()
            + saga_catalog_entries()
            + seasonal_catalog_entries()
            + canary_catalog_entries())


_BY_TOKEN: dict[str, str] = {}
for _e in DEPARTMENT_INTENTS:
    _BY_TOKEN[_e["name"]] = _e["name"]
    _BY_TOKEN[_e["verb"]] = _e["name"]
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in LIFE_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in EMPIRE_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
for _e in TOURNAMENT_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in CARD_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in DICE_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in CARNIVAL_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in GUILD_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in MOTION_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in SAGA_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in SEASONAL_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
for _e in CANARY_INTENTS:
    _BY_TOKEN.setdefault(_e["name"], _e["name"])
    _BY_TOKEN.setdefault(_e["verb"], _e["name"])
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
# Wave-49 naming: pre-rename command names stay resolvable as
# hidden aliases to the same leaf — never catalogued, never in
# help/menus (git history).
for _e in EMPIRE_INTENTS:
    _BY_TOKEN.setdefault(
        _e["name"].replace("arena_empire", "arena_septorch"),
        _e["name"])
    _BY_TOKEN.setdefault(
        _e["verb"].replace("empire", "septorch"), _e["name"])
_BY_TOKEN.setdefault("lagoslife", "arena_life")
# Wave-50 naming: pre-rename rich-list names, hidden aliases.
_BY_TOKEN.setdefault("arena_forbes", "arena_rich_list")
_BY_TOKEN.setdefault("forbes", "arena_rich_list")
_BY_NAME = {e["name"]: e
            for e in DEPARTMENT_INTENTS + LIFE_INTENTS
            + EMPIRE_INTENTS + TOURNAMENT_INTENTS
            + CARD_INTENTS + DICE_INTENTS
            + CARNIVAL_INTENTS + GUILD_INTENTS + MOTION_INTENTS
            + SAGA_INTENTS + SEASONAL_INTENTS + CANARY_INTENTS}


def resolve_department_command(token: Any) -> dict[str, Any] | None:
    raw = str(token or "").strip().lower().lstrip("/")
    raw = raw.split("@")[0]
    name = _BY_TOKEN.get(raw)
    return dict(_BY_NAME[name]) if name else None


# ── menus ───────────────────────────────────────────────────────
# (action_id, label, command, preset_args) — action ids are
# unique across department menus so an arena:<id> tap resolves
# without guessing which menu minted it.
_MENUS: dict[str, tuple[str, tuple[tuple[str, str, str, str],
                                   ...]]] = {
    "quest_menu": ("🎯 Quests & career", (
        ("quest_status", "🎯 Quest progress", "arena_quest", ""),
        ("quest_claim", "🎁 Claim step", "arena_quest", "claim"),
        ("quest_daily", "📅 Daily quest", "arena_quest", "daily"),
        ("quickstart", "🚀 Quickstart", "arena_quickstart", ""),
        ("register", "🪪 Register", "arena_register", ""),
        ("paycheck", "💵 Paycheck", "arena_paycheck", ""),
        ("promotion", "📈 Promotion", "arena_promotion", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "justice_home": ("⚖️ Justice & support", (
        ("jail", "🔒 Jail status", "arena_jail", ""),
        ("bail", "💸 Bail", "arena_bail", ""),
        ("appeal", "📜 Appeal", "arena_appeal", ""),
        ("pardon", "🕊 Pardon", "arena_pardon", ""),
        ("council", "🏛 Council", "arena_council", ""),
        ("council_pool", "🏛 Council pool", "arena_council",
         "pool"),
        ("decree", "📣 Decrees", "arena_decree", "list"),
        ("ticket", "🎫 Support ticket", "arena_ticket", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "vault_home": ("🏦 Vaults & Shelter Bunker", (
        ("bunker", "🛡 Shelter Bunker", "arena_bunker", ""),
        ("safe", "🏦 Personal Vault", "arena_safe", ""),
        ("offshore", "🌍 Offshore", "arena_offshore", ""),
        ("wire", "💸 Wire", "arena_wire", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "safe_home": ("🏦 Personal Vault", (
        ("safe_deposit_all", "🏦 Deposit all",
         "arena_safe", "deposit all"),
        ("safe_deposit_half", "🏦 Deposit half",
         "arena_safe", "deposit half"),
        ("safe_withdraw_all", "👛 Withdraw all",
         "arena_safe", "withdraw all"),
        ("safe_withdraw_half", "👛 Withdraw half",
         "arena_safe", "withdraw half"),
        ("safe_statement", "🧾 Statement",
         "arena_safe", "statement"),
        ("safe_vaults_home", "⬅ Vaults home",
         "arena_safe", "vaults"),
    )),
    "casino_home": ("🎰 Casino", (
        ("casino", "🎰 Casino floor", "arena_casino", ""),
        ("slots", "🎰 Slots", "arena_slots", ""),
        ("dice", "🎲 Dice", "arena_dice", ""),
        ("odds", "📊 Odds books", "arena_odds", ""),
        ("crash", "📈 Crash", "arena_crash", ""),
        ("rich_list", "💰 Rich List", "arena_rich_list", ""),
        ("kingmakers", "👑 Kingmakers", "arena_kingmakers", ""),
        ("marketnews", "📰 Market news", "arena_news", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "markets_home": ("📈 Markets+", (
        ("rich_list", "💰 Rich List", "arena_rich_list", ""),
        ("card_rich_list", "🖼 Rich List card",
         "arena_rich_list_card", ""),
        ("card_tournament", "🏆 Tournament card",
         "arena_tournament_card", ""),
        ("card_land", "🏞 Land card", "arena_land_card", ""),
        ("kingmakers", "👑 Kingmakers", "arena_kingmakers", ""),
        ("marketnews", "📰 Market news", "arena_news", ""),
        ("casino", "🎰 Casino", "arena_casino", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "world_home": ("🌍 World", (
        ("world", "🌍 My world", "arena_world", ""),
        ("register_world", "🪪 Register (world)",
         "arena_register_world", ""),
        ("travel", "✈️ Travel", "arena_travel", ""),
        ("pass", "🎟 Pass tiers", "arena_pass", ""),
        ("council", "🏛 Council", "arena_council", ""),
        ("kingmakers", "👑 Kingmakers", "arena_kingmakers", ""),
        ("titles", "🏅 Titles", "arena_titles", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 33: Life Sim menu — the department's own 10 actions
    # (life_sim.menu), same ids so native payloads align;
    # study/politics ride their primaries (WA list cap is 10).
    "life_menu": ("🏙 Life", (
        ("life_needs", "❤️ Needs", "arena_life_needs", ""),
        ("life_career", "💼 Career", "arena_life_career", ""),
        ("life_gigs", "🧰 Gigs", "arena_life_gigs", ""),
        ("life_market", "🛒 Market", "arena_life_market", ""),
        ("life_home", "🏠 Home", "arena_life_home", ""),
        ("life_business", "🏪 Business", "arena_life_business", ""),
        ("life_transport", "🚌 Transport",
         "arena_life_transport", ""),
        ("life_bank", "🏦 Bank", "arena_life_bank", ""),
        ("life_missions", "🔥 Hustle missions",
         "arena_life_missions", ""),
        ("life_gems", "💎 Gem hunt", "arena_life_gems", ""),
    )),
    # wave 49: Empire home — the wave-48 hub action ids
    # (empire_*) so world-rendered taps and hub sessions agree;
    # WA list cap is 10, the rest ride their primaries.
    "empire_home": ("🌍 Empire", (
        ("empire_work", "💼 Work all shifts",
         "arena_empire_work", "all"),
        ("empire_paytax", "🧾 Pay tax", "arena_empire_paytax", ""),
        ("empire_transport", "🚌 Ride transport",
         "arena_empire_transport", ""),
        ("empire_quest", "🗺 My quest", "arena_empire_quest", ""),
        ("empire_collect", "💰 Collect", "arena_empire_collect", ""),
        ("empire_land", "🏞 Global land", "arena_empire_land", ""),
        ("empire_auction", "🔨 Auctions",
         "arena_empire_auction", ""),
        ("empire_pass", "🎟 Pass (fake)", "arena_empire_pass", ""),
        ("empire_hub", "🛡 Contracts & Mine",
         "arena_empire_hub", ""),
        ("empire_home", "🌍 Empire home", "arena_empire", ""),
    )),
    # Dice table home — static fallback ids; live replies
    # carry the table's dynamic stake actions (dice_<pick>_
    # <stake>) with the same dice_rules/dice_audit ids.
    "dice_home": ("🎲 Dice table", (
        ("dice", "🎲 Dice table", "arena_dice", ""),
        ("dice_rules", "📜 Dice rules & prices",
         "arena_dice", "rules"),
        ("dice_audit", "🔎 Fair-RNG audit",
         "arena_dice", "audit"),
        ("casino", "🎰 Casino floor", "arena_casino", ""),
        ("rich_list_card", "💰 Rich List card",
         "arena_rich_list_card", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 51: Championship home — static fallback ids; live
    # replies carry the hall's dynamic actions (enter/back a
    # named entrant/tactic) with the same cup_* ids.
    "tournament_home": ("🏆 Championship", (
        ("cup_enter", "🏆 Enter", "arena_tournament_enter", ""),
        ("cup_back", "🎟 Back an entrant",
         "arena_tournament_bet", ""),
        ("cup_bracket", "🗂 Bracket",
         "arena_tournament_bracket", ""),
        ("cup_honours", "🏅 Hall of fame",
         "arena_tournament_honours", ""),
        ("cup_advance", "▶ Play due rounds",
         "arena_tournament_advance", ""),
        ("cup_home", "🏆 Championship", "arena_tournament", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 54: Carnival home — static fallback ids; live
    # replies carry the grounds' dynamic actions (named
    # stalls/games/acts) with the same carnival_* ids.
    "carnival_home": ("🎪 Carnival", (
        ("carnival_pass", "🎟 Pass", "arena_carnival_pass", ""),
        ("carnival_stalls", "🛍 Stalls",
         "arena_carnival_stalls", ""),
        ("carnival_games", "🎯 Games",
         "arena_carnival_games", ""),
        ("carnival_shows", "🎭 Stage acts",
         "arena_carnival_shows", ""),
        ("carnival_quest", "🗺 Fair quest",
         "arena_carnival_quest", ""),
        ("carnival_board", "🏅 Scoreboard",
         "arena_carnival_board", ""),
        ("carnival_advance", "▶ Run due slots",
         "arena_carnival_advance", ""),
        ("carnival_home", "🎪 Carnival", "arena_carnival", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 54: Guild hall home — static fallback ids; live
    # replies carry the hall's dynamic actions (join a named
    # guild, contribute, claim, rally) with the same guild_*
    # ids.  Treasury/war/diplomacy status ids are read-only
    # leaves (never a surprise money tap after expiry).
    "guild_home": ("⚜ Guild hall", (
        ("guild_found", "⚜ Found a guild",
         "arena_guild_found", ""),
        ("guild_treasury_status", "🪙 Treasury",
         "arena_guild_treasury", "status"),
        ("guild_quests", "📜 Quest board",
         "arena_guild_quests", ""),
        ("guild_war_status", "⚔ Wars", "arena_guild_war", ""),
        ("guild_diplomacy_status", "🕊 Diplomacy",
         "arena_guild_diplomacy", ""),
        ("guild_board", "🏆 Guild leaderboard",
         "arena_guild_board", ""),
        ("guild_home", "⚜ Guild hall", "arena_guild", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 55: Saga home — static fallback ids; live replies
    # carry the chapter's dynamic stance actions with the
    # same saga_* ids.
    "saga_home": ("📖 Saga", (
        ("saga_choose_1", "1️⃣ Stance one", "arena_saga_choose", "1"),
        ("saga_choose_2", "2️⃣ Stance two", "arena_saga_choose", "2"),
        ("saga_choose_3", "3️⃣ Stance three", "arena_saga_choose", "3"),
        ("saga_rep", "🏅 Reputation & title", "arena_saga_rep", ""),
        ("saga_npc", "🧠 Who remembers me", "arena_saga_npc", ""),
        ("saga_history", "📜 Past sagas", "arena_saga_history", ""),
        ("saga", "📖 Saga chapter", "arena_saga", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # wave 56/57: Living Seasonal home — static fallback
    # ids; live replies carry the grounds' dynamic actions
    # (join the named live observance, equip an owned title)
    # with the same seasonal_* ids.  WA list cap (10 incl.
    # arena home) puts the seven deep doors behind the
    # seasonal_deep door; deep replies carry them directly.
    "seasonal_home": ("🎉 Living Year", (
        ("seasonal_join", "✨ Join event",
         "arena_seasonal_join", ""),
        ("seasonal_random", "🎲 Random happening",
         "arena_seasonal_random", ""),
        ("seasonal_calendar", "🗓 Calendar",
         "arena_seasonal_calendar", ""),
        ("seasonal_deep", "🌌 Deeper year",
         "arena_seasonal", "deep"),
        ("seasonal_stage", "🏅 My stage",
         "arena_seasonal_stage", ""),
        ("seasonal_titles", "👑 My titles",
         "arena_seasonal_titles", ""),
        ("seasonal_board", "🏆 Board",
         "arena_seasonal_board", ""),
        ("christmas_eve", "🎄 Christmas Eve",
         "arena_christmas_eve", ""),
        ("seasonal_home", "🎉 Today", "arena_seasonal", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    # Hack-mas canary home — judge taps run the full
    # seal→sabotage→catch→repair→identical loop on the
    # tapper's own scoped artifact; reads never mutate.
    "canary_home": ("🐤 Canary judge demo", (
        ("canary_judge_flip", "🐤 Judge: flip a byte",
         "arena_canary", "judge flip_byte"),
        ("canary_judge_swap", "🔀 Judge: swap artifact",
         "arena_canary", "judge swap"),
        ("canary_judge_vault", "🔐 Judge: tamper vault",
         "arena_canary", "judge tamper_vault"),
        ("canary_verify", "🔎 Verify canary",
         "arena_canary", "verify"),
        ("canary_quarantine", "🧾 Quarantine evidence",
         "arena_canary", "quarantine"),
        ("canary_latency", "⏱ Stage latency",
         "arena_canary", "latency"),
        ("canary_receipts", "🧾 Receipt chain",
         "arena_canary", "receipts"),
        ("canary_status", "🐤 Canary status",
         "arena_canary", "status"),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
}
_MENU_FOR = {
    "arena_quest": "quest_menu", "arena_quickstart": "quest_menu",
    "arena_register": "quest_menu", "arena_paycheck": "quest_menu",
    "arena_promotion": "quest_menu", "arena_depart": "quest_menu",
    "arena_return": "quest_menu",
    "arena_jail": "justice_home", "arena_bail": "justice_home",
    "arena_appeal": "justice_home", "arena_pardon": "justice_home",
    "arena_council": "justice_home", "arena_decree": "justice_home",
    "arena_ticket": "justice_home",
    "arena_bunker": "vault_home", "arena_safe": "safe_home",
    "arena_offshore": "vault_home", "arena_wire": "vault_home",
    "arena_casino": "casino_home", "arena_slots": "casino_home",
    "arena_odds": "casino_home", "arena_crash": "casino_home",
    "arena_rich_list": "markets_home", "arena_news": "markets_home",
    "arena_kingmakers": "markets_home",
    "arena_world": "world_home",
    "arena_register_world": "world_home",
    "arena_travel": "world_home", "arena_relocate": "world_home",
    "arena_passport2": "world_home", "arena_visa2": "world_home",
    "arena_pass": "world_home", "arena_titles": "world_home",
    **{kind: "life_menu" for kind in LIFE_KINDS},
    **{kind: "empire_home" for kind in EMPIRE_KINDS},
    **{kind: "tournament_home" for kind in TOURNAMENT_KINDS},
    **{kind: "markets_home" for kind in CARD_KINDS},
    **{kind: "dice_home" for kind in DICE_KINDS},
    **{kind: "carnival_home" for kind in CARNIVAL_KINDS},
    **{kind: "guild_home" for kind in GUILD_KINDS},
    **{kind: "saga_home" for kind in SAGA_KINDS},
    **{kind: "seasonal_home" for kind in SEASONAL_KINDS},
    **{kind: "canary_home" for kind in CANARY_KINDS},
}
#: every department menu action id -> (command, preset args)
DEPARTMENT_ACTIONS: dict[str, tuple[str, str]] = {}
for _menu_id, (_title, _actions) in _MENUS.items():
    for _aid, _label, _cmd, _preset in _actions:
        DEPARTMENT_ACTIONS.setdefault(_aid, (_cmd, _preset))
# Pre-rename empire action ids (w48_*) on already-delivered
# buttons/sessions resolve to the same leaf; new menus mint
# empire_* only.
# Wave-50 naming: pre-rename rich-list action id on delivered
# buttons/sessions resolves to the same leaf.
DEPARTMENT_ACTIONS.setdefault(
    "forbes", DEPARTMENT_ACTIONS["rich_list"])
# Wave-57: seasonal_next left the home menu for the deep
# door (countdown covers coming-up); already-delivered
# next/deep buttons still resolve to their leaves.
for _aid, _target in {
        "seasonal_next": ("arena_seasonal_next", ""),
        "seasonal_arc": ("arena_seasonal_arc", ""),
        "seasonal_combo": ("arena_seasonal_combo", ""),
        "seasonal_personal": ("arena_seasonal_personal", ""),
        "seasonal_economy": ("arena_seasonal_economy", ""),
        "seasonal_countdown": ("arena_seasonal_countdown", ""),
        "seasonal_chain": ("arena_seasonal_chain", ""),
        "seasonal_traditions": ("arena_seasonal_traditions", ""),
}.items():
    DEPARTMENT_ACTIONS.setdefault(_aid, _target)
# Wave-51 card buttons on delivered cards resolve their leaf
# even after the menu session expires (money taps stay
# session-bound: land-card buy ids are quote-scoped, not here).
for _aid, _target in {
        "rich_list_slots": ("arena_casino", "slots"),
        "rich_list_dice": ("arena_dice", ""),
        "rich_list_sportsbook": ("arena_odds", "books"),
        "card_tournament_refresh": ("arena_tournament_card", ""),
}.items():
    DEPARTMENT_ACTIONS.setdefault(_aid, _target)
# Dice stake buttons are session-bound money taps: minted in
# a live dice session they roll; after expiry the same id
# lands on the dice leaf with fresh buttons and moves no
# money (never a dead tap, never a surprise stake).
for _pick in ("high", "low", "seven", "doubles"):
    for _stake in (10, 50, 100, 500):
        DEPARTMENT_ACTIONS.setdefault(
            f"dice_{_pick}_{_stake}", ("arena_dice", ""))
for _aid, _target in list(DEPARTMENT_ACTIONS.items()):
    if _aid.startswith("empire_"):
        DEPARTMENT_ACTIONS.setdefault(
            "w48_" + _aid[len("empire_"):], _target)

_MENU_TTL_S = 1800.0


def _amount(raw: Any) -> int | None:
    text = str(raw or "").strip().lower().replace(",", "")
    mult = 1
    if text.endswith("k"):
        mult, text = 1_000, text[:-1]
    elif text.endswith("m"):
        mult, text = 1_000_000, text[:-1]
    try:
        value = int(round(float(text) * mult))
    except ValueError:
        return None
    return value if value > 0 else None


def _member(raw: Any) -> str:
    return str(raw or "").strip().lstrip("@")


#: Personal Vault share words (vaults.SAFE_SHARES is the law;
#: mirrored here only to route plain words vs amounts).
_SAFE_SHARE_WORDS = ("all", "half", "25%", "50%", "75%",
                     "100%")
_SAFE_PROTECTED = (
    "🛡 Protected: Personal Vault sparks can't be robbed, "
    "inflated away, or spent by accident — only you move "
    "them out. No fee.")
_SAFE_PLAIN = (
    "Plain words: safe deposit all · safe deposit half · "
    "safe withdraw 25% · safe statement "
    "(safe = Personal Vault bank alias; or "
    "/arena_safe deposit <amount>)")


def _held_claim_line(result: dict) -> str:
    held = int(result.get("legacy_safe_claim") or 0)
    if not held:
        return ""
    migration = result.get("migration") or {}
    reason = migration.get("reason") or "held"
    return (f"\n⏳ Legacy safe claim held intact: {held:,} "
            f"sparks ({reason}) — it lands in your Personal "
            f"Vault automatically once that clears; no fee.")


def _safe_status_body(result: dict, theme_line: str = "") -> str:
    locked = int(result.get(
        "bank", result.get("locked", result.get("safe") or 0)))
    pocket = int(result.get("pocket", result.get("wallet") or 0))
    lines = [
        f"🏦 Personal Vault — bank: {locked:,} sparks",
        f"👛 Àpò Purse pocket: {pocket:,} sparks",
        _SAFE_PROTECTED,
    ]
    held = _held_claim_line(result)
    if held:
        lines.append(held.strip())
    if theme_line:
        lines.append(theme_line)
    lines.append(_SAFE_PLAIN)
    return "\n".join(lines)


def _humanize(title: str, result: Any) -> str:
    """Result dict -> reply text.  Never empty, never a raw
    dump: refusal reason/detail first, then scalar facts and
    short row lists."""
    if isinstance(result, str) and result.strip():
        return result
    if not isinstance(result, dict) or not result:
        return f"{title}: done."
    for key in ("reply", "text", "numbered"):
        if isinstance(result.get(key), str) \
                and result[key].strip():
            return result[key]
    lines = [title]
    if result.get("ok") is False:
        detail = result.get("detail") or result.get("reason") \
            or "refused"
        lines[0] = f"{title}: {detail}"
        if result.get("usage"):
            lines.append(f"Usage: {result['usage']}")
    skip = {"ok", "notify", "menu", "whatsapp", "telegram",
            "actions", "receipt", "audit", "state", "snapshot"}
    shown = 0
    for key, value in result.items():
        if key in skip or value in (None, "", {}):
            continue
        if value == []:
            lines.append(f"• {key.replace('_', ' ')}: none yet")
            shown += 1
            continue
        if isinstance(value, (str, int, float, bool)):
            lines.append(f"• {key.replace('_', ' ')}: {value}")
            shown += 1
        elif isinstance(value, list) and value and \
                all(isinstance(v, dict) for v in value):
            for row in value[:8]:
                facts = " · ".join(
                    f"{k}={v}" for k, v in list(row.items())[:5]
                    if isinstance(v, (str, int, float, bool))
                    and v not in ("", None))
                if facts:
                    lines.append(f"• {facts}")
                    shown += 1
            if len(value) > 8:
                lines.append(f"…and {len(value) - 8} more")
        elif isinstance(value, dict):
            facts = " · ".join(
                f"{k}={v}" for k, v in list(value.items())[:6]
                if isinstance(v, (str, int, float, bool))
                and v not in ("", None))
            if facts:
                lines.append(f"• {key.replace('_', ' ')}: {facts}")
                shown += 1
        if shown >= 14:
            break
    if len(lines) == 1 and result.get("ok"):
        lines.append("Done.")
    return "\n".join(lines)


# ── department-verb quest events (wave 31) ─────────────────────
# Department primaries prove quest events the same way core
# verbs do (engine.quest_events_for): (event, source, mutating).
# Reads/visits bank explore on an existing quest only; mutations
# auto-start onboarding.  ``arena_quest`` feeds nothing (it IS
# the quest surface) and ``arena_quickstart`` already banks
# ``registered`` inside careers — the hub only ensures today's
# daily quest exists so the first check-in/work also count
# there.  Safe/offshore deposits are banking: they count toward
# the deposit step with their real amount.  Building a gem mine
# is the arena's ``mine`` verb.
_DEPT_QUEST_EVENTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "arena_register": (("registered", "citizen", True),
                       ("gov", "gov", True)),
    "arena_return": (("registered", "citizen", True),),
    "arena_land": (("explore", "land", False),),
    "arena_districts": (("explore", "land", False),),
    "arena_plots": (("explore", "land", False),),
    "arena_buyland": (("land_buy", "land", True),
                      ("explore", "land", True)),
    "arena_build": (("build", "land", True),
                    ("explore", "land", True)),
    "arena_buildall": (("build", "land", True),
                       ("explore", "land", True)),
    "arena_giftland": (("land_gift", "land", True),
                       ("explore", "land", True)),
    "arena_sellland": (("land_sell", "land", True),
                       ("explore", "land", True)),
    "arena_buylisted": (("land_buy", "land", True),
                        ("explore", "land", True)),
    "arena_myplots": (("explore", "land", False),),
    "arena_collectrent": (("rent", "land", True),
                          ("explore", "land", True)),
    "arena_blackmarket": (("explore", "blackmarket", False),),
    "arena_landbarons": (("explore", "land", False),),
    "arena_combat": (("explore", "combat", False),),
    "arena_boss": (("explore", "combat", False),),
    "arena_boss_join": (("combat", "combat", True),
                        ("explore", "combat", True)),
    "arena_boss_strike": (("combat", "combat", True),
                          ("explore", "combat", True)),
    "arena_contracts": (("explore", "combat", False),),
    "arena_armoury": (("explore", "combat", False),),
    "arena_hire": (("explore", "combat", False),),
    "arena_troops": (("combat", "combat", True),
                     ("explore", "combat", True)),
    "arena_clash": (("combat", "combat", True),
                    ("explore", "combat", True)),
    "arena_ring": (("explore", "combat", False),),
    "arena_ring_join": (("combat", "combat", True),
                        ("explore", "combat", True)),
    "arena_ring_bust": (("combat", "combat", True),
                        ("explore", "combat", True)),
    "arena_defense": (("explore", "combat", False),),
    "arena_jail": (("explore", "justice", False),),
    "arena_bail": (("explore", "justice", False),),
    "arena_appeal": (("explore", "justice", False),),
    "arena_pardon": (("explore", "justice", False),),
    "arena_council": (("gov", "gov", False),),
    "arena_decree": (("gov", "gov", False),),
    "arena_ticket": (("explore", "justice", False),),
    "arena_bunker": (("explore", "vault", False),),
    "arena_safe": (("explore", "vault", False),),
    "arena_offshore": (("explore", "vault", False),),
    "arena_wire": (("explore", "vault", False),),
    "arena_casino": (("explore", "casino", False),),
    "arena_slots": (("casino", "casino", True),
                    ("explore", "casino", True)),
    "arena_odds": (("explore", "casino", False),),
    "arena_crash": (("casino", "casino", True),
                    ("explore", "casino", True)),
    "arena_rich_list": (("markets", "markets", False),),
    "arena_news": (("markets", "markets", False),),
    "arena_kingmakers": (("markets", "markets", False),),
    "arena_world": (("explore", "world", False),),
    "arena_register_world": (("registered", "world", True),
                             ("explore", "world", True)),
    "arena_travel": (("travel", "world", True),
                     ("explore", "world", True)),
    "arena_relocate": (("travel", "world", True),
                       ("explore", "world", True)),
    "arena_passport2": (("passport", "passport", True),),
    "arena_visa2": (("visa", "passport", True),
                    ("passport", "passport", True)),
    "arena_pass": (("explore", "world", False),),
    "arena_titles": (("explore", "world", False),),
    # arena_landconfig / arena_depart: administration and
    # departure never farm quest progress.
    # wave 33 Life Sim: visiting banks explore; subverb
    # mutations (career work, bank deposit) feed in
    # department_quest_events below.
    **{kind: (("explore", "life", False),)
       for kind in LIFE_KINDS},
    # wave 49 Empire: visiting banks explore (non-mutating,
    # so the empire menu session is never clobbered by a
    # quest menu); the world's own counters/quest live inside
    # EmpireWorld.
    **{kind: (("explore", "empire", False),)
       for kind in EMPIRE_KINDS},
    # wave 51 Championship: visiting banks explore (non-
    # mutating, so the cup menu session is never clobbered by
    # a quest menu); entering/backing are the hall's own
    # economy, not quest farm.
    **{kind: (("explore", "tournament", False),)
       for kind in TOURNAMENT_KINDS},
    # wave 51 Card Atelier: viewing a card banks explore on an
    # existing quest only (read-only primaries).
    "arena_land_card": (("explore", "land", False),),
    "arena_rich_list_card": (("markets", "markets", False),),
    "arena_tournament_card": (("explore", "tournament", False),),
    # Dice table: a roll banks casino like slots/crash; the
    # subverb law in department_quest_events keeps home/rules/
    # audit reads explore-only.
    "arena_dice": (("casino", "casino", True),
                   ("explore", "casino", True)),
    # wave 54 Carnival/Guilds: visiting banks explore (non-
    # mutating, so the dynamic menu session is never
    # clobbered by a quest menu); the grounds'/hall's own
    # economy and quests live inside their departments, and
    # proven events feed guild quests in the hub feed below.
    **{kind: (("explore", "carnival", False),)
       for kind in CARNIVAL_KINDS},
    **{kind: (("explore", "guilds", False),)
       for kind in GUILD_KINDS},
    # wave 56 Living Seasonal: same law — visiting banks
    # explore; points/stages/hidden honours live inside the
    # grounds, and proven carnival/quest behaviour feeds
    # record_action in the hub feed below.
    **{kind: (("explore", "seasonal", False),)
       for kind in SEASONAL_KINDS},
}
_MINE_BUILDINGS = {"gemmine", "gem", "mine", "gem_mine"}


def department_quest_events(
        name: str, argv: Any, result: Any,
        ) -> tuple[list[dict[str, Any]], bool | None]:
    """(events, auto_start override) a department result proves.

    Pure derivation, mirror of ``engine.quest_events_for`` for
    the 60 department primaries.  Subverb-sensitive: paycheck
    status is a read, paycheck claim feeds the daily pool's
    ``paycheck_claimed``; safe/offshore deposit feeds
    ``deposit`` with the moved amount; building a gem mine
    feeds ``mine``."""
    if not isinstance(result, dict) or not result.get("ok"):
        return [], None
    args = [str(a).lower() for a in (argv or [])]
    sub = args[0] if args else ""
    if name == "arena_quest":
        return [], None
    if name == "arena_quickstart":
        return [], True  # ensure starter+daily; careers banked it
    if name == "arena_paycheck":
        if sub == "claim":
            return [{"event": "paycheck_claimed", "amount": 1,
                     "source": "paycheck", "mutating": True,
                     "command": name}], None
        if sub == "work":
            events = [{"event": "work_shift",
                       "amount": max(1, int(
                           result.get("worked") or 1)),
                       "source": "paycheck", "mutating": True,
                       "command": name}]
            if result.get("promoted"):
                events.append({
                    "event": "promotion",
                    "amount": len(result["promoted"]),
                    "source": "paycheck", "mutating": True,
                    "command": name})
            return events, None
        return [], None
    if name == "arena_promotion":
        if sub in ("pass", "use_pass", "usepass") or (
                sub == "exam" and len(args) > 1
                and result.get("passed")):
            return [{"event": "promotion", "amount": 1,
                     "source": "promotion", "mutating": True,
                     "command": name}], None
        return [], None
    if name == "arena_life_career" and sub == "work":
        return [{"event": "work_shift", "amount": 1,
                 "source": "life", "mutating": True,
                 "command": name},
                {"event": "explore", "amount": 1,
                 "source": "life", "mutating": True,
                 "command": name}], None
    if name == "arena_life_bank" and sub == "deposit":
        amount = _amount(args[1]) if len(args) > 1 else None
        if amount:
            return [{"event": "deposit", "amount": amount,
                     "source": "life", "mutating": True,
                     "command": name},
                    {"event": "explore", "amount": 1,
                     "source": "life", "mutating": True,
                     "command": name}], None
    if name in ("arena_safe", "arena_offshore") \
            and sub == "deposit":
        # share words (all/half/%) resolve in the vault; the
        # proven moved amount rides the result
        amount = result.get("deposited") or (
            _amount(args[1]) if len(args) > 1 else None)
        if amount:
            return [{"event": "deposit", "amount": amount,
                     "source": "vault", "mutating": True,
                     "command": name},
                    {"event": "explore", "amount": 1,
                     "source": "vault", "mutating": True,
                     "command": name}], None
    if name == "arena_wire" and sub not in ("", "list", "quote"):
        return [{"event": "wire", "amount": 1, "source": "vault",
                 "mutating": True, "command": name},
                {"event": "explore", "amount": 1,
                 "source": "vault", "mutating": True,
                 "command": name}], None
    if name == "arena_dice" and sub not in (
            "high", "low", "seven", "doubles", "total",
            "roll"):
        return [{"event": "explore", "amount": 1,
                 "source": "casino", "mutating": False,
                 "command": name}], None
    if name == "arena_odds" and sub == "bet":
        return [{"event": "casino", "amount": 1,
                 "source": "casino", "mutating": True,
                 "command": name},
                {"event": "explore", "amount": 1,
                 "source": "casino", "mutating": True,
                 "command": name}], None
    if name == "arena_pass" and sub in ("buy", "gift"):
        return [{"event": "pass", "amount": 1, "source": "world",
                 "mutating": True, "command": name},
                {"event": "explore", "amount": 1,
                 "source": "world", "mutating": True,
                 "command": name}], None
    spec = _DEPT_QUEST_EVENTS.get(name)
    if not spec:
        return [], None
    events = [{"event": event, "amount": 1, "source": source,
               "mutating": mutating, "command": name}
              for event, source, mutating in spec]
    if name in ("arena_build", "arena_buildall") and args \
            and args[0] in _MINE_BUILDINGS:
        events.insert(0, {"event": "mine", "amount": 1,
                          "source": "mine", "mutating": True,
                          "command": name})
    return events, None


def _quest_brief(quest):
    if not quest:
        return None
    return {"id": quest["id"], "title": quest["title"],
            "status": quest["status"],
            "steps_done": quest["steps_done"],
            "steps_total": quest["steps_total"],
            "current_step": quest.get("current_step"),
            "claimable": quest.get("claimable") or [],
            "bonus_claimable": bool(
                quest.get("bonus_claimable"))}


def _redact_legs(legs: Any) -> list[dict[str, Any]]:
    """Ledger legs safe to surface: roles, amounts, reasons
    and fake labels only — member keys (phone-shaped on
    WhatsApp) never leave the hub in a result."""
    out = []
    for leg in legs or []:
        if not isinstance(leg, dict):
            continue
        def role(account: Any) -> str:
            text = str(account or "")
            return text.split(":", 1)[0] if text else "treasury"
        out.append({
            "op_id": str(leg.get("op_id") or ""),
            "src": role(leg.get("src")),
            "dst": role(leg.get("dst")),
            "amount": int(leg.get("amount") or 0),
            "reason": str(leg.get("reason") or ""),
            "fake": bool(leg.get("fake"))})
    return out


def _land_menu_body(reply: str, title: str) -> str:
    """Land reply -> menu body without its own numbered block.

    Wave 55: dispatch_land's reply already IS the numbered
    menu; feeding it as the hub menu body rendered title +
    numbered actions twice on TG and WA.  Strip the numbered
    lines, the reply hint and a duplicated title line; the
    substantive remainder (a purchase, a refusal) stays."""
    lines = []
    for line in str(reply or "").splitlines():
        stripped = line.strip()
        if re.match(r"^\d+\.\s", stripped):
            continue
        if stripped.startswith("Reply with a number"):
            continue
        if stripped and stripped == str(title or "").strip():
            continue
        lines.append(line)
    return "\n".join(lines).strip()


class DepartmentHub:
    """All wave-29 departments beside one arena engine."""

    def __init__(self, arena: Any, *,
                 overrides: dict[str, Any] | None = None) -> None:
        self.arena = arena
        self.data_dir = Path(arena.data_dir)
        self._dir = self.data_dir / "_departments"
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._op_receipts: dict[str, str] = {}
        # wave 31: explore dedupe — "tenant|member|day|source"
        # -> feed op_id that banked it (persisted in books.json)
        self._quest_feed_seen: dict[str, str] = {}
        economy = arena.economy
        ov = dict(overrides or {})
        shared = None
        if not ov:
            # Compose with the tick department binding: ONE set
            # of department instances per store, shared by
            # command dispatch and the arena tick, so state and
            # receipts can never fork between surfaces.
            try:
                from .tick_hooks import build_departments
                shared = build_departments(arena)
            except Exception:  # noqa: BLE001 - standalone hub
                shared = None
        if shared is not None:
            self.quests = shared.quests
            self.careers = shared.careers
            self.life = getattr(shared, "life", None) \
                or self._standalone_life(ov)
            self.land = shared.land
            self.combat = shared.combat
            self.justice = shared.justice
            self.vaults = shared.vaults
            self.markets = shared.markets
            self.casino = shared.casino
            self.world = shared.world
            self.tournament = getattr(shared, "tournament",
                                      None) \
                or self._standalone_tournament(ov)
            self.carnival = getattr(shared, "carnival", None) \
                or self._standalone_carnival(ov)
            self.guilds = getattr(shared, "guilds", None) \
                or self._standalone_guilds(ov)
            self.seasonal = getattr(shared, "seasonal", None) \
                or self._standalone_seasonal(ov)
            # land read-only hooks the tick binding leaves unset
            if getattr(self.land, "config_provider", None) is None:
                self.land.config_provider = \
                    lambda t: arena.config(t)
            if getattr(self.land, "clean_balance_hook",
                       None) is None:
                self.land.clean_balance_hook = \
                    lambda t, m: arena.wallet(t, m).get(
                        "clean", 0)
        else:
            def credit(tenant, member, amount, reason, ref="",
                       now=None, op_id=""):
                if not economy.is_verified(tenant, member):
                    economy.verify_member(tenant, member)
                return economy.wager_credit(
                    tenant, member, int(amount), str(reason),
                    ref=str(ref or "arena:departments"),
                    now=now, op_id=op_id) is not None

            def ledger(tenant, member, delta, op_id, reason):
                if not economy.is_verified(tenant, member):
                    economy.verify_member(tenant, member)
                delta = int(delta)
                if delta > 0:
                    return economy.wager_credit(
                        tenant, member, delta, str(reason),
                        ref="arena:markets",
                        op_id=op_id) is not None
                if delta < 0:
                    return bool(economy.contribute_treasury(
                        tenant, member, -delta, op_id=op_id))
                return True

            self.quests = ov.get("quests") or QuestBook(
                credit=credit)
            self.careers = ov.get("careers") or CareerBook(
                credit=credit)
            self.land = ov.get("land") or LandOffice(
                economy, data_dir=self.data_dir,
                config_provider=lambda t: arena.config(t),
                clean_balance_hook=lambda t, m:
                    arena.wallet(t, m).get("clean", 0))
            self.combat = ov.get("combat") or \
                CombatDepartment(arena)
            self.justice = ov.get("justice") or Justice(
                economy, data_dir=self.data_dir)
            self.vaults = ov.get("vaults") or Vaults(
                economy, data_dir=self.data_dir)
            self.markets = ov.get("markets") or MarketEngine(
                seed=self._seed("markets"), ledger=ledger,
                balance_fn=lambda t, m:
                    int(economy.balance(t, m)))
            self.casino = ov.get("casino") or CasinoEngine(
                seed=self._seed("casino"), ledger=ledger,
                balance_fn=lambda t, m:
                    int(economy.balance(t, m)))
            self.life = self._standalone_life(ov)
            hooks = economy_hooks(economy)
            self.world = ov.get("world") or World(
                self.data_dir, debit=hooks["debit"],
                credit=hooks["credit"],
                balance=hooks["balance"])
            self.tournament = self._standalone_tournament(ov)
            self.carnival = self._standalone_carnival(ov)
            self.guilds = self._standalone_guilds(ov)
            self.seasonal = self._standalone_seasonal(ov)
        self.empire = self._standalone_empire(ov)
        # Wave 282: bind Treasury Card readers onto the arena
        # so the core wallet command aggregates departments
        # whenever the hub exists in this process.
        arena.treasury_readers_factory = \
            lambda now=None: self.treasury_readers(now=now)
        # Dice table composes the one casino (house, limits,
        # RNG epoch, receipts) whichever path built it.
        self.dice = ov.get("dice") or DiceTable(self.casino)
        self._load_books()
        self._load_sessions()

    # ── persistence (snapshot departments + menu sessions) ─────
    def _seed(self, name: str) -> str:
        env = os.environ.get(f"NM_ARENA_{name.upper()}_SEED")
        if env:
            return env
        path = self._dir / f".{name}_seed"
        try:
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        except OSError:
            pass
        value = secrets.token_hex(32)
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")
            os.chmod(path, 0o600)
        except OSError:
            pass  # in-memory seed still plays; named in docs
        return value

    def _standalone_life(self, ov):
        """LifeSim for the standalone/override hub path, with
        the same snapshot file the tick binding uses — one state
        whichever construction path a store takes.  Bound to the
        arena's canonical GroupEconomy ledger (wave 34): this
        path must not resurrect a standalone purse, so a fresh
        department is constructed bound and an unbound override
        is bound (migrating any legacy purse) before use."""
        life = ov.get("life")
        if life is None:
            life = LifeSim(economy=self.arena.economy)
            from .tick_hooks import load_life_snapshot
            load_life_snapshot(life, self.data_dir)
        elif getattr(life, "economy", None) is None:
            life.bind_economy(self.arena.economy)
        return life

    def _standalone_empire(self, ov):
        """The one EmpireWorld for this arena store: an
        explicit override (tests) or the persisted snapshot
        beside the department books, bound to the canonical
        ledger (legacy balances migrate exactly once) so
        tenant state, global land, receipts and fake
        checkouts survive restarts and every surface shares
        one world and one money supply.  A corrupt snapshot
        starts a fresh world (named in docs) rather than
        sinking the hub."""
        world = ov.get("empire") or ov.get("septorch")
        if world is None:
            from .empire import EmpireWorld
            data = self._read_json("empire.json")
            if not data:
                # Pre-rename snapshot: read legacy, persist
                # migrates to empire.json on next dispatch.
                data = self._read_json("septorch.json")
            state = data.get("state")
            try:
                world = EmpireWorld(
                    state if isinstance(state, dict) and state
                    else None,
                    price_fn=getattr(self.arena, "price_fn",
                                     None))
            except Exception:  # noqa: BLE001 - fresh, named
                world = EmpireWorld()
        # Convergence: empire money IS canonical ledger money.
        # Bind (migrating legacy balances exactly once) and
        # wire the one bank rule; an unbound override is
        # bound before use, like life/tournament/carnival.
        if getattr(world, "economy", None) is None:
            world.bind_economy(
                self.arena.economy,
                bank_gate=self._bank_gate)
        elif getattr(world, "bank_gate", None) is None:
            world.bank_gate = self._bank_gate
        # Same clean-money rule at the vaults door.
        if getattr(self.vaults, "clean_balance_hook",
                   None) is None:
            self.vaults.clean_balance_hook = \
                lambda t, m: self.arena.wallet(t, m).get(
                    "clean", 0)
        # Engine withdraw consults the same frozen-vault law.
        self.arena.bank_gate_factory = \
            lambda: self._bank_gate
        return world

    def _bank_gate(self, tenant, member, verb, amount):
        """THE one bank rule for empire/floor/engine doors:
        clean-money deposits, frozen-vault withdrawals.
        (Deposit blacklist binds in the ledger itself.)
        Returns a refusal dict or None."""
        if verb == "deposit":
            clean = int(self.arena.wallet(
                tenant, member).get("clean") or 0)
            if int(amount) > clean:
                return {
                    "reason": "dirty_money", "clean": clean,
                    "reply": (
                        "🚫 Only clean money can enter the "
                        f"Personal Vault (clean {clean:,}); "
                        "launder first — same rule at every "
                        "bank door. Nothing moved.")}
        if verb == "withdraw":
            frozen = self.vaults.bank_frozen(tenant, member)
            if frozen.get("frozen"):
                return {
                    "reason": "account_frozen",
                    "freeze_reason": frozen.get("reason"),
                    "reply": (
                        "🚫 Personal Vault frozen by "
                        "council/admin; balance held intact, "
                        "nothing moved.")}
        return None

    def persist_empire(self) -> None:
        """Snapshot-persist EmpireWorld beside arena state
        (called after every empire dispatch).  Receipt menu
        renders are stripped: the hub re-renders menus on
        replay, and renders would bloat the snapshot."""
        import copy as _copy
        state = _copy.deepcopy(self.empire.state)
        for tenant in (state.get("tenants") or {}).values():
            for receipt in (tenant.get("receipts")
                            or {}).values():
                if isinstance(receipt, dict):
                    for key in ("whatsapp", "telegram",
                                "numbered", "actions"):
                        receipt.pop(key, None)
        self._write_json("empire.json", {"state": state})

    def _standalone_tournament(self, ov):
        """The one TournamentHall for this arena store (wave
        51): explicit override (tests) or the persisted
        snapshot beside the department books, bound to the
        arena's canonical GroupEconomy ledger — this path must
        not resurrect a standalone purse, so a fresh hall is
        constructed bound and an unbound override is bound
        before use.  Same snapshot file the tick binding uses:
        one state whichever construction path a store takes."""
        hall = ov.get("tournament")
        if hall is None:
            from .tick_hooks import _build_tournament
            return _build_tournament(self.arena)
        if getattr(hall, "economy", None) is None:
            hall.bind_economy(self.arena.economy)
        return hall

    def persist_tournament(self) -> None:
        """Snapshot-persist TournamentHall beside arena state
        (tick_hooks seam; called after every cup dispatch)."""
        from .tick_hooks import save_tournament_snapshot
        save_tournament_snapshot(self.tournament,
                                 self.data_dir)

    def _standalone_carnival(self, ov):
        """The one CarnivalGrounds for this arena store
        (wave 54): explicit override (tests) or the persisted
        snapshot beside the department books, bound to the
        arena's canonical GroupEconomy ledger — this path
        must not resurrect a standalone purse, so a fresh
        grounds is constructed bound and an unbound override
        is bound before use.  Same snapshot file the tick
        binding uses: one state whichever construction path
        a store takes."""
        grounds = ov.get("carnival")
        if grounds is None:
            from .tick_hooks import _build_carnival
            return _build_carnival(self.arena)
        if getattr(grounds, "economy", None) is None:
            grounds.bind_economy(self.arena.economy)
        return grounds

    def persist_carnival(self) -> None:
        """Snapshot-persist CarnivalGrounds beside arena
        state (tick_hooks seam; called after every carnival
        dispatch)."""
        from .tick_hooks import save_carnival_snapshot
        save_carnival_snapshot(self.carnival, self.data_dir)

    def _standalone_guilds(self, ov):
        """The one GuildHall for this arena store (wave 54):
        explicit override (tests) or the persisted snapshot,
        bound to the canonical ledger, same discipline as
        the carnival grounds."""
        hall = ov.get("guilds") or ov.get("guild_hall")
        if hall is None:
            from .tick_hooks import _build_guilds
            return _build_guilds(self.arena)
        if getattr(hall, "economy", None) is None:
            hall.bind_economy(self.arena.economy)
        return hall

    def persist_guilds(self) -> None:
        """Snapshot-persist GuildHall beside arena state
        (tick_hooks seam; called after every guild dispatch
        and guild quest feed)."""
        from .tick_hooks import save_guild_snapshot
        save_guild_snapshot(self.guilds, self.data_dir)

    def _standalone_seasonal(self, ov):
        """The one SeasonalGrounds for this arena store
        (wave 56): explicit override (tests) or the persisted
        snapshot beside the department books.  The grounds
        move no money themselves — the hub posts their reward
        legs through the canonical ledger — so there is no
        purse to bind and no second money supply.  Same
        snapshot file the tick binding uses: one state
        whichever construction path a store takes."""
        grounds = ov.get("seasonal")
        if grounds is None:
            from .tick_hooks import _build_seasonal
            return _build_seasonal(self.arena)
        return grounds

    def persist_seasonal(self) -> None:
        """Snapshot-persist SeasonalGrounds beside arena
        state (tick_hooks seam; called after every seasonal
        dispatch and record_action feed)."""
        from .tick_hooks import save_seasonal_snapshot
        save_seasonal_snapshot(self.seasonal, self.data_dir)

    def persist_life(self) -> None:
        """Snapshot-persist Life Sim beside arena state
        (tick_hooks seam; called after every life dispatch)."""
        from .tick_hooks import save_life_snapshot
        save_life_snapshot(self.life, self.data_dir)

    def _read_json(self, name: str) -> dict[str, Any]:
        try:
            data = json.loads((self._dir / name).read_text(
                encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_json(self, name: str, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / name
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)

    def _load_books(self) -> None:
        data = self._read_json("books.json")
        self._op_receipts = dict(data.get("op_receipts") or {})
        seen = data.get("quest_feed_seen")
        self._quest_feed_seen = dict(seen) \
            if isinstance(seen, dict) else {}
        if data.get("quests"):
            self.quests.restore(data["quests"])
        if data.get("careers"):
            self.careers.restore(data["careers"])
        for tenant, state in (data.get("markets") or {}).items():
            try:
                self.markets.import_state(tenant, state)
            except Exception:  # noqa: BLE001 - named, not fatal
                pass
        for tenant, state in (data.get("casino") or {}).items():
            try:
                self.casino.import_state(tenant, state)
            except Exception:  # noqa: BLE001
                pass

    def _save_books(self, tenant: str = "") -> None:
        data = self._read_json("books.json")
        data["op_receipts"] = dict(
            list(self._op_receipts.items())[-2000:])
        data["quest_feed_seen"] = dict(
            list(self._quest_feed_seen.items())[-4000:])
        data["quests"] = self.quests.snapshot()
        data["careers"] = self.careers.snapshot()
        if tenant:
            markets = dict(data.get("markets") or {})
            markets[tenant] = self.markets.export_state(tenant)
            data["markets"] = markets
            casino = dict(data.get("casino") or {})
            casino[tenant] = self.casino.export_state(tenant)
            data["casino"] = casino
        self._write_json("books.json", data)

    def _load_sessions(self) -> None:
        data = self._read_json("menu_sessions.json")
        now = time.time()
        self._sessions = {
            k: v for k, v in data.items()
            if isinstance(v, dict)
            and float(v.get("expires_at") or 0) > now}

    def _save_sessions(self) -> None:
        self._write_json("menu_sessions.json", self._sessions)

    # ── menu sessions ──────────────────────────────────────────
    def _open_menu(self, tenant, member, menu_id, body,
                   now, actions=None, title=""):
        if actions is None:
            title, spec = _MENUS[menu_id]
            actions = [{"id": aid, "label": label,
                        "command": cmd, "args": preset,
                        "handler": "command"}
                       for aid, label, cmd, preset in spec]
        actions = [dict(a) for a in actions]
        menu = Menu(id=menu_id, title=title or menu_id, body=body,
                    actions=[MenuAction(a["id"], a["label"],
                                        a["command"])
                             for a in actions])
        paginated = paginate_menu(menu)
        session = PaginatedMenuSession(
            paginated=paginated, tenant=str(tenant),
            room=str(tenant), member=str(member),
            opened_at=float(now),
            expires_at=float(now) + _MENU_TTL_S,
            actions=tuple(actions))
        stored = {
            "menu_id": menu_id, "title": menu.title,
            "actions": actions,
            "opened_at": float(now),
            "expires_at": float(now) + _MENU_TTL_S,
            "pagination": session_to_dict(session)}
        if not paginated.paginated:
            # <=10: legacy shape byte-identical (no nav, no
            # pagination meta in the result)
            try:
                whatsapp = render_whatsapp(menu)
                telegram = render_telegram(menu)
            except Exception:  # noqa: BLE001 - WA body cap
                menu = Menu(id=menu_id,
                            title=title or menu_id,
                            body=body[:700].rstrip() + "…",
                            actions=menu.actions)
                whatsapp = render_whatsapp(menu)
                telegram = render_telegram(menu)
                stored["pagination"] = session_to_dict(
                    PaginatedMenuSession(
                        paginated=paginate_menu(menu),
                        tenant=str(tenant), room=str(tenant),
                        member=str(member),
                        opened_at=float(now),
                        expires_at=float(now) + _MENU_TTL_S,
                        actions=tuple(actions)))
            self._sessions[f"{tenant}|{member}"] = stored
            self._save_sessions()
            return {"menu": menu_id, "menu_actions": actions,
                    "numbered": render_numbered(menu),
                    "whatsapp": whatsapp,
                    "telegram": telegram}
        # >10: page 1 renders; menu_actions is the PAGE (items
        # + nav) so downstream binding registers exactly the
        # tappable page, never a truncated full list.  The
        # full action list rides the persisted session and
        # pagination meta names every id.
        try:
            whatsapp = paginated.render_page(
                1, platform="whatsapp")
            telegram = paginated.render_page(
                1, platform="telegram")
        except Exception:  # noqa: BLE001 - WA body cap (1024)
            menu = Menu(id=menu_id, title=title or menu_id,
                        body=body[:700].rstrip() + "…",
                        actions=menu.actions)
            paginated = paginate_menu(menu)
            session.paginated = paginated
            stored["pagination"] = session_to_dict(session)
            whatsapp = paginated.render_page(
                1, platform="whatsapp")
            telegram = paginated.render_page(
                1, platform="telegram")
        self._sessions[f"{tenant}|{member}"] = stored
        self._save_sessions()
        return {"menu": menu_id,
                "menu_actions": self._page_actions(
                    paginated, 1, actions),
                "numbered": paginated.render_text(1),
                "whatsapp": whatsapp, "telegram": telegram,
                "pagination": whatsapp["pagination"]}

    @staticmethod
    def _page_actions(paginated, page_index, actions):
        """Page action dicts (stored leaf dicts + nav rows)
        in rendered order — what downstream binding mints."""
        by_id = {a["id"]: a for a in actions}
        page = paginated.page(page_index)
        rows = []
        for action in page.menu.actions:
            if action.id in page.nav:
                rows.append({
                    "id": action.id, "label": action.label,
                    "command": action.command,
                    "args": str(page.nav[action.id]),
                    "handler": "menu_page"})
            else:
                rows.append(dict(by_id[action.id]))
        return rows

    def _pagination_session(self, tenant, member):
        """(session, refusal) for the stored pagination dict.
        Legacy sessions (no pagination key) -> (None, None);
        unknown schema/drift -> (None, named refusal) so a
        foreign session shape never reaches leaf dispatch."""
        stored = self._sessions.get(f"{tenant}|{member}")
        if not isinstance(stored, dict) \
                or "pagination" not in stored:
            return None, None
        try:
            return session_from_dict(stored["pagination"]), None
        except (ValueError, IndexError, TypeError) as exc:
            return None, {
                "ok": False, "command": None,
                "result": {"ok": False,
                           "reason": "unknown_session_schema",
                           "detail": str(exc)[:200]},
                "reply": "That menu session isn't in a shape "
                         "I can trust anymore — open "
                         "/arena_home for a fresh menu.",
                "notify": []}

    def _nav_result(self, tenant, member, session, target,
                    now):
        """Render nav target page, persist current_page
        (fixed expiry — nav never extends authority)."""
        session.current_page = int(target)
        paginated = session.paginated
        actions = [dict(a) for a in session.actions]
        whatsapp = paginated.render_page(
            target, platform="whatsapp")
        telegram = paginated.render_page(
            target, platform="telegram")
        stored = self._sessions.get(f"{tenant}|{member}")
        if isinstance(stored, dict):
            stored["pagination"] = session_to_dict(session)
            self._save_sessions()
        opened = {
            "menu": paginated.source.id,
            "menu_actions": self._page_actions(
                paginated, target, actions),
            "numbered": paginated.render_text(target),
            "whatsapp": whatsapp, "telegram": telegram,
            "pagination": whatsapp["pagination"]}
        return {"ok": True, "command": None,
                "result": {"ok": True, **opened},
                "reply": opened["numbered"], "notify": []}

    def menu_session(self, tenant, member, *, now=None):
        session = self._sessions.get(f"{tenant}|{member}")
        if not session:
            return None
        if float(session.get("expires_at") or 0) <= \
                float(now if now is not None else time.time()):
            return None
        return session

    # ── quest feeding (wave 31) ────────────────────────────────
    def _tenant_cfg(self, tenant):
        """The tenant's live arena config (timezone, regions,
        theme) for quest/career generation, or None (department
        defaults) when the arena cannot answer — named by the
        caller, never a silent fork of tenant policy."""
        try:
            out = self.arena.config(tenant)
            cfg = out.get("config") if isinstance(out, dict) \
                else None
            return cfg if isinstance(cfg, dict) and cfg else None
        except Exception:  # noqa: BLE001 - defaults, named upstream
            return None

    def _registration_region(self, tenant, member):
        """Peek (never materialise) the careers registration
        region for quest flavour; "" when unregistered."""
        states = getattr(self.careers, "_states", None)
        if not isinstance(states, dict):
            return ""
        record = ((states.get(tenant) or {}).get("members")
                  or {}).get(canonical_member_key(member)) or {}
        return str((record.get("registration") or {})
                   .get("region") or "")

    def _pass_shift_limit(self, tenant, member, now, cfg):
        """(found, limit): consume the world pass tier's daily
        shift limit (free 35, paid tiers up to 700+, sovereign
        unlimited) for paycheck work.  A tenant that explicitly
        set careers.max_shifts_per_day keeps the stricter of
        the two (tenant sovereignty); the careers default does
        not silently cap a paid pass.  World unreachable = not
        found, and careers policy decides as before."""
        try:
            status = self.world.pass_status(
                tenant, member, now=now)
            limit = (status.get("perks") or {}).get("shift_limit")
        except Exception:  # noqa: BLE001 - named fallback upstream
            return False, None
        explicit = ((cfg or {}).get("careers") or {}).get(
            "max_shifts_per_day", "unset")
        if explicit != "unset":
            caps = [c for c in (limit, explicit) if c is not None]
            limit = min(caps) if caps else None
        return True, limit

    def _work_remaining(self, tenant, member, now):
        """Shifts left today for the dynamic work button, or
        None when unlimited/unregistered (button then offers a
        single shift / is omitted by the caller)."""
        states = getattr(self.careers, "_states", None)
        if not isinstance(states, dict):
            return None
        record = ((states.get(tenant) or {}).get("members")
                  or {}).get(canonical_member_key(member)) or {}
        reg = record.get("registration") or {}
        if reg.get("status") != "active":
            return -1
        cfg = self._tenant_cfg(tenant)
        found, limit = self._pass_shift_limit(
            tenant, member, now, cfg)
        if not found:
            explicit = ((cfg or {}).get("careers") or {}).get(
                "max_shifts_per_day", 4)
            limit = explicit
        if limit is None:
            return None
        moment = float(now if now is not None else time.time())
        today = local_date((cfg or {}).get("timezone") or "UTC",
                           moment)
        daily = (record.get("career") or {}).get("daily") or {}
        used = int(daily.get("shifts") or 0) \
            if daily.get("date") == today else 0
        return max(0, int(limit) - used)

    def _repair_starter_region(self, tenant, member):
        """A starter auto-started by a core verb before
        quickstart carries generic region flavour; once the
        member registers, fill the real region in (hub owns
        the persisted quest slice).  Presentation only —
        progress/rewards/seed never change."""
        region = self._registration_region(tenant, member)
        if not region:
            return
        try:
            state = self.quests.state(tenant)
            record = (state.get("members") or {}).get(
                canonical_member_key(member)) or {}
            quest = (record.get("quests") or {}).get("starter")
            if not quest or quest.get("region"):
                return
            quest["region"] = region
            for field in ("title",):
                quest[field] = str(quest.get(field) or "").replace(
                    "your state", region)
            for step in quest.get("steps") or []:
                step["title"] = str(
                    step.get("title") or "").replace(
                        "your state", region)
        except Exception:  # noqa: BLE001 - flavour, never fatal
            pass

    def quest_progress(self, tenant, member, *, now=None):
        """Starter + today's daily progress, claimable rewards
        and the next step — the one progress view every surface
        (core-verb reply, quest menu, quickstart) renders."""
        moment = float(now if now is not None else time.time())
        cfg = self._tenant_cfg(tenant)
        day = local_date((cfg or {}).get("timezone") or "UTC",
                         moment)
        status = self.quests.status(tenant, member, now=moment)
        starter = status.get("starter")
        daily = next((q for q in status.get("quests") or []
                      if q.get("id") == f"daily:{day}"), None)
        claimable = []
        for quest in (starter, daily):
            if not quest:
                continue
            for step in quest.get("steps") or []:
                if step["progress"] >= step["target"] \
                        and not step["claimed"]:
                    claimable.append({
                        "quest": quest["id"], "step": step["id"],
                        "title": step["title"],
                        "reward": int(step["reward"])})
            if quest.get("bonus_claimable"):
                claimable.append({
                    "quest": quest["id"], "step": "bonus",
                    "title": f"{quest['title']} bonus",
                    "reward": int(quest["bonus"])})
        lines = []
        for quest, icon in ((starter, "🎯"), (daily, "📅")):
            if not quest:
                continue
            lines.append(
                f"{icon} {quest['title']} — "
                f"{quest['steps_done']}/{quest['steps_total']} steps")
            for step in quest.get("steps") or []:
                mark = "✅" if step["claimed"] else (
                    "🎁" if step["progress"] >= step["target"]
                    else "⬜")
                lines.append(
                    f"{mark} {step['title']} "
                    f"({step['progress']}/{step['target']}) "
                    f"— {step['reward']}")
            if not quest.get("bonus_claimed"):
                lines.append(
                    f"🏆 Completion bonus: {quest['bonus']}")
        if claimable:
            lines.append(
                "🎁 Claimable now: "
                + ", ".join(f"{c['title']} (+{c['reward']})"
                            for c in claimable))
        return {"tenant": tenant, "member": member, "day": day,
                "starter": starter, "daily": daily,
                "claimable": claimable,
                "claimable_total": sum(c["reward"]
                                       for c in claimable),
                "next_step": (starter or {}).get("current_step"),
                "lines": lines}

    def _quest_actions(self, tenant, member, progress,
                       now=None):
        """Dynamic quest-menu buttons: claim first when money is
        waiting, then the current starter step's OWN command
        (check-in / work / deposit-all / quickstart / explore),
        daily, status, paycheck (claim when pending), promotion,
        back home.  <=10 so WA list + TG keyboard + numbered
        all carry the same menu."""
        actions = []
        if progress["claimable"]:
            actions.append({
                "id": "quest_claim",
                "label": f"🎁 Claim +{progress['claimable_total']}",
                "command": "arena_quest", "args": "claim",
                "handler": "command"})
        starter = progress.get("starter")
        current = None
        if starter:
            current = next(
                (st for st in starter.get("steps") or []
                 if st["progress"] < st["target"]), None)
        if current is not None:
            nxt = {
                "registered": ("quickstart", "🚀 Quickstart",
                               "arena_quickstart", ""),
                "checkin": ("checkin", "✅ Daily check-in",
                            "arena_checkin", ""),
                "work_shift": ("work", "💼 Work a shift",
                               "arena_work", ""),
                # deposit whatever clean money they hold toward
                # the target; a shortfall banks partial progress
                "deposit": ("deposit", "🏦 Deposit clean money",
                            "arena_deposit", "all"),
                "explore": ("explore_home", "🗺 Explore",
                            "arena_home", ""),
            }.get(current["event"])
            if nxt and nxt[0] not in [a["id"] for a in actions]:
                actions.append({
                    "id": nxt[0], "label": nxt[1],
                    "command": nxt[2], "args": nxt[3],
                    "handler": "command"})
        elif starter is None:
            actions.append({
                "id": "quickstart", "label": "🚀 Quickstart",
                "command": "arena_quickstart", "args": "",
                "handler": "command"})
        daily = progress.get("daily")
        if not daily or daily.get("status") == "active":
            actions.append({
                "id": "quest_daily", "label": "📅 Daily quest",
                "command": "arena_quest", "args": "daily",
                "handler": "command"})
        actions.append({
            "id": "quest_status", "label": "🎯 Quest progress",
            "command": "arena_quest", "args": "",
            "handler": "command"})
        pending = 0
        states = getattr(self.careers, "_states", None)
        if isinstance(states, dict):
            record = ((states.get(tenant) or {}).get("members")
                      or {}).get(
                          canonical_member_key(member)) or {}
            pending = int(((record.get("career") or {})
                           .get("pending_paycheck") or {})
                          .get("net") or 0)
        remaining = self._work_remaining(tenant, member, now)
        if remaining is None:
            # unlimited pass: one shift door, "all" would be
            # unbounded and careers refuses it by name
            actions.append({
                "id": "work_batch", "label": "💼 Work a shift",
                "command": "arena_paycheck", "args": "work 1",
                "handler": "command"})
        elif remaining > 0:
            actions.append({
                "id": "work_batch",
                "label": f"💼 Work all ({remaining} shift"
                         f"{'s' if remaining != 1 else ''})",
                "command": "arena_paycheck", "args": "work all",
                "handler": "command"})
        actions.append({
            "id": "paycheck",
            "label": f"💵 Claim paycheck (+{pending})"
                     if pending else "💵 Paycheck",
            "command": "arena_paycheck",
            "args": "claim" if pending else "",
            "handler": "command"})
        actions.append({
            "id": "promotion", "label": "📈 Promotion",
            "command": "arena_promotion", "args": "",
            "handler": "command"})
        actions.append({
            "id": "dept_home", "label": "⬅ Arena home",
            "command": "arena_home", "args": "",
            "handler": "command"})
        return actions

    def open_quest_menu(self, tenant, member, body, now,
                        progress=None):
        """Open the dynamic quest menu session (tenant+member
        bound, expiring) and return its surface payloads."""
        progress = progress or self.quest_progress(
            tenant, member, now=now)
        lines = progress.get("lines") or []
        # the button menu body is the progress itself (WA
        # interactive bodies cap at 1024 chars); the caller's
        # result text rides the chat reply beside the menu
        return self._open_menu(
            tenant, member, "quest_menu", "\n".join(lines), now,
            actions=self._quest_actions(tenant, member, progress,
                                        now=now),
            title="🎯 Quests & career")

    def feed_quest_events(self, tenant, member, events, *,
                          base_op="", now=None, auto_start=None):
        """Feed proven events into quests.record_event exactly
        once (wave 31).  ``events`` are engine/department
        derivations ``{member?, event, amount, source,
        mutating, dedupe_key?}``; heist crew events feed each
        crew member's own quest.  A mutating event auto-starts
        the starter + today's daily quest first, so progress is
        never lost for acting before quickstart; a read/visit
        feeds only an existing quest.  Feed op_ids derive from
        ``base_op`` (the command op_id): redelivery replays the
        quest receipt, and a crash between verb and feed heals
        on the duplicate delivery.  Explore dedupes per
        distinct source per tenant-local day.  Never raises:
        failures come back named in ``errors`` — the verb that
        already succeeded is never un-happened by its quest."""
        moment = float(now if now is not None else time.time())
        cfg = self._tenant_cfg(tenant)
        day = local_date((cfg or {}).get("timezone") or "UTC",
                         moment)
        summary: dict[str, Any] = {
            "ok": True, "fed": [], "advanced": [],
            "completed": [], "settlements": [], "skipped": [],
            "errors": [], "auto_started": []}
        by_member: dict[str, list[dict[str, Any]]] = {}
        for event in events or []:
            if not isinstance(event, dict) or not event.get("event"):
                continue
            who = str(event.get("member") or member)
            by_member.setdefault(who, []).append(event)
        if not by_member and auto_start:
            by_member[str(member)] = []
        with self._lock:
            for who, rows in by_member.items():
                mutating = any(r.get("mutating") for r in rows)
                start = mutating if auto_start is None \
                    else bool(auto_start)
                try:
                    if start:
                        for kind, starter_fn in (
                                ("starter",
                                 self.quests.start_starter),
                                ("daily",
                                 self.quests.start_daily)):
                            extra = {}
                            if kind == "starter":
                                region = \
                                    self._registration_region(
                                        tenant, who)
                                if region:
                                    extra["region"] = region
                            out = starter_fn(
                                tenant, who, cfg=cfg, now=moment,
                                op_id=(f"{base_op}:quest-{kind}:"
                                       f"{who}" if base_op
                                       else ""), **extra)
                            if out.get("ok") and not out.get(
                                    "already"):
                                summary["auto_started"].append(
                                    {"member": who,
                                     "quest": kind})
                        self._repair_starter_region(tenant, who)
                    elif rows:
                        status = self.quests.status(
                            tenant, who, now=moment)
                        if not any(
                                q.get("status") == "active"
                                for q in status.get("quests")
                                or []):
                            summary["skipped"].append({
                                "member": who,
                                "reason": "no_active_quest"})
                            continue
                    for row in rows:
                        event = str(row["event"]).strip().lower()
                        source = str(row.get("source") or event)
                        if row.get("dedupe_key"):
                            digest = hashlib.sha256(
                                f"{tenant}|{who}|"
                                f"{row['dedupe_key']}".encode()
                            ).hexdigest()[:24]
                            feed_op = f"quest-feed:{digest}"
                        elif base_op:
                            feed_op = (f"{base_op}:quest:{who}:"
                                       f"{event}:{source}")
                        else:
                            feed_op = ""
                        canonical = EVENT_ALIASES.get(event, event)
                        seen_key = (f"{tenant}|{who}|{day}|"
                                    f"{source}")
                        if canonical == "explore":
                            seen_op = self._quest_feed_seen.get(
                                seen_key)
                            if seen_op and seen_op != feed_op:
                                summary["skipped"].append({
                                    "member": who,
                                    "event": event,
                                    "source": source,
                                    "reason":
                                        "already_explored_today"})
                                continue
                        out = self.quests.record_event(
                            tenant, who, event,
                            amount=max(1, int(
                                row.get("amount") or 1)),
                            cfg=cfg, now=moment, op_id=feed_op)
                        if not out.get("ok"):
                            summary["errors"].append({
                                "member": who, "event": event,
                                "reason": out.get("reason")})
                            continue
                        summary["fed"].append({
                            "member": who, "event": event,
                            "source": source,
                            "amount": max(1, int(
                                row.get("amount") or 1)),
                            "duplicate": bool(
                                out.get("duplicate"))})
                        for key in ("advanced", "completed",
                                    "settlements"):
                            for item in out.get(key) or []:
                                summary[key].append(
                                    {"member": who, **item})
                        if canonical == "explore" and \
                                out.get("advanced"):
                            self._quest_feed_seen[seen_key] = \
                                feed_op or "auto"
                except Exception as exc:  # noqa: BLE001 - named
                    summary["errors"].append({
                        "member": who,
                        "reason": "quest_feed_error",
                        "detail": f"{type(exc).__name__}: {exc}"
                                  [:200]})
            try:
                self._save_books(tenant)
            except Exception as exc:  # noqa: BLE001 - named
                summary["errors"].append({
                    "reason": "quest_persist_error",
                    "detail": f"{type(exc).__name__}: {exc}"[:200]})
        summary["ok"] = not summary["errors"]
        try:
            progress = self.quest_progress(tenant, member,
                                           now=moment)
            summary["claimable"] = progress["claimable"]
            summary["claimable_total"] = \
                progress["claimable_total"]
            summary["next_step"] = progress["next_step"]
            summary["progress"] = {
                "starter": _quest_brief(progress["starter"]),
                "daily": _quest_brief(progress["daily"]),
                "lines": progress["lines"]}
        except Exception as exc:  # noqa: BLE001 - named
            summary["errors"].append({
                "reason": "quest_progress_error",
                "detail": f"{type(exc).__name__}: {exc}"[:200]})
            summary["ok"] = False
        return summary

    def feed_guild_events(self, tenant, member, events, *,
                          base_op="", now=None):
        """Feed proven arena events into the member's claimed
        guild quest (wave 54), exactly once per feed op id.

        Only claimed-quest events feed: a member with no
        guild, or no claimed quest for the event, mints no
        guild state and hears nothing.  Explore dedupes per
        source per tenant-local day (quest-book discipline),
        so refreshing a menu cannot farm a guild quest.
        Completion pays contributors on the canonical ledger
        inside the hall; hooks publish into living news.
        Never raises: failures come back named."""
        summary: dict[str, Any] = {
            "ok": True, "fed": [], "completed": [],
            "skipped": [], "errors": [], "notify": []}
        hall = getattr(self, "guilds", None)
        if hall is None or not hall.has_tenant(tenant):
            summary["skipped"].append(
                {"reason": "no_guild_state"})
            return summary
        moment = float(now if now is not None else time.time())
        cfg = self._tenant_cfg(tenant)
        day = local_date((cfg or {}).get("timezone") or "UTC",
                         moment)
        from .guilds import QUEST_EVENTS
        alias = {"markets": "market_trade"}
        with self._lock:
            for row in events or []:
                if not isinstance(row, dict):
                    continue
                event = alias.get(
                    str(row.get("event") or "").lower(),
                    str(row.get("event") or "").lower())
                if event not in QUEST_EVENTS:
                    continue
                who = str(row.get("member") or member)
                # peek only: no guild / no claimed quest for
                # this event = no state minted, no noise
                tenant_state = hall.state["tenants"].get(
                    str(tenant)) or {}
                record = (tenant_state.get("members") or {}) \
                    .get(canonical_member_key(who)) or {}
                guild_id = record.get("guild_id") or ""
                claim = next(
                    (q for q in (tenant_state.get("quests")
                                 or {}).values()
                     if q.get("status") == "claimed"
                     and q.get("guild_id") == guild_id
                     and q.get("event") == event), None)
                if not guild_id or claim is None:
                    summary["skipped"].append({
                        "member": who, "event": event,
                        "reason": "no_claimed_guild_quest"})
                    continue
                source = str(row.get("source") or event)
                feed_op = (f"{base_op}:guild-quest:{who}:"
                           f"{event}:{source}" if base_op
                           else "guild-feed:"
                           + secrets.token_hex(12))
                seen_key = (f"guild|{tenant}|{who}|{day}|"
                            f"{source}")
                if event == "explore":
                    seen_op = self._quest_feed_seen.get(seen_key)
                    if seen_op and seen_op != feed_op:
                        summary["skipped"].append({
                            "member": who, "event": event,
                            "source": source,
                            "reason":
                                "already_explored_today"})
                        continue
                try:
                    from .tick_hooks import _hook_ids, _new_hooks, publish_guild_hooks
                    before = _hook_ids(hall, tenant)
                    result = hall.record_event(
                        tenant, who, event,
                        amount=max(1, int(
                            row.get("amount") or 1)),
                        op_id=feed_op, now=moment, cfg=cfg)
                    self.persist_guilds()
                    if event == "explore" and result.get("ok"):
                        self._quest_feed_seen[seen_key] = feed_op
                    summary["fed"].append({
                        "member": who, "event": event,
                        "source": source,
                        "progress": result.get("progress"),
                        "duplicate": bool(
                            result.get("duplicate")),
                        "legs": _redact_legs(
                            result.get("legs"))})
                    if result.get("completed") and not \
                            result.get("duplicate"):
                        summary["completed"].append({
                            "member": who, "event": event,
                            "quest": result.get("quest"),
                            "reply": result.get("reply")})
                        fresh = _new_hooks(hall, tenant, before)
                        published = publish_guild_hooks(
                            self.arena, tenant, fresh,
                            now=moment, base_op=feed_op)
                        summary["notify"].extend(
                            published["notify"])
                except Exception as exc:  # noqa: BLE001 - named
                    summary["errors"].append({
                        "member": who, "event": event,
                        "reason": "guild_feed_error",
                        "detail": f"{type(exc).__name__}: {exc}"
                                  [:200]})
            try:
                self._save_books(tenant)
            except Exception as exc:  # noqa: BLE001 - named
                summary["errors"].append({
                    "reason": "guild_feed_persist_error",
                    "detail": f"{type(exc).__name__}: {exc}"
                              [:200]})
        summary["ok"] = not summary["errors"]
        return summary

    def _feed_department_result(self, name, tenant, member, argv,
                                out, *, op_id, now):
        """Feed a department dispatch result into quests and
        surface progress: summary on the result always, a
        progress line on the reply when a step completed or
        money is claimable (quest-family replies already carry
        the dynamic menu).  Feeding never sinks the verb."""
        result = out.get("result") or {}
        if not isinstance(result, dict) \
                or "quest_feed" in result:
            return out
        # wave 56: proven carnival plays / quest claims feed
        # hidden seasonal achievements (record_action), even
        # when the verb itself feeds no quest event
        seasonal_feed = None
        feed_spec = self._seasonal_feed_spec(name, argv, result)
        if feed_spec:
            seasonal_feed = self.feed_seasonal_action(
                tenant, member, feed_spec[0],
                count=feed_spec[1], op_id=op_id, now=now)
        try:
            events, auto_start = department_quest_events(
                name, argv, result)
            if not events and not auto_start:
                if seasonal_feed:
                    result = dict(result)
                    result["seasonal_feed"] = seasonal_feed
                    out = dict(out)
                    out["result"] = result
                    if seasonal_feed.get("notify"):
                        out["notify"] = list(
                            out.get("notify") or []) \
                            + seasonal_feed["notify"]
                return out
            summary = self.feed_quest_events(
                tenant, member, events, base_op=op_id, now=now,
                auto_start=auto_start)
        except Exception as exc:  # noqa: BLE001 - named
            summary = {"ok": False, "errors": [{
                "reason": "quest_feed_error",
                "detail": f"{type(exc).__name__}: {exc}"[:200]}]}
        # wave 54: the same proven events feed a claimed
        # guild quest (guild primaries feed nothing into
        # themselves beyond explore, deduped per day)
        guild_summary = None
        try:
            guild_summary = self.feed_guild_events(
                tenant, member, events, base_op=op_id, now=now)
        except Exception as exc:  # noqa: BLE001 - named
            guild_summary = {"ok": False, "errors": [{
                "reason": "guild_feed_error",
                "detail": f"{type(exc).__name__}: {exc}"[:200]}],
                "fed": [], "completed": [], "notify": []}
        result = dict(result)
        result["quest_feed"] = summary
        if seasonal_feed:
            result["seasonal_feed"] = seasonal_feed
            if seasonal_feed.get("notify"):
                out = dict(out)
                out["notify"] = list(out.get("notify") or []) \
                    + seasonal_feed["notify"]
        if guild_summary and (guild_summary.get("fed")
                              or guild_summary.get("errors")):
            result["guild_quest_feed"] = guild_summary
            if guild_summary.get("notify"):
                out = dict(out)
                out["notify"] = list(out.get("notify") or []) \
                    + guild_summary["notify"]
            for done in guild_summary.get("completed") or []:
                if done.get("reply"):
                    out = dict(out)
                    out["reply"] = (
                        str(out.get("reply") or "")
                        + "\n\n⚜ " + str(done["reply"]))
        out = dict(out)
        out["result"] = result
        if result.get("menu") == "quest_menu" and (
                summary.get("fed") or summary.get("auto_started")):
            # feeding happened after _wrap built the dynamic
            # menu (register/paycheck): rebuild it from live
            # progress so claim/next-step buttons are current
            try:
                progress = self.quest_progress(tenant, member,
                                               now=now)
                menu = self.open_quest_menu(
                    tenant, member,
                    str(result.get("quest_menu_body") or ""),
                    now, progress=progress)
                result.update(menu)
                result["quest_progress"] = {
                    "starter": _quest_brief(progress["starter"]),
                    "daily": _quest_brief(progress["daily"]),
                    "claimable": progress["claimable"],
                    "claimable_total":
                        progress["claimable_total"],
                    "next_step": progress["next_step"]}
                out["result"] = result
                head = str(result.get("quest_menu_body") or "")
                out["reply"] = (head + "\n\n"
                                + menu["numbered"]).strip()
            except Exception:  # noqa: BLE001 - summary stands
                pass
        if summary.get("completed"):
            if name not in ("arena_quest", "arena_quickstart",
                            "arena_register", "arena_paycheck",
                            "arena_promotion", "arena_depart",
                            "arena_return"):
                lines = (summary.get("progress") or {}).get(
                    "lines") or []
                if lines:
                    out["reply"] = (str(out.get("reply") or "")
                                    + "\n\n🎯 Quest update:\n"
                                    + "\n".join(lines))
        if summary.get("errors"):
            out["reply"] = (str(out.get("reply") or "")
                            + "\n⚠️ Quest progress could not be "
                              "recorded ("
                            + str(summary["errors"][0].get(
                                "reason"))
                            + ") — the action itself stands; "
                              "retrying the command heals it.")
        return out

    # ── Treasury Card aggregation (wave 282) ───────────────────
    def treasury_readers(self, *, now=None):
        """Department readers for the Treasury Card net-worth
        aggregation: land plots, offshore/held claim, empire
        till/safe/garage/tax-due.  Each read is tenant+member
        bound by its own department; failures are named
        unavailable by the aggregator, never zeroed."""
        return {
            "land": lambda t, m: self.land.myplots(t, m, now=now),
            "vaults": lambda t, m: self.vaults.balances(
                t, m, now=now),
            "empire": lambda t, m: self.empire.treasury_read(t, m),
        }

    def treasury_card(self, tenant, member, *, now=None,
                      display_name=""):
        """Aggregated living-economy Treasury Card packet:
        core wallet/bank/markets/property plus land, vaults
        and empire, one honest net worth, deep doors in the
        text.  Read-only."""
        return self.arena.treasury_packet(
            tenant, member, now=now, display_name=display_name,
            readers=self.treasury_readers(now=now))

    # ── dispatch ───────────────────────────────────────────────
    def dispatch(self, command, tenant, member, args=None, *,
                 role="member", op_id="", now=None,
                 display_name=""):
        entry = resolve_department_command(command)
        if entry is None:
            return {"ok": False, "command": None,
                    "result": {"ok": False,
                               "reason": "unknown_command"},
                    "reply": "Unknown arena department command. "
                             "Try /arena_home.",
                    "notify": []}
        name = entry["name"]
        argv = args.split() if isinstance(args, str) else \
            [str(a) for a in (args or [])]
        moment = float(now if now is not None else time.time())
        with self._lock:
            # uniform exactly-once at the hub: some department
            # wrappers compose legs and drop the duplicate flag;
            # a redelivered message id must still stand down
            receipt_key = f"cmd:{op_id}" if op_id else ""
            if receipt_key and receipt_key in self._op_receipts:
                return {"ok": True, "command": name,
                        "duplicate": True,
                        "result": {"ok": True,
                                   "duplicate": True},
                        "reply": "", "notify": []}
            try:
                out = self._dispatch_inner(
                    name, tenant, member, argv, role=role,
                    op_id=op_id, now=moment,
                    display_name=display_name)
            except Exception as exc:  # noqa: BLE001 - named
                out = {"ok": False,
                       "result": {"ok": False,
                                  "reason": "department_error",
                                  "detail": f"{type(exc).__name__}:"
                                            f" {exc}"[:300]},
                       "reply": f"⚠️ {name} hit a department "
                                f"error ({type(exc).__name__}: "
                                f"{exc}). Nothing was silently "
                                "dropped — try again or tell an "
                                "admin.",
                       "notify": []}
            # wave 31: department verbs feed quests inside the
            # same lock/receipt as the verb itself
            out = self._feed_department_result(
                name, tenant, member, argv, out,
                op_id=op_id, now=moment)
            if receipt_key:
                self._op_receipts[receipt_key] = name
            # snapshot departments persist after every dispatch
            # (reads can create tenant state; exactly-once
            # receipts live in the snapshots)
            try:
                self._save_books(tenant)
                if name in LIFE_KINDS:
                    self.persist_life()
                if name in EMPIRE_KINDS:
                    self.persist_empire()
                if name in TOURNAMENT_KINDS \
                        or name == "arena_tournament_card":
                    # card view opens/advances the season clock
                    self.persist_tournament()
                if name in CARNIVAL_KINDS:
                    self.persist_carnival()
                if name in GUILD_KINDS:
                    self.persist_guilds()
                if name in SEASONAL_KINDS:
                    self.persist_seasonal()
            except Exception as exc:  # noqa: BLE001 - named
                out = dict(out)
                out["persist_error"] = \
                    f"{type(exc).__name__}: {exc}"[:200]
        result = out.get("result") or {}
        if isinstance(result, dict) and result.get("duplicate"):
            out["duplicate"] = True
        out.setdefault("command", name)
        out.setdefault("notify", [])
        if not str(out.get("reply") or "").strip() \
                and not out.get("duplicate"):
            out["reply"] = _humanize(
                f"🏟 {entry['blurb']}", result)
        return out

    def _usage(self, name):
        entry = _BY_NAME[name]
        return {"ok": False,
                "result": {"ok": False, "reason": "usage",
                           "usage": f"/arena {entry['verb']} "
                                    f"{entry['args']}".strip()},
                "reply": f"Usage: /arena {entry['verb']} "
                         f"{entry['args']}".strip()
                         + f"\n{entry['blurb']}",
                "notify": []}

    def _wrap(self, title, result, *, tenant, member, now,
              menu_id="", reply=""):
        result = dict(result) if isinstance(result, dict) \
            else {"ok": True, "value": result}
        notify = result.pop("notify", []) or []
        body = reply or _humanize(title, result)
        out = {"ok": bool(result.get("ok", True)),
               "result": result, "reply": body,
               "notify": list(notify)}
        if menu_id == "quest_menu":
            # wave 31: dynamic buttons from live progress, not
            # a static list — claim/next-step/daily/paycheck
            progress = self.quest_progress(tenant, member,
                                           now=now)
            result["quest_menu_body"] = body
            menu = self.open_quest_menu(tenant, member, body,
                                        now, progress=progress)
            result.update(menu)
            result["quest_progress"] = {
                "starter": _quest_brief(progress["starter"]),
                "daily": _quest_brief(progress["daily"]),
                "claimable": progress["claimable"],
                "claimable_total": progress["claimable_total"],
                "next_step": progress["next_step"]}
            out["reply"] = (body + "\n\n"
                            + menu["numbered"]).strip()
        elif menu_id:
            menu = self._open_menu(tenant, member, menu_id,
                                   body, now)
            result.update(menu)
            out["reply"] = menu["numbered"]
        return out

    def _dispatch_inner(self, name, tenant, member, argv, *,
                        role, op_id, now, display_name=""):
        dept = _BY_NAME[name]["department"]
        if dept == "arena-canary":
            return self._canary(name, tenant, member, argv,
                                role=role, op_id=op_id, now=now)
        if dept == "arena-saga":
            return self._saga(name, tenant, member, argv,
                              role=role, op_id=op_id, now=now)
        if dept == "designux-motion-cards":
            return self._motion(name, tenant, member, argv,
                                role=role, op_id=op_id, now=now)
        if dept == "arena-card-atelier":
            return self._card(name, tenant, member, argv,
                                role=role, op_id=op_id, now=now)
        if dept == "arena-tournament":
            return self._tournament(name, tenant, member, argv,
                                    role=role, op_id=op_id,
                                    now=now,
                                    display_name=display_name)
        if dept == "arena-carnival":
            return self._carnival(name, tenant, member, argv,
                                  role=role, op_id=op_id,
                                  now=now,
                                  display_name=display_name)
        if dept == "arena-guilds":
            return self._guild(name, tenant, member, argv,
                               role=role, op_id=op_id, now=now,
                               display_name=display_name)
        if dept == "arena-seasonal":
            return self._seasonal(name, tenant, member, argv,
                                  role=role, op_id=op_id,
                                  now=now,
                                  display_name=display_name)
        if dept == "arena-empire":
            return self._empire(name, tenant, member, argv,
                                  role=role, op_id=op_id,
                                  now=now)
        if dept == "arena-life":
            return self._life(name, tenant, member, argv,
                              role=role, op_id=op_id, now=now)
        if dept == "arena-land":
            return self._land(name, tenant, member, argv,
                              role=role, op_id=op_id, now=now)
        if dept == "arena-combat":
            return self._combat(name, tenant, member, argv,
                                op_id=op_id, now=now)
        handler = getattr(self, "_cmd_" + name[len("arena_"):],
                          None)
        if handler is None:  # catalog/handler drift: loud
            raise RuntimeError(f"no handler for {name}")
        return handler(tenant, member, argv, role=role,
                       op_id=op_id, now=now)

    def _canary(self, name, tenant, member, argv, *, role,
                op_id, now):
        """Hack-mas canary leaf: tappable judge demo over the
        existing devon_canary organ (not rebuilt).  Artifact
        name + store are scoped per tenant+member under the
        arena data dir, so one member's sabotage tap can
        never touch another member's (or the HTTP/registry
        judge-artifact's) evidence.  Garbage subverbs/modes
        refuse by name and seal nothing; every reply reopens
        canary_home so the next tap is always there."""
        from ..tools.devon_canary import (
            SABOTAGE_MODES, devon_canary,
            format_devon_canary_query)
        argv = [str(a).strip().lower() for a in (argv or [])]
        sub = argv[0] if argv else "status"
        reads = {"status", "verify", "receipts", "verify_chain",
                 "latency", "quarantine"}
        if sub in reads:
            if len(argv) > 1:
                return self._usage(name)
            action, mode = sub, "flip_byte"
        elif sub == "seal":
            if len(argv) > 1:
                return self._usage(name)
            action, mode = "seal", "flip_byte"
        elif sub in ("judge", "sabotage"):
            if len(argv) > 2:
                return self._usage(name)
            mode = argv[1] if len(argv) == 2 else "flip_byte"
            if mode not in SABOTAGE_MODES:
                result = {"ok": False, "action": sub,
                          "error_kind": "bad_input",
                          "error": f"unknown sabotage mode "
                                   f"{mode!r}; modes: "
                                   f"{', '.join(SABOTAGE_MODES)}; "
                                   "nothing sealed"}
                return self._wrap(
                    "🐤 Canary", result, tenant=tenant,
                    member=member, now=now,
                    menu_id="canary_home",
                    reply=f"🐤 {result['error']}")
            action = sub
        elif sub in ("repair", "reexecute"):
            if len(argv) > 1:
                return self._usage(name)
            action, mode = sub, "flip_byte"
        else:
            return self._usage(name)
        scope = hashlib.sha256(
            f"{tenant}\x00{canonical_member_key(member)}"
            .encode()).hexdigest()[:16]
        store = str(self.data_dir / "_canary")
        result = dict(devon_canary(
            action, name=f"canary-{scope}", mode=mode,
            op_id=op_id or "", store_path=store))
        result["scoped"] = "tenant+member"
        body = format_devon_canary_query(result)
        if not str(body or "").strip():
            body = _humanize("🐤 Canary", result)
        return self._wrap("🐤 Canary", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="canary_home", reply=body)

    def _saga(self, name, tenant, member, argv, *, role,
              op_id, now):
        """Route a saga primary through wave-47 routing (the
        same leaf binding uses): chapter-bound stance taps,
        exactly-once receipts, saga menu on every reply.
        Result normalized to the hub menu shape."""
        from .binding import _normalize_saga_out
        from .wave47_saga_routing import dispatch_saga_command
        out = dispatch_saga_command(
            self.arena, tenant, member, name, argv,
            role=role, now=now, op_id=op_id)
        return _normalize_saga_out(out)

    # ── Life Sim (wave 33) ───────────────────────────────────
    def _life(self, name, tenant, member, argv, *, role,
              op_id, now):
        """Route a life primary to LifeSim.dispatch with the
        tenant's own arena config (preset/regions/timezone/theme/
        life_sim policy) and the message-id op_id.  Every life
        reply opens the life menu (buttons + numbered), so the
        next step is always tappable; refusals answer in words."""
        cfg = self._tenant_cfg(tenant)
        if cfg:
            self.life.set_config(tenant, cfg)
        # Bound Lagos money refuses an empty op_id (exactly-once
        # discipline).  A surface with no message id still gets
        # honest service: each such dispatch is a distinct
        # operation under a fresh id — never false-deduped, and
        # redelivery dedupe rests on the platform id when present.
        life_op = op_id or f"life:anon:{secrets.token_hex(12)}"
        result = dict(self.life.dispatch(
            tenant, member, name, argv, now=now, op_id=life_op))
        if name == "arena_life" and result.get("ok"):
            # the department menu payload is replaced by the hub
            # session menu (same action ids, bound session)
            status = result.get("status") or {}
            needs = status.get("needs") or {}
            balance = status.get("balance") or {}
            home = status.get("home") or {}
            body = (
                f"🏙 Life — ⚡{needs.get('energy', 0):.0f} "
                f"🧼{needs.get('hygiene', 0):.0f} "
                f"🎉{needs.get('fun', 0):.0f} "
                f"💪{needs.get('fitness', 0):.0f} · "
                f"cash {balance.get('cash', 0)} · "
                f"savings {balance.get('savings', 0)} · "
                f"{home.get('tier', 'bunk')}")
            for key in ("whatsapp", "telegram", "numbered",
                        "actions", "title", "menu_id"):
                result.pop(key, None)
            return self._wrap(body, result, tenant=tenant,
                              member=member, now=now,
                              menu_id="life_menu", reply=body)
        title = f"🏙 {_BY_NAME[name]['blurb']}"
        body = _humanize(title, result)
        return self._wrap(title, result, tenant=tenant,
                          member=member, now=now,
                          menu_id="life_menu", reply=body)



    # ── Card Atelier (wave 51) ───────────────────────────────
    def _motion(self, name, tenant, member, argv, *,
                role, op_id, now):
        """Motion card primary: generated storyboard packet +
        poster photo lane result + buttons/numbered. Fake legs
        labelled; live tap/photo proof owed."""
        from .motion_card_delivery import (
            build_motion_card_packet,
            motion_card_result,
            parse_motion_args,
        )
        parsed = parse_motion_args(
            argv, allow_moment=name == "arena_moment_card")
        if parsed.get("unknown"):
            return self._usage(name)
        data = {"moment": parsed.get("moment") or "result",
                "tenant": tenant}
        packet = build_motion_card_packet(
            name, data, tenant=tenant,
            theme=parsed.get("theme"),
            reduced_motion=bool(parsed.get("reduced")),
            accessible=bool(parsed.get("accessible")))
        result = motion_card_result(packet)
        actions = [
            {"id": "motion_festival", "label": "🎪 Festival card",
             "command": "festival_card", "args": "",
             "handler": "command"},
            {"id": "motion_moment", "label": "🏟 Moment card",
             "command": "arena_moment_card", "args": "",
             "handler": "command"},
            {"id": "card_land", "label": "🏞 Land card",
             "command": "arena_land_card", "args": "",
             "handler": "command"}]
        return self._card_reply(
            name, tenant, member, now,
            title="🎬 Motion card",
            body=result.get("caption") or result.get("plain_text") or "Motion card ready.",
            actions=actions, result=result)

    def _card_reply(self, name, tenant, member, now, *,
                    title, body, actions, result):
        """One card reply: caption/body + dynamic button menu
        (WA buttons/list + TG keyboard + numbered, tenant+
        member-bound session) + the atelier packet in the
        result.  Delivery legs are fake/pending labelled —
        no transport is injected at the hub, so nothing is
        claimed sent; the photo packet rides the result for
        the surface send lane (live photo proof owed)."""
        from .card_delivery import deliver_card_packet
        packet = result.get("card_art")
        if packet:
            result["delivery"] = deliver_card_packet(
                packet, None, recipient=tenant)
            note = ("🖼 Card photo packet ready "
                    f"({result.get('raster_status')}); live "
                    "photo send not yet probed — caption + "
                    "buttons below work now.")
        else:
            result["delivery"] = [{
                "channel": "card", "status": "pending",
                "recipient": tenant,
                "reason": result.get("card_reason")
                          or "no card packet"}]
            note = ""
        opened = self._open_menu(
            tenant, member, _BY_NAME[name]["menu"], "", now,
            actions=actions, title=title)
        result.update(opened)
        reply = body
        if note:
            reply += "\n" + note
        reply = (reply + "\n\n" + opened["numbered"]).strip()
        return {"ok": bool(result.get("ok", True)),
                "command": name, "result": result,
                "reply": reply, "notify": []}

    def _card(self, name, tenant, member, argv, *,
              role, op_id, now):
        """Route a Card Atelier primary to its department read
        seam: land office quote (read-only), published rich
        list, or the championship public cup.  Read-only,
        public-first; refusals/usage answer in words with
        buttons, never silent."""
        from .card_delivery import (
            build_tournament_card_packet,
            land_card_actions,
            parse_card_args,
            rich_list_card_actions,
            tournament_card_actions,
        )
        parsed = parse_card_args(
            argv, allow_district=name == "arena_land_card")
        if parsed["unknown"]:
            return self._usage(name)
        theme = parsed["theme"]
        cfg = self._tenant_cfg(tenant) or {}
        if name == "arena_land_card":
            from .land_card import quote_from_land_office
            district = parsed["district"]
            if not district:
                rows = (self.land.districts(tenant, now=now)
                        .get("districts") or [])
                district = rows[0]["id"] if rows else ""
            card = quote_from_land_office(
                self.land, tenant, member, district,
                count=parsed["count"], theme=theme, now=now)
            if not card.get("ok"):
                known = ", ".join(card.get("districts") or [])
                body = (f"🏞 No land card for {district!r} "
                        f"({card.get('reason')})."
                        + (f" Districts: {known}." if known
                           else ""))
                result = {"ok": False,
                          "reason": card.get("reason"),
                          "districts": card.get("districts"),
                          "card_art": None,
                          "card_reason": "unknown_district"}
                actions = [
                    {"id": "card_land", "label": "🏞 Land card",
                     "command": "arena_land_card", "args": "",
                     "handler": "command"},
                    {"id": "districts", "label": "🗺️ Districts",
                     "command": "arena_districts", "args": "",
                     "handler": "command"}]
                return self._card_reply(
                    name, tenant, member, now,
                    title="🏞 Land card", body=body,
                    actions=actions, result=result)
            result = {
                "ok": True, "kind": "land",
                "quote_id": card["quote_id"],
                "status": card["status"],
                "district": card["district"],
                "scarcity": card["scarcity"],
                "pricing": card["pricing"],
                "payment": card["payment"],
                "disclosures": card["disclosures"],
                "caption": card["caption"],
                "plain_text": card["plain_text"],
                "image": card["image"],
                "raster_status": card["raster_status"],
                "card_art": card["card_art"],
                "buttons": card["buttons"],
                "action_map": card["action_map"],
                "settlement_legs": card["settlement_legs"],
                "theme": card["theme"],
                "theme_display": card["theme_display"],
            }
            return self._card_reply(
                name, tenant, member, now,
                title=f"🏞 {card['district']['name']} land card",
                body=card["caption"],
                actions=land_card_actions(card), result=result)
        if name == "arena_rich_list_card":
            from .rich_list import build_rich_list_packet
            lists = self.markets.lists(tenant, now=now)
            world = str((cfg.get("theme") or {})
                        .get("world_name") or "Arena")
            if theme is None:
                # tenant rotation for the tenant-local day
                from datetime import date as _date

                from ..designux.identity import theme_for_day
                from .clock import local_date
                day = _date.fromisoformat(local_date(
                    cfg.get("timezone") or "UTC", now))
                theme = theme_for_day(tenant, day).theme
            packet = build_rich_list_packet(
                lists, tenant=tenant, theme=theme,
                edition=lists.get("edition", 1),
                world_name=world, now=now)
            body = packet["caption"]
            if not packet["rows"]:
                body += ("\nNo tycoons ranked yet — the first "
                         "published edition writes the card.")
            result = {
                "ok": True, "kind": "rich_list",
                "packet_id": packet["packet_id"],
                "edition": packet["edition"],
                "rows": packet["rows"], "fx": packet["fx"],
                "totals": packet["totals"],
                "caption": packet["caption"],
                "image": packet["image"],
                "raster_status": packet["raster_status"],
                "card_art": packet["card_art"],
                "card_reason": (None if packet["card_art"]
                                else "no_entries_no_card"),
                "theme": packet["theme"],
                "theme_display": packet["theme_display"],
                "privacy": packet["privacy"],
            }
            return self._card_reply(
                name, tenant, member, now,
                title="💰 Rich List card", body=body,
                actions=rich_list_card_actions(), result=result)
        # arena_tournament_card
        view = self.tournament.view(
            tenant, member, now=now, cfg=cfg or None)
        cup = view.get("tournament") or {}
        packet = build_tournament_card_packet(
            cup, tenant=tenant, theme=theme)
        body = str(view.get("reply") or "🏆 Championship")
        if packet is None:
            entrants = [e.get("name") for e in
                        cup.get("entrants") or []]
            body += ("\n🖼 No bracket card yet — the bracket "
                     "seeds when registration closes; no "
                     "matches are invented for the picture.")
            if entrants:
                body += ("\nEntered: "
                         + ", ".join(str(e) for e in entrants))
            result = {"ok": True, "kind": "tournament",
                      "tournament": cup, "card_art": None,
                      "card_reason": "bracket_not_seeded",
                      "raster_status": "no_bracket_no_card"}
        else:
            body += "\n" + packet["plain_caption"]
            result = {"ok": True, "kind": "tournament",
                      "tournament": cup, "card_art": packet,
                      "image": packet["image"],
                      "raster_status": packet["raster_status"],
                      "caption": packet["caption"],
                      "plain_text": packet["plain_caption"],
                      "alt_text": packet["alt_text"]}
        return self._card_reply(
            name, tenant, member, now,
            title=f"🏆 {cup.get('name') or 'Tournament'} card",
            body=body, actions=tournament_card_actions(),
            result=result)


    # ── Championship (wave 51) ───────────────────────────────
    def _tournament(self, name, tenant, member, argv, *,
                    role, op_id, now, action_id="",
                    display_name=""):
        """Route a championship primary (or a dynamic
        ``arena:cup_*`` tap) to the one persisted
        TournamentHall with tenant/member/role and the
        message-id op_id (exactly-once at hub AND hall AND
        canonical ledger).  Every reply opens the hall's
        dynamic menu (enter/withdraw, back-a-named-entrant,
        tactic picks — WA buttons/list + TG keyboard +
        numbered, tenant+member-bound hub session), refusals
        answer in words, hooks publish into living news, and
        the saga brief bends a fresh season's genesis.
        Authority is tenant law: any stranger may view/enter/
        back; only this room's owner/admin may force/cancel."""
        from .tick_hooks import publish_tournament_hooks, saga_brief_for
        hall = self.tournament
        args = [str(a) for a in argv]
        sub = args[0].lower() if args else ""
        # No message id = each dispatch is a distinct operation
        # under a fresh id (wave-33 life law), never
        # false-deduped; redelivery dedupe rests on the
        # platform id when present.
        op = op_id or f"cup:anon:{secrets.token_hex(12)}"
        cfg = self._tenant_cfg(tenant)
        brief = saga_brief_for(self.arena, tenant) or None
        entry = _BY_NAME[name]

        def usage(extra=""):
            body = (f"Usage: /arena {entry['verb']} "
                    f"{entry['args']}".strip()
                    + f"\n{entry['blurb']}")
            if extra:
                body = extra + "\n" + body
            return {"ok": False, "reason": "usage",
                    "reply": body}

        verb = name[len("arena_tournament"):]
        verb = verb[1:] if verb.startswith("_") else "home"
        try:
            if action_id:
                # dynamic tap: cup_enter / cup_back /
                # cup_bet_<entrant>_<stake> / cup_tactic_<t> /
                # cup_withdraw / cup_bracket / cup_honours /
                # cup_advance / cup_home
                result = dict(hall.dispatch(
                    tenant, member, action_id, {},
                    op_id=op, now=now, name=display_name,
                    role=role, cfg=cfg, saga_brief=brief))
            elif verb == "home":
                result = dict(hall.view(
                    tenant, member, now=now, cfg=cfg,
                    saga_brief=brief))
            elif verb == "enter":
                result = dict(hall.enter(
                    tenant, member, name=display_name,
                    op_id=op, now=now, cfg=cfg,
                    saga_brief=brief))
            elif verb == "withdraw":
                if sub == "forfeit":
                    result = dict(hall.forfeit(
                        tenant, member, op_id=op, now=now))
                else:
                    result = dict(hall.withdraw(
                        tenant, member, op_id=op, now=now))
            elif verb == "bet":
                if not args:
                    result = dict(hall.dispatch(
                        tenant, member, "cup_back", {},
                        op_id="", now=now, role=role, cfg=cfg,
                        saga_brief=brief))
                else:
                    # <entrant...> <amount> [match <match-id>]
                    market, match_id = "champion", ""
                    rest = list(args)
                    if "match" in [a.lower() for a in rest]:
                        idx = [a.lower()
                               for a in rest].index("match")
                        market = "match"
                        match_id = (rest[idx + 1]
                                    if idx + 1 < len(rest)
                                    else "")
                        rest = rest[:idx]
                    amount = (_amount(rest[-1])
                              if len(rest) >= 2 else None)
                    if amount is None:
                        result = usage(
                            "Backing needs an entrant and a "
                            "stake, or tap 🎟 Back an entrant.")
                    else:
                        result = dict(hall.bet(
                            tenant, member,
                            " ".join(rest[:-1]), amount,
                            market=market, match_id=match_id,
                            name=display_name,
                            op_id=op, now=now))
            elif verb == "tactic":
                if sub in ("press", "balance", "counter"):
                    result = dict(hall.tactic(
                        tenant, member, sub, op_id=op, now=now))
                elif sub == "forfeit":
                    result = dict(hall.forfeit(
                        tenant, member, op_id=op, now=now))
                else:
                    result = usage(
                        "Tactics: press, balance or counter "
                        "(or forfeit).")
            elif verb == "bracket":
                result = dict(hall.bracket(tenant, member,
                                           now=now))
            elif verb == "honours":
                result = dict(hall.honours(tenant, member,
                                           now=now))
            elif verb == "advance":
                if sub == "cancel":
                    result = dict(hall.cancel(
                        tenant, role=role, member=member,
                        op_id=op, now=now))
                elif sub in ("", "force"):
                    result = dict(hall.advance(
                        tenant, now=now, force=sub == "force",
                        role=role, member=member, op_id=op,
                        cfg=cfg, saga_brief=brief))
                else:
                    result = usage(
                        "Advance plays due rounds; force and "
                        "cancel are room owner/admin only.")
            else:  # catalog/handler drift: loud, never silent
                result = usage(f"Unknown championship verb "
                               f"{verb!r}.")
        except Exception as exc:  # noqa: BLE001 - named reply
            result = {"ok": False, "reason": "tournament_error",
                      "reply": f"⚠️ Championship error "
                               f"({type(exc).__name__}: {exc}). "
                               "Nothing was silently dropped."}
        # hooks -> living news + major-transition notify
        notify = []
        hooks = result.get("hooks") or []
        if hooks and not result.get("duplicate"):
            try:
                published = publish_tournament_hooks(
                    self.arena, tenant, hooks, now=now,
                    base_op=op)
                result["news_published"] = \
                    published["published"]
                notify = published["notify"]
            except Exception as exc:  # noqa: BLE001 - named
                result["hook_publish_error"] = \
                    f"{type(exc).__name__}: {exc}"[:200]
        body = str(result.pop("reply", "") or "").strip()
        dynamic = result.pop("actions", None) or []
        for key in ("whatsapp", "telegram", "numbered",
                    "menu", "plain"):
            result.pop(key, None)
        if not body:
            body = _humanize(f"🏆 {entry['blurb']}", result)
        if not dynamic:
            # usage/refusal results still carry the live
            # dynamic menu (buttons everywhere, never a
            # static-only reply)
            try:
                dynamic = hall.dispatch(
                    tenant, member, "cup_home", {},
                    op_id="", now=now, name=display_name,
                    role=role, cfg=cfg,
                    saga_brief=brief).get("actions") or []
            except Exception:  # noqa: BLE001 - static fallback
                dynamic = []
        actions = [{
            "id": str(a.get("id") or ""),
            "label": str(a.get("label") or a.get("id") or ""),
            "command": str(a.get("command") or name),
            "args": str(a.get("id") or ""),
            "handler": "tournament_action"}
            for a in dynamic if a.get("id")]
        cup = result.get("tournament") or {}
        title = (f"🏆 {cup['name']}" if cup.get("name")
                 else "🏆 Championship")
        opened = self._open_menu(
            tenant, member, "tournament_home", "", now,
            actions=actions or None, title=title)
        result.update(opened)
        result["bound"] = bool(getattr(hall, "bound", False))
        command = name
        if action_id:
            static = DEPARTMENT_ACTIONS.get(action_id)
            if static is not None:
                command = static[0]
            elif action_id.startswith("cup_bet_"):
                command = "arena_tournament_bet"
            elif action_id.startswith("cup_tactic_"):
                command = "arena_tournament_tactic"
            elif action_id == "cup_back":
                command = "arena_tournament_bet"
        return {"ok": bool(result.get("ok", True)),
                "command": command,
                "result": result,
                "reply": (body + "\n\n"
                          + opened["numbered"]).strip(),
                "notify": notify}

    # ── Carnival + Guilds (wave 54) ──────────────────────────
    def _department_reply(self, name, tenant, member, now, *,
                          dept, result, before_hooks, base_op,
                          menu_id, title, handler,
                          action_id="", cfg=None, bound=None):
        """One carnival/guild/seasonal reply: publish fresh
        hooks into living news (+ major notify), redact legs
        to roles, open the department's dynamic menu as a
        tenant+member-bound hub session (WA buttons/list +
        TG keyboard + numbered fallback).  Usage/refusal
        results still carry the live dynamic menu."""
        from .tick_hooks import (
            _new_hooks,
            publish_carnival_hooks,
            publish_guild_hooks,
            publish_seasonal_hooks,
        )
        publish = {
            "carnival_action": publish_carnival_hooks,
            "seasonal_action": publish_seasonal_hooks,
        }.get(handler, publish_guild_hooks)
        notify = []
        if not result.get("duplicate"):
            fresh = _new_hooks(dept, tenant, before_hooks)
            if fresh:
                try:
                    published = publish(
                        self.arena, tenant, fresh, now=now,
                        base_op=base_op)
                    result["news_published"] = \
                        published["published"]
                    notify = published["notify"]
                except Exception as exc:  # noqa: BLE001
                    result["hook_publish_error"] = \
                        f"{type(exc).__name__}: {exc}"[:200]
        body = str(result.pop("reply", "") or "").strip()
        dynamic = result.pop("actions", None) or []
        for key in ("whatsapp", "telegram", "numbered",
                    "menu", "plain"):
            result.pop(key, None)
        if not dynamic:
            # usage/refusal: live dynamic menu from a view;
            # any legs that view moved (edition sponsor seed,
            # NPC guild seeding) surface on this result too,
            # exactly once, never hidden
            try:
                if handler == "seasonal_action":
                    # seasonal view is tenant-config shaped
                    # (locale/timezone/traditions): the
                    # fallback menu must name THIS room's
                    # live observance, never a UTC default
                    fallback = dept.view(
                        tenant, member, now=now, cfg=cfg)
                else:
                    fallback = dept.view(tenant, member,
                                         now=now)
                dynamic = fallback.get("actions") or []
                if fallback.get("legs"):
                    result["legs"] = list(
                        result.get("legs") or []) \
                        + list(fallback["legs"])
            except Exception:  # noqa: BLE001 - static fallback
                dynamic = []
        if "legs" in result:
            result["legs"] = _redact_legs(result.get("legs"))
        # seasonal grounds are pure (the hub posts their legs
        # canonically), so the caller states bound/fake
        # honestly per reply instead of a dept attribute
        result["bound"] = bool(
            getattr(dept, "bound", False)
            if bound is None else bound)
        result["fake_legs"] = not result["bound"]
        if not body:
            body = _humanize(
                f"{title} {_BY_NAME[name]['blurb']}", result)
        actions = [{
            "id": str(a.get("id") or ""),
            "label": str(a.get("label") or a.get("id") or ""),
            "command": str(a.get("command") or name),
            "args": str(a.get("id") or ""),
            "handler": handler}
            for a in dynamic if a.get("id")]
        # wave 55: dynamic carnival/guild menus carried no
        # way back home (static fallback had dept_home, live
        # actions dropped it) — append the door, WA cap 10
        if actions and not any(
                a["id"] == "dept_home" for a in actions):
            actions.append({
                "id": "dept_home", "label": "⬅ Arena home",
                "command": "arena_home", "args": "",
                "handler": "command"})
        opened = self._open_menu(
            tenant, member, menu_id, "", now,
            actions=actions or None, title=title)
        result.update(opened)
        command = name
        if action_id:
            static = DEPARTMENT_ACTIONS.get(action_id)
            if static is not None:
                command = static[0]
            else:
                for action in actions:
                    if action["id"] == action_id:
                        command = action["command"]
                        break
                else:
                    prefix = {
                        "carnival_action": "carnival_",
                        "seasonal_action": "seasonal_",
                    }.get(handler, "guild_")
                    if action_id.startswith(prefix) \
                            or action_id == "christmas_eve":
                        command = name
        return {"ok": bool(result.get("ok", True)),
                "command": command,
                "result": result,
                "reply": (body + "\n\n"
                          + opened["numbered"]).strip(),
                "notify": notify}

    def _carnival(self, name, tenant, member, argv, *,
                  role, op_id, now, action_id="",
                  display_name=""):
        """Route a carnival primary (or a dynamic
        ``arena:carnival_*`` tap) to the one persisted
        CarnivalGrounds with tenant/member/role and the
        message-id op_id (exactly-once at hub AND grounds
        AND canonical ledger).  Every reply opens the
        grounds' dynamic menu (pass, named stalls, game ->
        approach, cheer/tip named acts — WA buttons/list +
        TG keyboard + numbered, tenant+member-bound hub
        session), refusals answer in words, hooks publish
        into living news, and the saga brief bends a fresh
        edition's genesis.  Authority is tenant law: any
        stranger may view/buy a pass/play; only this room's
        owner/admin may force/cancel."""
        from .tick_hooks import _hook_ids, saga_brief_for
        grounds = self.carnival
        args = [str(a) for a in argv]
        sub = args[0].lower() if args else ""
        op = op_id or f"carnival:anon:{secrets.token_hex(12)}"
        cfg = self._tenant_cfg(tenant)
        brief = saga_brief_for(self.arena, tenant) or None
        entry = _BY_NAME[name]
        before = _hook_ids(grounds, tenant)

        def usage(extra=""):
            body = (f"Usage: /arena {entry['verb']} "
                    f"{entry['args']}".strip()
                    + f"\n{entry['blurb']}")
            if extra:
                body = extra + "\n" + body
            return {"ok": False, "reason": "usage",
                    "reply": body}

        verb = name[len("arena_carnival"):]
        verb = verb[1:] if verb.startswith("_") else "home"
        try:
            if action_id:
                result = dict(grounds.dispatch(
                    tenant, member, action_id, {},
                    op_id=op, now=now, name=display_name,
                    role=role, cfg=cfg, saga_brief=brief))
            elif verb == "home":
                result = dict(grounds.view(
                    tenant, member, now=now, cfg=cfg,
                    saga_brief=brief))
            elif verb == "pass":
                result = dict(grounds.buy_pass(
                    tenant, member, name=display_name,
                    op_id=op, now=now, cfg=cfg,
                    saga_brief=brief))
            elif verb == "stalls":
                if args:
                    result = dict(grounds.buy_stall(
                        tenant, member, " ".join(args),
                        name=display_name, op_id=op, now=now))
                else:
                    result = dict(grounds.stalls(
                        tenant, member, now=now))
            elif verb == "games":
                if not args:
                    result = dict(grounds.games(
                        tenant, member, now=now))
                elif len(args) >= 2 and args[-1].lower() in (
                        "bold", "steady", "clever"):
                    result = dict(grounds.play_game(
                        tenant, member, " ".join(args[:-1]),
                        args[-1].lower(), name=display_name,
                        op_id=op, now=now))
                elif len(args) == 1:
                    # pick a game, then the approach menu
                    result = dict(grounds.dispatch(
                        tenant, member, f"game_{args[0]}", {},
                        op_id="", now=now, name=display_name,
                        role=role, cfg=cfg, saga_brief=brief))
                else:
                    result = usage(
                        "Play it bold, steady or clever: "
                        "/arena carnival_games <game> "
                        "<approach>.")
            elif verb == "shows":
                if not args:
                    result = dict(grounds.shows(
                        tenant, member, now=now))
                elif sub == "tip" and len(args) >= 2:
                    amount = (_amount(args[-1])
                              if len(args) >= 3 else None)
                    act = " ".join(
                        args[1:-1] if amount else args[1:])
                    result = dict(grounds.tip(
                        tenant, member, act, amount or 0,
                        name=display_name, op_id=op, now=now))
                elif sub == "cheer" and len(args) >= 2:
                    result = dict(grounds.cheer(
                        tenant, member, " ".join(args[1:]),
                        name=display_name, op_id=op, now=now))
                else:
                    result = dict(grounds.cheer(
                        tenant, member, " ".join(args),
                        name=display_name, op_id=op, now=now))
            elif verb == "quest":
                result = dict(grounds.quest(
                    tenant, member, name=display_name,
                    op_id=op, now=now, claim=True))
            elif verb == "board":
                result = dict(grounds.board(
                    tenant, member, now=now))
            elif verb == "advance":
                if sub == "cancel":
                    result = dict(grounds.cancel(
                        tenant, role=role, member=member,
                        op_id=op, now=now))
                elif sub in ("", "force"):
                    result = dict(grounds.advance(
                        tenant, now=now,
                        force=sub == "force", role=role,
                        member=member, op_id=op, cfg=cfg,
                        saga_brief=brief))
                else:
                    result = usage(
                        "Advance runs due slots; force and "
                        "cancel are room owner/admin only.")
            else:  # catalog/handler drift: loud, never silent
                result = usage(
                    f"Unknown carnival verb {verb!r}.")
        except Exception as exc:  # noqa: BLE001 - named reply
            result = {"ok": False, "reason": "carnival_error",
                      "reply": f"⚠️ Carnival error "
                               f"({type(exc).__name__}: {exc}). "
                               "Nothing was silently dropped."}
        fair = result.get("carnival") or {}
        title = (f"🎪 {fair['name']}" if fair.get("name")
                 else "🎪 Carnival")
        return self._department_reply(
            name, tenant, member, now, dept=grounds,
            result=result, before_hooks=before, base_op=op,
            menu_id="carnival_home", title=title,
            handler="carnival_action", action_id=action_id)

    def _guild(self, name, tenant, member, argv, *,
               role, op_id, now, action_id="",
               display_name=""):
        """Route a guild primary (or a dynamic
        ``arena:guild_*`` tap) to the one persisted GuildHall
        with tenant/member/role and the message-id op_id
        (exactly-once at hub AND hall AND canonical ledger).
        Every reply opens the hall's dynamic menu (found,
        join a named guild, contribute, claim a named quest,
        rally — WA buttons/list + TG keyboard + numbered,
        tenant+member-bound hub session), refusals answer in
        words, hooks publish into living news, and legs are
        redacted to roles before they leave the hub.
        Authority is guild law inside the hall (officer
        permissions, no self-promotion, dual approval);
        founding/joining/viewing are public-first."""
        from .tick_hooks import _hook_ids
        hall = self.guilds
        args = [str(a) for a in argv]
        sub = args[0].lower() if args else ""
        op = op_id or f"guild:anon:{secrets.token_hex(12)}"
        cfg = self._tenant_cfg(tenant)
        entry = _BY_NAME[name]
        before = _hook_ids(hall, tenant)
        kw = dict(name=display_name, op_id=op, now=now, cfg=cfg)

        def usage(extra=""):
            body = (f"Usage: /arena {entry['verb']} "
                    f"{entry['args']}".strip()
                    + f"\n{entry['blurb']}")
            if extra:
                body = extra + "\n" + body
            return {"ok": False, "reason": "usage",
                    "reply": body}

        verb = name[len("arena_guild"):]
        verb = verb[1:] if verb.startswith("_") else "home"
        try:
            if action_id in ("guild_treasury_status",
                             "guild_war_status",
                             "guild_diplomacy_status"):
                result = dict(hall.view(
                    tenant, member, name=display_name,
                    now=now, cfg=cfg))
            elif action_id:
                result = dict(hall.dispatch(
                    tenant, member, action_id, {},
                    op_id=op, now=now, name=display_name,
                    role=role, cfg=cfg))
            elif verb == "home":
                if sub == "invite":
                    result = dict(hall.invite(
                        tenant, member, **kw))
                elif sub == "redeem" and len(args) >= 2:
                    result = dict(hall.redeem_invite(
                        tenant, member, args[1], **kw))
                elif sub == "kick" and len(args) >= 2:
                    result = dict(hall.kick(
                        tenant, member, _member(args[1]),
                        **kw))
                elif sub == "role" and len(args) >= 3:
                    result = dict(hall.set_role(
                        tenant, member, _member(args[1]),
                        args[2], **kw))
                elif sub == "transfer" and len(args) >= 2:
                    result = dict(hall.transfer_leadership(
                        tenant, member, _member(args[1]),
                        **kw))
                elif sub == "disband":
                    result = dict(hall.disband(
                        tenant, member, **kw))
                elif sub == "amend":
                    admission = ""
                    dues = None
                    motto_words = []
                    rest = args[1:]
                    i = 0
                    while i < len(rest):
                        token = rest[i].lower()
                        if token in ("open", "application",
                                     "invite"):
                            admission = token
                        elif token == "dues" and \
                                i + 1 < len(rest) and \
                                _amount(rest[i + 1]):
                            dues = _amount(rest[i + 1])
                            i += 1
                        else:
                            motto_words.append(rest[i])
                        i += 1
                    result = dict(hall.amend_charter(
                        tenant, member, admission=admission,
                        dues=dues,
                        motto=" ".join(motto_words), **kw))
                elif sub == "approve" and len(args) >= 2:
                    result = dict(hall.approve_application(
                        tenant, member, args[1], **kw))
                elif sub in ("", "status"):
                    result = dict(hall.view(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
                else:
                    result = usage(
                        "Guild hall: invite · redeem <token> "
                        "· kick <member> · role <member> "
                        "<role> · transfer <member> · amend "
                        "[open|application|invite] [dues N] "
                        "[motto] · disband.")
            elif verb == "found":
                result = dict(hall.found(
                    tenant, member,
                    guild_name=" ".join(args), **kw))
            elif verb == "join":
                if not args:
                    result = usage(
                        "Name the guild to join, or tap one "
                        "below.")
                else:
                    result = dict(hall.join(
                        tenant, member, " ".join(args), **kw))
            elif verb == "leave":
                result = dict(hall.leave(
                    tenant, member, **kw))
            elif verb == "treasury":
                if sub in ("", "status"):
                    result = dict(hall.view(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
                elif sub == "contribute":
                    amount = (_amount(args[1])
                              if len(args) >= 2 else None)
                    if len(args) >= 2 and amount is None:
                        result = usage(
                            "Contribute needs an amount.")
                    else:
                        result = dict(hall.dispatch(
                            tenant, member, "treasury",
                            {"verb": "contribute",
                             **({"amount": amount}
                                if amount else {})},
                            op_id=op, now=now,
                            name=display_name, role=role,
                            cfg=cfg))
                elif sub == "withdraw":
                    amount = (_amount(args[1])
                              if len(args) >= 2 else None)
                    if amount is None:
                        result = usage(
                            "Withdraw needs an amount "
                            "(officers, daily cap, dual "
                            "approval above threshold).")
                    else:
                        result = dict(hall.withdraw(
                            tenant, member, amount, **kw))
                elif sub == "approve" and len(args) >= 2:
                    result = dict(hall.approve_payout(
                        tenant, member, args[1],
                        approve=not (len(args) >= 3 and
                                     args[2].lower()
                                     in ("reject", "no")),
                        **kw))
                elif sub == "dues":
                    result = dict(hall.pay_dues(
                        tenant, member, **kw))
                elif sub == "upgrade":
                    result = dict(hall.upgrade(
                        tenant, member,
                        args[1] if len(args) >= 2 else "hall",
                        **kw))
                elif _amount(sub):
                    result = dict(hall.contribute(
                        tenant, member, _amount(sub), **kw))
                else:
                    result = usage(
                        "Treasury: contribute [amount] · "
                        "withdraw <amount> · approve "
                        "<payout> · dues · upgrade "
                        "[hall|banner|vault].")
            elif verb == "quests":
                if sub == "claim" and len(args) >= 2:
                    result = dict(hall.claim_quest(
                        tenant, member, args[1], **kw))
                elif sub in ("", "board", "status"):
                    result = dict(hall.quest_board(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
                else:
                    # bare quest id claims it
                    result = dict(hall.claim_quest(
                        tenant, member, args[0], **kw))
            elif verb == "war":
                if sub in ("", "status"):
                    result = dict(hall.view(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
                elif sub == "declare" and len(args) >= 3 and \
                        _amount(args[-1]):
                    result = dict(hall.declare_war(
                        tenant, member,
                        " ".join(args[1:-1]),
                        _amount(args[-1]), **kw))
                elif sub == "rally":
                    amount = (_amount(args[1])
                              if len(args) >= 2 else None)
                    if len(args) >= 2 and amount is None:
                        result = usage(
                            "Rally needs an amount.")
                    else:
                        result = dict(hall.dispatch(
                            tenant, member, "war",
                            {"verb": "rally",
                             **({"amount": amount}
                                if amount else {})},
                            op_id=op, now=now,
                            name=display_name, role=role,
                            cfg=cfg))
                elif sub == "surrender":
                    result = dict(hall.surrender(
                        tenant, member, **kw))
                elif sub in ("accept", "decline") and \
                        len(args) >= 2:
                    result = dict(hall.respond_war(
                        tenant, member, args[1],
                        accept=sub == "accept", **kw))
                else:
                    result = usage(
                        "Wars: declare <guild> <stake> · "
                        "rally [amount] · accept/decline "
                        "<war> · surrender.")
            elif verb == "diplomacy":
                if sub in ("", "status", "pacts"):
                    result = dict(hall.view(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
                elif sub == "propose" and len(args) >= 3:
                    result = dict(hall.propose_pact(
                        tenant, member, args[1],
                        " ".join(args[2:]), **kw))
                elif sub in ("accept", "decline") and \
                        len(args) >= 2:
                    result = dict(hall.respond_pact(
                        tenant, member, args[1],
                        accept=sub == "accept", **kw))
                elif sub == "break" and len(args) >= 2:
                    result = dict(hall.break_pact(
                        tenant, member, args[1], **kw))
                elif sub == "gift" and len(args) >= 3 and \
                        _amount(args[-1]):
                    result = dict(hall.gift(
                        tenant, member,
                        " ".join(args[1:-1]),
                        _amount(args[-1]), **kw))
                else:
                    result = usage(
                        "Diplomacy: propose <alliance|trade|"
                        "truce|nonaggression> <guild> · "
                        "accept/decline/break <pact> · gift "
                        "<guild> <amount>.")
            elif verb == "board":
                result = dict(hall.leaderboard(
                    tenant, member, name=display_name,
                    now=now, cfg=cfg))
            else:  # catalog/handler drift: loud, never silent
                result = usage(f"Unknown guild verb {verb!r}.")
        except Exception as exc:  # noqa: BLE001 - named reply
            result = {"ok": False, "reason": "guild_error",
                      "reply": f"⚠️ Guild error "
                               f"({type(exc).__name__}: {exc}). "
                               "Nothing was silently dropped."}
        guild = result.get("guild") or {}
        title = (f"⚜ {guild['name']}" if guild.get("name")
                 else "⚜ Guild hall")
        return self._department_reply(
            name, tenant, member, now, dept=hall,
            result=result, before_hooks=before, base_op=op,
            menu_id="guild_home", title=title,
            handler="guild_action", action_id=action_id)

    # ── Living Seasonal (wave 56) ────────────────────────────
    def _seasonal_actions(self, name, result, cfg, now):
        """Dynamic seasonal buttons for this reply: join the
        observance live in THIS tenant today (named tap),
        equip an owned title from the titles view, plus the
        static doors.  Minted ids resolve only through the
        seasonal handler (dynamic tap gate); a stale/unknown
        id refuses in words with a fresh menu."""
        from datetime import date as _date

        from .clock import local_date
        from .seasonal import observance_on, resolve_seasonal_profile
        deep_kinds = {
            "arena_seasonal_arc", "arena_seasonal_combo",
            "arena_seasonal_personal", "arena_seasonal_economy",
            "arena_seasonal_countdown", "arena_seasonal_chain",
            "arena_seasonal_traditions"}
        if name in deep_kinds or (isinstance(result, dict)
                                  and result.get(
                                      "seasonal_deep_menu")):
            # deep reply: every deep door tappable (9 + arena
            # home = WA list cap), coming-up rides here too
            return [
                {"id": "seasonal_home", "label": "🎉 Today",
                 "command": "arena_seasonal"},
                {"id": "seasonal_arc", "label": "🏮 Festival arc",
                 "command": "arena_seasonal_arc"},
                {"id": "seasonal_combo", "label": "🌈 Combo day",
                 "command": "arena_seasonal_combo"},
                {"id": "seasonal_personal",
                 "label": "🎂 Personal days",
                 "command": "arena_seasonal_personal"},
                {"id": "seasonal_economy",
                 "label": "🪙 Season economy",
                 "command": "arena_seasonal_economy"},
                {"id": "seasonal_countdown",
                 "label": "⏳ Countdown",
                 "command": "arena_seasonal_countdown"},
                {"id": "seasonal_chain", "label": "🔗 Event chain",
                 "command": "arena_seasonal_chain"},
                {"id": "seasonal_traditions",
                 "label": "🕯 Traditions",
                 "command": "arena_seasonal_traditions"},
                {"id": "seasonal_next", "label": "⏭ Coming up",
                 "command": "arena_seasonal_next"},
            ]
        actions = [{"id": "seasonal_home", "label": "🎉 Today",
                    "command": "arena_seasonal"}]
        titles = ((result.get("me") or {}).get("titles")
                  if isinstance(result, dict) else None)
        if name == "arena_seasonal_titles" and titles:
            for title in list(titles)[:4]:
                slug = re.sub(r"[^a-z0-9]+", "_",
                              str(title).lower()).strip("_")
                if slug:
                    actions.append({
                        "id": f"seasonal_equip_{slug}",
                        "label": f"👑 Wear: {title}",
                        "command": "arena_seasonal_titles"})
        else:
            live = []
            try:
                profile = resolve_seasonal_profile(cfg)
                day = _date.fromisoformat(str(local_date(
                    profile["timezone"], now))[:10])
                live = observance_on(day, profile)
            except Exception:  # noqa: BLE001 - static door
                live = []
            if live:
                # nearest peak wins: a spanning observance
                # (Advent) must not shadow today's own feast
                row = sorted(
                    live,
                    key=lambda r: (
                        abs((_date.fromisoformat(r["date"])
                             - day).days), r["name"]))[0]
                actions.append({
                    "id": f"seasonal_join_{row['id']}",
                    "label": f"✨ Join {row['name']}",
                    "command": "arena_seasonal_join"})
            else:
                actions.append({
                    "id": "seasonal_join",
                    "label": "✨ Join event",
                    "command": "arena_seasonal_join"})
            actions.append({
                "id": "seasonal_random",
                "label": "🎲 Random happening",
                "command": "arena_seasonal_random"})
        actions += [
            {"id": "seasonal_calendar", "label": "🗓 Calendar",
             "command": "arena_seasonal_calendar"},
            {"id": "seasonal_deep", "label": "🌌 Deeper year",
             "command": "arena_seasonal"},
            {"id": "seasonal_stage", "label": "🏅 My stage",
             "command": "arena_seasonal_stage"},
            {"id": "seasonal_titles", "label": "👑 My titles",
             "command": "arena_seasonal_titles"},
            {"id": "seasonal_board", "label": "🏆 Board",
             "command": "arena_seasonal_board"},
            {"id": "christmas_eve", "label": "🎄 Christmas Eve",
             "command": "arena_christmas_eve"},
        ]
        seen, out = set(), []
        for action in actions:
            if action["id"] not in seen:
                seen.add(action["id"])
                out.append(action)
        return out

    def _post_seasonal_legs(self, tenant, member, result):
        """Post join/random reward legs through the canonical
        ledger: treasury-funded, exactly once by the leg's
        deterministic op_id, never minted.  A treasury that
        cannot cover a leg leaves it pending + labelled fake
        (points already banked in the grounds); the reply
        says so.  Returns True when every leg is canonical
        (or there are none)."""
        legs = result.get("legs") or []
        if not legs:
            return True
        economy = self.arena.economy
        recipient = canonical_member_key(member)
        pending = []
        for leg in legs:
            posted = False
            if leg.get("src") == "treasury" \
                    and leg.get("dst") == "member" \
                    and int(leg.get("amount") or 0) > 0 \
                    and recipient:
                try:
                    posted = bool(economy.treasury_grant(
                        tenant, recipient,
                        int(leg["amount"]),
                        str(leg.get("reason")
                            or "seasonal reward"),
                        op_id=str(leg.get("op_id") or "")))
                except Exception:  # noqa: BLE001 - pending
                    posted = False
            leg["fake"] = not posted
            if not posted:
                pending.append({
                    "amount": int(leg.get("amount") or 0),
                    "reason": str(leg.get("reason") or ""),
                    "pending": "treasury"})
        if pending:
            result["pending_legs"] = pending
            result["reply"] = (
                str(result.get("reply") or "")
                + "\n🪙 Sparks pending: the group treasury "
                  "cannot cover this reward yet — points "
                  "banked, nothing minted.").strip()
        return not pending

    @staticmethod
    def _seasonal_feed_spec(name, argv, result):
        """(record_action kind, count) a department result
        proves, or None.  Only real behaviour counts: a
        carnival game actually played (approach named), quest
        steps actually claimed (paid rows) — views and
        refusals feed nothing, so hidden honours cannot be
        farmed by refreshing menus."""
        if not isinstance(result, dict) \
                or not result.get("ok") \
                or result.get("duplicate"):
            return None
        args = [str(a).lower() for a in (argv or [])]
        if name == "arena_carnival_games" and len(args) >= 2 \
                and args[-1] in ("bold", "steady", "clever"):
            return ("carnival_plays", 1)
        if name == "arena_quest" and args \
                and args[0] == "claim":
            paid = result.get("paid") or []
            if paid:
                return ("quests_done", len(paid))
        return None

    def feed_seasonal_action(self, tenant, member, kind, *,
                             count=1, op_id="", now=None,
                             display_name=""):
        """Proven behaviour elsewhere (carnival plays, quest
        claims) counts toward hidden seasonal achievements:
        record_action + hook publish + persist, exactly once
        under the caller's dispatch/menu receipt."""
        moment = float(now if now is not None else time.time())
        try:
            from .tick_hooks import _hook_ids, publish_seasonal_hooks
            before = _hook_ids(self.seasonal, tenant)
            out = self.seasonal.record_action(
                tenant, member, kind, count,
                name=display_name, now=moment)
            fresh = [h for h in out.get("hooks") or []
                     if h.get("id") not in before]
            published = {"published": 0, "notify": []}
            if fresh:
                published = publish_seasonal_hooks(
                    self.arena, tenant, fresh, now=moment,
                    base_op=op_id or "seasonal-feed")
            self.persist_seasonal()
            return {"ok": True, "kind": kind, "count": count,
                    "hooks": len(fresh),
                    "news_published": published["published"],
                    "notify": published["notify"]}
        except Exception as exc:  # noqa: BLE001 - named
            return {"ok": False, "kind": kind,
                    "reason": "seasonal_feed_error",
                    "detail": f"{type(exc).__name__}: {exc}"
                              [:200],
                    "notify": []}

    def _seasonal(self, name, tenant, member, argv, *,
                  role, op_id, now, action_id="",
                  display_name=""):
        """Route a seasonal primary (or a dynamic
        ``arena:seasonal_*`` tap) to the one persisted
        SeasonalGrounds with tenant/member/role and the
        message-id op_id (exactly-once at hub AND grounds
        AND canonical ledger).  Every reply opens the
        dynamic seasonal menu (join the named live
        observance, equip an owned title, calendar/next/
        stage/titles/board/Christmas Eve — WA buttons/list
        + TG keyboard + numbered, tenant+member-bound hub
        session), refusals answer in words with buttons,
        hooks publish into living news, and reward legs post
        treasury-funded through the canonical ledger.
        Authority is tenant law: any stranger may view/join/
        claim; only this room's owner/admin may force the
        daily tick or toggle traditions (wave-57 deep verbs
        arc/combo/personal/economy/countdown/chain/
        traditions ride the same grounds, legs, and menu —
        deep doors behind seasonal_deep, WA list cap).  The Christmas Eve Carnival is a preview
        walkthrough on throwaway grounds — its legs stay
        fake, labelled, and move no sparks."""
        from .tick_hooks import _hook_ids
        grounds = self.seasonal
        args = [str(a) for a in argv]
        sub = args[0].lower() if args else ""
        op = op_id or f"seasonal:anon:{secrets.token_hex(12)}"
        cfg = self._tenant_cfg(tenant)
        entry = _BY_NAME[name]
        before = _hook_ids(grounds, tenant)
        bound = True

        def usage(extra=""):
            body = (f"Usage: /arena {entry['verb']} "
                    f"{entry['args']}".strip()
                    + f"\n{entry['blurb']}")
            if extra:
                body = extra + "\n" + body
            return {"ok": False, "reason": "usage",
                    "reply": body}

        if action_id:
            # dynamic tap gate: minted ids only; anything
            # else seasonal-shaped refuses with a fresh menu
            static = {
                "seasonal_home": ("arena_seasonal", []),
                "seasonal_join": ("arena_seasonal_join", []),
                "seasonal_random": ("arena_seasonal_random",
                                    []),
                "seasonal_calendar":
                    ("arena_seasonal_calendar", []),
                "seasonal_next": ("arena_seasonal_next", []),
                "seasonal_stage": ("arena_seasonal_stage",
                                   []),
                "seasonal_titles": ("arena_seasonal_titles",
                                    []),
                "seasonal_board": ("arena_seasonal_board", []),
                "christmas_eve": ("arena_christmas_eve", []),
                "seasonal_deep": ("arena_seasonal", ["deep"]),
                "seasonal_arc": ("arena_seasonal_arc", []),
                "seasonal_combo": ("arena_seasonal_combo", []),
                "seasonal_personal":
                    ("arena_seasonal_personal", []),
                "seasonal_economy":
                    ("arena_seasonal_economy", []),
                "seasonal_countdown":
                    ("arena_seasonal_countdown", []),
                "seasonal_chain": ("arena_seasonal_chain", []),
                "seasonal_traditions":
                    ("arena_seasonal_traditions", []),
            }
            if action_id in static:
                name, args = static[action_id]
            elif action_id.startswith("seasonal_join_"):
                name = "arena_seasonal_join"
                args = [action_id[len("seasonal_join_"):]]
            elif action_id.startswith("seasonal_equip_"):
                slug = action_id[len("seasonal_equip_"):]
                view = grounds.titles_view(
                    tenant, member, name=display_name,
                    now=now)
                owned = (view.get("me") or {}).get(
                    "titles") or []
                match = next(
                    (t for t in owned
                     if re.sub(r"[^a-z0-9]+", "_",
                               str(t).lower()).strip("_")
                     == slug), None)
                name = "arena_seasonal_titles"
                # unearned/unknown slug: equip refuses with
                # the same words as a guessed hidden title
                args = ["equip", match or slug.replace(
                    "_", " ")]
            elif action_id.startswith("seasonal_calendar_"):
                name = "arena_seasonal_calendar"
                args = [action_id[len("seasonal_calendar_"):]]
            else:
                result = {
                    "ok": False, "reason": "unknown_action",
                    "reply": "That seasonal button isn't a "
                             "live action — here's today's "
                             "living year instead."}
                result["actions"] = self._seasonal_actions(
                    name, result, cfg, now)
                return self._department_reply(
                    name, tenant, member, now, dept=grounds,
                    result=result, before_hooks=before,
                    base_op=op, menu_id="seasonal_home",
                    title="🎉 Living Year",
                    handler="seasonal_action",
                    action_id=action_id, cfg=cfg, bound=True)
            entry = _BY_NAME[name]
            sub = args[0].lower() if args else ""

        if name == "arena_seasonal" and sub in (
                "calendar", "next", "join", "random", "stage",
                "titles", "board", "christmas_eve",
                "christmas_eve_carnival", "arc", "combo",
                "personal", "economy", "countdown", "chain",
                "traditions"):
            nested = {
                "christmas_eve": "arena_christmas_eve",
                "christmas_eve_carnival":
                    "arena_christmas_eve",
            }.get(sub, f"arena_seasonal_{sub}")
            return self._seasonal(
                nested, tenant, member, args[1:], role=role,
                op_id=op_id, now=now,
                display_name=display_name)

        verb = name[len("arena_seasonal"):]
        verb = verb[1:] if verb.startswith("_") else "home"
        if name == "arena_christmas_eve":
            verb = "christmas_eve"
        try:
            if verb == "home":
                if sub in ("tick", "force", "force_tick"):
                    if role not in ("group_owner",
                                    "group_admin", "owner",
                                    "admin"):
                        result = {
                            "ok": False,
                            "reason": "admin_only",
                            "reply": "Forcing the seasonal "
                                     "tick is this room's "
                                     "owner/admin only — "
                                     "viewing and joining "
                                     "are open to everyone."}
                    else:
                        result = dict(grounds.tick(
                            tenant, now=now, cfg=cfg))
                elif sub == "deep":
                    result = dict(grounds.dispatch(
                        tenant, member, "deep", {},
                        op_id=op, now=now,
                        name=display_name, role=role, cfg=cfg))
                elif args:
                    result = usage(
                        "Seasonal verbs: calendar · next · "
                        "join · random · stage · titles · "
                        "board · christmas_eve · arc · combo · "
                        "personal · economy · countdown · "
                        "chain · traditions · deep.")
                else:
                    result = dict(grounds.view(
                        tenant, member, now=now, cfg=cfg))
            elif verb == "calendar":
                year = next(
                    (int(a) for a in args if a.isdigit()
                     and len(a) == 4), None)
                result = dict(grounds.calendar_view(
                    tenant, member, year=year, now=now,
                    cfg=cfg,
                    include_all=any(
                        a.lower() in ("all", "world",
                                      "everywhere")
                        for a in args)))
            elif verb == "next":
                result = dict(grounds.next_view(
                    tenant, member, now=now, cfg=cfg))
            elif verb == "join":
                result = dict(grounds.join(
                    tenant, member,
                    observance_id=args[0] if args else "",
                    name=display_name, op_id=op, now=now,
                    cfg=cfg))
                if result.get("ok"):
                    bound = self._post_seasonal_legs(
                        tenant, member, result)
            elif verb == "random":
                result = dict(grounds.claim_random(
                    tenant, member, name=display_name,
                    op_id=op, now=now, cfg=cfg))
                if result.get("ok"):
                    bound = self._post_seasonal_legs(
                        tenant, member, result)
            elif verb == "stage":
                result = dict(grounds.stage_view(
                    tenant, member, name=display_name,
                    now=now))
            elif verb == "titles":
                if sub == "equip" and len(args) >= 2:
                    result = dict(grounds.equip_title(
                        tenant, member, " ".join(args[1:]),
                        name=display_name, now=now))
                elif args and sub != "equip":
                    result = usage(
                        "Equip a title you own: /arena "
                        "seasonal_titles equip <title>. "
                        "Hidden titles stay hidden until "
                        "earned.")
                else:
                    result = dict(grounds.titles_view(
                        tenant, member, name=display_name,
                        now=now))
            elif verb == "board":
                result = dict(grounds.board(
                    tenant, member, now=now))
            elif verb == "arc":
                # [observance] [advance] | advance [observance]
                advance = any(a.lower() == "advance"
                              for a in args)
                obs = next((a for a in args
                            if a.lower() != "advance"), "")
                if advance:
                    result = dict(grounds.advance_arc(
                        tenant, member, observance_id=obs,
                        name=display_name, op_id=op, now=now,
                        cfg=cfg))
                    if result.get("ok"):
                        bound = self._post_seasonal_legs(
                            tenant, member, result)
                else:
                    result = dict(grounds.arc_view(
                        tenant, member, observance_id=obs,
                        now=now, cfg=cfg))
            elif verb == "combo":
                if sub == "join":
                    result = dict(grounds.join_combo(
                        tenant, member, name=display_name,
                        op_id=op, now=now, cfg=cfg))
                    if result.get("ok"):
                        bound = self._post_seasonal_legs(
                            tenant, member, result)
                elif args:
                    result = usage(
                        "Combo: /arena seasonal_combo [join].")
                else:
                    result = dict(grounds.combo_view(
                        tenant, member, now=now, cfg=cfg))
            elif verb == "personal":
                if not args:
                    result = dict(grounds.personal_view(
                        tenant, member, now=now, cfg=cfg))
                elif sub == "celebrate":
                    result = dict(grounds.celebrate_personal(
                        tenant, member,
                        personal_id=args[1] if len(args) > 1
                        else "", name=display_name, op_id=op,
                        now=now, cfg=cfg))
                    if result.get("ok"):
                        bound = self._post_seasonal_legs(
                            tenant, member, result)
                elif sub == "remove" and len(args) >= 2:
                    result = dict(grounds.remove_personal(
                        tenant, member, args[1], role=role,
                        op_id=op, now=now))
                elif sub == "add" and len(args) >= 4:
                    label_args = list(args[3:])
                    visibility = "tenant"
                    show_age = None
                    while label_args and label_args[-1].lower(
                    ) in ("private", "tenant", "show_age",
                          "show-age"):
                        token = label_args.pop().lower()
                        if token in ("private", "tenant"):
                            visibility = token
                        else:
                            show_age = True
                    result = dict(grounds.register_personal(
                        tenant, member,
                        label=" ".join(label_args),
                        kind=args[1].lower(),
                        date_value=args[2],
                        visibility=visibility,
                        show_age=show_age, name=display_name,
                        op_id=op, now=now, cfg=cfg))
                else:
                    result = usage(
                        "Personal days: /arena "
                        "seasonal_personal [add <kind> <MM-DD> "
                        "<label> [private] [show_age] | "
                        "celebrate [id] | remove <id>].")
            elif verb == "economy":
                if args:
                    result = usage(
                        "Season economy: /arena "
                        "seasonal_economy.")
                else:
                    result = dict(grounds.economy_view(
                        tenant, member, now=now, cfg=cfg))
            elif verb == "countdown":
                horizon = next(
                    (int(a) for a in args if a.isdigit()), 45)
                if args and not any(a.isdigit() for a in args):
                    result = usage(
                        "Countdown: /arena "
                        "seasonal_countdown [days].")
                else:
                    result = dict(grounds.countdown_view(
                        tenant, member,
                        horizon_days=max(1, min(horizon, 366)),
                        now=now, cfg=cfg))
            elif verb == "chain":
                if sub == "claim":
                    result = dict(grounds.claim_chain_link(
                        tenant, member, name=display_name,
                        op_id=op, now=now, cfg=cfg))
                    if result.get("ok"):
                        bound = self._post_seasonal_legs(
                            tenant, member, result)
                elif args:
                    result = usage(
                        "Event chain: /arena "
                        "seasonal_chain [claim].")
                else:
                    result = dict(grounds.chain_view(
                        tenant, member, name=display_name,
                        now=now, cfg=cfg))
            elif verb == "traditions":
                toggle = None
                if len(args) >= 2 and sub in ("on", "off"):
                    toggle = (args[1], sub == "on")
                elif len(args) >= 2 and args[1].lower() in (
                        "on", "off"):
                    toggle = (args[0],
                              args[1].lower() == "on")
                if toggle is not None:
                    # room-admin law inside the grounds;
                    # role is this tenant's, never system
                    result = dict(grounds.set_tradition(
                        tenant, member, toggle[0], toggle[1],
                        role=role, name=display_name,
                        op_id=op, now=now, cfg=cfg))
                elif args:
                    result = usage(
                        "Traditions: /arena "
                        "seasonal_traditions [on|off "
                        "<tradition>] (room admins toggle).")
                else:
                    result = dict(grounds.traditions_view(
                        tenant, member, now=now, cfg=cfg))
            elif verb == "christmas_eve":
                year = next(
                    (int(a) for a in args if a.isdigit()
                     and len(a) == 4), None)
                if args and year is None:
                    result = usage(
                        "Christmas Eve Carnival: /arena "
                        "christmas_eve [year].")
                    bound = False
                else:
                    result = dict(grounds.dispatch(
                        tenant, member, "christmas_eve",
                        {"year": year}, now=now,
                        name=display_name, role=role,
                        cfg=cfg))
                    proof = result.pop("proof", None) or {}
                    # preview only: throwaway grounds, fake
                    # legs, no canonical posting, and the
                    # full proof (tenant-shaped) never
                    # leaves the hub
                    result["proof"] = {
                        "ok": bool(proof.get("ok")),
                        "year": proof.get("year"),
                        "opens_local":
                            proof.get("opens_local"),
                        "event_name": (proof.get("event")
                                       or {}).get("name"),
                        "all_legs_fake":
                            proof.get("all_legs_fake"),
                        "conservation_ok": (
                            proof.get("conservation")
                            or {}).get("ok"),
                        "preview": True}
                    result["reply"] = (
                        str(result.get("reply") or "")
                        + "\n🎄 Preview walkthrough — no "
                          "sparks moved. Join the live "
                          "event to earn for real.").strip()
                    bound = False
            else:  # catalog/handler drift: loud, never silent
                result = usage(
                    f"Unknown seasonal verb {verb!r}.")
        except Exception as exc:  # noqa: BLE001 - named reply
            result = {"ok": False, "reason": "seasonal_error",
                      "reply": f"⚠️ Seasonal error "
                               f"({type(exc).__name__}: {exc}). "
                               "Nothing was silently dropped."}
        # grounds surfaces (discord/web/numbered/menu dict)
        # are the department's own parity renders; the hub
        # re-renders WA/TG/numbered from dynamic actions and
        # keeps discord/web for surfaces that carry them
        result.pop("menu", None)
        result.pop("surfaces", None)
        result["actions"] = self._seasonal_actions(
            name, result, cfg, now)
        theme = result.get("theme") or {}
        title = ("🎄 Christmas Eve Carnival"
                 if verb == "christmas_eve"
                 else "🎉 Living Year"
                      + (f" · {theme['display']}"
                         if theme.get("display") else ""))
        return self._department_reply(
            name, tenant, member, now, dept=grounds,
            result=result, before_hooks=before, base_op=op,
            menu_id="seasonal_home", title=title,
            handler="seasonal_action", action_id=action_id,
            cfg=cfg, bound=bound)

    # ── Empire (wave 49) ─────────────────────────────────────
    def _empire(self, name, tenant, member, argv, *, role,
                  op_id, now):
        """Route a Empire primary to the one persisted
        EmpireWorld with tenant/member/role and the
        message-id op_id (exactly-once at hub AND world).
        Every reply opens the empire menu (WA buttons/list +
        TG keyboard + numbered, tenant+member-bound session),
        checkout/pass replies open their dynamic menus, and
        refusals/usage answer in words — never silent.  The
        Paystack leg is fake/sandbox, labelled in every
        checkout/pass payload.  Authority is tenant law:
        council appointment is group owner/admin in-room,
        jail/pardon/decree are council law inside the world,
        a fake checkout confirms only for its own member."""
        from .empire import DECREE_KINDS, PASS_TIERS, VEHICLES, EmpireError, format_big
        world = self.empire
        verb = name[len("arena_empire"):]
        verb = verb[1:] if verb.startswith("_") else "home"
        args = [str(a) for a in argv]
        sub = args[0].lower() if args else ""
        # No message id = each dispatch is a distinct operation
        # under a fresh id (wave-33 life law), never false-deduped.
        op = op_id or f"empire:anon:{secrets.token_hex(12)}"
        actions = None
        title = "🌍 Empire"
        menu_id = "empire_home"

        def usage(extra=""):
            entry = _BY_NAME[name]
            body = (f"Usage: /arena {entry['verb']} "
                    f"{entry['args']}".strip()
                    + f"\n{entry['blurb']}")
            if extra:
                body = extra + "\n" + body
            return {"ok": False, "reason": "usage",
                    "reply": body}

        def checkout_actions(ref):
            return [
                {"id": "empire_pay_fake", "label": "Pay (fake)",
                 "command": "arena_empire_checkout",
                 "args": f"confirm {ref} 1", "handler": "command"},
                {"id": "empire_pay_cancel", "label": "Cancel",
                 "command": "arena_empire_checkout",
                 "args": f"confirm {ref} 2", "handler": "command"},
                {"id": "empire_pass", "label": "Other tiers",
                 "command": "arena_empire_pass", "args": "",
                 "handler": "command"}]

        def pass_actions():
            return [
                {"id": f"empire_checkout_{tier}",
                 "label": f"{spec['label']} (fake)",
                 "command": "arena_empire_checkout",
                 "args": tier, "handler": "command"}
                for tier, spec in PASS_TIERS.items()
                if tier != "free"] + [
                {"id": "empire_home", "label": "🌍 Empire home",
                 "command": "arena_empire", "args": "",
                 "handler": "command"}]

        def do_checkout(tier):
            nonlocal actions, title, menu_id
            result = dict(world.pass_checkout(
                tenant, member, tier, op_id=op, now=now))
            if result.get("ok") and result.get("ref"):
                actions = checkout_actions(result["ref"])
                title = "🎟 Pass checkout (fake Paystack)"
                menu_id = "empire_checkout"
            return result

        try:
            if verb == "home":
                bal = world.balance(tenant, member)
                hidden = world.hidden_status(tenant)
                result = {
                    "ok": True, "balance": bal,
                    "hidden": hidden, "fake_payment": True,
                    "reply": (
                        "🌍 Empire — work, land, council, pass "
                        "(fake Paystack).\n"
                        f"👛 {format_big(bal['wallet'])} sparks · "
                        f"Personal Vault (bank) "
                        f"{format_big(bal['bank'])} · "
                        f"pending {format_big(bal['pending'])} · "
                        f"tax due {format_big(bal['tax_due'])} · "
                        f"pass {bal['pass']} · rank {bal['rank']}"
                        + ("\n🔎 " + hidden["hint"]
                           if not hidden.get("revealed")
                           else "\n🏆 World-first claimed."))}
            elif verb == "work":
                # one tap = every shift left today; a count
                # works up to that many; bare = one shift.
                # Garbage counts refuse by name in the world.
                if args:
                    result = dict(world.work_batch(
                        tenant, member, sub, op_id=op, now=now))
                else:
                    result = dict(world.work(
                        tenant, member, op_id=op, now=now))
            elif verb == "paytax":
                amount = _amount(args[0]) if args else 0
                result = usage("Tax amount must be a number.") \
                    if amount is None else dict(world.paytax(
                        tenant, member, amount, op_id=op,
                        now=now))
            elif verb in ("transport", "garage"):
                # Garage doors: buy <vehicle> | upgrade (fare
                # share up) | renew (licence) | bare = card.
                # Buttons carry the same verbs as args, plain
                # words land here too, op_id exactly-once.
                actions = [
                    {"id": "empire_garage_upgrade",
                     "label": "⬆ Upgrade garage",
                     "command": "arena_empire_garage",
                     "args": "upgrade", "handler": "command"},
                    {"id": "empire_licence_renew",
                     "label": "🪪 Renew licence",
                     "command": "arena_empire_garage",
                     "args": "renew", "handler": "command"},
                    {"id": "empire_transport",
                     "label": "🚌 Ride transport",
                     "command": "arena_empire_transport",
                     "args": "", "handler": "command"},
                    {"id": "empire_collect",
                     "label": "💰 Collect fares",
                     "command": "arena_empire_collect",
                     "args": "", "handler": "command"},
                    {"id": "empire_home",
                     "label": "🌍 Empire home",
                     "command": "arena_empire",
                     "args": "", "handler": "command"}]
                title = "🚌 Transport & Garage"
                if verb == "transport":
                    result = dict(world.transport_ride(
                        tenant, member, op_id=op, now=now))
                elif sub == "upgrade":
                    result = dict(world.garage_upgrade(
                        tenant, member, op_id=op, now=now))
                elif sub in ("renew", "licence", "license"):
                    result = dict(world.licence_renew(
                        tenant, member, op_id=op, now=now))
                elif sub in ("", "status", "show"):
                    result = dict(world.dispatch(
                        tenant, member, "garage",
                        {"args": []}, op_id="", now=now))
                    result["vehicles"] = {
                        k: dict(v) for k, v in VEHICLES.items()}
                elif sub in VEHICLES:
                    result = dict(world.garage_buy(
                        tenant, member, sub, op_id=op, now=now))
                else:
                    result = usage(
                        "Garage: empire_garage "
                        "<okada|keke|bus|truck> buys, "
                        "empire_garage upgrade raises your "
                        "fare share, empire_garage renew "
                        "renews the licence.")
            elif verb == "promotion":
                result = dict(world.promotion(
                    tenant, member,
                    answer=args[0] if args else None,
                    op_id=op, now=now))
            elif verb == "quest":
                if sub == "claim":
                    result = dict(world.quest_claim(
                        tenant, member, op_id=op, now=now))
                elif sub in ("", "status"):
                    result = dict(world.quest(
                        tenant, member, op_id=op, now=now))
                else:
                    result = usage()
            elif verb == "collect":
                result = dict(world.collect(
                    tenant, member, op_id=op, now=now))
            elif verb == "deposit":
                amount = args[0] if args else None
                dest = args[1].lower() if len(args) > 1 \
                    else "bank"
                if amount is None:
                    bal = world.balance(tenant, member)
                    result = usage(
                        f"👛 wallet {format_big(bal['wallet'])}"
                        f" · Personal Vault (bank) "
                        f"{format_big(bal['bank'])}")
                elif dest not in ("bank", "vault", "safe",
                                  "locked", "ipamo"):
                    result = usage(
                        "Deposit to your Personal Vault "
                        "(bank) — bank, vault or safe all "
                        "land there.")
                else:
                    result = dict(world.deposit(
                        tenant, member, amount, to=dest,
                        op_id=op, now=now))
            elif verb == "land":
                if sub == "buy":
                    if len(args) < 2:
                        result = usage(
                            "Name a district: "
                            + ", ".join(world.state[
                                "global_land"]))
                    else:
                        qty = 1
                        bulk = False
                        for extra in args[2:]:
                            if extra.lower() == "bulk":
                                bulk = True
                            elif extra.isdigit():
                                qty = int(extra)
                        result = dict(world.land_buy(
                            tenant, member, args[1].lower(),
                            qty=qty, bulk=bulk, op_id=op,
                            now=now))
                elif sub in ("", "board", "list"):
                    result = dict(world.land_board(
                        tenant, now=now))
                else:
                    result = usage()
            elif verb == "auction":
                if sub == "open" and len(args) > 1:
                    result = dict(world.auction_open(
                        tenant, member, args[1].lower(),
                        op_id=op, now=now))
                elif sub == "bid" and len(args) > 2:
                    amount = _amount(args[2])
                    result = usage("Bid must be a number.") \
                        if amount is None else dict(
                            world.auction_bid(
                                tenant, member, args[1],
                                amount, op_id=op, now=now))
                elif sub == "settle" and len(args) > 1:
                    result = dict(world.auction_settle(
                        tenant, args[1], op_id=op, now=now))
                elif sub in ("", "list"):
                    rows = []
                    for pool in world.state[
                            "global_land"].values():
                        for auc in pool["auctions"].values():
                            if not auc.get("settled"):
                                rows.append(auc)
                    lines = ["🔨 Open auctions (escrow):"]
                    lines += [
                        f"• {a['id']} {a['district']} high "
                        f"{format_big(a['high_bid'])} reserve "
                        f"{format_big(a['reserve'])}"
                        for a in rows] or [
                        "none — open one: /arena "
                        "empire_auction open <district>"]
                    result = {"ok": True,
                              "auctions": [dict(a)
                                           for a in rows],
                              "reply": "\n".join(lines)}
                else:
                    result = usage()
            elif verb == "hub":
                # Arms verbs ride the hub primary: one
                # gun/ammo/defence law for rob + shoot.
                if sub == "gun" and len(args) > 1:
                    result = dict(world.buy_gun(
                        tenant, member, args[1].lower(),
                        op_id=op))
                elif sub == "ammo":
                    result = dict(world.buy_ammo(
                        tenant, member,
                        args[1] if len(args) > 1 else 1,
                        args[2] if len(args) > 2 else 1,
                        op_id=op, now=now))
                elif sub in ("rob", "shoot") and len(args) > 1:
                    fn = world.rob if sub == "rob" \
                        else world.shoot
                    result = dict(fn(
                        tenant, member,
                        _member(args[1]), op_id=op, now=now))
                elif sub in ("defence", "defense", "stance"):
                    result = dict(world.set_defence(
                        tenant, member,
                        args[1] if len(args) > 1 else "",
                        op_id=op, now=now))
                elif sub in ("", "board", "status"):
                    result = dict(world.hub_board(
                        tenant, member, now=now))
                else:
                    result = usage()
            elif verb == "mercenary":
                result = dict(world.hire_mercenary(
                    tenant, member, args[0] if args else 1,
                    args[1] if len(args) > 1 else 1,
                    op_id=op, now=now))
            elif verb == "vest":
                result = dict(world.buy_vest(
                    tenant, member, args[0] if args else 1,
                    op_id=op, now=now))
            elif verb == "mine":
                if sub == "sell":
                    result = dict(world.sell_ore(
                        tenant, member,
                        args[1] if len(args) > 1 else "all",
                        args[2] if len(args) > 2 else "all",
                        op_id=op, now=now))
                elif sub in ("board", "prices", "ore"):
                    result = dict(world.ore_board(
                        tenant, member, now=now))
                elif sub in ("", "dig"):
                    result = dict(world.mine(
                        tenant, member, op_id=op, now=now))
                else:
                    result = usage()
            elif verb == "index":
                if sub in ("long", "short") and len(args) >= 3:
                    result = dict(world.index_open(
                        tenant, member, sub, args[1], args[2],
                        op_id=op, now=now))
                elif sub == "close":
                    result = dict(world.index_close(
                        tenant, member,
                        args[1] if len(args) > 1 else None,
                        op_id=op, now=now))
                elif sub == "check":
                    result = dict(world.index_check(
                        tenant, member, op_id=op, now=now))
                elif sub in ("", "board", "status"):
                    result = dict(world.index_board(
                        tenant, member, now=now))
                else:
                    result = usage()
            elif verb == "rentinfo":
                result = dict(world.rentinfo(
                    tenant, member, now=now))
            elif verb == "pass":
                if sub in PASS_TIERS and sub != "free":
                    result = do_checkout(sub)
                elif sub in ("", "tiers", "list"):
                    actions = pass_actions()
                    title = "🎟 Pass tiers (fake Paystack)"
                    menu_id = "empire_pass"
                    result = {
                        "ok": True, "fake_payment": True,
                        "reply": "🎟 Pass tiers (fake Paystack "
                                 "— no real payment): "
                                 + ", ".join(
                                     f"{k} ₦{v['price_kobo'] / 100:,.0f}"
                                     for k, v in
                                     PASS_TIERS.items()
                                     if k != "free")
                                 + ". Tap a tier or /arena "
                                   "empire_checkout <tier>."}
                else:
                    result = usage()
            elif verb == "checkout":
                if sub == "confirm":
                    if len(args) < 2:
                        result = usage(
                            "Confirm needs your checkout ref.")
                    else:
                        ref = args[1]
                        reply = args[2] if len(args) > 2 \
                            else "1"
                        tenant_state = world.state[
                            "tenants"].get(str(tenant)) or {}
                        checkout = (tenant_state.get(
                            "checkouts") or {}).get(ref)
                        if checkout is None:
                            result = {
                                "ok": False,
                                "reason": "unknown_checkout",
                                "fake_payment": True,
                                "reply": "That checkout ref "
                                         "isn't live in this "
                                         "room (fake Paystack). "
                                         "Open /arena "
                                         "empire_pass for a "
                                         "fresh tier."}
                        elif checkout.get("member") != \
                                canonical_member_key(member):
                            result = {
                                "ok": False,
                                "reason": "not_your_checkout",
                                "fake_payment": True,
                                "reply": "That fake checkout "
                                         "belongs to another "
                                         "member — only they "
                                         "can confirm it."}
                        else:
                            result = dict(world.pass_confirm(
                                tenant, ref, member=member,
                                reply=reply, op_id=op, now=now))
                elif sub in PASS_TIERS and sub != "free":
                    result = do_checkout(sub)
                elif sub in ("", "tiers"):
                    actions = pass_actions()
                    title = "🎟 Pass checkout (fake Paystack)"
                    menu_id = "empire_pass"
                    result = {
                        "ok": True, "fake_payment": True,
                        "reply": "🎟 Choose a pass tier — "
                                 "checkout is fake/sandbox "
                                 "Paystack, no real payment."}
                else:
                    result = usage(
                        "Tier is silver, gold or diamond "
                        "(fake Paystack).")
            elif verb == "bunker":
                if sub in ("stash", "retrieve") \
                        and len(args) > 1:
                    amount = _amount(args[1])
                    if amount is None or amount <= 0:
                        result = usage(
                            "Diamonds must be a positive "
                            "number.")
                    else:
                        result = dict(world.bunker_stash(
                            tenant, member,
                            amount if sub == "stash"
                            else -amount, op_id=op))
                elif sub in ("", "status"):
                    result = dict(world.bunker_stash(
                        tenant, member, 0, op_id=""))
                else:
                    result = usage()
            elif verb == "safe":
                # Personal Vault (bank) doors; the safe word
                # is a plain alias, upgrade retired uncharged.
                if sub == "upgrade":
                    result = dict(world.vault_upgrade(
                        tenant, member, op_id=op))
                elif sub == "deposit" and len(args) > 1:
                    result = dict(world.deposit(
                        tenant, member, " ".join(args[1:]),
                        to="vault", op_id=op, now=now))
                elif sub == "withdraw" and len(args) > 1:
                    result = dict(world.vault_withdraw(
                        tenant, member, " ".join(args[1:]),
                        op_id=op, now=now))
                elif sub in ("", "status", "statement"):
                    result = dict(world.vault_statement(
                        tenant, member))
                else:
                    result = usage(
                        "vault deposit|withdraw "
                        "<amount|all|half|percent> · "
                        "vault statement "
                        "(safe is a plain alias)")
            elif verb == "council":
                tenant_state = world._tenant(tenant)  # noqa: SLF001
                if sub == "appoint":
                    if role not in ("group_owner",
                                    "group_admin"):
                        result = {
                            "ok": False,
                            "reason": "admin_only",
                            "reply": "Council seats are "
                                     "appointed by this "
                                     "room's owner/admins — "
                                     "ask an admin, or run "
                                     "it in your own DM "
                                     "world."}
                    else:
                        target = args[1] if len(args) > 1 \
                            else member
                        result = dict(world.council_appoint(
                            tenant, target, op_id=op))
                elif sub in ("", "roster", "list"):
                    names = [
                        world._member(tenant_state, key)["name"]  # noqa: SLF001
                        for key in tenant_state["council"]]
                    result = {
                        "ok": True, "council": names,
                        "reply": "🏛 Council of Six: "
                                 + (", ".join(names)
                                    if names else
                                    "no seats yet — a room "
                                    "admin appoints with "
                                    "/arena empire_council "
                                    "appoint")}
                else:
                    result = usage()
            elif verb == "decree":
                tenant_state = world._tenant(tenant)  # noqa: SLF001
                if sub == "propose" and len(args) > 1:
                    value = _amount(args[2]) \
                        if len(args) > 2 else 0
                    if args[1].lower() not in DECREE_KINDS:
                        result = usage(
                            "Decree kind: "
                            + ", ".join(DECREE_KINDS))
                    elif value is None:
                        result = usage(
                            "Decree value must be a number.")
                    else:
                        result = dict(world.decree_propose(
                            tenant, member, args[1].lower(),
                            value, op_id=op))
                elif sub == "vote" and len(args) > 1:
                    result = dict(world.decree_vote(
                        tenant, member, args[1], op_id=op,
                        now=now))
                elif sub in ("", "list"):
                    decrees = list(
                        tenant_state["decrees"].values())
                    lines = ["📣 Decrees:"]
                    lines += [
                        f"• {d['id']} {d['kind']}={d['value']} "
                        f"votes {len(d['votes'])}"
                        + (" ENACTED" if d["enacted"] else "")
                        for d in decrees] or [
                        "none — council proposes: /arena "
                        "empire_decree propose tax_rate 500"]
                    result = {"ok": True,
                              "decrees": decrees,
                              "reply": "\n".join(lines)}
                else:
                    result = usage()
            elif verb == "bail":
                if sub == "pardon" and len(args) > 1:
                    result = dict(world.pardon(
                        tenant, member, args[1], op_id=op,
                        now=now))
                elif sub == "jail" and len(args) > 1:
                    hours = 12.0
                    if len(args) > 2:
                        try:
                            hours = float(args[2])
                        except ValueError:
                            hours = -1.0
                    result = usage(
                        "Jail hours must be a number.") \
                        if hours <= 0 else dict(world.jail(
                            tenant, member, args[1],
                            hours=hours, op_id=op, now=now))
                elif args:
                    result = dict(world.bail(
                        tenant, member, args[0], op_id=op,
                        now=now))
                else:
                    tenant_state = world._tenant(tenant)  # noqa: SLF001
                    rec = tenant_state["jail"].get(
                        canonical_member_key(member))
                    jailed = bool(rec
                                  and not rec.get("released")
                                  and rec.get("until", 0) > now)
                    result = {
                        "ok": True, "jailed": jailed,
                        "reply": (
                            f"⛓ You are jailed; bail "
                            f"{format_big(rec['bail'])} — an "
                            "ally pays /arena empire_bail "
                            "<you>." if jailed else
                            "🕊 You are not jailed. Bail an "
                            "ally: /arena empire_bail "
                            "<member> · council pardon: "
                            "/arena empire_bail pardon "
                            "<member>")}
            else:  # catalog/handler drift: loud, never silent
                result = usage(f"Unknown Empire verb {verb!r}.")
        except EmpireError as exc:
            result = usage(f"⚠️ {exc}")
        body = str(result.pop("reply", "") or "").strip()
        for key in ("whatsapp", "telegram", "numbered",
                    "actions"):
            result.pop(key, None)
        if verb in ("pass", "checkout"):
            result["fake_payment"] = True
            result.setdefault("provider", "paystack")
            result.setdefault("mode", "fake")
        if not body:
            body = _humanize(f"🌍 {_BY_NAME[name]['blurb']}",
                             result)
        opened = self._open_menu(
            tenant, member, menu_id, "", now,
            actions=actions, title=title)
        result.update(opened)
        return {"ok": bool(result.get("ok", True)),
                "result": result,
                "reply": (body + "\n\n"
                          + opened["numbered"]).strip(),
                "notify": []}

    # ── land / combat (native dispatch) ────────────────────────
    def _land(self, name, tenant, member, argv, *, role,
              op_id, now):
        out = dispatch_land(self.land, tenant, member, name,
                            argv, role=role, op_id=op_id,
                            now=now)
        result = dict(out.get("result") or {})
        menu = out.get("menu")
        reply = str(out.get("reply") or "")
        if isinstance(menu, dict) and menu.get("actions"):
            actions = [{"id": a["id"], "label": a["label"],
                        "command": a.get("command") or name,
                        "args": "", "handler": "land_action"}
                       for a in menu["actions"]]
            # wave 55: land menu had no way back home
            if not any(a["id"] == "dept_home"
                       for a in actions):
                actions.append({
                    "id": "dept_home",
                    "label": "⬅ Arena home",
                    "command": "arena_home", "args": "",
                    "handler": "command"})
            title = str(menu.get("title") or "🏗️ Land")
            opened = self._open_menu(
                tenant, member,
                str(menu.get("menu_id") or "land_home"),
                _land_menu_body(reply, title), now,
                actions=actions, title=title)
            result.update(opened)
            reply = opened["numbered"]
        effects = out.get("effects")
        if effects:
            result["effects"] = effects
            self._apply_effects(tenant, member, effects, op_id)
        return {"ok": bool(out.get("ok")), "result": result,
                "reply": reply,
                "notify": list(out.get("notify") or [])}

    def _apply_effects(self, tenant, member, effects, op_id):
        """Land dirty/heat effects into arena state via the
        engine's own record (clamped, same op_id)."""
        try:
            dirty = int((effects or {}).get("dirty") or 0)
            heat = float((effects or {}).get("heat") or 0)
            if not dirty and not heat:
                return
            arena = self.arena
            state = arena._load(tenant)  # noqa: SLF001
            record = arena._member(state, member)  # noqa: SLF001
            if dirty:
                record["dirty"] = max(
                    0, int(record.get("dirty") or 0) + dirty)
            if heat:
                record["heat"] = max(
                    0.0, min(100.0,
                             float(record.get("heat") or 0)
                             + heat))
            arena._save(tenant, state)  # noqa: SLF001
        except Exception:  # noqa: BLE001 - effects stay named
            pass

    def _combat(self, name, tenant, member, argv, *, op_id, now):
        verb = name[len("arena_"):]
        action = {
            "combat": "combat_home", "boss": "combat_boss_spawn",
            "boss_join": "combat_boss_join",
            "boss_strike": "combat_boss_strike",
            "contracts": None, "armoury": "arena_armoury",
            "hire": "arena_hire", "troops": None,
            "clash": "combat_clash", "ring": "combat_ring_spawn",
            "ring_join": "combat_ring_join",
            "ring_bust": "combat_ring_bust",
            "defense": None,
        }[verb]
        if verb == "contracts" and not argv:
            action = "combat_contracts_menu"
        elif verb == "contracts":
            kind = argv[0].lower()
            action = f"combat_hire_{kind}" if kind in (
                "bodyguard", "mercenary", "pmc",
                "safecracker") else f"combat_buy_{kind}"
            argv = argv[1:]
        elif verb == "troops":
            if len(argv) < 2 or argv[0].lower() not in (
                    "atk", "def", "attack", "defence",
                    "defense"):
                return self._usage(name)
            side = "atk" if argv[0].lower() in ("atk", "attack") \
                else "def"
            action = f"combat_recruit_{side}"
            argv = argv[1:]
        elif verb == "defense":
            sub = (argv[0].lower() if argv else "")
            if not sub:
                action = "combat_defense_menu"
            elif sub == "resolve":
                action = "combat_resolve_defense"
                argv = argv[1:]
            else:
                action = f"combat_arm_{sub}"
                argv = argv[1:]
        result = dispatch_combat(self.combat, tenant, member,
                                 action, argv, now=now,
                                 op_id=op_id)
        result = dict(result)
        menu = result.pop("menu", None)
        reply = _humanize(f"⚔️ {_BY_NAME[name]['blurb']}",
                          {k: v for k, v in result.items()
                           if k not in ("whatsapp", "telegram",
                                        "text", "menu_id")})
        if isinstance(menu, dict) and menu.get("menu_id"):
            from .combat import build_combat_menu
            spec = build_combat_menu(str(menu["menu_id"]))
            actions = [{"id": a.id, "label": a.label,
                        "command": a.command,
                        "args": " ".join(a.args),
                        "handler": "combat_action"}
                       for a in spec.actions]
            opened = self._open_menu(
                tenant, member, spec.id, reply, now,
                actions=actions, title=spec.title)
            result.update(opened)
            reply = opened["numbered"] \
                if name in DEPARTMENT_MENU_KINDS else \
                reply + "\n\n" + opened["numbered"]
        elif result.get("menu_id"):
            from .combat import build_combat_menu
            spec = build_combat_menu(str(result["menu_id"]))
            actions = [{"id": a.id, "label": a.label,
                        "command": a.command,
                        "args": " ".join(a.args),
                        "handler": "combat_action"}
                       for a in spec.actions]
            opened = self._open_menu(
                tenant, member, spec.id,
                str(result.get("text") or reply), now,
                actions=actions, title=spec.title)
            result.update(opened)
            reply = opened["numbered"]
        notify = result.pop("notify", []) or []
        ok = bool(result.get("ok", True)) and not result.get(
            "reason")
        return {"ok": ok, "result": result, "reply": reply,
                "notify": list(notify)}

    # ── quests / careers ───────────────────────────────────────
    def _cmd_quest(self, tenant, member, argv, *, role, op_id,
                   now):
        sub = argv[0].lower() if argv else ""
        cfg = self._tenant_cfg(tenant)
        kw = {"now": now, "op_id": op_id, "cfg": cfg}
        if sub in ("", "status"):
            result = self.quests.status(tenant, member, now=now)
            if not (result.get("quest") or result.get("starter")):
                result = self.quests.start_starter(
                    tenant, member, **kw)
            # opening the quest surface starts today's daily too,
            # so core verbs feed it from here on (wave 31)
            daily = self.quests.start_daily(
                tenant, member, cfg=cfg, now=now,
                op_id=f"{op_id}:quest-daily:{member}"
                if op_id else "")
            result = {**result, "daily_quest": daily.get("quest")}
        elif sub == "claim":
            result = self._claim_quests(
                tenant, member, argv[1:], cfg=cfg, op_id=op_id,
                now=now)
        elif sub == "bonus":
            result = self.quests.claim_bonus(tenant, member, **kw)
        elif sub == "daily":
            result = self.quests.start_daily(tenant, member, **kw)
        elif sub == "reset":
            result = self.quests.reset_starter(
                tenant, member, **kw)
        elif sub == "reroll":
            result = self.quests.reroll_starter(
                tenant, member, **kw)
        else:
            return self._usage("arena_quest")
        return self._wrap("🎯 Quests", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _claim_quests(self, tenant, member, argv, *, cfg,
                      op_id, now):
        """Claim sweep (wave 31): bare ``claim`` pays every
        claimable starter + today's-daily step and any bonus
        riding them; ``claim daily|starter|<quest-id>`` narrows
        to one quest.  Each quest claims under a derived op_id
        and claimed steps are structurally once-ever, so a
        redelivered claim tap pays nothing twice.  Claiming
        nothing is a named refusal, never a silent zero."""
        day = local_date((cfg or {}).get("timezone") or "UTC",
                         now)
        target = argv[0].lower() if argv else ""
        if target == "daily":
            quest_ids = [f"daily:{day}"]
        elif target in ("", "all"):
            quest_ids = ["starter", f"daily:{day}"]
        elif target == "starter" or target.startswith("daily:"):
            quest_ids = [target]
        else:
            return {"ok": False, "reason": "usage",
                    "usage": "/arena quest claim [daily|starter]"}
        paid, total, bonus_paid, refusals = [], 0, 0, []
        for quest_id in quest_ids:
            out = self.quests.claim_step(
                tenant, member, quest_id=quest_id, cfg=cfg,
                now=now,
                op_id=f"{op_id}:claim:{quest_id}" if op_id else "")
            if out.get("ok"):
                for row in out.get("paid") or []:
                    paid.append({"quest": quest_id, **row})
                total += int(out.get("total") or 0)
                bonus_paid += int(out.get("bonus_paid") or 0)
            else:
                refusals.append({"quest": quest_id,
                                 "reason": out.get("reason")})
        if not paid and not bonus_paid:
            reason = (refusals[0]["reason"] if refusals
                      else "nothing_to_claim")
            if reason == "no_quest" and len(quest_ids) > 1:
                reason = "nothing_to_claim"
            return {"ok": False, "reason": reason,
                    "refusals": refusals}
        out = {"ok": True, "paid": paid, "total": total,
               "bonus_paid": bonus_paid}
        if refusals:
            out["refusals"] = refusals
        return out

    def _cmd_quickstart(self, tenant, member, argv, *, role,
                        op_id, now):
        result = self.careers.quickstart(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id, quest_book=self.quests,
            cfg=self._tenant_cfg(tenant))
        return self._wrap("🚀 Quickstart", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_register(self, tenant, member, argv, *, role,
                      op_id, now):
        result = self.careers.register(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id, cfg=self._tenant_cfg(tenant))
        return self._wrap("🪪 Register", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_paycheck(self, tenant, member, argv, *, role,
                      op_id, now):
        sub = argv[0].lower() if argv else ""
        if sub == "work":
            # plain/button door: paycheck work [all|<n>] [role]
            count = argv[1].lower() if len(argv) > 1 else "all"
            shift_role = argv[2].lower() if len(argv) > 2 \
                else "solo"
            if count != "all" and not count.isdigit():
                return self._usage("arena_paycheck")
            cfg = self._tenant_cfg(tenant)
            found, limit = self._pass_shift_limit(
                tenant, member, now, cfg)
            kw = {"shift_limit": limit} if found else {}
            result = self.careers.work_batch(
                tenant, member, count, shift_role, now=now,
                op_id=op_id, cfg=cfg, **kw)
        elif sub == "claim":
            result = self.careers.claim_paycheck(
                tenant, member, now=now, op_id=op_id,
                cfg=self._tenant_cfg(tenant))
        elif sub in ("", "status"):
            result = self.careers.status(
                tenant, member, cfg=self._tenant_cfg(tenant))
        else:
            return self._usage("arena_paycheck")
        return self._wrap("💵 Paycheck", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_promotion(self, tenant, member, argv, *, role,
                       op_id, now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "status"):
            result = self.careers.promotion_status(
                tenant, member, cfg=self._tenant_cfg(tenant))
        elif sub == "exam":
            if len(argv) > 1:
                result = self.careers.submit_exam(
                    tenant, member, argv[1:], now=now,
                    op_id=op_id, cfg=self._tenant_cfg(tenant))
            else:
                result = self.careers.start_exam(
                    tenant, member, now=now, op_id=op_id,
                    cfg=self._tenant_cfg(tenant))
        elif sub in ("pass", "use_pass", "usepass"):
            result = self.careers.use_cap_pass(
                tenant, member, now=now, op_id=op_id,
                cfg=self._tenant_cfg(tenant))
        else:
            return self._usage("arena_promotion")
        return self._wrap("📈 Promotion", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_depart(self, tenant, member, argv, *, role, op_id,
                    now):
        target = _member(argv[0]) if argv else member
        result = self.careers.depart(
            tenant, target, now=now, op_id=op_id,
            actor=member, role=role,
            cfg=self._tenant_cfg(tenant))
        return self._wrap("👋 Depart", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_return(self, tenant, member, argv, *, role, op_id,
                    now):
        result = self.careers.return_member(
            tenant, member, now=now, op_id=op_id,
            cfg=self._tenant_cfg(tenant))
        return self._wrap("↩️ Return", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    # ── justice / vaults ───────────────────────────────────────
    def _cmd_jail(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "status"):
            target = _member(argv[1]) if len(argv) > 1 else member
            result = self.justice.jail_status(
                tenant, target, now=now)
        elif sub == "sentence":
            if len(argv) < 3:
                return self._usage("arena_jail")
            try:
                minutes = float(argv[2])
            except ValueError:
                return self._usage("arena_jail")
            fine = _amount(argv[3]) or 0 if len(argv) > 3 else 0
            result = self.justice.sentence(
                tenant, member, role, _member(argv[1]), minutes,
                fine=fine, now=now, op_id=op_id)
        elif sub == "charge":
            if len(argv) < 3:
                return self._usage("arena_jail")
            result = self.justice.file_charge(
                tenant, member, role, _member(argv[1]),
                " ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "fine":
            if len(argv) < 2:
                return self._usage("arena_jail")
            result = self.justice.pay_fine(
                tenant, member, role, argv[1],
                _amount(argv[2]) if len(argv) > 2 else None,
                now=now, op_id=op_id)
        elif sub == "ledger":
            result = self.justice.ledger(
                tenant, member, role, now=now)
        else:
            return self._usage("arena_jail")
        return self._wrap("🔒 Justice", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_bail(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub == "flames":
            target = _member(argv[1]) if len(argv) > 1 else ""
            result = self.world.bail(
                tenant, member, target, currency="flames",
                now=now, op_id=op_id)
        elif sub == "quote":
            if len(argv) < 2:
                return self._usage("arena_bail")
            result = self.justice.quote_bail(
                tenant, argv[1], now=now)
        elif sub == "surrender":
            if len(argv) < 2:
                return self._usage("arena_bail")
            result = self.justice.surrender(
                tenant, member, role, argv[1], now=now,
                op_id=op_id)
        elif sub in ("", "status"):
            status = self.justice.jail_status(
                tenant, member, now=now)
            result = status
            sentence_id = str(
                (status.get("sentence") or {}).get("id")
                or status.get("sentence_id") or "")
            if sentence_id:
                result = {**status, "bail_quote":
                          self.justice.quote_bail(
                              tenant, sentence_id, now=now)}
        else:  # pay <sentence> | <sentence>
            sentence_id = argv[1] if sub == "pay" \
                and len(argv) > 1 else argv[0]
            result = self.justice.post_bail(
                tenant, member, role, sentence_id, now=now,
                op_id=op_id)
        return self._wrap("💸 Bail", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_appeal(self, tenant, member, argv, *, role, op_id,
                    now):
        if argv and argv[0].lower() == "decide":
            if len(argv) < 3:
                return self._usage("arena_appeal")
            result = self.justice.decide_appeal(
                tenant, member, role, argv[1], argv[2].lower(),
                new_minutes=(float(argv[3])
                             if len(argv) > 3 else None),
                now=now, op_id=op_id)
        elif len(argv) >= 2:
            result = self.justice.appeal(
                tenant, member, role, argv[0],
                " ".join(argv[1:]), now=now, op_id=op_id)
        elif not argv:
            result = self.justice.jail_status(
                tenant, member, now=now)
        else:
            return self._usage("arena_appeal")
        return self._wrap("📜 Appeal", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_pardon(self, tenant, member, argv, *, role, op_id,
                    now):
        sub = argv[0].lower() if argv else ""
        if sub == "request" and len(argv) > 1:
            result = self.justice.request_pardon(
                tenant, member, role, argv[1],
                " ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "grant" and len(argv) > 1:
            result = self.justice.pardon(
                tenant, member, role, argv[1], now=now,
                op_id=op_id)
        elif sub == "deny" and len(argv) > 1:
            result = self.justice.deny_pardon(
                tenant, member, role, argv[1],
                reason=" ".join(argv[2:]), now=now, op_id=op_id)
        elif not argv:
            result = self.justice.jail_status(
                tenant, member, now=now)
        else:
            return self._usage("arena_pardon")
        return self._wrap("🕊 Pardon", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _council_members(self, tenant, now):
        """Live justice council seats (member keys) — the
        governance standing the careers spend seam checks
        beside the room role.  A roster read failure answers
        no seats, never invented authority."""
        try:
            roster = self.justice.council_roster(
                tenant, now=now)
        except Exception:  # noqa: BLE001 - no seats, named by refusal
            return ()
        return tuple(
            str(seat.get("member") or "")
            for seat in roster.get("council") or []
            if isinstance(seat, dict) and seat.get("member"))

    def _council_wrap(self, tenant, member, result, *, now):
        """Council reply with spend buttons parity: pool door
        plus approve/reject taps for every open proposal, one
        action model rendered WA list / TG keyboard / numbered
        by _open_menu (pagination past the WA cap).  Dynamic
        taps ride the hub menu session, so their args (the
        proposal id) dispatch the same leaf as typed words."""
        result = dict(result) if isinstance(result, dict) \
            else {"ok": True, "value": result}
        # receipt member key never rides the council surface
        result.pop("member", None)
        pool = self.careers.council_pool(tenant)
        for key in ("council_pool",
                    "council_pool_ledger_entries",
                    "council_pool_source",
                    "council_pool_spend_entries",
                    "council_pool_spent_total",
                    "council_pool_open_proposals"):
            result.setdefault(key, pool.get(key))
        if "council_pool" in pool:
            result["council_pool"] = pool["council_pool"]
            result["council_pool_open_proposals"] = \
                pool["council_pool_open_proposals"]
        actions = [
            {"id": "council_pool", "label": "🏛 Council pool",
             "command": "arena_council", "args": "pool",
             "handler": "command"},
            {"id": "council", "label": "🏛 Council",
             "command": "arena_council", "args": "",
             "handler": "command"},
        ]
        for prop in pool["council_pool_open_proposals"]:
            pid = str(prop.get("id") or "")
            if not pid:
                continue
            actions.append({
                "id": f"council_spend_approve_{pid.lower()}",
                "label": f"✅ Approve {pid} "
                         f"({int(prop.get('amount') or 0):,})",
                "command": "arena_council",
                "args": f"spend approve {pid}",
                "handler": "command"})
            actions.append({
                "id": f"council_spend_reject_{pid.lower()}",
                "label": f"🚫 Reject {pid}",
                "command": "arena_council",
                "args": f"spend reject {pid}",
                "handler": "command"})
        result["council_spend_actions"] = [
            dict(a) for a in actions[2:]]
        actions.append(
            {"id": "dept_home", "label": "⬅ Arena home",
             "command": "arena_home", "args": "",
             "handler": "command"})
        notify = result.pop("notify", []) or []
        body = _humanize("🏛 Council", result)
        menu = self._open_menu(
            tenant, member, "justice_home", body, now,
            actions=actions, title="🏛 Council")
        result.update(menu)
        return {"ok": bool(result.get("ok", True)),
                "result": result,
                "reply": menu["numbered"],
                "notify": list(notify)}

    def _cmd_council(self, tenant, member, argv, *, role, op_id,
                     now):
        sub = argv[0].lower() if argv else ""
        if sub == "appoint" and len(argv) > 1:
            result = self.justice.appoint_council(
                tenant, member, role, _member(argv[1]),
                now=now, op_id=op_id)
        elif sub == "remove" and len(argv) > 1:
            result = self.justice.remove_council(
                tenant, member, role, _member(argv[1]),
                now=now, op_id=op_id)
        elif sub == "decrees":
            result = self.justice.decrees(tenant, now=now)
        elif sub == "spend":
            # Governed spend of the paycheck-tax pool
            # (careers seam): propose / approve / reject,
            # two-person consent, exactly-once receipts.
            verb = argv[1].lower() if len(argv) > 1 else ""
            if verb == "propose" and len(argv) > 3:
                rest = list(argv[3:])
                recipient = ""
                if len(rest) > 2 and rest[0].lower() == "to":
                    recipient = _member(rest[1])
                    rest = rest[2:]
                try:
                    amount = int(str(argv[2]).replace(",", ""))
                except ValueError:
                    return self._usage("arena_council")
                result = self.careers.propose_council_spend(
                    tenant, member, amount, " ".join(rest),
                    recipient=recipient, now=now, op_id=op_id)
            elif verb == "approve" and len(argv) > 2:
                result = self.careers.approve_council_spend(
                    tenant, member, argv[2], role=role,
                    council_members=self._council_members(
                        tenant, now),
                    now=now, op_id=op_id)
            elif verb == "reject" and len(argv) > 2:
                result = self.careers.reject_council_spend(
                    tenant, member, argv[2], role=role,
                    council_members=self._council_members(
                        tenant, now),
                    now=now, op_id=op_id)
            elif verb in ("", "ledger", "pool", "proposals"):
                result = {"ok": True,
                          **self.careers.council_pool(tenant)}
            else:
                return self._usage("arena_council")
            return self._council_wrap(
                tenant, member, result, now=now)
        elif sub in ("", "ledger", "seats", "roster", "pool"):
            # The real council surface carries the careers
            # council pool (paycheck tax pooled at accrual)
            # beside the seats — one council, its money
            # visible where the council is, tenant-isolated
            # through the careers reader door.
            pool = self.careers.council_pool(tenant)
            result = {
                "ok": True,
                "justice_council": self.justice.council_roster(
                    tenant, now=now),
                "six_flames": self.world.council(
                    tenant, now=now),
                "council_pool": pool["council_pool"],
                "council_pool_ledger_entries":
                    pool["council_pool_ledger_entries"],
                "council_pool_source":
                    pool["council_pool_source"],
                "council_pool_spend_entries":
                    pool["council_pool_spend_entries"],
                "council_pool_spent_total":
                    pool["council_pool_spent_total"],
                "council_pool_open_proposals":
                    pool["council_pool_open_proposals"],
            }
            return self._council_wrap(
                tenant, member, result, now=now)
        else:
            return self._usage("arena_council")
        return self._wrap("🏛 Council", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_decree(self, tenant, member, argv, *, role, op_id,
                    now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "list"):
            result = {"ok": True,
                      "justice_decrees": self.justice.decrees(
                          tenant, now=now),
                      "six_flames": self.world.council(
                          tenant, now=now)}
        elif sub == "propose" and len(argv) > 1:
            result = self.justice.propose_decree(
                tenant, member, role, argv[1],
                title=" ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "vote" and len(argv) > 2:
            result = self.justice.vote_decree(
                tenant, member, role, argv[1],
                yes=argv[2].lower() in ("yes", "y", "true"),
                now=now, op_id=op_id)
        elif sub == "repeal" and len(argv) > 1:
            result = self.justice.repeal_decree(
                tenant, member, role, argv[1], now=now,
                op_id=op_id)
        elif len(argv) >= 2:
            value: Any = argv[2] if len(argv) > 2 else 0
            try:
                value = int(value)
            except (TypeError, ValueError):
                pass
            result = self.world.decree(
                tenant, member, sub, _member(argv[1]),
                value=value, reason=" ".join(argv[3:]),
                now=now, op_id=op_id)
        else:
            return self._usage("arena_decree")
        return self._wrap("📣 Decree", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_ticket(self, tenant, member, argv, *, role, op_id,
                    now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "mine"):
            result = self.justice.my_tickets(
                tenant, member, now=now)
        elif sub == "open" and len(argv) > 1:
            result = self.justice.open_ticket(
                tenant, member, role, " ".join(argv[1:]),
                now=now, op_id=op_id)
        elif sub == "queue":
            result = self.justice.ticket_queue(
                tenant, member, role, now=now)
        elif sub == "reply" and len(argv) > 2:
            result = self.justice.reply_ticket(
                tenant, member, role, argv[1],
                " ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "resolve" and len(argv) > 2:
            result = self.justice.resolve_ticket(
                tenant, member, role, argv[1],
                " ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "rate" and len(argv) > 2:
            try:
                stars = int(argv[2])
            except ValueError:
                return self._usage("arena_ticket")
            result = self.justice.rate_ticket(
                tenant, member, role, argv[1], stars, now=now,
                op_id=op_id)
        elif sub == "reopen" and len(argv) > 1:
            result = self.justice.reopen_ticket(
                tenant, member, role, argv[1],
                " ".join(argv[2:]), now=now, op_id=op_id)
        elif sub == "assign" and len(argv) > 2:
            result = self.justice.assign_ticket(
                tenant, member, role, argv[1],
                _member(argv[2]), now=now, op_id=op_id)
        else:
            return self._usage("arena_ticket")
        return self._wrap("🎫 Tickets", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="justice_home")

    def _cmd_bunker(self, tenant, member, argv, *, role, op_id,
                    now):
        sub = argv[0].lower() if argv else ""
        fn = {"": None, "status": None,
              "enter": self.vaults.enter_bunker,
              "confirm": self.vaults.confirm_airlock,
              "exit": self.vaults.exit_bunker,
              "waitlist": self.vaults.join_waitlist,
              "leave": self.vaults.leave_waitlist}.get(sub, False)
        if fn is False and sub != "lockdown":
            return self._usage("arena_bunker")
        if sub == "lockdown":
            on = len(argv) > 1 and argv[1].lower() in (
                "on", "true", "yes")
            result = self.vaults.set_lockdown(
                tenant, member, role, on, now=now, op_id=op_id)
        elif fn is None:
            result = self.vaults.bunker_status(
                tenant, member, now=now)
        else:
            result = fn(tenant, member, role, now=now,
                        op_id=op_id)
        return self._wrap("🛡 Shelter Bunker", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="vault_home")

    def _safe_theme_line(self, tenant, now):
        """Tenant theme on the safe status, cheaply: the
        tenant's own world name, else today's rotating Arena
        identity (same route as the Rich List card)."""
        try:
            cfg = self._tenant_cfg(tenant) or {}
            world = str((cfg.get("theme") or {})
                        .get("world_name") or "").strip()
            if world:
                return f"🎨 {world}"
            from datetime import date as _date

            from ..designux.identity import theme_for_day
            from .clock import local_date
            day = _date.fromisoformat(local_date(
                cfg.get("timezone") or "UTC", now))
            display = theme_for_day(
                tenant, day).to_dict()["display"]
            return f"🎨 {display}"
        except Exception:  # noqa: BLE001 - flavour, never fatal
            return ""

    def _cmd_safe(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub == "vaults":
            result = self.vaults.balances(tenant, member, now=now)
            body = ("🏦 Vaults & Shelter Bunker\n"
                    + _safe_status_body(result))
            return self._wrap("🏦 Vaults", result, tenant=tenant,
                              member=member, now=now,
                              menu_id="vault_home", reply=body)
        if sub in ("", "status", "balances", "home"):
            result = self.vaults.balances(tenant, member, now=now)
            body = _safe_status_body(
                result, self._safe_theme_line(tenant, now)) \
                if result.get("ok", True) else _humanize(
                    "🏦 Personal Vault", result)
            return self._wrap("🏦 Personal Vault", result,
                              tenant=tenant, member=member,
                              now=now, menu_id="safe_home",
                              reply=body)
        if sub == "statement":
            result = self.vaults.statement(
                tenant, member, role, now=now)
            if result.get("ok", True):
                rows = result.get("entries") or []
                lines = [_safe_status_body(result),
                         "🧾 Statement (latest last):"]
                lines += [
                    f"• {row.get('kind')} "
                    f"{int(row.get('amount') or 0):+,} "
                    f"(fee {int(row.get('fee') or 0):,}) → "
                    f"bank {int(row.get('bank_after') if row.get('bank_after') is not None else row.get('safe_after') or 0):,}"
                    for row in rows[-10:]] or [
                    "• No Personal Vault moves yet — deposit "
                    "all or deposit half to start."]
                body = "\n".join(lines)
            else:
                body = _humanize("🏦 Personal Vault", result)
            return self._wrap("🏦 Personal Vault", result,
                              tenant=tenant, member=member,
                              now=now, menu_id="safe_home",
                              reply=body)
        if sub in ("deposit", "withdraw") and len(argv) > 1:
            word = str(argv[1]).strip().lower()
            if word in _SAFE_SHARE_WORDS:
                fn = self.vaults.safe_deposit_share \
                    if sub == "deposit" else \
                    self.vaults.safe_withdraw_share
                result = fn(tenant, member, role, word, now=now,
                            op_id=op_id)
            else:
                amount = _amount(argv[1])
                if amount is None:
                    return self._usage("arena_safe")
                fn = self.vaults.safe_deposit \
                    if sub == "deposit" else \
                    self.vaults.safe_withdraw
                result = fn(tenant, member, role, amount,
                            now=now, op_id=op_id)
            if result.get("ok", True) and sub == "deposit":
                spec = result.get("spec")
                body = (
                    f"🏦 Personal Vault: deposited "
                    f"{int(result.get('deposited') or 0):,} sparks"
                    + (f" ({spec} of your Àpò pocket)"
                       if spec else "")
                    + f" · fee {int(result.get('fee') or 0):,}"
                    f" · bank now "
                    f"{int(result.get('locked', result.get('safe') or 0)):,}"
                    f" · Àpò pocket left "
                    f"{int(result.get('pocket_left', result.get('pocket') or 0)):,}"
                    f"\n{_SAFE_PROTECTED}"
                    f"{_held_claim_line(result)}")
            elif result.get("ok", True):
                spec = result.get("spec")
                body = (
                    f"👛 Personal Vault: withdrew "
                    f"{int(result.get('withdrawn') or 0):,} sparks"
                    + (f" ({spec} of bank vault)" if spec else "")
                    + f" · fee {int(result.get('fee') or 0):,}"
                    f" · {int(result.get('net') or 0):,} back to "
                    f"your Àpò pocket"
                    f" · bank left "
                    f"{int(result.get('locked', result.get('safe') or 0)):,}"
                    f" · pocket now "
                    f"{int(result.get('pocket') or 0):,}")
            else:
                body = (_humanize("🏦 Personal Vault", result)
                        + f"\n{_SAFE_PLAIN}")
            return self._wrap("🏦 Personal Vault", result,
                              tenant=tenant, member=member,
                              now=now, menu_id="safe_home",
                              reply=body)
        return self._usage("arena_safe")

    def _cmd_offshore(self, tenant, member, argv, *, role,
                      op_id, now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "status", "balances"):
            result = self.vaults.balances(tenant, member, now=now)
        elif sub == "yield":
            result = self.vaults.claim_yield(
                tenant, member, role, now=now, op_id=op_id)
        elif sub == "deposit" and len(argv) > 2:
            amount = _amount(argv[1])
            if amount is None:
                return self._usage("arena_offshore")
            result = self.vaults.offshore_deposit(
                tenant, member, role, amount, argv[2], now=now,
                op_id=op_id)
        elif sub == "withdraw" and len(argv) > 1:
            amount = _amount(argv[1])
            if amount is None:
                return self._usage("arena_offshore")
            result = self.vaults.offshore_withdraw(
                tenant, member, role, amount,
                argv[2] if len(argv) > 2 else "", now=now,
                op_id=op_id)
        else:
            return self._usage("arena_offshore")
        return self._wrap("🌍 Offshore", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="vault_home")

    def _cmd_wire(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "list"):
            result = self.vaults.wires(
                tenant, member, role, now=now)
        elif sub == "cancel" and len(argv) > 1:
            result = self.vaults.cancel_wire(
                tenant, member, role, argv[1], now=now,
                op_id=op_id)
        elif sub == "quote" and len(argv) > 2:
            amount = _amount(argv[2])
            if amount is None:
                return self._usage("arena_wire")
            result = self.vaults.quote_wire(
                tenant, member, _member(argv[1]), amount,
                argv[3] if len(argv) > 3 else "safe", now=now)
        elif len(argv) >= 2:
            amount = _amount(argv[1])
            if amount is None:
                return self._usage("arena_wire")
            result = self.vaults.wire(
                tenant, member, role, _member(argv[0]), amount,
                argv[2] if len(argv) > 2 else "safe", now=now,
                op_id=op_id)
        else:
            return self._usage("arena_wire")
        return self._wrap("💸 Wire", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="vault_home")

    # ── markets / casino ───────────────────────────────────────
    def _cmd_casino(self, tenant, member, argv, *, role, op_id,
                    now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "home", "menu"):
            result = self.casino.menu(tenant, member, "home",
                                      now=now)
            reply = str(result.get("text") or "")
            return self._wrap("🎰 Casino", result, tenant=tenant,
                              member=member, now=now,
                              menu_id="casino_home",
                              reply=reply)
        if sub == "stats":
            result = self.casino.stats(tenant, member, now=now)
        elif sub == "rules":
            result = self.casino.rules(tenant, now=now)
        elif sub == "limits" and len(argv) > 2:
            result = self.casino.set_limits(
                tenant, member,
                daily_wager_cap=_amount(argv[1]),
                daily_loss_cap=_amount(argv[2]), now=now,
                op_id=op_id)
        elif sub == "exclude" and len(argv) > 1:
            try:
                days = float(argv[1])
            except ValueError:
                return self._usage("arena_casino")
            result = self.casino.self_exclude(
                tenant, member, days, now=now, op_id=op_id)
        elif sub == "fund_house" and len(argv) > 1:
            amount = _amount(argv[1])
            if amount is None:
                return self._usage("arena_casino")
            result = self.casino.fund_house(
                tenant, amount, role=role, now=now, op_id=op_id)
        elif sub in ("slots", "odds", "crash", "dice"):
            return self.dispatch(
                f"arena_{sub}", tenant, member, argv[1:],
                role=role, op_id=op_id, now=now)
        else:
            return self._usage("arena_casino")
        return self._wrap("🎰 Casino", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="casino_home")

    def _cmd_slots(self, tenant, member, argv, *, role, op_id,
                   now):
        if not argv:
            result = self.casino.menu(tenant, member, "slots",
                                      now=now)
            return self._wrap(
                "🎰 Slots", result, tenant=tenant, member=member,
                now=now, menu_id="casino_home",
                reply=str(result.get("text") or "")
                + "\nSpin: /arena slots <stake>")
        stake = _amount(argv[0])
        if stake is None:
            return self._usage("arena_slots")
        result = self.casino.spin_slots(
            tenant, member, stake, now=now, op_id=op_id)
        return self._wrap("🎰 Slots", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="casino_home")

    def _cmd_odds(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "books", "list"):
            result = self.casino.books(tenant, now=now)
            if isinstance(result, list):
                result = {"ok": True, "books": result}
        elif sub == "bet" and len(argv) > 3:
            stake = _amount(argv[3])
            if stake is None:
                return self._usage("arena_odds")
            result = self.casino.bet_odds(
                tenant, member, argv[1], argv[2], stake,
                now=now, op_id=op_id)
        else:
            return self._usage("arena_odds")
        return self._wrap("📊 Odds", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="casino_home")

    def _cmd_crash(self, tenant, member, argv, *, role, op_id,
                   now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "menu"):
            result = self.casino.menu(tenant, member, "crash",
                                      now=now) \
                if hasattr(self.casino, "menu") else {}
            return self._wrap(
                "📈 Crash", result, tenant=tenant, member=member,
                now=now, menu_id="casino_home",
                reply=(str(result.get("text") or "")
                       + "\nOpen: /arena crash open · Bet: "
                         "/arena crash bet <stake> [auto]"))
        if sub == "open":
            result = self.casino.open_crash_round(
                tenant, now=now, op_id=op_id)
            round_id = str(result.get("round_id")
                           or result.get("id") or "")
            if round_id:
                self._sessions[f"crash|{tenant}|{member}"] = {
                    "round_id": round_id,
                    "expires_at": now + 3600}
                self._save_sessions()
        elif sub in ("bet", "cashout", "settle"):
            session = self._sessions.get(
                f"crash|{tenant}|{member}") or {}
            round_id = str(session.get("round_id") or "")
            args = list(argv[1:])
            if args and not args[0].replace(".", "").isdigit() \
                    and sub != "bet":
                round_id = args.pop(0)
            if not round_id:
                return {"ok": False,
                        "result": {"ok": False,
                                   "reason": "no_crash_round"},
                        "reply": "📈 No crash round in scope — "
                                 "open one: /arena crash open",
                        "notify": []}
            if sub == "bet":
                stake = _amount(args[0]) if args else None
                if stake is None:
                    return self._usage("arena_crash")
                auto = None
                if len(args) > 1:
                    try:
                        auto = float(args[1])
                    except ValueError:
                        return self._usage("arena_crash")
                result = self.casino.bet_crash(
                    tenant, member, round_id, stake,
                    auto_cashout=auto, now=now, op_id=op_id)
            elif sub == "cashout":
                result = self.casino.cash_out_crash(
                    tenant, member, round_id, now=now,
                    op_id=op_id)
            else:
                result = self.casino.settle_crash_round(
                    tenant, round_id, now=now, op_id=op_id)
        else:
            return self._usage("arena_crash")
        return self._wrap("📈 Crash", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="casino_home")

    def _cmd_dice(self, tenant, member, argv, *, role, op_id,
                  now):
        """Dice leaf: home/rules/audit reads and stake rolls on
        the casino house/ledger.  Every reply opens the dice
        menu (stake buttons + numbered, tenant+member-bound
        session); usage/refusals answer in words with buttons,
        never silent, never a guessed stake."""
        parsed = parse_dice_args(argv)
        if parsed["unknown"]:
            out = self._usage("arena_dice")
            result = dict(out["result"])
            result["unknown"] = parsed["unknown"]
            body = out["reply"] + (
                "\nUnknown: " + " ".join(parsed["unknown"]))
            return self._dice_reply(tenant, member, now,
                                    body=body, result=result)
        action = parsed["action"]
        if action == "roll":
            stake = _amount(parsed["stake"])
            if stake is None:
                return self._usage("arena_dice")
            result = self.dice.roll(
                tenant, member, parsed["pick"], stake,
                now=now, op_id=op_id)
        elif action == "rules":
            result = self.dice.rules(tenant, now=now)
        elif action == "audit":
            result = self.dice.audit(tenant, member, now=now)
        elif action == "reveal":
            result = self.casino.reveal_epoch(
                tenant, parsed["epoch"], now=now, op_id=op_id)
            if result.get("ok"):
                result = dict(result)
                result["text"] = (
                    f"🔎 Epoch {result['epoch']} seed revealed: "
                    f"{result['seed']}\nEvery dice roll that "
                    "day recomputes from tenant|member|dice|"
                    "nonce (blocks 0/1).")
        elif action == "stats":
            result = self.casino.stats(tenant, member, now=now)
        else:
            result = self.dice.home(tenant, member, now=now)
        result = dict(result)
        actions = result.pop("actions", None)
        body = str(result.get("text") or "") or _humanize(
            "🎲 Dice table", result)
        return self._dice_reply(tenant, member, now, body=body,
                                result=result, actions=actions)

    def _dice_reply(self, tenant, member, now, *, body, result,
                    actions=None):
        from .dice import dice_actions
        opened = self._open_menu(
            tenant, member, "dice_home", "", now,
            actions=actions or dice_actions(),
            title="🎲 Dice table")
        result.update(opened)
        reply = (body + "\n\n" + opened["numbered"]).strip()
        return {"ok": bool(result.get("ok", True)),
                "command": "arena_dice", "result": result,
                "reply": reply, "notify": []}

    def _cmd_rich_list(self, tenant, member, argv, *, role, op_id,
                    now):
        result = self.markets.lists(tenant, now=now)
        return self._wrap("💰 Rich List", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="markets_home")

    def _cmd_news(self, tenant, member, argv, *, role, op_id,
                  now):
        limit = 10
        if argv:
            try:
                limit = max(1, min(50, int(argv[0])))
            except ValueError:
                return self._usage("arena_news")
        result = self.markets.news_feed(
            tenant, limit=limit, now=now)
        return self._wrap("📰 Market news", result,
                          tenant=tenant, member=member, now=now,
                          menu_id="markets_home")

    def _cmd_kingmakers(self, tenant, member, argv, *, role,
                        op_id, now):
        result = {"ok": True,
                  "markets": self.markets.lists(tenant, now=now),
                  "world": self.world.kingmakers(
                      tenant, now=now)}
        return self._wrap("👑 Kingmakers", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="markets_home")

    # ── world ──────────────────────────────────────────────────
    def _cmd_world(self, tenant, member, argv, *, role, op_id,
                   now):
        result = self.world.status(tenant, member, now=now)
        return self._wrap("🌍 World", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_register_world(self, tenant, member, argv, *,
                            role, op_id, now):
        result = self.world.register(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id)
        return self._wrap("🌍 Register", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_travel(self, tenant, member, argv, *, role, op_id,
                    now):
        if not argv:
            result = self.world.places(tenant, now=now)
            return self._wrap(
                "✈️ Travel", result, tenant=tenant,
                member=member, now=now, menu_id="world_home",
                reply=_humanize("✈️ Places", result)
                + "\nTravel: /arena travel <place>")
        result = self.world.travel(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id)
        return self._wrap("✈️ Travel", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_relocate(self, tenant, member, argv, *, role,
                      op_id, now):
        if not argv:
            return self._usage("arena_relocate")
        result = self.world.relocate(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id)
        return self._wrap("🏠 Relocate", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_passport2(self, tenant, member, argv, *, role,
                       op_id, now):
        result = self.world.passport(
            tenant, member,
            expedite=bool(argv and argv[0].lower()
                          in ("expedite", "fast")),
            now=now, op_id=op_id)
        return self._wrap("🛂 Passport", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_visa2(self, tenant, member, argv, *, role, op_id,
                   now):
        if not argv:
            return self._usage("arena_visa2")
        result = self.world.visa(
            tenant, member, argv[0],
            visa_type=argv[1] if len(argv) > 1 else "tourist",
            now=now, op_id=op_id)
        return self._wrap("🛂 Visa", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_pass(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "status"):
            result = self.world.pass_status(
                tenant, member, now=now)
        elif sub == "buy":
            result = self.world.buy_pass(
                tenant, member,
                argv[1] if len(argv) > 1 else "executive",
                now=now, op_id=op_id)
        elif sub == "gift" and len(argv) > 1:
            result = self.world.buy_pass(
                tenant, member,
                argv[2] if len(argv) > 2 else "executive",
                gift_to=_member(argv[1]), now=now, op_id=op_id)
        else:
            return self._usage("arena_pass")
        return self._wrap("🎟 Pass", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    def _cmd_titles(self, tenant, member, argv, *, role, op_id,
                    now):
        target = _member(argv[0]) if argv else member
        result = self.world.status(tenant, target, now=now)
        return self._wrap("🏅 Titles", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="world_home")

    # ── button payloads / menu replies ─────────────────────────
    def menu_reply_seen(self, op_id):
        """Wave 31: has this menu-reply message id already been
        processed (core or hub leaf)?  Checked before session
        resolution so a quest menu opened by the first leaf can
        never re-interpret its duplicate as a new pick."""
        return bool(op_id
                    and f"menu:{op_id}" in self._op_receipts)

    def record_menu_reply(self, op_id, tenant=""):
        if not op_id:
            return
        with self._lock:
            self._op_receipts[f"menu:{op_id}"] = "menu"
            try:
                self._save_books(tenant)
            except Exception:  # noqa: BLE001 - in-memory stands
                pass

    def handle_menu_text(self, text, tenant, member, *,
                         role="member", op_id="", now=None,
                         display_name=""):
        """Department button payload / numbered / label reply.
        ``None`` = not ours (ordinary chat is never eaten)."""
        raw = str(text or "").strip().lstrip("/")
        if not raw or not member:
            return None
        moment = float(now if now is not None else time.time())
        with self._lock:
            receipt_key = f"menu:{op_id}" if op_id else ""
            if receipt_key and receipt_key in self._op_receipts:
                return {"ok": True, "command": None,
                        "duplicate": True,
                        "result": {"ok": True,
                                   "duplicate": True},
                        "reply": "", "notify": []}
            out = self._handle_menu_inner(
                raw, tenant, member, role=role, op_id=op_id,
                now=moment, display_name=display_name)
            if out is not None and not out.get("core_command"):
                # wave 31: native department button taps
                # (mkt:/casino:/world:/land/combat actions) bank
                # explore progress too; primary-command leaves
                # already fed inside dispatch (quest_feed guard)
                result = out.get("result") or {}
                if isinstance(result, dict) and result.get("ok") \
                        and "quest_feed" not in result:
                    prefix = raw.split(":", 1)[0].lower()
                    source = {"mkt": "markets",
                              "casino": "casino",
                              "world": "world",
                              "justice": "justice",
                              "vault": "vault",
                              "life": "life",
                              "land": "land",
                              "cup": "tournament",
                              "carnival": "carnival",
                              "guild": "guilds",
                              "seasonal": "seasonal"}.get(prefix)
                    action_id = ""
                    if raw.startswith("ix:"):
                        from ..social.chat.interactive import resolve_wire_action_id
                        action_id = resolve_wire_action_id(raw)
                    elif raw.startswith("arena:"):
                        action_id = raw.split(":", 1)[1]
                    if source is None and action_id.startswith(
                            "land_"):
                        source = "land"
                    if source is None and action_id.startswith(
                            "combat_"):
                        source = "combat"
                    if source is None:
                        for action_prefix, action_source in (
                                ("cup_", "tournament"),
                                ("carnival_", "carnival"),
                                ("guild_", "guilds"),
                                ("seasonal_", "seasonal")):
                            if action_id.startswith(
                                    action_prefix):
                                source = action_source
                                break
                    if source is None:
                        # numbered/label pick: the opened
                        # menu names its department
                        source = {
                            "tournament_home": "tournament",
                            "carnival_home": "carnival",
                            "guild_home": "guilds",
                            "seasonal_home": "seasonal",
                        }.get(str(result.get("menu") or ""))
                    if source:
                        events = [{"event": "explore",
                                   "amount": 1,
                                   "source": source,
                                   "mutating": False,
                                   "command":
                                       out.get("command")}]
                        summary = self.feed_quest_events(
                            tenant, member, events,
                            base_op=op_id, now=moment)
                        result = dict(result)
                        result["quest_feed"] = summary
                        guild_summary = \
                            self.feed_guild_events(
                                tenant, member, events,
                                base_op=op_id, now=moment)
                        if guild_summary.get("fed") or \
                                guild_summary.get("errors"):
                            result["guild_quest_feed"] = \
                                guild_summary
                        out = dict(out)
                        out["result"] = result
                        if guild_summary.get("notify"):
                            out["notify"] = list(
                                out.get("notify") or []) \
                                + guild_summary["notify"]
                        for done in guild_summary.get(
                                "completed") or []:
                            if done.get("reply"):
                                out["reply"] = (
                                    str(out.get("reply")
                                        or "")
                                    + "\n\n⚜ "
                                    + str(done["reply"]))
            if out is not None:
                if receipt_key:
                    self._op_receipts[receipt_key] = "menu"
                try:
                    self._save_books(tenant)
                    if str(out.get("command") or "") in \
                            TOURNAMENT_KINDS:
                        self.persist_tournament()
                    if str(out.get("command") or "") in \
                            CARNIVAL_KINDS:
                        self.persist_carnival()
                    if str(out.get("command") or "") in \
                            GUILD_KINDS:
                        self.persist_guilds()
                    if str(out.get("command") or "") in \
                            SEASONAL_KINDS:
                        self.persist_seasonal()
                    # wave 56: a carnival play tap proves a
                    # carnival play for hidden seasonal
                    # achievements (menu receipt = exactly
                    # once; views/refusals feed nothing)
                    result = out.get("result") or {}
                    if raw.startswith("ix:"):
                        from ..social.chat.interactive import resolve_wire_action_id
                        tap_id = resolve_wire_action_id(raw)
                    else:
                        tap_id = raw.split(":", 1)[1] \
                            if ":" in raw else raw
                    if isinstance(result, dict) \
                            and result.get("ok") \
                            and not result.get("duplicate") \
                            and tap_id.startswith(
                                "carnival_play_"):
                        feed = self.feed_seasonal_action(
                            tenant, member, "carnival_plays",
                            op_id=op_id, now=moment,
                            display_name=display_name)
                        result = dict(result)
                        result["seasonal_feed"] = feed
                        out = dict(out)
                        out["result"] = result
                        if feed.get("notify"):
                            out["notify"] = list(
                                out.get("notify") or []) \
                                + feed["notify"]
                except Exception:  # noqa: BLE001
                    pass
            return out

    def _handle_menu_inner(self, raw, tenant, member, *, role,
                           op_id, now, display_name=""):
        # native department payloads
        if raw.startswith("mkt:"):
            result = self.markets.handle_button(
                tenant, member, raw, now=now, op_id=op_id)
            return self._wrap("📈 Markets", result,
                              tenant=tenant, member=member,
                              now=now, menu_id="markets_home")
        if raw.startswith("casino:"):
            result = self.casino.handle_button(
                tenant, member, raw, now=now, op_id=op_id)
            return self._wrap("🎰 Casino", result,
                              tenant=tenant, member=member,
                              now=now, menu_id="casino_home")
        if raw.startswith("world:"):
            result = self.world.tap(
                tenant, member, raw, now=now, op_id=op_id)
            return self._wrap("🌍 World", result, tenant=tenant,
                              member=member, now=now,
                              menu_id="world_home")
        if raw.startswith("cup:"):
            # native championship payload (cup:cup_enter …)
            return self._tournament(
                "arena_tournament", tenant, member, [],
                role=role, op_id=op_id, now=now,
                action_id=raw[len("cup:"):].strip(),
                display_name=display_name)
        if raw.startswith("carnival:"):
            # native carnival payload (carnival:carnival_pass …)
            return self._carnival(
                "arena_carnival", tenant, member, [],
                role=role, op_id=op_id, now=now,
                action_id=raw[len("carnival:"):].strip(),
                display_name=display_name)
        if raw.startswith("guild:"):
            # native guild payload (guild:guild_found …)
            return self._guild(
                "arena_guild", tenant, member, [],
                role=role, op_id=op_id, now=now,
                action_id=raw[len("guild:"):].strip(),
                display_name=display_name)
        if raw.startswith("seasonal:"):
            # native seasonal payload
            # (seasonal:seasonal_join_<observance> …)
            return self._seasonal(
                "arena_seasonal", tenant, member, [],
                role=role, op_id=op_id, now=now,
                action_id=raw[len("seasonal:"):].strip(),
                display_name=display_name)
        for prefix, menu_id in (("justice:", "justice_home"),
                                ("vault:", "vault_home"),
                                ("life:", "life_menu"),
                                ("empire:", "empire_home"),
                                # pre-rename button payloads
                                ("septorch:", "empire_home")):
            if raw.startswith(prefix):
                action = raw[len(prefix):].split(":")[0]
                cmd = DEPARTMENT_ACTIONS.get(action)
                if cmd is None:
                    return {"ok": False, "command": None,
                            "result": {"ok": False,
                                       "reason":
                                           "unknown_action"},
                            "reply": f"That button ({action}) "
                                     "isn't a live department "
                                     "action — open /arena_home "
                                     "for a fresh menu.",
                            "notify": []}
                return self.dispatch(
                    cmd[0], tenant, member,
                    cmd[1].split() if cmd[1] else [],
                    role=role, op_id=op_id, now=now)
        # bound ix: tap — registry already enforced binding;
        # the action tail (plain, or ~<index> indirection for
        # long ids) names the leaf.  A bound tap whose
        # registration expired/was consumed is stale: answer
        # honestly, never re-dispatch its tail unbound (a stale
        # stall/play/tip/gift tap must move no money).
        def _stale(action_id=""):
            named = f" ({action_id})" if action_id else ""
            return {"ok": False, "command": None,
                    "result": {"ok": False,
                               "reason": "stale_action"},
                    "reply": f"That button{named} expired or "
                             "isn't a live action anymore — "
                             "open /arena_home for a fresh "
                             "menu.",
                    "notify": []}

        action_id = ""
        if raw.startswith("ix:"):
            from ..social.chat.interactive import resolve_wire_action_id, wire_binding_state
            if wire_binding_state(raw, now=now) in (
                    "expired", "consumed"):
                return _stale(resolve_wire_action_id(raw))
            action_id = resolve_wire_action_id(raw)
            if not action_id:
                # indirect tail, registration gone: stale,
                # never guessed and never silently eaten
                return _stale()
        elif raw.startswith("arena:"):
            action_id = raw.split(":", 1)[1].strip()
        elif raw.startswith("land:"):
            action_id = raw.split(":", 1)[1].strip()
        session = self.menu_session(tenant, member, now=now)
        # pagination nav intercept: before session leaf,
        # DEPARTMENT_ACTIONS and the stale branch — menu_page
        # is navigation, never a leaf command.  Absolute
        # target page, so a redelivered tap re-renders the
        # same page (menu_op receipt stands duplicates down
        # before this in handle_menu_text).
        page_session, refusal = self._pagination_session(
            tenant, member)
        if refusal is not None and (
                action_id.startswith("menuPage")
                or (session and session.get("pagination"))):
            return refusal
        if page_session is not None and action_id:
            target = page_session.paginated.nav_target(
                action_id)
            if target is not None:
                if not page_session.live(now):
                    return _stale(action_id)
                return self._nav_result(
                    tenant, member, page_session, target, now)
        if action_id:
            if session:
                for action in session.get("actions") or []:
                    if action["id"] == action_id:
                        return self._run_action(
                            action, tenant, member, role=role,
                            op_id=op_id, now=now,
                            display_name=display_name)
            # no live session: a known department action still
            # dispatches its leaf (button minted by a menu this
            # process rendered); unknown ids are not ours
            if action_id.startswith("cup_"):
                # dynamic championship tap minted by a menu
                # this process rendered (back-a-named-entrant,
                # tactic picks): the hall resolves it against
                # live state, refusals answer in words
                return self._tournament(
                    "arena_tournament", tenant, member, [],
                    role=role, op_id=op_id, now=now,
                    action_id=action_id,
                    display_name=display_name)
            if action_id.startswith("carnival_"):
                # dynamic carnival tap (named stall/game/act):
                # the grounds resolve it against live state,
                # refusals answer in words with buttons
                return self._carnival(
                    "arena_carnival", tenant, member, [],
                    role=role, op_id=op_id, now=now,
                    action_id=action_id,
                    display_name=display_name)
            if action_id.startswith("guild_"):
                # dynamic guild tap (join a named guild,
                # contribute, claim, rally): the hall
                # resolves it against live state
                return self._guild(
                    "arena_guild", tenant, member, [],
                    role=role, op_id=op_id, now=now,
                    action_id=action_id,
                    display_name=display_name)
            if action_id.startswith("seasonal_") \
                    or action_id == "christmas_eve":
                # dynamic seasonal tap (join the named live
                # observance, equip an owned title): the
                # grounds resolve it against live state,
                # refusals answer in words with buttons
                return self._seasonal(
                    "arena_seasonal", tenant, member, [],
                    role=role, op_id=op_id, now=now,
                    action_id=action_id,
                    display_name=display_name)
            cmd = DEPARTMENT_ACTIONS.get(action_id)
            if cmd is not None:
                return self.dispatch(
                    cmd[0], tenant, member,
                    cmd[1].split() if cmd[1] else [],
                    role=role, op_id=op_id, now=now)
            if action_id.startswith("dice_"):
                # expired session-bound stake tap: land on the
                # dice leaf with fresh buttons, move no money
                return self.dispatch(
                    "arena_dice", tenant, member, [],
                    role=role, op_id=op_id, now=now)
            if action_id.startswith("land_"):
                return self._land_action(
                    action_id, tenant, member, role=role,
                    op_id=op_id, now=now)
            if action_id.startswith("combat_"):
                return self._combat_action(
                    action_id, tenant, member, op_id=op_id,
                    now=now)
            if action_id == "design" or action_id.startswith(
                    "design_"):
                return None  # design_wiring owns its taps
            # A button-shaped payload nobody live claims is a
            # stale tap, not ordinary chat: answer in words
            # (wave-86 breaker: unknown arena:/ix: taps were
            # silently eaten on every path but the runtime's).
            return _stale(action_id)
        if session:
            actions = session.get("actions") or []
            picked = None
            if page_session is not None and \
                    page_session.paginated.paginated:
                # page-scoped: digits are the global numbers
                # printed on the current page; a digit/label
                # from another page is not this menu's reply
                resolved = page_session.parse_reply(raw)
                if resolved is not None:
                    target = page_session.paginated \
                        .nav_target(resolved)
                    if target is not None:
                        if not page_session.live(now):
                            return _stale(resolved)
                        return self._nav_result(
                            tenant, member, page_session,
                            target, now)
                    picked = next(
                        (a for a in actions
                         if a["id"] == resolved), None)
            elif raw.isdigit():
                idx = int(raw) - 1
                if 0 <= idx < len(actions):
                    picked = actions[idx]
            else:
                low = raw.lower()
                for action in actions:
                    if low in (action["id"].lower(),
                               str(action.get("command")
                                   or "").lower(),
                               str(action.get("label")
                                   or "").lower()):
                        picked = action
                        break
            if picked is not None:
                return self._run_action(
                    picked, tenant, member, role=role,
                    op_id=op_id, now=now,
                    display_name=display_name)
        return None

    def _run_action(self, action, tenant, member, *, role,
                    op_id, now, display_name=""):
        handler = action.get("handler") or "command"
        if handler == "land_action":
            return self._land_action(
                action["id"], tenant, member, role=role,
                op_id=op_id, now=now)
        if handler == "combat_action":
            return self._combat_action(
                action["id"], tenant, member, op_id=op_id,
                now=now,
                args=str(action.get("args") or "").split())
        if handler == "tournament_action":
            out = self._tournament(
                str(action.get("command")
                    or "arena_tournament"),
                tenant, member, [], role=role, op_id=op_id,
                now=now, action_id=str(action["id"]),
                display_name=display_name)
            out.setdefault("command",
                           str(action.get("command")
                               or "arena_tournament"))
            return out
        if handler == "carnival_action":
            out = self._carnival(
                str(action.get("command")
                    or "arena_carnival"),
                tenant, member, [], role=role, op_id=op_id,
                now=now, action_id=str(action["id"]),
                display_name=display_name)
            out.setdefault("command",
                           str(action.get("command")
                               or "arena_carnival"))
            return out
        if handler == "guild_action":
            out = self._guild(
                str(action.get("command") or "arena_guild"),
                tenant, member, [], role=role, op_id=op_id,
                now=now, action_id=str(action["id"]),
                display_name=display_name)
            out.setdefault("command",
                           str(action.get("command")
                               or "arena_guild"))
            return out
        if handler == "seasonal_action":
            out = self._seasonal(
                str(action.get("command")
                    or "arena_seasonal"),
                tenant, member, [], role=role, op_id=op_id,
                now=now, action_id=str(action["id"]),
                display_name=display_name)
            out.setdefault("command",
                           str(action.get("command")
                               or "arena_seasonal"))
            return out
        command = str(action.get("command") or "")
        if command.startswith("arena_septorch"):
            # pre-rename session action: same leaf, new name
            command = "arena_empire" + command[len("arena_septorch"):]
        elif command == "arena_forbes":
            command = "arena_rich_list"
        args = str(action.get("args") or "").split()
        if command in DEPARTMENT_KINDS or command in LIFE_KINDS \
                or command in EMPIRE_KINDS \
                or command in TOURNAMENT_KINDS \
                or command in CARD_KINDS \
                or command in DICE_KINDS \
                or command in CARNIVAL_KINDS \
                or command in GUILD_KINDS \
                or command in SAGA_KINDS \
                or command in SEASONAL_KINDS:
            return self.dispatch(command, tenant, member, args,
                                 role=role, op_id=op_id, now=now)
        # core command (arena_home back button): signal caller
        return {"ok": True, "command": command,
                "result": {"ok": True, "core_command": command,
                           "args": args},
                "reply": "", "notify": [],
                "core_command": command, "core_args": args}

    def _land_action(self, action_id, tenant, member, *, role,
                     op_id, now):
        out = dispatch_land_action(
            self.land, tenant, member, action_id, role=role,
            op_id=op_id, now=now)
        result = dict(out.get("result") or {})
        menu = out.get("menu")
        reply = str(out.get("reply") or "")
        if isinstance(menu, dict) and menu.get("actions"):
            actions = [{"id": a["id"], "label": a["label"],
                        "command": a.get("command") or "",
                        "args": "", "handler": "land_action"}
                       for a in menu["actions"]]
            if not any(a["id"] == "dept_home"
                       for a in actions):
                actions.append({
                    "id": "dept_home",
                    "label": "⬅ Arena home",
                    "command": "arena_home", "args": "",
                    "handler": "command"})
            title = str(menu.get("title") or "🏗️ Land")
            opened = self._open_menu(
                tenant, member,
                str(menu.get("menu_id") or "land_home"),
                _land_menu_body(reply, title), now,
                actions=actions, title=title)
            result.update(opened)
            reply = opened["numbered"]
        if not reply.strip():
            reply = _humanize("🏗️ Land", result)
        return {"ok": bool(out.get("ok")),
                "command": out.get("command") or "arena_land",
                "result": result, "reply": reply,
                "notify": list(out.get("notify") or [])}

    def _combat_action(self, action_id, tenant, member, *,
                       op_id, now, args=()):
        result = dict(dispatch_combat(
            self.combat, tenant, member, action_id, list(args),
            now=now, op_id=op_id))
        menu = result.pop("menu", None)
        reply = _humanize("⚔️ Combat",
                          {k: v for k, v in result.items()
                           if k not in ("whatsapp", "telegram",
                                        "text", "menu_id")})
        menu_id = str((menu or {}).get("menu_id")
                      or result.get("menu_id") or "")
        if menu_id:
            from .combat import build_combat_menu
            spec = build_combat_menu(menu_id)
            actions = [{"id": a.id, "label": a.label,
                        "command": a.command,
                        "args": " ".join(a.args),
                        "handler": "combat_action"}
                       for a in spec.actions]
            opened = self._open_menu(
                tenant, member, spec.id, reply, now,
                actions=actions, title=spec.title)
            result.update(opened)
            reply = opened["numbered"] \
                if result.get("text") else \
                reply + "\n\n" + opened["numbered"]
        notify = result.pop("notify", []) or []
        return {"ok": bool(result.get("ok", True)),
                "command": "arena_combat", "result": result,
                "reply": reply, "notify": list(notify)}


_HUB_CACHE: dict[str, DepartmentHub] = {}
_HUB_LOCK = threading.Lock()


def resolve_departments(context: Any = None, *,
                        arena: Any = None,
                        hub: DepartmentHub | None = None
                        ) -> DepartmentHub:
    """The DepartmentHub for this arena/context.  Explicit
    ``hub=`` (tests) > ``context.extras["arena_departments"]``
    > cached per arena data dir (one lock domain per store)."""
    if hub is not None:
        return hub
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) \
            and extras.get("arena_departments") is not None:
        return extras["arena_departments"]
    if arena is None:
        from .binding import resolve_arena
        arena = resolve_arena(context)
    key = str(Path(arena.data_dir).resolve())
    with _HUB_LOCK:
        cached = _HUB_CACHE.get(key)
        if cached is None or cached.arena is not arena:
            cached = DepartmentHub(arena)
            _HUB_CACHE[key] = cached
        return cached
