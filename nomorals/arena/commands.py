"""Command catalog surface: all 61 arena intents, dispatched.

Wave 27 (builder A).  Wave 26 declared ``menus.COMMAND_INTENTS``
(43) and left wiring to an integrator who owns the shared
registries (control catalog, WA routes, parity).  Editing those
shared files from the arena department would collide with every
other builder, so this module is the complete arena-owned
surface the integrator plugs in with ONE route:

* :func:`catalog_entries` — the 43 intents as catalog data
  (name, verb, aliases, args, arity, phase, menu, usage,
  example, admin/mutating flags), shaped to drop into a command
  catalog / help / parity table without translation.
* :func:`resolve_command` / :func:`parse_command_text` — resolve
  ``/arena_checkin``, ``arena checkin``, a bare verb, or an alias
  to an intent.  Primary names are all ``arena_*`` (collision-
  free); aliases are suggestions the integrator must check
  against the live catalog before registering bare (``menu``,
  ``wallet``, ``arena`` itself are taken elsewhere — see docs).
* :func:`dispatch` — execute any of the 43 against the engine
  with real argument parsing: amounts (``1.5k``, ``all``),
  fuzzy bottle/asset/property/region/destination matching,
  implicit ids (open heist lobby, live party, member's board
  game, latest referendum — members are never asked for an id
  they were not shown), config patch parsing, referendum law
  parsing.  Returns ``{ok, command, result, reply, notify}``;
  ``reply`` is a ready-to-send text, ``result`` the engine dict,
  ``notify`` the exactly-once intents to deliver.
* :func:`dispatch_menu_reply` — button payload / bare number /
  label through the member's live menu session, then straight
  into :func:`dispatch` for leaf actions (menu-to-menu actions
  return the next menu render).  This closes the wave-26 gap
  where ``handle_menu_reply`` returned an intent nobody ran.
* :func:`help_text` — grouped help for every intent.

Idempotency: pass the platform message id as ``op_id`` and a
redelivered command replays the original result, moving nothing
twice (engine receipts).  No network; fake transport in tests.
"""
from __future__ import annotations

import json
import re
import shlex
from typing import Any, Iterable

from .config import ASSETS, BOTTLES, HEIST_ROLES, HEIST_TARGETS, JOB_LADDER, PROPERTIES
from .festival import (
    FESTIVAL_COMMAND_INTENTS,
    design_audit,
    generate_festival_month,
    generate_world_map,
    world_chronicle,
)
from .fun import (
    FUN_COMMAND_INTENTS,
    ArenaFunEngine,
    daily_delight_packet,
    grade_minigame,
    minigame_card,
    streak_celebration,
    streak_progress,
)
from .fun_deeper import (
    DEEPER_COMMAND_INTENTS,
    CoopQuest,
    font_specimen,
    generate_coop_quest,
    generate_duel,
    generate_season,
)
from .menus import COMMAND_INTENTS, MENUS
from .snapshots import SnapshotStore
from .today import (
    LIVING_DAY_COMMAND_INTENTS,
    ClaimLedger,
    generate_journey,
    living_day_packet,
    poster_packet,
)

#: Wave 36/37/38/39 fun intents join the catalog (integrator
#: wiring): 43 living-world + 6 fun + 4 deeper + 4 festival
#: + 4 living-day = 61 dispatched intents (the leveraged
#: BTC desk rides arena_markets desk args, no new primary).
ALL_INTENTS = tuple(COMMAND_INTENTS) + tuple(FUN_COMMAND_INTENTS) \
    + tuple(DEEPER_COMMAND_INTENTS) \
    + tuple(FESTIVAL_COMMAND_INTENTS) \
    + tuple(LIVING_DAY_COMMAND_INTENTS)

__all__ = [
    "catalog_entries", "resolve_command", "parse_command_text",
    "dispatch", "dispatch_menu_reply", "help_text",
    "parse_amount", "HANDLERS",
]

_ADMIN = {"arena_config"}
_READ_ONLY = {
    "arena_wallet", "arena_jobs", "arena_markets",
    "arena_portfolio", "arena_season", "arena_offices",
    "arena_tax", "arena_streak", "arena_theme", "arena_fonts",
    "arena_season_arc", "arena_festival", "arena_chronicle",
    "arena_world_map", "arena_design_audit",
    "arena_today", "arena_journey", "arena_poster",
}
# menu-opening intents (also mutating: they set the menu session)
_MENU_FOR = {
    "arena_home": "home", "arena_night": "night_menu",
    "arena_heist": "heist_menu", "arena_gov": "gov_menu",
}


def _verb(name: str) -> str:
    return name[len("arena_"):] if name.startswith("arena_") \
        else name


def _arity(args: str) -> tuple[int, int | None]:
    text = str(args or "").strip()
    if not text:
        return (0, 0)
    required = len(re.findall(r"<[^>]+>", text))
    optional = len(re.findall(r"\[[^\]]+\]", text))
    if "|" in text and required == 0:
        optional = max(optional, 1)
    return (required, None if optional else required)


def catalog_entries() -> list[dict[str, Any]]:
    """All 61 intents as integrator-ready catalog data."""
    entries = []
    for intent in ALL_INTENTS:
        name = intent["name"]
        verb = _verb(name)
        entries.append({
            "name": name, "verb": verb,
            "aliases": list(intent.get("aliases") or []),
            "args": intent.get("args") or "",
            "arity": _arity(intent.get("args") or ""),
            "phase": intent.get("phase") or "any",
            "menu": intent.get("menu"),
            "blurb": intent.get("blurb") or "",
            "usage": f"/{name} {intent.get('args') or ''}".strip(),
            "verb_usage": f"/arena {verb} "
                          f"{intent.get('args') or ''}".strip(),
            "example": f"/arena {verb}",
            "handler": "nomorals.arena.commands.dispatch",
            "scope": "group",
            "admin_only": name in _ADMIN,
            "mutating": name not in _READ_ONLY,
            "department": "arena",
        })
    return entries


_BY_NAME = {e["name"]: e for e in catalog_entries()}
_BY_TOKEN: dict[str, str] = {}
for _entry in catalog_entries():
    _BY_TOKEN[_entry["name"]] = _entry["name"]
    _BY_TOKEN[_entry["verb"]] = _entry["name"]
    for _alias in _entry["aliases"]:
        # first claim wins; collisions are the integrator's to
        # adjudicate against the live catalog (documented)
        _BY_TOKEN.setdefault(_alias, _entry["name"])
# Wave-50 naming: pre-rename board command names/verbs stay
# resolvable as hidden aliases — never catalogued or in help.
for _legacy, _canonical in (
        ("arena_monopoly", "arena_board"),
        ("arena_monopoly_join", "arena_board_join"),
        ("arena_monopoly_roll", "arena_board_roll"),
        ("arena_monopoly_buy", "arena_board_buy"),
        ("monopoly", "arena_board"),
        ("monopoly_join", "arena_board_join"),
        ("monopoly_roll", "arena_board_roll"),
        ("monopoly_buy", "arena_board_buy")):
    _BY_TOKEN.setdefault(_legacy, _canonical)


#: Wave-281 plain words: what a member actually says
#: ("crypto", "fx", "stocks") with the desk argument implied.
#: Hidden resolution only — never catalogued, no new primary.
_PLAIN_WORDS = {
    # Devon Board build door: "board_build [street]" and the
    # pre-rename spelling ride arena_board's build verb.
    "board_build": ("arena_board", ("build",)),
    "monopoly_build": ("arena_board", ("build",)),
    "arena_board_build": ("arena_board", ("build",)),
    "arena_monopoly_build": ("arena_board", ("build",)),
    "crypto": ("arena_markets", ("crypto",)),
    "stocks": ("arena_markets", ("stocks",)),
    "stock": ("arena_markets", ("stocks",)),
    "fx": ("arena_markets", ("forex",)),
    "forex": ("arena_markets", ("forex",)),
    "treasury": ("arena_wallet", ()),
    "networth": ("arena_wallet", ()),
}


def resolve_command(token: Any) -> dict[str, Any] | None:
    """Resolve a command token (``/arena_checkin``, ``checkin``,
    ``daily2``) to its catalog entry, or None."""
    raw = str(token or "").strip().lower().lstrip("/")
    raw = raw.split("@")[0]  # telegram /cmd@botname
    name = _BY_TOKEN.get(raw)
    return dict(_BY_NAME[name]) if name else None


