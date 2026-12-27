"""Interactive button-menu model for WhatsApp + Telegram.

Wave 26 (builder F), native buttons wave 28.  The competitor's surface is button menus;
Devon's is declared actions rendered per platform from ONE model:

* WhatsApp: reply buttons (max 3) or a list message (max 10 rows);
* Telegram: inline keyboard rows, callback ``arena:<action>``
  inside the 47-byte signed callback budget (Telegram's 64-byte
  callback_data minus the adapter's 17-byte HMAC stamp);
* every render ALSO carries a numbered text fallback, and a bare
  ``"2"`` reply resolves against the member's live menu session —
  so a route with no buttons (or a member who just types) loses
  nothing.  Surface parity is a gate, not a hope.

Actions are declared data (:data:`MENUS`, :data:`COMMAND_INTENTS`);
the integrator wires commands/buttons to engine methods by action
id.  This module renders and parses; it moves no money.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "MenuAction", "Menu", "MENUS", "COMMAND_INTENTS",
    "build_menu", "render_whatsapp", "render_telegram",
    "render_numbered", "parse_reply", "declared_commands",
    "menu_interactive_spec", "bind_menu",
    "truncated_action_ids", "TG_CALLBACK_MAX", "WA_LIST_MAX",
]

WA_BUTTON_MAX = 3
WA_LIST_MAX = 10
#: Signed-payload budget: Telegram's 64-byte callback_data minus
#: the adapter's 17-byte HMAC stamp (interactive
#: CALLBACK_PAYLOAD_LIMIT).  Checking 64 here emitted 48-64 byte
#: payloads the signature then bust, sinking the whole keyboard
#: (census residual R1).
TG_CALLBACK_MAX = 47


@dataclass(frozen=True)
class MenuAction:
    id: str                 # stable action id, e.g. "checkin"
    label: str
    command: str            # declared command intent name
    phase: str = "any"      # any | day | night | 24/7
    hint: str = ""
    # Wave 281: arguments the leaf needs, carried by the tap
    # itself (deposit-all taps really deposit all) instead of
    # dead-ending on a usage error asking for an amount.
    args: tuple = ()


@dataclass
class Menu:
    id: str
    title: str
    body: str = ""
    actions: list[MenuAction] = field(default_factory=list)

    def action_ids(self) -> list[str]:
        return [a.id for a in self.actions]


def _a(id: str, label: str, command: str, phase: str = "any",
       hint: str = "", args: tuple = ()) -> MenuAction:
    return MenuAction(id, label, command, phase, hint, tuple(args))


#: Declared menu tree.  Labels are defaults; theme names (club,
#: enforcement, president...) are substituted at build time.
MENUS: dict[str, dict[str, Any]] = {
    # Wave 55: home is the department directory, not just the
    # wave-26 core.  WA lists cap at 10 rows, so home carries
    # 10 doors and Play/World submenus carry the departments
    # (carnival, guilds, saga, land, Rich List, board, casino,
    # championship, empire, life) — every department is at
    # most two taps from home on TG and WA alike, one model.
    # Hack-mas: the canary judge demo takes home slot 10; the
    # passport door moves into gov_menu (room there) so home
    # stays at the WA 10 cap, legacy shape, no door lost.
    "home": {"title": "{world_name}", "actions": [
        _a("checkin", "✅ Daily check-in", "arena_checkin"),
        _a("wallet", "👛 Wallet & bank", "arena_wallet", "24/7"),
        _a("work_menu", "💼 Work (day)", "arena_work", "day"),
        _a("night_menu", "🌙 Nightlife", "arena_night", "night"),
        _a("play_menu", "🎪 Play: carnival · board · casino",
           "arena_carnival", "24/7"),
        _a("world_menu", "🌍 World: land · guilds · saga",
           "arena_land", "24/7"),
        _a("markets_menu", "📈 Markets 24/7", "arena_markets", "24/7"),
        _a("season", "🏆 Season & leaderboard", "arena_season"),
        _a("gov_menu", "🏛 Government & passport", "arena_gov"),
        _a("canary_door", "🐤 Canary judge demo",
           "arena_canary", "24/7",
           "Seal, sabotage, catch, repair — tappable"),
    ]},
    "play_menu": {"title": "🎪 Play", "actions": [
        _a("carnival", "🎪 Carnival", "arena_carnival", "24/7"),
        _a("board_menu", "🎲 Board game", "arena_board", "24/7"),
        _a("casino", "🎰 Casino", "arena_casino", "24/7"),
        _a("dice", "🎲 Dice table", "arena_dice", "24/7"),
        _a("tournament", "🏆 Championship", "arena_tournament",
           "24/7"),
        _a("guild", "⚜ Guild hall", "arena_guild", "24/7"),
        _a("saga", "📖 Saga", "arena_saga", "24/7"),
        _a("heist_menu", "🦹 Heist crew", "arena_heist", "night"),
        _a("fun", "✨ Fun & minigames", "arena_fun", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "world_menu": {"title": "🌍 World & wealth", "actions": [
        _a("land", "🏗️ Land office", "arena_land", "24/7"),
        _a("rich_list", "💰 Rich List", "arena_rich_list", "24/7"),
        _a("guild", "⚜ Guild hall", "arena_guild", "24/7"),
        _a("saga", "📖 Saga", "arena_saga", "24/7"),
        _a("empire", "🌍 Empire", "arena_empire", "24/7"),
        _a("life", "🏙 Life", "arena_life", "24/7"),
        _a("quest", "🎯 Quests & career", "arena_quest", "24/7"),
        _a("world", "🌍 My world & travel", "arena_world", "24/7"),
        _a("seasonal", "🎉 Living year: holidays & titles",
           "arena_seasonal", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    # Wave 281 Treasury Card: quick actions first (deposit
    # all / crypto desk / stocks / board), each carrying its
    # leaf arguments; deep doors follow.  Economy-gaps: FX
    # desk joins the quick actions (sibling-desk parity with
    # crypto/stocks); the wallet menu is then 11 actions and
    # rides menu pagination (page 1 = quick actions first,
    # shield/home on page 2) instead of dropping a door to
    # fit the WA 10-row cap.
    "wallet": {"title": "👛 Treasury Card", "actions": [
        _a("deposit_all", "🏦 Deposit all", "arena_deposit",
           "24/7", "Clean money into the bank vault", ("all",)),
        _a("crypto_desk", "🪙 Crypto desk · BTC", "arena_markets",
           "24/7", "Leveraged BTC long/short, 24/7", ("crypto",)),
        _a("stocks_desk", "📈 Stocks", "arena_markets",
           "24/7", "Stock prices, 24/7", ("stocks",)),
        _a("fx_desk", "💱 FX desk", "arena_markets",
           "24/7", "Forex prices, 24/7", ("forex",)),
        _a("board_door", "🎲 Board", "arena_board", "24/7",
           "Devon Board game, 24/7"),
        _a("withdraw_all", "💸 Withdraw all", "arena_withdraw",
           "24/7", "Bank vault back to wallet", ("all",)),
        _a("interest", "✨ Claim interest", "arena_interest",
           "24/7"),
        _a("launder_all", "🧺 Launder {dirty_name} (all)",
           "arena_launder", "any", "", ("all",)),
        _a("portfolio_door", "🧾 Portfolio", "arena_portfolio",
           "24/7", "Holdings and profit/loss"),
        _a("shield", "🛡 Robbery shield", "arena_shield"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "work_menu": {"title": "💼 Work", "actions": [
        _a("work", "Work a shift", "arena_work", "day"),
        _a("jobs", "Job ladder", "arena_jobs", "day"),
        _a("rent", "Claim rent", "arena_rent", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "night_menu": {"title": "🌙 {club_name}", "actions": [
        _a("club", "Enter club", "arena_club", "night"),
        _a("bottles", "Buy a bottle", "arena_bottle", "night"),
        _a("party", "Host / join party", "arena_party", "night"),
        _a("spray", "Spray money", "arena_spray", "night"),
        _a("hustle", "Hustle", "arena_hustle", "night"),
        _a("heist_menu", "Heist crew", "arena_heist", "night"),
        _a("rob", "Rob a wallet", "arena_rob", "night"),
        _a("snitch", "Snitch ({enforcement})", "arena_snitch"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "heist_menu": {"title": "🦹 Heist", "actions": [
        _a("heist_start", "Start a heist", "arena_heist_start", "night"),
        _a("heist_join", "Join crew + role", "arena_heist_join", "night"),
        _a("heist_go", "Go!", "arena_heist_go", "night"),
        _a("night_menu", "⬅ Back", "arena_night"),
    ]},
    "markets_menu": {"title": "📈 Markets (24/7)", "actions": [
        _a("prices", "Prices", "arena_markets", "24/7"),
        _a("crypto_desk", "🪙 Crypto desk · BTC", "arena_markets",
           "24/7", "Leveraged BTC long/short", ("crypto",)),
        _a("fx_desk", "💱 FX desk", "arena_markets",
           "24/7", "Forex prices, 24/7", ("forex",)),
        _a("stocks_desk", "📈 Stocks", "arena_markets",
           "24/7", "Stock prices, 24/7", ("stocks",)),
        _a("buy_asset", "Buy", "arena_buy", "24/7"),
        _a("sell_asset", "Sell", "arena_sell", "24/7"),
        _a("portfolio", "Portfolio", "arena_portfolio", "24/7"),
        _a("properties", "Rent property", "arena_property", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    # Leveraged BTC desk: one action model, same ids on
    # WhatsApp buttons/list, Telegram inline keyboard and the
    # numbered fallback.  Starter tickets carry their margin
    # and leverage in the label (a tap is an informed trade);
    # plain forms size any ticket: long BTC 500 10x.  Buttons
    # ride the declared arena_markets intent with desk args
    # (btc long/short/close/positions), so every existing
    # route/binding carries the desk with no new primary.
    "crypto_desk": {"title": "🪙 Crypto desk · BTC long/short",
                    "actions": [
        _a("btc_long", "📈 Long BTC 100·5x", "arena_markets",
           "24/7", "or say: long BTC 500 10x",
           ("btc", "long", "100", "5x")),
        _a("btc_short", "📉 Short BTC 100·5x", "arena_markets",
           "24/7", "or say: short BTC 500 10x",
           ("btc", "short", "100", "5x")),
        _a("btc_positions", "🧾 BTC positions", "arena_markets",
           "24/7", "Margin, PnL, liquidation price",
           ("btc", "positions")),
        _a("btc_close_all", "⏹ Close all BTC", "arena_markets",
           "24/7", "or say: close BTC 50%",
           ("btc", "close", "all")),
        _a("crypto_prices", "🪙 Crypto prices", "arena_markets",
           "24/7", "Spot crypto desk", ("crypto",)),
        _a("portfolio", "🧾 Portfolio", "arena_portfolio",
           "24/7", "Holdings and profit/loss"),
        _a("markets_menu", "⬅ Markets", "arena_markets", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "gov_menu": {"title": "🏛 Government", "actions": [
        _a("citizen", "Register as {citizen_name}", "arena_citizen"),
        _a("offices", "Offices & terms", "arena_offices"),
        _a("nominate", "Stand for office", "arena_nominate"),
        _a("vote", "Vote (election)", "arena_vote"),
        _a("referendum", "Referendum / laws", "arena_referendum"),
        _a("tax", "Tax & holidays", "arena_tax"),
        _a("passport_menu", "🛂 {passport_name} office",
           "arena_passport", "day"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "passport_menu": {"title": "🛂 {passport_name} office", "actions": [
        _a("passport", "Apply / renew", "arena_passport", "day"),
        _a("visa", "Visa", "arena_visa", "day"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
    "board_menu": {"title": "🎲 Board (24/7)", "actions": [
        _a("board_create", "New game", "arena_board", "24/7"),
        _a("board_join", "Join game", "arena_board_join", "24/7"),
        _a("board_roll", "🎲 Roll dice", "arena_board_roll", "24/7"),
        _a("board_buy", "Buy property", "arena_board_buy", "24/7"),
        _a("board_build", "🏠 Build house", "arena_board", "24/7",
           "or say: board build <street>", ("build",)),
        # Benchmark parity (wave 48): the competitor's board
        # surface carries landlord + rent beside roll — both
        # route to real core commands (property portfolio /
        # claim rent), never dead buttons.
        _a("board_landlord", "🏠 Landlord", "arena_property", "24/7"),
        _a("board_rent", "💰 Collect rent", "arena_rent", "24/7"),
        _a("home", "⬅ Back", "arena_home"),
    ]},
}

#: Declared command intents for the integrator (wave-26 command
#: catalog wiring is theirs; this is the contract).  ``args`` is a
#: human arg sketch; ``phase`` is the clock gate the engine enforces.
COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_home", "aliases": ["arena", "menu"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Living-world home menu (clock, season, wallet)"},
    {"name": "arena_checkin", "aliases": ["checkin", "daily2"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Daily check-in streak (tenant-local day)"},
    {"name": "arena_wallet", "aliases": ["wallet"],
     "args": "", "phase": "24/7", "menu": "wallet",
     "blurb": "Treasury Card: net worth, vault, markets, "
              "property, heat, quick actions"},
    {"name": "arena_deposit", "aliases": ["deposit2"],
     "args": "<amount|all>", "phase": "24/7", "menu": "wallet",
     "blurb": "Deposit clean money to bank"},
    {"name": "arena_withdraw", "aliases": ["withdraw2"],
     "args": "<amount|all>", "phase": "24/7", "menu": "wallet",
     "blurb": "Withdraw from bank"},
    {"name": "arena_interest", "aliases": ["interest"],
     "args": "", "phase": "24/7", "menu": "wallet",
     "blurb": "Claim daily bank interest"},
    {"name": "arena_launder", "aliases": ["launder"],
     "args": "<amount|all>", "phase": "any", "menu": "wallet",
     "blurb": "Launder dirty money (fee + heat)"},
    {"name": "arena_shield", "aliases": ["shield"],
     "args": "", "phase": "any", "menu": "wallet",
     "blurb": "Buy robbery protection"},
    {"name": "arena_work", "aliases": ["shift"],
     "args": "[job]", "phase": "day", "menu": "work_menu",
     "blurb": "Work a day shift (promotions, tax withheld)"},
    {"name": "arena_jobs", "aliases": ["jobs"],
     "args": "", "phase": "day", "menu": "work_menu",
     "blurb": "Job ladder and your level"},
    {"name": "arena_rent", "aliases": ["rent"],
     "args": "", "phase": "24/7", "menu": "work_menu",
     "blurb": "Claim property rent"},
    {"name": "arena_night", "aliases": ["nightlife"],
     "args": "", "phase": "night", "menu": "night_menu",
     "blurb": "Nightlife menu"},
    {"name": "arena_club", "aliases": ["club"],
     "args": "", "phase": "night", "menu": "night_menu",
     "blurb": "Enter the club"},
    {"name": "arena_bottle", "aliases": ["bottle", "bottles"],
     "args": "<bottle>", "phase": "night", "menu": "night_menu",
     "blurb": "Buy a bottle (prestige + spray bonus)"},
    {"name": "arena_party", "aliases": ["party2"],
     "args": "[host|join <id>]", "phase": "night", "menu": "night_menu",
     "blurb": "Host or join a party"},
    {"name": "arena_spray", "aliases": ["spray"],
     "args": "<amount>", "phase": "night", "menu": "night_menu",
     "blurb": "Spray money on the party"},
    {"name": "arena_hustle", "aliases": ["hustle"],
     "args": "", "phase": "night", "menu": "night_menu",
     "blurb": "Hustle for dirty money (heat)"},
    {"name": "arena_heist", "aliases": ["heist2"],
     "args": "", "phase": "night", "menu": "heist_menu",
     "blurb": "Heist crew menu"},
    {"name": "arena_heist_start", "aliases": [],
     "args": "<target>", "phase": "night", "menu": "heist_menu",
     "blurb": "Start a co-op heist lobby"},
    {"name": "arena_heist_join", "aliases": [],
     "args": "<role>", "phase": "night", "menu": "heist_menu",
     "blurb": "Join heist with a role"},
    {"name": "arena_heist_go", "aliases": [],
     "args": "", "phase": "night", "menu": "heist_menu",
     "blurb": "Run the heist"},
    {"name": "arena_rob", "aliases": ["rob2"],
     "args": "<member>", "phase": "night", "menu": "night_menu",
     "blurb": "Rob a wallet (bank is safe, shields bite)"},
    {"name": "arena_snitch", "aliases": ["snitch"],
     "args": "<member>", "phase": "any", "menu": "night_menu",
     "blurb": "Tip enforcement off (fee, raid odds, reward)"},
    {"name": "arena_markets", "aliases": ["markets"],
     "args": "", "phase": "24/7", "menu": "markets_menu",
     "blurb": "Crypto/forex/stocks prices (24/7)"},
    {"name": "arena_buy", "aliases": ["buy_asset"],
     "args": "<asset> <units>", "phase": "24/7", "menu": "markets_menu",
     "blurb": "Buy an asset with clean money"},
    {"name": "arena_sell", "aliases": ["sell_asset"],
     "args": "<asset> <units>", "phase": "24/7", "menu": "markets_menu",
     "blurb": "Sell an asset (tax on profit)"},
    {"name": "arena_portfolio", "aliases": ["portfolio"],
     "args": "", "phase": "24/7", "menu": "markets_menu",
     "blurb": "Holdings and P&L"},
    {"name": "arena_property", "aliases": ["property"],
     "args": "[buy <tier>|sell <id>]", "phase": "24/7",
     "menu": "markets_menu", "blurb": "Rent property"},
    {"name": "arena_season", "aliases": ["season2"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Season, leaderboard, archive"},
    {"name": "arena_gov", "aliases": ["government"],
     "args": "", "phase": "any", "menu": "gov_menu",
     "blurb": "Government menu"},
    {"name": "arena_citizen", "aliases": ["citizen"],
     "args": "<region>", "phase": "any", "menu": "gov_menu",
     "blurb": "Register as a citizen"},
    {"name": "arena_offices", "aliases": ["offices"],
     "args": "", "phase": "any", "menu": "gov_menu",
     "blurb": "President/governors and terms"},
    {"name": "arena_nominate", "aliases": ["nominate"],
     "args": "<office>", "phase": "any", "menu": "gov_menu",
     "blurb": "Stand for office"},
    {"name": "arena_vote", "aliases": ["vote2"],
     "args": "<office> <candidate>", "phase": "any", "menu": "gov_menu",
     "blurb": "Vote in an election"},
    {"name": "arena_referendum", "aliases": ["referendum", "laws"],
     "args": "[propose <law>|vote <id> yes/no]",
     "phase": "any", "menu": "gov_menu",
     "blurb": "Referendums and laws (council barred)"},
    {"name": "arena_tax", "aliases": ["tax"],
     "args": "", "phase": "any", "menu": "gov_menu",
     "blurb": "Current tax rate / holiday"},
    {"name": "arena_passport", "aliases": ["passport"],
     "args": "", "phase": "day", "menu": "passport_menu",
     "blurb": "Passport office (daytime)"},
    {"name": "arena_visa", "aliases": ["visa"],
     "args": "<destination>", "phase": "day", "menu": "passport_menu",
     "blurb": "Visa application (daytime)"},
    {"name": "arena_board", "aliases": ["board_game", "boardgame"],
     "args": "[build [street]|start|state]", "phase": "24/7",
     "menu": "board_menu",
     "blurb": "Devon Board game (24/7); build houses on a "
              "complete colour set"},
    {"name": "arena_board_join", "aliases": [],
     "args": "<game>", "phase": "24/7", "menu": "board_menu",
     "blurb": "Join a board game"},
    {"name": "arena_board_roll", "aliases": [],
     "args": "", "phase": "24/7", "menu": "board_menu",
     "blurb": "Roll the dice"},
    {"name": "arena_board_buy", "aliases": [],
     "args": "", "phase": "24/7", "menu": "board_menu",
     "blurb": "Buy the tile you landed on"},
    {"name": "arena_config", "aliases": ["arena_settings"],
     "args": "<key> <value>", "phase": "any", "menu": "home",
     "blurb": "Group-admin arena config (preset/tz/windows/theme)"},
)


def declared_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in COMMAND_INTENTS]


#: Pre-rename menu/action ids on delivered buttons and live
#: sessions (wave-50 naming): hidden aliases, never minted.
LEGACY_MENU_IDS = {"monopoly_menu": "board_menu"}
LEGACY_ACTION_IDS = {"deposit": "deposit_all",
                     "withdraw": "withdraw_all",
                     "launder": "launder_all",
                     "mono_create": "board_create",
                     "mono_join": "board_join",
                     "mono_roll": "board_roll",
                     "mono_buy": "board_buy",
                     "mono_landlord": "board_landlord",
                     "mono_rent": "board_rent",
                     "monopoly_menu": "board_menu"}


def build_menu(menu_id: str, theme: dict[str, Any] | None = None,
               body: str = "") -> Menu:
    menu_id = LEGACY_MENU_IDS.get(menu_id, menu_id)
    spec = MENUS.get(menu_id) or MENUS["home"]
    theme = theme or {}

    def fill(text: str) -> str:
        for key, value in theme.items():
            text = text.replace("{" + key + "}", str(value))
        return re.sub(r"\{[a-z_]+\}", "", text).strip()

    return Menu(
        id=menu_id if menu_id in MENUS else "home",
        title=fill(str(spec["title"])), body=body,
        actions=[MenuAction(a.id, fill(a.label), a.command,
                            a.phase, fill(a.hint), tuple(a.args))
                 for a in spec["actions"]])


def render_numbered(menu: Menu) -> str:
    lines = [menu.title]
    if menu.body:
        lines.append(menu.body)
    for i, action in enumerate(menu.actions, 1):
        gate = "" if action.phase in ("any", "24/7") \
            else f" ({action.phase})"
        lines.append(f"{i}. {action.label}{gate}")
    lines.append("Reply with a number, or tap a button.")
    return "\n".join(lines)


def truncated_action_ids(menu: Menu,
                         limit: int = WA_LIST_MAX) -> list[str]:
    """Action ids past the bound-spec cap, named — never silently
    dropped.  The interactive spec is capped at WA_LIST_MAX rows,
    so actions past it are not registered, cannot ride bound
    wire-id indirection, and must be omitted by name from bound
    renders (census residual R2); the numbered fallback still
    carries them."""
    return [a.id for a in menu.actions[limit:]]


def menu_interactive_spec(menu: Menu):
    """The menu as a native interactive spec (wave 28): <=3
    actions = NativeFlow quick_reply buttons, wider = a
    single_select list — the living-world-style tappable surface.
    Each action routes to ``arena:<action_id>`` so the existing
    menu-reply dispatch owns the leaf; binding (tenant/room/
    member/expiry) happens in :func:`bind_menu` at send time."""
    from ..social.chat import interactive as ix
    body = (menu.title or "Menu") + (f"\n{menu.body}" if menu.body else "")
    if len(menu.actions) <= WA_BUTTON_MAX:
        return ix.quick_reply_message(body, [
            ix.Action(id=a.id, label=a.label,
                      command=f"arena:{a.id}",
                      description=a.hint)
            for a in menu.actions])
    spec = ix.single_select_message(body, [{
        "title": menu.title[:24],
        "rows": [ix.Action(id=a.id, label=a.label,
                           command=f"arena:{a.id}",
                           description=a.hint,
                           kind=ix.ButtonKind.SINGLE_SELECT)
                 for a in menu.actions[:WA_LIST_MAX]],
    }], button_text="Open menu")
    truncated = truncated_action_ids(menu)
    if truncated:
        from dataclasses import replace
        spec = replace(spec, meta={
            **dict(spec.meta),
            "truncated_action_ids": tuple(truncated),
            "truncation_reason": f"bound_spec_cap_{WA_LIST_MAX}",
        })
    return spec


def bind_menu(menu: Menu, *, tenant: str, room: str, member: str,
              platform: str = "whatsapp", registry=None,
              ttl_s: float = 1800.0, now: float | None = None):
    """Register the menu's interactive spec bound to this
    tenant/room/member (member-scoped: another member's tap is
    refused, taps cannot cross rooms, expiry matches the arena
    menu session).  Returns the BoundInteractive whose wire ids
    the renders carry."""
    from ..social.chat import interactive as ix
    reg = registry if registry is not None else ix.REGISTRY
    return reg.register(menu_interactive_spec(menu), tenant=tenant,
                        room=room, member=member, scope="member",
                        platform=platform, ttl_s=ttl_s, now=now)


def render_whatsapp(menu: Menu, bound=None) -> dict[str, Any]:
    """WhatsApp shape: <=3 quick-reply buttons, else a
    single-select list.  Legacy ``buttons``/``rows`` keys stay for
    existing consumers; ``interactive`` is the native spec render
    (bound wire ids when ``bound`` is given), ``bridge_buttons``
    is the [[label, command]] row form both live bridges accept
    today, and the numbered text always rides as fallback."""
    from ..social.chat import interactive as ix
    text = render_numbered(menu)
    target = bound if bound is not None else menu_interactive_spec(menu)
    native = ix.choose_render(target, "wa-whatsmeow",
                              allow_unverified=True)
    bridge = ix.bridge_buttons(target)
    omitted = truncated_action_ids(menu)
    gaps = [f"action {action_id}: past bound-spec cap "
            f"{WA_LIST_MAX}, numbered fallback only"
            for action_id in omitted]
    if len(menu.actions) <= WA_BUTTON_MAX:
        return {"kind": "buttons", "text": text,
                "buttons": [{"id": f"arena:{a.id}",
                             "title": a.label[:20]}
                            for a in menu.actions],
                "interactive": native, "bridge_buttons": bridge,
                "omitted": [], "gaps": [],
                "bound": bound is not None}
    return {"kind": "list", "text": text,
            "button_text": "Open menu",
            "rows": [{"id": f"arena:{a.id}", "title": a.label[:24],
                      "description": a.hint[:72]}
                     for a in menu.actions[:WA_LIST_MAX]],
            "interactive": native, "bridge_buttons": bridge,
            "omitted": omitted, "gaps": gaps,
            "bound": bound is not None}


def render_telegram(menu: Menu, bound=None) -> dict[str, Any]:
    """Telegram inline keyboard, 2 per row, callback budget checked
    (an over-budget button is omitted by name in ``omitted`` /
    ``gaps``, never truncated or silently dropped).  With a
    bound menu the callback_data is the bound wire id
    (``ix:<token>:<action>``, or ``ix:<token>:~<index>`` by
    indirection when the action id would bust the 47-byte signed
    budget — wave-86 breaker: long carnival/masquerade/seasonal
    child ids sank the whole keyboard), so TG taps get the same
    tenant/member/expiry/exactly-once binding as WhatsApp and
    every bound button fits the signed budget by construction."""
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    omitted: list[str] = []
    omitted_details: list[dict[str, Any]] = []
    gaps: list[str] = []
    registered = ({a.id for a in bound.spec.all_actions()}
                  if bound is not None else None)
    for action in menu.actions:
        if registered is not None and action.id not in registered:
            # Past the bound-spec cap (WA_LIST_MAX): not
            # registered, so no indirection and no tap authority
            # — omit by name even if a short id would fit.
            omitted.append(action.id)
            omitted_details.append({
                "id": action.id,
                "reason": f"past_bound_spec_cap_{WA_LIST_MAX}"})
            gaps.append(
                f"action {action.id}: past bound-spec cap "
                f"{WA_LIST_MAX}, numbered fallback only")
            continue
        data = bound.wire_id(action.id) if bound is not None \
            else f"arena:{action.id}"
        size = len(data.encode())
        if size > TG_CALLBACK_MAX:
            omitted.append(action.id)
            omitted_details.append({
                "id": action.id, "reason": "over_signed_budget",
                "bytes": size, "budget": TG_CALLBACK_MAX})
            gaps.append(
                f"action {action.id}: callback {size} bytes over "
                f"{TG_CALLBACK_MAX}-byte signed budget, "
                "numbered fallback only")
            continue
        row.append({"text": action.label, "callback_data": data})
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    return {"kind": "inline_keyboard", "text": render_numbered(menu),
            "keyboard": rows, "omitted": omitted,
            "omitted_details": omitted_details, "gaps": gaps,
            "bound": bound is not None}


def parse_reply(text: Any, menu: Menu) -> str | None:
    """Resolve a member reply to an action id: a button payload
    (``arena:checkin``), a bare number against the live menu, or an
    exact action id/label.  None = not a menu reply."""
    raw = str(text or "").strip().lstrip("/")
    if not raw:
        return None
    if raw.startswith("ix:"):
        # bound wire id: the registry owns resolution/binding;
        # a plain tail names the menu action, an indirect tail
        # (~<index>, long ids) resolves through the registration
        from ..social.chat.interactive import resolve_wire_action_id
        action_id = resolve_wire_action_id(raw)
        action_id = LEGACY_ACTION_IDS.get(action_id, action_id)
        if action_id in menu.action_ids():
            return action_id
        return None
    if raw.startswith("arena:"):
        action_id = raw.split(":", 1)[1].strip()
        action_id = LEGACY_ACTION_IDS.get(action_id, action_id)
        return action_id if action_id in menu.action_ids() else None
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
