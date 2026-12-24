"""Wave-30 department command surface: wave-29 intents, wired.

Wave 29 built the Septorch departments (quests/careers, land,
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
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .careers import CAREER_COMMAND_INTENTS, CareerBook
from .casino import CasinoEngine
from .combat import (COMBAT_COMMAND_INTENTS, CombatDepartment,
                     dispatch_combat)
from .justice import Justice
from .land import (LAND_COMMANDS, LandOffice, dispatch_land,
                   dispatch_land_action)
from .markets import MarketEngine
from .menus import Menu, MenuAction, render_numbered, \
    render_telegram, render_whatsapp
from .quests import QUEST_COMMAND_INTENTS, QuestBook
from .vaults import Vaults
from .world import WORLD_COMMANDS, World, economy_hooks

__all__ = [
    "DEPARTMENT_INTENTS", "DEPARTMENT_KINDS", "DEPARTMENT_VERBS",
    "DEPARTMENT_MENU_KINDS", "department_catalog_entries",
    "all_catalog_entries", "resolve_department_command",
    "DepartmentHub", "resolve_departments",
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
            "[ledger|seats|appoint <member>|remove <member>|"
            "decrees]", "Council roster + Council of Six Flames "
            "ledger/seats", "arena-justice", menu="justice_home",
            mutating=False, menu_opening=True),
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
            "Fallout bunker: airlock, shelter, waitlist",
            "arena-vaults", menu="vault_home",
            menu_opening=True),
    _intent("arena_safe", ["safe"],
            "[deposit <amount>|withdraw <amount>|statement]",
            "Safe deposit/withdraw (fees, insured cap)",
            "arena-vaults", menu="vault_home",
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
            "[slots|odds|crash|stats|rules|limits|exclude]",
            "Casino floor menu: slots, crash, odds books",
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
    _intent("arena_forbes", ["forbes"], "",
            "Forbes wealth ranking (published edition)",
            "arena-markets", menu="markets_home",
            mutating=False),
    _intent("arena_news", ["marketnews"], "[limit]",
            "Market news feed (regimes, shocks, briefings)",
            "arena-markets", menu="markets_home",
            mutating=False),
    _intent("arena_kingmakers", ["kingmakers"], "",
            "Kingmakers + Forbes: graduates and influence",
            "arena-markets", menu="markets_home",
            mutating=False),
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
                          "arena_contracts", "arena_ring",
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


def all_catalog_entries() -> list[dict[str, Any]]:
    """Core 43 + department primaries, one catalog."""
    from .commands import catalog_entries
    return catalog_entries() + department_catalog_entries()


_BY_TOKEN: dict[str, str] = {}
for _e in DEPARTMENT_INTENTS:
    _BY_TOKEN[_e["name"]] = _e["name"]
    _BY_TOKEN[_e["verb"]] = _e["name"]
    for _alias in _e["aliases"]:
        _BY_TOKEN.setdefault(_alias, _e["name"])
_BY_NAME = {e["name"]: e for e in DEPARTMENT_INTENTS}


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
        ("decree", "📣 Decrees", "arena_decree", "list"),
        ("ticket", "🎫 Support ticket", "arena_ticket", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "vault_home": ("🏦 Vaults & bunker", (
        ("bunker", "🛡 Bunker", "arena_bunker", ""),
        ("safe", "🔐 Safe", "arena_safe", ""),
        ("offshore", "🌍 Offshore", "arena_offshore", ""),
        ("wire", "💸 Wire", "arena_wire", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "casino_home": ("🎰 Casino", (
        ("casino", "🎰 Casino floor", "arena_casino", ""),
        ("slots", "🎰 Slots", "arena_slots", ""),
        ("odds", "📊 Odds books", "arena_odds", ""),
        ("crash", "📈 Crash", "arena_crash", ""),
        ("forbes", "💰 Forbes", "arena_forbes", ""),
        ("kingmakers", "👑 Kingmakers", "arena_kingmakers", ""),
        ("marketnews", "📰 Market news", "arena_news", ""),
        ("dept_home", "⬅ Arena home", "arena_home", ""),
    )),
    "markets_home": ("📈 Markets+", (
        ("forbes", "💰 Forbes", "arena_forbes", ""),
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
    "arena_bunker": "vault_home", "arena_safe": "vault_home",
    "arena_offshore": "vault_home", "arena_wire": "vault_home",
    "arena_casino": "casino_home", "arena_slots": "casino_home",
    "arena_odds": "casino_home", "arena_crash": "casino_home",
    "arena_forbes": "markets_home", "arena_news": "markets_home",
    "arena_kingmakers": "markets_home",
    "arena_world": "world_home",
    "arena_register_world": "world_home",
    "arena_travel": "world_home", "arena_relocate": "world_home",
    "arena_passport2": "world_home", "arena_visa2": "world_home",
    "arena_pass": "world_home", "arena_titles": "world_home",
}
#: every department menu action id -> (command, preset args)
DEPARTMENT_ACTIONS: dict[str, tuple[str, str]] = {}
for _menu_id, (_title, _actions) in _MENUS.items():
    for _aid, _label, _cmd, _preset in _actions:
        DEPARTMENT_ACTIONS.setdefault(_aid, (_cmd, _preset))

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
            self.land = shared.land
            self.combat = shared.combat
            self.justice = shared.justice
            self.vaults = shared.vaults
            self.markets = shared.markets
            self.casino = shared.casino
            self.world = shared.world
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
            hooks = economy_hooks(economy)
            self.world = ov.get("world") or World(
                self.data_dir, debit=hooks["debit"],
                credit=hooks["credit"],
                balance=hooks["balance"])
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
        menu = Menu(id=menu_id, title=title or menu_id, body=body,
                    actions=[MenuAction(a["id"], a["label"],
                                        a["command"])
                             for a in actions[:10]])
        self._sessions[f"{tenant}|{member}"] = {
            "menu_id": menu_id, "title": menu.title,
            "actions": actions[:10],
            "expires_at": float(now) + _MENU_TTL_S}
        self._save_sessions()
        return {"menu": menu_id, "menu_actions": actions[:10],
                "numbered": render_numbered(menu),
                "whatsapp": render_whatsapp(menu),
                "telegram": render_telegram(menu)}

    def menu_session(self, tenant, member, *, now=None):
        session = self._sessions.get(f"{tenant}|{member}")
        if not session:
            return None
        if float(session.get("expires_at") or 0) <= \
                float(now if now is not None else time.time()):
            return None
        return session

    # ── dispatch ───────────────────────────────────────────────
    def dispatch(self, command, tenant, member, args=None, *,
                 role="member", op_id="", now=None):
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
                    op_id=op_id, now=moment)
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
            if receipt_key:
                self._op_receipts[receipt_key] = name
            # snapshot departments persist after every dispatch
            # (reads can create tenant state; exactly-once
            # receipts live in the snapshots)
            try:
                self._save_books(tenant)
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
        if menu_id:
            menu = self._open_menu(tenant, member, menu_id,
                                   body, now)
            result.update(menu)
            out["reply"] = menu["numbered"]
        return out

    def _dispatch_inner(self, name, tenant, member, argv, *,
                        role, op_id, now):
        dept = _BY_NAME[name]["department"]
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
            opened = self._open_menu(
                tenant, member,
                str(menu.get("menu_id") or "land_home"),
                reply, now, actions=actions,
                title=str(menu.get("title") or "🏗️ Land"))
            result.update(opened)
            reply = opened["numbered"] \
                if name in DEPARTMENT_MENU_KINDS else \
                reply + "\n\n" + opened["numbered"]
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
            "contracts": None, "troops": None,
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
                        "command": a.command, "args": "",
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
                        "command": a.command, "args": "",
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
        kw = {"now": now, "op_id": op_id}
        if sub in ("", "status"):
            result = self.quests.status(tenant, member, now=now)
            if not (result.get("quest") or result.get("starter")):
                result = self.quests.start_starter(
                    tenant, member, **kw)
        elif sub == "claim":
            result = self.quests.claim_step(tenant, member, **kw)
            if result.get("ok") is False and \
                    result.get("reason") in (
                        "no_claimable", "not_complete",
                        "nothing_to_claim"):
                result = self.quests.claim_bonus(
                    tenant, member, **kw)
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

    def _cmd_quickstart(self, tenant, member, argv, *, role,
                        op_id, now):
        result = self.careers.quickstart(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id, quest_book=self.quests)
        return self._wrap("🚀 Quickstart", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_register(self, tenant, member, argv, *, role,
                      op_id, now):
        result = self.careers.register(
            tenant, member, " ".join(argv), now=now,
            op_id=op_id)
        return self._wrap("🪪 Register", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_paycheck(self, tenant, member, argv, *, role,
                      op_id, now):
        sub = argv[0].lower() if argv else ""
        if sub == "claim":
            result = self.careers.claim_paycheck(
                tenant, member, now=now, op_id=op_id)
        elif sub in ("", "status"):
            result = self.careers.status(tenant, member)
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
                tenant, member)
        elif sub == "exam":
            if len(argv) > 1:
                result = self.careers.submit_exam(
                    tenant, member, argv[1:], now=now,
                    op_id=op_id)
            else:
                result = self.careers.start_exam(
                    tenant, member, now=now, op_id=op_id)
        elif sub in ("pass", "use_pass", "usepass"):
            result = self.careers.use_cap_pass(
                tenant, member, now=now, op_id=op_id)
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
            actor=member, role=role)
        return self._wrap("👋 Depart", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="quest_menu")

    def _cmd_return(self, tenant, member, argv, *, role, op_id,
                    now):
        result = self.careers.return_member(
            tenant, member, now=now, op_id=op_id)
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
        elif sub in ("", "ledger", "seats", "roster"):
            result = {
                "ok": True,
                "justice_council": self.justice.council_roster(
                    tenant, now=now),
                "six_flames": self.world.council(
                    tenant, now=now),
            }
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
        return self._wrap("🛡 Bunker", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="vault_home")

    def _cmd_safe(self, tenant, member, argv, *, role, op_id,
                  now):
        sub = argv[0].lower() if argv else ""
        if sub in ("", "status", "balances"):
            result = self.vaults.balances(tenant, member, now=now)
        elif sub == "statement":
            result = self.vaults.statement(
                tenant, member, role, now=now)
        elif sub in ("deposit", "withdraw") and len(argv) > 1:
            amount = _amount(argv[1])
            if amount is None:
                return self._usage("arena_safe")
            fn = self.vaults.safe_deposit \
                if sub == "deposit" else self.vaults.safe_withdraw
            result = fn(tenant, member, role, amount, now=now,
                        op_id=op_id)
        else:
            return self._usage("arena_safe")
        return self._wrap("🔐 Safe", result, tenant=tenant,
                          member=member, now=now,
                          menu_id="vault_home")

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
        elif sub in ("slots", "odds", "crash"):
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

    def _cmd_forbes(self, tenant, member, argv, *, role, op_id,
                    now):
        result = self.markets.lists(tenant, now=now)
        return self._wrap("💰 Forbes", result, tenant=tenant,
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
    def handle_menu_text(self, text, tenant, member, *,
                         role="member", op_id="", now=None):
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
                now=moment)
            if out is not None:
                if receipt_key:
                    self._op_receipts[receipt_key] = "menu"
                try:
                    self._save_books(tenant)
                except Exception:  # noqa: BLE001
                    pass
            return out

    def _handle_menu_inner(self, raw, tenant, member, *, role,
                           op_id, now):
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
        for prefix, menu_id in (("justice:", "justice_home"),
                                ("vault:", "vault_home")):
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
        # the action tail names the leaf
        action_id = ""
        if raw.startswith("ix:"):
            parts = raw.split(":")
            if len(parts) == 3:
                action_id = parts[2]
        elif raw.startswith("arena:"):
            action_id = raw.split(":", 1)[1].strip()
        elif raw.startswith("land:"):
            action_id = raw.split(":", 1)[1].strip()
        session = self.menu_session(tenant, member, now=now)
        if action_id:
            if session:
                for action in session.get("actions") or []:
                    if action["id"] == action_id:
                        return self._run_action(
                            action, tenant, member, role=role,
                            op_id=op_id, now=now)
            # no live session: a known department action still
            # dispatches its leaf (button minted by a menu this
            # process rendered); unknown ids are not ours
            cmd = DEPARTMENT_ACTIONS.get(action_id)
            if cmd is not None:
                return self.dispatch(
                    cmd[0], tenant, member,
                    cmd[1].split() if cmd[1] else [],
                    role=role, op_id=op_id, now=now)
            if action_id.startswith("land_"):
                return self._land_action(
                    action_id, tenant, member, role=role,
                    op_id=op_id, now=now)
            if action_id.startswith("combat_"):
                return self._combat_action(
                    action_id, tenant, member, op_id=op_id,
                    now=now)
            return None
        if session:
            actions = session.get("actions") or []
            picked = None
            if raw.isdigit():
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
                    op_id=op_id, now=now)
        return None

    def _run_action(self, action, tenant, member, *, role,
                    op_id, now):
        handler = action.get("handler") or "command"
        if handler == "land_action":
            return self._land_action(
                action["id"], tenant, member, role=role,
                op_id=op_id, now=now)
        if handler == "combat_action":
            return self._combat_action(
                action["id"], tenant, member, op_id=op_id,
                now=now)
        command = str(action.get("command") or "")
        args = str(action.get("args") or "").split()
        if command in DEPARTMENT_KINDS:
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
            opened = self._open_menu(
                tenant, member,
                str(menu.get("menu_id") or "land_home"),
                reply, now, actions=actions,
                title=str(menu.get("title") or "🏗️ Land"))
            result.update(opened)
            reply = (reply + "\n\n" + opened["numbered"]) \
                if reply else opened["numbered"]
        if not reply.strip():
            reply = _humanize("🏗️ Land", result)
        return {"ok": bool(out.get("ok")),
                "command": out.get("command") or "arena_land",
                "result": result, "reply": reply,
                "notify": list(out.get("notify") or [])}

    def _combat_action(self, action_id, tenant, member, *,
                       op_id, now):
        result = dict(dispatch_combat(
            self.combat, tenant, member, action_id, [],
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
                        "command": a.command, "args": "",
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