def _plain_btc(head: str, rest: list[str]
               ) -> tuple[str, list[str]] | None:
    """Plain leveraged-BTC forms, as members actually say
    them: ``long BTC 500 10x``, ``short 500 BTC 10x``,
    ``close BTC 50%``, ``close long BTC``, ``btc positions``.
    Hidden resolution onto the declared desk intents."""
    tokens = [str(t) for t in rest]
    low = [t.lower() for t in tokens]
    stripped = [t for t, l in zip(tokens, low)
                if l not in ("btc", "bitcoin")]
    if head in ("long", "short"):
        return ("arena_markets", ["btc", head] + stripped)
    if head == "close" and (
            any(l in ("btc", "bitcoin", "long", "short", "all")
                or l.startswith("btc-") or l.endswith("%")
                for l in low)):
        return ("arena_markets", ["btc", "close"] + stripped)
    if head == "btc":
        if low and low[0] in ("long", "short"):
            return ("arena_markets",
                    ["btc", low[0]] +
                    [t for t, l in zip(tokens[1:], low[1:])
                     if l not in ("btc", "bitcoin")])
        if low and low[0] == "close":
            return ("arena_markets", ["btc", "close"] + tokens[1:])
        return ("arena_markets", ["btc"] + tokens)
    return None


def parse_command_text(text: Any) -> dict[str, Any] | None:
    """Parse ``/arena checkin``, ``/arena_checkin``, ``checkin``
    style text into ``{command, args}``; None if not arena."""
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        parts = shlex.split(raw)
    except ValueError:
        parts = raw.split()
    if not parts:
        return None
    head = parts[0].lower().lstrip("/").split("@")[0]
    plain_btc = _plain_btc(head, parts[1:])
    if plain_btc is not None:
        entry = resolve_command(plain_btc[0])
        if entry:
            return {"command": entry["name"],
                    "args": plain_btc[1], "entry": entry}
    if head == "arena" and len(parts) > 1:
        entry = resolve_command(parts[1])
        if entry:
            return {"command": entry["name"], "args": parts[2:],
                    "entry": entry}
        return None
    entry = resolve_command(head)
    if entry and (head.startswith("arena_")
                  or head == entry["verb"]
                  or head in entry["aliases"]):
        return {"command": entry["name"], "args": parts[1:],
                "entry": entry}
    plain = _PLAIN_WORDS.get(head)
    if plain is not None:
        entry = resolve_command(plain[0])
        if entry:
            return {"command": entry["name"],
                    "args": list(plain[1]) + parts[1:],
                    "entry": entry}
    return None


def parse_amount(raw: Any, *, all_value: int | None = None
                 ) -> int | None:
    """``500`` / ``1,500`` / ``1.5k`` / ``2m`` / ``all`` -> int."""
    text = str(raw or "").strip().lower().replace(",", "")
    if text in ("all", "max", "everything"):
        return all_value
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


def _fuzzy(raw: str, options: Iterable[dict[str, Any]],
           key: str = "id") -> dict[str, Any] | None:
    needle = re.sub(r"[^a-z0-9]", "", str(raw or "").lower())
    if not needle:
        return None
    for option in options:
        for field in (option.get(key), option.get("name")):
            if field and re.sub(r"[^a-z0-9]", "",
                                str(field).lower()) == needle:
                return option
    for option in options:
        for field in (option.get(key), option.get("name")):
            if field and needle in re.sub(
                    r"[^a-z0-9]", "", str(field).lower()):
                return option
    return None


def _usage_error(entry: dict[str, Any], detail: str
                 ) -> dict[str, Any]:
    return {"ok": False, "reason": "usage", "detail": detail,
            "usage": entry["verb_usage"]}


# ── dispatch ────────────────────────────────────────────────────

def dispatch(arena: Any, tenant: str, member: str,
             command: str, args: Iterable[Any] = (), *,
             role: str = "member", now: float | None = None,
             op_id: str = "", rng: Any = None) -> dict[str, Any]:
    """Execute one of the 61 arena commands against the engine."""
    entry = resolve_command(command)
    plain_args: list[str] = []
    if entry is None:
        # Plain-word doors with an implied argument (board
        # build) dispatch onto their declared primary.
        plain = _PLAIN_WORDS.get(
            str(command or "").strip().lower().lstrip("/"))
        if plain is not None:
            entry = resolve_command(plain[0])
            plain_args = list(plain[1])
    if entry is None:
        return {"ok": False, "command": str(command),
                "reason": "unknown_command",
                "reply": f"Unknown arena command: {command}. "
                         f"Try /arena home.",
                "result": {"ok": False,
                           "reason": "unknown_command"},
                "notify": []}
    name = entry["name"]
    argv = plain_args + [str(a) for a in (args or ())]
    handler = HANDLERS[name]
    try:
        result = handler(arena, tenant, member, argv,
                         role=role, now=now, op_id=op_id, rng=rng,
                         entry=entry)
    except Exception as exc:  # noqa: BLE001 - surface, never crash chat
        result = {"ok": False, "reason": "arena_error",
                  "detail": f"{type(exc).__name__}: {exc}"}
    if not isinstance(result, dict):
        result = {"ok": False, "reason": "bad_result"}
    return {"ok": bool(result.get("ok")), "command": name,
            "verb": entry["verb"], "result": result,
            "reply": _reply(entry, result),
            "notify": list(result.get("notify") or [])}


def dispatch_menu_reply(arena: Any, tenant: str, member: str,
                        text: str, *, role: str = "member",
                        now: float | None = None,
                        op_id: str = "",
                        rng: Any = None) -> dict[str, Any]:
    """Button/number/label reply -> next menu or leaf dispatch."""
    opened = arena.handle_menu_reply(tenant, member, text,
                                     now=now, op_id=op_id)
    if not opened.get("ok"):
        return {"ok": False, "command": None, "result": opened,
                "reply": _reply(None, opened), "notify": []}
    if opened.get("opened_menu"):
        # Submenu open, or a pagination nav walk re-rendering
        # the same menu's next/previous page (menu_page set):
        # either way the render is the reply, no leaf runs.
        if opened["opened_menu"] == "crypto_desk":
            # Wallet/markets crypto tap now opens the desk menu
            # (buttons); keep the spot desk's filtered assets in
            # the result too, so existing consumers of the old
            # leaf reply keep working beside the buttons.
            desk = arena.markets(tenant, "crypto", now=now)
            if desk.get("ok"):
                opened = {**opened,
                          "assets": desk.get("assets") or [],
                          "market": desk.get("market")
                          or "crypto",
                          "btc_desk": desk.get("btc_desk")}
        return {"ok": True, "command": None,
                "opened_menu": opened["opened_menu"],
                "menu_page": opened.get("menu_page"),
                "result": opened,
                "reply": opened.get("numbered") or "",
                "notify": []}
    if opened.get("opened_page"):
        # pagination nav: page numbered reply, never a
        # delegated menu_page command, no quest explore feed
        return {"ok": True, "command": None,
                "opened_page": opened["opened_page"],
                "menu_page": opened.get(
                    "menu_page", opened["opened_page"]),
                "result": opened,
                "reply": opened.get("numbered") or "",
                "notify": []}
    command = opened.get("command")
    if command == "menu_page":
        return {"ok": False, "command": None,
                "result": opened,
                "reply": "That menu action is navigation, "
                         "not a command.",
                "notify": []}
    if not command:
        return {"ok": False, "command": None, "result": opened,
                "reply": "That menu action has no command.",
                "notify": []}
    if command not in _BY_NAME:
        # Wave 55: home Play/World doors name department
        # primaries (carnival/guild/saga/land/Rich List/…).
        # The core catalog does not own them — delegate to the
        # binding, which dispatches the department leaf for
        # real instead of answering "unknown arena command".
        return {"ok": True, "command": command,
                "action": opened.get("action"),
                "delegate": True,
                "result": {**opened, "delegate": True,
                           "core_command": command},
                "reply": "", "notify": []}
    # leaf action: distinct op_id so the menu receipt and the
    # command receipt never collide on redelivery
    leaf_op = f"{op_id}:leaf" if op_id else ""
    out = dispatch(arena, tenant, member, command,
                   tuple(opened.get("args") or ()),
                   role=role, now=now, op_id=leaf_op, rng=rng)
    out["action"] = opened.get("action")
    return out


def _reply(entry: dict[str, Any] | None,
           result: dict[str, Any]) -> str:
    # Wave 281: an explicit reply_text (Treasury Card text +
    # its numbered quick actions) outranks the bare numbered
    # menu render it already contains.
    if result.get("reply_text"):
        return str(result["reply_text"])
    if result.get("numbered"):
        return str(result["numbered"])
    if not result.get("ok"):
        reason = str(result.get("reason") or "refused")
        detail = result.get("detail")
        usage = result.get("usage") or \
            (entry or {}).get("verb_usage")
        text = f"⚠️ {reason.replace('_', ' ')}"
        if detail:
            text += f" — {detail}"
        if usage and reason in ("usage", "unknown_command"):
            text += f"\nUsage: {usage}"
        return text
    lines: list[str] = []
    display = result.get("display") or {}
    if display:
        lines.append("👛 wallet {wallet} (clean {clean}, "
                     "dirty {dirty}) · bank {bank}".format(
                         **{k: display.get(k, "?") for k in
                            ("wallet", "clean", "dirty", "bank")}))
        if result.get("heat") is not None:
            lines.append(f"{result.get('heat_name', 'heat')}: "
                         f"{float(result['heat']):.0f}% · raid "
                         f"odds {result.get('raid_odds_pct', 0)}%")
    for key, label in (
            ("streak", "🔥 streak"), ("reward", "reward"),
            ("pay", "pay"), ("amount", "amount"),
            ("balance", "balance"), ("interest", "interest"),
            ("laundered", "laundered"), ("fee", "fee"),
            ("prestige", "prestige"), ("loot", "loot"),
            ("game_id", "🎲 game"), ("heist_id", "🦹 heist"),
            ("party_id", "🎉 party"), ("job", "job"),
            ("asset", "asset"), ("units", "units"),
            ("price", "price"), ("cost", "cost")):
        if key in result and result[key] not in (None, "", {}):
            value = result[key]
            if isinstance(value, dict):
                value = value.get("title") or value.get("id") \
                    or value
            lines.append(f"{label}: {value}")
    if result.get("assets"):
        lines.append("📈 " + " · ".join(
            f"{a.get('id')} {a.get('price')}"
            for a in result["assets"]))
    if result.get("offices"):
        lines.append("🏛 " + " · ".join(
            f"{o.get('title')}: {o.get('holder') or 'vacant'}"
            for o in result["offices"]))
    if result.get("leaderboard"):
        lines.append("🏆 " + " · ".join(
            f"{row.get('member')} {row.get('score')}"
            for row in result["leaderboard"][:5]
            if isinstance(row, dict)))
    ladder = result.get("ladder") or result.get("jobs")
    if ladder:
        lines.append("💼 " + " · ".join(
            f"{j.get('title')} ({j.get('pay')})"
            + ("" if j.get("unlocked", True) else " 🔒")
            for j in ladder if isinstance(j, dict)))
    if result.get("tax_rate_pct") is not None and not lines:
        lines.append(f"🧾 tax rate: {result['tax_rate_pct']}%")
    if result.get("citizen"):
        lines.append(f"🪪 citizen of "
                     f"{result['citizen'].get('region')}")
    if result.get("passport"):
        lines.append("🛂 passport "
                     f"{result['passport'].get('number', 'valid')}")
    if result.get("visa"):
        lines.append("🛂 visa: "
                     f"{result['visa'].get('destination')}")
    if result.get("referendum"):
        ref = result["referendum"]
        lines.append(f"🗳 referendum {ref.get('id') if isinstance(ref, dict) else ref}")
    if result.get("config") and not lines:
        cfg = result["config"]
        lines.append(f"⚙️ {cfg.get('timezone')} · "
                     f"day {cfg.get('day_window')} · "
                     f"night {cfg.get('night_window')} · "
                     f"preset {cfg.get('preset') or 'none'}")
    if not lines:
        lines.append("✅ done")
    return "\n".join(lines)


# ── handlers (one per intent; HANDLERS proves 61/61) ───────────

def _menu(menu_id: str):
    def handler(arena, tenant, member, argv, **kw):
        return arena.open_menu(tenant, member, menu_id,
                               now=kw["now"], op_id=kw["op_id"])
    return handler


def _simple(method: str, **extra: Any):
    def handler(arena, tenant, member, argv, **kw):
        call = getattr(arena, method)
        kwargs = {"now": kw["now"]}
        if "op_id" in extra or extra.get("mutating", True):
            kwargs["op_id"] = kw["op_id"]
        if extra.get("rng"):
            kwargs["rng"] = kw["rng"]
        if extra.get("tenant_only"):
            return call(tenant, **{k: v for k, v in kwargs.items()
                                   if k == "now"})
        return call(tenant, member, **kwargs)
    return handler


def _amount_command(method: str, all_key: str):
    def handler(arena, tenant, member, argv, **kw):
        if not argv:
            return _usage_error(kw["entry"], "amount required")
        all_value = None
        if argv[0].lower() in ("all", "max", "everything"):
            wallet = arena.wallet(tenant, member, now=kw["now"])
            all_value = int(wallet.get(all_key) or 0)
            if all_value <= 0:
                return {"ok": False, "reason": "nothing_to_move",
                        all_key: 0}
        amount = parse_amount(argv[0], all_value=all_value)
        if amount is None:
            return _usage_error(kw["entry"],
                                f"bad amount: {argv[0]}")
        return getattr(arena, method)(
            tenant, member, amount, now=kw["now"],
            op_id=kw["op_id"])
    return handler


def _work(arena, tenant, member, argv, **kw):
    job_id = ""
    if argv:
        job = _fuzzy(" ".join(argv), JOB_LADDER)
        if job is None:
            return {"ok": False, "reason": "unknown_job",
                    "jobs": [j["id"] for j in JOB_LADDER]}
        job_id = job["id"]
    return arena.work(tenant, member, job_id, now=kw["now"],
                      op_id=kw["op_id"])


def _bottle(arena, tenant, member, argv, **kw):
    bottle = _fuzzy(" ".join(argv), BOTTLES) if argv \
        else BOTTLES[0]
    if bottle is None:
        return {"ok": False, "reason": "unknown_bottle",
                "bottles": [b["id"] for b in BOTTLES]}
    return arena.buy_bottle(tenant, member, bottle["id"],
                            now=kw["now"], op_id=kw["op_id"])


def _party(arena, tenant, member, argv, **kw):
    verb = argv[0].lower() if argv else ""
    if verb == "host":
        return arena.host_party(tenant, member, now=kw["now"],
                                op_id=kw["op_id"])
    party_id = argv[1] if verb == "join" and len(argv) > 1 \
        else (argv[0] if verb.startswith("party-") else None)
    if verb == "join" or party_id:
        if not party_id:
            party_id = arena.open_lobbies(
                tenant, member, now=kw["now"]).get("party_id")
        if not party_id:
            return {"ok": False, "reason": "no_live_party",
                    "detail": "host one: /arena party host"}
        return arena.join_party(tenant, member, party_id,
                                now=kw["now"], op_id=kw["op_id"])
    # bare /arena party: join the live party, else host
    live = arena.open_lobbies(tenant, member,
                              now=kw["now"]).get("party_id")
    if live:
        return arena.join_party(tenant, member, live,
                                now=kw["now"], op_id=kw["op_id"])
    return arena.host_party(tenant, member, now=kw["now"],
                            op_id=kw["op_id"])


def _spray(arena, tenant, member, argv, **kw):
    if not argv:
        return _usage_error(kw["entry"], "amount required")
    amount = parse_amount(argv[0])
    if amount is None:
        return _usage_error(kw["entry"], f"bad amount: {argv[0]}")
    return arena.spray(tenant, member, amount, now=kw["now"],
                       op_id=kw["op_id"])


def _heist_start(arena, tenant, member, argv, **kw):
    target = _fuzzy(argv[0], HEIST_TARGETS) if argv \
        else HEIST_TARGETS[0]
    if target is None:
        return {"ok": False, "reason": "unknown_target",
                "targets": [t["id"] for t in HEIST_TARGETS]}
    role = argv[1].lower() if len(argv) > 1 else "leader"
    if role not in HEIST_ROLES:
        return {"ok": False, "reason": "unknown_role",
                "roles": sorted(HEIST_ROLES)}
    return arena.heist_start(tenant, member, target["id"], role,
                             now=kw["now"], op_id=kw["op_id"])


def _heist_join(arena, tenant, member, argv, **kw):
    role = "lookout"
    heist_id = None
    for token in argv:
        if token.lower() in HEIST_ROLES:
            role = token.lower()
        elif token.startswith("heist-"):
            heist_id = token
    if not heist_id:
        heist_id = arena.open_lobbies(
            tenant, member, now=kw["now"]).get("heist_id")
    if not heist_id:
        return {"ok": False, "reason": "no_open_heist",
                "detail": "start one: /arena heist_start "
                          "<target>"}
    return arena.heist_join(tenant, member, heist_id, role,
                            now=kw["now"], op_id=kw["op_id"])


def _heist_go(arena, tenant, member, argv, **kw):
    heist_id = next((t for t in argv if t.startswith("heist-")),
                    None) or arena.open_lobbies(
                        tenant, member, now=kw["now"]
                    ).get("heist_id")
    if not heist_id:
        return {"ok": False, "reason": "no_open_heist"}
    return arena.heist_go(tenant, member, heist_id, rng=kw["rng"],
                          now=kw["now"], op_id=kw["op_id"])


def _target_command(method: str):
    def handler(arena, tenant, member, argv, **kw):
        if not argv:
            return _usage_error(kw["entry"], "member required")
        target = argv[0].lstrip("@")
        return getattr(arena, method)(
            tenant, member, target, rng=kw["rng"], now=kw["now"],
            op_id=kw["op_id"])
    return handler


def _asset_command(method: str):
    def handler(arena, tenant, member, argv, **kw):
        if len(argv) < 2:
            return _usage_error(kw["entry"],
                                "<asset> <units> required")
        asset = _fuzzy(argv[0], ASSETS)
        if asset is None:
            return {"ok": False, "reason": "unknown_asset",
                    "assets": [a["id"] for a in ASSETS]}
        try:
            units = float(argv[1].replace(",", ""))
        except ValueError:
            return _usage_error(kw["entry"],
                                f"bad units: {argv[1]}")
        return getattr(arena, method)(
            tenant, member, asset["id"], units, now=kw["now"],
            op_id=kw["op_id"])
    return handler


def _property(arena, tenant, member, argv, **kw):
    verb = argv[0].lower() if argv else ""
    if verb == "buy":
        tier = _fuzzy(argv[1], PROPERTIES) if len(argv) > 1 \
            else PROPERTIES[0]
        if tier is None:
            return {"ok": False, "reason": "unknown_property",
                    "properties": [p["id"] for p in PROPERTIES]}
        return arena.buy_property(tenant, member, tier["id"],
                                  now=kw["now"],
                                  op_id=kw["op_id"])
    if verb == "sell":
        if len(argv) < 2:
            return _usage_error(kw["entry"], "sell <id> required")
        return arena.sell_property(tenant, member, argv[1],
                                   now=kw["now"],
                                   op_id=kw["op_id"])
    portfolio = arena.portfolio(tenant, member, now=kw["now"])
    return {**portfolio,
            "property_tiers": [dict(p) for p in PROPERTIES]}


def _season(arena, tenant, member, argv, **kw):
    board = arena.leaderboard(tenant, now=kw["now"])
    status = arena.status(tenant, member, now=kw["now"])
    return {**board, "season": status.get("season"),
            "season_score": status.get("season_score")}


def _citizen(arena, tenant, member, argv, **kw):
    region = " ".join(argv)
    if not region:
        regions = arena.open_lobbies(
            tenant, member, now=kw["now"]).get("regions") or []
        if not regions:
            return _usage_error(kw["entry"], "region required")
        region = regions[0]
    return arena.register_citizen(tenant, member, region,
                                  now=kw["now"],
                                  op_id=kw["op_id"])


def _nominate(arena, tenant, member, argv, **kw):
    office = " ".join(argv).strip().lower() or "president"
    return arena.nominate(tenant, member, office, now=kw["now"],
                          op_id=kw["op_id"])


def _vote(arena, tenant, member, argv, **kw):
    if len(argv) < 2:
        return _usage_error(kw["entry"],
                            "<office> <candidate> required")
    office, candidate = argv[0].lower(), argv[1].lstrip("@")
    return arena.vote(tenant, member, office, candidate,
                      now=kw["now"], op_id=kw["op_id"])


_LAW_VALUE_KEYS = {
    "tax_rate": "rate_pct", "tax_holiday": "days",
    "launder_fee": "fee_pct", "interest_rate": "rate_pct",
    "work_pay_mult": "mult",
}


def _referendum(arena, tenant, member, argv, **kw):
    verb = argv[0].lower() if argv else ""
    if verb == "propose":
        if len(argv) < 3:
            return _usage_error(
                kw["entry"],
                "propose <law> <value> (tax_rate, tax_holiday, "
                "launder_fee, interest_rate, work_pay_mult, "
                "club_hours HH:MM-HH:MM, daily_cap <cat> <cap>, "
                "recall <office>)")
        kind = argv[1].lower()
        if kind == "club_hours":
            match = re.match(r"^(\d{1,2}:\d{2})-(\d{1,2}:\d{2})$",
                             argv[2])
            if not match:
                return _usage_error(kw["entry"],
                                    "club_hours HH:MM-HH:MM")
            params = {"start": match.group(1),
                      "end": match.group(2)}
        elif kind == "daily_cap":
            if len(argv) < 4:
                return _usage_error(kw["entry"],
                                    "daily_cap <category> <cap>")
            cap = None if argv[3].lower() in ("none", "unlimited") \
                else parse_amount(argv[3])
            params = {"category": argv[2], "cap": cap}
        elif kind == "recall":
            params = {"office": argv[2].lower()}
        elif kind in _LAW_VALUE_KEYS:
            try:
                value = float(argv[2])
            except ValueError:
                return _usage_error(kw["entry"],
                                    f"bad value: {argv[2]}")
            params = {_LAW_VALUE_KEYS[kind]: value}
        else:
            return {"ok": False, "reason": "unknown_law",
                    "kind": kind}
        return arena.propose_referendum(
            tenant, member, kind, params, now=kw["now"],
            op_id=kw["op_id"])
    if verb == "vote":
        tokens = [t.lower() for t in argv[1:]]
        yes = next((t in ("yes", "y", "true") for t in tokens
                    if t in ("yes", "no", "y", "n", "true",
                             "false")), None)
        if yes is None:
            return _usage_error(kw["entry"], "vote yes|no [id]")
        ref_id = next((t for t in argv[1:]
                       if t.startswith("ref-")), None) \
            or arena.open_lobbies(tenant, member,
                                  now=kw["now"]
                                  ).get("referendum_id")
        if not ref_id:
            return {"ok": False, "reason": "no_open_referendum"}
        return arena.referendum_vote(
            tenant, member, ref_id, yes, now=kw["now"],
            op_id=kw["op_id"])
    if verb == "close":
        ref_id = next((t for t in argv[1:]
                       if t.startswith("ref-")), None) \
            or arena.open_lobbies(tenant, member,
                                  now=kw["now"]
                                  ).get("referendum_id")
        if not ref_id:
            return {"ok": False, "reason": "no_open_referendum"}
        return arena.close_referendum(tenant, ref_id,
                                      now=kw["now"],
                                      op_id=kw["op_id"])
    offices = arena.offices(tenant, now=kw["now"])
    return {**offices,
            "referendum_id": arena.open_lobbies(
                tenant, member, now=kw["now"]
            ).get("referendum_id")}


def _tax(arena, tenant, member, argv, **kw):
    offices = arena.offices(tenant, now=kw["now"])
    status = arena.status(tenant, member, now=kw["now"])
    return {"ok": True,
            "tax_rate_pct": status.get("tax_rate_pct"),
            "base_tax_rate_pct": offices.get("tax_rate_pct"),
            "tax_holiday_until": offices.get("tax_holiday_until"),
            "laws": offices.get("laws")}


def _passport(arena, tenant, member, argv, **kw):
    if argv and argv[0].lower() == "menu":
        return arena.open_menu(tenant, member, "passport_menu",
                               now=kw["now"], op_id=kw["op_id"])
    return arena.apply_passport(tenant, member, now=kw["now"],
                                op_id=kw["op_id"])


def _visa(arena, tenant, member, argv, **kw):
    destination = " ".join(argv)
    if not destination:
        destinations = arena.open_lobbies(
            tenant, member, now=kw["now"]).get("destinations") \
            or []
        if not destinations:
            return _usage_error(kw["entry"],
                                "destination required")
        destination = destinations[0]
    return arena.apply_visa(tenant, member, destination,
                            now=kw["now"], op_id=kw["op_id"])


def _board(arena, tenant, member, argv, **kw):
    verb = argv[0].lower() if argv else ""
    if verb in ("create", "new"):
        return arena.board_create(tenant, member,
                                     now=kw["now"],
                                     op_id=kw["op_id"])
    game_id = next((t for t in argv if t.startswith("mono-")),
                   None) or arena.open_lobbies(
                       tenant, member, now=kw["now"]
                   ).get("game_id")
    if verb == "start":
        if not game_id:
            return {"ok": False, "reason": "no_game",
                    "detail": "create one: /arena board"}
        return arena.board_start(tenant, member, game_id,
                                    now=kw["now"],
                                    op_id=kw["op_id"])
    if verb == "build":
        # Devon Board build door: "board build [street]" —
        # no street = cheapest buildable in a complete set
        # (the button tap); a name/index picks that street.
        if not game_id:
            return {"ok": False, "reason": "no_game",
                    "detail": "create one: /arena board"}
        street = " ".join(
            t for t in argv[1:] if not t.startswith("mono-")
        ).strip() or None
        return arena.board_build(tenant, member, game_id,
                                    street, now=kw["now"],
                                    op_id=kw["op_id"])
    if verb in ("state", "board") or (not verb and game_id):
        return arena.board_state(tenant, game_id,
                                    now=kw["now"])
    return arena.board_create(tenant, member, now=kw["now"],
                                 op_id=kw["op_id"])


def _board_join(arena, tenant, member, argv, **kw):
    game_id = next((t for t in argv if t.startswith("mono-")),
                   None)
    if not game_id:
        # join the newest lobby even if not yet a player
        lobbies = arena.open_lobbies(tenant, "", now=kw["now"])
        game_id = lobbies.get("game_id")
    if not game_id:
        return {"ok": False, "reason": "no_game",
                "detail": "create one: /arena board"}
    return arena.board_join(tenant, member, game_id,
                               now=kw["now"], op_id=kw["op_id"])


def _board_roll(arena, tenant, member, argv, **kw):
    game_id = next((t for t in argv if t.startswith("mono-")),
                   None) or arena.open_lobbies(
                       tenant, member, now=kw["now"]
                   ).get("game_id")
    if not game_id:
        return {"ok": False, "reason": "no_game"}
    return arena.board_roll(tenant, member, game_id,
                               rng=kw["rng"], now=kw["now"],
                               op_id=kw["op_id"])


def _board_buy(arena, tenant, member, argv, **kw):
    game_id = next((t for t in argv if t.startswith("mono-")),
                   None) or arena.open_lobbies(
                       tenant, member, now=kw["now"]
                   ).get("game_id")
    if not game_id:
        return {"ok": False, "reason": "no_game"}
    decline = bool(argv) and argv[0].lower() in (
        "decline", "no", "skip")
    return arena.board_buy(tenant, member, game_id,
                              decline=decline, now=kw["now"],
                              op_id=kw["op_id"])


def _config_value(key: str, raw: str) -> Any:
    if key in ("day_window", "night_window"):
        match = re.match(r"^(\d{1,2}:\d{2})-(\d{1,2}:\d{2})$", raw)
        if match:
            return [match.group(1), match.group(2)]
        return [p.strip() for p in raw.split(",")]
    if key == "regions":
        return [p.strip() for p in raw.split(",") if p.strip()]
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    if raw.lower() in ("none", "null"):
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _config(arena, tenant, member, argv, **kw):
    if not argv or argv[0].lower() in ("show", "status"):
        return arena.config(tenant, now=kw["now"])
    patch: dict[str, Any] = {}
    tokens = list(argv)
    if len(tokens) == 1 and "=" not in tokens[0]:
        # bare preset name: /arena config london
        patch = {"preset": tokens[0]}
    else:
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if "=" in token:
                key, _, raw = token.partition("=")
                i += 1
            elif i + 1 < len(tokens):
                key, raw = token, tokens[i + 1]
                i += 2
            else:
                return _usage_error(kw["entry"],
                                    "<key> <value> or key=value")
            key = key.strip().lower()
            if "." in key:  # theme.world_name=... / dirty.fee...
                head, _, tail = key.partition(".")
                patch.setdefault(head, {})[tail] = \
                    _config_value(tail, raw)
            else:
                patch[key] = _config_value(key, raw)
    return arena.configure(tenant, member, kw["role"], patch,
                           now=kw["now"], op_id=kw["op_id"])


# ── fun / deeper handlers (wave 36/37 intents, integrator-wired) ──
# Fun state is tenant-sealed module state: one ArenaFunEngine
# (novelty memory per tenant+member), live mini-games and co-op
# quests keyed by tenant first.  Rewards stay capped specs; the
# arena ledger pays, this layer never moves money.

_FUN = ArenaFunEngine()
_LIVE_GAMES: dict[tuple[str, str, str], Any] = {}
_LIVE_COOP: dict[str, CoopQuest] = {}


def _fun_day(kw):
    import datetime as _dt
    now = kw.get("now")
    if now:
        return _dt.datetime.fromtimestamp(
            float(now), _dt.timezone.utc).date()
    return _dt.date.today()


def _arena_streak(arena, tenant, member, kw):
    try:
        wallet = arena.wallet(tenant, member, now=kw["now"])
        return int(wallet.get("streak") or 0)
    except Exception:  # noqa: BLE001 - fun never breaks on wallet
        return 0


def _fun_home(arena, tenant, member, argv, **kw):
    day = _fun_day(kw)
    packet = daily_delight_packet(
        tenant, member, day=day, engine=_FUN,
        streak=_arena_streak(arena, tenant, member, kw))
    game = packet["minigames"][0]
    event = packet["fun_event"]
    return {"ok": True, "packet": packet,
            "reply_text": (
                f"🎉 {event['announcement']}\n"
                f"🎮 {game['title']}: {game['prompt']}\n"
                + "\n".join(f"{i + 1}. {c}" for i, c in
                             enumerate(game["choices"]))
                + f"\nAnswer: /arena_minigame_answer "
                  f"{game['id']} <n>")}


def _fun_minigame(arena, tenant, member, argv, **kw):
    day = _fun_day(kw)
    kind = argv[0].lower() if argv else None
    try:
        game = _FUN.minigame(tenant, member, day=day, kind=kind,
                             streak=_arena_streak(
                                 arena, tenant, member, kw))
    except ValueError as exc:
        return {"ok": False, "reason": "unknown_kind",
                "detail": str(exc)}
    _LIVE_GAMES[(tenant, member, game.id)] = game
    while len(_LIVE_GAMES) > 512:
        _LIVE_GAMES.pop(next(iter(_LIVE_GAMES)))
    card = minigame_card(game, day=day)
    return {"ok": True, "game": game.to_public_dict(),
            "card": card,
            "reply_text": (
                f"🎮 {game.title}\n{game.prompt}\n"
                + "\n".join(f"{i + 1}. {c}" for i, c in
                             enumerate(game.choices))
                + f"\n💡 {game.hint}\nAnswer: "
                  f"/arena_minigame_answer {game.id} <n>")}


def _fun_answer(arena, tenant, member, argv, **kw):
    if len(argv) < 2:
        return _usage_error(kw["entry"], "<game> <answer>")
    game = _LIVE_GAMES.get((tenant, member, argv[0]))
    if game is None:
        return {"ok": False, "reason": "unknown_game",
                "detail": "no live game with that id for this "
                          "member in this tenant; /arena_minigame "
                          "deals a fresh one"}
    grade = grade_minigame(game, " ".join(argv[1:]))
    return {"ok": True, "correct": grade.correct,
            "grade": grade.to_dict(),
            "reply_text": (
                f"✅ {grade.verdict} (+{grade.score})"
                if grade.correct else
                f"💡 {grade.verdict} Answer: {grade.expected}")}


def _fun_streak(arena, tenant, member, argv, **kw):
    streak = _arena_streak(arena, tenant, member, kw)
    celebration = streak_celebration(
        streak, member=member, tenant=tenant, day=_fun_day(kw),
        daily=True)
    return {"ok": True, "streak": streak,
            "progress": streak_progress(streak),
            "celebration": (celebration.to_dict()
                            if celebration else None),
            "reply_text": (celebration.message if celebration
                           else f"🔥 streak {streak}")}


def _fun_theme(arena, tenant, member, argv, **kw):
    day = _fun_day(kw)
    packet = _FUN.menu("home", tenant, day=day)
    return {"ok": True, "theme": packet.get("theme"),
            "menu": packet,
            "reply_text": packet.get("numbered")
            or packet.get("text") or "🎨 theme rotation"}


def _fun_event(arena, tenant, member, argv, **kw):
    event = _FUN.fun_event(tenant, day=_fun_day(kw))
    return {"ok": True, "event": event.to_dict(),
            "reply_text": f"🎉 {event.announcement}"}


def _fun_season_arc(arena, tenant, member, argv, **kw):
    days = 7
    if argv:
        try:
            days = int(argv[0])
        except ValueError:
            return _usage_error(kw["entry"], "[days]")
    season = generate_season(tenant, start=_fun_day(kw),
                             days=days)
    lines = [f"🏆 {season.title} ({len(season.days)} days, "
             f"pool {season.prize_pool_coins} coins)"]
    lines += [f"{d.day} · {d.shape} · {d.theme} · "
              f"{d.event_name}" for d in season.days]
    return {"ok": True, "season": season.to_dict(),
            "reply_text": "\n".join(lines)}


def _fun_coop(arena, tenant, member, argv, **kw):
    quest = _LIVE_COOP.get(tenant)
    if quest is None or quest.complete:
        others = [a for a in argv if a != member]
        roster = [member] + others
        if len(roster) < 2:
            return {"ok": False, "reason": "needs_members",
                    "detail": "name at least one other member: "
                              "/arena_coop <member> [member...]"}
        try:
            quest = generate_coop_quest(tenant, roster,
                                        day=_fun_day(kw))
        except ValueError as exc:
            return {"ok": False, "reason": "bad_roster",
                    "detail": str(exc)}
        _LIVE_COOP[tenant] = quest
    clue = quest.clue_for(member)
    public = quest.public_dict()
    text = f"🧩 {quest.title} — {quest.goal}"
    if clue.get("ok"):
        game = clue["game"]
        text += (f"\nYour clue ({clue['role']}): "
                 f"{game['prompt']}\n"
                 + "\n".join(f"{i + 1}. {c}" for i, c in
                              enumerate(game["choices"])))
    return {"ok": True, "quest": public, "clue": clue,
            "reply_text": text}


def _fun_duel(arena, tenant, member, argv, **kw):
    roster = [member] + [a for a in argv if a != member]
    if len(roster) < 2:
        return {"ok": False, "reason": "needs_members",
                "detail": "name an opponent: /arena_duel <member>"}
    duel = generate_duel(tenant, roster, day=_fun_day(kw))
    lines = [f"⚔️ Duel at the {duel['arena']}"]
    lines += [f"{p['a']} vs {p['b']} ({p['game_kind']})"
              for p in duel["pairs"]]
    if duel["bye"]:
        lines.append(f"Bye: {duel['bye']}")
    return {"ok": True, "duel": duel,
            "reply_text": "\n".join(lines)}


def _fun_fonts(arena, tenant, member, argv, **kw):
    text = " ".join(argv) or "The Arena"
    specimen = font_specimen(tenant, text, day=_fun_day(kw))
    lines = [f"🎨 Font specimen: {text}"]
    lines += [f"{s['styled']}  ({s['font']}, "
              f"{s['readability']:.2f})"
              for s in specimen["specimens"][:4]]
    lines.append(f"Plain: {text}")
    return {"ok": True, "specimen": specimen,
            "reply_text": "\n".join(lines)}



def _snapshot_store(arena):
    store = getattr(arena, "_snapshot_store", None)
    if store is None:
        data_dir = getattr(arena, "data_dir", None)
        path = (data_dir / "world_snapshots.json"
                if data_dir else None)
        store = SnapshotStore(path)
        try:
            arena._snapshot_store = store
        except Exception:  # noqa: BLE001 - frozen fake arena
            pass
    return store


def _record_snapshot(arena, kind, tenant, key, packet):
    """Wave 41: persist what was rendered; first write is
    history, drift is named, an unbound arena says so."""
    try:
        store = _snapshot_store(arena)
        if not store.persistent:
            return {"status": "unbound", "persistent": False}
        return store.record(kind, tenant, key, packet)
    except Exception as exc:  # noqa: BLE001 - named, not fatal
        return {"status": "refused", "persistent": False,
                "detail": str(exc)[:200]}


def _festival_month(arena, tenant, member, argv, **kw):
    day = _fun_day(kw)
    month = day.month
    if argv:
        try:
            month = int(argv[0])
        except ValueError:
            return {"ok": False, "reason": "bad_month",
                    "detail": "month must be 1..12"}
        if not 1 <= month <= 12:
            return {"ok": False, "reason": "bad_month",
                    "detail": "month must be 1..12"}
    festival = generate_festival_month(
        tenant, year=day.year, month=month)
    lines = [f"🎪 {festival['name']}"]
    lines += [f"{d['day']} {d['title']} ({d['theme']})"
              for d in festival["days"][:7]]
    lines.append(f"…{festival['day_count']} days, "
                 f"{festival['rest_days']} rest, "
                 f"{festival['comeback_doors']} comeback doors")
    return {"ok": True, "festival": festival,
            "snapshot": _record_snapshot(
                arena, "festival", tenant,
                f"{day.year:04d}-{month:02d}", festival),
            "reply_text": "\n".join(lines)}


def _chronicle(arena, tenant, member, argv, **kw):
    # Wave 43 almanac subverbs over remembered history:
    # almanac | search <words> | diff <kind> <a> <b> |
    # onthisday [MM-DD]. Unbound store says so, never fakes.
    if argv and argv[0] in ("almanac", "search", "diff",
                            "onthisday"):
        store = _snapshot_store(arena)
        if not store.persistent:
            return {"ok": False, "reason": "snapshots_unbound",
                    "detail": "world history is unbound on "
                              "this arena (no data_dir)",
                    "reply_text": "📚 World history is unbound "
                                  "here — nothing remembered "
                                  "yet."}
        verb = argv[0]
        if verb == "almanac":
            md = _fun_day(kw).strftime("%m-%d")
            almanac = store.render_almanac(tenant, month_day=md)
            return {"ok": True, "almanac": almanac,
                    "reply_text": almanac["plain"]}
        if verb == "search":
            result = store.search(tenant, " ".join(argv[1:]))
            if not result.get("ok"):
                return {"ok": False, "reason": "bad_search",
                        "detail": result["error"],
                        "reply_text": "🔎 " + result["error"]}
            lines = [f"🔎 {result['total']} hit(s) for "
                     f"{result['query']!r} in world history"]
            lines += [f"• {h['kind']} {h['key']}"
                      for h in result["hits"][:10]]
            return {"ok": True, "search": result,
                    "reply_text": "\n".join(lines)}
        if verb == "diff":
            if len(argv) != 4:
                return {"ok": False, "reason": "bad_diff",
                        "detail": "diff <kind> <key-a> <key-b>",
                        "reply_text": "Usage: arena_chronicle "
                                      "diff <kind> <a> <b>"}
            result = store.diff(tenant, argv[1], argv[2],
                                argv[3])
            if not result.get("ok"):
                return {"ok": False, "reason": "diff_missing",
                        "detail": result["error"],
                        "reply_text": "📜 " + result["error"]}
            if result["identical"]:
                text = (f"📜 {argv[1]} {argv[2]} ≡ {argv[3]}"
                        " — identical snapshots")
            else:
                text = (f"📜 {argv[1]} {argv[2]} → {argv[3]}: "
                        f"{len(result['changed'])} changed, "
                        f"{len(result['added'])} added, "
                        f"{len(result['removed'])} removed "
                        f"({', '.join(sorted(result['changed']))})")
            return {"ok": True, "diff": result,
                    "reply_text": text}
        md = argv[1] if len(argv) > 1 else \
            _fun_day(kw).strftime("%m-%d")
        result = store.on_this_day(tenant, md)
        if not result.get("ok"):
            return {"ok": False, "reason": "bad_month_day",
                    "detail": result["error"],
                    "reply_text": "📅 " + result["error"]}
        lines = [f"📅 On {result['month_day']} in world "
                 f"history: {result['total']} snapshot(s)"]
        lines += [f"• {r['kind']} {r['key']}"
                  for r in result["snapshots"]]
        return {"ok": True, "on_this_day": result,
                "reply_text": "\n".join(lines)}
    chronicle = world_chronicle(tenant, day=_fun_day(kw))
    lines = ["📜 Chronicle"]
    lines += [f"Year {e['era_year']}: {e['text']}"
              for e in chronicle["entries"][:5]]
    snapshot = _record_snapshot(
        arena, "chronicle", tenant,
        _fun_day(kw).isoformat(), chronicle)
    # Wave 42: the chronicle page carries its own history --
    # snapshot index + drift named inline, never hidden.
    history = drift = None
    try:
        store = _snapshot_store(arena)
        if store.persistent:
            history = store.render_history(tenant, limit=5)
            drift = store.drift_report(tenant)
            lines.append(history["plain"])
            if drift["drift_count"]:
                lines.append(
                    f"⚠️ {drift['drift_count']} generator-drift "
                    "note(s) — originals kept as history")
    except Exception as exc:  # noqa: BLE001 - named, not fatal
        history = {"error": str(exc)[:200]}
    return {"ok": True, "chronicle": chronicle,
            "snapshot": snapshot, "history": history,
            "drift": drift,
            "reply_text": "\n".join(lines)}


def _world_map(arena, tenant, member, argv, **kw):
    world_map = generate_world_map(tenant, day=_fun_day(kw))
    lines = ["🗺️ World map"]
    lines += [f"{d['name']} ({d['kind']})"
              for d in world_map["districts"]]
    return {"ok": True, "world_map": world_map,
            "reply_text": "\n".join(lines)}


def _design_audit(arena, tenant, member, argv, **kw):
    audit = design_audit(tenant, text=" ".join(argv) or "The Arena",
                         day=_fun_day(kw))
    return {"ok": audit["ok"], "audit": audit,
            "reply_text": f"🎨 {audit['plain']}"}


def _today(arena, tenant, member, argv, **kw):
    packet = living_day_packet(tenant, day=_fun_day(kw),
                               member=member)
    shared = living_day_packet(tenant, day=_fun_day(kw))
    return {"ok": True, "today": packet,
            "snapshot": _record_snapshot(
                arena, "living_day", tenant,
                _fun_day(kw).isoformat(), shared),
            "reply_text": packet["plain"]}


def _claim_ledger(arena):
    ledger = getattr(arena, "_claim_ledger", None)
    if ledger is None:
        data_dir = getattr(arena, "data_dir", None)
        path = (data_dir / "claim_ledger.json"
                if data_dir else None)
        ledger = ClaimLedger(path)
        try:
            arena._claim_ledger = ledger
        except Exception:  # noqa: BLE001 - frozen fake arena
            pass
    return ledger


def _claim(arena, tenant, member, argv, **kw):
    # Wave 40: claim + payout binding — the spec pays into the
    # canonical economy exactly once (see tick_hooks.claim_and_pay).
    from .tick_hooks import claim_and_pay
    result = claim_and_pay(arena, _claim_ledger(arena),
                           tenant, member, day=_fun_day(kw))
    return {**result,
            "reply_text": result.get("plain")
            or result.get("detail") or "Claim refused."}


def _journey(arena, tenant, member, argv, **kw):
    stops = 3
    if argv:
        try:
            stops = int(argv[0])
        except ValueError:
            return {"ok": False, "reason": "bad_stops",
                    "detail": "stops must be 1..6"}
        if not 1 <= stops <= 6:
            return {"ok": False, "reason": "bad_stops",
                    "detail": "stops must be 1..6"}
    journey = generate_journey(tenant, day=_fun_day(kw),
                               stops=stops)
    return {"ok": True, "journey": journey,
            "reply_text": journey["plain"]}


def _poster(arena, tenant, member, argv, **kw):
    poster = poster_packet(tenant,
                           text=" ".join(argv) or "The Arena",
                           day=_fun_day(kw))
    return {"ok": poster["contrast_ok"] and poster["design_ok"],
            "poster": poster,
            "snapshot": _record_snapshot(
                arena, "poster", tenant,
                f"{_fun_day(kw).isoformat()}|"
                f"{poster['headline']}", poster),
            "reply_text": poster["plain"]}


def _wallet_card(arena, tenant, member, argv, **kw):
    """Wave 281: /arena wallet answers with the Treasury
    Card (text + image packet) AND opens the wallet menu, so
    quick actions are tappable on TG/WA with the numbered
    fallback riding the same reply.  Menu session is the
    member's own; a duplicate message replays receipts."""
    factory = getattr(arena, "treasury_readers_factory", None)
    readers = factory(now=kw["now"]) if factory else None
    packet_out = arena.treasury_packet(tenant, member,
                                       now=kw["now"],
                                       readers=readers)
    if not packet_out.get("ok"):
        return packet_out
    wallet = dict(packet_out["wallet"])
    packet = packet_out["treasury_card"]
    menu_op = f"{kw['op_id']}:wallet-menu" if kw.get("op_id") else ""
    opened = arena.open_menu(tenant, member, "wallet",
                             now=kw["now"], op_id=menu_op)
    wallet.update({
        "treasury_card": packet,
        "menu": opened.get("menu"),
        "numbered": opened.get("numbered"),
        "whatsapp": opened.get("whatsapp"),
        "telegram": opened.get("telegram"),
        "actions": opened.get("actions"),
        "reply_text": packet["text"] + "\n\n"
                      + str(opened.get("numbered") or ""),
    })
    return wallet


def _markets(arena, tenant, member, argv, **kw):
    if argv and argv[0].lower() in ("btc", "bitcoin"):
        return _btc_desk(arena, tenant, member, argv[1:], **kw)
    desk = argv[0] if argv else ""
    out = arena.markets(tenant, desk, now=kw["now"])
    if out.get("ok") and out.get("assets"):
        label = {"crypto": "🪙 Crypto desk",
                 "stocks": "📈 Stocks",
                 "forex": "💱 FX desk"}.get(out.get("market"),
                                            "📈 Markets (24/7)")
        out = dict(out)
        out["reply_text"] = label + "\n" + "\n".join(
            f"· {a.get('id')} {a.get('name', '')}: {a.get('price')}"
            for a in out["assets"]) + (
            "\nSay: buy <asset> <units> · portfolio · wallet"
            + ("\n🪙 BTC desk: long BTC <margin> "
               "<leverage>x · short BTC <margin> "
               "<leverage>x · close BTC [50%|all] · "
               "btc positions"
               if out.get("market") == "crypto" else ""))
    return out


# ── leveraged BTC desk handlers ────────────────────────────────
# Replies name positions and money, never the member key.

_BTC_FORMS = ("Say: long BTC <margin> <leverage>x · "
              "short BTC <margin> <leverage>x · "
              "close BTC [50%|all] · btc positions")


def _btc_leverage(raw: str) -> float | None:
    text = str(raw or "").strip().lower().rstrip("x")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


def _btc_open(side: str):
    def handler(arena, tenant, member, argv, **kw):
        tokens = [a for a in argv
                  if a.lower() not in ("btc", "bitcoin")]
        if not tokens:
            return _usage_error(
                kw["entry"],
                f"{side} BTC <margin> [leverage]x required")
        margin = parse_amount(tokens[0])
        if margin is None:
            return _usage_error(kw["entry"],
                                f"bad margin: {tokens[0]}")
        leverage = None
        if len(tokens) > 1:
            leverage = _btc_leverage(tokens[1])
            if leverage is None:
                return _usage_error(
                    kw["entry"],
                    f"bad leverage: {tokens[1]} (say 10x)")
        out = arena.open_btc_position(
            tenant, member, side, margin, leverage,
            now=kw["now"], op_id=kw["op_id"])
        if out.get("ok"):
            arrow = "📈" if side == "long" else "📉"
            out = dict(out)
            out["reply_text"] = (
                f"{arrow} {side.title()} BTC opened "
                f"({out['position']['id']})\n"
                f"Margin {out['margin']} · leverage "
                f"{out['leverage']:g}x · exposure "
                f"{out['exposure']:g} · units "
                f"{out['units']:g}\n"
                f"Entry {out['entry_price']:g} · liquidation "
                f"{out['liquidation_price']:g} · fee "
                f"{out['fee']} · wallet {out['balance']}\n"
                f"Close: close BTC [50%|all] · btc positions")
        return out
    return handler


def _btc_close(arena, tenant, member, argv, **kw):
    tokens = [a for a in argv
              if a.lower() not in ("btc", "bitcoin")]
    low = [t.lower() for t in tokens]
    fraction, side, position_id = 1.0, "", ""
    close_all = not tokens
    for token, lowered in zip(tokens, low):
        if lowered in ("all", "everything"):
            close_all = True
        elif lowered in ("long", "short"):
            side = lowered
        elif lowered.endswith("%"):
            try:
                fraction = float(lowered[:-1]) / 100
            except ValueError:
                return _usage_error(kw["entry"],
                                    f"bad percent: {token}")
            if not 0 < fraction <= 1:
                return _usage_error(kw["entry"],
                                    "percent is 1-100%")
        elif lowered.startswith("btc-"):
            position_id = lowered
        else:
            return _usage_error(
                kw["entry"],
                "close BTC [all|long|short|<id>] [50%]")
    if close_all and not position_id and fraction == 1.0:
        out = arena.close_all_btc_positions(
            tenant, member, side=side, now=kw["now"],
            op_id=kw["op_id"])
        if out.get("ok"):
            lines = [f"⏹ Closed {out['count']} BTC "
                     f"position(s) · payout {out['payout']} · "
                     f"realized PnL {out['realized_pnl']:+} · "
                     f"fees {out['close_fees']} · tax "
                     f"{out['tax']} · wallet {out['balance']}"]
            lines += [
                f"· {c['position_id']} {c['side']} "
                f"{'liquidated' if c['liquidated'] else 'closed'}"
                f" at {c['exit_price']:g}: payout "
                f"{c['payout']} (PnL {c['realized_pnl']:+})"
                for c in out["closed"]]
            out = dict(out)
            out["reply_text"] = "\n".join(lines)
        return out
    out = arena.close_btc_position(
        tenant, member, position_id, side=side,
        fraction=fraction, now=kw["now"], op_id=kw["op_id"])
    if out.get("ok"):
        verb = "liquidated" if out["liquidated"] else "closed"
        text = (
            f"⏹ BTC {out['side']} {verb} "
            f"({out['position_id']}) at "
            f"{out['exit_price']:g}\n"
            f"Payout {out['payout']} · realized PnL "
            f"{out['realized_pnl']:+} · fee {out['close_fee']} "
            f"· tax {out['tax']} · wallet {out['balance']}")
        if out.get("remaining"):
            rem = out["remaining"]
            text += (f"\nRemaining: margin {rem['margin']} · "
                     f"units {rem['units']:g} · liquidation "
                     f"{rem['liquidation_price']:g}")
        out = dict(out)
        out["reply_text"] = text
    return out


def _btc_desk(arena, tenant, member, argv, **kw):
    verb = argv[0].lower() if argv else "positions"
    if verb in ("long", "short"):
        return _btc_open(verb)(arena, tenant, member,
                               argv[1:], **kw)
    if verb == "close":
        return _btc_close(arena, tenant, member, argv[1:], **kw)
    if verb in ("price", "quote"):
        out = arena.btc_quote(tenant, now=kw["now"])
        if out.get("ok"):
            out = dict(out)
            out["reply_text"] = (
                f"🪙 BTC {out['price']:g} "
                f"({out['freshness']}, {out['source']})\n"
                + _BTC_FORMS)
        return out
    if verb not in ("positions", "position", "desk", "open"):
        return _usage_error(kw["entry"],
                            "[positions|price|long|short|close]")
    out = arena.btc_positions(tenant, member, now=kw["now"],
                              op_id=kw["op_id"])
    if out.get("ok"):
        lines = ["🪙 BTC desk — leveraged long/short"]
        for pos in out.get("positions") or []:
            lines.append(
                f"· {pos['id']} {pos['side']} "
                f"{pos['leverage']:g}x · margin "
                f"{pos['margin']} · exposure "
                f"{pos['exposure']:g} · units "
                f"{pos['units']:g}\n"
                f"  entry {pos['entry_price']:g} · mark "
                f"{pos['mark_price']:g} · PnL "
                f"{pos['unrealized_pnl']:+g} · equity "
                f"{pos['equity']:g} · liquidation "
                f"{pos['liquidation_price']:g}")
        if not out.get("positions"):
            lines.append("No open BTC position.")
        for gone in out.get("liquidated") or []:
            lines.append(
                f"💥 {gone['position_id']} {gone['side']} "
                f"liquidated at {gone['exit_price']:g}: "
                f"payout {gone['payout']}")
        if out.get("price_status") not in (None, "fresh",
                                           "no_positions"):
            lines.append(
                f"⚠️ BTC price {out['price_status']}: showing "
                "last known prices; nothing settled.")
        lines.append(_BTC_FORMS)
        out = dict(out)
        out["reply_text"] = "\n".join(lines)
    return out


HANDLERS: dict[str, Any] = {
    "arena_home": _menu("home"),
    "arena_checkin": _simple("checkin"),
    "arena_wallet": _wallet_card,
    "arena_deposit": _amount_command("deposit", "clean"),
    "arena_withdraw": _amount_command("withdraw", "bank"),
    "arena_interest": _simple("claim_interest"),
    "arena_launder": _amount_command("launder", "dirty"),
    "arena_shield": _simple("buy_shield"),
    "arena_work": _work,
    "arena_jobs": _simple("jobs", mutating=False),
    "arena_rent": _simple("claim_rent"),
    "arena_night": _menu("night_menu"),
    "arena_club": _simple("enter_club"),
    "arena_bottle": _bottle,
    "arena_party": _party,
    "arena_spray": _spray,
    "arena_hustle": _simple("hustle", rng=True),
    "arena_heist": _menu("heist_menu"),
    "arena_heist_start": _heist_start,
    "arena_heist_join": _heist_join,
    "arena_heist_go": _heist_go,
    "arena_rob": _target_command("rob"),
    "arena_snitch": _target_command("snitch"),
    "arena_markets": _markets,
    "arena_buy": _asset_command("buy_asset"),
    "arena_sell": _asset_command("sell_asset"),
    "arena_portfolio": _simple("portfolio", mutating=False),
    "arena_property": _property,
    "arena_season": _season,
    "arena_gov": _menu("gov_menu"),
    "arena_citizen": _citizen,
    "arena_offices": _simple("offices", mutating=False,
                             tenant_only=True),
    "arena_nominate": _nominate,
    "arena_vote": _vote,
    "arena_referendum": _referendum,
    "arena_tax": _tax,
    "arena_passport": _passport,
    "arena_visa": _visa,
    "arena_board": _board,
    "arena_board_join": _board_join,
    "arena_board_roll": _board_roll,
    "arena_board_buy": _board_buy,
    "arena_config": _config,
    "arena_fun": _fun_home,
    "arena_minigame": _fun_minigame,
    "arena_minigame_answer": _fun_answer,
    "arena_streak": _fun_streak,
    "arena_theme": _fun_theme,
    "arena_fun_event": _fun_event,
    "arena_season_arc": _fun_season_arc,
    "arena_coop": _fun_coop,
    "arena_duel": _fun_duel,
    "arena_fonts": _fun_fonts,
    "arena_festival": _festival_month,
    "arena_chronicle": _chronicle,
    "arena_world_map": _world_map,
    "arena_design_audit": _design_audit,
    "arena_today": _today,
    "arena_claim": _claim,
    "arena_journey": _journey,
    "arena_poster": _poster,
}

# import-time proof: every declared intent has a handler, and no
# handler exists without a declared intent (61/61, both ways)
assert set(HANDLERS) == {c["name"] for c in ALL_INTENTS}, \
    "arena command handlers must cover COMMAND_INTENTS exactly"
#: Wave-55 Play/World doors delegate to department primaries
#: (binding dispatches the leaf); literal here so commands
#: stays import-light — pinned against binding kinds by tests.
_DELEGATE_MENU_COMMANDS = frozenset({
    "arena_carnival", "arena_guild", "arena_saga",
    "arena_land", "arena_rich_list", "arena_casino",
    "arena_dice", "arena_tournament", "arena_empire",
    "arena_life", "arena_quest", "arena_world",
    "arena_seasonal", "arena_canary"})
assert all(a.command in HANDLERS
           or a.command in _DELEGATE_MENU_COMMANDS
           for menu in MENUS.values() for a in menu["actions"]), \
    "every menu action must dispatch"


def help_text() -> str:
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in catalog_entries():
        groups.setdefault(entry["menu"] or "home",
                          []).append(entry)
    lines = ["🏟️ Arena — living-world commands "
             "(/arena <verb> or /arena_<verb>)"]
    for menu in ("home", "wallet", "work_menu", "night_menu",
                 "heist_menu", "markets_menu", "gov_menu",
                 "passport_menu", "board_menu"):
        entries = groups.get(menu) or []
        if not entries:
            continue
        lines.append(f"\n[{menu}]")
        for entry in entries:
            gate = "" if entry["phase"] in ("any", "24/7") \
                else f" ({entry['phase']})"
            lines.append(f"  {entry['verb_usage']}{gate} — "
                         f"{entry['blurb']}")
    return "\n".join(lines)
