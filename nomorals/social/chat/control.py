"""Control commands: the owner's hands on the machine, from inside a chat.

While `nm chat` is running, the owner types slash-commands — from the local
console, or from the primary partner chat on any platform (a message that
starts with ``/`` and comes from the owner is a command, not conversation).

Commands:

    /help                        what you can do
    /status                      mood, relationship, platforms, autonomy
    /platforms                   per-platform health
    /start <platform>            hot-start a platform in this session
    /stop  <platform>            stop a platform in this session
    /mood                        show the ten dimensions + label
    /mood tired                  force the label (sets its profile's values)
    /mood energy=20 frustration=70   force dimensions directly
    /mood reset                  back to the persona's baselines
    /mode  off|suggest|auto      switch the autonomy mode, live
    /agent adaptive|autonomous|planning   switch the agent modes (combinable, per chat)
    /model [provider [fallback]] switch the model live (no restart, persists)
    /say <platform:chat> text    send a message as her, through the gateway
    /proposals                   pending autonomous messages
    /approve <id>                release a proposal
    /deny    <id>                kill a proposal
    /stage                       show relationship stage + trust
    /stage <stage>               advance/regress explicitly
    /power on <key>              unlock power mode (owner key)
    /power on <id> <passphrase>  unlock power mode (owner seal)
    /power off|status            lock / report
    /search <query>              quick web research + cited summary
    /searchdeep <query>          deep research (power mode)
    /searchleads                 legit paid-task platform report
    /money [scan|list|new]       money-making opportunities hunter
    /searchhist [n]              recent research runs
    /book <topic> [chapters]     writes a real book → PDF, sends it when done
    /book status [slug]          book progress · /book list · /book build <slug>
    /features [name on|off]      feature toggles (arena, vision, search, …)
    /arena [status|run|topics|stream|export|approve|deny]
                                 self-improvement arena control
    /trial [start|save|send|list|rm]
                                 single-account trial credentials
    /devon [free text]           the autonomous dev agent: plans tools, runs
                                 them, and digests a plain-English answer
    /quit                        stop the runtime

Parsing is pure (no I/O, no dependencies on the runtime) so it is fully
testable; dispatch happens in :mod:`nomorals.agents.partner_runtime`.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from ...core.limits import register_cap
from .failures import record_failure

__all__ = ["CONTROL_COMMANDS", "COMMAND_DETAILS", "ControlCommand",
           "parse_control", "PLATFORMS", "help_text", "help_menu", "whatsapp_menu",
           "menu_sections",
           "detailed_help", "capability_brief",
           "list_catalog", "LIST_GROUPS", "LIST_ONELINERS", "GAME_COMMANDS",
           "GAME_START_COMMANDS",
           "PUBLIC_COMMANDS", "PUBLIC_GAME_COMMANDS", "ARENA_COMMANDS",
           "ARENA_DEPARTMENT_COMMANDS", "ARENA_ALL_COMMANDS",
           "ARENA_MENU_COMMANDS",
           "ARENA_LIFE_COMMANDS", "ARENA_EMPIRE_COMMANDS",
           "ARENA_TOURNAMENT_COMMANDS", "ARENA_CARD_COMMANDS",
           "ARENA_DICE_COMMANDS", "ARENA_CANARY_COMMANDS",
           "ARENA_CARNIVAL_COMMANDS",
           "ARENA_GUILD_COMMANDS", "ARENA_MOTION_COMMANDS",
           "ARENA_SAGA_COMMANDS",
           "ARENA_SEASONAL_COMMANDS",
           "DESIGN_COMMANDS",
           "DESIGN_MENU_COMMANDS",
           "FLEET_COMMANDS",
           "caller_may_run", "PEER_ALIAS_COMMANDS",
           "ANTI_LOCK_DOORS", "GSETTINGS_DOORS",
           "command_prefix", "set_command_prefix",
           "COMMAND_PREFIX_CHARS",
           "resolve_peer_alias",
           "CATALOG_COMMANDS", "GROUP_ADMIN_COMMANDS",
           "GROUP_DECISION_COMMANDS", "command_scope",
           "callback_may_run", "private_reply_required",
           "command_audience",
           "callback_command_kind",
           "public_menu_text", "menu_home_text", "register_dynamic_command",
           "unregister_dynamic_command", "dynamic_commands",
           "MAX_STACK_DEPTH", "NON_STACKABLE_COMMANDS", "STACK_DENIAL_REPLY",
           "split_command_stack", "expand_prev_placeholders", "stack_header",
           "start_door",
           "WHATSAPP_UNSUPPORTED_KINDS", "TELEGRAM_CLEANUP_KINDS",
           "UsageError", "DeclaredAction", "PendingInput",
           "PendingInputStore", "USAGE_ERROR_REASONS",
           "usage_error_for", "unknown_command_error",
           "usage_error_from_text", "declared_bare_verbs",
           "declared_bare_verbs_from_usage"]

PLATFORMS = ("telegram", "discord", "whatsapp", "local")

#: Kinds WhatsApp cannot execute at all (owner ruling 2026-11-04:
#: a command the platform cannot run must not sit on that
#: platform's surface).  The mute family's handlers bottom out in
#: the adapter's admin_restrict / admin_unrestrict verbs, and
#: WhatsApp has NO per-person mute — the adapter refuses honestly
#: (the only silences are removing the member, or the whole group
#: set to admins-only; neither is a mute).  The cleanup trio is
#: Telegram-only machinery: it reads Telegram's member list and
#: deleted-account markers, which WhatsApp does not expose at
#: all.  So on WhatsApp these kinds are absent from the menu and
#: from group help, and typing one gets the platform truth at
#: dispatch instead of a failed execution
#: (runtime.handle_control).  Telegram executes them fine; the
#: global catalog is untouched.
WHATSAPP_UNSUPPORTED_KINDS: frozenset[str] = frozenset(
    {"mute", "unmute", "cleanup", "rmdeleted", "rminactive",
     "tag", "bansender", "unbansender", "reactwipe", "boosters",
     "slowmode", "massreport"})

#: The Telegram-only member-cleanup kinds — on WhatsApp they get
#: their own dispatch truth line (see the constant above).
TELEGRAM_CLEANUP_KINDS: frozenset[str] = frozenset(
    {"cleanup", "rmdeleted", "rminactive"})

#: The §16 P5 kinds (member tags, sender-chat ban, reaction
#: wipe, boost intel): Telegram affordances with no WhatsApp
#: equivalent at all — WhatsApp has no member tags, no
#: channel-identity posting to ban, no reaction wipe, and no
#: boost system.  Same treatment as the cleanup trio: absent
#: from WhatsApp menus and group help; typed there, they get
#: the platform truth at dispatch (runtime.handle_control).
TELEGRAM_P5_KINDS: frozenset[str] = frozenset(
    {"tag", "bansender", "unbansender", "reactwipe", "boosters"})

#: Kinds whose GROUP replies are delivered as Telegram
#: ephemeral answers (§16: visible only to the asker and the
#: bot) on the telegram-bot surface — personal state never
#: needs a public audience, and this is a privacy floor: the
#: group's p5 ephemeral switch cannot make it public.  A
#: failed ephemeral attempt falls back to DM, then to a
#: pointer line: it is never silently public.
EPHEMERAL_GROUP_KINDS: frozenset[str] = frozenset({"balance"})

#: wave 87: the commands that start a game directly.  The Social Operator
#: lets these through in EVERY chat (games are social); the Core Mind only
#: adds the natural-language triggers on top, and only in the owner's DMs.
GAME_COMMANDS = (
    # easy
    "wordchain", "hangman", "numberguess", "two_truths", "wyrr", "spy",
    "auction", "trivia",
    # easy (wave G1): engine games that predated direct commands
    "20q", "rps", "digits",
    # medium
    "mafia", "king", "story", "rpg", "market", "duel", "case",
    # alias of /duel (the quiz duel) — resolved to "duel" in
    # _control_game via GAME_ALIASES below
    "quizduel",
    # pvp + raid boss (arena multiplayer)
    "pvp", "raid",
    # ambitious
    "world", "escape", "political",
    # wild (wave 95)
    "poker", "ttt", "bulls", "craps", "memory", "mines", "wordle",
    "bingo",
    # arcade (wave 97)
    "2048", "snake", "connect4", "battleship",
    # arcade (§3C.5 laser-asteroids)
    "laser",
    # arcade (slice 39): clicker / idle
    "clicker",
    # casino (wave 98)
    "blackjack", "roulette", "slots",
    # cards (slice 39): UNO
    "uno",
    # easy (slice 39): guess-the-song (+ its natural-language alias)
    "guesssong", "namethetune",
    # inbox (wave F2): async, one message per turn, no clock
    "gomoku", "reversi", "checkers",
    # puzzles (gamesbooks-1.0)
    "sudoku", "anagram", "cryptogram",
    # math class (procedural maths, adaptive tiers)
    "math",
    # arena gear (persistent equipment)
    "inventory", "equip", "unequip", "repair", "level",
    # battle skills (learnable martial arts)
    "skill",
    # earnable titles (arena flair)
    "title",
    # RPG attributes (strength/stamina/mana/intelligence)
    "stats",
    # daily hunt (double-XP arena challenge)
    "daily",
    # per-game mastery tiers (non-arena depth: ranks, unlocks)
    "mastery",
    # player-to-player gifting (coins, gear, items — with confirmation)
    "gift",
)

#: Direct-command aliases for engine games: the key is the typed
#: command, the value the engine game it starts. ``_control_game``
#: resolves these before dispatch so /quizduel starts the quiz duel
#: ("duel") instead of erroring on an unknown game.
GAME_ALIASES: dict[str, str] = {
    "quizduel": "duel",
    "namethetune": "guesssong",
}

#: The GAME_COMMANDS kinds that :meth:`PartnerRuntime.handle_control`
#: dispatches through its generic game branch (``_control_game``) rather
#: than an explicit branch. The excluded kinds all have their own
#: explicit ``handle_control`` branch (math, inventory/equip/unequip/
#: repair, level, skill, title, stats, daily, mastery, gift). The
#: any-chat path in ``_on_message`` handles ALL of GAME_COMMANDS before
#: ``handle_control`` ever sees them; this set exists so
#: ``handle_control`` stays total for direct callers (stacks, console,
#: tour/heal probes) and so the tour can skip exactly these — starting
#: a game is interactive state, never a read-only probe.
GAME_START_COMMANDS: frozenset[str] = frozenset(
    k for k in GAME_COMMANDS
    if k not in {"math", "inventory", "equip", "unequip", "repair", "level",
                 "skill", "title", "stats", "daily", "mastery", "gift"}
)

#: The 53 living-world arena primaries (wave 28 + fun/deeper wave 37): public-first,
#: multi-tenant — every group/DM tenant runs its own world, the
#: engine enforces phase/role law in-room (arena_config is
#: group-admin there, never a blanket owner gate).  Bare verbs are
#: NOT registered (they collide with existing kinds); the
#: ``/arena <verb>`` namespace routes through the same dispatch
#: (arena.binding), preserving PvP/content ``/arena`` verbs.
#: Pinned against arena.commands.catalog_entries() by tests.
ARENA_COMMANDS: tuple[str, ...] = (
    "arena_home", "arena_checkin", "arena_wallet", "arena_deposit",
    "arena_withdraw", "arena_interest", "arena_launder", "arena_shield",
    "arena_work", "arena_jobs", "arena_rent", "arena_night",
    "arena_club", "arena_bottle", "arena_party", "arena_spray",
    "arena_hustle", "arena_heist", "arena_heist_start", "arena_heist_join",
    "arena_heist_go", "arena_rob", "arena_snitch", "arena_markets",
    "arena_buy", "arena_sell", "arena_portfolio", "arena_property",
    "arena_season", "arena_gov", "arena_citizen", "arena_offices",
    "arena_nominate", "arena_vote", "arena_referendum", "arena_tax",
    "arena_passport", "arena_visa", "arena_board", "arena_board_join",
    "arena_board_roll", "arena_board_buy", "arena_config",
    # wave 37: fun (wave 36) + deeper intents, integrator-wired
    "arena_fun", "arena_minigame", "arena_minigame_answer", "arena_streak", "arena_theme", "arena_fun_event", "arena_season_arc", "arena_coop", "arena_duel", "arena_fonts",
    "arena_festival", "arena_chronicle", "arena_world_map", "arena_design_audit",
    "arena_today", "arena_claim", "arena_journey", "arena_poster",
)

#: Wave-30: the 60 department primaries (quests/careers,
#: land, combat, justice/vaults, markets/casino, world) — same
#: public-first multi-tenant law as the core 43; departments
#: enforce phase/role/admin law in-room.  Bare verbs are NOT
#: registered (collisions: build/bail/ticket/bunker/slots/news/
#: world…); the ``/arena <verb|alias>`` namespace routes through
#: arena.binding + DepartmentHub.  Pinned against
#: arena.departments.DEPARTMENT_KINDS by tests.
ARENA_DEPARTMENT_COMMANDS: tuple[str, ...] = (
    'arena_quest', 'arena_quickstart', 'arena_register',
    'arena_paycheck', 'arena_promotion', 'arena_depart', 'arena_return',
    'arena_land', 'arena_districts', 'arena_plots', 'arena_buyland',
    'arena_build', 'arena_buildall', 'arena_giftland', 'arena_sellland',
    'arena_buylisted', 'arena_myplots', 'arena_collectrent',
    'arena_blackmarket', 'arena_landbarons', 'arena_landconfig',
    'arena_combat', 'arena_boss', 'arena_boss_join',
    'arena_boss_strike', 'arena_contracts', 'arena_armoury',
    'arena_hire', 'arena_troops',
    'arena_clash', 'arena_ring', 'arena_ring_join', 'arena_ring_bust',
    'arena_defense', 'arena_jail', 'arena_bail', 'arena_appeal',
    'arena_pardon', 'arena_council', 'arena_decree', 'arena_ticket',
    'arena_bunker', 'arena_safe', 'arena_offshore', 'arena_wire',
    'arena_casino', 'arena_slots', 'arena_odds', 'arena_crash',
    'arena_rich_list', 'arena_news', 'arena_kingmakers', 'arena_world',
    'arena_register_world', 'arena_travel', 'arena_relocate',
    'arena_passport2', 'arena_visa2', 'arena_pass', 'arena_titles'
)
#: Wave-33 Life Sim primaries (13) — same public-first
#: multi-tenant law; the department enforces needs/career/
#: politics law in-room.  Bare aliases are NOT registered
#: (/life, /market… belong to existing kinds); the
#: ``/arena <verb|alias>`` namespace routes through
#: arena.binding + DepartmentHub.  Pinned against
#: arena.departments.LIFE_KINDS by tests.
ARENA_LIFE_COMMANDS: tuple[str, ...] = (
    'arena_life', 'arena_life_needs', 'arena_life_career',
    'arena_life_study', 'arena_life_gigs', 'arena_life_market',
    'arena_life_home', 'arena_life_business', 'arena_life_transport',
    'arena_life_bank', 'arena_life_missions', 'arena_life_gems',
    'arena_life_politics',
)
#: Wave-49 Empire primaries (24) — same public-first
#: multi-tenant law; the department enforces council/admin/
#: checkout-owner law in-room and the Paystack leg is
#: fake/sandbox, labelled.  Bare verbs are NOT registered
#: (/work, /land, /pass… belong to existing kinds); the
#: ``/arena empire*`` namespace routes through
#: arena.binding + DepartmentHub.  Pinned against
#: arena.departments.EMPIRE_KINDS + the wave-48 integrator
#: bundle by tests.
ARENA_EMPIRE_COMMANDS: tuple[str, ...] = (
    'arena_empire', 'arena_empire_work', 'arena_empire_paytax',
    'arena_empire_transport', 'arena_empire_garage', 'arena_empire_promotion',
    'arena_empire_quest', 'arena_empire_collect', 'arena_empire_deposit',
    'arena_empire_land', 'arena_empire_auction', 'arena_empire_rentinfo',
    'arena_empire_pass', 'arena_empire_checkout', 'arena_empire_bunker',
    'arena_empire_safe', 'arena_empire_council', 'arena_empire_decree',
    'arena_empire_hub', 'arena_empire_mercenary',
    'arena_empire_vest', 'arena_empire_mine',
    'arena_empire_index', 'arena_empire_bail',
)
#: Wave-33 Design/UX primaries (6: /design + the five declared
#: design.* actions) — public-first, per-tenant identity;
#: compose() rides a fake sender until live proof, and replies
#: say so.  Pinned against design_wiring.DESIGN_KINDS by tests.
#: Wave-51 Championship primaries (8) — same public-first
#: multi-tenant law; any stranger may view/enter/back, only
#: the room's owner/admin may force/cancel (enforced in-room).
#: Bare cup aliases are NOT registered; the ``/arena
#: tournament*|cup*`` namespace routes through arena.binding
#: + DepartmentHub.  Pinned against
#: arena.departments.TOURNAMENT_KINDS + the wave-50 bundle.
ARENA_TOURNAMENT_COMMANDS: tuple[str, ...] = (
    'arena_tournament', 'arena_tournament_enter',
    'arena_tournament_withdraw', 'arena_tournament_bet',
    'arena_tournament_tactic', 'arena_tournament_bracket',
    'arena_tournament_honours', 'arena_tournament_advance',
)
#: Wave-51 Card Atelier primaries (3) — read-only generated
#: card surfaces, public-first; the photo packet is code-
#: rendered (PNG or labelled absence), live photo/tap proof
#: owed.  Bare land/rich_list verbs are NOT registered; the
#: ``/arena land_card|rich_list_card|tournament_card``
#: namespace routes through arena.binding + DepartmentHub.
#: Pinned against arena.departments.CARD_KINDS + the wave-50
#: atelier bundle by tests.
ARENA_CARD_COMMANDS: tuple[str, ...] = (
    'arena_land_card', 'arena_rich_list_card',
    'arena_tournament_card',
)
#: Dice table primary (1) — the Rich List card's declared
#: intent, now a real leaf: public-first, per-tenant, sparks
#: on the canonical ledger, disclosed edge, fair-RNG audit.
#: Bare dice is NOT registered; the ``/arena dice`` namespace
#: routes through arena.binding + DepartmentHub.  Pinned
#: against arena.departments.DICE_KINDS + dice bundle by tests.
ARENA_DICE_COMMANDS: tuple[str, ...] = (
    'arena_dice',
)
#: Hack-mas canary primary (1) — judge-sabotage demo door:
#: public-first, per tenant+member scoped artifact, every
#: reply opens canary_home buttons + numbered.  Bare canary
#: is NOT registered; the ``/arena canary`` namespace routes
#: through arena.binding + DepartmentHub.  Pinned against
#: arena.departments.CANARY_KINDS by tests.
ARENA_CANARY_COMMANDS: tuple[str, ...] = (
    'arena_canary',
)
#: Wave-54 Carnival (8) + Guilds (9) + Motion Cards (2):
#: public-first multi-tenant, menu-opening, in-room authority.
ARENA_CARNIVAL_COMMANDS: tuple[str, ...] = ('arena_carnival', 'arena_carnival_pass', 'arena_carnival_stalls', 'arena_carnival_games', 'arena_carnival_shows', 'arena_carnival_quest', 'arena_carnival_board', 'arena_carnival_advance')
ARENA_GUILD_COMMANDS: tuple[str, ...] = ('arena_guild', 'arena_guild_found', 'arena_guild_join', 'arena_guild_leave', 'arena_guild_treasury', 'arena_guild_quests', 'arena_guild_war', 'arena_guild_diplomacy', 'arena_guild_board')
ARENA_MOTION_COMMANDS: tuple[str, ...] = ('festival_card', 'arena_moment_card')
#: Wave-55 Saga primaries (5) — wave-46 department integrated
#: at last: public-first, menu-opening, chapter-bound stance
#: taps.  Pinned against arena.departments.SAGA_KINDS +
#: arena.binding.SAGA_KINDS by tests.
ARENA_SAGA_COMMANDS: tuple[str, ...] = (
    'arena_saga', 'arena_saga_choose', 'arena_saga_rep',
    'arena_saga_npc', 'arena_saga_history')
#: Wave-56/57 Living Seasonal primaries (16 = 9 + 7 deep)
#: — worldwide
#: calendars per tenant locale/timezone/traditions, generated
#: events, hidden achievements/titles: public-first,
#: menu-opening, dynamic join/equip taps.  Pinned against
#: arena.departments.SEASONAL_KINDS + arena.binding
#: SEASONAL_KINDS by tests.
ARENA_SEASONAL_COMMANDS: tuple[str, ...] = (
    'arena_seasonal', 'arena_seasonal_calendar',
    'arena_seasonal_next', 'arena_seasonal_join',
    'arena_seasonal_random', 'arena_seasonal_stage',
    'arena_seasonal_titles', 'arena_seasonal_board',
    'arena_christmas_eve',
    'arena_seasonal_arc', 'arena_seasonal_combo',
    'arena_seasonal_personal', 'arena_seasonal_economy',
    'arena_seasonal_countdown', 'arena_seasonal_chain',
    'arena_seasonal_traditions')
#: Devon living-floor primaries (28): live exchange NGN leverage,
#: nuke/insurance/bunker/ICU, inflation shop quick-buy,
#: state-aware support, land by country. Public-first.
ARENA_FLOOR_COMMANDS: tuple[str, ...] = (
    'arena_floor_crypto', 'arena_floor_forex',
    'arena_floor_stocks', 'arena_floor_buycrypto',
    'arena_floor_sellcrypto', 'arena_floor_trade',
    'arena_floor_portfolio', 'arena_floor_shop',
    'arena_floor_buy', 'arena_floor_buyland',
    'arena_floor_land', 'arena_floor_rent', 'arena_floor_nuke',
    'arena_floor_bunker', 'arena_floor_heal',
    'arena_floor_treatment', 'arena_floor_discharge',
    'arena_floor_support', 'arena_floor_tickets',
    'arena_floor_wallet', 'arena_floor_deposit',
    'arena_floor_withdraw', 'arena_floor_safe',
    'arena_floor_rob', 'arena_floor_shoot', 'arena_floor_fish',
    'arena_floor_mine', 'arena_floor_grant',
    'arena_floor_military', 'arena_floor_hire', 'arena_floor_armoury', 'arena_floor_clash', 'arena_floor_bankheist', 'arena_floor_bail', 'arena_floor_lockdown', 'arena_floor_patrol', 'arena_floor_ngx', 'arena_floor_build', 'arena_floor_paytax', 'arena_floor_lands', 'arena_floor_help', 'arena_floor_menu', 'arena_floor_register', 'arena_floor_daily', 'arena_floor_weekly', 'arena_floor_claim', 'arena_floor_checkin', 'arena_floor_quest', 'arena_floor_work', 'arena_floor_jobs', 'arena_floor_apply', 'arena_floor_loan', 'arena_floor_repay', 'arena_floor_crash', 'arena_floor_rain', 'arena_floor_grab', 'arena_floor_odds', 'arena_floor_matchbet', 'arena_floor_family', 'arena_floor_marry', 'arena_floor_acceptmarry', 'arena_floor_date', 'arena_floor_adopt', 'arena_floor_divorce', 'arena_floor_states', 'arena_floor_gov', 'arena_floor_passport', 'arena_floor_visa', 'arena_floor_fly', 'arena_floor_vote', 'arena_floor_council', 'arena_floor_warden', 'arena_floor_nightshield', 'arena_floor_activeworks', 'arena_floor_postwork', 'arena_floor_dowork', 'arena_floor_cancelwork', 'arena_floor_hangar', 'arena_floor_buyjet', 'arena_floor_buyyacht', 'arena_floor_buyisland', 'arena_floor_crate', 'arena_floor_opencrate', 'arena_floor_lore', 'arena_floor_map', 'arena_floor_shards',
    'arena_floor_notes', 'arena_floor_antibadword', 'arena_floor_addbadword', 'arena_floor_delbadword', 'arena_floor_listbannedwords', 'arena_floor_threads', 'arena_floor_docai', 'arena_floor_emojimix', 'arena_floor_logo', 'arena_floor_define', 'arena_floor_country', 'arena_floor_movieinfo', 'arena_floor_asawo', 'arena_floor_club', 'arena_floor_beg', 'arena_floor_clanshield', 'arena_floor_clanheat', 'arena_floor_rr', 'arena_floor_scamraid', 'arena_floor_rumour', 'arena_floor_lowkey', 'arena_floor_bank', 'arena_floor_cars', 'arena_floor_cashout', 'arena_floor_cf', 'arena_floor_cityheist', 'arena_floor_dare', 'arena_floor_devjoke', 'arena_floor_dice', 'arena_floor_eightball', 'arena_floor_exit', 'arena_floor_flip', 'arena_floor_forcesurrender', 'arena_floor_gameshop', 'arena_floor_guess', 'arena_floor_hack', 'arena_floor_hospital', 'arena_floor_img', 'arena_floor_insurance', 'arena_floor_jail', 'arena_floor_leaderboard', 'arena_floor_livescore', 'arena_floor_loveserver', 'arena_floor_mathgame', 'arena_floor_move', 'arena_floor_nextmatch', 'arena_floor_pardon', 'arena_floor_quoteofday', 'arena_floor_rank', 'arena_floor_roll', 'arena_floor_roseday', 'arena_floor_run', 'arena_floor_scamhunt', 'arena_floor_secrets', 'arena_floor_sell', 'arena_floor_shayari', 'arena_floor_ship', 'arena_floor_spray', 'arena_floor_surrender', 'arena_floor_tictactoe', 'arena_floor_topgamers', 'arena_floor_transfer', 'arena_floor_truth', 'arena_floor_tweet', 'arena_floor_urban', 'arena_floor_settlematch', 'arena_floor_hug', 'arena_floor_kiss', 'arena_floor_slap', 'arena_floor_bite', 'arena_floor_pat', 'arena_floor_poke', 'arena_floor_cuddle', 'arena_floor_dance', 'arena_floor_wave', 'arena_floor_wink', 'arena_floor_blush', 'arena_floor_cry', 'arena_floor_happy', 'arena_floor_sleep', 'arena_floor_smile', 'arena_floor_smug', 'arena_floor_stare', 'arena_floor_tickle', 'arena_floor_punch', 'arena_floor_smack', 'arena_floor_compliment', 'arena_floor_flirt', 'arena_floor_glance', 'arena_floor_goodnight', 'arena_floor_insult', 'arena_floor_roast', 'arena_floor_simp', 'arena_floor_stupid', 'arena_floor_cheers', 'arena_floor_bonk', 'arena_floor_bully', 'arena_floor_cringe', 'arena_floor_facepalm', 'arena_floor_feed', 'arena_floor_handhold', 'arena_floor_highfive', 'arena_floor_kill', 'arena_floor_lick', 'arena_floor_nom', 'arena_floor_pout', 'arena_floor_yeet', 'arena_floor_awoo', 'arena_floor_baka', 'arena_floor_wasted', 'arena_floor_animechar', 'arena_floor_youtubemedia', 'arena_floor_acertijo', 'arena_floor_addcash', 'arena_floor_givecash', 'arena_floor_adv', 'arena_floor_alive', 'arena_floor_animuquote', 'arena_floor_answer', 'arena_floor_antidisrespect', 'arena_floor_antigames', 'arena_floor_blur', 'arena_floor_boooooooot', 'arena_floor_bountydrop', 'arena_floor_claimbounty', 'arena_floor_buyvip', 'arena_floor_cap', 'arena_floor_claimjackpot', 'arena_floor_megajackpot', 'arena_floor_clean', 'arena_floor_coffee', 'arena_floor_confirm', 'arena_floor_cancel', 'arena_floor_dailycap', 'arena_floor_del', 'arena_floor_delvoice', 'arena_floor_forbeslist', 'arena_floor_globallb', 'arena_floor_groupstatus', 'arena_floor_invitebonus', 'arena_floor_iplookup', 'arena_floor_kingmaker', 'arena_floor_kingmakers', 'arena_floor_livematch', 'arena_floor_mathfact', 'arena_floor_sciencefact', 'arena_floor_pelicula', 'arena_floor_ref', 'arena_floor_remove', 'arena_floor_respectwatch', 'arena_floor_reward', 'arena_floor_rvo', 'arena_floor_savestatus', 'arena_floor_score', 'arena_floor_scores', 'arena_floor_speed', 'arena_floor_stackoverflow', 'arena_floor_stsexclude', 'arena_floor_stsinclude', 'arena_floor_switchfake', 'arena_floor_tier', 'arena_floor_vo', 'arena_floor_waste', 'arena_floor_fakemode', 'arena_floor_myschedules', 'arena_floor_schedule', 'arena_floor_unschedule', 'arena_floor_setchannel', 'arena_floor_sniff', 'arena_floor_stealthsend', 'arena_floor_targetregion', 'arena_floor_torchvoice', 'arena_floor_sora', 'arena_floor_purge4h', 'arena_floor_tagnotadmin', 'arena_floor_warnings', 'arena_floor_devonai', 'arena_floor_play', 'arena_floor_leave', 'arena_floor_season', 'arena_floor_heist', 'arena_floor_taxes', 'arena_floor_apk', 'arena_floor_modmake', 'arena_floor_travel', 'arena_floor_buypassport', 'arena_floor_torchpass', 'arena_floor_anticall', 'arena_floor_antichannel', 'arena_floor_antigroupstatus', 'arena_floor_antiviewchannel', 'arena_floor_sellplot', 'arena_floor_giftplot', 'arena_floor_upgrade', 'arena_floor_bridgequeue', 'arena_floor_councilspend',
    'arena_floor_dashboard', 'arena_floor_landmap', 'arena_floor_bridgedrain', 'arena_floor_provision',
    'arena_floor_buybot', 'arena_floor_redeem', 'arena_floor_webdashboard',
    'arena_floor_slots', 'arena_floor_slotodds',
    'arena_floor_embassy', 'arena_floor_appeal', 'arena_floor_stamps', 'arena_floor_travelhistory',
    'arena_floor_mathboard',
    'arena_floor_pres', 'arena_floor_referendum', 'arena_floor_impeach', 'arena_floor_debate',
)
DESIGN_COMMANDS: tuple[str, ...] = (
    'design', 'design_identity', 'design_card', 'design_audit',
    'design_benchmark', 'design_preview', 'design_tokens',
    'design_checklist',
)
DESIGN_MENU_COMMANDS: frozenset[str] = frozenset(DESIGN_COMMANDS)
#: Wave-57 Browser Fleet primary (1): hand Devon a link and it fans
#: out in parallel to the owner's independent own/disposable
#: accounts (owner lane, instant stop/health subverbs).  Owner-only
#: (credentials): deliberately absent from PUBLIC_COMMANDS, so
#: command_scope is personal on every surface and the reply routes
#: private from groups.  Pinned against
#: fleet_command.FLEET_KINDS by tests.
FLEET_COMMANDS: tuple[str, ...] = ('fleet',)
#: Pre-rename empire command names (wave 49 naming): hidden
#: aliases resolving to the same leaf in parse_control /
#: command_scope — never in the catalog, help, or menus.
LEGACY_COMMAND_ALIASES: dict[str, str] = {
    kind.replace("arena_empire", "arena_septorch"): kind
    for kind in ARENA_EMPIRE_COMMANDS}
# Wave-50 naming: pre-rename rich-list/board primaries, hidden.
LEGACY_COMMAND_ALIASES.update({
    # Plural forms of the museum/library/artifact surfaces — the
    # owner types the plural, the singular kind runs (hidden like
    # every legacy alias: never in the catalog, help, or menus).
    # Gate: aliases resolve to the singular kind, so the owner-only
    # personal scope of museum/library/artifact applies unchanged;
    # plurals are not public and add no census command.
    "museums": "museum",
    "libraries": "library",
    "artifacts": "artifact",
    "arena_floor_septorchai": "arena_floor_devonai",
    "arena_forbes": "arena_rich_list",
    "arena_monopoly": "arena_board",
    "arena_monopoly_join": "arena_board_join",
    "arena_monopoly_roll": "arena_board_roll",
    "arena_monopoly_buy": "arena_board_buy",
})

#: Peer-bot muscle-memory doors (WhatsApp-bot parity sweep,
#: 2026-12-27): words people type from other bots, resolved at
#: parse time onto the Devon department that already owns the
#: capability — never a parallel surface. Hidden like legacy
#: aliases (no catalog/menu/census entry); the resolved kind's
#: scope and authority apply unchanged, so an alias can never
#: widen who may run the underlying command. Conversion
#: doors (tovn/toimg/remini) resolve onto the convert
#: department's own verbs.
#: Anti-media group-mode doors -> the media-lock kind each one
#: switches.  Enforcement already lives in the group defense
#: organ (``MEDIA_LOCK_KINDS`` in group_defense: a locked kind
#: is struck on the shared spine by its action); these doors
#: only give the peer-bot spelling a way in, exactly like
#: antilink -> the links lock.
ANTI_LOCK_DOORS: dict[str, str] = {
    "antilink": "links",
    "antiimage": "photos",
    "antivideo": "videos",
    "antisticker": "stickers",
    "antigif": "gifs",
    "antiaudio": "audio",
    "antivoice": "voice",
    "antidoc": "documents",
}

#: Group-protection peer doors -> the /gsettings head each one
#: switches.  Enforcement already lives in the group settings
#: department (word_filters/filter_action, welcome/goodbye
#: switches, flood limit/action); these doors only give the
#: peer-bot spelling a way in, exactly like antidelete.
GSETTINGS_DOORS: dict[str, str] = {
    "welcome": "welcome",
    "goodbye": "goodbye",
    "antispam": "flood",
}

PEER_ALIAS_COMMANDS: frozenset[str] = frozenset({
    "antidelete", "tomp3", "ytmp3", "savestatus",
    "antibadword", "addbadword", "delbadword",
    "audsticker", "prvset", "readreceipt", "setpp",
    "setwelcome", "setgoodbye", "vn2text",
    "pending", "joinreq", "joinrequests",
    "approveall", "declineall", "rejectall",
    "tovn", "toimg", "remini",
    "chatbot", "autoreply", "bc", "q", "s", "bgremove",
    "tr", "qrcode", "song", "dl", "everyone", "warnings",
    "resetwarn", "runtime", "uptime", "speed", "bug",
    "imagine", "resetallwarns", "clearallwarns",
    "attp", "take", "lyrics", "antiflood",
    "alive", "ssweb", "tldr", "emojimix", "open", "close",
} | ANTI_LOCK_DOORS.keys() | GSETTINGS_DOORS.keys())


def resolve_peer_alias(kind: str, tail: str = "") -> tuple[str, str] | None:
    """(kind, tail) a peer-bot alias door resolves to, or None.

    anti<media> [on|off|<action>] -> that media kind's lock
    (antilink/antiimage/antivideo/antisticker/antigif/
    antiaudio/antivoice/antidoc; bare shows the group's
    locks); antidelete [on|off|mode ...] -> the group defense
    toggle; tomp3 -> the replied video's audio conversion;
    ytmp3 <url> -> the downloader's audio want; savestatus
    [id] -> the saved statuses the status_saving sweep already
    keeps (owner-only via /pair, exactly like the department
    itself).
    antibadword [add|remove <word>|clear|action <a>] -> the
    group word filter (bare shows group settings, filters
    counted there); addbadword/delbadword <word> -> filter
    add/remove; welcome/goodbye [on|off] -> the greeting
    switches; antispam [<n>|mode <a>|duration <d>] -> the
    flood limit (no off: the flood guard always stands, the
    limit is what moves — an unknown tail earns the
    department's own usage, never a fake off); vn2text ->
    the transcription department, which reads the replied
    voice note's bytes when no path is given.
    pending/joinreq [approve|decline|ask ...] -> the §28 admin
    join queue (/joinq, group-admin scope unchanged);
    approveall -> joinq approve all; declineall/rejectall ->
    joinq decline all; tovn -> replied audio as voice note;
    toimg -> replied sticker as PNG; remini -> replied photo
    classical enhance rung.
    """
    kind = str(kind or "").strip().lower()
    tail = str(tail or "").strip()
    if kind in ANTI_LOCK_DOORS:
        lock_kind = ANTI_LOCK_DOORS[kind]
        word = tail.split()[0].lower() if tail else ""
        if not word:
            return "locks", ""
        if word == "off":
            return "unlock", lock_kind
        if word == "on":
            return "lock", lock_kind
        return "lock", f"{lock_kind} {tail}"
    if kind == "antidelete":
        return "gsettings", ("antidelete " + tail).strip()
    if kind == "antibadword":
        if not tail:
            return "gsettings", ""
        return "gsettings", ("filter " + tail).strip()
    if kind == "addbadword":
        return "gsettings", ("filter add " + tail).strip()
    if kind == "delbadword":
        return "gsettings", ("filter remove " + tail).strip()
    if kind in GSETTINGS_DOORS:
        return "gsettings", (GSETTINGS_DOORS[kind] + " "
                             + tail).strip()
    if kind == "tomp3":
        return "convert", "mp4-to-mp3"
    if kind == "ytmp3":
        if tail and tail.split()[-1].lower() != "audio":
            tail = f"{tail} audio"
        return "download", tail
    if kind == "savestatus":
        return "pair", ("saved " + tail).strip()
    if kind in ("pending", "joinreq", "joinrequests"):
        return "joinq", tail
    if kind == "approveall":
        return "joinq", "approve all"
    if kind in ("declineall", "rejectall"):
        return "joinq", "decline all"
    # Peer-gaps batch 3 (audit on fcfa0296, after the antimedia/
    # autodl/joinreq/nextgaps/peergaps2 sibling batches): exact
    # departments only. audsticker -> the audio-sticker maker;
    # prvset -> the privacy organ; readreceipt [value] -> its
    # readreceipts category (platform vocabulary rides through,
    # out-of-vocabulary refuses in the department's own words;
    # bare shows the privacy truth); setpp -> myprofile photo
    # (reply-to-picture / remove ride through). setwelcome/
    # setgoodbye on|off -> the group welcome/goodbye switches;
    # any other tail shows the group-settings truth — there is
    # no custom-text setter grammar yet, so the door never
    # pretends text was set. Named absent, doors onto nothing
    # or onto a different capability would be fake: getpp/
    # fullpp (no profile-pic fetch; /pp is couplepp),
    # (setprefix landed separately).
    if kind == "audsticker":
        return "audiosticker", tail
    if kind == "prvset":
        return "privacy", tail
    if kind == "readreceipt":
        if tail:
            return "privacy", f"readreceipts {tail}"
        return "privacy", ""
    if kind == "setpp":
        return "myprofile", ("photo " + tail).strip()
    if kind in ("setwelcome", "setgoodbye"):
        word = tail.split()[0].lower() if tail else ""
        name = kind[3:]  # welcome | goodbye
        if word in ("on", "off") and len(tail.split()) == 1:
            return "gsettings", f"{name} {word}"
        if tail:
            return "gsettings", f"{name} {tail}"
        return "gsettings", ""
    if kind == "vn2text":
        return "stt", tail
    if kind == "tovn":
        return "convert", "audio-to-voice-note"
    if kind == "toimg":
        return "convert", "sticker-to-image"
    if kind == "remini":
        return "convert", "enhance-image"
    # Chatbot semantics: the group conversational switch.
    # chatbot/autoreply [on|off] -> this group's chatbot
    # setting (admins, via gsettings): ON means Devon answers
    # plain group messages conversationally, not only when
    # addressed by name/mention/reply. Bare shows the truth.
    if kind in ("chatbot", "autoreply"):
        return "gsettings", ("chatbot " + tail).strip()
    _simple = {
        "bc": "broadcast", "q": "quote", "s": "sticker",
        "bgremove": "removebg", "tr": "translate",
        "qrcode": "qr", "song": "play", "dl": "download",
        "everyone": "tagall", "warnings": "strikes",
        "resetwarn": "resetwarns", "bug": "report",
        "imagine": "image",
    }
    if kind in _simple:
        return _simple[kind], tail
    if kind in ("runtime", "uptime", "speed"):
        return "ping", ""
    if kind in ("resetallwarns", "clearallwarns"):
        return "resetwarns", "all"
    # Peer-gaps batch 2: attp -> the sticker maker (words become
    # a sticker; no animated-text claim), take -> steal (claim
    # the replied sticker/GIF into her library, tail = tags),
    # lyrics -> the player's lyrics verb, the badword trio ->
    # the floor's banned-word organ, antiflood -> the group
    # flood limit (digit/mode/duration ride through; bare/on/
    # off show the group settings truth — the department has
    # no flood off-switch, so the door never fakes one).
    if kind == "attp":
        return "sticker", tail
    if kind == "take":
        return "steal", tail
    if kind == "lyrics":
        return "play", ("lyrics " + tail).strip()
    if kind == "antiflood":
        word = tail.split()[0].lower() if tail else ""
        if word.isdigit() or word in ("mode", "duration"):
            return "gsettings", f"flood {tail}"
        return "gsettings", ""
    # Next-gaps wave: alive -> ping (her condition), ssweb ->
    # webshot (page screenshot), tldr -> the floor summarizer,
    # emojimix -> the floor mixer, close/open -> lock/unlock
    # ALL content kinds (no bridge verb sets admins-only send,
    # so plain text still flows — never dressed as a mute).
    if kind == "alive":
        return "ping", ""
    if kind == "ssweb":
        return "webshot", tail
    if kind == "tldr":
        return "arena_floor_docai", tail
    if kind == "emojimix":
        return "arena_floor_emojimix", tail
    if kind == "close":
        return "lock", "all"
    if kind == "open":
        return "unlock", "all"
    return None

ARENA_ALL_COMMANDS: tuple[str, ...] = \
    ARENA_COMMANDS + ARENA_DEPARTMENT_COMMANDS \
    + ARENA_LIFE_COMMANDS + ARENA_EMPIRE_COMMANDS \
    + ARENA_TOURNAMENT_COMMANDS + ARENA_CARD_COMMANDS \
    + ARENA_DICE_COMMANDS + ARENA_CANARY_COMMANDS \
    + ARENA_CARNIVAL_COMMANDS \
    + ARENA_GUILD_COMMANDS + ARENA_MOTION_COMMANDS \
    + ARENA_SAGA_COMMANDS + ARENA_SEASONAL_COMMANDS \
    + ARENA_FLOOR_COMMANDS
#: Arena primaries whose reply opens a button/list menu
#: (numbered text always rides as the body).
ARENA_MENU_COMMANDS: frozenset[str] = frozenset({
    "arena_home", "arena_night", "arena_heist", "arena_gov",
    'arena_boss', 'arena_bunker', 'arena_casino', 'arena_combat',
    'arena_contracts', 'arena_armoury', 'arena_hire',
    'arena_council', 'arena_defense',
    'arena_districts', 'arena_jail', 'arena_land', 'arena_odds',
    'arena_pass', 'arena_quest', 'arena_quickstart', 'arena_ring',
    'arena_safe', 'arena_ticket', 'arena_world', 'arena_life',
    # wave 49: every Empire reply opens its menu
    *ARENA_EMPIRE_COMMANDS,
    # wave 51: every Championship reply opens its dynamic menu
    *ARENA_TOURNAMENT_COMMANDS,
    # wave 51: every Card Atelier reply opens its card menu
    *ARENA_CARD_COMMANDS,
    # dice table: every reply opens its stake-button menu
    *ARENA_DICE_COMMANDS, *ARENA_CANARY_COMMANDS,
    *ARENA_CARNIVAL_COMMANDS,
    *ARENA_GUILD_COMMANDS, *ARENA_MOTION_COMMANDS,
    *ARENA_SAGA_COMMANDS, *ARENA_SEASONAL_COMMANDS,
    *ARENA_FLOOR_COMMANDS,
    # wave 55: board replies open board_menu (incl. refusals)
    "arena_board", "arena_board_join", "arena_board_roll",
    "arena_board_buy",
    # wave 55: Rich List/news/kingmakers open markets menu
    "arena_rich_list", "arena_news", "arena_kingmakers"})

#: The public BotFather command list — the ONLY commands a non-owner
#: may run on the public Telegram bot. Owner-only commands stay hidden
#: from the menu AND denied by :func:`caller_may_run`.
#:
#: ⚠️  TENTATIVE — the 48 game commands below are a RECONSTRUCTION
#: (easy 8 + G1 3 + medium 7 + ambitious 3 + wild 8 incl. bingo +
#: arcade 6 incl. clicker + cards 1 (uno) + party 1 (guesssong) +
#: casino 3 + inbox 3 + puzzles 3 + pvp 2), NOT the confirmed
#: BotFather list. Verify against the list already set in BotFather
#: and trim this constant to match — it is one line to trim.
#: Every runnable game is on the public menu (dead-things revival:
#: casino/inbox/puzzles/pvp/raid/laser used to run but were
#: invisible here). "arena" stays off: /arena is the content arena,
#: the combat arena is /game arena.
PUBLIC_GAME_COMMANDS: tuple[str, ...] = (
    # easy (8)
    "wordchain", "hangman", "numberguess", "two_truths", "wyrr", "spy",
    "auction", "trivia",
    # easy, wave G1 (3)
    "20q", "rps", "digits",
    # medium (7)
    "mafia", "king", "story", "rpg", "market", "duel", "case",
    # ambitious (3)
    "world", "escape", "political",
    # wild, wave 95 (7)
    "poker", "ttt", "bulls", "craps", "memory", "mines", "wordle",
    # wild, slice 1: group bingo (the scheduled-ritual game)
    "bingo",
    # arcade, wave 97 (5)
    "2048", "snake", "connect4", "battleship", "laser",
    # arcade, slice 39 (1)
    "clicker",
    # cards, slice 39 (1)
    "uno",
    # easy, slice 39 (1)
    "guesssong",
    # casino (3)
    "blackjack", "roulette", "slots",
    # inbox (3)
    "gomoku", "reversi", "checkers",
    # puzzles (3)
    "sudoku", "anagram", "cryptogram",
    # pvp (2)
    "pvp", "raid",
)

#: Every kind a non-owner may run on the public bot: the named public
#: commands, the command families the FEI gap waves added (reactions,
#: anime, fun one-shots, makers & tools, group governance), /game and
#: the public game commands. ``/menu`` and ``/list`` are NOT in here —
#: bare /menu is a menu trigger, not a menu item (catalog navigation
#: is public by scope, see CATALOG_COMMANDS/command_scope below).
#: A kind whose handler/label is owner-only must NOT sit in here:
#: ``flyer`` and ``fedauto`` did, so strangers were promised a public
#: command that refused them and the owner was refused on the public
#: bot too (scope audit, 2026-12-22) — they are personal scope now.
#: public_menu_text() below lists every kind in this set, and
#: tests/test_public_menu.py pins the two together — a wave that adds
#: a kind here must add its menu line in the same change.
PUBLIC_COMMANDS: frozenset[str] = frozenset([
    "help", "ping", "search", "alternatives", "compute", "soundtrack", "soundscape", "evidence", "consensus", "papergraph", "scholar", "readpaper", "devask", "explain", "regex", "fmt", "news", "translate", "tl", "book", "books", "novel", "music", "play", "video", "podcast",
    "map-route", "headline", "teardown", "movie",
    "tts", "stt", "look", "image", "lens", "decode", "dns", "whois",
    "cipher", "wisdom", "think",
    "rules", "member", "lookup", "getpp", "glog", "gsettings", "strikes",
    "setlog", "unsetlog", "log", "nolog", "lock", "unlock",
    "locks",
    "recheck", "joinq", "captcha", "raidtime", "raidactiontime",
    "autoantiraid", "console", "groups", "ghealth", "digest", "community", "gbackup",
    "undonotice",
    "flag", "rep", "repclear", "repdismiss",
    "steal", "sticker", "convert", "gif", "emoji", "customemoji",
    "emojiart", "react",
    # wave 26: wave-25 departments on the real surface (stickers /
    # themes / audiosticker / birthdays / richmsg) — public-first,
    # department authority gates enforce in-room (group admin for a
    # shared theme, saver-or-admin delete, birthday consent).
    "setsticker", "salvarfig", "liststickers", "listarfig",
    "delsticker", "stickreact", "reactmsg",
    "theme", "bubblecolor", "wallpaper", "themecheck",
    "audiosticker", "saudio",
    "birthday", "bday", "birthdays", "bdays",
    "richmsg", "card",
    # "arena" is NOT blanket-public: bare /arena + preserved
    # content verbs are personal, living/PvP verbs public —
    # command_scope judges by verb (wave 48 suite queue).
    # wave 28/37: the 53 living-world arena primaries — public-first,
    # tenant-scoped, engine role/phase gates enforce in-room.
    *ARENA_COMMANDS,
    # wave 30: wave-29 department primaries, public-first
    *ARENA_DEPARTMENT_COMMANDS,
    # wave 33: Life Sim + Design/UX primaries, public-first
    *ARENA_LIFE_COMMANDS,
    # wave 49: Empire primaries, public-first (strangers in
    # groups included; council/admin law enforces in-room)
    *ARENA_EMPIRE_COMMANDS,
    # wave 51: Championship primaries, public-first
    *ARENA_TOURNAMENT_COMMANDS,
    # wave 51: Card Atelier primaries, public-first
    *ARENA_CARD_COMMANDS,
    # dice table primary, public-first
    *ARENA_DICE_COMMANDS, *ARENA_CANARY_COMMANDS,
    *ARENA_CARNIVAL_COMMANDS,
    *ARENA_GUILD_COMMANDS, *ARENA_MOTION_COMMANDS,
    *ARENA_SAGA_COMMANDS, *ARENA_SEASONAL_COMMANDS,
    *ARENA_FLOOR_COMMANDS,
    *DESIGN_COMMANDS,
    "awoo", "baka", "bite", "blush", "bonk", "bored",
    "bully", "cringe", "cry", "cuddle", "dance", "facepalm",
    "feed", "glomp", "handhold", "handshake", "happy", "highfive",
    "hug", "kiss", "laugh", "lick", "nom", "pat",
    "poke", "pout", "shrug", "slap", "sleep", "smile",
    "smug", "stare", "thumbsup", "tickle", "wave", "wink",
    "yeet",
    "joke", "dadjoke", "progjoke", "chuck", "fact", "fact2",
    "catfact", "numfact", "advice", "quote",
    "dog", "cat", "fox", "meme", "riddle", "8ball", "choose",
    "activity", "pokemon", "history", "nasa", "calc", "fx",
    "qcard", "canvasquote", "iqc", "wndwqute", "meme2",
    "fakemsg", "fakettc", "nokiamsg", "fakeff", "fakeffduo",
    "ffgirl",
    "removebg", "imgedit", "productshot", "qr", "ocr", "shorturl", "unshorten", "bible",
    "couplepp", "pp",
    "balance", "mine", "work", "pay", "gshop", "thanks", "quests", "treasury",
    "welcomequests", "referral", "directory", "motw", "addbot", "modsync",
    "tokens",
    "deposit", "withdraw", "rob", "bail", "coinflip",
    "top", "tax", "grant",
    "gear", "heist", "bunker", "shoot", "kill", "assassinate", "sabotage",
    "gang", "war", "police", "bounty", "claimdrop",
    "poll", "vote", "milestones", "contributions", "boards",
    "webshot", "webrec",
    "anime", "manga", "anichar", "charpic", "staff", "studio",
    "episodes", "animechars", "trailer", "streaming", "animereview",
    "genres", "genre", "topanime", "topmanga", "popular", "trending",
    "airing", "upcoming", "season", "topchars", "anischedule",
    "nextep", "recommend", "randomanime", "randommanga", "randomchar",
    "animequote", "favorite", "whatanime",
    "waifu", "neko", "kitsune", "husbando",
    "property", "buyproperty", "sellproperty", "rent",
    "listproperty", "auctions", "mortgage", "insure",
    "drop", "claim",
    "mute", "unmute", "ban", "unban", "kick", "warn", "unwarn",
    "promote", "demote",
    "perms", "pin",
    "unpin", "purge", "slowmode", "report", "appeal", "massreport",
    "tban", "resetwarns",
    "newfed", "delfed", "fban", "funban", "myfeds", "fedinfo",
    "fedjoin", "fedleave", "fedadmin", "fedsync",
    "cleanup", "rmdeleted", "rminactive", "onlineusers",
    "tagadmins", "listadmins",
    "tag", "bansender", "unbansender", "reactwipe", "boosters",
    "party", "ajo", "cgroup", "room", "challenge", "match",
    "scam", "scamcheck",
    "game",
    *PUBLIC_GAME_COMMANDS,
])


#: Group governance decisions: kinds that decide a treasury proposal
#: the bot itself opened in a group (the weekly gift proposal, a
#: threshold spend, a treasury poll's execution). They are NOT public
#: commands — in a DM they stay owner-only — but inside a group chat
#: they belong to the group's admins, and the runtime passes them to
#: their handlers there (the handlers enforce the admin rule). The
#: standing rule this set implements (owner report 2026-11-07): a
#: system message never instructs an action its own surface refuses —
#: a proposal posted in a room is decidable in that room.
GROUP_DECISION_COMMANDS: frozenset[str] = frozenset([
    "approve", "deny",
])


#: Group-admin commands: kinds whose handlers act on the group's
#: own people (here: exporting their numbers as contact cards).
#: They are NOT public commands — in a DM they stay owner-only —
#: but inside a group chat they belong to the group's admins, and
#: the runtime passes them to their handlers there (the handlers
#: enforce the admin rule). The standing rule this set implements
#: (owner report 2026-11-10): the handler's own admin gate is the
#: authority in the room — the outer grant must not kill the
#: command before that gate can run, or the feature is dead on
#: every surface where operator power does not exist (the gated
#: public bot, where a non-owner admin has no operator grant).
GROUP_ADMIN_COMMANDS: frozenset[str] = frozenset([
    "vcf",
])


#: Owner-only kinds whose REPLY is room content, not personal
#: data (wave-39 pollres root): /makepoll posts a poll in THIS
#: chat and /pollres reads its tally back to the room.  The
#: grant stays personal (owner identity only — a group admin
#: must not post as the owner), but private-lane routing the
#: answer would break the feature: the room asked, the room
#: sees the tally.  Scope stays "personal"; only delivery is
#: room-bound.
ROOM_REPLY_COMMANDS: frozenset[str] = frozenset([
    "makepoll", "pollres",
    # Wave-43 sibling: /relay's report (rooms, modes, journal)
    # is the room's receipt for an act the owner armed in the
    # room; private-lane routing it breaks the relay surface
    # exactly as it broke pollres. Grant stays personal.
    "relay",
    # Wave-78 sibling: /ticket is raised in a room and its
    # replies/sync post back to that room; private-laning the
    # receipt breaks the surface. Grant stays personal.
    "ticket",
])


#: Commands that require an explicit confirmation before they run.
#: The gate lives in ``PartnerRuntime.handle_control``: a bare
#: ``/<kind> ...`` returns a confirm prompt (with Confirm/Cancel inline
#: buttons on the Bot API adapter); ``/<kind> confirm`` runs the stored
#: original request; ``/<kind> cancel`` drops it. Pending confirmations
#: expire after :data:`CONFIRM_TTL_S`. Confirmable implies owner-only —
#: a non-owner gets the grant deny, never a confirm prompt. ``/game
#: delete`` keeps its own bespoke confirm; ``trial rm`` is untouched.
CONFIRMABLE_COMMANDS: frozenset[str] = frozenset({"quit", "forget"})
#: Pending-confirmation lifetime, seconds (matches /game delete).
CONFIRM_TTL_S = 300.0


def public_menu_text() -> str:
    """Menu text for bare /start and bare /menu where the live
    session cannot serve — the PUBLIC set only, in the designed
    menu composition (:func:`menu_home_text`): the same masthead,
    intent clusters and dividers the session home renders, with
    the public command lines spelled out. Owner-only commands
    are never listed here — the owner reaches the full catalog
    via /list. (Before presentation Phase 2 this was a hand-kept
    name list that drifted from the registry; it now composes
    from the registry like every other menu surface.)"""
    text = menu_home_text("telegram", public_only=True)
    # fix79: wire the peacethefirst house registry into the public
    # chat menu — channel card from the one registry source, inserted
    # before the tap hint so the styled stamp stays last. The card's
    # own bare brand line is dropped here (the menu stamp closes).
    from ...core.branding import BRAND_TEXT as _BRAND_TEXT
    from ...core.branding import house_card as _house_card

    card = _house_card("channel")
    if card.endswith(_BRAND_TEXT):
        card = card[: -len(_BRAND_TEXT)].rstrip()
    anchor = "\n\ntap a button below"
    if anchor in text:
        return text.replace(anchor, "\n\n" + card + anchor, 1)
    return text + "\n\n" + card


#: Catalog navigation kinds. They are not BotFather public-menu
#: entries (bare /menu is the trigger), but navigating the catalog
#: is public on every surface: the RENDER is audience-filtered
#: (public-only for a group or a stranger, full for the owner's
#: DM), so the grant must admit everyone or the menu's own section
#: buttons (``list <section> [page]``) are dead taps on the public
#: bot — the same class as the reader Next button answering with a
#: personal-controls refusal (owner screenshot, 2026-12-22).
CATALOG_COMMANDS: frozenset[str] = frozenset({
    "list", "commands", "menu",
})


def command_scope(kind: str, tail: str = "") -> str:
    """The scope of one command invocation — the registry's truth
    about who may run it, judged by kind AND verb form.

    * ``"public"`` — anyone, on any surface (PUBLIC_COMMANDS, game
      commands, catalog navigation).
    * ``"continuation"`` — a control on content already delivered
      to this chat: ``read go <token> <verb>`` (Next/Prev/Contents/
      jump) and ``read get <token> <fmt>`` (the edition buttons on
      that same document). The token is bound to the chat the
      document was delivered to (enforced in the live reader), so
      paging it is not a personal control — whoever can see page 1
      may turn to page 2, in place. The /read DESK forms (bare,
      ``list``, ``open``) enumerate/reopen routed outputs and stay
      personal.
    * ``"group_decision"`` / ``"group_admin"`` — the group's own
      commands (handlers enforce the admin rule in the room).
    * ``"personal"`` — the owner's controls. Identity authorizes
      them on EVERY surface (the owner is the owner on the public
      bot and in a group too); the surface/audience only decides
      where the reply is delivered (see
      :func:`private_reply_required`), never whether it runs.
    """
    kind = str(kind or "").strip().lower()
    kind = LEGACY_COMMAND_ALIASES.get(kind, kind)
    _peer = resolve_peer_alias(kind, tail)
    if _peer is not None:
        kind, tail = _peer
    if kind == "anticalloff":
        kind = "anticall"  # peer door, same owner-only scope
    if kind == "arena":
        # /arena is three arenas in one verb namespace: living-world
        # verbs (and PvP challenge/raid/accept) are public-first,
        # but the preserved content/self-improvement verbs
        # (approve/ship/apply/export/run/…) and bare /arena (its
        # status page) are the owner's controls. Blanket-public
        # would hand strangers the content arena; blanket-personal
        # would cage the living world. Judge by verb.
        parts = str(tail or "").strip().split()
        verb = parts[0].lower() if parts else ""
        if verb in ("challenge", "raid", "accept"):
            return "public"
        if verb:
            try:
                from ...arena.binding import classify_arena_verb

                if classify_arena_verb(verb) is not None:
                    return "public"
            except Exception:  # noqa: BLE001 - fail closed below
                pass
        return "personal"
    if kind in PUBLIC_COMMANDS or kind in GAME_COMMANDS \
            or kind in CATALOG_COMMANDS:
        return "public"
    if kind == "read":
        parts = str(tail or "").strip().split()
        if len(parts) >= 3 and parts[0].lower() in ("go", "get"):
            return "continuation"
        return "personal"
    if kind == "pulse":
        # Wave-17 per-group slots: "/pulse group ..." is the
        # GROUP's own pulse (its admins edit it in the room,
        # handler enforces admin/owner) — group_admin scope,
        # answered in place.  Plain "/pulse ..." stays the
        # owner's personal control on every surface.  The two
        # scopes never share slots (pulses.slots scoped store).
        parts = str(tail or "").strip().split()
        if parts and parts[0].lower() == "group":
            return "group_admin"
        return "personal"
    if kind in GROUP_DECISION_COMMANDS:
        return "group_decision"
    if kind in GROUP_ADMIN_COMMANDS:
        return "group_admin"
    return "personal"


def caller_may_run(kind: str, is_owner: bool, tail: str = "") -> bool:
    """Capability grant: may this caller run this invocation?

    Owner (by identity, on any surface) → anything registered.
    Non-owner → public scope and chat-bound continuations.
    Group-decision/group-admin kinds return False here: the
    runtime passes them only inside a group, where the handler's
    admin rule is the authority. Everything else is personal:
    deny without grant, honestly.
    """
    if is_owner:
        return True
    return command_scope(kind, tail) in ("public", "continuation")


def private_reply_required(kind: str, tail: str = "") -> bool:
    """True when this invocation's reply is personal data that must
    not land in a group audience: personal-scope commands (the
    owner's controls — they still RUN from a group, the answer is
    delivered by ephemeral/DM) and the sensitive public kinds in
    EPHEMERAL_GROUP_KINDS (``balance``). Public commands and
    document continuations answer in place: their content already
    belongs to the room."""
    if str(kind or "").strip().lower() in EPHEMERAL_GROUP_KINDS:
        return True
    if str(kind or "").strip().lower() in ROOM_REPLY_COMMANDS:
        return False
    return command_scope(kind, tail) == "personal"


def command_audience(kind: str, tail: str = "", *,
                     in_group: bool = False,
                     is_owner: bool = False,
                     is_group_admin: bool = False) -> dict:
    """The audience matrix for one invocation (wave-17).

    One pure decision the dispatcher + handler containment share:
    ``may_run`` (grant), ``reply`` where the answer lands
    (``room`` / ``private`` / ``dm``), and ``side_sends`` how
    handler side sends are contained (``room`` / ``private``).
    Identity authorizes personal controls on every surface; the
    audience only routes delivery — never a blanket group
    refusal, never personal data in the room.

    * public / continuation: anyone, answered in the room.
    * group_admin / group_decision: in a group, the group's
      admins (or the owner) run it and the room sees the answer;
      a plain member is told plainly it is an admins' control
      (the handler's own admin gate stays the authority — this
      matrix only routes, dispatch still passes group forms to
      the handler in a group); in a DM it is owner-only.
    * personal: owner only, everywhere; from a group the reply
      AND every handler side send go private (ephemeral/DM).
    """
    scope = command_scope(kind, tail)
    if scope in ("public", "continuation"):
        return {"scope": scope, "may_run": True,
                "reply": "room" if in_group else "dm",
                "side_sends": "room", "reason": ""}
    if scope in ("group_admin", "group_decision"):
        if in_group:
            return {"scope": scope,
                    "may_run": bool(is_owner or is_group_admin),
                    "handler_gate": True,
                    "reply": "room", "side_sends": "room",
                    "reason": ("" if (is_owner or is_group_admin)
                               else "group admins only")}
        return {"scope": scope, "may_run": bool(is_owner),
                "handler_gate": False,
                "reply": "dm", "side_sends": "room",
                "reason": "" if is_owner else "just for the owner"}
    # personal
    private = private_reply_required(kind, tail)
    return {"scope": scope, "may_run": bool(is_owner),
            "reply": "private" if (in_group and private) else "dm",
            "side_sends": "private" if (in_group and private)
            else "room",
            "reason": "" if is_owner else "just for the owner"}


#: Colon-stamp callback families whose stamp head is NOT their
#: command kind: ``draft:<action>:<id>`` belongs to the ``drafts``
#: command. Mirrors the pre-parse interceptions in
#: agents/partner/runtime.py (_DRAFT_CALLBACK_RE) — a stamp family
#: added there that classifies under a different kind than its head
#: belongs in this map.
_CALLBACK_STAMP_KINDS: dict[str, str] = {
    "draft": "drafts",
    # wave 28: bound interactive-button taps (ix:<token>:<action>,
    # social/chat/interactive.py) belong to the richmsg surface;
    # the registry binding + handler own authorization, the stamp
    # alone grants nothing.
    "ix": "richmsg",
}


def callback_command_kind(data: str) -> str:
    """The command kind a callback payload belongs to, read by the
    payload's real grammar — the classifier the adapter allowlist
    gates (e.g. Telegram's ``chat_allow``) must use.

    Payloads come in three grammars, all of which re-enter the
    runtime as ``"/" + data``:

    * catalog commands — ``"research approve latest"``: the kind is
      the first whitespace-delimited word;
    * space stamps — ``"cardtap <id> <rev> <idx>"``: the first word
      IS the interception family, hence the kind;
    * colon stamps — ``"draft:discard:<ULID>"``: no whitespace at
      all, so a whitespace split yields the WHOLE stamp (id and
      action included) as a garbage "kind" that matches nothing —
      the family head before the first colon is the stamp's family,
      mapped to its command kind via :data:`_CALLBACK_STAMP_KINDS`.

    Returns "" for an empty payload.
    """
    text = (data or "").strip().lstrip("/")
    if not text:
        return ""
    head = text.split(None, 1)[0]
    if ":" in head:
        family = head.split(":", 1)[0].lower()
        return _CALLBACK_STAMP_KINDS.get(family, family)
    return head.lower()


def callback_may_run(data: str, is_owner: bool = False) -> bool:
    """May this button payload re-enter dispatch for this caller?

    The adapter-level gate (Telegram ``chat_allow``) must judge the
    payload by its scope, verb form included — classifying by kind
    alone killed ``read go …`` Next/Contents taps and ``list …``
    menu taps in chats outside the allowlist, even though both are
    continuations/navigation on content already in the room.
    Group-decision/group-admin payloads pass: they only exist on
    group messages and their handlers enforce the admin rule.
    Personal payloads pass only for the owner (identity, any
    surface); dispatch re-checks the grant regardless, so this
    gate can never grant more than typing the command would.
    """
    text = (data or "").strip().lstrip("/")
    if not text:
        return False
    kind = callback_command_kind(text)
    tail = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    if text.startswith("septorch_tap "):
        # Bound septorch card tap: ux_tap_host enforces actor/
        # chat/scope/expiry/exactly-once before any write runs;
        # the adapter gate must not kill public members' taps.
        return True
    if text.startswith("ix:"):
        # Bound button tap: a continuation of a menu already in
        # this room.  dispatch_tap enforces tenant/room/member/
        # expiry/exactly-once before any command runs, and the
        # routed command re-checks its own grant — the adapter
        # gate must not kill public members' taps (the same class
        # as list/read continuations above).
        return True
    # Native department payloads (carnival:/guild:/saga:/cup:/
    # land:/casino:/…): the leaf is the department primary,
    # public-first; session/chapter/quote law enforces at
    # dispatch.  Wave 55: these judged False here, so the TG
    # adapter gate killed taps binding would have claimed.
    _native_leaf = {
        "carnival": "arena_carnival", "guild": "arena_guild",
        "saga": "arena_saga", "seasonal": "arena_seasonal",
        "cup": "arena_tournament",
        "land": "arena_land", "casino": "arena_casino",
        "mkt": "arena_markets", "world": "arena_world",
        "justice": "arena_jail", "vault": "arena_bunker",
        "life": "arena_life", "empire": "arena_empire",
        "septorch": "arena_empire", "design": "design",
    }
    _native_head = text.split(":", 1)[0].lower() \
        if ":" in text else ""
    if _native_head in _native_leaf:
        return caller_may_run(_native_leaf[_native_head],
                              is_owner)
    if text.startswith("arena:"):
        # Arena menu tap (wave 49, incl. Empire empire_*): the
        # payload names a menu action, not a command kind.
        # Resolve the leaf command and judge ITS scope — every
        # arena leaf is public-first, and the tenant/member
        # menu session + in-room authority (council/admin/
        # checkout-owner) enforce at dispatch, so the adapter
        # gate must not kill a stranger's tap in their own
        # group.  Unknown action ids fail closed.
        action = text.split(":", 1)[1].strip()
        if action.startswith("lc_"):
            # wave 51 quote-scoped land-card tap (buy/districts
            # ids minted per quote): leaf is the public land
            # card surface; session + quote enforce at dispatch
            return caller_may_run("arena_land_card", is_owner)
        if action.startswith("canary_"):
            # canary judge/verify tap: leaf is the public
            # canary surface; tenant+member menu session +
            # scoped artifact enforce at dispatch, expired
            # taps land on the leaf (status) and judge nothing
            return caller_may_run("arena_canary", is_owner)
        if action.startswith("dice_"):
            # dice stake/rules/audit tap (stake ids minted per
            # session): leaf is the public dice table; session
            # + exactly-once enforce at dispatch, expired
            # stake taps land on the leaf and move no money
            return caller_may_run("arena_dice", is_owner)
        if action.startswith("carnival_"):
            return caller_may_run("arena_carnival", is_owner)
        if action.startswith("guild_"):
            return caller_may_run("arena_guild", is_owner)
        if action.startswith("saga_") or action == "saga":
            return caller_may_run("arena_saga", is_owner)
        if action.startswith("seasonal_") \
                or action == "christmas_eve":
            # wave 56 dynamic seasonal tap (join the named
            # live observance, equip an owned title): leaf is
            # the public seasonal surface; session + grounds
            # law enforce at dispatch
            return caller_may_run("arena_seasonal", is_owner)
        if action.startswith("cup_"):
            # wave 51 dynamic championship tap (back-a-named-
            # entrant / tactic ids are minted per season, not
            # static): leaf is the public championship surface;
            # session + in-room authority enforce at dispatch
            return caller_may_run("arena_tournament", is_owner)
        try:
            from ...arena.departments import DEPARTMENT_ACTIONS
            leaf = (DEPARTMENT_ACTIONS.get(action)
                    or (None,))[0]
            if leaf is None:
                from ...arena.menus import MENUS
                leaf = next(
                    (a.command for spec in MENUS.values()
                     for a in spec["actions"]
                     if a.id == action), None)
        except Exception:  # noqa: BLE001 - fail closed below
            leaf = None
        return bool(leaf) and caller_may_run(leaf, is_owner)
    if caller_may_run(kind, is_owner, tail):
        return True
    return command_scope(kind, tail) in (
        "group_decision", "group_admin")


#: kind -> (min_args, max_args) — used by /help and by validation.
CONTROL_COMMANDS: dict[str, tuple[int, int]] = {
    "help": (0, None),  # /help [command | words…] — multi-word is a help search (helpdesk)
    "status": (0, 2),  # /status | /status errors [page] — the errors drill-in
    "ping": (0, 0),
    "plain": (1, None),  # /plain <words> — plain-word intent compiler plan receipt (owner-only; telegram/whatsapp handler wiring)
    "platforms": (0, 0),
    "start": (1, 1),
    "stop": (0, None),  # /stop [platform|all] — bare stops the platform
    # this command arrived on; extra words after the platform are
    # ignored (the platform is one word). The owner typed /stop
    # with trailing words and got "takes at most 1 argument(s)"
    # (2026-11-14) — a stop that refuses to stop is the bug.
    "mood": (0, 10),  # label, or several dim=NN pairs
    "mode": (1, 1),
    "agent": (0, None),  # /agent [adaptive|autonomous|planning|+x|-x|status|off|tick]
    "chatmode": (0, None),  # /chatmode [mode|status|list|feature <f> <on|off>] [target] — per-chat mode + feature toggles; the target is a chat NAME (any length), a phone number, or a full key, so the tail is unbounded
    "style": (0, None),  # /style | /style <field> <value> [target] | /style reset [target] | /style list — inspect + tune the mined style profile (owner-only); the target is a chat NAME (any length), a phone number, or a full key, so the tail is unbounded
    "stylepin": (0, None),  # /stylepin [set <global|family> <intent|font|theme|preset|trait> <value…> | clear <global|family> [field]] — pin a style (typography intent/face, theme traits) globally or per surface family; pins outrank semantic defaults at the one selection seam (owner-only)
    "pack": (0, None),      # /pack [open <id> | on|off <id> | act <id> <verb> …] — experience packs (Living Chat P4): the 26 journeys of the pack registry as living cards over the manifest/action/operations substrate; lifecycle persists, a disabled pack's surfaces stop resolving
    "skills": (0, None),    # /skills [show <id> | search <task> | drafts | promote <id> | distill <mission id | lesson> | inventory | doctor [path] | vet <path> | learn <method> | improve <method> | methods | scout <path|github-url> | pkg <verb> …] — the flat-file skillbook (seed library + distilled drafts) plus executable skill packages under the pkg subverbs, guarded by the skill ward (read-only inventory/doctor/vet), with active learning (learn/improve/methods: 5 successful uses + 2 improvements graduates a draft) and advisory scout vetting of candidate repos. Owner-only.
    "intake": (0, None),    # /intake <link> [more links] — link intake front door: classify YouTube/X/Reddit/GitHub/Bilibili/Xiaohongshu/web links into canonical targets with honest route plans (wired seam or none yet); read-only, no cookies, nothing fetched or fabricated, duplicates brief once. Owner-only.
    "xread": (0, None),    # /xread <post link|@handle> — login-free public X read via public embed mirrors (fxtwitter/vxtwitter): post text/counts/media/links or profile; no cookies, no key, no login, lookalike hosts refused, unavailable said plainly. Owner-only.
    "calldesk": (0, None),  # /calldesk [status|place <jid> [video]|answer <id>|reject <id>|hangup <id>|routes] — WhatsApp call desk: exactly-once call state machine, anticall/allowlist policy, route plan (baileys-voip/meowcaller/cloud/host-phone); bridge voip leg lazy stub, honestly unavailable until installed, nothing dials or is faked. Owner-only.
    "skilldoctor": (0, None),  # /skilldoctor [path] — the skill ward: read-only scan of installed skill roots (or one candidate path) for leaked secrets, dangerous instructions, duplicates, broken skills, context bloat; advisory only, owner-only
    "plugin": (0, None),    # /plugin [list | status | info <name> | enable <name> | disable <name> | install <source> | remove <name> | run <kind> [args…] | sync | commands | tools | marketplace [query] | review <name>] — the plugin system. Owner-only.
    "plugins": (0, None),   # alias of /plugin (aliases are separate kinds here, like /books and /wis)
    "delegate": (0, None),  # /delegate [show <id> | claims [id] | spawn <role> <goal> [--<field> <value> ...] | plan <goal> | runs [status | mission:<id>] | track <run> | steer <run> <direction> | resume <run> | resume-all | collect <run> | recover] — accountable delegation cockpit: work contracts, claim ledger, verification state, on living cards, plus the delegation manager's async spawn/track/steer/resume/collect. Owner-only.
    "workflow": (0, None),  # /workflow <task> | list | show <name> | status [<name>] | run <name> | cancel <name> | resume <name> — saved, reviewable workflow scripts: the brain drafts a short synchronous Python script coordinating roster agents, it is saved durably, shown in chat, and queued — the scheduler tick runs it in the background and delivers the summary here. No review-before-run gate (owner order 2026-11-16). Owner-only.
    "plan": (0, None),      # /plan <task> | list | show <id> | status [<id>] | cancel <id> — survey-first planning: the code graph is surveyed before anything is planned, the Implementation Plan is saved durably and shown in chat, and its delegation runs are spawned at once. No review-before-run gate (owner order 2026-11-16). Owner-only.
    "grill-me": (0, None),  # /grill-me [plans | commitments | runs] — an honest roast from the owner's own records: saved plans, the commitment ledger, live delegation runs. Every line names a real record. Owner-only.
    "computer": (0, None),  # /computer [status|open|close|view|watch|unwatch|takeover|handback|stop|resume] — Devon's own desktop: persistent sessions she drives herself; owner watch (live stream) + takeover; sticky owner stop. Owner-only.
    "installed": (0, None),  # /installed [list|search <q>|launch <name>|running [name]|focus <name|pid|window>|kill <name|pid|window>|refresh|status] — installed apps on this machine: the inventory (registry/.desktop/bundles/PATH) and the access to it (launch/focus/kill through the computer organ). Owner-only.
    "doctor": (0, 1),  # /doctor [sparks] — system health: registry + config + stores + adapters + providers; sparks = exactly-once live-proof prep on fake legs (owner-only)
    "registry": (0, None),  # /registry [dashboard|audit|routine|explain <tool>|simulate <tool> [routine] [mode]|least <tool>] — tool registry + capability policy inspection: grant inspector, explain-why-denied, dry-run simulator, audit dashboard (owner-only)
    "cognition": (0, None),  # /cognition [overview|failures|calibration|thresholds|trajectories|thinking|abstention|lessons|proposals [approve <n>]] — Devon inspecting her own learning: failure clusters, calibrated confidence, abstention, self-improvement proposals (owner-only)
    "agency": (0, None),  # /agency [status|initiatives|views|readiness|shift] — autonomy-that-acts: initiative backlog, shift status, run a shift now (owner-only)
    "autonomy": (0, None),  # /autonomy [status|tick|on|off] — cognitive loop dial + heartbeat status (owner-only)
    "braineval": (0, None),  # /braineval [status|last|compare|run] — brain capability evaluation feeding the improvement loop (owner-only)
    "core": (0, None),  # /core [truth|explain <dotted.key>|env|audit] — config truth: what is in effect and why (provenance per key), env classification, command inventory audit (owner-only)
    "context": (0, None),  # /context [budget|preview|waste|cache|compact] — token-budgeted context assembly inspection (owner-only)
    "organs": (0, None),  # /organs [list|find <keyword>|verify] — meta self-description: organ catalogue with wired/dormant/partial status (owner-only)
    "museum": (0, None),  # /museum | /museum hall | /museum <shelf> | /museum shelf <name> | /museum open <n> | /museum page <n> | /museum send <n> | /museum send <id> | /museum all [shelf] | /museum search <words> | /museum zip <id> | /museum unzip <id> | /museum attach <slug> <id> [note] | /museum cite <slug> — the Museum as a browsable board over every system (audit R3-73, owner-only)
    "analytics": (0, None),  # /analytics [status | tables | query "<select sql>" | export <table> [csv|parquet] | export query "<select sql>" [csv|parquet]] — analytical queries + exports over the live store (R3-59; owner-only)
    "airports": (0, 1),  # /airports [status | refresh] — the airport→country table: rows, last refresh, next run, refresh on demand (airport refresh 0bd2bd1f; owner-only)
    "flight": (0, None),  # /flight <flight> | /flight watch <flight> [destination] [expect-epoch] | /flight unwatch <flight> | /flight watches | /flight area <IATA | lat_min lon_min lat_max lon_max> — live flight tracking from the open ADS-B feeds: position, altitude, speed, heading, ETA + a track map she draws, plus watches that ping on landing/diversion/delay (FlightRadar24 build-new; owner-only)
    "burn": (0, None),  # /burn seal <text> [--expire 1h|1d|7d|30d|never] [--password WORD] | /burn read <code> [--password WORD] | /burn list | /burn purge <note-id> — burn-after-reading notes: sealed under a fresh key, the link carries the key, the first read shows it and destroys it (Privnote build-new; owner-only)
    "share": (0, None),  # /share <file> [downloads N] [--expire 1h|1d|7d|30d|never|friday|2026-12-25] | /share list | /share revoke <share-id> | /share status — expiring file shares: a link that dies after its download budget is spent or its expiry passes, bytes gone from storage (File.io build; owner-only)
    "arena-research": (0, 2),  # /arena-research [status | tick | survey | proposals | ensure | enable | disable] — Devon researching herself (owner phase 2026-10-21 item 2, owner-only)
    "model": (0, 6),  # provider + up to 5 fallback providers
    "providers": (0, 0),  # /providers — probe the whole chain, live or why not
    # /say is ONE command with three forms (single registry entry — a
    # duplicate key here would silently discard one form): gateway send
    # (/say platform:chat text), named-voice TTS (/say <voice> <text>),
    # rich voice (/say [direction] [accent=…] <text>). The dispatch
    # branch in handle_control routes on the tail shape.
    "say": (1, None),
    "proposals": (0, None),  # /proposals [show|inspect|view <id> | approve <id> | deny <id> [reason…]] — the verbs ride the runtime's pre-parse interception (it carries the full tail, incl. deny's free-text reason, which the parse dispatch's first-word arg would truncate); the spec admits the args so /help and validation don't refuse forms the surface executes
    "approve": (0, 1),     # context kind: proposal approvals in DM (arg required there); in a group it executes treasury proposals, bare lists them
    "deny": (1, 2),       # /deny <id> [reason] — reason required for upgrade tickets
    "stage": (0, 1),
    "power": (1, 3),  # /power on <key> | /power on <identity> <passphrase> (seal)
    "quit": (0, 1),        # /quit [confirm|cancel] — the 1 arg is the confirm verb
    # self-update from chat (Step 9): drain → checkpoint → restart → resume.
    # Owner-only: absent from PUBLIC_COMMANDS, so caller_may_run denies
    # non-owners in the policy layer (menu hiding is not the enforcement).
    "update": (0, 0),      # /update — pull + migrate + health-check + restart
    "pull": (0, 0),        # /pull — git pull --ff-only only, no restart
    "deploy": (0, 0),      # /deploy — update + restart (deploy this code)
    "restart": (0, 0),     # /restart — checkpoint missions + restart, no pull
    # search engine (Telegram / WhatsApp / console — same commands everywhere)
    "search": (1, None),     # /search <query> — free text, no length cap
    "alternatives": (1, None),  # /alternatives <software> — crowd-ranked software alternatives
    "compute": (1, None),  # /compute <question> — computed answer (WolframAlpha + CAS ladder)
    "soundtrack": (1, None),  # /soundtrack <show|film> [S1E2] | song <track> | clip <path> | add ... | vote ... — what song plays in a scene
    "soundscape": (0, None),  # /soundscape <rain|forest|cafe|brown noise|sleep|…> | list | mixes | save <name> | tune <stem|band> <dB> | tone <freq> | calibrate <band Hz> <gain dB> — compose and play ambient soundscapes
    "evidence": (1, None),  # /evidence <research question> | list | show <id> | table <id> — research answers from real papers (Elicit core)
    "consensus": (1, None),  # /consensus <yes/no research question> [deep] | list | show <id> | meter <id> — what the literature agrees on (Consensus meter)
    "papergraph": (1, None),  # /papergraph <title or DOI> [deep] | list | show <id> | graph <id> — the paper graph around a paper (Connected Papers core)
    "scholar": (1, None),  # /scholar <title or DOI> | list | show <id> | watch <topic> | feeds | unwatch <topic> — the full Semantic Scholar record of a paper
    "readpaper": (1, None),  # /readpaper <DOI or title> | text <pasted paper> | list | show <id> | ask <id> <question> | explain <id> <equation 1|table 1> | cite <id> [style] | paraphrase <text> — read a paper and explain it in plain language
    "devask": (1, None),  # /devask <question or pasted stack trace> | list | show <id> — developer answers with cited sources and executed code (Phind core)
    "explain": (1, None),  # /explain <shell command> | list | show <id> | ingest | status — explain a shell command fragment by fragment from local man pages (ExplainShell core)
    "regex": (1, None),  # /regex <pattern> [:: <text>] | gen <description> | debug <pattern> :: <text> | sub <pattern> :: <replacement> :: <text> | code <id> <lang> | list | show <id> — the regex workbench (Regex101 core)
    "fmt": (1, None),  # /fmt <text> | <format> <text> | validate <format> <text> | minify <format> <text> | convert <from> <to> <text> | fix <text> | detect <text> — beautify, validate and convert text with located errors (CodeBeautify core)
    "searchdeep": (1, None), # /searchdeep <query>  (power mode)
    "searchleads": (0, 0),   # legit paid-task platform report
    "money": (0, None),      # money opportunities hunter: scan|list|new|profile
    "searchhist": (0, 1),    # /searchhist [n]
    # BookForge: write a real book → PDF → send when done
    "book": (0, None),       # /book <topic> [chapters] | status | list | build <slug> | send <slug> <p> <c>
    "books": (0, None),      # alias of /book — /books read <url|slug> | continue <slug> [n] | sources
    "library": (0, None),    # /library | shelf <class> | class <slug> <class> | search <words> | send <slug> | cite <slug> — the grand organized library (gapfix74, owner-only)
    "novel": (0, None),      # /novel follow <url|title> | list | read <slug> [ch] | continue <slug> [n]
    # WisdomKeeper: esoteric corpus Q&A, history timeline, guided practice
    "wisdom": (0, None),     # /wisdom ask <q> | practice list|<id>|stop | timeline [t] | compare <t> | status
    "wis": (0, None),        # alias of /wisdom
    # Universal Decoder: identify + decode anything, send binary results
    "decode": (0, None),     # /decode <data> | /decode file:<path> | /decode hash <digest>
    # Cookie analysis & handling (the CookieLab)
    "cookielab": (1, None),  # /cookielab <header> | /cookielab file:<path> | /cookielab ingest <header>
    # Prompt/mission structuring sub-agent
    "structure": (1, None),  # /structure <objective> — the structured brief
    # one-pass investigation: decode → crack → OSINT → knowledge graph
    "investigate": (1, None),  # /investigate <hash|jwt|cookie|url|blob|file> [file]
    "monitor": (0, None),    # /monitor [add <target> [every Ns] | list | tick | rm <ref>]
    "watcher": (0, None),    # /watcher [list | pause <id|name> | resume <id|name> | history <id|name>] — the proactive watchers (nm watch): pause/resume one by id, from its own alert buttons
    # real crypto: AES-256 sealed blobs + classic ciphers
    "cipher": (0, None),     # /cipher enc|dec … with <pass> · /cipher vault put|get|list|rm
    # feature flags + arena + trial accounts
    "features": (0, 2),      # /features | /features <name> on|off
    "arena": (0, None),      # /arena [challenge|raid|accept|status|run|topics|stream|export|approve|deny|…] content/PvP · /arena <living-verb> (checkin|wallet|menu|clock|…) wave 28
    "trial": (0, None),      # /trial [list|start <p>|assist <p> [--yes] [force-new] [persona] [name-shape=realistic|disposable] [name=First_Last]|signup <p>|confirm <tok>|status|sms [country]|sms code|inbox <service>|save <p> <login> <pass>|send <p>|rm <p>] — assist option words are the owner's per-call account choices (wave 59); standing defaults in /account config
    "identity": (0, 3),      # /identity [show|set <field> <value>|clear] — the profile bank for signups
    # reachability wave: capabilities that existed with no chat surface.
    # Temp inboxes are per-user (chat_key + sender id); one user can
    # never read another's. All ten are owner-only (not PUBLIC_COMMANDS)
    # and off the BotFather menu (100-cap) — registered, runnable, /list-ed.
    "tempmail": (0, 1),      # /tempmail new | status | forget — bare shows the stored inbox
    "checkmail": (0, 2),     # /checkmail [read <n> | code | forget] — read your temp inbox
    "vnumber": (0, 2),       # /vnumber [new [country] | status | forget] — temp/SMS number
    "checksms": (0, 1),      # /checksms [code | forget] — read SMS on your temp number
    "browser": (1, None),    # /browser status|caps|engines | open|text|links|forms|headings <url> | start [url] | sessions | give <session> [goal] | close <session> | takeover [url|<session>] | run <url> [goal] | recipe list|show|replay|delete | approve|deny <id> | watch [session] | unwatch | devon [profiles|profile|start …] (owner-only)
    "fleet": (0, None),      # /fleet <url> [intent] [accounts a,b|all] | health | stop [all|<account>] | resume | jobs | accounts | add <id> [kind] [region xx] [label=secret://…] | remove <id> | demo — browser fleet over the owner's own/disposable accounts (owner-only; setup card until a real driver is wired, never fake live)
    "webnav": (0, None),     # /webnav <url> [steps...] — one DomDriver session: observe | extract [kind] | find [role] <name> | click <target> | fill <target> = <value> | submit | wait ... | eval <js> | back|forward|reload | box <ref> (owner-only)
    "takeover": (0, None),   # /takeover [url|<session>] — top-level alias of /browser takeover (owner-only; 2026-12-02: /takeover itself did not exist, so the owner typing it got silence)
    "paper": (0, None),      # /paper start|status|stop|list — simulated trading, never real money
    "people": (0, None),     # /people list [n]|show <name>|add <name>|note <name> <text>|search <words>|status|closeness [name]|reconnect|duplicates|actions|migrate — the people spine (wave-232 people_query parity TG/WA)
    "commitments": (0, None),  # /commitments status|list|add|kept|broken|cancel|overdue|due|remind [hours]|reliability|verify|household|extract|audit
    "decisions": (0, None),  # /decisions status|list|add <decision> [| chosen | prediction | conf%]|resolve <id> [good|bad] <outcome>|show|review|calibration|whatif|rfc
    "iddocs": (0, None),     # /iddocs list|add <type> <expiry YYYY-MM-DD> <vault:ref> [country]|expiring [days]|overdue|renew <id>|show <id>|search <words>|status|update <id> expiry=..|delete <id>|remind [days]|actions (owner-only, wave-231 identity_query parity TG/WA)
    "focus": (0, None),      # /focus start|pause|resume|stop|interrupt|status|today|week|month|mix
    "assets": (0, None),     # /assets list|add <name> [| kind | interval_km | interval_days | odometer_km]|service <id> <description> [| cost | odometer_km | vendor | YYYY-MM-DD]|due [days]|costs [id]|show <id>
    "legacy": (0, None),     # /legacy show|create <owner> | <executor> [| contact | backup]|executor <name> [| contact | backup]|beneficiary <name> [| relationship | share note]|asset <label> [| kind | location hint | instruction]|instruction <text>|witness <name>|seal <text>|reveal|reset yes (owner-only, sealed)
    "household": (0, None),  # /household status|commitments|calendar|assets|add commitment|calendar|asset …|done|reopen|cancel <id>|audit [n]|members|visible <person_id>|as <person_id> <verb> (owner-only, shared household layer)
    "family": (0, None),     # /family list|add <person_id> <name> [| role | locale]|revoke <person_id> [reason]|role <person_id> <role>|item <person_id> <kind> <title> [| body | shared|private]|items <person_id>|show <person_id> <item_id>|share <person_id> <item_id>|delete <person_id> <item_id>|audit [n]|check <role> <text>|policy|safety [show|on|off|child|teen off|mask|refuse|add-term <t>|remove-term <t>] (owner-only, private household; safety = household owner's own filtering config, wave 59; actions|board|digests|locales|doctor|search wave-234 family_query parity TG/WA)
    "show": (0, None),       # /show list|create <title> [| schedule | voices,comma | bed_track]|show <id>|episode <show_id> <title> [| kind:text | ...]|episodes <show_id>|rss <episode_id>|publish <episode_id>|delete <show_id>|remove <episode_id>|tick (owner-only, podcast/radio shows — audit gap R1-4)
    "characters": (0, None),  # /characters list|cast <purpose> [topic]|talk <name> <message>|direct <name> <role> <brief>|scene <name,name> <title>|podcast <topic> [guests...]|arc <name>|create <name> <description>|failures|learned <name> (owner-only, character bank — census #22)
    "stream": (0, None),      # /stream status|dashboard|events [n]|watch [n] [topic] (owner-only, live SSE stream inspection — census #22)
    "life": (0, None),       # /life list [kind] [n]|add <kind> | <text> [| source | provenance | YYYY-MM-DD]|show <id>|search <query> (owner-only, private life archive — audit gap R1-17)
    "prefs": (0, None),      # /prefs list|show <domain>|like <domain> | axis:value ...|dislike <domain> | axis:value ...|rank <domain> | <label>=axis:value,... | ...|signals [domain] [n]|learn (owner-only, learned taste — audit gap R1-18)
    "profile": (0, None),   # /profile (bare = env tune) | list [kind]|show [id]|switch <id>|create <name> [kind=custom|member] [person_id=<id>] [locale=..] [timezone=..] [provider=..] [verbosity=..] [fallback=a,b]|update <id> [key=value ...]|set <id> <field> <value>|delete <id>|status|search <words>|active|home|actions|export|capabilities|doctor|health|metrics|learning|lanes|department|qa (owner-only, switchable per-person profile, wave-230 profiles_query parity TG/WA)
    "presence": (0, None),   # /presence watch <contact> [status|online|join ...] | unwatch <contact> [status|online|join ...] | list | status (owner-only, presence watch — census §6 #4)
    "publicface": (0, None),  # /publicface status|list|draft <pack> | <title> | <content>|approve|publish <id>|unpublish <id>|remove <id>|show <id>|scan <text>|public (owner-only, publishing gate)
    "account": (0, None),    # /account status|list|health|pending|default|profiles|profile|identity|config [show|cap <n|unlimited>|auto-confirm on|off|force-new on|off|name-shape realistic|disposable] — vault/creator/manager read surface + the owner's standing account config (owner-only; account creation/mutation stays on the accounts brain tool / nm account, chat never takes a password)
    "backup": (0, 3),        # /backup status | list [local|coordinator] | run [local|coordinator] | ship | drill [id] | verify [local|coordinator] [id] | key [show] — BOTH backup systems, labelled (owner-only via caller_may_run)
    # expansion wave
    "game": (0, 12),         # /game [list|<name>|quit|leaderboard|stats|shop|balance]
    # math class — standalone game command (wired handler, not engine game)
    "math": (0, None),       # /math [tier|answer <a>|leaderboard|streak|daily|duel ...|set|teach ...|upvote ...|balance]
    "npc": (0, None),        # /npc list | talk <name> <msg> | mood <name> — the living cast
    "charagent": (0, None),  # /charagent list | create | talk | lora | face | swap | play | forget — persistent agents
    "dm": (0, 2),            # /dm mood [mood] — the narrator's persona
    # wave 87: direct game-start commands — games are social, so they work in
    # EVERY chat. In non-owner chats these commands are the ONLY game trigger;
    # natural language never launches a game there. ("arena" stays the
    # self-improvement arena — that game is /game arena.)
    # arena gear: persistent equipment with durability, grades, sets
    "inventory": (0, 0),   # /inventory — equipped gear, closet, consumables
    "equip": (0, 1),       # /equip [gear] — wear it into battle
    "unequip": (0, 1),     # /unequip [slot] — take gear off
    "repair": (0, 1),      # /repair [gear] — restore durability for coins
    "level": (0, 0),       # /level — XP, level, stat growth
    "skill": (0, 3),       # /skill [learn|upgrade <name>] — battle skills
    "title": (0, 3),       # /title [set <name>] — earnable titles
    "stats": (0, 2),       # /stats [<attr> [points]] — RPG attributes
    "daily": (0, 2),       # /daily — today's double-XP hunt
    "mastery": (0, 1),     # /mastery [game] — per-game mastery tiers
    "gift": (0, 4),         # /gift @name <coins|gear|item> — gifting (2-step confirm)
    # easy
    "wordchain": (0, 0), "hangman": (0, 1), "numberguess": (0, 0),
    "two_truths": (0, 0), "wyrr": (0, 0), "spy": (0, 0), "auction": (0, 0),
    "trivia": (0, 0),
    # easy (wave G1): 20 questions / rock-paper-scissors / digit memory —
    # engine games, now directly startable like every other game. "/2048"
    # (wave 97) already proved digit-leading command names parse and
    # route: parse_control is a plain dict lookup, and Telegram bot
    # commands may contain digits.
    "20q": (0, 0), "rps": (0, 0), "digits": (0, 0),
    # medium
    "mafia": (0, 0), "king": (0, 0), "story": (0, 0),
    "rpg": (0, 0), "market": (0, 0), "duel": (0, 0), "case": (0, 0),
    "quizduel": (0, 0),  # alias of /duel (quiz duel) — see GAME_ALIASES
    # pvp + raid boss (arena multiplayer)
    "pvp": (0, 1), "raid": (0, 0),
    # ambitious
    "world": (0, 0), "escape": (0, 0), "political": (0, 0),
    # wild (wave 95)
    "poker": (0, 0), "ttt": (0, 0), "bulls": (0, 0), "craps": (0, 0),
    "memory": (0, 0), "mines": (0, 0), "wordle": (0, 0),
    "bingo": (0, 0),
    # arcade (wave 97)
    "2048": (0, 0), "snake": (0, 0), "connect4": (0, 0), "battleship": (0, 0),
    "laser": (0, 0),
    # casino (wave 98)
    "blackjack": (0, 1), "roulette": (0, 0), "slots": (0, 1),  # optional bet arg — /slots <amount> quick-starts (bet + first spin in one command); /blackjack <amount> deals at that stake
    # inbox (wave F2): async, one message per turn, no clock
    "gomoku": (0, 0), "reversi": (0, 0), "checkers": (0, 0),
    # puzzles (gamesbooks-1.0)
    "sudoku": (0, 0), "anagram": (0, 0), "cryptogram": (0, 0),
    # cards + arcade + party (slice 39): UNO, clicker/idle, name-that-tune
    "uno": (0, 1), "clicker": (0, 0), "guesssong": (0, 1),
    "namethetune": (0, 1),  # alias of /guesssong — see GAME_ALIASES
    # wave 87: the Core Mind — manual override over natural-language routing
    "mind": (0, None),       # /mind [status|clear|<goal>] — the core mind
    "news": (0, None),       # /news [run [n]|briefing|poll|brief|status|<category>|search <topic>|trending|sources|interest|pin <topic>|unpin <topic>|target [<code>|on|off] [for <scope>]|original [on|off]]
    "briefing": (0, None),   # /briefing [today | open <date|id> | read <date|id> | list] — re-open a stored morning briefing, mark one read
    "translate": (0, None),   # /translate [to <lang>] <text> | <url> | (as a reply) | lang <code> | status
    "tl": (0, None),          # alias of /translate
    "steal": (0, None),       # /steal [tags] — claim replied media into her library (§21)
    "sticker": (0, None),     # /sticker [text] — the maker: text/emoji, or replied image/video
    "convert": (0, None),     # /convert <name> — sticker/gif/mp4/mp3 conversions (§21); in a group, an amount tail is the §25 currency exchange (context kind)
    "gif": (0, None),         # /gif <what> — a GIF from her library / providers
    "emoji": (0, None),       # /emoji <words|emoji> — the full Unicode table, searched; /emoji make <words> creates one it lacks (§22)
    "customemoji": (0, None), # /customemoji list|status|add|ref|show|import|remove — her own set (§22)
    "emojiart": (0, None),    # /emojiart dot|ascii|mosaic|draw|combo|fancy|remix|save — text-native art (§22)
    "react": (0, None),       # /react [emoji] — react to the replied message (§22)
    # wave 26 department surface (social/chat/wave26_commands.py)
    "setsticker": (0, None),  # /setsticker [name] [#tag …] [pack:<pack>] — quote a sticker to save it
    "salvarfig": (0, None),   # alias of /setsticker (PT)
    "liststickers": (0, None),  # /liststickers [pack:<pack>|query]
    "listarfig": (0, None),   # alias of /liststickers (PT)
    "delsticker": (1, 1),     # /delsticker <id|name> — saver or group admin
    "stickreact": (0, None),  # /stickreact [count] [pack:<pack>|name] — quote the target
    "reactmsg": (1, None),    # /reactmsg [count] <emoji…> — quote the target
    "theme": (0, None),       # /theme [list|<preset>|<#light> [#dark] [doodle]|clear|undo|check]
    "bubblecolor": (1, None),  # /bubblecolor <preset|#RRGGBB>
    "wallpaper": (0, None),   # /wallpaper [dim <0..1>|stock <id>|animated <id>|clear] — attach/quote an image to set it
    "themecheck": (0, 0),     # /themecheck — recorded theme + authority + route truth
    "audiosticker": (0, None),  # /audiosticker [cancel|status|pack "Name" "Author"] — then photo, then audio; or caption a video
    "saudio": (0, None),      # alias of /audiosticker
    "birthday": (0, None),    # /birthday [add|show|opt-in|opt-out|wish|forget] …
    "bday": (0, None),        # alias of /birthday
    "birthdays": (0, None),   # /birthdays [upcoming [days]|today|banner]
    "bdays": (0, None),       # alias of /birthdays
    "richmsg": (0, None),     # /richmsg [catalog|buttons|poll|location|template|card] …
    "card": (0, None),        # /card <amount> <currency> [note…] — labelled creative card preview
    # wave 28: 43 living-world arena primaries (arena.binding
    # dispatch; arity 0..n — dispatch owns usage/implicit ids)
    "arena_home": (0, None),  # /arena_home · /arena home
    "arena_checkin": (0, None),  # /arena_checkin · /arena checkin
    "arena_wallet": (0, None),  # /arena_wallet · /arena wallet
    "arena_deposit": (0, None),  # /arena_deposit <amount|all> · /arena deposit
    "arena_withdraw": (0, None),  # /arena_withdraw <amount|all> · /arena withdraw
    "arena_interest": (0, None),  # /arena_interest · /arena interest
    "arena_launder": (0, None),  # /arena_launder <amount|all> · /arena launder
    "arena_shield": (0, None),  # /arena_shield · /arena shield
    "arena_work": (0, None),  # /arena_work [job] · /arena work
    "arena_jobs": (0, None),  # /arena_jobs · /arena jobs
    "arena_rent": (0, None),  # /arena_rent · /arena rent
    "arena_night": (0, None),  # /arena_night · /arena night
    "arena_club": (0, None),  # /arena_club · /arena club
    "arena_bottle": (0, None),  # /arena_bottle <bottle> · /arena bottle
    "arena_party": (0, None),  # /arena_party [host|join <id>] · /arena party
    "arena_spray": (0, None),  # /arena_spray <amount> · /arena spray
    "arena_hustle": (0, None),  # /arena_hustle · /arena hustle
    "arena_heist": (0, None),  # /arena_heist · /arena heist
    "arena_heist_start": (0, None),  # /arena_heist_start <target> · /arena heist_start
    "arena_heist_join": (0, None),  # /arena_heist_join <role> · /arena heist_join
    "arena_heist_go": (0, None),  # /arena_heist_go · /arena heist_go
    "arena_rob": (0, None),  # /arena_rob <member> · /arena rob
    "arena_snitch": (0, None),  # /arena_snitch <member> · /arena snitch
    "arena_markets": (0, None),  # /arena_markets · /arena markets
    "arena_buy": (0, None),  # /arena_buy <asset> <units> · /arena buy
    "arena_sell": (0, None),  # /arena_sell <asset> <units> · /arena sell
    "arena_portfolio": (0, None),  # /arena_portfolio · /arena portfolio
    "arena_property": (0, None),  # /arena_property [buy <tier>|sell <id>] · /arena property
    "arena_season": (0, None),  # /arena_season · /arena season
    "arena_gov": (0, None),  # /arena_gov · /arena gov
    "arena_citizen": (0, None),  # /arena_citizen <region> · /arena citizen
    "arena_offices": (0, None),  # /arena_offices · /arena offices
    "arena_nominate": (0, None),  # /arena_nominate <office> · /arena nominate
    "arena_vote": (0, None),  # /arena_vote <office> <candidate> · /arena vote
    "arena_referendum": (0, None),  # /arena_referendum [propose <law>|vote <id> yes/no] · /arena referendum
    "arena_tax": (0, None),  # /arena_tax · /arena tax
    "arena_passport": (0, None),  # /arena_passport · /arena passport
    "arena_visa": (0, None),  # /arena_visa <destination> · /arena visa
    "arena_board": (0, None),  # /arena_board · /arena board
    "arena_board_join": (0, None),  # /arena_board_join <game> · /arena board_join
    "arena_board_roll": (0, None),  # /arena_board_roll · /arena board_roll
    "arena_board_buy": (0, None),  # /arena_board_buy · /arena board_buy
    "arena_config": (0, None),  # /arena_config <key> <value> · /arena config
    "arena_fun": (0, None),  # /arena_fun  · /arena fun
    "arena_minigame": (0, None),  # /arena_minigame [kind] · /arena minigame [kind]
    "arena_minigame_answer": (0, None),  # /arena_minigame_answer <game> <answer> · /arena minigame_answer <game> <answer>
    "arena_streak": (0, None),  # /arena_streak  · /arena streak
    "arena_theme": (0, None),  # /arena_theme [neon|royal|lagos_pop|rotate] · /arena theme [neon|royal|lagos_pop|rotate]
    "arena_fun_event": (0, None),  # /arena_fun_event  · /arena fun_event
    "arena_season_arc": (0, None),  # /arena_season_arc [days] · /arena season_arc [days]
    "arena_coop": (0, None),  # /arena_coop [member...] · /arena coop [member...]
    "arena_duel": (0, None),  # /arena_duel [member] · /arena duel [member]
    "arena_fonts": (0, None),  # /arena_fonts [text] · /arena fonts [text]
    "arena_festival": (0, None),  # /arena_festival [month] · /arena festival [month]
    "arena_chronicle": (0, None),  # /arena_chronicle · /arena chronicle
    "arena_world_map": (0, None),  # /arena_world_map · /arena world_map
    "arena_design_audit": (0, None),  # /arena_design_audit [text] · /arena design_audit [text]
    "arena_today": (0, None),  # /arena_today · /arena today
    "arena_claim": (0, None),  # /arena_claim · /arena claim
    "arena_journey": (0, None),  # /arena_journey [stops] · /arena journey [stops]
    "arena_poster": (0, None),  # /arena_poster [text] · /arena poster [text]
    # wave 30: 60 department primaries (DepartmentHub dispatch;
    # arity 0..n — dispatch owns usage/implicit ids)
    'arena_quest': (0, None),  # /arena_quest [claim|daily|reset] · /arena quest
    'arena_quickstart': (0, None),  # /arena_quickstart [region] · /arena quickstart
    'arena_register': (0, None),  # /arena_register [region] · /arena register
    'arena_paycheck': (0, None),  # /arena_paycheck [claim] · /arena paycheck
    'arena_promotion': (0, None),  # /arena_promotion [exam|pass] · /arena promotion
    'arena_depart': (0, None),  # /arena_depart  · /arena depart
    'arena_return': (0, None),  # /arena_return  · /arena return
    'arena_land': (0, None),  # /arena_land  · /arena land
    'arena_districts': (0, None),  # /arena_districts  · /arena districts
    'arena_plots': (0, None),  # /arena_plots [district] · /arena plots
    'arena_buyland': (0, None),  # /arena_buyland <district|plot> [count|all|all_affordable] · /arena buyland
    'arena_build': (0, None),  # /arena_build <building> [plot] · /arena build
    'arena_buildall': (0, None),  # /arena_buildall <building> · /arena buildall
    'arena_giftland': (0, None),  # /arena_giftland <plot> <member> · /arena giftland
    'arena_sellland': (0, None),  # /arena_sellland <plot> [price] · /arena sellland
    'arena_buylisted': (0, None),  # /arena_buylisted <plot> · /arena buylisted
    'arena_myplots': (0, None),  # /arena_myplots  · /arena myplots
    'arena_collectrent': (0, None),  # /arena_collectrent  · /arena collectrent
    'arena_blackmarket': (0, None),  # /arena_blackmarket [buy <offer>|sell <plot>|register <plot>] · /arena blackmarket
    'arena_landbarons': (0, None),  # /arena_landbarons  · /arena landbarons
    'arena_landconfig': (0, None),  # /arena_landconfig <json patch> · /arena landconfig
    'arena_combat': (0, None),  # /arena_combat  · /arena combat
    'arena_boss': (0, None),  # /arena_boss [tier] · /arena boss
    'arena_boss_join': (0, None),  # /arena_boss_join  · /arena boss_join
    'arena_boss_strike': (0, None),  # /arena_boss_strike [standard|heavy|precise|support] [ammo] · /arena boss_strike
    'arena_contracts': (0, None),  # /arena_contracts [bodyguard|mercenary|vest|ammo|pmc|safecracker] [tier] [qty] [days] · /arena contracts
    'arena_armoury': (0, None),  # /arena_armoury · /arena armoury
    'arena_hire': (0, None),  # /arena_hire [bodyguard|mercenary|militant|vest|ammo|pmc|safecracker] [tier] [qty] [days] · /arena hire
    'arena_troops': (0, None),  # /arena_troops <atk|def> <count> · /arena troops
    'arena_clash': (0, None),  # /arena_clash <member> [troops] · /arena clash
    'arena_ring': (0, None),  # /arena_ring [tier] · /arena ring
    'arena_ring_join': (0, None),  # /arena_ring_join  · /arena ring_join
    'arena_ring_bust': (0, None),  # /arena_ring_bust  · /arena ring_bust
    'arena_defense': (0, None),  # /arena_defense [balanced|fortress|vault|ambush|resolve] · /arena defense
    'arena_jail': (0, None),  # /arena_jail [status|sentence <member> <minutes> [fine]|charge <member> <charge>|fine <sentence>|ledger] · /arena jail
    'arena_bail': (0, None),  # /arena_bail [quote <sentence>|pay <sentence>|surrender <sentence>|flames [member]] · /arena bail
    'arena_appeal': (0, None),  # /arena_appeal <sentence> <grounds>|decide <sentence> <uphold|overturn|reduce [minutes]> · /arena appeal
    'arena_pardon': (0, None),  # /arena_pardon [request <sentence> [reason]|grant <sentence>|deny <sentence>] · /arena pardon
    'arena_council': (0, None),  # /arena_council [ledger|seats|appoint <member>|remove <member>|decrees] · /arena council
    'arena_decree': (0, None),  # /arena_decree <kind> <member> [value]|propose <kind> [title]|vote <id> yes/no|repeal <id>|list · /arena decree
    'arena_ticket': (0, None),  # /arena_ticket [open <subject>|mine|queue|reply <id> <text>|resolve <id> <text>|rate <id> <1-5>|reopen <id>] · /arena ticket
    'arena_bunker': (0, None),  # /arena_bunker [enter|confirm|exit|waitlist|leave|lockdown on/off] · /arena bunker
    'arena_safe': (0, None),  # /arena_safe [deposit|withdraw <amount|all|half|percent>|statement] · /arena safe
    'arena_offshore': (0, None),  # /arena_offshore [deposit <amount> <jurisdiction>|withdraw <amount> [jurisdiction]|yield] · /arena offshore
    'arena_wire': (0, None),  # /arena_wire [quote <member> <amount> [rail]|<member> <amount> [rail]|list|cancel <id>] · /arena wire
    'arena_casino': (0, None),  # /arena_casino [slots|odds|crash|stats|rules|limits|exclude] · /arena casino
    'arena_slots': (0, None),  # /arena_slots <stake> · /arena slots
    'arena_odds': (0, None),  # /arena_odds [books|bet <book> <outcome> <stake>] · /arena odds
    'arena_crash': (0, None),  # /arena_crash [open|bet <stake> [auto]|cashout|settle] · /arena crash
    'arena_rich_list': (0, None),  # /arena_rich_list  · /arena rich_list
    'arena_news': (0, None),  # /arena_news [limit] · /arena news
    'arena_kingmakers': (0, None),  # /arena_kingmakers  · /arena kingmakers
    'arena_world': (0, None),  # /arena_world  · /arena world
    'arena_register_world': (0, None),  # /arena_register_world [state] · /arena register_world
    'arena_travel': (0, None),  # /arena_travel <place> · /arena travel
    'arena_relocate': (0, None),  # /arena_relocate <place> · /arena relocate
    'arena_passport2': (0, None),  # /arena_passport2  · /arena passport2
    'arena_visa2': (0, None),  # /arena_visa2 <country> [type] · /arena visa2
    'arena_pass': (0, None),  # /arena_pass buy [tier]|gift <member> [tier]|status · /arena pass
    'arena_titles': (0, None),  # /arena_titles [member] · /arena titles
    # wave 33: Life Sim (13) + Design/UX (6) primaries
    'arena_life': (0, None),  # /arena_life  · /arena life
    'arena_life_needs': (0, None),  # /arena_life_needs [sleep|eat|shower|party|gym|stroll|clinic] · /arena life_needs [sleep|eat|shower|party|gym|stroll|clinic]
    'arena_life_career': (0, None),  # /arena_life_career [apply <track>|work|promote] · /arena life_career [apply <track>|work|promote]
    'arena_life_study': (0, None),  # /arena_life_study [train <skill>|enroll <degree>|study] · /arena life_study [train <skill>|enroll <degree>|study]
    'arena_life_gigs': (0, None),  # /arena_life_gigs [do <id>|post <pay> <title>|take <id>] · /arena life_gigs [do <id>|post <pay> <title>|take <id>]
    'arena_life_market': (0, None),  # /arena_life_market [buy|sell <good> <qty>] · /arena life_market [buy|sell <good> <qty>]
    'arena_life_home': (0, None),  # /arena_life_home [move <tier>|rent|furniture <id>|repair] · /arena life_home [move <tier>|rent|furniture <id>|repair]
    'arena_life_business': (0, None),  # /arena_life_business [found <type>|hire|price <x>|stock <n>|serve|collect] · /arena life_business [found <type>|hire|price <x>|stock <n>|serve|collect]
    'arena_life_transport': (0, None),  # /arena_life_transport [ride <district>|found|fare <n>|collect] · /arena life_transport [ride <district>|found|fare <n>|collect]
    'arena_life_bank': (0, None),  # /arena_life_bank [deposit|withdraw <n>|bond <n> <days>|redeem <id>] · /arena life_bank [deposit|withdraw <n>|bond <n> <days>|redeem <id>]
    'arena_life_missions': (0, None),  # /arena_life_missions [claim] · /arena life_missions [claim]
    'arena_life_gems': (0, None),  # /arena_life_gems [dig <district>|sell <rarity>|set] · /arena life_gems [dig <district>|sell <rarity>|set]
    'arena_life_politics': (0, None),  # /arena_life_politics [nominate|vote|wage <n>|rate <pct>|law ...] · /arena life_politics [nominate|vote|wage <n>|rate <pct>|law ...]
    # wave 49: Empire primaries (24; DepartmentHub dispatch;
    # arity 0..n — dispatch owns usage/authority, fake Paystack)
    'arena_empire': (0, None),  # /arena_empire · /arena empire
    'arena_empire_work': (0, None),  # /arena_empire_work · /arena empire_work
    'arena_empire_paytax': (0, None),  # /arena_empire_paytax [amount] · /arena empire_paytax [amount]
    'arena_empire_transport': (0, None),  # /arena_empire_transport · /arena empire_transport
    'arena_empire_garage': (0, None),  # /arena_empire_garage [okada|keke|bus|truck] · /arena empire_garage [okada|keke|bus|truck]
    'arena_empire_promotion': (0, None),  # /arena_empire_promotion · /arena empire_promotion
    'arena_empire_quest': (0, None),  # /arena_empire_quest [claim] · /arena empire_quest [claim]
    'arena_empire_collect': (0, None),  # /arena_empire_collect · /arena empire_collect
    'arena_empire_deposit': (0, None),  # /arena_empire_deposit <amount|all|half|percent> [bank|vault|safe] · /arena empire_deposit <amount|all|half|percent> [bank|vault|safe]
    'arena_empire_land': (0, None),  # /arena_empire_land [buy <district> [qty] [bulk]] · /arena empire_land [buy <district> [qty] [bulk]]
    'arena_empire_auction': (0, None),  # /arena_empire_auction [open <district>|bid <id> <amount>|settle <id>] · /arena empire_auction [open <district>|bid <id> <amount>|settle <id>]
    'arena_empire_rentinfo': (0, None),  # /arena_empire_rentinfo · /arena empire_rentinfo
    'arena_empire_pass': (0, None),  # /arena_empire_pass [silver|gold|diamond] · /arena empire_pass [silver|gold|diamond]
    'arena_empire_checkout': (0, None),  # /arena_empire_checkout <silver|gold|diamond>|confirm <ref> [1|2] · /arena empire_checkout <silver|gold|diamond>|confirm <ref> [1|2]
    'arena_empire_bunker': (0, None),  # /arena_empire_bunker [stash|retrieve <diamonds>] · /arena empire_bunker [stash|retrieve <diamonds>]
    'arena_empire_safe': (0, None),  # /arena_empire_safe [deposit|withdraw <amount|all|half|percent>|statement] · /arena empire_vault [deposit|withdraw <amount|all|half|percent>|statement] (safe = plain alias)
    'arena_empire_council': (0, None),  # /arena_empire_council [appoint [member]] · /arena empire_council [appoint [member]]
    'arena_empire_decree': (0, None),  # /arena_empire_decree [propose <tax_rate|rent_cap|amnesty|restock> [value]|vote <id>] · /arena empire_decree [propose <tax_rate|rent_cap|amnesty|restock> [value]|vote <id>]
    'arena_empire_hub': (0, None),  # /arena_empire_hub [gun <pistol|shotgun|rifle>|ammo <1|2|3> [packs]|rob <member>|shoot <member>|defence [stance]] · /arena empire_hub [gun <pistol|shotgun|rifle>|ammo <1|2|3> [packs]|rob <member>|shoot <member>|defence [stance]]
    'arena_empire_mercenary': (0, None),  # /arena_empire_mercenary [tier] [days] · /arena empire_mercenary [tier] [days]
    'arena_empire_vest': (0, None),  # /arena_empire_vest [tier] · /arena empire_vest [tier]
    'arena_empire_mine': (0, None),  # /arena_empire_mine [sell <ember|river|star|all> <qty|all>|board] · /arena empire_mine [sell <ember|river|star|all> <qty|all>|board]
    'arena_empire_index': (0, None),  # /arena_empire_index [long|short <margin> <leverage>|close <id>|check] · /arena empire_index [long|short <margin> <leverage>|close <id>|check]
    'arena_empire_bail': (0, None),  # /arena_empire_bail [<member>|pardon <member>|jail <member> [hours]] · /arena empire_bail [<member>|pardon <member>|jail <member> [hours]]
    # wave 51: Championship primaries (8; DepartmentHub
    # dispatch; arity 0..n — dispatch owns usage/authority)
    'arena_tournament': (0, None),  # /arena_tournament · /arena tournament · /arena cup
    'arena_tournament_enter': (0, None),  # /arena_tournament_enter · /arena cup_enter
    'arena_tournament_withdraw': (0, None),  # /arena_tournament_withdraw [forfeit] · /arena cup_withdraw
    'arena_tournament_bet': (0, None),  # /arena_tournament_bet [<entrant> <amount> [match <id>]] · /arena cup_bet
    'arena_tournament_tactic': (0, None),  # /arena_tournament_tactic <press|balance|counter|forfeit> · /arena cup_tactic
    'arena_tournament_bracket': (0, None),  # /arena_tournament_bracket · /arena cup_bracket
    'arena_tournament_honours': (0, None),  # /arena_tournament_honours · /arena cup_honours
    'arena_tournament_advance': (0, None),  # /arena_tournament_advance [force|cancel] · /arena cup_advance
    # wave 51: Card Atelier primaries (3; DepartmentHub
    # dispatch; arity 0..n — dispatch owns usage)
    'arena_land_card': (0, None),  # /arena_land_card [district] [count] [neon|royal|lagos_pop] · /arena land_card
    'arena_rich_list_card': (0, None),  # /arena_rich_list_card [neon|royal|lagos_pop] · /arena rich_list_card
    'arena_tournament_card': (0, None),  # /arena_tournament_card [neon|royal|lagos_pop] · /arena tournament_card
    'arena_canary': (0, None),  # /arena_canary [judge [mode]|seal|verify|sabotage <mode>|repair|receipts|verify_chain|latency|quarantine|status] · /arena canary
    'arena_dice': (0, None),  # /arena_dice [high|low|seven|doubles <stake>|total <2-12> <stake>|rules|audit] · /arena dice
    'arena_carnival': (0, None),  # wave54
    'arena_carnival_pass': (0, None),  # wave54
    'arena_carnival_stalls': (0, None),  # wave54
    'arena_carnival_games': (0, None),  # wave54
    'arena_carnival_shows': (0, None),  # wave54
    'arena_carnival_quest': (0, None),  # wave54
    'arena_carnival_board': (0, None),  # wave54
    'arena_carnival_advance': (0, None),  # wave54
    'arena_guild': (0, None),  # wave54
    'arena_guild_found': (0, None),  # wave54
    'arena_guild_join': (0, None),  # wave54
    'arena_guild_leave': (0, None),  # wave54
    'arena_guild_treasury': (0, None),  # wave54
    'arena_guild_quests': (0, None),  # wave54
    'arena_guild_war': (0, None),  # wave54
    'arena_guild_diplomacy': (0, None),  # wave54
    'arena_guild_board': (0, None),  # wave54
    'festival_card': (0, None),  # wave54
    'arena_moment_card': (0, None),  # wave54
    'arena_saga': (0, None),  # /arena_saga · /arena saga
    'arena_saga_choose': (0, None),  # /arena_saga_choose <1|2|3> · /arena saga choose <1|2|3>
    'arena_saga_rep': (0, None),  # /arena_saga_rep · /arena saga rep
    'arena_saga_npc': (0, None),  # /arena_saga_npc [name] · /arena saga npc [name]
    'arena_saga_history': (0, None),  # /arena_saga_history · /arena saga history
    'arena_seasonal': (0, None),  # /arena_seasonal · /arena seasonal [tick: room owner/admin]
    'arena_seasonal_calendar': (0, None),  # /arena_seasonal_calendar [year|all] · /arena holidays
    'arena_seasonal_next': (0, None),  # /arena_seasonal_next · /arena seasonal_next
    'arena_seasonal_join': (0, None),  # /arena_seasonal_join [observance] · /arena seasonal_join
    'arena_seasonal_random': (0, None),  # /arena_seasonal_random · /arena seasonal_random
    'arena_seasonal_stage': (0, None),  # /arena_seasonal_stage · /arena seasonal_stage
    'arena_seasonal_titles': (0, None),  # /arena_seasonal_titles [equip <title>] · /arena seasonal_titles
    'arena_seasonal_board': (0, None),  # /arena_seasonal_board · /arena seasonal_board
    'arena_christmas_eve': (0, None),  # /arena_christmas_eve [year] · /arena christmas_eve
    'arena_seasonal_arc': (0, None),  # /arena_seasonal_arc [observance] [advance] · /arena seasonal_arc
    'arena_seasonal_combo': (0, None),  # /arena_seasonal_combo [join] · /arena seasonal_combo
    'arena_seasonal_personal': (0, None),  # /arena_seasonal_personal [add <kind> <MM-DD> <label> [private] [show_age]|celebrate [id]|remove <id>] · /arena seasonal_personal
    'arena_seasonal_economy': (0, None),  # /arena_seasonal_economy · /arena seasonal_economy
    'arena_seasonal_countdown': (0, None),  # /arena_seasonal_countdown [days] · /arena seasonal_countdown
    'arena_seasonal_chain': (0, None),  # /arena_seasonal_chain [claim] · /arena seasonal_chain
    'arena_seasonal_traditions': (0, None),  # /arena_seasonal_traditions [on|off <tradition>] (room admins toggle) · /arena seasonal_traditions
    'arena_floor_crypto': (0, None),  # /arena_floor_crypto · /arena floor_crypto
    'arena_floor_forex': (0, None),  # /arena_floor_forex · /arena floor_forex
    'arena_floor_stocks': (0, None),  # /arena_floor_stocks · /arena floor_stocks
    'arena_floor_buycrypto': (0, None),  # /arena_floor_buycrypto · /arena floor_buycrypto
    'arena_floor_sellcrypto': (0, None),  # /arena_floor_sellcrypto · /arena floor_sellcrypto
    'arena_floor_trade': (0, None),  # /arena_floor_trade · /arena floor_trade
    'arena_floor_portfolio': (0, None),  # /arena_floor_portfolio · /arena floor_portfolio
    'arena_floor_shop': (0, None),  # /arena_floor_shop · /arena floor_shop
    'arena_floor_buy': (0, None),  # /arena_floor_buy · /arena floor_buy
    'arena_floor_buyland': (0, None),  # /arena_floor_buyland · /arena floor_buyland
    'arena_floor_land': (0, None),  # /arena_floor_land · /arena floor_land
    'arena_floor_rent': (0, None),  # /arena_floor_rent · /arena floor_rent
    'arena_floor_nuke': (0, None),  # /arena_floor_nuke · /arena floor_nuke
    'arena_floor_bunker': (0, None),  # /arena_floor_bunker · /arena floor_bunker
    'arena_floor_heal': (0, None),  # /arena_floor_heal · /arena floor_heal
    'arena_floor_treatment': (0, None),  # /arena_floor_treatment · /arena floor_treatment
    'arena_floor_discharge': (0, None),  # /arena_floor_discharge · /arena floor_discharge
    'arena_floor_support': (0, None),  # /arena_floor_support · /arena floor_support
    'arena_floor_tickets': (0, None),  # /arena_floor_tickets · /arena floor_tickets
    'arena_floor_wallet': (0, None),  # /arena_floor_wallet · /arena floor_wallet
    'arena_floor_deposit': (0, None),  # /arena_floor_deposit · /arena floor_deposit
    'arena_floor_withdraw': (0, None),  # /arena_floor_withdraw · /arena floor_withdraw
    'arena_floor_safe': (0, None),  # /arena_floor_safe · /arena floor_safe
    'arena_floor_rob': (0, None),  # /arena_floor_rob · /arena floor_rob
    'arena_floor_shoot': (0, None),  # /arena_floor_shoot · /arena floor_shoot
    'arena_floor_fish': (0, None),  # /arena_floor_fish · /arena floor_fish
    'arena_floor_mine': (0, None),  # /arena_floor_mine · /arena floor_mine
    'arena_floor_grant': (0, None),  # /arena_floor_grant · /arena floor_grant
    'arena_floor_military': (0, None),  # /arena_floor_military · /arena floor_military
    'arena_floor_hire': (0, None),  # /arena_floor_hire · /arena floor_hire
    'arena_floor_armoury': (0, None),  # /arena_floor_armoury · /arena floor_armoury
    'arena_floor_clash': (0, None),  # /arena_floor_clash · /arena floor_clash
    'arena_floor_bankheist': (0, None),  # /arena_floor_bankheist · /arena floor_bankheist
    'arena_floor_bail': (0, None),  # /arena_floor_bail · /arena floor_bail
    'arena_floor_lockdown': (0, None),  # /arena_floor_lockdown · /arena floor_lockdown
    'arena_floor_patrol': (0, None),  # /arena_floor_patrol · /arena floor_patrol
    'arena_floor_ngx': (0, None),  # /arena_floor_ngx · /arena floor_ngx
    'arena_floor_build': (0, None),
    'arena_floor_paytax': (0, None),
    'arena_floor_lands': (0, None),
    'arena_floor_help': (0, None),
    'arena_floor_menu': (0, None),
    'arena_floor_register': (0, None),
    'arena_floor_daily': (0, None),
    'arena_floor_weekly': (0, None),
    'arena_floor_claim': (0, None),
    'arena_floor_checkin': (0, None),
    'arena_floor_quest': (0, None),
    'arena_floor_work': (0, None),
    'arena_floor_jobs': (0, None),
    'arena_floor_apply': (0, None),
    'arena_floor_loan': (0, None),
    'arena_floor_repay': (0, None),
    'arena_floor_crash': (0, None),
    'arena_floor_rain': (0, None),
    'arena_floor_grab': (0, None),
    'arena_floor_odds': (0, None),
    'arena_floor_matchbet': (0, None),
    'arena_floor_family': (0, None),
    'arena_floor_marry': (0, None),
    'arena_floor_acceptmarry': (0, None),
    'arena_floor_date': (0, None),
    'arena_floor_adopt': (0, None),
    'arena_floor_divorce': (0, None),
    'arena_floor_states': (0, None),
    'arena_floor_gov': (0, None),
    'arena_floor_passport': (0, None),
    'arena_floor_visa': (0, None),
    'arena_floor_fly': (0, None),
    'arena_floor_vote': (0, None),
    'arena_floor_council': (0, None),
    'arena_floor_warden': (0, None),
    'arena_floor_nightshield': (0, None),
    'arena_floor_activeworks': (0, None),
    'arena_floor_postwork': (0, None),
    'arena_floor_dowork': (0, None),
    'arena_floor_cancelwork': (0, None),
    'arena_floor_hangar': (0, None),
    'arena_floor_buyjet': (0, None),
    'arena_floor_buyyacht': (0, None),
    'arena_floor_buyisland': (0, None),
    'arena_floor_crate': (0, None),
    'arena_floor_opencrate': (0, None),
    'arena_floor_lore': (0, None),
    'arena_floor_map': (0, None),
    'arena_floor_shards': (0, None),
    'arena_floor_notes': (0, None),  # /arena_floor_notes · /arena floor_notes
    'arena_floor_antibadword': (0, None),  # /arena_floor_antibadword · /arena floor_antibadword
    'arena_floor_addbadword': (0, None),  # /arena_floor_addbadword · /arena floor_addbadword
    'arena_floor_delbadword': (0, None),  # /arena_floor_delbadword · /arena floor_delbadword
    'arena_floor_listbannedwords': (0, None),  # /arena_floor_listbannedwords · /arena floor_listbannedwords
    'arena_floor_threads': (0, None),  # /arena_floor_threads · /arena floor_threads
    'arena_floor_docai': (0, None),  # /arena_floor_docai · /arena floor_docai
    'arena_floor_emojimix': (0, None),  # /arena_floor_emojimix · /arena floor_emojimix
    'arena_floor_logo': (0, None),  # /arena_floor_logo · /arena floor_logo
    'arena_floor_define': (0, None),  # /arena_floor_define · /arena floor_define
    'arena_floor_country': (0, None),  # /arena_floor_country · /arena floor_country
    'arena_floor_movieinfo': (0, None),  # /arena_floor_movieinfo · /arena floor_movieinfo
    'arena_floor_asawo': (0, None),  # /arena_floor_asawo · /arena floor_asawo
    'arena_floor_club': (0, None),  # /arena_floor_club · /arena floor_club
    'arena_floor_beg': (0, None),  # /arena_floor_beg · /arena floor_beg
    'arena_floor_clanshield': (0, None),  # /arena_floor_clanshield · /arena floor_clanshield
    'arena_floor_clanheat': (0, None),  # /arena_floor_clanheat · /arena floor_clanheat
    'arena_floor_rr': (0, None),  # /arena_floor_rr · /arena floor_rr
    'arena_floor_scamraid': (0, None),  # /arena_floor_scamraid · /arena floor_scamraid
    'arena_floor_rumour': (0, None),  # /arena_floor_rumour · /arena floor_rumour
    'arena_floor_lowkey': (0, None),  # /arena_floor_lowkey · /arena floor_lowkey
    'arena_floor_bank': (0, None),  # /arena_floor_bank · /arena floor_bank
    'arena_floor_cars': (0, None),  # /arena_floor_cars · /arena floor_cars
    'arena_floor_cashout': (0, None),  # /arena_floor_cashout · /arena floor_cashout
    'arena_floor_cf': (0, None),  # /arena_floor_cf · /arena floor_cf
    'arena_floor_cityheist': (0, None),  # /arena_floor_cityheist · /arena floor_cityheist
    'arena_floor_dare': (0, None),  # /arena_floor_dare · /arena floor_dare
    'arena_floor_devjoke': (0, None),  # /arena_floor_devjoke · /arena floor_devjoke
    'arena_floor_dice': (0, None),  # /arena_floor_dice · /arena floor_dice
    'arena_floor_eightball': (0, None),  # /arena_floor_eightball · /arena floor_eightball
    'arena_floor_exit': (0, None),  # /arena_floor_exit · /arena floor_exit
    'arena_floor_flip': (0, None),  # /arena_floor_flip · /arena floor_flip
    'arena_floor_forcesurrender': (0, None),  # /arena_floor_forcesurrender · /arena floor_forcesurrender
    'arena_floor_gameshop': (0, None),  # /arena_floor_gameshop · /arena floor_gameshop
    'arena_floor_guess': (0, None),  # /arena_floor_guess · /arena floor_guess
    'arena_floor_hack': (0, None),  # /arena_floor_hack · /arena floor_hack
    'arena_floor_hospital': (0, None),  # /arena_floor_hospital · /arena floor_hospital
    'arena_floor_img': (0, None),  # /arena_floor_img · /arena floor_img
    'arena_floor_insurance': (0, None),  # /arena_floor_insurance · /arena floor_insurance
    'arena_floor_jail': (0, None),  # /arena_floor_jail · /arena floor_jail
    'arena_floor_leaderboard': (0, None),  # /arena_floor_leaderboard · /arena floor_leaderboard
    'arena_floor_livescore': (0, None),  # /arena_floor_livescore · /arena floor_livescore
    'arena_floor_loveserver': (0, None),  # /arena_floor_loveserver · /arena floor_loveserver
    'arena_floor_mathgame': (0, None),  # /arena_floor_mathgame · /arena floor_mathgame
    'arena_floor_move': (0, None),  # /arena_floor_move · /arena floor_move
    'arena_floor_nextmatch': (0, None),  # /arena_floor_nextmatch · /arena floor_nextmatch
    'arena_floor_pardon': (0, None),  # /arena_floor_pardon · /arena floor_pardon
    'arena_floor_quoteofday': (0, None),  # /arena_floor_quoteofday · /arena floor_quoteofday
    'arena_floor_rank': (0, None),  # /arena_floor_rank · /arena floor_rank
    'arena_floor_roll': (0, None),  # /arena_floor_roll · /arena floor_roll
    'arena_floor_roseday': (0, None),  # /arena_floor_roseday · /arena floor_roseday
    'arena_floor_run': (0, None),  # /arena_floor_run · /arena floor_run
    'arena_floor_scamhunt': (0, None),  # /arena_floor_scamhunt · /arena floor_scamhunt
    'arena_floor_secrets': (0, None),  # /arena_floor_secrets · /arena floor_secrets
    'arena_floor_sell': (0, None),  # /arena_floor_sell · /arena floor_sell
    'arena_floor_shayari': (0, None),  # /arena_floor_shayari · /arena floor_shayari
    'arena_floor_ship': (0, None),  # /arena_floor_ship · /arena floor_ship
    'arena_floor_spray': (0, None),  # /arena_floor_spray · /arena floor_spray
    'arena_floor_surrender': (0, None),  # /arena_floor_surrender · /arena floor_surrender
    'arena_floor_tictactoe': (0, None),  # /arena_floor_tictactoe · /arena floor_tictactoe
    'arena_floor_topgamers': (0, None),  # /arena_floor_topgamers · /arena floor_topgamers
    'arena_floor_transfer': (0, None),  # /arena_floor_transfer · /arena floor_transfer
    'arena_floor_truth': (0, None),  # /arena_floor_truth · /arena floor_truth
    'arena_floor_tweet': (0, None),  # /arena_floor_tweet · /arena floor_tweet
    'arena_floor_urban': (0, None),  # /arena_floor_urban · /arena floor_urban
    'arena_floor_settlematch': (0, None),  # /arena_floor_settlematch · /arena floor_settlematch
    'arena_floor_hug': (0, None),  # /arena_floor_hug · /arena floor_hug
    'arena_floor_kiss': (0, None),  # /arena_floor_kiss · /arena floor_kiss
    'arena_floor_slap': (0, None),  # /arena_floor_slap · /arena floor_slap
    'arena_floor_bite': (0, None),  # /arena_floor_bite · /arena floor_bite
    'arena_floor_pat': (0, None),  # /arena_floor_pat · /arena floor_pat
    'arena_floor_poke': (0, None),  # /arena_floor_poke · /arena floor_poke
    'arena_floor_cuddle': (0, None),  # /arena_floor_cuddle · /arena floor_cuddle
    'arena_floor_dance': (0, None),  # /arena_floor_dance · /arena floor_dance
    'arena_floor_wave': (0, None),  # /arena_floor_wave · /arena floor_wave
    'arena_floor_wink': (0, None),  # /arena_floor_wink · /arena floor_wink
    'arena_floor_blush': (0, None),  # /arena_floor_blush · /arena floor_blush
    'arena_floor_cry': (0, None),  # /arena_floor_cry · /arena floor_cry
    'arena_floor_happy': (0, None),  # /arena_floor_happy · /arena floor_happy
    'arena_floor_sleep': (0, None),  # /arena_floor_sleep · /arena floor_sleep
    'arena_floor_smile': (0, None),  # /arena_floor_smile · /arena floor_smile
    'arena_floor_smug': (0, None),  # /arena_floor_smug · /arena floor_smug
    'arena_floor_stare': (0, None),  # /arena_floor_stare · /arena floor_stare
    'arena_floor_tickle': (0, None),  # /arena_floor_tickle · /arena floor_tickle
    'arena_floor_punch': (0, None),  # /arena_floor_punch · /arena floor_punch
    'arena_floor_smack': (0, None),  # /arena_floor_smack · /arena floor_smack
    'arena_floor_compliment': (0, None),  # /arena_floor_compliment · /arena floor_compliment
    'arena_floor_flirt': (0, None),  # /arena_floor_flirt · /arena floor_flirt
    'arena_floor_glance': (0, None),  # /arena_floor_glance · /arena floor_glance
    'arena_floor_goodnight': (0, None),  # /arena_floor_goodnight · /arena floor_goodnight
    'arena_floor_insult': (0, None),  # /arena_floor_insult · /arena floor_insult
    'arena_floor_roast': (0, None),  # /arena_floor_roast · /arena floor_roast
    'arena_floor_simp': (0, None),  # /arena_floor_simp · /arena floor_simp
    'arena_floor_stupid': (0, None),  # /arena_floor_stupid · /arena floor_stupid
    'arena_floor_cheers': (0, None),  # /arena_floor_cheers · /arena floor_cheers
    'arena_floor_bonk': (0, None),  # /arena_floor_bonk · /arena floor_bonk
    'arena_floor_bully': (0, None),  # /arena_floor_bully · /arena floor_bully
    'arena_floor_cringe': (0, None),  # /arena_floor_cringe · /arena floor_cringe
    'arena_floor_facepalm': (0, None),  # /arena_floor_facepalm · /arena floor_facepalm
    'arena_floor_feed': (0, None),  # /arena_floor_feed · /arena floor_feed
    'arena_floor_handhold': (0, None),  # /arena_floor_handhold · /arena floor_handhold
    'arena_floor_highfive': (0, None),  # /arena_floor_highfive · /arena floor_highfive
    'arena_floor_kill': (0, None),  # /arena_floor_kill · /arena floor_kill
    'arena_floor_lick': (0, None),  # /arena_floor_lick · /arena floor_lick
    'arena_floor_nom': (0, None),  # /arena_floor_nom · /arena floor_nom
    'arena_floor_pout': (0, None),  # /arena_floor_pout · /arena floor_pout
    'arena_floor_yeet': (0, None),  # /arena_floor_yeet · /arena floor_yeet
    'arena_floor_awoo': (0, None),  # /arena_floor_awoo · /arena floor_awoo
    'arena_floor_baka': (0, None),  # /arena_floor_baka · /arena floor_baka
    'arena_floor_wasted': (0, None),  # /arena_floor_wasted · /arena floor_wasted
    'arena_floor_animechar': (0, None),  # /arena_floor_animechar · /arena floor_animechar
    'arena_floor_youtubemedia': (0, None),  # /arena_floor_youtubemedia · /arena floor_youtubemedia
    'arena_floor_acertijo': (0, None),  # /arena_floor_acertijo · /arena floor_acertijo
    'arena_floor_addcash': (0, None),  # /arena_floor_addcash · /arena floor_addcash
    'arena_floor_givecash': (0, None),  # /arena_floor_givecash · /arena floor_givecash
    'arena_floor_adv': (0, None),  # /arena_floor_adv · /arena floor_adv
    'arena_floor_alive': (0, None),  # /arena_floor_alive · /arena floor_alive
    'arena_floor_animuquote': (0, None),  # /arena_floor_animuquote · /arena floor_animuquote
    'arena_floor_answer': (0, None),  # /arena_floor_answer · /arena floor_answer
    'arena_floor_antidisrespect': (0, None),  # /arena_floor_antidisrespect · /arena floor_antidisrespect
    'arena_floor_antigames': (0, None),  # /arena_floor_antigames · /arena floor_antigames
    'arena_floor_blur': (0, None),  # /arena_floor_blur · /arena floor_blur
    'arena_floor_boooooooot': (0, None),  # /arena_floor_boooooooot · /arena floor_boooooooot
    'arena_floor_bountydrop': (0, None),  # /arena_floor_bountydrop · /arena floor_bountydrop
    'arena_floor_claimbounty': (0, None),  # /arena_floor_claimbounty · /arena floor_claimbounty
    'arena_floor_buyvip': (0, None),  # /arena_floor_buyvip · /arena floor_buyvip
    'arena_floor_cap': (0, None),  # /arena_floor_cap · /arena floor_cap
    'arena_floor_claimjackpot': (0, None),  # /arena_floor_claimjackpot · /arena floor_claimjackpot
    'arena_floor_megajackpot': (0, None),  # /arena_floor_megajackpot · /arena floor_megajackpot
    'arena_floor_clean': (0, None),  # /arena_floor_clean · /arena floor_clean
    'arena_floor_coffee': (0, None),  # /arena_floor_coffee · /arena floor_coffee
    'arena_floor_confirm': (0, None),  # /arena_floor_confirm · /arena floor_confirm
    'arena_floor_cancel': (0, None),  # /arena_floor_cancel · /arena floor_cancel
    'arena_floor_dailycap': (0, None),  # /arena_floor_dailycap · /arena floor_dailycap
    'arena_floor_del': (0, None),  # /arena_floor_del · /arena floor_del
    'arena_floor_delvoice': (0, None),  # /arena_floor_delvoice · /arena floor_delvoice
    'arena_floor_forbeslist': (0, None),  # /arena_floor_forbeslist · /arena floor_forbeslist
    'arena_floor_globallb': (0, None),  # /arena_floor_globallb · /arena floor_globallb
    'arena_floor_groupstatus': (0, None),  # /arena_floor_groupstatus · /arena floor_groupstatus
    'arena_floor_invitebonus': (0, None),  # /arena_floor_invitebonus · /arena floor_invitebonus
    'arena_floor_iplookup': (0, None),  # /arena_floor_iplookup · /arena floor_iplookup
    'arena_floor_kingmaker': (0, None),  # /arena_floor_kingmaker · /arena floor_kingmaker
    'arena_floor_kingmakers': (0, None),  # /arena_floor_kingmakers · /arena floor_kingmakers
    'arena_floor_livematch': (0, None),  # /arena_floor_livematch · /arena floor_livematch
    'arena_floor_mathfact': (0, None),  # /arena_floor_mathfact · /arena floor_mathfact
    'arena_floor_sciencefact': (0, None),  # /arena_floor_sciencefact · /arena floor_sciencefact
    'arena_floor_pelicula': (0, None),  # /arena_floor_pelicula · /arena floor_pelicula
    'arena_floor_ref': (0, None),  # /arena_floor_ref · /arena floor_ref
    'arena_floor_remove': (0, None),  # /arena_floor_remove · /arena floor_remove
    'arena_floor_respectwatch': (0, None),  # /arena_floor_respectwatch · /arena floor_respectwatch
    'arena_floor_reward': (0, None),  # /arena_floor_reward · /arena floor_reward
    'arena_floor_rvo': (0, None),  # /arena_floor_rvo · /arena floor_rvo
    'arena_floor_savestatus': (0, None),  # /arena_floor_savestatus · /arena floor_savestatus
    'arena_floor_score': (0, None),  # /arena_floor_score · /arena floor_score
    'arena_floor_scores': (0, None),  # /arena_floor_scores · /arena floor_scores
    'arena_floor_speed': (0, None),  # /arena_floor_speed · /arena floor_speed
    'arena_floor_stackoverflow': (0, None),  # /arena_floor_stackoverflow · /arena floor_stackoverflow
    'arena_floor_stsexclude': (0, None),  # /arena_floor_stsexclude · /arena floor_stsexclude
    'arena_floor_stsinclude': (0, None),  # /arena_floor_stsinclude · /arena floor_stsinclude
    'arena_floor_switchfake': (0, None),  # /arena_floor_switchfake · /arena floor_switchfake
    'arena_floor_tier': (0, None),  # /arena_floor_tier · /arena floor_tier
    'arena_floor_vo': (0, None),  # /arena_floor_vo · /arena floor_vo
    'arena_floor_waste': (0, None),  # /arena_floor_waste · /arena floor_waste
    'arena_floor_fakemode': (0, None),  # /arena_floor_fakemode · /arena floor_fakemode
    'arena_floor_myschedules': (0, None),  # /arena_floor_myschedules · /arena floor_myschedules
    'arena_floor_schedule': (0, None),  # /arena_floor_schedule · /arena floor_schedule
    'arena_floor_unschedule': (0, None),  # /arena_floor_unschedule · /arena floor_unschedule
    'arena_floor_setchannel': (0, None),  # /arena_floor_setchannel · /arena floor_setchannel
    'arena_floor_sniff': (0, None),  # /arena_floor_sniff · /arena floor_sniff
    'arena_floor_stealthsend': (0, None),  # /arena_floor_stealthsend · /arena floor_stealthsend
    'arena_floor_targetregion': (0, None),  # /arena_floor_targetregion · /arena floor_targetregion
    'arena_floor_torchvoice': (0, None),  # /arena_floor_torchvoice · /arena floor_torchvoice
    'arena_floor_sora': (0, None),  # /arena_floor_sora · /arena floor_sora
    'arena_floor_purge4h': (0, None),  # /arena_floor_purge4h · /arena floor_purge4h
    'arena_floor_tagnotadmin': (0, None),  # /arena_floor_tagnotadmin · /arena floor_tagnotadmin
    'arena_floor_warnings': (0, None),  # /arena_floor_warnings · /arena floor_warnings
    'arena_floor_devonai': (0, None),  # /arena_floor_devonai · /arena floor_devonai
    'arena_floor_play': (0, None),  # /arena_floor_play · /arena floor_play
    'arena_floor_leave': (0, None),  # /arena_floor_leave · /arena floor_leave
    'arena_floor_season': (0, None),  # /arena_floor_season · /arena floor_season
    'arena_floor_heist': (0, None),  # /arena_floor_heist · /arena floor_heist
    'arena_floor_taxes': (0, None),  # /arena_floor_taxes · /arena floor_taxes
    'arena_floor_apk': (0, None),  # /arena_floor_apk · /arena floor_apk
    'arena_floor_modmake': (0, None),  # /arena_floor_modmake · /arena floor_modmake
    'arena_floor_travel': (0, None),  # /arena_floor_travel · /arena floor_travel
    'arena_floor_buypassport': (0, None),  # /arena_floor_buypassport · /arena floor_buypassport
    'arena_floor_torchpass': (0, None),  # /arena_floor_torchpass · /arena floor_torchpass
    'arena_floor_anticall': (0, None),  # /arena_floor_anticall · /arena floor_anticall
    'arena_floor_antichannel': (0, None),  # /arena_floor_antichannel · /arena floor_antichannel
    'arena_floor_antigroupstatus': (0, None),  # /arena_floor_antigroupstatus · /arena floor_antigroupstatus
    'arena_floor_antiviewchannel': (0, None),  # /arena_floor_antiviewchannel · /arena floor_antiviewchannel
    'arena_floor_sellplot': (0, None),  # /arena_floor_sellplot · /arena floor_sellplot
    'arena_floor_giftplot': (0, None),  # /arena_floor_giftplot · /arena floor_giftplot
    'arena_floor_upgrade': (0, None),  # /arena_floor_upgrade · /arena floor_upgrade
    'arena_floor_bridgequeue': (0, None),  # /arena_floor_bridgequeue · /arena floor_bridgequeue
    'arena_floor_councilspend': (0, None),  # /arena_floor_councilspend · /arena floor_councilspend
    'arena_floor_dashboard': (0, None),
    'arena_floor_landmap': (0, None),
    'arena_floor_bridgedrain': (0, None),
    'arena_floor_provision': (0, None),
    'arena_floor_buybot': (0, None),
    'arena_floor_redeem': (0, None),
    'arena_floor_webdashboard': (0, None),
    'arena_floor_slots': (0, None),
    'arena_floor_slotodds': (0, None),
    'arena_floor_embassy': (0, None),
    'arena_floor_appeal': (0, None),
    'arena_floor_stamps': (0, None),
    'arena_floor_travelhistory': (0, None),
    'arena_floor_mathboard': (0, None),
    'arena_floor_pres': (0, None),
    'arena_floor_referendum': (0, None),
    'arena_floor_impeach': (0, None),
    'arena_floor_debate': (0, None),
    'design': (0, None),  # /design [identity|card|audit|benchmark|preview|tokens|checklist] [season]
    'design_identity': (0, None),  # /design_identity [season]
    'design_card': (0, None),  # /design_card [kind|season] [title...]
    'design_audit': (0, None),  # /design_audit [text...]
    'design_benchmark': (0, None),  # /design_benchmark [season]
    'design_preview': (0, None),  # /design_preview [platform] [season]
    'design_tokens': (0, None),  # /design_tokens [neon|royal|lagos_pop] [season]
    'design_checklist': (0, None),  # /design_checklist
    "create": (0, None),      # /create [scene|motion] <brief> — procedural creation: an executable description (studio composition / Scene3D document / motion explainer) rendered, inspected and repaired by her own engines — never a generation model
    # per-emotion reaction GIFs (wave C): /<emotion> [@someone] | as a reply —
    # sources + captions live in expression.REACTION_GIFS
    "awoo": (0, None), "baka": (0, None), "bite": (0, None), "blush": (0, None),
    "bonk": (0, None), "bored": (0, None), "bully": (0, None), "cringe": (0, None),
    "cry": (0, None), "cuddle": (0, None), "dance": (0, None), "facepalm": (0, None),
    "feed": (0, None), "glomp": (0, None), "handhold": (0, None), "handshake": (0, None),
    "happy": (0, None), "highfive": (0, None), "hug": (0, None), "kiss": (0, None),
    "laugh": (0, None), "lick": (0, None), "nom": (0, None), "pat": (0, None),
    "poke": (0, None), "pout": (0, None), "shrug": (0, None), "slap": (0, None),
    "sleep": (0, None), "smile": (0, None), "smug": (0, None), "stare": (0, None),
    "thumbsup": (0, None), "tickle": (0, None), "wave": (0, None), "wink": (0, None),
    "yeet": (0, None),
    # fun one-shots (FEI gap wave D): sources + chains live in
    # social/chat/fun.py — text from health-checked seed chains,
    # pictures attached natively, /calc on the games evaluator.
    # /animequote is NOT here: the anime wave (B) owns that name.
    "joke": (0, None), "dadjoke": (0, None), "progjoke": (0, None),
    "chuck": (0, None), "fact": (0, None), "fact2": (0, None),
    "catfact": (0, None), "numfact": (0, None), "advice": (0, None),
    "quote": (0, None),
    "dog": (0, None), "cat": (0, None), "fox": (0, None),
    "meme": (0, None), "riddle": (0, None), "8ball": (0, None),
    "choose": (1, None),      # /choose <a> or <b> [or <c>…]
    "activity": (0, None), "pokemon": (0, None),
    "history": (0, None), "nasa": (0, None),
    "calc": (1, None),        # /calc <expression> — games evaluator
    # makers & tools (FEI gap wave E): renderers, rungs and
    # chains live in social/chat/makers.py.  /quote is wave
    # D's text quote — NOT taken; the card maker is /qcard,
    # and the census skins are kinds over the one maker.
    "qcard": (0, None),       # /qcard [style] <name> | <text> (or reply)
    "canvasquote": (0, None),  # /qcard in its census skin
    "iqc": (0, None),         # /qcard skin
    "wndwqute": (0, None),    # /qcard skin
    "meme2": (0, None),       # /qcard, meme style
    "fakemsg": (0, None),     # /fakemsg <style> <name> | <text> (or reply)
    "fakettc": (0, None),     # /fakemsg, ttc style
    "nokiamsg": (0, None),    # /fakemsg, chat style
    "fakeff": (0, None),      # /fakemsg, ff style
    "fakeffduo": (0, None),   # /fakemsg, duo style — two speakers
    "ffgirl": (0, None),      # /fakemsg, ff style
    "removebg": (0, None),    # /removebg as a reply to a photo
    "imgedit": (0, None),     # /imgedit filter|crop|resize|rotate|flip|text|watermark|meme|<free text> — reply to a photo, or photo caption
    "productshot": (0, None),  # /productshot [sku <id>] [bg <#hex>] [platforms <a,b>] [price <text>] [watermark <text>] — reply to a product photo, or photo caption
    "flyer": (0, None),       # /flyer <product> | <offer> [template=sale|new_arrival|restock] [size=<platform>] — owner-only
    "qr": (0, None),          # /qr <text> · /qr read (reply)
    "ocr": (0, None),         # /ocr — reply to a photo, or photo caption; optional tesseract language code
    "shorturl": (1, None),    # /shorturl <url>
    "unshorten": (1, None),   # /unshorten <url>
    "bible": (1, None),       # /bible <book> <ch>[:<v>] · /bible search …
    "couplepp": (0, None),    # /couplepp — one artwork, a matched pair
    "pp": (0, None),          # alias of /couplepp
    # mock screens (FakeDetail port): OWNER-ONLY — deliberately
    # NOT in PUBLIC_COMMANDS, so caller_may_run admits the
    # owner alone.  The organ lives in
    # social/chat/mock_screens/, the handler in
    # agents/partner/runtime_mock_screens.py.
    "mock": (0, None),        # /mock [demo|<family>] … (whatsapp/telegram/messenger/snapchat/imessage/sms/instagram)
    # font library (font census S3): OWNER-ONLY — deliberately
    # NOT in PUBLIC_COMMANDS, so caller_may_run admits the
    # owner alone.  The registry lives in
    # media/typography/fontlib.py, the handler in
    # agents/partner/runtime_fonts.py.
    "fonts": (0, None),       # /fonts [search <words>|category <name>|info <family>|categories]
    # chat & privacy (FEI gap wave F): OWNER-ONLY account ops
    # on his personal surfaces — deliberately NOT in
    # PUBLIC_COMMANDS, so caller_may_run admits the owner
    # alone.  Verbs + truth tables live in
    # social/chat/chatops.py and the handler in
    # agents/partner/runtime_chatops.py; the automatic halves
    # (statusreact/anticall/antitag sensing) are personal-organ
    # toggles in the presence pack's home (PERSONAL_TOGGLES).
    "archive": (0, None),     # /archive [chat name] — archive a chat
    "unarchive": (0, None),   # /unarchive [chat name]
    "mutechat": (0, None),    # /mutechat [chat name] — mute the CHAT
    "unmutechat": (0, None),  # /unmutechat [chat name]
    "readchat": (0, None),    # /readchat [chat name] — mark read
    "unreadchat": (0, None),  # /unreadchat [chat name] — mark unread
    "star": (0, 0),           # /star as a reply — star that message
    "unstar": (0, 0),         # /unstar as a reply
    "forward": (1, None),     # /forward <chat> as a reply — forward that message there
    "unsend": (0, 0),         # /unsend as a reply — delete own for all
    "edit": (1, None),        # /edit <new text> as a reply (alias)
    "editmsg": (1, None),     # /editmsg <new text> as a reply
    "antiedit": (0, 1),       # /antiedit [on|off] — edit recovery
    "block": (0, None),       # /block <number/@user> or reply in a DM
    "unblock": (0, None),     # /unblock <number/@user>
    "anticall": (0, None),    # /anticall [on|off|set|video off] — reject WA calls / chosen clip
    "autoread": (0, 1),       # /autoread [on|off] — mark incoming DMs read
    "autotyping": (0, 1),     # /autotyping [on|off] — typing pulse on DM arrival
    "alwaysonline": (0, 1),   # /alwaysonline [on|off] — presence pack always_online
    "autoviewstatus": (0, 1), # /autoviewstatus [on|off] — presence pack status_viewing
    "autodl": (0, 1),         # /autodl [on|off] — auto-download supported links
    "autoreact": (0, 1),      # /autoreact [on|off] — react ❤️ to incoming DMs
    "pmblocker": (0, 1),      # /pmblocker [on|off] — block DM senders
    "autobio": (0, 1),        # /autobio [on|off] — clock in your About/bio
    "autovv": (0, 1),         # /autovv [on|off] — view-once auto-forward to self-chat
    "disappear": (1, None),   # /disappear <off|24h|7d|90d> [chat]
    "fade": (1, None),        # /fade <seconds> <text> — per-message self-delete (plain: fade 30 words)
    "setprefix": (0, 1),      # /setprefix [!] — extra command prefix beside / (plain: setprefix !)
    "echo": (0, None),        # /echo <text> — repeat the words into this chat (plain: echo words)
    "setprefix": (0, 1),      # /setprefix [!] — extra command prefix beside / (plain: setprefix !)
    "echo": (0, None),        # /echo <text> — repeat the words into this chat (plain: echo words)
    "statusreact": (0, None),  # /statusreact [on|off|emoji <e>]
    "viewonce": (0, None),     # /viewonce [n] — reveal a captured view-once
    "vv": (0, None),           # /vv — short form of /viewonce
    "poststatus": (0, None),   # /poststatus [text] — post a status as the owner
    "statusmention": (0, None),  # /statusmention @number words — WA status mentioning people (plain: statusmention @234… words)
    "gstatus": (0, None),      # /gstatus [text] — post a GROUP status as the owner
    "statusaud": (0, None),    # /statusaud [contacts|except …|only …] — the WhatsApp status audience: read or set
    "statusviewers": (0, 1),   # /statusviewers [status id] — who viewed your WhatsApp status
    "sendonce": (0, None),     # /sendonce [caption] — send a photo/video view-once into this chat (rides/replies to media)
    "sendnote": (0, None),     # /sendnote [caption] — send a video as a round video note into this chat (rides/replies to media)
    "chanstory": (1, None),    # /chanstory <channel> [text] — post to a channel as the owner
    "channeltexts": (1, None), # /channeltexts <channel> [options] — a channel's stored texts as a file
    "convtexts": (0, None),     # /convtexts [conversation] [options] — a DM's or group's messages as a file (bare = channel+group picker)
    "convtxt": (0, None),       # /convtxt — alias of /convtexts (bare = channel+group picker)
    "joinlink": (1, None),     # /joinlink <link or code> — join a WhatsApp group via its invite link
    "newgroup": (1, None),     # /newgroup <title> — create a Telegram group as the owner
    "newchannel": (1, None),   # /newchannel <title> — create a Telegram channel as the owner
    "leave": (0, None),        # /leave [chat name] — leave a group or channel as the owner
    "banchecker": (0, None),  # /banchecker [number] — honest signals
    "gcstatus": (0, 0),       # /gcstatus — this group's real stats
    "statusinfo": (0, 0),     # /statusinfo — alias of /gcstatus
    "pollres": (0, 0),        # /pollres as a reply to a poll
    "myprofile": (0, None),   # /myprofile [name|about|photo|username] … — the personal account's identity (WhatsApp + Telegram)
    "privacy": (0, 2),        # /privacy [category value] — the account's privacy settings
    "makepoll": (1, None),    # /makepoll Question | Opt | Opt — a native poll in this chat
    "vcf": (0, None),         # /vcf — this group's people as a contacts (.vcf) file
    "addcontact": (0, None),  # /addcontact Name | +number — add to the Telegram account's contacts
    "sendloc": (1, None),     # /sendloc lat, lng [| name | address] — a location pin in this chat
    "sendcontact": (1, None), # /sendcontact Name | +number — share a contact card in this chat
    "find": (1, None),        # /find words — search this chat's messages
    "findall": (1, None),     # /findall words — search every chat on this surface
    "searchall": (1, None),   # /searchall words — search every chat on every surface
    "sendlater": (1, None),   # /sendlater +2h words — queue a message to land later in this chat (personal Telegram; /schedule is the cron surface)
    "deletechat": (0, None),  # /deletechat [chat name] — delete a conversation as the owner (personal Telegram)
    "clearhistory": (0, None), # /clearhistory [chat name] — wipe a chat's history, keep the chat (personal Telegram)
    "botprofile": (0, None),  # /botprofile [name|description|short] … — a Telegram bot's own identity (bot surfaces)
    "invoice": (1, None),     # /invoice [link] Title | Description | Stars — a Telegram Stars invoice (bot surfaces)
    "labels": (0, None),      # /labels [new|rename|delete|chat|msg …] — the WhatsApp account's labels
    "catalog": (0, None),     # /catalog [add|edit|del …] — the WhatsApp account's product catalog
    "broadcast": (0, None),   # /broadcast — broadcast lists: the honest platform answer
    "wpay": (0, None),        # /wpay — WhatsApp Pay: the honest platform answer
    "tagall": (0, None),      # /tagall [text] — mention all (capped)
    "hidetag": (0, None),     # /hidetag [text] — mention all, hidden
    "fakequote": (1, None),   # /fakequote words | reply — fabricated quote (WhatsApp)
    "antitag": (0, 1),        # /antitag [on|off] — mass-tag DM flags
    "pulse": (0, None),       # /pulse status [slot]=health | config [slot]=editable | set/add/remove/rename/voice/on/off/policy edits | run/catchup/ensure/stories | anchor|confirm|drift|adopt (anchor verbs via the pulses tool)
    "motivation": (0, 2),  # /motivation [status|now|history] [morning|evening] — daily motivation: armed rolls + last runs, a piece now, or recent pieces
    # /research is ONE command (single registry entry — a duplicate key
    # here would silently discard one meaning): ad-hoc web research on
    # any topic, plus the always-on research loop (status/ideas/approve/
    # deny/history/from/ask/docs). Legal questions live under /legal.
    "research": (0, None),
    "code": (1, None),       # /code <what to build> — the coding bot
    "checkpoint": (0, None),  # /checkpoint [label] — snapshot the coding workdir
    "rewind": (0, 1),      # /rewind [n] — restore the nth-latest checkpoint
    "checkpoints": (0, 0),  # /checkpoints — list saved checkpoints
    "py": (1, None),         # /py <python code> — run in the sandbox (-s/-r sessions)
    "remember": (1, None),   # /remember <text> [kind] [tags:a,b]
    "review": (0, 1),       # /review [days] — "how did I do?" representation review
    "representations": (0, None),  # /representations [days] | show <id> | audit [id] — raw representation records + audit trail (owner-only)
    "tutor": (0, None),       # /tutor [guide me] <topic> | answer <text> | hint | stop | status
    "learn": (0, None),        # /learn tutor|quiz|flashcards|mastery|waec|jamb|system — one front door over learn/ (+ learning/system)
    "immune": (0, None),      # /immune status|scan|antibodies|corpus|feeds|mark-fp|quarantine|disarm|arrest|fever|drift|casefile — defensive immune system (owner-only)
    "impossible": (0, None),  # /impossible solve <problem> | status | attempt | dossier | queue | charter | lattice | examples — always-on conceive-and-solve (owner-only)
    "scene": (0, None),  # /scene point <x> <y> [label] | tag <text> | clear | status | page | idle | 3d [software|chromium] — Clicky interaction mechanisms on the scene organ (owner-only)
    "board": (0, None),  # /board new <title> | add <board> <type> <label> [x y w h] | move | remove | bind | undo | redo | show | list | render | page — whiteboard organ (owner-only)
    "photo": (0, None),  # /photo open <path.psd> | edit <id> <op> ... | undo | redo | show | list | save | render | page — Studio photo editor, the PhotoCraft port (owner-only)
    "extensions": (0, None),  # /extensions | install <path-or-url> [sha256=… size=…] | enable|disable <id> | uninstall <id> | theme <id>|none | themes | panels [page] — Studio extensions, the craft-extensions port (owner-only; /studio stays the AniList studio lookup)
    "filmcraft": (0, None),  # /filmcraft create <name> [w h fps] | clip|insert <name> <track> <source> <at> <dur> [kind <k>] | split|trim|lift|extract|ripple_delete <name> <clip> ... | transition|title|caption|marker|grade|duck <name> ... | show <name> | list | render <name> [out] | delete <name> — video editor, the FilmCraft port (owner-only; /film stays the VOD film study)
    "effect": (0, None),  # /effect create <name> [w h fps dur] | layer <name> <kind> ... | keyframe|expression|effect <name> <layer> ... | camera <name> ... | show <name> | list | effects | render <name> [out] | delete <name> — motion compositor, the EffectCraft port (owner-only)
    "artist": (0, None),  # /artist create <title> | layer|pose|camera|location|backdrop|stage|shot <id> ... | show <id> | list | status | compose|generate|edit|cutout|upscale|video <id> ... — artist studio, the ArtCraft port (owner-only)
    "tour": (0, 1),         # /tour — smoke-test every command; /tour <cmd> deep-probes one
    "heal": (0, 1),         # /heal [--dry] | /heal <cmd> — self-healing loop: diagnose + auto-fix broken commands
    "errors": (0, None),   # /errors [list [subsystem] [n]|top [n]|budgets|ack <fp>|resolve <fp>] — error ledger + learned-fix KB (owner-only)
    "diagnose": (0, None), # /diagnose <pasted traceback or error line> | /diagnose last — error doctor over pasted text or the newest incident (owner-only)
    "ekiti": (0, None),       # /ekiti converse <text> | debate <topic> | say <text> | check "<expected>" | tones
    "course": (0, None),      # /course <topic> | waec <subject> | set <field> <value> | build | list | teach <id> | status
    "health": (0, None),      # /health log <text> | timeline | summary [days]
    "train": (0, None),       # /train plan <goal> [equipment] [weeks] | today | readiness | log [completed|skipped] [rpe] | list
    "form": (0, None),        # /form analyze <video> <exercise> | gait <video> | movements | apply <id>
    "film": (0, None),        # /film analyze <video> <game> [exercise] | games | fingerprint [game] | list [game] | export <id>
    "audio": (0, None),       # /audio edit <file> [lang] | fillers <file> [lang] | enhance <file>
    "overview": (0, None),    # /overview make <format> [lang] <Title :: text ;; ...> | list | ask <q> | voices
    "character": (0, None),   # /character talk <name> <question> | list | add <name> [book] | cutoff <name> <N>
    "audiobook": (0, None),  # /audiobook make <epub> [voices...] [stores...] | status
    "graph": (0, None),       # /graph add <type> <label> | link <from> <to> <type> | disrupt <id> [note] | show [id] | breaks <id> | path | sync
    "route": (0, None),       # /route plan <s1>; <s2>; ... | add <label> [lat,lng] | stops | record <from> > <to> <min> [kobo] | stats
    "eta": (0, None),         # /eta <task> [seg=min] ... | record <task> <pred> <actual> | risk <task> <elapsed> | stats [task]
    "congestion": (0, None),  # /congestion status | register <name> [kind] [capacity] | advise <resource> [agents=N] | predict <resource> | alternate <r> <alt>
    "planning": (0, None),   # /planning status|alerts|graph|route|eta|congestion|whatif|logistics|montecarlo|pert|calibration|failures (owner-only, unified planning organ)
    "scam": (0, None),   # /scam assess <message/text/link> | listing <link/text> | status | caps — general scam-signal assessment
    "scamcheck": (0, None),   # /scamcheck <jiji/propertypro link or listing text> [photo:<path>] — six automated scam checks
    "passport": (0, None),    # /passport generate | show | income <band> | history/ref/doc add — verify-once rental passport (owner only)
    "truecost": (0, None),    # /truecost <listing text> | afford <listing> — real move-in cost (owner only)
    "value": (0, None),       # /value <desc> — DIY valuation: range + confidence band + comparables
    "valuepick": (0, None),   # /valuepick <estimate id> <1,2,4> — refine from picked comparables
    "watch": (0, None),       # /watch 2bed Yaba under 1.5m [for 7|14|28d] | list | stop <id> — persistent match alerts
    "trigger": (0, None),     # /trigger list|show|add|remove|enable|disable|run|history|status|templates|failures — Devon's automations (owner-only)
    "sync": (0, None),        # /sync status|keys|get|put|delete|push|pull|both|preview|history|gc|digest|ns|auto — multi-device replication (owner-only)
    "aeo": (0, None),         # /aeo track <brand> [prompts] | report [brand] | briefs [brand] — share-of-answer visibility (owner only)
    "send": (0, None),        # /send campaign <template> to <a,b> [via <provider>] | queue | process | status — self-hosted send layer (owner only)
    "leads": (0, None),       # /leads trigger <post> <keyword> | list | dm <contact> | everyone <post> — comment→DM→lead loop (owner only)
    "brief": (0, None),       # /brief <topic> | run <topic> — SERP-derived content brief (owner only)
    "content": (0, None),     # /content score <draft> | schedule <id> <when> | run <topic> — brief-first pipeline (owner only)
    "guardrails": (0, None),   # /guardrails add <rule> | list | run | override … — rule-based ad-spend safety (owner only)
    "cost": (0, None),        # /cost [on|off] | /cost budget $0.50 | /cost whatsapp [category] [conversations] [cold] | week | card — transparent spend display (owner only)
    "competitor": (0, None),   # /competitor track <account> | report <account> | digest | vs <them> <you> — no-access competitor intel (owner only)
    "routine": (0, None),     # /routine <natural language> | confirm <id> | list
    "home": (0, None),        # /home status | what changed | unusual?
    "store": (0, None),       # /store provision <biz> | woo <biz> <url> | list | catalog <id> <desc> | products ... | page <id> | pay ... | invoice ... | subscribe ... | ship ... | reconcile ... | ticket ... | report [YYYY-MM] | tax <kobo> [cc] | <id> <instruction>
    "shop": (0, None),        # /shop | set <field> <value> | policy [key value] | autonomy <account> <mode> | product <id> <name> <price_kobo> [sizes] | products | faq <q> | <a> | faq list | ask <question> — shop profile + business authority (owner only)
    "mandate": (0, None),     # /mandate issue <scope> <per-txn> [per-day] [days] | list | revoke <id> | stop all
    "track": (0, None),       # /track LOS LHR 2026-12-01 [under 400k] | list
    "untrack": (1, None),     # /untrack <watch_id>
    "trip": (0, None),        # /trip | /trip <id> | /trip add <text> | /trip calendar <id> | /trip docs <id>
    "travelclient": (0, None),  # /travelclient create <name> | knowledge <id> <title> | <text> | ask <id> <q> | spend <id> | list | viki [airline]
    "i18n": (0, None),         # /i18n | /i18n locales | /i18n translate <locale> <key> [k=v …] | /i18n plural <locale> <key> <count> | /i18n check | /i18n format … | /i18n bridge <pack> | /i18n mt <locale>
    "location": (0, None),     # /location | /location consent [grant|revoke <scope>] | /location fence … | /location remind … | /location pin <lat,lon> | /location share …
    "travel": (0, None),       # /travel | /travel watch add <orig> <dest> <date> [threshold N] | /travel watches | /travel unwatch <id> | /travel check [id] | /travel trip … | /travel visa … | /travel airports … | /travel client … | /travel gtrip …
    "recall": (0, None),     # /recall [query] — what she has stored
    "forget": (1, None),     # /forget <id or description>
    "memories": (0, None),   # /memories [name|dashboard|health|explain <id>|tombstones|restore <id>|weights|tune k=v|maintain|...]
    # expense tracking + conversational budgeting (Naira-first)
    "spend": (1, None),      # /spend <amount> [on <category>] [note...]
    "budget": (1, None),     # /budget set <category> <amount> | /budget list
    "spending": (0, 1),      # /spending [week|month] — summary vs budgets
    "miniapp": (0, None),      # /miniapp … — group mini-apps (poll/expenses/rsvp)
    "panel": (0, None),        # /panel … — persistent live-data panels (Hark pattern)
    "gtrip": (0, None),        # /gtrip … — group-travel stack (polls, expenses, legs)
    "contract": (0, None),     # /contract review [type] <text> | types — letter-grade contract risk review (Nigerian playbooks)
    "legal": (0, None),        # /legal [language] <question> — plain-language legal information (EN/PCM/YO/HA/IG)
    "contracts": (0, None),    # /contracts … — contract portfolio: obligations, renewals, SLA tracking
    "regwatch": (0, None),     # /regwatch … — regulatory change monitoring (CBN/SEC/NDPA/FIRS)
    "uprofile": (0, None),     # /uprofile … — prompt-scaffolded profiles + element-level likes (gig/community/business)
    "vnote": (0, None),        # /vnote … — voice notes in chat (audio + searchable transcripts)
    "match": (0, None),        # /match … — curated daily batches + stable two-sided matching
    "cgroup": (0, None),       # /cgroup … — themed groups, events, meetups (#84)
    "challenge": (0, None),    # /challenge … — photo-proof challenges + streaks + squads (#87)
    "room": (0, None),           # /room … — live audio rooms: host → speakers → hand-raise (#107)
    "party": (0, None),          # /party … — group parties: DJ queue, votes, trivia, wall, recap (AA-05)
    "ajo": (0, None),            # /ajo … — rotating savings circles (AA-22)
    # new layer: voice, scheduler, db, api, vision, swarm
    "tts": (1, None),        # /tts <text> — speak it (sends a voice note; file=on sends the file)
    "stt": (0, 5),           # /stt [path] — transcribe an audio file, or the replied voice note
    "sing": (1, None),       # /sing <melody> — sing it (C4:0.5:hello …)
    # (no second "say" entry: the single entry above covers all three forms)
    "look": (1, None),       # /look <path|url> [focus] — screen-reader analysis
    "schedule": (0, None),   # /schedule add|list|status|health|explain|preview|runs|update|pause|resume|enable|disable|revive|run|rm|routine|cron
    "db": (0, None),         # /db tables | schema <t> | query <sql> | counts
    "storage": (0, None),    # /storage [status|check [full]|vacuum [yes]|optimize|migrations|backups|prune [dry-run|run yes]] — unified storage dashboard + housekeeping (owner-only)
    "artifact": (0, None),   # /artifact list | info <ref> | search <words> | send <ref> [as <fmt>] | export <ref|facet> — saved artifacts, sent to this chat
    "api": (0, None),        # /api list | <connector> [json params]
    "connectors": (0, 2),   # /connectors [list|status|connect|disconnect|health|search|describe|categories|limits] [name] — manage the service connectors
    "integrations": (0, 2), # /integrations [list|status|email|calendar|smarthome|twin|shopping|routines|voice|market|payments] — the integrations index, honest backend state
    "connect": (0, None),    # /connect <name> — connect a service from chat (the token handoff when the connector takes one; owner only)
    "keys": (0, None),       # /keys [set <service>] — hand lookup API keys over in chat (owner only)
    "provision": (0, None),  # /provision [service] [force-new] | login <service> <username> — Devon fetches missing API keys herself; force-new = owner's additional-account route (owner only)
    "models": (0, None),     # /models [install|status|plan|verify|force|repair|purge|update|learners|<name>] (owner only)
    "mcp": (0, None),        # /mcp [status|list|tools [server]|call <server> <tool> [json]|close [server]] — the MCP client: call external MCP servers (owner only)
    "control": (0, None),    # /control [agents|describe <kind> <name>|route <goal> [execute]|mcp [call <server> <tool> [json]]|skills [name]|receipts] — the control plane: one discovery/routing surface over the organs that already exist (owner only)
    "a2a": (0, None),        # /a2a [status|list|card <agent>|send <agent> <text> [--wait N] [--skill id]|task <agent> <task-id>|cancel <agent> <task-id>|close [agent]] — the A2A client: delegate tasks to peer agents (owner only)
    "llmguard": (0, None),   # /llmguard [status|recent [n]] — the LLM I/O guardrails: input / output / dialogue rails on the brain's call path (owner only). NOT the ad-spend /guardrails command.
    "prompt": (0, None),      # /prompt [status [task]|list] — the DSPy-style prompt compiler: compiled prompts per task with their before/after grades (owner only, list-only)
    "pair": (0, None),        # /pair [whatsapp <number> [label]|code|start|stop|restart|remove <id>] — pairing-with-code account pool (§15; owner only)
    "massreact": (0, None),   # /massreact <post link> | <emoji> [| count] [| live] — react from every paired account (§14; owner only, arm-gated)
    "pollvote": (0, None),    # /pollvote <poll link> | <option> [| count] [| live] — vote from every paired account (§14; owner only, arm-gated)
    "chfollow": (0, None),    # /chfollow <channel link> [| live] — every paired account follows (§14; owner only, arm-gated)
    "obroadcast": (0, None),  # /obroadcast <text> [| groups|channels|all] [| live] — owner speaks through Devon to all claimed groups/channels (§20b; owner only, arm-gated)
    "relay": (0, None),       # /relay <chat> [| <chat> ...] [| live] as a reply — post this everywhere, attribution kept (census §6 #2; owner only, arm-gated)
    "radar": (0, None),       # /radar [today|<N>d|<name>] — pattern briefs from the status/story vault: who posts, who went quiet, running themes (census §6 #3; owner only, a read)
    "contact": (0, None),     # /contact <name|@handle|id> — everything Devon recorded between you and one contact: messages, statuses, calls, media, groups (census §6 #5; owner only, a read)
    "rules": (0, 0),          # /rules — this group's rules, rendered from the settings the enforcer reads (P1)
    "member": (0, 1),         # /member [@name] — group member card: tenure, activity, identity changes (P1)
    "lookup": (0, 2),         # /lookup <id|@username|name> — the account dossier: ID, account-age estimate, bio/presence/flags/photo, phone where visible (live read, userbot contacts, /addcontact record, Telegram user database — a database number is verified live before it is shown), groups, username/name/photo history with dates, economy + moderation record (DM + group); a name returns the matching account, or a pick list when several match; the spine is the bot itself (bot-token session + Bot API + public t.me page), the userbot a bonus source only. WhatsApp by number adds about/verified name/linked identity/business. /lookup provision [telegramdb] — the database's status / stock it (operator-only)
    "phone": (0, 2),          # /phone <number> — the unified phone dossier: offline carrier, Numverify, caller id, HLR (Twilio Lookup), Telegram resolve + database, WhatsApp bridge, breach rungs, consent-gated Nigeria phone→NIN, enterprise-gated Telesign activation date; every fact names its source and carries a provenance label, never a guess. /phone consent <number> arms the NIN rungs with the owner's consent. /phone track <number> starts forward-only WhatsApp presence recording; /phone presence <number> shows the record so far; /phone stop <number> stops tracking. Stranger WhatsApp message counts and account age are labelled not-possible, never faked.
    "glog": (0, 1),           # /glog [n] — the group's held audit log (admins; P1)
    "setlog": (0, 1),         # /setlog [channel id] — designate the log channel (pull-only; admins)
    "unsetlog": (0, 0),       # /unsetlog — remove the log-channel designation (admins)
    "log": (0, 1),            # /log [category] — show a category in the log-channel pull view (admins)
    "nolog": (0, 1),          # /nolog [category] — hide a category from the log-channel pull view (admins)
    "lock": (1, 2),           # /lock <type> [action] — lock a content type (admins; Rose locks)
    "unlock": (1, 1),         # /unlock <type> — open a locked content type again (admins)
    "locks": (0, 0),          # /locks — list this group's locks (admins)
    "strikes": (0, 1),        # /strikes [@member] — the defense strike ledger: who's on the ladder (admins; §17)
    "recheck": (0, 0),        # /recheck — a restricted member's “check me again”: re-runs the join criteria live (§28)
    "joinq": (0, None),       # /joinq [approve|decline <id>|all] — the admin join queue: requests + raid holds (§28)
    "captcha": (0, 2),        # /captcha [verify <id>|answer <id> <text>|status <id>] — the join captcha's command face: a held member verifies or answers, anyone reads their own standing (admins read another's)
    "raidtime": (0, 1),       # /raidtime [seconds] — how long raid mode holds once the burst sensor arms it (60–86400; admins)
    "raidactiontime": (0, 1), # /raidactiontime [seconds] — how long a raid-held member gets to fix their profile, stored as minutes (60–86400; admins)
    "autoantiraid": (0, 1),   # /autoantiraid [n] — the burst sensor: N joins inside the raid window auto-arms raid mode, 0 = off (0–64; admins)
    "console": (0, None),     # /console [gN [section [grammar]]] — the DM admin console: groups the sender admins, configured in tappable sections (§30)
    "groups": (0, None),      # /groups — the §8 dashboard: every group/channel you admin — status, member count, economy health, pending actions — deep-links into /console
    "ghealth": (0, None),     # /ghealth [name] [refresh] — WhatsApp group health analytics: churn, growth, topics, rhythm, silent members (census §6 #6; admins)
    "digest": (0, None),      # /digest [group] [policy <always|only-when-mentioned|never>] — WhatsApp group digests: what needs you (mentions, decisions, resolved threads) from the recorded log (audit gap R2-20; admins)
    "community": (0, None),   # /community — the §16 community board: Telegram Communities + WhatsApp communities over one surface — list, show, link, unlink, sync (DM-first, admins)
    "gbackup": (0, None),     # /gbackup — the §9.8 group backup/export: one group's full state (settings, roster, economy ledger, audit log) as a file, restorable, on a schedule (DM-only, admins)
    "undonotice": (0, None),  # /undonotice <id> — undo one automated action from its notice: strike removed, platform action reversed (§31)
    "flag": (0, None),        # /flag [@member <category> [note]|ok|no <id>|queue|retract @member] — cross-group reputation flags: staged, admin-confirmed (§32)
    "rep": (0, None),         # /rep [@member] — the reputation book: one person's file, or the book's shape (§32)
    "repclear": (0, None),    # /repclear <member id> — lift a reputation restriction in this group (§32)
    "repdismiss": (0, None),  # /repdismiss <record id> — dismiss a reputation record's warnings for this group (§32)
    "gsettings": (0, None),   # /gsettings [welcome|goodbye|clean on|off|rules add|clear|flood <n>|links ...] — group settings (admins; P1)
    "balance": (0, 2),        # /balance — your sparks + the group treasury (P2 economy)
    "tokens": (0, None),      # /tokens [transfer @member <n>|treasury <n>|reverse <entry>|verify|flags [member]|clear <member>] — the TokenEconomy transfer/admin surface (dead-things revival D-4)
    "mine": (0, 2),           # /mine — claim mined sparks at the decaying rate (P2)
    "work": (0, 2),           # /work — a cooldown-bound shift; pay follows engagement + level (P2)
    "thanks": (0, None),      # /thanks @member — thank a helpful answer; it pays +15 sparks (games-economy)
    "pay": (0, None),         # /pay @member <amount> — transfer sparks; the tax % feeds the treasury (P2)
    "gshop": (0, None),       # /gshop [buy <item>] — the group status shop (P2; 'shop' is the shop GAME)
    "quests": (0, None),      # /quests [claim <id>] — group quests and their rewards (P2)
    "welcomequests": (0, None),  # /welcomequests [claim <step>] — the new-member welcome chain
    "referral": (0, None),    # /referral [code <code>|top] — your invite link, code and standing
    "directory": (0, None),   # /directory [search <words>|tag <tag>] — public groups that opted in
    "motw": (0, None),        # /motw — member of the week standings + past winner
    "addbot": (0, None),      # /addbot [minimal|recommended|full] — add Devon to your group
    "modsync": (0, None),     # /modsync — admins: retry pending sanctions, show the ledger
    "treasury": (0, 0),       # /treasury — the group's purse: balance, circulation, health (P2)
    "drop": (0, None),        # /drop <total> <per claim> — admin funds a giveaway pool (P2)
    "claim": (0, 0),          # /claim — take your share of the live drop (P2)
    "deposit": (0, 1),        # /deposit 50|all — wallet → bank vault, safe from robbery
    "withdraw": (0, 1),       # /withdraw 50|all — bank vault → wallet
    "rob": (0, 1),            # /rob @member (or reply) — steal wallet sparks; failure is jail
    "bail": (0, 0),           # /bail — pay the treasury to leave jail now (or pay a hospital bill)
    "gear": (0, None),        # /gear [buy|install|use <item> ...] — your conflict loadout; the arsenal shelf is in /gshop (§23 addendum)
    "heist": (0, None),       # /heist [start treasury|bank <district>|vault @member | join | go] — crew scores vs installed defenses (§23)
    "bunker": (0, None),      # /bunker [buy 1|2|3 | stash <amount|all> | take <amount|all> | hide] — your hideout: a third pocket the police cannot reach (§5b)
    "shoot": (0, 1),          # /shoot @member (or reply) — geared hit verb: small take, failure is jail (§23)
    "kill": (0, 1),           # /kill @member — needs a real weapon; bigger take + hospital for the target (§23)
    "assassinate": (0, 1),    # /assassinate @member — needs a heavy weapon; the biggest hit (§23)
    "sabotage": (0, 1),       # /sabotage @member — wreck their best property; the estate bills the damage (§23)
    "gang": (0, None),        # /gang [create <lifestyle> <name>|join|leave|job|deposit|withdraw|claim|tax|list] — gang life (§24); §36: register|chapter <name>|hq [claim|build|move]|vault|armory|code|redeem|side <gang>
    "war": (0, None),         # /war [declare <gang>|accept|decline|join|spoils <district>|raid <gang>] — gang wars, in-group + inter-group (§23); raid = the §36 HQ raid
    "police": (0, None),      # /police [bribe [envelope]] — the precinct board: wanted, bounties, your heat (§24)
    "bounty": (0, None),      # /bounty [post @member <n>|hunt @member] — heads and hunters (§24)
    "claimdrop": (0, 1),      # /claimdrop [ref] — claim a system drop (§35); claims are settlements
    "poll": (0, None),        # /poll — group polls; treasury polls execute through governance (P3)
    "vote": (0, 2),           # /vote [poll] <option> — one vote per member; buttons carry this command
    "milestones": (0, None),  # /milestones — the group's memory book (P3)
    "contributions": (0, None),  # /contributions [top|appeal N] — §26 transparency + the reviewed ranker
    "boards": (0, None),         # /boards [name] — the §14 board organ: scopes × metrics, movement vs the last publish
    "webshot": (0, None),        # /webshot [full] [scroll] [phone|tablet|desktop] [dark] [idle] [pdf] [annotate] [clip <sel>] <url> — render a page, return the shot (§18/§20); watch rides it; flow <url> -> <link> walks a multi-step capture
    "webrec": (0, None),         # /webrec [12s] [phone|tablet|desktop] [dark] [long] [frames] <url> — record a page as an inline video through the navigation pipeline (§18/§20 god-tier); long stretches to 300s, frames takes stills + a contact sheet
    "owner": (0, None),          # /owner [status|audit|bind|unbind|sudo|deputy|mark|rebind] — the §19 owner system in DM (owner only; the record is never editable from a group)
    "sudo": (0, None),           # /sudo [add|remove] — the §19 sudo rung in plain words (owner only; edits delegate to the owner grammar)
    "coinflip": (0, 2),       # /coinflip 10 heads — casino sink at 1.9×
    "top": (0, 0),            # /top — the richest board (wallet + bank)
    "tax": (0, 0),            # /tax — the group's monetary policy, stated
    "grant": (0, None),       # /grant @member 100 — admin pays from the treasury (governance above threshold)
    "property": (0, 1),       # /property [manager] — districts + market index, your portfolio, your gems (§17/§20 real estate)
    "buyproperty": (0, None), # /buyproperty <district> <tier> | public <district> <tier> — buy a building from the system (admins: public stock via governance)
    "sellproperty": (1, 1),   # /sellproperty <id> — sell back at the depreciated rate
    "rent": (0, 0),           # /rent — collect accrued property rent, paid in gems 💎
    "listproperty": (0, None),# /listproperty [<id> <ask> | buy <listing> | cancel <id>] — the member property market (treasury cut on sales)
    "auctions": (0, None),    # /auctions [start <id> <start> [hours] | bid <auction> <amount>] — property auctions, treasury escrow, anti-snipe
    "mortgage": (0, None),    # /mortgage [borrow <id> <amount> | repay <id> <amount>] — treasury loans against property; bank-debited weekly; default = repossession
    "insure": (0, None),      # /insure [buy <id> | pay <id>] — 30-day cover against repair waves; rent offsets repair debt
    "mute": (0, None),        # /mute [@member] [10m|2h|1d|inf] — admin: reply to their message or name them (P1 §4)
    "unmute": (0, 1),         # /unmute [@member] — admin: lift a mute
    "ban": (0, None),         # /ban [@member] [reason] — admin: reply or name
    "unban": (0, 1),          # /unban [@member] — admin: lift a ban
    "kick": (0, None),        # /kick [@member] [reason] — admin: out now, may rejoin
    "promote": (0, None),     # /promote [@member] — admin: make them a group admin (reply or name)
    "demote": (0, None),      # /demote [@member] — admin: back to member (reply or name)
    "warn": (0, None),        # /warn [@member] [reason] — admin: warns escalate to an auto-mute at the limit
    "unwarn": (0, 1),         # /unwarn [@member] — admin: undo a member's latest warning (the warn reply's Undo)
    "perms": (0, 1),          # /perms [@member] — admin: show a member's live status + Devon's record (the warn reply's Permissions)
    "tban": (0, None),        # /tban <10m|2h|1d> [@member] [reason] — admin: a ban that lifts itself when the time is up (Rose build 3)
    "resetwarns": (0, 1),     # /resetwarns [@member|all] — admin: clear a member's (or everyone's) warns + strike history (Rose build 3)
    "tagadmins": (0, None),   # /tagadmins [text] — admin: mention this group's admins only
    "listadmins": (0, 0),     # /listadmins — admin: who admins this group (read-only, nobody pinged)
    "newfed": (0, None),      # /newfed <name> — admin: create a federation (Rose build 3)
    "delfed": (0, 1),         # /delfed <fed-id> — admin: delete a federation you own; its bans lift with it (Rose build 3)
    "fban": (0, None),        # /fban <fed-id> [@member] [reason] — fed admin: ban across every subscribed group; appealable (Rose build 3)
    "funban": (0, None),      # /funban <fed-id> [@member] — fed admin: lift a fed ban everywhere (Rose build 3)
    "myfeds": (0, None),      # /myfeds — the federations you run + the ones this group subscribes to (Rose build 3)
    "fedinfo": (0, 1),        # /fedinfo <fed-id> — a federation's record: owner, admins, groups, live bans, recent events (Rose build 3)
    "fedjoin": (0, 1),        # /fedjoin <fed-id> — admin: subscribe this group to a fed (Rose build 3)
    "fedleave": (0, 1),       # /fedleave <fed-id> — admin: unsubscribe this group from a fed (Rose build 3)
    "fedadmin": (0, None),    # /fedadmin <fed-id> add|remove @member — fed owner: manage a fed's admins (Rose build 3)
    "fedsync": (0, 1),        # /fedsync <fed-id> — fed admin: re-apply every live fed ban to every subscribed group (fed-ban build)
    "fedauto": (0, None),      # /fedauto [on|off|spread any|admin] — owner: the automatic federation's switch (slice 3)
    "fedban": (0, None),       # /fedban [@member] [reason] | unban|status|scope|preview|on|off|refresh — owner or group owner: ban across your federation scope (fedban-global)
    "pin": (0, 0),            # /pin — admin: pin the message you reply to
    "unpin": (0, 0),          # /unpin — admin: unpin the current pin
    "purge": (0, 0),          # /purge — admin: delete the message you reply to
    "slowmode": (0, None),    # /slowmode [30s|5m|1h|off] — admin: set the group's slow-mode delay (Telegram only; MTProto) (DESIGN §4)
    "report": (0, None),      # /report [@member] [reason] — member: flag something for the admins (held log)
    "appeal": (0, None),      # /appeal [ban-id] [reason] — member: appeal your ban; admins review with /appeal ok|no <id> (DESIGN §32)
    "massreport": (0, None),  # /massreport [run|dry] — admin: submit Telegram reports for the evidence-gated candidate set (DESIGN §32)
    "getpp": (0, 1),          # /getpp [me|group|@handle|id|number] — fetch a profile picture (reply/mention/self when bare; plain getpp / .getpp same door)
    "cleanup": (0, 1),        # /cleanup [page] — admin: Telegram group cleanup SCAN (dry run, removes nothing): deleted accounts + members inactive past the window
    "onlineusers": (0, 1),    # /onlineusers [page] — admin: who is online in this group (Telegram presence; WhatsApp named unavailable + ledger activity)
    "rmdeleted": (0, 0),      # /rmdeleted — admin: remove the deleted accounts the scan finds (kick, not ban; journaled per member)
    "rminactive": (0, 1),     # /rminactive [days] — admin: remove members inactive past the window (setting, or days for this run)
    "tag": (0, None),         # /tag @member <words>|off — admin: set/clear a member's tag on the Telegram bot surface (§16 P5)
    "bansender": (0, None),   # /bansender — admin: ban the CHANNEL identity behind a replied-to channel post (§16 P5)
    "unbansender": (0, None), # /unbansender — admin: lift a sender-chat ban (§16 P5)
    "reactwipe": (0, None),   # /reactwipe @member — admin: wipe a member's recent reactions in this chat (§16 P5)
    "boosters": (0, 1),       # /boosters [@member] — the room's boost board, or one member's boosts (§16 P5)
    "notion": (0, None),      # /notion dbs|query|add — Notion reads + page writes
    "gcal": (0, None),        # /gcal [status|agenda [days]|search <words>|calendars|get <id>] | add — Google Calendar (owner-only)
    "trello": (0, None),      # /trello boards|lists|cards|add — Trello
    "exness": (0, None),      # /exness balance|positions|price|buy|sell|close — Exness trading
    "stripe": (0, None),      # /stripe balance|customers|charges|link — Stripe payments
    "swarm": (1, None),      # /swarm <goal> [workers] — parallel devon agents
    # power layer: network, proxies, scripts, osint, macros
    "dns": (1, 5),           # /dns <domain> [record type]
    "scan": (1, 6),          # /scan <target> [ports] [banner] — a URL target routes to the security-audit exposure scan instead
    "audit": (0, None),      # /audit <repo url|path> — security audit of a repo (secrets incl. history, dependencies, insecure patterns) + disclosure draft; /audit own add|remove|list <asset> — the own-asset registry (owner only)
    "whois": (1, 3),         # /whois <domain>
    "ports": (0, 1),         # /ports — what is listening here
    "proxy": (0, 8),         # /proxy status|scrape|test|health|pool|pick|affinity|rotate on|set <url>|ssh <…>
    "tor": (0, 1),           # /tor status — Tor presence: SOCKS/control ports, rotation (owner-only)
    "onion": (0, None),      # /onion validate <addr> | fetch <url> [--rotate] — fetch through Tor (owner-only)
    "combo": (1, 2),         # /combo <email:password> [service,...] — check one combo against service adapters (owner-only)
    "enum": (1, 1),          # /enum <username|email> — username availability / email registration across social platforms (owner-only)
    "recon": (1, 3),         # /recon <domain> [--no-ct] [--no-axfr] — passive surface discovery (owner-only)
    "subbrute": (1, 2),      # /subbrute <domain> [rounds] — DNS subdomain brute, wildcard-suppressed (owner-only)
    "chain": (1, 3),         # /chain <case> verify | export | report <domain> — hash-chained evidence packs (owner-only)
    "disclose": (1, 4),      # /disclose score <kind> ... | contacts <domain> | draft <case> <domain> [contact] — disclosure desk (owner-only)
    "seed": (1, 2),          # /seed <domain> [only,...] | email <addr> | ip <ip> | words <url>... — keyless seed sources (owner-only)
    "bin": (1, 5),           # /bin <digits> | gen <prefix> [count] [length] | check <number> [mm yyyy] [cvv] | spam <prefix> [count] — card tooling (owner-only)
    "sec": (1, None),        # /sec <verb> ... — security probes: scope, params, inject, jwt, graphql, race, cors, planner, leaks, dossier, bans, replay (owner-only)
    "security": (0, 1),      # /security [status|caps|modules|backends|plugins] — security arsenal honest status (owner-only)
    "av": (0, None),         # /av [status] | /av scan <path> | /av quarantine | /av restore <id> | /av purge <id> — antivirus console (owner-only)
    "toolhub": (0, 2),       # /toolhub | /toolhub proxy [run] | /toolhub bin [digits] | /toolhub help — button tool hub (owner-only; NOT /hub, which is the media hub)
    "workspace": (0, 4),     # /workspace [status|scale <n>|up|down|pause|resume|add|remove|boxes|spawn|shed|workers|metrics]
    "syshealth": (0, 2),    # /syshealth — system health (NOT /health, which is patient health): liveness/readiness probes, farm, router, rate limits
    "gen": (2, None),        # /gen <kind> <name> [json config]
    "osint": (1, None),      # /osint <target> | campaign <seeds> | graph <verb>…
    "record": (0, None),     # /record start <name>|stop|step <tool> [json]|status
    "macro": (0, None),      # /macro [list] | /macro <name> [json overrides]
    "file": (1, None),       # /file <platform> <chat> <path> [caption]
    "files": (0, None),      # /files | info <ref> | shelve <ref> [shelf] | pack <ref...> --dest <pack> | unpack <pack> [--shelf S] | send <ref> <platform> <chat> | ingest <ref> | exhibit [shelf] — the file class (owner-only)
    "publish": (1, None),    # /publish <platform> <chat> <md path> [format]
    "deliver": (1, None),     # /deliver report <topic> [--section "T::body"] [--to p:c]
    "data": (0, None),       # /data mine [name] | /data list | /data fetch <ref> [rows]
    "evolve": (1, None),     # /evolve <instruction> | /evolve apply <id> | /evolve list
    "upgrade": (0, None),    # /upgrade list|show|diff|approve|deny|applied — research→approve→evolve review loop
    "speak": (1, None),      # /speak <text> — neural TTS voice note back in chat
    "voice": (0, None),      # /voice … — the voice catalogue (list/use/say/clone/…)
    "mocap": (0, None),      # /mocap … — mocap store + VTuber rig
    "cloudcam": (0, None),   # /cloudcam … — streamed point clouds
    "live": (0, None),       # /live … — one live run of mocap + rig + cloudcam, through named states
    "project": (0, None),    # /project … — scene projects: one directory tying scenes, takes, rigs and assets together (owner-only)
    "facemcap": (0, None),   # /facemcap … — ARKit LiveLink CSV facial capture, as face takes
    "facemesh": (0, None),   # /facemesh … — MediaPipe Face Mesh capture, as face takes
    "g2p": (0, None),        # /g2p … — pronounce English words in Arpabet (owner-only)
    "sentence": (0, None),   # /sentence … — sentence tokenization + segmentation for TTS input (owner-only)
    "vtuber": (0, None),     # /vtuber … — a scripted character performance on a stage
    "smarthome": (0, None),  # /smarthome … — WeMo + Z-Wave home devices: discover, read, control (gated), subscribe
    "camwall": (0, None),    # /camwall … — IP cameras wall: load, start, status, export, serve (owner-only)
    "env": (0, None),        # /env … — environment variables, read-only inspection (owner-only)
    "robot": (0, None),      # /robot … — robot daemon: drive, map, localize (owner-only)
    "kinect": (0, None),    # /kinect … — Azure Kinect probe: SDK, devices, frames (owner-only)
    "hardware": (0, None),  # /hardware status|probe|kinect|robot — the whole box, present vs missing (owner-only)
    "mesh": (0, None),      # /mesh … — device mesh: nodes, dispatch, poll (owner-only)
    "hubserver": (0, None), # /hubserver status|config|serve [host] [port]|stop|actions|routes|discover|receipts|verify-chain|doctor|health — device hub (NOT MediaHub), wave-233 hub_query parity TG/WA (owner-only)
    "native": (0, None),    # /native … — C++ kernels: status, build, benchmark (owner-only)
    "offline": (0, None),   # /offline … — offline queue, matrix, sync (owner-only)
    "devonos": (0, None),   # /devonos … — Devon's OS kernel: status, services, health, snapshots (owner-only)
    "host": (0, None),      # /host … — the host machine itself: processes, host services, clipboard, notify, volume, brightness, display, settings, camera, mic (owner-only)
    "powerplan": (0, None), # /powerplan … — battery/thermal-aware scheduling (owner-only; /power is the owner-seal power mode)
    "sysprofile": (0, 1),   # /sysprofile [show|line|refresh|gaps|live] — live system profile: what Devon sees on this machine (owner-only)
    "clonevoice": (1, 1),  # /clonevoice <name> — attach a voice note, clone it
    "voices": (0, 0),      # /voices — list every voice, cloned vs built-in
    "bet": (0, None),        # /bet analyze <home> vs <away> [odds…] | bankroll | backtest
    "desk": (0, None),       # /desk status|study|signals|library|collect|sources|provision — the betting desk (crash lab + signal calls); trading is /trade, /desk trade routes there (Focus 6)
    "markets": (0, None),    # /markets status|study|signals|library|collect|sources — the markets desk (BTC/stocks lab + signal calls)
    "pattern": (0, None),    # /pattern study <rule>|list|watch <id>|unwatch <id>|check|status [id]|remove <id> — pattern study + live watch (owner-only)
    "apk": (0, None),        # /apk add|list|status|show|dissect|teach|diff|bisect|signatures|hexpatch|artifacts|send — ApkForge: APK intake, dissection, editing/building (A2), version bisect + signature growth + native patching (A3)
    "re": (0, None),         # /re status|inspect <path>|evidence [id]|unknowns|close <id> [observed|derived] <resolution>|audit|provision|graph|mission <q> -- <targets>|missions|mstatus|mresume — the RE organ: evidence-led static inspection (Evidence records + residual unknowns; spine + provisioned deep rungs + firmware/traffic + Pass 4 missions/reconstruction)
    "pump": (0, None),       # /pump board [filters] | /pump open | /pump status|watch|study|dossier <mint>|calls|wallet <addr>|graph|attention <mint>|learn|shelf <q>|sources|watch dev|smart <wallet>|watch mint <mint>|unwatch <wallet|mint>|provision — the pump.fun intelligence desk (signals only)
    "finance": (0, None),    # /finance quote|analyze|signal|idea|backtest|strategies|compare|watch|doctor
    "weather": (0, None),    # /weather [place]|now|forecast [days] <place>|hourly [hours] <place>|alerts <place>|places <name>|compare <a> vs <b>|usa|status [metric|imperial] — live weather
    "places": (0, None),     # /places [status|home] | /places food|cafe|hotel|grocery|pharmacy|place [query] [in <near>] [--limit N] [--offset N] | /places <query> [in <near>] — food/hotels/places search, owner-only, booking refuses spend_gate
    "food": (0, None),       # /food [query] [in <near>] — restaurants search (alias door of /places food, owner-only)
    "hotels": (0, None),     # /hotels [query] [in <near>] — hotels search (alias door of /places hotel, owner-only; booking refuses spend_gate)
    "personal_health": (0, None),  # /personal_health [status] | summary|timeline|readiness|week|patterns|costs|gate|burnout|failures|caps|help [--days N] [--limit N] | search|ask|prep <words> — read-only health organ, owner-only; writes refuse write_gate (logging is /health), tracking only never diagnosis, path/exercise never suppliable
    "personal_finance": (0, None),  # /personal_finance [status] | summary [--period P] [--category C] | budgets|goals|alerts|mandates | recurring|upcoming|subscriptions|insights [--days N] | search <words> [--limit N] | mandate <id> — read-only personal ledger, owner-only, distinct from /finance market + bank linking; writes write_gate, send/trade/unlock spend_gate
    "tz": (0, None),         # /tz [time] — timezone conversion, labeled in owner tz
    "map": (0, None),        # /map packs | /map view <lat,lon> [zoom] | /map view <w,s,e,n> [zoom] | /map view <mark label> | /map find <name> | /map near <lat,lon> | /map route <from> to <to> | /map share <chat> <minutes> [precision] | /map share stop [chat] | /map share status | /map overlay list | /map overlay show <name> | /map overlay add <name> <lat,lon> [label] | /map overlay drop <name> | /map mark <label> | /map marks | /map unmark <label> — Devon Atlas: renders the owner's installed packs as photos; find/near answer from the local gazetteer; route runs the local road graph; share runs the consent-gated LiveLocationBroker; overlay is the owner's own saved layers; mark saves where he's standing under his own label (owner-only)
    "task": (1, None),       # /task add <instruction>|run [id]|list
    "notify": (0, None),     # /notify [n] | decisions [n] | why [<n>|decision <n>] | coverage — recent alerts + the decision chain behind them
    "proactive": (0, 0),     # /proactive — push-send switches + delivery states
    "email": (0, None),        # /email triage|inbox|search|read|thread|drafts|compose|reply|send|approve|discard|followups — full mailbox (owner only)
    "gmail": (0, None),        # alias of /email
    "mail": (0, None),         # alias of /email
    "inbox": (0, None),        # alias of /email — bare /inbox lists the inbox
    "mission": (0, None),    # /mission status|list|stall|clear|pause|resume|cancel|retry|watch|unwatch|new
                             #   /mission new <research|build|fix> <args>
    "image": (1, None),      # /image <path-or-url> — lookup; <prompt> — generate
    "imggen": (0, None),     # /imggen <prompt> — Devon's own diffusion studio
    "outfit": (0, None),     # /outfit <what to change> — AI clothes changer on a photo (free deepfakemaker API)
    "poster": (0, None),     # /poster <art prompt> :: <title> [:: <line> ...] — generated art + exact typography
    "trellis": (0, None),    # /trellis <image path-or-url> [out] [--seed N] [--resolution ...] — one photo -> textured GLB via TRELLIS.2 (GPU-gated, owner-only)
    "unirig": (0, None),     # /unirig <mesh path-or-url> [out] [--seed N] — mesh -> rigged character via UniRig (GPU-gated, owner-only)
    "blender": (0, None),    # /blender status|scene|look|code <bpy>|import <glb|fbx> — steer the operator's live Blender (owner-only)
    "shorts": (0, None),     # /shorts make|status|resume|niches|calendar|ledger|estimate
    "animato": (0, None),    # /animato new|list|show|spark|queue|post|export|status|autopost
    "clip": (0, None),      # /clip <url>|render|status|queue — trendclip: find what's hot, cut a vertical clip
    "trend": (1, None),     # /trend <query> — trending videos for a topic, ranked by views-per-hour
    "trendops": (0, None),   # /trendops formats|apply|capture|propose|remove
    "lens": (1, 3),          # /lens <path-or-url> — reverse image search
    # devon: the autonomous dev & investigation agent
    "devon": (0, None),      # /devon [free text] — plan tools, run, digest, reply
    "general": (0, None),    # /general [goal] — the general agent: brain-directed, unscoped, full harness / mission
    # reasoning: explicit, auditable multi-step thought
    "think": (1, None),      # /think <question> [strategy] — show the work
    "benchmark": (0, 2),     # /benchmark [dimension] — how sharp is the system right now
    # wave 68: command discovery
    "list": (0, 2),          # /list [group] [page] — every executable command, categorized
    "commands": (0, 2),      # alias of /list
    # redteam: defensive self-attack suite
    "redteam": (0, 1),       # /redteam [scenario_id] — attack our own loop, report holes
    "balances": (0, None),   # /balances [rail…] — unified money view
    "fx": (0, None),         # /fx <amount> <FROM> [to] <TO> | /fx <FROM> <TO> | /fx list — fiat + crypto conversion (free keyless rates); /convert stays media/games-coins
    "alert": (0, None),       # /alert add|list|remove|check|snooze|sync-bills
    "goal": (0, None),        # /goal add|list|done|snooze|remove
    "goals": (0, None),       # /goals [list [class]] | briefing | review | focus | progress <goal> | add <title> [in <class>] | class <goal> <class> | classes — goal classes board (owner-only)
    "careers": (0, None),     # /careers [list] | add <company> | <role> | move <app> <stage> | next <app> | <action> [by <date>] | note <app> | <text> | attach <app> <artifact> | remove <app> | stages — career pipeline (owner-only)
    "recruit": (0, None),     # /recruit [status [<vac>]] | add <title> | <employer> | scrape <vac> | source <vac> | <url> | candidate <vac> | <name> | <email> | tier <cand> | close|open <vac> | remove <vac> | list — recruitment module, per-vacancy jobs + tiering + /status board (owner-only)
    "ticket": (0, None),      # /ticket [list] | open <owner/repo> | <title> [| <body>] [| type: X] [| labels: a, b] | status <ref> | comment <ref> | <text> | close <ref> | sync [ref] — Discord tickets filed as GitHub issues, both ways (owner-only)
    "triage": (0, None),      # /triage [board] | track <owner/repo> | untrack <owner/repo> | sync <owner/repo> | triage <owner/repo> | queue [owner/repo] | item <owner/repo>#<n> | duplicates <owner/repo> | decisions [owner/repo] | answer <id> <option> | apply <id> — issue triage over tracked GitHub repos (owner-only)
    "wiki": (0, None),        # /wiki [board] | list [category] | read <slug> | search <query> | new <type> <title> | template <type> <title> | edit <slug> | <body> | retitle <slug> <title> | links <slug> | backlinks <slug> | orphans | broken | history <slug> | revert <slug> <rev> | import <path> | from-memory <query> [| <title>] | board <slug> | remove <slug> — durable knowledge pages (owner-only)
    "datasci": (0, None),    # /datasci [board] | list | load <path> [name] | describe <name> | head <name> [n] | tail <name> [n] | sample <name> [n] | counts <name> <column> [n] | query <name> <expr> [as <new>] | sql <name> <SELECT...> [as <new>] | validate <name> | compare <a> <b> | export <name> <path> | plot <name> <kind> <x> [y] [--theme T] | drop <name> | rename <old> <new> | status — the data-science workspace (owner-only)
    "drafts": (0, None),      # /drafts [list] | show <n> | post <n> | discard <n> — post-draft review board (owner-only)
    "ideas": (0, None),       # /ideas [list] | add <title> [| <detail>] | show <n> | develop <n> [as goal|draft|mission|park] [in <class>] [when <trigger>] — raw ideas + the development cell (owner-only)
    "day": (0, None),         # /day [show] | tell <text> | yesterday | make | skip | unskip | export — the day record + derivation (owner-only)
    "media": (0, None),       # /media [status|engines|backends|caps] — whole media system standalone status (owner-only)
    "explore": (0, None),     # /explore [run | trends | candidates] — the video-exploration board: sweeps, trend claims with their basis, candidate standings (owner-only)
    "calendar": (0, None),    # /calendar [list] | series [<name>] | new <name> [| <objective>] | add <series> draft|short|post <n> — unified content calendar + series (owner-only)
    "repurpose": (0, None),   # /repurpose [list] | post <n> short|thread | short <n> post | day [YYYY-MM-DD] short|thread|post — one asset, other forms, through the content cell (owner-only)
    "engage": (0, None),      # /engage [list] | show <n> | reply <n> | ignore <n> | done <n> — replies & comments on his posts, read back and triaged (owner-only)
    "cases": (0, None),       # /cases [list] | <n> | verify <n> | ack <n> — outcome cases for forgotten work, with their evidence trails (owner-only)
    "runs": (0, None),        # /runs [list] | <n> | stop <n> [reason] | coverage — the live-work ticket board: execution tickets (delegations, missions, jobs, browser/media runs) + healing tickets (incidents, cases, antibodies); stops route through the one cancellation facade and mint a receipt (owner-only)
    "jobs": (0, 2),          # /jobs | <id> | cancel <id> | collect <id> | all — the background chat-job board: long verbs (/tour, /heal, /models install, /dj …) run here behind one ack; status, cancel and result collection per job, owned by the chat that started it (owner-only)
    "craft": (0, None),       # /craft [board] | coverage | intake <goal> | run <goal> | status <field> — the craft cooperative board: capability levels derived from records at read (never assigned, never a stored token), pack states, open items, absences named in words; intake is a read-only plan preview — the composer's plan + the shipped consequential rule's verdicts in the seam's own words, opening nothing and running nothing; run composes the same plan, creates a real mission, and opens its contracts through the delegation seam onto that mission, which the mission runner then executes; status reads one field's claim: live pack, temporary grant (expiry + benchmark citation), or unmade with the reason (owner-only)
    "webgame": (0, None),    # /webgame [status] | target <handle> | amount <n> | slots <n> | maxslots <n> | cap <n> | start | stop | provision — autonomous web-game farming (Life Sim default): mint accounts through a browser, qualify them, gift the bonus to the target handle; slots have no hard cap, maxslots/cap are ceilings with 0 = unlimited (owner-only; /game stays the social games engine)
    "worldmodel": (0, None),  # /worldmodel [topic] — the world model board: provenance-tagged, versioned facts about codebase, runtime and work state, fed at the plan seam as work settles; stale facts labelled, absent areas never rendered as claims (owner-only)
    "glossary": (0, None),    # /glossary [list [glossary] [scope]] | set <glossary> <scope> <term> = <translation> | del <glossary> [scope] <term> — the translation glossary board: every named glossary in the shipped store with its per-scope counts (owner/domain/global, empty scopes named), the entries themselves, and add/replace/remove through the store's own write path; an edit changes the glossary's fingerprint, so translations cached under the old fingerprint stop matching (owner-only)
    "read": (0, None),        # /read [list] | open <n> | go <token> <verb> | get <token> <html|pdf|epub|txt> — routed long outputs in the reader, editions + raw downloads (desk forms personal; go/get are chat-bound continuations anyone in the chat may page — see command_scope)
    "insights": (0, None),    # /insights [days] — native money analytics
    "subscriptions": (0, None),  # /subscriptions [list|upcoming [days]|used <merchant> [YYYY-MM-DD]|cancel <merchant>] — subscription auditor (gap 9): detected from the real Ledger, unused flags from recorded usage, draft cancel text only
    "recurring": (0, None),   # /recurring [list|upcoming|sync] — subscription intelligence: detected from the real Ledger, upcoming bills, bill-alert sync (audit gap R1-1)
    "trade": (0, None),       # /trade stats|positions|heat|kelly|size|open|close|mode|live|demo|policy|supervision — Golden Swing trading desk surface (audit gap R1-1); mode is the persistent demo|live state, demo by default, live behind the unlock phrase + live_enabled + --confirm per order; policy reads/sets the desk risk policy (persisted + journaled); supervision is the external GoldenSwing observer (never owned/killed)
    "import": (0, None),      # /import <csv path> — bank-statement CSV import into the ledger (audit gap R1-1)
    "predict": (0, 3),       # /predict <stake> <over|under> <1-99> — prediction pit (progression-unlocked)
    "menu": (0, 2),          # alias of /list ([group] [page] ride the same grammar)
    # wave 72 systems: media, execution, archives, builders
    "music": (0, None),      # /music <topic> [style] | styles | song [slug] | bed | full | voices
    "distribute": (0, 1),   # /distribute [song.wav] | legal
    "play": (0, None),       # /play <paths…> | status | queue | pause | … | L <artist> | stations [place|search <words>|genre <g>|top|genres|places|near <lat> <lon>] | station <name>
    "mylist": (0, None),     # /mylist [add|remove|shuffle|play|preview|similar] — your personal list (per user, unlimited)
    "save": (0, None),       # /save — reply to any song message to add it to your list (preview first, unless "now")
    "download": (1, None),   # /download <url> [audio] — any-URL media downloader
    "tiktok": (1, None),     # /tiktok <url> [audio] — TikTok downloader (watermark-honest routes)
    "ttdl": (1, None),       # alias of /tiktok
    "instagram": (1, None),  # /instagram <url> — public reel/post downloader (login wall named)
    "spotify": (1, None),    # /spotify <url> — identify on Spotify, fetch the full track elsewhere
    "aio": (1, None),        # /aio <url> [audio] — all-in-one: any supported link, routed by platform
    "video": (0, None),      # /video <query> | download <url> | platforms
    "map-route": (0, None),  # /map-route <A> to <B> [via <C>…] — code-video route scene (no model)
    "headline": (0, None),   # /headline <text> [--lines "a|b"] — code-video headline scene
    "teardown": (0, None),   # /teardown <thing> : <part>, <part>… — code-video teardown scene
    "movie": (0, None),      # /movie <title>: Name: <line> | Name: <line> … — HTML movie scene: SVG characters, dialogue, camera moves (no model)
    "videocall": (0, None),  # /videocall <room> | status | stop | snapshot — LiveKit video: Devon publishes her video in a room and watches it (owner-only)
    "breach": (0, None),  # /breach <email|domain> | password <password> | watch add|remove|list|status|check — breach exposure (owner-only)
    "director": (0, None),   # /director cover|plan|shoot|regen|show — coverage → design → shoot → QA
    "promptgallery": (0, None),  # /promptgallery [topic|words] — consult-only visual prompt gallery: bounded on-demand dataset search, top templates + adaptation slots, sponsor/account-sale links stripped, Devon-native starters when gallery unreachable; never cloned/installed. Owner-only.
    "fakecall": (0, None),  # /fakecall — reply to a video in your personal self-chat to set+arm that clip; /fakecall on|off|status; incoming video calls auto-answered with the clip as camera feed instead of anticall reject; avatar/loop/generated/screen source plans; bridge voip leg honestly unavailable until baileys-voip/meowcaller installed. Owner-only, clip set self-chat only.
    "vidprompt": (0, None),  # /vidprompt [15s] <idea> | check <clip> [10s] — six-part video prompt (subject/scene/timeline/camera/light/continuity), 30s single-take cap with stitched segments beyond, frame+duration check after generating. Owner-only.
    "caption": (0, 1),       # /caption [style] — burn AI subtitles into a video (attach or path)
    "vision": (0, None),     # /vision [question] — analyze an image (attach or path/URL)
    "exec": (0, None),       # /exec <code> | languages — multi-language sandbox
    "zip": (0, None),        # /zip <paths…> --dest x.zip | list | info | extract | digest
    "apps": (0, None),       # /apps [list|build|serve|stop|served|stacks|info]
    "build": (0, None),      # /build [kinds] | describe <kind> | scaffold <kind> <name> | verify <kind> <name> — the scaffold-template pipeline (webapp/bot/cli_tool/rest_api/telegram_bot/dashboard): render a template into <home>/builds/<name>, verify runs the full lifecycle (install, tests, serve+smoke, export); delivery to a chat is nm build deliver (needs a gateway) (owner-only)
    # wave 73: media orchestrator + CI loop
    "hub": (0, None),        # /hub [song <topic…> [style]|video <q…>|podcast <q…>|status]
    "podcast": (1, None),    # /podcast <query…> — find→download→transcribe→chapters
    "dj": (0, 1),           # /dj [trending|<genre>|desk …] — radio show w/ voice breaks + the playable DJ desk (grid, cues, pads, loops, EQ, FX, crates, recording)
    "mix": (0, None),      # /mix [new|add|order|curve|card|render|send|share|load] — shareable DJ mixes from the queue (mix_surface)
    "produce": (0, None),   # /produce [spotify-url|vibe words…] — compose original music (taste-aware)
    "like": (0, None),       # /like [notes…] — last production was good
    "dislike": (0, None),    # /dislike [notes…] — last production missed
    "cookies": (0, None),    # /cookies [check] | import|status|clear … — YouTube cookie file status + browser session bundles (owner only)
    "sham": (0, 0),          # /sham — reply to audio/voice note to identify the song
    "songrecon": (0, 0),     # alias of /sham — /songrecon, same identification pipeline
    "musicnote": (1, 1),     # /musicnote find|create — answer the music voice-note ask (owner-only)
    # anime organ (FEI gap wave B): AniList-first records with a
    # Jikan second seed; handlers own their tail grammar, so every
    # kind takes the unbounded tail like /play and /music do.
    "anime": (0, None),      # /anime <title> | open <n> — anime lookup (AniList + MAL cross-check)
    "manga": (0, None),      # /manga <title> | open <n> — manga lookup
    "anichar": (0, None),    # /anichar <name> | open <n> — anime character lookup (FEI "character"; /character is Devon's story cast)
    "charpic": (0, None),    # /charpic — a random anime character picture
    "staff": (0, None),      # /staff <name> | open <n> — voice actors, directors, writers
    "studio": (0, None),     # /studio <name> | open <n> — studio record + best-known works
    "episodes": (0, None),   # /episodes <title> — episode list + guide
    "animechars": (0, None), # /animechars <title> — a title's cast
    "trailer": (0, None),    # /trailer <title> — its trailer (watch via /video)
    "streaming": (0, None),  # /streaming <title> — legal watch links on the record
    "animereview": (0, None),  # /animereview <title> — scores + community reviews (FEI "review"; /review is the representation review)
    "genres": (0, None),     # /genres — the genre list on file
    "genre": (0, None),      # /genre <name> — top anime in a genre
    "topanime": (0, None),   # /topanime — highest-scored anime
    "topmanga": (0, None),   # /topmanga — highest-scored manga
    "popular": (0, None),    # /popular [manga] — most popular right now
    "trending": (0, None),   # /trending [manga] — trending now
    "airing": (0, None),     # /airing — currently airing, with next-episode countdowns
    "upcoming": (0, None),   # /upcoming — announced, not yet out
    "season": (0, None),     # /season [winter|spring|summer|fall] [year] — a season's anime
    "topchars": (0, None),   # /topchars — most-loved characters
    "anischedule": (0, None),  # /anischedule — the week's airing grid in WAT (FEI "schedule"; /schedule is the cron surface)
    "nextep": (0, None),     # /nextep <title> — when its next episode airs (WAT)
    "recommend": (0, None),  # /recommend <title> — more like it, from the record
    "randomanime": (0, None),  # /randomanime — a random anime record
    "randommanga": (0, None),  # /randommanga — a random manga record
    "randomchar": (0, None),   # /randomchar — a random character record
    "animequote": (0, None),   # /animequote [title] — a quote, attributed
    "favorite": (0, None),     # /favorite [add <title>|remove <n>|open <n>] — YOUR saved list (Devon's store)
    "whatanime": (0, None),    # /whatanime — reply to a frame: which anime, episode, timestamp (trace.moe)
    "waifu": (0, None),      # /waifu — a waifu picture (pool APIs)
    "neko": (0, None),       # /neko — a neko picture
    "kitsune": (0, None),    # /kitsune — a kitsune picture
    "husbando": (0, None),   # /husbando — a husbando picture
    "fix": (1, None),        # /fix <code> [lang] [--rounds N] — run until the model gets it green
}

_HELP_TEXT = "\n".join(
    [
        "control commands (you, the owner — start a message with /):",
        "you don't need to memorize these — just say what you want in plain words:",
        "  “write me a book about X” → book   “play X” → play   “research Y” → search",
        "  “compose a song about Z” → music   “create a spotify account” → account",
        "  “build a todo app” → code   “let's play chess” → games",
        "  /status /platforms /help",
        "  /start telegram | /stop telegram        hot start/stop a platform",
        "  /mood [label | dim=0..100 …] | /mood reset",
        "  /mode off|suggest|auto                  autonomy, live",
        "  /profile [save|reload]                 this machine's runtime tune (wave 86)",
        "  /mind [status|<goal>]                  the core mind — route a goal, inspect the routing",
        "  /model [provider [fallback …]]          switch model live (persists)",
        "  /providers                          probe every provider: live or why not",
        "  /say telegram:123 text…                 send as her",
        "  /relay <chat> [| <chat> …] | live        post this everywhere (reply to the message)",
        "  /radar [today|<N>d|<name>]              status radar: who posts, who went quiet, running themes",
        "  /contact <name|@handle|id>              everything Devon recorded between you and one contact",
        "  /proposals /approve <id> /deny <id>",
        "  /stage [committed|dating|…]",
        "  /power on <key> | /power on <identity> <passphrase> | /power off | /power status",
        "  — search —",
        "  /search <query>                         quick research + cited summary",
        "  /searchdeep <query>                     deep research (power mode)",
        "  /searchleads                            legit paid-task platforms report",
        "  /money [scan|list|new]                   money-making opportunities hunter",
        "  /searchhist [n]                         recent research runs",
        "  — bookforge (writes a real book → pdf, sends it) —",
        "  /book <topic> [chapters]                start a book (auto-sends the pdf; explicit chapter count honoured, no clamp)",
        "  /book status [slug] | /book list        progress (bare status = standalone books status)",
        "  /book caps                              every cap + backend truth (unlimited unless you set NM_BOOKS_*)",
        "  /book build <slug> | /book send <slug> <p> <chat>",
        "  — story reader (webnovels: freewebnovel · novelfull · royalroad) —",
        "  /book search-stories <title>             find a story across archives",
        "  /book follow <url|title>                follow it (progress tracked, she reads it herself)",
        "  /book following                         followed stories + progress",
        "  /book read <slug> [n]                   read a chapter",
        "  /book next <slug> | /book prev <slug>   next / previous chapter",
        "  /book bible <slug>                      auto-built story bible",
        "  /book continue <slug> [n]               keep the story going in its voice",
        "  /book serial list | /book serial status <slug>  serials on disk + one serial's state",
        "  /novel caps                             same standalone status as /book caps",
        "  /books read <url|slug> [n] | part <slug> | contents <slug> | continue <slug> [n] | sources | library",
        "  /library | shelf <class> | open <slug> | class <slug> <class> | search <words> | send <slug> | cite <slug>",
        "  — fiction studio (genre engines, novel|serial) —",
        "  /book fiction <premise> --genre <g> --mode <novel|serial>",
        "  /book fiction-write <slug>              next chapter (validated)",
        "  /book fiction-status <slug>             arcs, threads, cast",
        "  — wisdom keeper (corpus · history · practice) —",
        "  /wisdom ask <query>                     ask the corpus (answer + provenance)",
        "  /wisdom practice list | <session-id>    list sessions / start a guided session here",
        "  /wisdom practice stop                   stop the running session",
        "  /wisdom read <work> [chapter] [page]   read the actual full text, paginated",
        "  /wisdom traditions [tradition]         what each tradition is + its works",
        "  /wisdom seeds                          every seed source + its works",
        "  /wisdom timeline [tradition] [n] | /wisdom compare <topic> | /wisdom status",
        "  /wisdom oral submit <id> [--lang L] [--pack P] — then the transcript",
        "  /wisdom oral verify <id> | ingest <id> | list | read <id>",
        "  — decode & crypto —",
        "  /decode <data> | /decode file:<path>     Universal Decoder (sends binary back)",
        "  /decode hash <digest> | /decode decoders identify hashes / list engine",
        "  /cookies [check]                     YouTube cookie file status / setup help",
        "  /cookielab <header> | /cookielab ingest <h>  CookieLab: classify, fingerprint, decode",
        "  /structure <objective>                   structured brief (subgoals, acceptance…)",
        "  /cipher enc <data> with <pass>           AES-256 sealed blob (integrity-tagged)",
        "  /cipher vault put <name> <secret> with <pass>   named secrets vault",
        "  /cipher vault get <name> with <pass> | list | rm <name>",
        "  /cipher dec <blob> with <pass>           open it (rejects wrong pass / tamper)",
        "  /investigate <hash|jwt|cookie|url|…>   one pass: decode → crack → OSINT → graph",
        "  /monitor add <url|file> [every Ns]       alert on change (with diff)",
        "       [--webhook URL] [--min-gap 60]     POST alerts as JSON; throttle",
        "  /monitor alert <ref> [--webhook … --min-gap N]  change a watch's delivery",
        "  /monitor list | tick | rm <ref>          manage watches",
        "  — Devon Atlas (her own basemap) —",
        "  /map packs                               installed map packs + verify state",
        "  /map view <lat,lon> [zoom]               render a pack view as a photo",
        "  /map view <west,south,east,north> [zoom] render a boxed view as a photo",
        "  /map find <place name>                    find a place in the local gazetteer",
        "  /map near <lat,lon>                      named places near a point, with distances",
        "  /map route <from> to <to>                 route between two places on the local road graph",
        "  /map overlay list                         your saved overlays",
        "  /map overlay show <name>                  render an overlay over its pack as a photo",
        "  /map overlay add <name> <lat,lon> [label]  save a marker overlay",
        "  /map overlay drop <name>                  delete an overlay",
        "  — she speaks first (owner DMs only, never anyone else) —",
        "  /proactive                            push-send switches + delivery states",
        "  /notify [n]                           recent alerts with delivery states",
        "  /email triage|inbox|search|read|thread|drafts|compose|reply|send|approve|discard|followups  full mailbox (Gmail) + triage + draft queue",
        "  /mission status [id|name]             mission progress, ETA, stall reasons",
        "  /mission pause|resume|cancel|retry  pause, resume, stop, or restart a mission",
        "  /mission watch|unwatch <id>          this chat gets milestone updates",
        "  /mission new <research|build|fix>…   create a mission from a template",
        "  env: NM_PARTNER_PROACTIVE_ENABLED=0 silences all pushes;",
        "       NM_PARTNER_PROACTIVE_BRIEFING=0 / _WATCHERS=0 toggle each kind;",
        "       quiet hours NM_PARTNER_QUIET_START/_END (default 22–8)",
        "  — features & arena —",
        "  /features                               list all feature toggles",
        "  /features <name> on|off                 arena|group_posts|proactive_dm|vision|search",
        "  /arena [status|run [topic]|topics|stream [n]|export [n]]",
        "  /arena approve <id> | /arena deny <id>  review its builds",
        "  /upgrade list                         research findings awaiting your review",
        "  /upgrade show <id> | /upgrade diff <id>  full ticket · preview the actual patch",
        "  /upgrade approve <id>                 test-gated apply, then a what-changed digest",
        "  /upgrade deny <id> <reason> | /upgrade applied",
        "  — trial accounts (one account, delivered to you) —",
        "  /trial start <platform>                 plan one real trial signup",
        "  /trial save <platform> <login> <pass>   store it encrypted",
        "  /trial send <platform>                  send it via WhatsApp/Telegram",
        "  /trial list | /trial rm <platform>",
        "  — temp mail & sms (per-user inboxes: yours alone, never another user's) —",
        "  /tempmail new | status | extend | forget  get a temp inbox (own domain → mail.tm → 1secmail → guerrilla)",
        "  /checkmail [read <n> | code | forget]    read your temp inbox",
        "  /vnumber new [country] | status | forget get a temp number for SMS codes",
        "  /checksms [code | forget]               read SMS on your temp number",
        "  — reachability wave (capabilities that had no command) —",
        "  /browser status|caps|engines   honest backend report: engines probed live, caps + env knobs (owner-only)",
        "  /browser open|text|links|forms|headings <url>   the browser tool, in chat",
        "  /browser start [url]   open the browser for YOU to drive — your own session, no agent task (owner-only)",
        "  /browser start [url] proxy <ref> browser <name> [profile <id>]   with a pool proxy / engine (owner-only)",
        "  /browser proxies   the active proxy pool (owner-only)",
        "  /browser proxies refresh   re-scrape + re-test the pool (owner-only)",
        "  /browser proxy <session> <proxy|direct>   switch proxy mid-session (owner-only)",
        "  /browser browser <session> <name> [profile <id>]   switch engine mid-session — chromium, devon (her own browser), adspower, dolphin, octo, kameleo, multilogin (owner-only)",
        "  /browser sessions   your sessions + live tabs, who holds control (owner-only)",
        "  /browser give <session> [goal]   hand a session to Devon — she drives the SAME tab, no second tab (owner-only)",
        "  /browser devon   Devon's own browser: her profiles, live tabs, status (owner-only)",
        "  /browser devon start [url] [profile <name>] [proxy <ref>] [goal <…>]   she opens her browser and drives it (owner-only)",
        "  /browser devon profile create <name> [preset <p>] [proxy <ref>] [browser <engine>]   a new profile of hers — built-in, or a vendor profile created + claimed as hers (owner-only)",
        "  /browser devon profile delete <name> | claim <engine> <id> [name <n>] | list <engine>   manage her profiles (owner-only)",
        "  /browser close <session>   close a session's tab (owner-only)",
        "  /browser takeover [url]   takeover sessions — status / open (owner-only)",
        "  /browser takeover <session>   take over a live session yourself — park the run, drive the tab, hand it back (owner-only)",
        "  /takeover [url|<session>]   same as /browser takeover (owner-only)",
        "  /browser run <url> [goal]  drive a live tab with the agent loop — auto-escalates walls (owner-only, background job)",
        "  /browser run status [job]  job progress — steps, wall outcome, final URL",
        "  /browser watch [session] | unwatch   attach / detach a live view of a running browser session (owner-only)",
        "  /browser recipe list|show|replay|delete   recorded browsing recipes (owner-only)",
        "  /browser approve|deny <id>   let a paused run proceed / stop it (owner-only)",
        "  /paper start <symbol> [market] [capital] | status [session|symbol] | stop | list",
        "   paper trading — simulated, never real money",
        "  /people list [n] | show <name> | add <name> | note <name> <text>",
        "  /commitments list | add <what> [by <deadline>] | kept|broken|cancel <id> [evidence]",
        "   /commitments overdue | due | remind [hours] | reliability [promisee] | verify | household | extract <text> | audit",
        "  /focus start [label] | pause | resume | stop [note] | interrupt [note] | status | today | week",
        "  /planning status | alerts | graph | route | eta | congestion | whatif | logistics | montecarlo | pert",
        "  /assets add <name> [| kind | interval_km | interval_days | odometer_km] | service <id> <description> [| cost | odometer_km | vendor] | due | costs | show <id> | list",
        "  /legacy show | create <owner> | <executor> | beneficiary <name> | asset <label> | instruction <text> | witness <name> | seal <text> | reveal | reset yes",
        "  /family list | add <person_id> <name> [| role | locale] | revoke <person_id> | role <person_id> <role> | item <person_id> <kind> <title> [| body | shared|private] | items <person_id> | show <person_id> <item_id> | share <person_id> <item_id> | delete <person_id> <item_id> | audit | check <role> <text> | policy",
        "  /presence watch <contact> [status|online|join ...] | unwatch <contact> [status|online|join ...] | list | status — alert when a named contact posts a status, comes online, or joins a channel",
        "  /ghealth [name] [refresh] — WhatsApp group health: churn, growth, topics, rhythm, silent members (admins)",
        "  /publicface list | draft <pack> | <title> | <content> | approve <id> | unpublish <id> | remove <id> | show <id>",
        "  /subscriptions [list | upcoming [days] | used <merchant> [YYYY-MM-DD] | cancel <merchant>]   detected subscriptions, renewals, unused flags, draft cancel notes",
        "  /backup status | list | run [local] | drill | verify [local] | key [show]  both backup systems labelled: coordinator = encrypted offsite generations, local = snapshots; key generates the vault backup key (shown once, keep the offline copy)",
        "  /storage [check [full]|vacuum|optimize|migrations|backups|prune]  storage dashboard: DB/WAL/freelist, migrations, both backups, blobs, disk (owner-only)",
        "  — expansion —",
        "  /game [list|<name>|quit]                51 games (DM + group): /game list",
        "  /hangman /mafia /rpg /trivia /spy /wordchain /duel\n"
        "   /king /story /case /world /escape /political /auction\n"
        "   /shop /wyrr /two_truths /numberguess   start any of the 45 (every chat)",
        "  /predict <stake> <over|under> <1-99>    prediction pit — call the d100 roll, win 2x (unlock by beating challenges)",
        "  /game leaderboard|stats|shop|balance    the shared table: rankings, record, coins",
        "  /game achievements [name]               unlocked achievements + progress bars",
        "  /inventory | /equip <gear> | /unequip [slot] | /repair <gear>",
        "   arena gear — persistent swords & armor with durability, grades, sets",
        "  /level                                   XP, level, arena stat growth",
        "  /npc list | /npc talk <name> <msg> | /npc mood <name>",
        "   the living cast — NPCs with memory, mood, and boundaries",
        "  /dm mood [grim|whimsical|epic|deadpan|neutral]",
        "   the narrator's persona for this game",
        "  /news [tech|nigeria|search <topic>|trending|sources|run|status]  headlines, search, digests",
        "  /research [run [domain]|status]         lifestyle | tech | cyber",
        "  /code <what to build>                   the coding bot (draft→run→fix)",
        "  /checkpoint [label]                   snapshot the coding workdir",
        "  /rewind [n]                           restore a checkpoint (n=1 latest)",
        "  /checkpoints                          list saved checkpoints",
        "  /py <python code>                       run it sandboxed; -s name keeps a session, -r resets",
        "  /remember <text> [kind] [tags:a,b]      store it in her long-term memory",
        "  /recall [query]                         what she remembers (top 5)",
        "  /forget <id or description>             delete a memory",
        "  /memories [name|dashboard|health|...]   memory system: dashboard, tombstones, weights",
        "  — voice / screen / tools —",
        "  /tts [speed=1.0] [pace=natural] [gap=0] <text>  speak it aloud (audio sent back) · /tts engines",
        "  /stt <path>                             transcribe an audio file",
        "  /look <path|url> [focus]                screen-reader analysis of a screenshot",
        "  `/schedule add <name> <when> <action>`    at 2026-01-01 09:00 | every 30m | 22:00 | cron … | rrule …",
        "  `/schedule list [page|all] [per n] [state] [filter]`",
        "  `/schedule health`",
        "  `/schedule explain <name>`",
        "  `/schedule preview <name> [n]`",
        "  `/schedule update <name> key=value …`",
        "  `/schedule pause <name>` · `/schedule resume <name>` · `/schedule revive <name|dead>`",
        "  `/schedule run <name>` · `/schedule rm <name>` · `/schedule cron <expr>`",
        "  /db tables | schema <table> | query <sql> | counts",
        "  /api list | <connector> [json]          external APIs (weather, fx, github, …)",
        "  /connectors [list] | status <name>     manage the service connectors",
        "  /connectors connect <name>             guided connect (key via env var, never chat)",
        "  /notion dbs|query|add · /gcal [agenda]|add · /trello boards|lists|cards|add",
        "  /exness balance|positions|price|buy|sell|close · /stripe balance|customers|charges|link",
        "  /swarm <goal> [workers]                 parallel devon agents + fusion",
        "  — network / proxy / osint / automation —",
        "  /dns <domain> [record]                  A/AAAA/MX/NS/TXT/SPF/CAA (no deps)",
        "  /scan <target> [ports] [banner]         port scan — own infra only",
        "  /whois <domain>                         registration data (RDAP)",
        "  /ports                                  what is listening on this machine",
        "  /proxy status|list|test|set <url>|clear route outbound traffic (your proxies)",
        "  /proxy scrape|refresh|pool [scheme] free-proxy lab  /proxy rotate on [strategy]",
        "  /proxy health — pool by protocol/anonymity/country, latency, refresh, backoffs",
        "  /proxy pick [udp] [country=XX] [anon=elite] — protocol-aware pick",
        "  /proxy affinity bind|lookup|release|list — sticky proxy per site",
        "  /proxy discover [seed urls] learn new list sources from the internet",
        "  /proxy sources — health of every source (retired ones auto-retry)",
        "  /proxy schedule on [min] — auto re-check the pool every N minutes",
        "  /proxy ssh start <name> <host> <user> [key] [port] — SSH → SOCKS5 tunnel",
        "  /tor status                               Tor presence: SOCKS/control, rotation",
        "  /onion validate <addr> | fetch <url> [--rotate] — through Tor, never direct",
        "  /workspace [status|scale <n>|up|down|pause|resume|add|remove|boxes|spawn|shed|workers|metrics] the virtual CPU farm",
        "  /syshealth system health (liveness/readiness, farm, router, rate limits)",
        "  /gen <kind> <name> [json]               generate a validated script",
        "  /osint <domain|ip|url|email>            read-only public-intel report",
        "  /osint campaign <seeds…>                automated investigation walk",
        "  /osint graph clusters|node|merge|stats  identity correlation graph",
        "  /osint graph decoder <report.json>     feed decoder findings into graph",
        "  /record start <name>|stop|step <t> [json]  capture actions into a macro",
        "  /macro <name> [json]                    replay a recorded macro",
        "  /file <platform> <chat> <path> [caption] send a file to any live chat",
        "  /publish <platform> <chat> <md> [fmt]   make md→pdf/html/… and send it",
        "  /deliver report <topic> [--section \"T::body\"]  styled report → zip → send here",
        "  /data mine [name] | list | fetch <name>  train data (mine/free HF sets)",
        "  /evolve <instruction> | apply <id> | list   self-improvement (tests-gated)",
        "  /evolve audit | research <t> | revert <id> | auto [n] | queue add <goal>",
        "  /evolve git | publish [branch] [--push]   where commits land + make permanent",
        "  /speak <text>                            I say it as a voice note",
        "  /voice list|use|say|clone…                the voice catalogue (switch voices live)",
        "  /bet analyze <home> vs <away> [h d a]     ensemble ML match analysis + value",
        "  /bet bankroll [set <amt>] | backtest [n]  bankroll + walk-forward backtest",
        "  /task add <instruction> | /task run [id] | /task list",
        "  /notify [n]                             recent alerts",
        "  /mission status [id|name]               mission progress, ETA, stall reasons",
        "  /mission pause|resume|cancel|retry    pause, resume, stop, or restart a mission",
        "  /mission watch|unwatch <id>            this chat gets milestone updates",
        "  /mission new <research|build|fix>…     create a mission from a template",
        "  /image <path-or-url> | <prompt>         look up, or generate an image",
        "  /lens <path-or-url>                     reverse image search",
        "  — devon (autonomous dev agent) —",
        "  /devon <free text>                      e.g. 'check if the brain replied to the last messages'",
        "  /devon                                  what he's on / recent digests",
        "  — reasoning (shows its work) —",
        "  /think <question>                       step-by-step answer with the full trace",
        "  /think <question> <strategy>            strategy: cot|decompose|hypothesize|critique|tree|auto",
        "  /benchmark [dimension]                  how sharp the system is right now (0-1)",
        "  /redteam [scenario]                   attack my own loop (sandboxed) and report holes",
        "  — media system (music · playback · video) —",
        "  /music <topic> [style] [vocals|novocals] compose a real song (lyrics + MIDI + TTS hook vocal)",
        "  /music styles | /music song [slug]      browse styles / re-fetch a saved song",
        "  /music bed <topic> [style]              AI instrumental bed (ACE-Step, needs GPU)",
        "  /music full <topic> [style] [voice]     full song: bed + AI vocals (DiffSinger→RVC)",
        "  /music voices [add <id> <pth> <src>]     list / register RVC voices",
        "  /distribute [song.wav]                  release walk-through: splits (mandatory) + AI disclosure + checklist",
        "  /distribute legal                       legal weather: AI disclosure rules, Content ID, distributor terms",
        "  /play <paths…>                          queue + play audio (mpv when installed)",
        "  /play status | queue | pause | resume | stop | next | prev",
        "  /play seek <s> | volume <n> | remove <n> | clear",
        "  /play L <artist>                        a random album from the artist — every track sent",
        "  /play discover <title> | list <title>     bare-title modes: rotate a different version, or list them all",
        "  /mylist [shuffle|play|remove <n>]        your personal list (per user, unlimited) — reply /save to any song to add it",
        "  /save                                    reply to a song message: hear a preview, then save it to your list",
        "  /video <query> [platform]               find videos across the web (ranked)",
        "  /video download <url> [audio]           download it (yt-dlp)",
        "  /video explain <preset> <content>       Manim-class explainer video (narrated)",
        "  /video watch <url|path> [question]      watch it: what it shows + what it says (owner)",
        "  /director cover <script>                professional coverage (verdict: pass/consider/recommend)",
        "  /director plan <script> [--style noir]  breakdown + lighting/camera design per shot",
        "  /director shoot <production-id>         generate the shots (videogen) + frame/Seer QA",
        "  /director regen <prod-id> <shot-id>     one regeneration for a failed shot",
        "  /director show [production-id]          production + QA status",
        "  — anime (AniList records, MyAnimeList cross-check) —",
        "  /anime <title> | /manga <title>           the record: score, episodes, studio, cover",
        "  /anichar <name> | /staff <name> | /studio <name>   people & studios",
        "  /animechars <title> | /episodes <title>   cast · episode list + guide",
        "  /trailer <title> | /streaming <title>     trailer · legal watch links",
        "  /animereview <title> | /recommend <title> scores + reviews · more like it",
        "  /nextep <title>                           next episode: WAT time + countdown",
        "  /anischedule                              the week's airing grid (WAT)",
        "  /airing | /upcoming | /season [s] [y]     airing now · announced · one season",
        "  /topanime | /topmanga | /topchars         all-time best, by the source's own ranks",
        "  /popular [manga] | /trending [manga]      most popular · trending now",
        "  /genres | /genre <name>                   genre list · top of one genre",
        "  /randomanime | /randommanga | /randomchar a random record",
        "  /animequote [title]                       a quote, attributed",
        "  /favorite [add <t>|remove <n>|open <n>]   your own saved list",
        "  /whatanime                                reply to a frame: show + episode + timestamp",
        "  /waifu | /neko | /kitsune | /husbando | /charpic   pictures",
        "  — execution · archives · builders —",
        "  /exec <code> [lang]                     run code sandboxed (py/js/bash/c/…)",
        "  /exec languages                         what's installed here",
        "  /fix <code> [lang] [--rounds 4]         run it; the model rewrites failures until green",
        "  /zip <paths…> --dest x.zip              create an archive (zip|tar.gz|…)",
        "  /zip list|info|extract <archive>        inspect / crack it open (safe)",
        "  /zip digest <archive>                   extract it and curate every doc into memory",
        "  /apps build <name> --stack flask        scaffold a real runnable app",
        "  /apps [list|stacks|info <name>]         what she has built",
        "  /apps serve <name> [--port N]           run it as a live server (health-checked)",
        "  /apps stop <name> | /apps served        kill it / list live servers",
        "  — media hub (one-call orchestrator) —",
        "  /hub song <topic…> [style]              compose → queue → play a real song",
        "  /hub video <query…> [platform]          find → download → queue → play",
        "  /hub podcast <query…>                   find → download → transcribe → chapters",
        "  /podcast <query…>                       the podcast pipeline (shortcut)",
        "  /hub status                             the player right now",
        "  — discovery —",
        "  /list [group]                           every executable command, categorized",
        "  /commands [group] | /menu [group]       aliases of /list",
        "  — stacking: several commands, one message —",
        "  one command per line — every line must be a full /command:",
        '  e.g. "/status" then "/mood" then "/providers" on three lines',
        '  runs in order, one reply per step under a "── 1/3 /status ──" header',
        '  "{prev}" in a later step is replaced by the previous step\'s output',
        '  ("{prev:1}" = step 1\'s); "{{prev}}" stays literal',
        "  a step that fails, is denied, or asks for confirmation STOPS the stack",
        "  — later steps do not run, and the stop is reported, never silent",
        "  max 5 commands per message; games and quit/forget/restart/deploy/",
        "  update/pull can never be stacked — send those on their own",
        '  ";" and "&&" do NOT stack: they belong to /route, /overview, /exec,',
        "  /py, URLs and quoted args — a newline is the only separator",
        '  inside code fences or "quoted strings", a line is argument text,',
        "  never a new command",
        "  /quit",
    ]
)


# ── command usage errors (wave 17) ─────────────────────────────────────────
# Owner live report: bare ``/search`` answered "/search needs 1
# argument(s) — /help search shows the usage" and the button layer
# auto-turned that error PROSE into truncated nonsense buttons
# ("Search Needs 1 Argument(s)", "Help Search Shows The Usa…").
# Root cause, two halves: (1) the arity error was a bare prose
# string — no usage, no example, no way forward but retyping;
# (2) content_buttons mined outgoing text for "/command …" spans,
# so any sentence starting with a command name became a button.
#
# The fix is structural, here in the registry module:
# * every usage failure is a structured :class:`UsageError` —
#   reason, the command's DECLARED usage + example (COMMAND_DETAILS,
#   never prose), a prompt that captures the missing piece as the
#   next message (:class:`PendingInput` + :class:`PendingInputStore`,
#   the seam the dispatcher wires), and DECLARED actions only
#   (bare-runnable usage verbs, declared choices, /help) — buttons
#   are built from this structure, never mined from the rendered
#   sentence;
# * the rendered text keeps the historical head ("/search needs 1
#   argument(s)") so existing consumers keep matching, then shows
#   Usage / Example / the prompt on their own lines;
# * scope is preserved: a personal command's usage/example/actions
#   render only for the owner — ``render(public_only=True)`` /
#   ``buttons(public_only=True)`` collapse to the owner denial +
#   catalog navigation, so a stranger who types a personal command
#   wrong learns nothing about it;
# * :func:`usage_error_from_text` recognises a rendered usage error
#   (including the pre-wave-17 one-line form still in flight) and
#   rebuilds the SAME declared actions from the registry — the
#   button layers call it first and never mine error prose.
#
# Integrator wiring (dispatcher, agents.partner.runtime):
#   cmd = parse_control(text)
#   if cmd.kind == "error" and cmd.usage_error is not None:
#       if not caller_may_run(cmd.usage_error.command, is_owner):
#           return cmd.usage_error.render(public_only=True)
#       if cmd.usage_error.pending is not None:
#           pending_store.put((chat_key, sender_id),
#                             cmd.usage_error.pending)
#       return actionable(cmd.arg, cmd.usage_error.buttons(
#           public_only=not is_owner))
#   …and before normal dispatch of a non-slash message:
#       completed = pending_store.take((chat_key, sender_id), text)
#       if completed is not None:
#           text = completed   # e.g. "/search backup tips"
# The key MUST include the sender: a pending prompt belongs to the
# person who was asked, never to whoever speaks next in the room.

#: How long a pending-input prompt stays armed (seconds; 0 = never
#: expires). A prompt answered tomorrow is a surprise command, not
#: a continuation.
PENDING_INPUT_TTL_S = register_cap(
    "NM_SOCIAL_CONTROL_PENDING_INPUT_TTL_S", 300, area="social",
    what="seconds a command usage prompt captures the next message "
         "(0 = never expires)",
)

#: Most armed prompts kept at once (oldest evicted; 0 = unlimited).
PENDING_INPUT_MAX = register_cap(
    "NM_SOCIAL_CONTROL_PENDING_INPUT_MAX", 1024, area="social",
    what="most armed command usage prompts kept (0 = unlimited)",
)

#: The usage-failure reasons every command shares — one path for
#: arity, unknown kinds, and invalid choices, so no handler invents
#: its own error prose (or its own buttons).
USAGE_ERROR_REASONS = ("missing_args", "too_many_args",
                       "unknown_command", "invalid_choice")


@dataclass(frozen=True)
class DeclaredAction:
    """One tappable next step, declared — never mined from prose.

    ``command`` is the exact invocation a tap runs (``/search
    status``); ``label`` is authored for it. An action is only
    ever built from the registry (a bare-runnable usage verb, a
    declared choice, /help, catalog navigation) and only when the
    invocation itself satisfies the command's arity — a tap must
    never land on another usage error.
    """

    label: str
    command: str

    @property
    def data(self) -> str:
        """Callback payload form (no leading slash)."""
        return self.command.lstrip("/")

    @property
    def kind(self) -> str:
        return self.data.split(None, 1)[0].lower() if self.data else ""


@dataclass(frozen=True)
class PendingInput:
    """An armed prompt: the next plain message completes the command.

    ``prefix`` is the invocation so far (``/search ``, ``/predict
    50 ``); :meth:`complete` joins the user's next message onto it.
    A slash message cancels (returns None — it is a new command,
    not an answer), as does a blank one. ``scope``/``addressee``
    ride along so the dispatcher re-checks the grant and the
    cross-surface claim on the completed invocation exactly as if
    it had been typed whole.
    """

    command: str
    prefix: str
    prompt: str
    scope: str = "personal"
    addressee: str = ""

    def complete(self, text: str) -> str | None:
        answer = str(text or "").strip()
        if not answer or answer.startswith("/"):
            return None
        return f"{self.prefix}{answer}"


class PendingInputStore:
    """Thread-safe armed-prompt store — the capture seam.

    Keys are opaque to the store; the dispatcher keys by
    ``(chat_key, sender_id)`` so a prompt is answered only by the
    person who was asked. One-shot: :meth:`take` consumes the
    prompt whether the answer completes it, cancels it (a slash
    command), or arrives after the TTL. Never raises on a bad key
    or a stale entry — a lost prompt degrades to ordinary chat.
    """

    def __init__(self, ttl_s: float | None = None,
                 max_entries: int | None = None) -> None:
        self._ttl = PENDING_INPUT_TTL_S if ttl_s is None else ttl_s
        self._max = PENDING_INPUT_MAX if max_entries is None \
            else max_entries
        self._lock = threading.Lock()
        # key -> (pending, armed_at_monotonic); insertion-ordered
        # so eviction drops the oldest armed prompt first.
        self._armed: dict = {}

    def put(self, key, pending: PendingInput, *,
            now: float | None = None) -> None:
        import time as _time

        stamp = _time.monotonic() if now is None else now
        with self._lock:
            self._prune(stamp)
            self._armed.pop(key, None)
            self._armed[key] = (pending, stamp)
            if self._max:
                while len(self._armed) > self._max:
                    self._armed.pop(next(iter(self._armed)))

    def peek(self, key, *, now: float | None = None
             ) -> PendingInput | None:
        import time as _time

        stamp = _time.monotonic() if now is None else now
        with self._lock:
            self._prune(stamp)
            entry = self._armed.get(key)
            return entry[0] if entry else None

    def take(self, key, text: str, *, now: float | None = None
             ) -> str | None:
        """Consume the prompt for *key*; the completed command, or
        None when nothing was armed / it expired / the message
        cancels it (slash command or blank)."""
        import time as _time

        stamp = _time.monotonic() if now is None else now
        with self._lock:
            self._prune(stamp)
            entry = self._armed.pop(key, None)
        if entry is None:
            return None
        return entry[0].complete(text)

    def clear(self, key) -> bool:
        with self._lock:
            return self._armed.pop(key, None) is not None

    def _prune(self, stamp: float) -> None:
        if not self._ttl:
            return
        stale = [k for k, (_p, armed_at) in self._armed.items()
                 if stamp - armed_at > self._ttl]
        for k in stale:
            del self._armed[k]


def _arity_ok(kind: str, n_args: int) -> bool:
    spec = CONTROL_COMMANDS.get(kind)
    if spec is None:
        return False
    min_args, max_args = spec
    return n_args >= min_args and (max_args is None
                                   or n_args <= max_args)


def declared_bare_verbs_from_usage(cmd: str, usage: str) -> list[str]:
    """The command's bare-runnable verbs from its declared usage.

    ``/monitor add <target> | /monitor list | /monitor tick`` →
    ``[list, tick]`` (``add`` needs its target — a tap would land
    on usage text). ``/drafts [list] | show <n>`` → ``[list]``.
    ``/registry [dashboard|audit|explain <tool>]`` →
    ``[dashboard, audit]``. ``/proposals [show|approve|deny] <id>``
    → ``[]`` (every verb needs the id). This is the ONE derivation
    of declared verbs — content_buttons delegates here so the
    usage-error strip and the content strip can never disagree
    about what is declared.
    """
    verbs: list[str] = []
    seen: set[str] = set()
    text = str(usage or "")

    def _take(verb: str) -> None:
        verb = verb.strip().lower()
        if verb and verb not in seen and verb != cmd:
            seen.add(verb)
            verbs.append(verb)

    # Bracket alternations: [dashboard|audit|explain <tool>] — a
    # verb inside is bare only when it carries no placeholder and
    # no required argument follows the bracket.
    for m in re.finditer(r"\[([^\]]+)\](\s*<)?", text):
        inner, required_after = m.group(1), bool(m.group(2))
        if "|" not in inner or required_after:
            continue
        for part in inner.split("|"):
            part = part.strip()
            vm = re.fullmatch(r"([a-z][a-z0-9-]*)", part)
            if vm:
                _take(vm.group(1))

    # Segments between top-level | separators: a segment naming
    # /cmd <verb> or a bare <verb>, with no <placeholder> anywhere
    # in it, is bare-runnable. Optional [..] tails are fine.
    for segment in text.split("|"):
        seg = segment.strip()
        if "<" in seg:
            continue
        m = re.match(
            rf"^/{re.escape(cmd)}\s+(?:\[)?([a-z][a-z0-9-]*)(?:\])?"
            r"(?:\s|$)", seg)
        if m:
            _take(m.group(1))
            continue
        m = re.fullmatch(r"(?:\[)?([a-z][a-z0-9-]*)(?:\])?", seg)
        if m and f"/{cmd}" in text:
            _take(m.group(1))
    return verbs


def declared_bare_verbs(kind: str) -> list[str]:
    """Bare-runnable verbs of a registered command, from its
    declared usage — and only verbs whose one-argument invocation
    also satisfies the command's arity (a verb on a min-2 command
    is not bare-runnable whatever the usage string implies)."""
    kind = str(kind or "").strip().lower()
    details = COMMAND_DETAILS.get(kind) or {}
    return [v for v in declared_bare_verbs_from_usage(
                kind, str(details.get("usage") or ""))
            if _arity_ok(kind, 1)]


def _usage_placeholders(usage: str) -> list[str]:
    """``<placeholder>`` names in declared order, first segment
    only — the missing piece a prompt asks for by name."""
    first = str(usage or "").split("|")[0]
    return re.findall(r"<([^<>]+)>", first)


#: Authored prompts for the commands whose missing piece has a
#: natural name a placeholder cannot say. Everything else derives
#: from the declared placeholder ("Send the <query> …").
_USAGE_PROMPTS = {
    "search": "What should I search for? Send the query as your "
              "next message and I'll run /search with it.",
    "searchdeep": "What should I research deeply? Send the query "
                  "as your next message and I'll run /searchdeep "
                  "with it.",
}


@dataclass(frozen=True)
class UsageError:
    """A structured command usage failure — the one error shape.

    ``command`` is the kind that failed (the typed name for
    ``unknown_command``); ``usage``/``example`` are the declared
    registry strings; ``actions`` are declared-only next steps;
    ``pending`` is the capture prompt when the missing piece can
    be supplied as the next message. Render with :meth:`render`,
    button with :meth:`buttons` — neither ever derives anything
    from the rendered prose.
    """

    command: str
    reason: str
    given_tail: str = ""
    usage: str = ""
    example: str = ""
    prompt: str = ""
    pending: PendingInput | None = None
    actions: tuple[DeclaredAction, ...] = ()
    choices: tuple[str, ...] = ()
    suggestions: tuple[str, ...] = ()
    scope: str = "personal"
    addressee: str = ""

    def render(self, *, public_only: bool = False) -> str:
        """The user-facing text: what failed, the declared usage
        and example, and the prompt. ``public_only`` on a personal
        command collapses to the owner denial — usage, example
        and choices are owner surface."""
        if public_only and self.scope == "personal":
            return STACK_DENIAL_REPLY
        kind = self.command
        min_args, max_args = CONTROL_COMMANDS.get(kind, (0, None))
        if self.reason == "missing_args":
            head = f"/{kind} needs {min_args} argument(s)."
        elif self.reason == "too_many_args":
            head = f"/{kind} takes at most {max_args} argument(s)."
        elif self.reason == "invalid_choice":
            given = self.given_tail.split()[0] if self.given_tail \
                else ""
            head = (f"/{kind} doesn't take '{given}'."
                    if given else f"/{kind} needs a valid choice.")
            if self.choices:
                head += " Choices: " + " | ".join(self.choices) + "."
        elif self.reason == "unknown_command":
            head = f"I don't know /{kind}."
            if self.suggestions:
                head += " Did you mean " + " or ".join(
                    f"/{s}" for s in self.suggestions) + "?"
        else:  # pragma: no cover - reasons are a closed set
            head = f"/{kind} didn't parse."
        lines = [head]
        if self.usage:
            lines.append(f"Usage: {self.usage}")
        if self.example:
            lines.append(f"Example: {self.example}")
        if self.prompt:
            lines.append(self.prompt)
        return "\n".join(lines)

    def buttons(self, *, public_only: bool = False
                ) -> list[list[tuple[str, str]]]:
        """Declared actions as a keyboard (label, callback) rows,
        two per row. ``public_only`` keeps only public-scope
        actions; a personal command's strip collapses to catalog
        navigation. Labels and payloads are exactly as declared —
        an over-budget payload drops its button, never truncates
        (the 47-byte callback budget, enforced here so no surface
        has to re-derive it)."""
        actions = list(self.actions)
        if public_only:
            if self.scope == "personal":
                actions = [DeclaredAction("❓ Help", "/help"),
                           DeclaredAction("📋 Commands", "/list")]
            else:
                actions = [a for a in actions
                           if command_scope(
                               a.kind,
                               a.data.split(None, 1)[1]
                               if " " in a.data else "")
                           in ("public", "continuation")]
        pairs = [(a.label, a.data) for a in actions
                 if len(a.data.encode("utf-8")) <= 47]
        return [pairs[i:i + 2] for i in range(0, len(pairs), 2)]


def _declared_actions(kind: str, reason: str,
                      choices: tuple[str, ...] = (),
                      suggestions: tuple[str, ...] = ()
                      ) -> tuple[DeclaredAction, ...]:
    """The declared next steps for a usage failure. Choice buttons
    only when the choice invocation satisfies arity; bare usage
    verbs next; /help for the command last. The example is NEVER
    a button — examples carry sample ids and side effects."""
    actions: list[DeclaredAction] = []
    seen: set[str] = set()

    def _add(label: str, command: str) -> None:
        if command not in seen:
            seen.add(command)
            actions.append(DeclaredAction(label, command))

    if reason == "unknown_command":
        for name in suggestions:
            _add(f"❓ /help {name}", f"/help {name}")
        _add("❓ Help", "/help")
        _add("📋 Commands", "/list")
        return tuple(actions)
    for choice in choices:
        n = len(choice.split())
        if _arity_ok(kind, n):
            _add(f"▸ /{kind} {choice}", f"/{kind} {choice}")
    for verb in declared_bare_verbs(kind)[:3]:
        _add(f"▸ /{kind} {verb}", f"/{kind} {verb}")
    _add(f"❓ /help {kind}", f"/help {kind}")
    return tuple(actions)


def usage_error_for(kind: str, reason: str, *, tail: str = "",
                    choices=(), addressee: str = "") -> UsageError:
    """Build the structured usage error for a registered command.

    The one builder every failure path shares: parse_control's
    arity gate calls it, and a handler that rejects a choice calls
    ``usage_error_for(kind, "invalid_choice", tail=tail,
    choices=[...])`` instead of inventing prose — the reply then
    carries usage + example + declared choice buttons + a capture
    prompt by construction. Unknown kinds route to
    :func:`unknown_command_error`.
    """
    kind = str(kind or "").strip().lstrip("/").lower()
    tail = str(tail or "").strip()
    if kind not in CONTROL_COMMANDS:
        return unknown_command_error(kind, tail=tail,
                                     addressee=addressee)
    if reason not in USAGE_ERROR_REASONS:
        raise ValueError(f"unknown usage-error reason: {reason!r}")
    details = COMMAND_DETAILS.get(kind) or {}
    usage = str(details.get("usage") or f"/{kind}")
    example = str(details.get("example") or f"/{kind}")
    scope = command_scope(kind, tail)
    choice_tuple = tuple(str(c).strip() for c in (choices or ())
                         if str(c).strip())
    n_given = len(tail.split()) if tail else 0
    prompt = ""
    pending: PendingInput | None = None
    if reason == "missing_args":
        placeholders = _usage_placeholders(usage)
        missing = placeholders[n_given] \
            if n_given < len(placeholders) else ""
        prompt = _USAGE_PROMPTS.get(kind, "")
        if not prompt:
            what = f"the {missing}" if missing \
                and "|" not in missing else "the missing part"
            prompt = (f"Send {what} as your next message and "
                      f"I'll run /{kind} with it — or send any "
                      f"/command instead to cancel.")
        elif tail:
            prompt = (f"Send the missing part as your next message "
                      f"and I'll finish /{kind} with it — or send "
                      f"any /command instead to cancel.")
        prefix = f"/{kind} {tail} " if tail else f"/{kind} "
        pending = PendingInput(command=kind, prefix=prefix,
                               prompt=prompt, scope=scope,
                               addressee=addressee)
    elif reason == "too_many_args":
        prompt = (f"Send /{kind} again with fewer arguments — "
                  f"the example shows the shape.")
    elif reason == "invalid_choice":
        if choice_tuple:
            prompt = ("Tap a choice below, or send it as your "
                      "next message.")
            # Capture only when the bad token is the whole tail:
            # replacing one token of a longer invocation by guess
            # would run a command the user never typed.
            if n_given <= 1:
                pending = PendingInput(
                    command=kind, prefix=f"/{kind} ",
                    prompt=prompt, scope=scope,
                    addressee=addressee)
        else:
            prompt = f"Send /help {kind} for the valid forms."
    return UsageError(
        command=kind, reason=reason, given_tail=tail, usage=usage,
        example=example, prompt=prompt, pending=pending,
        actions=_declared_actions(kind, reason, choice_tuple),
        choices=choice_tuple, scope=scope, addressee=addressee)


def unknown_command_error(name: str, *, tail: str = "",
                          addressee: str = "",
                          public_only: bool = False) -> UsageError:
    """The structured error for an unregistered /kind.

    parse_control still returns None for unknown slashes (ordinary
    conversation — "/shrug" is chat, not a failed command); this
    builder is for a surface that has decided the slash WAS a
    command attempt (a bot menu tap, an addressed group command).
    Suggestions are catalog names only, scope-filtered under
    ``public_only`` so a stranger is never pointed at owner
    controls; their buttons open /help pages, never run a guessed
    command with missing arguments.
    """
    import difflib

    name = str(name or "").strip().lstrip("/").lower()
    name = name.partition("@")[0]
    pool = [k for k in CONTROL_COMMANDS
            if not public_only or command_scope(k) == "public"]
    suggestions = tuple(difflib.get_close_matches(
        name, pool, n=3, cutoff=0.6))
    if not suggestions:
        suggestions = tuple(sorted(
            k for k in pool
            if k.startswith(name) or name.startswith(k))[:3]) \
            if name else ()
    prompt = ("Tap a suggestion for its help page, or /list for "
              "the full catalog." if suggestions else
              "Send /list for the full catalog.")
    return UsageError(
        command=name, reason="unknown_command",
        given_tail=str(tail or "").strip(), prompt=prompt,
        actions=_declared_actions(name, "unknown_command",
                                  suggestions=suggestions),
        suggestions=suggestions,
        scope="public" if public_only else "personal",
        addressee=addressee)


#: Rendered usage-error heads — the recogniser the button layers
#: run BEFORE any text mining. It reads back only the command kind
#: and the reason (both registry facts); every button is then
#: rebuilt from declared actions, so error prose can never become
#: a button again, including the pre-wave-17 one-line form.
_USAGE_ERROR_HEAD = re.compile(
    r"^/([a-z0-9][a-z0-9_-]*) (needs \d+ argument\(s\)"
    r"|takes at most \d+ argument\(s\)|doesn't take '[^']*'"
    r"|needs a valid choice)", re.M)
_UNKNOWN_ERROR_HEAD = re.compile(
    r"^I don't know /([a-z0-9][a-z0-9_-]*)\.", re.M)


def usage_error_from_text(text: str) -> UsageError | None:
    """Rebuild the structured error a rendered usage reply came
    from, or None when *text* is not one. Kind + reason only —
    choices/suggestions are re-derived from the registry, never
    parsed out of the sentence."""
    body = str(text or "")
    m = _USAGE_ERROR_HEAD.search(body)
    if m and m.group(1) in CONTROL_COMMANDS:
        head = m.group(2)
        reason = ("missing_args" if head.startswith("needs ")
                  and "argument" in head else
                  "too_many_args" if head.startswith("takes")
                  else "invalid_choice")
        return usage_error_for(m.group(1), reason)
    m = _UNKNOWN_ERROR_HEAD.search(body)
    if m and m.group(1) not in CONTROL_COMMANDS:
        return unknown_command_error(m.group(1))
    return None


@dataclass(frozen=True)
class ControlCommand:
    kind: str
    arg: str = ""    #: first argument ("" when there are none)
    tail: str = ""   #: everything after the command word (for multi-word commands)
    #: the @BotName a group command was addressed to, lowercased
    #: ("" when unaddressed). It names the ONE account the command
    #: is for: the runtime's cross-surface claim reads it so every
    #: other surface stands down (owner order 2026-11-05 — one
    #: command, one handling, across all surfaces).
    addressee: str = ""
    #: for kind == "error": the structured usage failure (reason,
    #: declared usage/example, capture prompt, declared actions).
    #: ``arg`` stays its rendered text for existing consumers; new
    #: wiring reads this — see the usage-error section above.
    usage_error: UsageError | None = None

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "arg": self.arg, "tail": self.tail}


#: Extra command prefix beside ``/`` (peer-bot setprefix):
#: one punctuation char the owner chooses (``!help``, ``.menu``);
#: ``/`` and plain words NEVER stop working, so a prefix can
#: never lock the owner out. Stored beside the other owner
#: state; ``NM_COMMAND_PREFIX_STORE`` overrides (tests).
COMMAND_PREFIX_CHARS = ".!#~^*-_=+"
_PREFIX_CACHE: dict = {"path": "", "mtime": None, "value": "/"}


def _prefix_store_path():
    import os
    from pathlib import Path
    raw = os.environ.get("NM_COMMAND_PREFIX_STORE", "").strip()
    return Path(raw) if raw else \
        Path.home() / ".nomorals" / "command-prefix.json"


def command_prefix() -> str:
    """The owner's extra command prefix (``/`` = none extra)."""
    import json
    path = _prefix_store_path()
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return "/"
    if (_PREFIX_CACHE["path"] == str(path)
            and _PREFIX_CACHE["mtime"] == mtime):
        return _PREFIX_CACHE["value"]
    value = "/"
    try:
        data = json.loads(path.read_text())
        raw = str(data.get("prefix") or "/") if \
            isinstance(data, dict) else "/"
        if raw == "/" or (len(raw) == 1
                          and raw in COMMAND_PREFIX_CHARS):
            value = raw
    except Exception:  # noqa: BLE001 - a bad store never breaks parse
        value = "/"
    _PREFIX_CACHE.update(path=str(path), mtime=mtime, value=value)
    return value


def set_command_prefix(raw: str) -> tuple[bool, str]:
    """Persist the extra prefix; ``/``/reset clears it.

    Returns ``(ok, prefix_or_reason)`` — an unusable char is
    refused in words, never stored half-applied."""
    import json
    want = str(raw or "").strip()
    if want.lower() in ("reset", "off", "none", "/"):
        want = "/"
    if want != "/" and not (len(want) == 1
                            and want in COMMAND_PREFIX_CHARS):
        return False, (f"{want!r} can't be a prefix — pick ONE "
                       f"of {COMMAND_PREFIX_CHARS} (or reset)")
    path = _prefix_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"prefix": want}))
        tmp.replace(path)
    except OSError as exc:
        return False, f"couldn't save the prefix: {exc}"
    _PREFIX_CACHE.update(path=str(path), mtime=None, value=want)
    try:
        _PREFIX_CACHE["mtime"] = path.stat().st_mtime_ns
    except OSError:
        pass
    return True, want


def parse_control(text: str) -> ControlCommand | None:
    """Parse a control message; None when it's ordinary conversation.

    ``text`` must be a string — ``None`` is treated as no message (returns
    None). Anything else raises :class:`TypeError`, because message text
    arriving as a non-string is a wiring bug, never valid input.
    """
    if text is None:
        return None
    if not isinstance(text, str):
        raise TypeError(f"parse_control expects str, got {type(text).__name__}")
    stripped = text.strip()
    if not stripped.startswith("/"):
        # The owner's extra prefix (setprefix): ``!help`` parses
        # exactly like ``/help`` — but only when the first word
        # is a real command, so ordinary chat opening with that
        # punctuation never claims. ``/`` always works too.
        extra = command_prefix()
        if extra == "/" or not stripped.startswith(extra):
            return None
        cand = stripped[1:].strip()
        first = cand.split(None, 1)[0].lower().partition("@")[0] \
            if cand else ""
        first = LEGACY_COMMAND_ALIASES.get(first, first)
        if (first not in CONTROL_COMMANDS
                and resolve_peer_alias(first) is None
                and first != "anticalloff"):
            return None
        stripped = "/" + cand
    rest = stripped[1:].strip()
    if not rest:
        return ControlCommand(kind="help")
    words = rest.split(None, 1)
    kind = words[0].lower()
    addressee = ""
    if "@" in kind:
        # Telegram's group command menu inserts /cmd@BotName —
        # that IS the command, addressed to the bot (owner
        # live-test 2026-11-03: /work@Nomorals_bot fell into
        # conversation while /work executed).  Strip the addressee
        # from the kind — but KEEP it on the command: it names the
        # one surface that owns this command, and the runtime's
        # cross-surface claim stands every other surface down
        # (2026-11-05: the userbot executed /rmdeleted@Nomorals_bot
        # alongside the bot and contradicted it in the room).
        kind, _, addressee = kind.partition("@")
        addressee = addressee.strip().lower()
    kind = LEGACY_COMMAND_ALIASES.get(kind, kind)
    tail = words[1].strip() if len(words) > 1 else ""
    _peer = resolve_peer_alias(kind, tail)
    if _peer is not None:
        kind, tail = _peer
    if kind == "anticalloff":
        # Peer-bot muscle memory (FEI-style .anticalloff): a
        # hidden door onto the anticall department — switches
        # anticall itself off; the chosen clip is kept
        # (/anticall video off forgets it).  No catalog/census
        # entry; anticall's owner-only scope applies unchanged.
        kind, tail = "anticall", "off"
    if kind not in CONTROL_COMMANDS:
        return None  # unknown slash: treat as a normal message, let her answer
    arg = tail.split()[0] if tail else ""
    n = len(tail.split()) if tail else 0
    min_args, max_args = CONTROL_COMMANDS[kind]
    if n < min_args or (max_args is not None and n > max_args):
        # One structured usage error for every command (wave 17):
        # declared usage + example + capture prompt in the text,
        # declared actions + pending-input seam on the command —
        # never bare prose the button layer can mine into nonsense.
        error = usage_error_for(
            kind,
            "missing_args" if n < min_args else "too_many_args",
            tail=tail, addressee=addressee)
        return ControlCommand(kind="error", arg=error.render(),
                              tail=tail, addressee=addressee,
                              usage_error=error)
    return ControlCommand(kind=kind, arg=arg, tail=tail,
                          addressee=addressee)


def start_door(text) -> tuple[str, str] | None:
    """The /start front door, in every shape Telegram sends it.

    Returns ``(addressee, payload)`` when the text is the menu /
    greeting trigger: bare ``/start``, the group command-menu
    form ``/start@BotName`` (optionally with a payload), and the
    deep-link form ``/start <payload>`` (t.me/<bot>?start=...).
    Returns ``None`` for everything else — in particular
    ``/start <known-platform>`` stays the owner's hot-start, and
    a multi-word tail is not a deep-link payload (Telegram
    payloads are one token), so it keeps its existing parse.

    One generic mechanism for every surface: dispatch, the
    non-owner gate, the first-run row and the grid-clear all ask
    this instead of comparing ``text == "/start"``, which missed
    the addressed and deep-link shapes and sent new users to a
    hot-start usage error instead of the menu (ux-real3).
    """
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    words = stripped[1:].split(None, 1)
    if not words:
        return None
    kind, _, addressee = words[0].partition("@")
    if kind.lower() != "start":
        return None
    payload = words[1].strip() if len(words) > 1 else ""
    if payload:
        if len(payload.split()) != 1:
            return None
        if payload.lower() in PLATFORMS:
            return None  # owner's hot-start, not the front door
    return (addressee.strip().lower(), payload)


# ── command stacking ───────────────────────────────────────────────────────
#: Maximum commands in one stacked message. Stacks are for quick chains
#: (status → mood → providers), not scripts — deeper chains split into
#: smaller stacks. Depth is enforced in ``agents.partner.runtime``
#: (which imports this constant). Registered cap (slice 25);
#: 0 = no depth refusal (any stack runs).
MAX_STACK_DEPTH = register_cap(
    "NM_SOCIAL_CONTROL_MAX_STACK_DEPTH", 5, area="social",
    what="most commands in one stacked message (0 = unlimited)",
)

#: Cap on a previous step's output when ``{prev}`` expands into a later
#: step — without it, one long output feeding the next step could blow
#: the next command's argument up without bound.
#: Registered cap (slice 28); 0 = pass the whole previous output
#: through (the truncation marker never fires).
PREV_PLACEHOLDER_MAX_CHARS = register_cap(
    "NM_SOCIAL_CHAT_CONTROL_PREV_PLACEHOLDER_MAX_CHARS",
    2000,
    area="social",
    what="most chars of a previous step's output {prev} expands (0 = unlimited)",
)

#: Commands that can never appear in a stack, whatever the caller.
#: * games (every GAME_COMMANDS kind + the game hub / npc / charagent /
#:   dm / predict): interactive and stateful — one game per message,
#:   and a stack must never auto-advance a game.
#: * confirmable + lifecycle (quit/forget/restart/deploy/update/pull):
#:   confirmation and shutdown/redeploy stay one-message-per-command;
#:   a stack must never arm or answer a confirmation for the owner.
#: Everything else stacks, including long-running commands (book, music,
#: searchdeep, …) — they run in order and delay the later steps, which
#: is the documented cost, not a silent failure.
NON_STACKABLE_COMMANDS: frozenset[str] = frozenset({
    *GAME_COMMANDS,
    # living-world arena: stateful money/menu moves, one per message
    *ARENA_COMMANDS,
    *ARENA_DEPARTMENT_COMMANDS,
    *ARENA_LIFE_COMMANDS,
    *ARENA_EMPIRE_COMMANDS,
    *ARENA_TOURNAMENT_COMMANDS,
    *ARENA_CARD_COMMANDS,
    *ARENA_DICE_COMMANDS, *ARENA_CANARY_COMMANDS,
    *ARENA_CARNIVAL_COMMANDS,
    *ARENA_GUILD_COMMANDS, *ARENA_MOTION_COMMANDS,
    *ARENA_SAGA_COMMANDS, *ARENA_SEASONAL_COMMANDS,
    *ARENA_FLOOR_COMMANDS,
    *DESIGN_COMMANDS,
    # browser fleet: stateful parallel runs + instant stop stay
    # one-message-per-command; a stack must never queue behind or
    # auto-advance a fleet run
    *FLEET_COMMANDS,
    "game", "npc", "charagent", "dm", "predict",
    "quit", "forget", "restart", "deploy", "update", "pull",
    "provision", "models",
})

#: The exact owner-grant denial :func:`handle_control` returns. The stack
#: runner compares against it so a denied step stops the stack instead of
#: being mistaken for a normal step reply.
STACK_DENIAL_REPLY = "that one's just for the owner."


def _split_stack_lines(text: str) -> list[str]:
    """Split ``text`` on newlines that are NOT inside a protected span.

    Protected spans: fenced code blocks (``` / ~~~ runs of 3+, opened
    mid-line or at line start), double-quoted strings, single-quoted
    strings (a quote only opens after start/whitespace/``=(:,[{`` so
    ``don't``/``it's`` apostrophes never open one), and inline `code`
    spans. Newlines inside any of them are argument text, never command
    boundaries. Unbalanced spans swallow the rest of the message — the
    safe fallback, since the whole message then parses as one command.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    segments: list[str] = []
    cur: list[str] = []
    fence: str | None = None      # "`" or "~" while inside a fence
    quote: str | None = None      # '"' or "'" while inside quotes
    inline = False                # inside a `...` / ``...`` span
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if fence is not None:
            if ch == fence:
                j = i
                while j < n and text[j] == ch:
                    j += 1
                if j - i >= 3:
                    cur.append(text[i:j])
                    i = j
                    fence = None
                    continue
            cur.append(ch)
            i += 1
            continue
        if quote is not None:
            if ch == "\\" and quote == '"' and i + 1 < n:
                cur.append(text[i:i + 2])
                i += 2
                continue
            if ch == quote:
                if quote == "'":
                    nxt = text[i + 1] if i + 1 < n else ""
                    if nxt and nxt.isalnum():
                        # Apostrophe inside a quoted word, not a closer.
                        cur.append(ch)
                        i += 1
                        continue
                cur.append(ch)
                quote = None
                i += 1
                continue
            cur.append(ch)
            i += 1
            continue
        if inline:
            if ch == "`":
                cur.append(ch)
                inline = False
                i += 1
                continue
            cur.append(ch)
            i += 1
            continue
        # Normal text.
        if ch in ("`", "~"):
            j = i
            while j < n and text[j] == ch:
                j += 1
            run = j - i
            if run >= 3:
                fence = ch
                cur.append(text[i:j])
                i = j
                continue
            if ch == "`":
                inline = True
                cur.append(text[i:j])
                i = j
                continue
            cur.append(text[i:j])
            i = j
            continue
        if ch == '"':
            quote = '"'
            cur.append(ch)
            i += 1
            continue
        if ch == "'":
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < n else ""
            if ((prev == "" or prev.isspace() or prev in "=(:,[{")
                    and nxt and not nxt.isspace()):
                quote = "'"
                cur.append(ch)
                i += 1
                continue
            cur.append(ch)
            i += 1
            continue
        if ch == "\n":
            segments.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    segments.append("".join(cur))
    return [s.strip() for s in segments if s.strip()]


def split_command_stack(text: str) -> list[str] | None:
    """Split a stacked message into its commands, or None when it is not one.

    A message is a stack iff it has 2+ non-blank lines (after removing
    newlines inside fenced blocks / quoted strings / inline code) AND
    every line parses as a known command via :func:`parse_control`.
    Anything else returns None and the caller keeps the existing
    single-command path — so multi-line single commands (``/exec`` code,
    a ``/say`` whose second line is prose) never change behavior.

    ``;`` and ``&&`` are deliberately NOT separators: they are live
    syntax inside /route, /overview (``;;``), /exec, /py, URLs and
    quoted args. The newline syntax is the one split that cannot
    misfire on any of those.
    """
    if text is None:
        return None
    if not isinstance(text, str):
        raise TypeError(
            f"split_command_stack expects str, got {type(text).__name__}")
    parts = _split_stack_lines(text)
    if len(parts) < 2:
        return None
    for part in parts:
        cmd = parse_control(part)
        if cmd is None or cmd.kind == "error":
            return None
    return parts


_PREV_RE = re.compile(r"\{prev(?::(\d+))?\}")
_PREV_ESCAPE = "\x00STACK-PREV\x00"


def expand_prev_placeholders(segment: str, outputs: list[str]) -> str:
    """Expand ``{prev}`` / ``{prev:N}`` in a stack segment.

    ``{prev}`` → the previous step's output; ``{prev:N}`` → step N's
    output (1-based). Out-of-range references and ``{prev}`` in step 1
    stay literal — silently emptying them would corrupt the command.
    ``{{prev}}`` is the escape for a literal ``{prev}``. Expansions are
    truncated to :data:`PREV_PLACEHOLDER_MAX_CHARS` so one long output
    cannot blow up the next step's argument.
    """
    def _repl(m: re.Match) -> str:
        if m.group(1) is not None:
            idx = int(m.group(1)) - 1
            if idx < 0 or idx >= len(outputs):
                return m.group(0)
            src = outputs[idx]
        else:
            if not outputs:
                return m.group(0)
            src = outputs[-1]
        if PREV_PLACEHOLDER_MAX_CHARS and len(src) > PREV_PLACEHOLDER_MAX_CHARS:
            # Spec §6.1: truncation is always noted WITH a count.
            src = (src[:PREV_PLACEHOLDER_MAX_CHARS]
                   + f"… (truncated, {len(src) - PREV_PLACEHOLDER_MAX_CHARS} more chars)")
        return src

    seg = segment.replace("{{prev}}", _PREV_ESCAPE)
    seg = _PREV_RE.sub(_repl, seg)
    return seg.replace(_PREV_ESCAPE, "{prev}")


def stack_header(index: int, total: int, kind: str) -> str:
    """One step's header in a combined stack reply: ``── 1/3 /status ──``."""
    return f"── {index}/{total} /{kind} ──"


def help_text() -> str:
    """The catalog — plus any command registered after the text was written.

    The games registry grows (poker was a late addition) and the static help
    drifted from CONTROL_COMMANDS; rather than chase every line, coverage is
    closed here — every registered command is guaranteed to appear.
    """
    text = _HELP_TEXT
    missing = sorted(kind for kind in CONTROL_COMMANDS if f"/{kind}" not in text)
    if missing:
        text += "\n  /" + " /".join(missing) + "   (newer games — /list has the full detail)"
    return text


#: Section keyword → emoji for the styled help menu.
_HELP_SECTION_EMOJI: list[tuple[str, str]] = [
    ("control commands", "🎛️"),
    ("search", "🔍"),
    ("bookforge", "📚"),
    ("wisdom", "🧠"),
    ("decode", "🔐"),
    ("crypto", "🔐"),
    ("speaks first", "📣"),
    ("proactive", "📣"),
    ("features", "🏟️"),
    ("arena", "🏟️"),
    ("trial", "🧪"),
    ("expansion", "🎮"),
    ("game", "🎮"),
    ("voice", "🎙️"),
    ("screen", "🎙️"),
    ("tools", "🧰"),
    ("network", "🌐"),
    ("proxy", "🌐"),
    ("osint", "🌐"),
    ("automation", "🌐"),
]


def _help_section_emoji(title: str) -> str:
    low = (title or "").lower()
    for keyword, emoji in _HELP_SECTION_EMOJI:
        if keyword in low:
            return emoji
    return "📌"


def help_menu(platform: str = "telegram") -> str:
    """The help catalog rendered as a styled, scannable menu.

    ONE declared structure (:func:`menu_sections` — the registry
    itself, so command coverage can never drift) rendered through
    the shared typography layer for every platform (2026-11-06
    menu unification): WhatsApp gets its XMD frame
    (:func:`whatsapp_menu`), every other platform the layer's
    ``menu``-class Card render — the same sections, order and
    titles, adapted by the layer to the surface's markup
    discipline (HTML on Telegram, plain where the surface is
    plain), stamp included. Before this, the Telegram menu was
    parsed by hand out of a hand-kept text and rendered by a
    separate style path — two structures, two systems. Never
    raises.
    """
    try:
        if str(platform or "").strip().lower() in ("whatsapp", "wa"):
            # WhatsApp gets its OWN frame (owner rule) over the
            # SAME declared sections — text-first, no
            # inline-button assumptions.
            return whatsapp_menu()
        from .typography import Card, render_card

        card = Card("menu", title="Devon — command menu", icon="✨")
        card.line("you don't need to memorize these — just say "
                  "what you want in plain words.")
        for emoji, title, items in menu_sections(platform):
            if not items:
                continue
            card.block_lines(
                [f"{cmd} — {desc}" if desc else cmd
                 for cmd, desc in items],
                title=f"{emoji} {title}")
        card.note("say it in plain words, or tap a command — "
                  "/help <command> for detail")
        return render_card(card, platform=platform).text
    except Exception as exc:  # noqa: BLE001
        record_failure('control.help_menu', exc)
        return help_text()


#: THE menu's declared section order + short titles: (LIST_GROUPS
#: name, display title). Commands still come from LIST_GROUPS at
#: render time — this table only sets the order and the short
#: titles, and it is canonical for EVERY platform's catalog menu
#: (2026-11-06 menu unification: it began as the WhatsApp menu's
#: curation; the Telegram menu rendered a different structure from
#: a hand-kept text, which is how the two menus drifted into
#: different systems). An entry naming a group that no longer
#: exists is skipped; LIST_GROUPS entries missing here are
#: appended at the end in registry order, so the menu can never
#: drift from the registry.
_MENU_SECTION_ORDER: list[tuple[str, str]] = [
    ("voice & vision", "voice & vision"),
    ("media system — music · playback · video · podcast", "media"),
    ("search & research", "search"),
    ("wisdom keeper — corpus · history · practice", "wisdom"),
    ("games — 48, DM + group, start them directly", "games"),
    ("memory & thinking", "memory"),
    ("building for real — code & missions", "build"),
    ("tools & automation", "tools"),
    ("her day — state & control", "control"),
    ("discovery", "discovery"),
]


def menu_sections(
        platform: str = "",
) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """THE declared catalog-menu structure — one section list for
    every platform (2026-11-06 menu unification).

    Sections come from the registry at call time (LIST_GROUPS,
    one-liners from LIST_ONELINERS / COMMAND_DETAILS), ordered and
    titled by :data:`_MENU_SECTION_ORDER`, so coverage can never
    drift from what the system actually runs. Platform differences
    are declared HERE, once, and are platform-truth only:

    * WhatsApp leads with its plain-words group section (those
      capabilities exist only on the WhatsApp bridge) and omits
      :data:`WHATSAPP_UNSUPPORTED_KINDS` — kinds that surface
      cannot execute at all.
    * Every other platform renders the full registry set.

    A trailing "more" section catches any command ``help_text()``
    knows that no section claimed. Returns
    ``[(emoji, title, [(command, description), ...]), ...]``.
    Renderers (the Telegram Card render, the WhatsApp XMD frame)
    consume this one structure — a menu's sections, order and
    titles are the same on every platform by construction.
    """
    on_wa = str(platform or "").strip().lower() in ("whatsapp", "wa")
    sections: list[tuple[str, str, list[tuple[str, str]]]] = []
    if on_wa:
        from . import whatsapp as _wa  # local: never at module load
        sections.append((
            "💬", "groups — in plain words",
            [(f'"{say}"', what)
             for _, say, what in _wa.GROUP_CAPABILITIES],
        ))
    by_name = dict(LIST_GROUPS)
    ordered = [g for g, _ in _MENU_SECTION_ORDER if g in by_name]
    ordered += [g for g, _ in LIST_GROUPS if g not in ordered]
    titles = dict(_MENU_SECTION_ORDER)
    for group in ordered:
        title = titles.get(group, group)
        emoji = _GROUP_EMOJI.get(group, "📌")
        items: list[tuple[str, str]] = []
        for kind in by_name[group]:
            if kind not in CONTROL_COMMANDS:
                continue
            if on_wa and kind in WHATSAPP_UNSUPPORTED_KINDS:
                # Not on this surface at all: WhatsApp cannot
                # execute it (no per-person mute — see the
                # constant). Absent from the menu, and from the
                # coverage sweep below.
                continue
            one = LIST_ONELINERS.get(
                kind, COMMAND_DETAILS.get(kind, {}).get("what", ""))
            items.append(("/" + kind, one))
        sections.append((emoji, title, items))
    # coverage: every command help_text() knows must appear somewhere
    shown = {cmd for _, _, items in sections for cmd, _ in items}
    missing = sorted(
        kind for kind in CONTROL_COMMANDS
        if not (on_wa and kind in WHATSAPP_UNSUPPORTED_KINDS)
        and f"/{kind}" not in shown and f"/{kind}" in help_text())
    if missing:
        sections.append((
            "🧩", "more",
            [("/" + kind,
              LIST_ONELINERS.get(
                  kind,
                  COMMAND_DETAILS.get(kind, {}).get("what", "")))
             for kind in missing],
        ))
    return sections


# ── the live bot-DM menu session (2026-11-06 menufix) ─────────────
#
# The bot-DM menu is ONE live message: the home index, category
# pages and page turns all render from the canonical
# :func:`menu_sections` structure and ride the live-session
# machinery (declared ``session="menu"``), so a tap EDITS the menu
# message instead of posting the catalog as a new raw text wall.
# Callbacks stay inside the list grammar — ``list <section>
# [page]`` — which the control parser and the gated surface's
# callback allowlist already speak.

#: Rendered-page budget for one menu page, with headroom under
#: Telegram's 4096-char message cap for the funnel's stamp/framing.
#: Registered cap (slice 25); 0 = no page split (one page carries
#: the whole menu — the owner's explicit opt-in past the platform
#: message cap).
MENU_SESSION_PAGE_MAX = register_cap(
    "NM_SOCIAL_CONTROL_MENU_SESSION_PAGE_MAX", 3200, area="social",
    what="most chars on one rendered menu page (0 = no page split)",
    protective=True,
)


def _menu_section_key(title: str) -> str:
    """The one-word callback token naming a menu section (the
    title's first word — ``voice`` for "voice & vision").

    One collision is disambiguated by name: WhatsApp's leading
    "groups — in plain words" section and the registry's
    "groups & communities" both keyed ``groups``, so the
    communities button's tap resolved to the plain-words page
    (first key match wins in :func:`_menu_session_index`) — a
    button that could not open the category it labels. The
    plain-words section keys ``plainwords``; ``groups`` names
    groups & communities on every platform, typed or tapped."""
    if (title or "").strip().lower() == "groups — in plain words":
        return "plainwords"
    words = (title or "").strip().lower().split()
    return words[0] if words else ""


def _menu_button_label(title: str) -> str:
    """The button label for a menu section: the section's name
    only — the " — description" tail stays in the menu body,
    where it belongs. A full title clips mid-word on the
    half-width grid buttons (owner screenshot 2026-11-15:
    "font library — her stocked typ")."""
    return (title or "").split(" — ", 1)[0].strip()


def _menu_session_sections(
        platform: str, public_only: bool,
) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """The canonical sections for a session render, public-filtered
    on the gated surface exactly as :func:`list_catalog` filters."""
    out = []
    for emoji, title, items in menu_sections(platform):
        if public_only:
            items = [it for it in items
                     if it[0].lstrip("/") in PUBLIC_COMMANDS]
        if items:
            out.append((emoji, title, list(items)))
    return out


def _menu_session_index(topic: str, sections) -> int | None:
    """Which section ``topic`` names — the same topic matching
    :func:`list_catalog` applies (aliases, group-name substrings,
    member commands), then section-title / callback-token matches.
    ``None`` when it names nothing (the caller falls back to the
    catalog text path, whose "no group" reply stays the answer)."""
    t = (topic or "").strip().lstrip("/").lower()
    if not t:
        return 0
    want = _LIST_GROUP_ALIASES.get(t, t)
    title_of = dict(_MENU_SECTION_ORDER)
    # Priority matters: a token can be a member command of one group
    # AND the name of another ("memory" is a game kind and a whole
    # section). Exact beats loose — alias-target groups first, then
    # section title / callback token, then list_catalog's loose
    # matching (group-name substring or member command).
    exact = {title_of.get(group, group)
             for group, _kinds in LIST_GROUPS if group.lower() == want}
    for i, (_emoji, title, _items) in enumerate(sections):
        if title in exact:
            return i
    for i, (_emoji, title, _items) in enumerate(sections):
        if t == title.lower() or t == _menu_section_key(title):
            return i
    titles = {
        title_of.get(group, group)
        for group, kinds in LIST_GROUPS
        if t in group.lower().replace(" — ", " ") or group.lower() == want
        or any(t == k for k in kinds)
    }
    for i, (_emoji, title, _items) in enumerate(sections):
        if title in titles:
            return i
    return None


#: Framing the card render adds around a page's command lines
#: (title, note, stamp, blank lines) plus HTML-escape expansion.
#: The page budget is a RENDERED-page budget, so paging reserves
#: this much of it — measuring raw lines alone let pages render
#: past the budget (wave-53 campaign: 3,772/4,032 chars against
#: the 3,200 budget as descriptions grew escapable markup).
_MENU_PAGE_FRAMING_RESERVE = 700


def _menu_session_pages(items, page_max: int | None = None,
                        ) -> list[list[tuple[str, str]]]:
    """Split one section's items into pages under the rendered-size
    budget (lines are ``/cmd — desc`` exactly as the menu renders,
    HTML-escaped, with the card framing reserved). ``page_max``
    overrides the text-page budget — a media-headed menu's pages
    edit a photo CAPTION, whose cap (Telegram/WhatsApp 1024) is
    far under the text cap, so its pages must be caption-sized
    or every category tap is a doomed caption edit that strands
    the photo and posts a second message."""
    from .style import escape as _escape

    cap = MENU_SESSION_PAGE_MAX if page_max is None else page_max
    reserve = (_MENU_PAGE_FRAMING_RESERVE if page_max is None
               else min(_MENU_PAGE_FRAMING_RESERVE,
                        max(260, cap // 3)))
    budget = max(1, cap - reserve) if cap else 0
    pages: list = []
    current: list = []
    size = 0
    for item in items:
        line_len = (len(_escape(item[0]))
                    + (len(_escape(item[1])) + 3 if item[1] else 0) + 1)
        if current and budget and size + line_len > budget:
            pages.append(current)
            current, size = [], 0
        current.append(item)
        size += line_len
    if current or not pages:
        pages.append(current)
    return pages


def _pack_menu_rows(singles: list, per_row: int = 2) -> list:
    """Pack single category buttons into grid rows (owner order
    2026-11-07: the menu is a GRID — categories sit side by side,
    never one stretched full-width line each). Order is preserved
    row-major, so the walk the buttons describe is unchanged."""
    return [list(singles[i:i + per_row])
            for i in range(0, len(singles), per_row)]


#: The home menu's intent clusters (presentation Phase 2,
#: 2026-11-11): the flat category index grouped the way a reader
#: thinks — talk, play, know, run — each cluster its own titled
#: block in the composed home, a divider rule between clusters
#: in the flat render, its own box in the WhatsApp frame.
#: Membership is by section-title prefix; the LAST cluster is
#: the catch-all, so a future section is composed into the menu,
#: never dropped from it.
_MENU_CLUSTERS: list[tuple[str, tuple[str, ...]]] = [
    ("💬 talk to me", ("groups — in plain words", "voice", "memory")),
    ("🎮 play", ("media", "games", "anime", "fun", "makers")),
    ("🔍 know", ("search", "wisdom", "discovery")),
    ("⚙️ run", ()),
]


def _menu_clusters(
        sections: list,
) -> list[tuple[str, list]]:
    """Group menu sections into the home's intent clusters,
    preserving registry order inside each cluster. Every section
    lands in exactly one cluster — the catch-all takes whatever
    no prefix claimed — and empty clusters are omitted."""
    claimed: list[list] = [[] for _ in _MENU_CLUSTERS]
    for section in sections:
        title = section[1]
        for i, (_ct, prefixes) in enumerate(_MENU_CLUSTERS):
            if prefixes and any(
                    title.startswith(p) for p in prefixes):
                claimed[i].append(section)
                break
        else:
            claimed[-1].append(section)
    return [(ct, secs) for (ct, _p), secs
            in zip(_MENU_CLUSTERS, claimed, strict=True) if secs]


def _menu_masthead_lines(sections: list, *,
                         public_only: bool) -> list[str]:
    """The composed home's masthead: the live fields the XMD
    fallback header has always carried (daypart greeting, owner,
    status, command total, mode), computed from the same section
    data the menu renders — honest fields only, the rule
    :func:`whatsapp_menu` states for its own header. The public
    form omits the owner field and names its own mode."""
    total = sum(1 for _e, _t, items in sections
                for command, _d in items
                if command.startswith("/"))
    from .design import surface_number as _number
    lines = [f"👋 {_whatsapp_daypart()} — here's what I can do"]
    if not public_only:
        lines.append("👑 owner: peacethefirst")
    lines.append("⚡ status: Online")
    lines.append(f"📚 total commands: {_number('help', total)}")
    lines.append("🔐 mode: public" if public_only
                 else "🔐 mode: owner-gated")
    return lines


#: Chars the send funnel adds after the render (dialect
#: conversion re-escapes ``&`` in section titles, wraps
#: ``/help <command>`` in code tags, stamp/frame) — measured
#: +50 on the public home (wave 72: 1001 rendered, 1051 at the
#: media verb, over Telegram's 1024 caption cap, so the picture
#: head silently bailed to a text send). A caption-bound render
#: reserves this much under the cap.
_MENU_CAPTION_FUNNEL_RESERVE = 160


def menu_caption_budget(platform: str) -> int | None:
    """Rendered-char budget for a menu render that must ride a
    media caption on ``platform`` (cap minus funnel reserve),
    or None when the surface declares no caption cap."""
    try:
        from .platform_limits import for_platform

        cap = int(for_platform(platform).max_caption or 0)
    except Exception:  # noqa: BLE001 - unknown surface: no budget
        return None
    if cap <= 0:
        return None
    return max(1, cap - _MENU_CAPTION_FUNNEL_RESERVE)


def _menu_home_card(sections: list, *, public_only: bool,
                    compact: int = 0):
    """The ONE composed session home (presentation Phase 2): a
    masthead of live fields, the plain-words line, then the
    categories clustered by intent — a titled block per cluster,
    a divider rule between clusters — over the session note.
    Both platform renders and the text form compose THIS card;
    only the rendering differs.

    ``compact`` rungs compose the SAME home caption-sized for a
    media-headed send (the home rides the banner photo's
    caption, cap 1024 — the full card outgrew it as the catalog
    grew, and the head bailed to text): 1 joins each cluster's
    categories into one wrapped line and drops dividers/the
    plain-words line; 2 also drops counts and trims the masthead
    to greeting + command total; 3 keeps masthead + note only — the category
    BUTTONS carry the index, so no category is ever lost, only
    its duplicate body line."""
    from .design import surface_name as _name
    from .design import surface_number as _number
    from .typography import DIVIDER, Card

    card = Card("menu", title="Devon — command menu", icon="✨")
    masthead = _menu_masthead_lines(
        sections, public_only=public_only)
    if compact >= 2:
        masthead = [line for line in masthead
                    if "total commands" in line
                    or line.startswith("👋")]
    for masthead_line in masthead:
        card.line(masthead_line)
    if not compact:
        card.line("you don't need to memorize these — just say "
                  "what you want in plain words.")
    if compact < 3:
        for ci, (cluster_title, members) in enumerate(
                _menu_clusters(sections)):
            if compact:
                if compact >= 2:
                    joined = " · ".join(
                        f"{emoji} {title}"
                        for emoji, title, _items in members)
                else:
                    joined = " · ".join(
                        f"{emoji} {_name('help', title)} "
                        f"({_number('help', len(items))})"
                        for emoji, title, items in members)
                # Plain line, not a titled block: the funnel's
                # dialect conversion double-escapes & in compact
                # titles and mangles the </b> of a block title.
                joined = joined.replace(" & ", " and ")
                card.line(f"{cluster_title}: {joined}")
                continue
            if ci:
                card.block_lines([DIVIDER])
            card.block_lines(
                [f"{emoji} {_name('help', title)} — "
                 f"{_number('help', len(items))} commands"
                 for emoji, title, items in members],
                title=cluster_title)
    card.note("tap a category — every page lives in this one "
              "message · /help <command> for the full page on "
              "one command")
    return card


def _render_menu_card(card, platform: str):
    """The session menu's ONE render decision: WhatsApp takes
    the XMD frame (:func:`render_card_framed` with the menu's
    row rhythm — ``✫✧│`` down the sections, ``✫`` down the
    masthead), every other platform the flat Card render. Same
    card, same stamp resolution; only the framing differs."""
    from .typography import render_card, render_card_framed

    if str(platform or "").strip().lower() in ("whatsapp", "wa"):
        return render_card_framed(card, row_marker="✫✧│",
                                  head_marker="✫")
    return render_card(card, platform=platform)


#: Sentinel shielding command-name underscores from the plain
#: dialect's italic pairing during menu_home_text's render
#: (restored byte-exact after; never reaches a surface).
_MENU_UNDERSCORE_SENTINEL = "\ue000"


def menu_home_text(platform: str = "telegram", *,
                   public_only: bool = False) -> str:
    """The designed menu as TEXT, for surfaces that take text
    only (the /start and bare-/menu fallback where the live
    session cannot serve): the same masthead + intent clusters +
    divider grammar the session home composes, with each
    section's commands named in a compact row under its section
    head — a text surface has no category pages to tap into, so
    the index form would strand the reader, and the spelled-out
    catalog would wall it (descriptions live in /help, as they
    always have). Sections and filtering are the session's own
    (:func:`_menu_session_sections`), so the text menu can never
    drift from the live one. The text form renders in the plain
    dialect — markup-free by design (the public-menu contract):
    the markup forms live in the session render, never here."""
    from .typography import DIVIDER, Card, render_card

    sections = _menu_session_sections(platform, public_only)
    card = Card("menu", title="Devon — command menu", icon="✨")
    for masthead_line in _menu_masthead_lines(
            sections, public_only=public_only):
        card.line(masthead_line)
    for ci, (_cluster_title, members) in enumerate(
            _menu_clusters(sections)):
        if ci:
            card.block_lines([DIVIDER])
        for emoji, title, items in members:
            card.block_lines(
                [" ".join(
                    cmd.replace("_", _MENU_UNDERSCORE_SENTINEL)
                    for cmd, _desc in items)],
                title=f"{emoji} {title}")
    card.note("tap a button below to run it · /help for what "
              "each one does")
    # Wave 28 root fix: the plain dialect reads paired
    # underscores as italic markers, so underscore commands
    # (/arena_home, /arena_board_join, /two_truths …)
    # rendered with the underscores eaten — names that do not
    # parse.  Command names are literal text, never prose
    # markup: shield their underscores behind a sentinel for
    # the render and restore them byte-exact afterwards.
    rendered = render_card(card, platform="plain").text
    return rendered.replace(_MENU_UNDERSCORE_SENTINEL, "_")


def menu_session_render(topic: str = "", page: int = 1, *,
                        platform: str = "",
                        public_only: bool = False,
                        home: bool = False,
                        continuation: bool = False,
                        media: dict | None = None,
                        caption_bound: bool = False):
    """Render one page of the live bot-DM menu — an ActionableMessage
    declaring ``session="menu"`` — or ``None`` when ``topic`` names
    no section (the caller then answers with the catalog text path).

    ``home=True`` renders the section index (every section + its
    command count), composed as the designed home (presentation
    Phase 2): a masthead of live fields over intent-clustered
    category blocks — :func:`_menu_home_card` — framed in the
    XMD grammar on WhatsApp, flat on every other platform
    (:func:`_render_menu_card`). Otherwise the render is one page of one section;
    pages walk the WHOLE catalog linearly (Next on a section's last
    page opens the next section), so the old "All commands" dump is
    a page walk inside this one message — never a second message,
    never a raw slash-list wall. Content comes only from
    :func:`menu_sections`; buttons only from the list grammar.
    ``continuation`` marks tap/topic renders, which edit the live
    menu message in place; the home opener posts it.
    """
    from .tgbot_buttons import actionable
    from .typography import Card

    sections = _menu_session_sections(platform, public_only)
    if not sections:
        return None
    nav = [[(f"{emoji} {_menu_button_label(title)}",
              f"list {_menu_section_key(title)}")]
           for emoji, title, _items in sections]
    if home:
        card = _menu_home_card(sections, public_only=public_only)
        if media is not None:
            # The home rides the banner's caption: compose it
            # caption-sized (compact rungs) instead of letting
            # the send funnel discover the overflow and drop
            # the picture for a text send.
            budget = menu_caption_budget(platform)
            if budget is not None:
                for rung in (1, 2, 3):
                    if len(_render_menu_card(
                            card, platform).text) <= budget:
                        break
                    card = _menu_home_card(
                        sections, public_only=public_only,
                        compact=rung)
        singles = [row[0] for row in nav]
        if not public_only:
            # Parity with the personal category menu's Power row (an
            # owner-surface affordance; never on the gated bot).
            for i, (_e, title, _i) in enumerate(sections):
                if _menu_section_key(title) == "games":
                    singles.insert(i + 1, ("⚡ Power", "power status"))
                    break
        buttons = _pack_menu_rows(singles)
        buttons.append([("📋 All commands",
                         f"list {_menu_section_key(sections[0][1])}")])
        return actionable(_render_menu_card(card, platform).text,
                          buttons, session="menu",
                          session_edit=continuation,
                          media=media)
    idx = _menu_session_index(topic, sections)
    if idx is None:
        return None
    # A caption-bound session (its live message is the photo
    # head) pages at caption size; a text session keeps the
    # text-page budget.
    page_max = (menu_caption_budget(platform)
                if caption_bound else None)
    per_section = [_menu_session_pages(items, page_max=page_max)
                   for _e, _t, items in sections]
    flat = [(si, pi) for si, pages in enumerate(per_section)
            for pi in range(len(pages))]
    page = min(max(1, int(page or 1)), len(per_section[idx]))
    pos = flat.index((idx, page - 1))
    emoji, title, _items = sections[idx]
    card = Card("menu", title=title, icon=emoji)
    card.block_lines(
        [f"{cmd} — {desc}" if desc else cmd
         for cmd, desc in per_section[idx][page - 1]])
    card.note(f"page {pos + 1} of {len(flat)} · "
              "/help <command> for the full page on one command")
    buttons: list = []
    turn: list = []
    if pos > 0:
        psi, ppi = flat[pos - 1]
        turn.append(("◀ Prev",
                     f"list {_menu_section_key(sections[psi][1])} "
                     f"{ppi + 1}"))
    if pos < len(flat) - 1:
        nsi, npi = flat[pos + 1]
        turn.append(("Next ▶",
                     f"list {_menu_section_key(sections[nsi][1])} "
                     f"{npi + 1}"))
    if turn:
        buttons.append(turn)
    buttons.append([("⌂ Menu home", "list home")])
    buttons.extend(_pack_menu_rows([row[0] for row in nav]))
    return actionable(_render_menu_card(card, platform).text,
                      buttons, session="menu", session_edit=True)


def _whatsapp_sections() -> list[tuple[str, str, list[tuple[str, str]]]]:
    """The WhatsApp menu's sections — :func:`menu_sections` for
    the WhatsApp surface (kept as the menu builder's own name)."""
    return menu_sections("whatsapp")


def _whatsapp_find_section(sections: list, page: str) -> int | None:
    """Index of the section ``page`` names (number, title, registry name,
    or /list alias). None when it names nothing."""
    key = (page or "").strip().lower()
    if not key or key == "0":
        return None
    if key.isdigit():
        idx = int(key) - 1
        return idx if 0 <= idx < len(sections) else None
    for i, (_, title, _) in enumerate(sections):
        if key in title.lower():
            return i
    registry_name = _LIST_GROUP_ALIASES.get(key)
    if registry_name:
        want = dict(_MENU_SECTION_ORDER).get(registry_name, registry_name)
        for i, (_, title, _) in enumerate(sections):
            if title == want:
                return i
    return None


def _whatsapp_daypart() -> str:
    """The time-aware daypart word for the menu header ("good
    morning" …).  A greeting, never a name: the menu surface does
    not know the requester's display name, so it does not invent
    one.  Never raises."""
    try:
        from datetime import datetime
        hour = datetime.now().hour
        if 5 <= hour < 12:
            return "good morning"
        if 12 <= hour < 17:
            return "good afternoon"
        if 17 <= hour < 22:
            return "good evening"
        return "up late"
    except Exception as exc:  # noqa: BLE001
        record_failure('control._whatsapp_daypart', exc)
        return "hello"


def _whatsapp_greeting() -> str:
    """Time-aware menu header. Never raises."""
    try:
        return (f"✨ *Devon — {_whatsapp_daypart()}* · "
                "here's what I can do")
    except Exception as exc:  # noqa: BLE001
        record_failure('control._whatsapp_greeting', exc)
        return "✨ *Devon — command menu*"


#: Widest description chars per command row in the WhatsApp menu.
#: The one-liners run long (median 60, p90 202, worst 1,294 chars),
#: and the full menu is ONE WhatsApp message under the real 65,536-char
#: protocol cap. A fixed width only postpones the cap failure: at
#: width 80 the catalog's growth to 1,020 WhatsApp-visible commands
#: rendered 82,469 chars, over by 16,933. So the full menu renders
#: at the widest width at or under this ceiling that actually fits
#: the cap (binary-searched at render time — descriptions shrink
#: gracefully as the catalog grows, commands are never dropped,
#: and a single-section page keeps the full width). The full text
#: still lives in /help <command>, and the Telegram menu (paged by
#: design) keeps its full descriptions — the trim is WhatsApp-only,
#: where the single-message cap is real.
WHATSAPP_MENU_DESC_WIDTH = 80


def _whatsapp_menu_desc(desc: str,
                        width: int = WHATSAPP_MENU_DESC_WIDTH) -> str:
    """One menu description, cut word-aware at ``width`` with an
    ellipsis. Short descs pass through untouched; the command
    token itself is never cut (it rides before the " — ", outside
    this helper). ``width <= 0`` drops the description entirely —
    the last rung before the gateway would have to chunk."""
    if width <= 0:
        return ""
    text = (desc or "").strip()
    if len(text) <= width:
        return text
    head = text[:width]
    cut = head.rsplit(" ", 1)[0].strip()
    if len(cut) < width // 2:
        cut = head.strip()
    return cut + "…"


def whatsapp_menu(page: str = "") -> str:
    """WhatsApp-native command menu — the XMD frame over the real
    catalog (owner order 2026-11-05: "one Whatsapp bot menu like
    that" — the boxed FEI XMD format, Devon's own content).

    Still data-driven, never a pasted copy of the Telegram menu:
    the first section comes from the WhatsApp adapter's
    GROUP_CAPABILITIES table and every other section comes from
    the command registry (LIST_GROUPS / LIST_ONELINERS /
    COMMAND_DETAILS) via :func:`_whatsapp_sections`, so it can
    never drift from what the system actually runs — and the
    platform-impossible kinds are already absent there.  Only
    the presentation is the pasted format: a header box (name,
    greeting, owner, status, prefix, version, command total,
    mode), one boxed section per category, a powered-by footer.
    The header's total is counted from the rendered lines
    themselves; the version is the repo's own version metadata;
    the footer stamp resolves through the typography theme
    system (surface class ``menu`` — house defaults on this DM
    surface), never a hardcoded string here.  Section TITLES are
    small-capped as presentation; command strings are rendered
    byte-exact, always typable verbatim.

    Honest fields only: the prefix is the parser's real grammar
    (``/``); the greeting carries the daypart, not a name — this
    surface does not know the requester's display name, so it
    does not invent one; the total counts the WhatsApp-visible
    set actually shown, not the global registry.

    * ``page=""`` — the full menu, ONE message: the whole render
      sits under WhatsApp's 65,536-char protocol cap
      (platform_limits) because descriptions are truncated at the
      render layer at the widest width that fits the cap
      (:data:`WHATSAPP_MENU_DESC_WIDTH` is the ceiling), so no
      chunking applies on this surface and no command is dropped
      however large the catalog grows.
    * ``page="3"`` / ``page="voice"`` — just that section, same
      frame.

    Never raises: junk pages fall back to the full menu; total
    failure falls back to :func:`help_text`.
    """
    try:
        from .style import small_caps, xmd_frame_bottom, xmd_frame_line, xmd_frame_top
        from .typography import resolve_style
        sections = _whatsapp_sections()

        def _box(emoji: str, title: str,
                 items: list[tuple[str, str]],
                 width: int = WHATSAPP_MENU_DESC_WIDTH) -> list[str]:
            head = f"{emoji} {small_caps(title)}".strip()
            box = [xmd_frame_top(head)]
            for command, desc in items:
                trimmed = _whatsapp_menu_desc(desc, width)
                row = (f"{command} — {trimmed}"
                       if trimmed else command)
                box.append(xmd_frame_line(row, "✫✧│"))
            box.append(xmd_frame_bottom())
            return box

        def _stamped(lines: list[str]) -> list[str]:
            style = resolve_style(None, "menu")
            if style.stamp and style.stamp_text:
                lines += ["", f"_{style.stamp_text}_"]
            return lines

        idx = _whatsapp_find_section(sections, page)
        if idx is not None:
            emoji, title, items = sections[idx]
            lines = _box(emoji, title, items)
            lines += ["", "_/help for the full menu · "
                          "/help <command> for one command's "
                          "full page_"]
            return "\n".join(_stamped(lines)).rstrip()

        total = sum(1 for _, _, items in sections
                    for command, _ in items
                    if command.startswith("/"))
        try:
            from ...version import __version__ as _version
        except Exception:  # noqa: BLE001 - version line omits
            _version = ""
        fields = [
            ("👋", "hello",
             f"{_whatsapp_daypart()} — here's what I can do"),
            ("👑", "owner", "peacethefirst"),
            ("⚡", "status", "Online"),
            ("🔰", "prefix", "/"),
        ]
        if _version:
            fields.append(("📦", "version", _version))
        fields += [
            ("📚", "total commands", str(total)),
            ("🔐", "mode", "owner-gated"),
        ]
        def _render(width: int) -> str:
            lines = [xmd_frame_top(f"🤖 {small_caps('Devon')}")]
            for icon, label, value in fields:
                lines.append(xmd_frame_line(
                    f"{icon} {small_caps(label)}: {value}", "✫"))
            lines.append(xmd_frame_bottom())
            lines += ["", "_the text form of the menu — /menu opens "
                          "the tappable one where buttons live_"]
            for emoji, title, items in sections:
                lines.append("")
                lines += _box(emoji, title, items, width)
            lines += ["", "_say it in plain words, or use a command — "
                          "/help <command> gives one command's full page_"]
            return "\n".join(_stamped(lines)).rstrip()

        # Widest description width that fits ONE WhatsApp message.
        # Rendered length grows monotonically with width, so binary
        # search it; width 0 (commands only, nothing dropped) is
        # the floor — if even that outgrows the cap one day, the
        # complete menu still returns and the gateway chunks it,
        # rather than commands silently vanishing from the menu.
        from .platform_limits import for_platform
        cap = for_platform("whatsapp").max_text
        rendered = _render(WHATSAPP_MENU_DESC_WIDTH)
        if len(rendered) < cap:
            return rendered
        lo, hi = 0, WHATSAPP_MENU_DESC_WIDTH  # lo fits-or-floor, hi over
        best = _render(0)
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            candidate = _render(mid)
            if len(candidate) < cap:
                lo, best = mid, candidate
            else:
                hi = mid
        return best
    except Exception as exc:  # noqa: BLE001
        record_failure('control.whatsapp_menu', exc)
        return help_text()


# ── detailed help (wave 67) ─────────────────────────────────────────────────
#: Per-command detail: what it does, exact usage, a real example, and
#: related commands.  ``/help <command>`` in chat (and ``nm help <topic>``)
#: renders one of these; ``/help`` alone renders the catalog.
COMMAND_DETAILS: dict[str, dict[str, str]] = {
    "status": {"what": "her live state — platforms, model budget, active goals, loop cadence. /status errors opens the full failure ledger, paginated, with every error's site, time, type and full message.",
               "usage": "/status | /status errors [page]", "example": "/status errors 2",
               "related": "/platforms /benchmark"},
    "ping": {"what": "the life of this very message — when it arrived, when she took it in, when processing started, how long the reply took — plus her system condition.",
             "usage": "/ping", "example": "/ping",
             "related": "/status /platforms"},
    "plain": {"what": "compile plain words into a multi-tool plan receipt over the registry — candidate tools, filled parameters, ambiguity questions, unknowns named, secrets redacted; telegram/whatsapp parity hash in the reply. Plans only, never executes. Owner-only.",
              "usage": "/plain <words>", "example": "/plain search memory for tide charts then summarise",
              "related": "/registry /search"},
    "platforms": {"what": "which chat platforms are running in this session.",
                  "usage": "/platforms", "example": "/platforms",
                  "related": "/start /stop"},
    "start": {"what": "hot-start a chat platform without restarting the system.",
              "usage": "/start <platform>", "example": "/start telegram",
              "related": "/stop /platforms"},
    "stop": {"what": "hot-stop a chat platform (it keeps running data on disk). "
             "Bare /stop stops the platform this command arrived on; "
             "/stop all stops every running platform.",
             "usage": "/stop [platform|all]", "example": "/stop whatsapp",
             "related": "/start /platforms"},
    "mood": {"what": "set her mood — a label (happy, tired, playful, calm, …), or set "
                   "dimensions directly (0-100): affection, happiness, energy, "
                   "trust, jealousy, frustration, intimacy, distance, "
                   "insecurity, pride. 'reset' restores the persona's "
                   "baselines. Bare /mood shows the current state.",
             "usage": "/mood [label]  ·  /mood dim=NN [dim=NN …]  ·  /mood reset",
             "example": "/mood happy   ·   /mood energy=20 frustration=70",
             "related": "/stage"},
    "mode": {"what": "her autonomy level: off (asleep) | suggest (proposes, you approve) | auto (acts).",
             "usage": "/mode off|suggest|auto", "example": "/mode auto",
             "related": "/proposals /power /agent"},
    "agent": {"what": "her agent modes — a combinable set, per chat: adaptive (learns from outcomes and adjusts), autonomous (self-initiates work without being poked), planning (plans first, verifies each step, replans on failure). Bare /agent shows the chat's modes.",
              "usage": "/agent adaptive|autonomous|planning · /agent adaptive+planning · /agent +autonomous · /agent -planning · /agent status · /agent off · /agent tick",
              "example": "/agent adaptive+planning",
              "related": "/mode /mind"},
    "chatmode": {"what": "this chat's reply mode + per-chat feature toggles — the single entry point for group controls. Modes: normal (she answers everything) | games-only (silent for normal chat, game commands still work) | games-off (normal chat works, game commands refused honestly) | quiet (never messages first here, replies when addressed). Features: /chatmode feature <games|music|voice|images|proactive> <on|off> disables one feature in THIS chat only — Group A never affects Group B or DMs. Per-game: /chatmode feature games.<game> <on|off>. Turning games off while a game is live ends it honestly (scores kept). Voice off = text replies only, voice notes still transcribe. Owner-only; run it in the chat to set that chat. In games-only, ALL non-game messages are silenced — including voice notes (even after transcription). Game commands + in-game moves still work. /chatmode normal restores replies. /chatmode list shows every chat with custom settings.",
             "usage": "/chatmode [games-only|games-off|games-on|quiet|normal|status|list] [target]  ·  /chatmode feature <games|music|voice|images|proactive|games.<game>> <on|off> [target]  ·  a target is a chat name, a phone number, or a full key (platform:chat_id); no target = this chat",
             "example": "/chatmode games-off   ·   /chatmode feature music off   ·   /chatmode quiet   ·   /chatmode feature games.chess off   ·   /chatmode games-only Think Creativity   ·   /chatmode list",
             "related": "/status /game"},
    "registry": {"what": "Devon's own tool registry + capability policy, inspected like a body: bare /registry (or dashboard) shows modes (routine-confirm: scoped|allowlist|token|confirm|unlimited; nested-grant: inherit|none|all), usage, denials, health, confirmable tools and routine ticks; /registry audit shows recent denials with the explain command for each; /registry explain <tool> runs the exact gate stack dry (health, grant, policy rules, confirmable/biometric, routine exemption, oversight) and says WOULD ALLOW or WOULD DENY gate by gate without executing or consuming a token; /registry simulate <tool> routine simulates a scheduler firing under the routine mode (add a mode word to try another); /registry least <tool> gives the minimal grant; /registry routine shows the routine modes, allowlist and ticks. Every command in the reply is individually copyable. Read-only. Owner-only.",
             "usage": "/registry [dashboard|audit|routine|explain <tool>|simulate <tool> [routine] [scoped|allowlist|token|confirm|unlimited]|least <tool>]",
             "example": "/registry   ·   /registry explain __snapshot_prune_tick__   ·   /registry simulate __snapshot_prune_tick__ routine",
             "related": "/doctor /schedule /control"},
    "cognition": {"what": "Devon inspecting her own learning: failure clusters, calibrated confidence, abstention, self-improvement proposals — bare /cognition is the overview; failures, calibration, thresholds, trajectories, thinking <id>, abstention, lessons, proposals [approve <n>], weakness approve <id>. Owner-only.",
                  "usage": "/cognition [overview|failures|calibration|thresholds|trajectories|thinking <id>|abstention|lessons|proposals [approve <n>]|weakness approve <id>]",
                  "example": "/cognition failures",
                  "related": "/agency /autonomy /braineval /proposals"},
    "agency": {"what": "autonomy-that-acts: the initiative backlog, live views, composition readiness — /agency status shows what's running, waiting and queued, initiatives lists the active work, views shows now / last 24h / agenda, shift runs one agency worker shift now (background by default; knob agency_shift_mode = background|sync). Owner-only.",
               "usage": "/agency [status|initiatives|views|shift]",
               "example": "/agency status",
               "related": "/autonomy /cognition"},
    "autonomy": {"what": "the cognitive loop dial + heartbeat status: /autonomy status shows on/off and the loop interval, tick runs one loop tick now, on/off persists the dial for the next boot — turning it on also registers the cognitive, golden, health and braineval jobs. Owner-only.",
                 "usage": "/autonomy [status|tick|on|off]",
                 "example": "/autonomy status",
                 "related": "/agency /cognition"},
    "braineval": {"what": "brain capability evaluation feeding the improvement loop: status shows the run state, last renders the latest run, compare diffs two runs, run starts an evaluation (background by default; knob braineval_chat_run_mode = background|sync, rung knob braineval_rung, default chain). Owner-only.",
                  "usage": "/braineval [status|last|compare|run [rung]]",
                  "example": "/braineval status",
                  "related": "/cognition /autonomy"},
    "core": {"what": "config truth — what configuration is in effect and why: bare /core (or truth) lists every non-default key with its winning source (default, profile, toml, .env, env, override, stored kv override); /core explain <dotted.key> shows the winner and every shadowed layer under it; /core env classifies env keys mapped/direct/empty/ignored; /core audit validates settings, ignored env keys, and the CLI/chat command inventory. Secrets masked. Read-only. Owner-only.",
             "usage": "/core [truth|explain <dotted.key>|env|audit]",
             "example": "/core   ·   /core explain llm.provider   ·   /core audit",
             "related": "/registry /doctor /env /model"},
    "context": {"what": "the token-budgeted context assembly layer, inspected: bare /context (or budget) shows budget profiles and per-section allocations; /context preview assembles a sample context and reports tokens/dropped/truncated; /context waste, cache and compact analyse supplied text via the brain tool / CLI twins. Read-only. Owner-only.",
             "usage": "/context [budget|preview|waste|cache|compact]",
             "example": "/context   ·   /context preview",
             "related": "/core /memories /registry"},
    "organs": {"what": "meta self-description — the organ catalogue with honest wired/dormant/partial status and evidence entry points: bare /organs lists counts and the non-wired organs; /organs find <keyword> searches the catalogue; /organs verify checks every entry's file and symbols exist. Read-only. Owner-only.",
             "usage": "/organs [list|find <keyword>|verify]",
             "example": "/organs   ·   /organs find context   ·   /organs verify",
             "related": "/core /registry /doctor"},
    "doctor": {"what": "system health — the Telegram twin of nm doctor: registry (every command dispatched + documented), config (ignored keys must be 0), stores (chat-modes + style-overrides + database), adapters (running state + real error), providers (LLM chain keys present). Each check passes or fails with the real cause. /doctor sparks is the sparks exactly-once live-proof prep: replays the group triple (17 ready, bot ephemeral + userbot + replay), the DM double, the pending aggregate door and the WhatsApp leg on fake transports in an isolated store (no live traffic), reports a three-plane SIMULATION · LIVE-LEDGER · LIVE-PROOF OWED verdict, and inspects the real delivery-identity ledger read-only — one screenshot; live proof is still owed until a real tick shows one card per person. Owner-only.",
             "usage": "/doctor · /doctor sparks", "example": "/doctor sparks",
             "related": "/status /chatmode"},
    "museum": {"what": "the Museum as a browsable board over every system — ApkForge builds, library books/digests/sources, the Impossible reader's digested facts, characters and their learned state, TrendOps renders, downloaded files (wavs, downloaded music, archives), shelved files, saved artifacts (the /artifact store, on the artifacts shelf), your personal vault (view-once captures, saved statuses/stories, channel posts), the museum's own zips and unpacks — as cards (id/title/kind/shelf/path/sendable). Bare /museum opens the hall: every live shelf with its count, one button per shelf. /museum <shelf> opens that shelf's board — 8 cards a page, numbered, each with open/send buttons, Prev/Next, back to the hall; /museum open <n> shows one card whole; /museum page <n> turns the board; /museum send <n> sends the numbered card. /museum all [shelf] is the old flat census text. Read-only: the same census the brain's museum_census tool returns, on demand instead of volunteered. A failing shelf reports a named error and never kills the other shelves. An unknown shelf name is refused in words naming the shelves that hold cards. /museum send <id> delivers one sendable card back to this chat through the file-send path (exact id or unique prefix); exhibit-only cards — digests, sources, digested facts — are refused in words, never shipped as their store file. /museum search <words> finds a card by a human name, kind, or date — never only by a long id. /museum zip <id> packs a card into the museum store; /museum unzip <id> unpacks a zip card there. /museum attach <slug> <id> [note] makes the artifact a book's companion; /museum cite <slug> lists what a book cites. Plain words work: say \"show me the museum\" in owner DM (brain tool museum_census). Owner-only.",
             "usage": "/museum | /museum hall | /museum <shelf> | /museum shelf <name> | /museum open <n> | /museum page <n> | /museum send <n> | /museum send <id> | /museum all [shelf] | /museum search <words> | /museum zip <id> | /museum unzip <id> | /museum attach <slug> <id> [note] | /museum cite <slug> | /museum companions <slug>", "example": "/museum library-books   ·   /museum send library-book:<slug>   ·   /museum search golden-hour",
             "related": "/apk /books"},
    "analytics": {"what": "analytical queries + exports over the live store — the chat twin of `nm analytics` (audit R3-59): /analytics shows the backend + stats, /analytics tables lists every live table with row counts, /analytics query runs a read-only query (SELECT/WITH only, 100 rows shown), /analytics export writes a whole table or a query's rows to a file under <home>/exports/ and sends it back to this chat (CSV on any backend; Parquet needs DuckDB and refuses honestly on the SQLite passthrough, naming the backend — never a CSV with a .parquet name). A query export is capped at 1000 rows and says so when the cap bites. Read-only throughout — nothing here writes the store. Owner-only.",
             "usage": "/analytics | /analytics tables | /analytics query \"<select sql>\" | /analytics export <table> [csv|parquet] | /analytics export query \"<select sql>\" [csv|parquet]", "example": "/analytics   ·   /analytics tables   ·   /analytics query \"SELECT kind, COUNT(*) AS n FROM memories GROUP BY kind\"   ·   /analytics export memories   ·   /analytics export query \"SELECT * FROM memories\" parquet",
             "related": "/db /decisions"},
    "airports": {"what": "the airport→country table — the chat twin of `nm airports` (airport refresh 0bd2bd1f): /airports shows the loaded table (IATA codes, countries), the last refresh, and the next monthly run; /airports refresh runs one refresh tick now. A failed refresh reports the reason and leaves the old table in place. Owner-only.",
             "usage": "/airports | /airports status | /airports refresh", "example": "/airports   ·   /airports refresh",
             "related": "/trip /analytics"},
    "flight": {"what": "live flight tracking — where a flight is RIGHT NOW, from the open ADS-B feeds (OpenSky), never the schedule: /flight BA249 reports the live position, altitude, speed, heading, ETA and data age, and sends the track map she draws herself; /flight area LOS lists live aircraft over an airport (or a lat/lon box); /flight watch BA249 LHR arms a watch that pings when the flight lands, diverts, runs late or vanishes, /flight unwatch drops it, /flight watches lists the armed watches. A down or empty feed is reported in words with the reason — a position is never invented. Owner-only.",
             "usage": "/flight <flight> | /flight watch <flight> [destination] [expect-epoch] | /flight unwatch <flight> | /flight watches | /flight area <IATA | lat_min lon_min lat_max lon_max>", "example": "/flight BA249   ·   /flight watch BA249 LHR   ·   /flight area LOS",
             "related": "/airports /trip"},
    "burn": {"what": "burn-after-reading notes — seal a note under a fresh random key and get a link that carries the key: /burn seal <text> seals it (optional --expire 1h|1d|7d|30d|never, default 30 days; optional --password WORD adds a second gate); /burn read <code> reads it once and destroys it, a second read finds nothing; /burn list lists live notes as metadata only, never contents; /burn purge <id> deletes an unread note early. A wrong code or password refuses and leaves the note sealed; only a successful read burns it. Anyone holding the link can read it once — the link is the key, so keep it off public chats. Owner-only.",
             "usage": "/burn seal <text> [--expire 1h|1d|7d|30d|never] [--password WORD] | /burn read <code> [--password WORD] | /burn list | /burn purge <note-id>", "example": "/burn seal meet at six   ·   /burn read burn:abc123:KEY   ·   /burn list",
             "related": "/share /legacy"},
    "share": {"what": "expiring file shares — mint a link over a file Devon already holds that dies on its own: /share <file> shares it (optional downloads N, default 1; optional --expire 1h|1d|7d|30d|never, a weekday like friday, or an ISO date like 2026-12-25; default 14 days); after the download budget is spent or the expiry passes, the link 404s and the bytes are gone from storage. /share list lists live shares as metadata with links, never contents; /share revoke <id> kills a share early; /share status reports the live count, the journal length and the sweep job. Anyone holding the link can download until the budget dies or the expiry passes, and the link is host-network-only unless the API is fronted with a tunnel. Owner-minted only — recipients only download. Owner-only.",
             "usage": "/share <file> [downloads N] [--expire 1h|1d|7d|30d|never|friday|2026-12-25] | /share list | /share revoke <share-id> | /share status", "example": "/share report.pdf downloads 3 --expire friday   ·   /share list   ·   /share revoke a1b2c3d4e5f6a7b8",
             "related": "/burn /publicface"},
    "arena-research": {"what": "Devon researching herself — the arena researcher surveys the live system (organs, wiring, dead/decorative paths, weak spots) with file:line evidence, mines state of the art per organ through the research pipeline, and files RANKED improvement proposals into the upgrade queue for the owner's word. Never auto-approved, never auto-applied: the owner decides, the organ proposes. /arena-research shows the status (job, gates, last run, pending proposals); tick runs one cycle now; survey lists the current ranked findings without filing; proposals lists what this organ filed. Owner-only.",
             "usage": "/arena-research | /arena-research tick | /arena-research survey | /arena-research proposals | /arena-research ensure | /arena-research enable | /arena-research disable", "example": "/arena-research   ·   /arena-research tick   ·   /arena-research proposals",
             "related": "/research /proposals"},
    "style": {"what": "inspect + tune the mined style profile for this chat — the numbers Devon replies with (emoji budget, length target, sections/lists/markup), measured from YOUR own messages, never other people's. /style shows the live profile + any overrides + where each override came from; /style <field> <value> sets an override delta (emoji_cap 0..3, target_chars, max_chars, sections/lists/markup on|off); /style reset clears this chat's overrides; /style list shows every chat with overrides. Owner-only.",
             "usage": "/style  ·  /style <emoji_cap|target_chars|max_chars|sections|lists|markup> <value> [target]  ·  /style reset [target]  ·  /style list  ·  a target is a chat name, a phone number, or a full key (platform:chat_id)",
             "example": "/style   ·   /style emoji_cap 0   ·   /style target_chars 200   ·   /style reset",
             "related": "/chatmode /mood"},
    "stylepin": {"what": "pin a style — a typography intent, a font family, a theme pack/preset, palette traits — globally or per surface family. Pins persist and outrank the semantic defaults wherever style is selected (the typography service and the card theme resolver consult one pin store); a surface under a pin names it, and clearing a pin restores the default exactly. Owner-only.",
             "usage": "/stylepin  ·  /stylepin set <global|family> <intent|font|theme|preset|trait> <value…>  ·  /stylepin clear <global|family> [field]",
             "example": "/stylepin set global intent display   ·   /stylepin set creation theme neon   ·   /stylepin clear global",
             "related": "/style /create"},
    "pack": {"what": "experience packs: the 26 journeys of the Living Chat program (music deck, research cockpit, learning cards, decision room, travel board, celebration engine…) as living cards over the common interaction model. Each pack is a declarative definition in one registry; wrapped packs open their real feature, native packs keep their state per owner or per room. /pack lists what's installed with its state; disabling a pack persists and its surfaces stop resolving. A pack's card family is its own id, so /stylepin can target a single pack.",
             "usage": "/pack  ·  /pack open <id>  ·  /pack on|off <id>  ·  /pack act <id> <verb> [args…]",
             "example": "/pack   ·   /pack open music-deck   ·   /pack act travel-board add Lagos | fly in Friday   ·   /pack off smart-digest",
             "related": "/stylepin /list /menu"},
    "skills": {"what": "the flat-file skillbook: one Markdown file per topic, routed by an index the brain consults when it assembles task context — matching skills load on demand. The seed library ships in the repo; missions distill new drafts from what they learned, and a draft promotes after it has been loaded in two distinct missions that succeeded (or immediately, by /skills promote). distill writes a new draft from a finished mission (/skills distill <mission id>) or from a lesson in plain words (/skills distill <text>); a mission with nothing to teach writes nothing. /skills lists the library as a living card; show reads one file; search shows what a task text would route to; drafts shows unproven drafts with their promotion progress. The skill ward guards the library read-only: /skills inventory (roots, duplicates, largest loads), /skills doctor [path] and /skilldoctor [path] (leaked secrets — values never shown — dangerous instructions, broken skills, context bloat), /skills vet <path> (pre-install vetting with permission surface); findings are advisory, never a gate on the owner. Active learning retains methods from tasks that worked: /skills learn <method> records a successful use, /skills improve <method> also counts an improvement, /skills methods shows the ledger; at 5 successful uses + 2 improvements the method graduates to a draft skill (live only via the draft rule or /skills promote). /skills scout <path|github-url> vets a candidate repo before install — ward scan plus README/licence/manifests/scripts, cookie/credential asks, overlap with installed skills, scored advisory verdict; scout fetches, installs and executes nothing. Executable skill PACKAGES live under /skills pkg: list/show/search/run/dry/enable/disable/pin/bench/tickets/compile/retire over the SkillService. Owner-only.",
             "usage": "/skills  ·  /skills show <id>  ·  /skills search <task text>  ·  /skills drafts  ·  /skills promote <id>  ·  /skills distill <mission id | lesson>  ·  /skills inventory  ·  /skills doctor [path]  ·  /skills vet <path>  ·  /skills learn <method>  ·  /skills improve <method>  ·  /skills methods  ·  /skills scout <path|github-url>  ·  /skills pkg list|show <name>|search <task>|run <name>|dry <name>|enable <name>|disable <name>|pin <name> [version]|bench <name>|tickets|compile <name>|retire <name>",
             "example": "/skills   ·   /skills show mission-execution   ·   /skills search fix the whatsapp bridge   ·   /skills drafts   ·   /skills distill verify the remote tree after every ship",
             "related": "/delegate /mission /pack"},
    "intake": {"what": "the link intake front door: paste any YouTube, X, Reddit, GitHub, Bilibili, Xiaohongshu, TikTok, Instagram or web link and Devon classifies it into a canonical target (tracking parameters stripped, lookalike hosts refused) with an honest route plan — which of her own seams would serve it (media captions, public post read, repo read, browser read) or, where no route is wired yet, that said plainly instead of fabricated content. Read-only: classification fetches nothing and uses no cookies or logged-in scraping; duplicate canonical links brief once. Owner-only.",
             "usage": "/intake <link> [more links]",
             "example": "/intake https://youtu.be/dQw4w9WgXcQ   ·   /intake https://x.com/someone/status/123",
             "related": "/skills /skilldoctor /search /research"},
    "xread": {"what": "login-free public X read: paste a post link and Devon reads it through public embed mirrors (fxtwitter, then vxtwitter) — author, text, counts, media noted not downloaded, real links kept, quoted post shown; paste @handle for the public profile. No account, no cookies, no API key, no burner login, ever; lookalike hosts refuse and private/deleted/login-walled posts are reported unavailable plainly instead of fabricated. Search and trends have no login-free route yet and say so. Owner-only.",
             "usage": "/xread <post link>  ·  /xread @handle",
             "example": "/xread https://x.com/someone/status/123   ·   /xread @someone",
             "related": "/intake /search /research"},
    "calldesk": {"what": "Devon's WhatsApp call desk: exactly-once call state machine (offering/ringing/connecting/active/ended/rejected/missed/failed), anticall wins over auto-answer, owner allowlist wins over anticall, bounded 16kHz 60ms PCM frame pump, and the honest route plan — baileys-voip on the existing Baileys 7.3.1 bridge first, meowcaller on the Go bridge, official Cloud Calling only for a business lane (voice-only, permission+billed, no Nigerian business numbers), host-phone takeover last. The bridge voip media leg is a lazy stub: until baileys-voip/meowcaller is installed and NM_BRIDGE_VOIP set, place/answer report unavailable plainly and nothing dials or is faked. Owner-only.",
             "usage": "/calldesk [status]  ·  /calldesk place <jid> [video]  ·  /calldesk answer|reject|hangup <id>  ·  /calldesk routes",
             "example": "/calldesk routes   ·   /calldesk place 2348012345678@s.whatsapp.net video",
             "related": "/fakecall /anticall /videocall"},
    "plugin": {"what": "the plugin system: installable units that contribute chat commands, brain tools and surfaces to Devon, loaded through the plugin bridge. Bare /plugin lists installed plugins as a designed card with enable/disable/info buttons per plugin; status reports the bridge (roots, loaded, conflicts, consent state); info reads one plugin's manifest; enable/disable activate or deactivate it live; install takes a path, url or marketplace name; remove uninstalls; run dispatches a plugin-contributed command by kind; sync rescans the plugin roots and re-registers contributed commands/tools; commands and tools list what plugins currently contribute; marketplace browses/searches installable plugins; review shows a plugin's review/consent state. A plugin-contributed command also runs directly as its own /kind once synced. Owner-only.",
             "usage": "/plugin  ·  /plugin list  ·  /plugin status  ·  /plugin info <name>  ·  /plugin enable <name>  ·  /plugin disable <name>  ·  /plugin install <path|url|name>  ·  /plugin remove <name>  ·  /plugin run <kind> [args…]  ·  /plugin sync  ·  /plugin commands  ·  /plugin tools  ·  /plugin marketplace [query]  ·  /plugin review <name>",
             "example": "/plugin   ·   /plugin status   ·   /plugin enable weather-pack   ·   /plugin marketplace radio   ·   /plugin sync",
             "related": "/skills /registry /pack"},
    "plugins": {"what": "alias of /plugin — the plugin system: list, status, info, enable, disable, install, remove, run, sync, commands, tools, marketplace, review. Owner-only.",
             "usage": "/plugins [list|status|info <name>|enable <name>|disable <name>|install <source>|remove <name>|run <kind> [args…]|sync|commands|tools|marketplace [query]|review <name>]",
             "example": "/plugins   ·   /plugins status",
             "related": "/plugin /skills /registry"},
    "delegate": {"what": "accountable delegation cockpit: delegated work runs under work contracts — goal, scope, required evidence, named worker/witness/skeptic/verifier/integration-owner/recovery-supervisor/arbiter. Evidence lands in a durable claim ledger (who claimed what, verified by whom, with what verdict); a verifier independent of the worker must sign off before completion records; artifact writes are revision-fenced so a superseded worker cannot overwrite newer work. /delegate lists contracts with their verification state as a living card; show renders one contract with its ledger; claims reads the ledger. The delegation manager runs async work on top of the same contracts: spawn cuts a contract and runs a roster subagent (planner, implementer, reviewer, tester, refactorer, dep_hunter, api_designer) on a background thread and returns at once; plan decomposes a goal and spawns what the roster can run, naming the steps it cannot; runs/track read the durable run records across turns and restarts; steer records direction for the next run; resume re-runs an interrupted, failed, or gate-refused run (the old generation is fenced); collect delivers a finished run's result into the chat and the mission loop. Owner-only.",
             "usage": "/delegate  ·  /delegate show <contract id>  ·  /delegate claims [contract id]  ·  /delegate spawn <role> <goal> [--<field> <value> ...]  ·  /delegate plan <goal>  ·  /delegate runs [status | mission:<id>]  ·  /delegate track <run id>  ·  /delegate steer <run id> <direction>  ·  /delegate resume <run id>  ·  /delegate resume-all  ·  /delegate collect <run id>  ·  /delegate recover",
             "example": "/delegate   ·   /delegate show dc-1a2b3c4d5e6f   ·   /delegate claims   ·   /delegate spawn tester cover the new retry path   ·   /delegate plan test the retry path   ·   /delegate track dr-1a2b3c4d5e6f   ·   /delegate steer dr-1a2b3c4d5e6f try the other approach   ·   /delegate collect dr-1a2b3c4d5e6f",
             "related": "/skills /mission"},
    "workflow": {"what": "saved, reviewable workflow scripts — multi-agent work as code, not a chat transcript. /workflow <task> has the brain draft a short synchronous Python script (phase / log / agent / parallel / pipeline / trajectory) coordinating roster agents, saves it durably, shows it in chat, and queues it — the scheduler tick runs it in the background and delivers the summary into this chat. No review-before-run gate (owner order 2026-11-16): nothing blocks on approval; the saved script is the review surface. Handoffs are JSON-schema typed; one item failing never stops the others; parallel edits run in per-agent git worktrees; multi-turn handles persist across phases; every phase is journaled durably and a failed item writes a failure-ledger row. list shows saved scripts with their state; show renders one script; status shows state + error + phase journal; run re-runs a saved script; cancel stops a queued or running one (the script stays saved); resume re-queues an interrupted or failed one. Owner-only.",
             "usage": "/workflow <task>  ·  /workflow list  ·  /workflow show <name>  ·  /workflow status [<name>]  ·  /workflow run <name>  ·  /workflow cancel <name>  ·  /workflow resume <name>",
             "example": "/workflow review the retry path for unhandled exceptions   ·   /workflow list   ·   /workflow show review-the-retry-path   ·   /workflow run review-the-retry-path",
             "related": "/delegate /mission /skills"},
    "plan": {"what": "survey-first planning: /plan <task> surveys the real code first (the code graph — owning modules, the symbols the task touches, and who calls them), then plans the task and runs it. The Implementation Plan is saved durably (readable .md under <home>/plans/ plus a JSON index) and shown in chat, and its delegation runs are spawned at once through the delegation manager — a plan that cannot survey fails instead of planning blind. No review-before-run gate (owner order 2026-11-16): nothing blocks on approval; the saved plan is the review surface. list shows saved plans with their derived state; show renders one full plan; status refreshes a plan's state from its live runs; cancel stops a running plan and its live runs on the owner's word (the plan stays saved, marked cancelled). Owner-only.",
             "usage": "/plan <task>  ·  /plan list  ·  /plan show <id>  ·  /plan status [<id>]  ·  /plan cancel <id>",
             "example": "/plan fix the whatsapp bridge retry path   ·   /plan list   ·   /plan show pl-1a2b3c4d5e6f   ·   /plan cancel pl-1a2b3c4d5e6f",
             "related": "/workflow /delegate /skills"},
    "grill-me": {"what": "an honest roast from your own records: saved plans (what is still running, what failed, what you cancelled), the commitment ledger (promises kept, broken, overdue), and live delegation runs. Every line names a real record — id, task, age — so the grill is evidence, not a canned joke. Nothing on record answers honestly instead of inventing one. /grill-me plans, /grill-me commitments, or /grill-me runs grills just that part. Owner-only.",
             "usage": "/grill-me  ·  /grill-me plans  ·  /grill-me commitments  ·  /grill-me runs",
             "example": "/grill-me   ·   /grill-me commitments",
             "related": "/plan /commitments /delegate"},
    "computer": {"what": "Devon's own computer: a persistent desktop on the host she runs on — sessions with a display that survive between tasks, driven end-to-end (screenshot, window list, mouse, keyboard, app launch and focus) through her own bridge (raw X11 on Linux, raw Win32 on Windows; no third-party automation). The brain drives it through the computer tool under a verified perceive-act loop; here the owner watches and intervenes: view sends the live frame, watch streams new frames to the chat as they happen (a durable job — it shows on /runs and stops through the same receipted cancel), takeover puts the agent's hands off the desktop until handback, and stop is the sticky owner stop — it survives restarts and only resume clears it. A degraded brain is observe-only on the desktop. Owner-only.",
             "usage": "/computer  ·  /computer open  ·  /computer view  ·  /computer watch  ·  /computer unwatch  ·  /computer takeover  ·  /computer handback  ·  /computer stop  ·  /computer resume  ·  /computer close",
             "example": "/computer   ·   /computer open   ·   /computer view",
             "related": "/delegate /mission /webshot"},
    "installed": {"what": "Installed apps on the machine Devon runs on: what is installed, and the access to it. Windows reads the Uninstall registry keys + Start Menu + winget; Linux reads .desktop files + PATH; macOS reads /Applications bundles. The inventory is cached (TTL NM_APPS_CACHE_TTL_SECONDS, default 900) and every listing says when it was scanned and whether it is stale; refresh re-scans now. Launch opens a desktop session when none is open and runs the app through the computer organ; running lists its windows (bridge) plus its /proc processes on Linux; focus/kill use the organ's focus/kill/close_window verbs. Owner-only.",
             "usage": "/installed  ·  /installed list [--source desktop|path|registry|start_menu|winget|bundle]  ·  /installed search <query>  ·  /installed launch <name>  ·  /installed running [name]  ·  /installed focus <name|pid|window>  ·  /installed kill <name|pid|window>  ·  /installed refresh  ·  /installed status",
             "example": "/installed list   ·   /installed search firefox   ·   /installed launch firefox",
             "related": "/computer · /apps"},
    "model": {"what": "switch the active model live (up to 5 fallbacks); no argument shows the chain.",
              "usage": "/model [provider [fallback …]]", "example": "/model local",
              "related": "/status /providers"},
    "providers": {"what": "probe every registered provider and report live/dead with the reason — "
                          "the diagnostic for a silent brain.",
                  "usage": "/providers", "example": "/providers",
                  "related": "/model /status"},
    # /say is ONE command with three forms (single entry — a duplicate key
    # here would silently discard one form, and did: the rich-voice page
    # used to shadow this one while the runtime ran the gateway form).
    "say": {"what": "three forms: send a message to a chat as her, from your hands — speak text as a voice note in a named voice — or rich voice with direction/accent/ambience.",
            "usage": "/say <platform:chat> <text> | /say <voice> <text> | /say [direction] [accent=…] [ambient=…] <text>",
            "example": "/say telegram:123 hi — or — /say trump hello there — or — /say [whispers fearfully] don't go in there",
            "related": "/file /publish /voices /voice /tts /sing"},
    "proposals": {"what": "list everything waiting for your approval — and inspect any one of them in full before you decide: proactive actions + research upgrade proposals.",
                  "usage": "/proposals [show|approve|deny] <id>", "example": "/proposals show prop-1",
                  "related": "/approve /deny /upgrade"},
    "approve": {"what": "approve one pending proposal so she executes it (upgrade tickets are approved + test-gated applied).",
                "usage": "/approve <id>", "example": "/approve p3",
                "related": "/proposals /deny"},
    "deny": {"what": "deny one pending proposal (upgrade tickets need a reason).",
             "usage": "/deny <id> [reason]", "example": "/deny upg_abc not now",
             "related": "/proposals /approve"},
    "stage": {"what": "set the relationship stage (committed|dating|…), which tunes her behavior.",
              "usage": "/stage [stage]", "example": "/stage dating",
              "related": "/mood"},
    "power": {"what": "power mode: no human-like pacing, maximum capability — needs the key you set in config, or the owner seal (identity + passphrase).",
              "usage": "/power on <key> | /power on <identity> <passphrase> | off | status", "example": "/power on mykey",
              "related": "/mode /features"},
    "quit": {"what": "shut the whole system down (everything is already on disk).",
             "usage": "/quit", "example": "/quit"},
    "search": {"what": "quick research with a cited summary; /search all <query> federated across memory/books/wisdom/docs/code/web, /search local <query> local only, /search status shows configured backends.",
               "usage": "/search <query> | /search all <query> | /search local <query> | /search status",
               "example": "/search all what did we decide about backups",
               "related": "/searchdeep /searchhist /memories"},
    "alternatives": {"what": "Software alternatives to a named app, crowd-ranked "
                            "(AlternativeTo catalogue, grown by live fetch, seeded "
                            "so it answers offline) — Devon herself first where "
                            "she does the same job.",
                     "usage": "/alternatives <software> [--platform linux] [--free | --open-source] [--limit N]",
                     "example": "/alternatives Photoshop --platform linux --free",
                     "related": "/search · /searchdeep"},
    "compute": {"what": "Computed answers, not guesses: arithmetic, units, "
                       "dates and symbolic math (integrate, differentiate, "
                       "solve, factor) on the local ladder, curated facts "
                       "through WolframAlpha when it is keyed — every "
                       "answer carries its rung and its derivation.",
                "usage": "/compute <question> [--rung wolfram|sympy|stdlib]",
                "example": "/compute integrate x^2 sin(x)",
                "related": "/search · /alternatives"},
    "soundtrack": {"what": "What song plays in a film or TV scene: the song, the artist, the scene it plays in, its provenance and confidence, and the /play command that hears it. A clip can be identified first through Devon's own fingerprint memory. An unknown work or song is refused honestly — nothing here is invented.",
                "usage": "/soundtrack <show|film> [S1E2] | song <track> [by <artist>] | clip <path> | add <work> | S1E2 | <track> — <artist> | <scene> | vote <work> | <track> | confirm|deny",
                "example": "/soundtrack Stranger Things S4E4",
                "related": "/play · /music"},
    "soundscape": {"what": "Compose and play ambient soundscapes: noise colours with measured spectra (white, pink, brown, grey, blue), binaural beats and drones, and layered scenes (rain, forest, ocean, fire, cafe, night) — each on ten sliders, with a hearing calibration and named mixes one word brings back. Every stem is synthesised in code; an unknown name is refused honestly — nothing here is invented.",
                "usage": "/soundscape <rain|forest|cafe|brown noise|sleep|…> [more <stem>|less <stem>] [fade out in <40 minutes>] | list | mixes | save <name> | tune <stem|band> <+dB|-dB> | tone <freq> | calibrate <band Hz> <gain dB>",
                "example": "/soundscape rain sounds, more thunder",
                "related": "/music · /play"},
    "evidence": {"what": "Research answers from real papers: ask a question and get a paper set from open scholarly sources (OpenAlex, Semantic Scholar, arXiv), screened against inclusion criteria, with a cited extraction table per paper (claim, method, result, stance — every cell quotes its paper verbatim) and a synthesis naming what agrees, what disagrees and what is still unanswered. A question with no papers is refused honestly — nothing here is invented.",
                "usage": "/evidence <research question> | list | show <id> | table <id>",
                "example": "/evidence does vitamin D reduce respiratory infections?",
                "related": "/search · /searchdeep"},
    "consensus": {"what": "What the literature agrees on: ask a yes/no research question and get a meter over real papers from open scholarly sources (OpenAlex, Semantic Scholar, arXiv) — each paper's finding classified yes / no / possibly / mixed, weighed by quality (citations, recency, study design — never count alone), with the dissent named by name and what would change it computed from the meter's own weights. A question that is not yes/no gets prose instead of a meter; a question with no papers is refused honestly — nothing here is invented.",
                "usage": "/consensus <yes/no research question> [deep] | list | show <id> | meter <id>",
                "example": "/consensus does vitamin D reduce respiratory infections?",
                "related": "/evidence · /searchdeep"},
    "papergraph": {"what": "The paper graph around a paper: give it a title or a DOI and get the web of papers around it from open citation data (OpenAlex) — what it cites, what cites it, and the papers close to it by shared citations, with the clusters named and a reading order that says what to read next and why. A graph over the neighbourhood is never the whole field — the pool size is stated next to every claim — and a seed with no paper is refused honestly, nothing invented.",
                "usage": "/papergraph <title or DOI> [deep] | list | show <id> | graph <id>",
                "example": "/papergraph 10.1038/nature12373",
                "related": "/evidence · /consensus"},
    "scholar": {"what": "The full record of a paper from Semantic Scholar: authors, venue, year, citation counts, the influential citations named with their intents, a one-line TLDR (Semantic Scholar's own, or one generated locally from the abstract when the API carries none), fields of study, and the open-access PDF when one exists — or an honest 'no open-access PDF' when it does not. Topic feeds watch a subject and surface new papers on the daily tick. A paper with no record is refused honestly — nothing here is invented.",
                "usage": "/scholar <title or DOI> | list | show <id> | watch <topic> | feeds | unwatch <topic>",
                "example": "/scholar 10.1038/nature12373",
                "related": "/evidence · /consensus · /papergraph"},
    "readpaper": {"what": "Read a paper and explain it in plain language: give it a DOI, a title, pasted text, or a file path and get what it asks, what it did, what it found — every finding quoted verbatim from the paper — why it matters, and the hard parts (equations, tables) unpacked into named symbols and compared columns. Ask questions against the paper's own sentences, cite it in APA / MLA / Chicago / BibTeX, and paraphrase a span more simply without losing a number or a name. The full text comes from the open-access PDF when one exists, else the arXiv PDF, else the abstract — and the reply says which. An unknown paper, or a question the paper does not cover, is refused honestly — nothing here is invented.",
                "usage": "/readpaper <DOI or title> | text <pasted paper> | list | show <id> | ask <id> <question> | explain <id> <equation 1|table 1> | cite <id> [apa|mla|chicago|bibtex] | paraphrase <text>",
                "example": "/readpaper 10.1038/nature12373",
                "related": "/scholar · /evidence · /consensus · /papergraph"},
    "devask": {"what": "Developer answers with cited sources and executed code: ask a technical question or paste a full stack trace and get a direct answer — explanation plus code — from official docs, Stack Overflow, GitHub issues and discussions, changelogs, and Devon's own code index first. Every self-contained code block is EXECUTED before it is presented; a block that did not run green is labelled not verified, never presented as working. A follow-up keeps the previous answer's context. A question no source answers is refused honestly — nothing here is invented.",
                "usage": "/devask <question or pasted stack trace> | list | show <id>",
                "example": "/devask why does my Go bridge get 'index out of range'?",
                "related": "/search · /evidence"},
    "explain": {"what": "Shell-command explainer: paste a shell command and get each fragment annotated with the exact help text for that fragment — the command, every option, arguments, pipes and redirects — grounded in the man pages of the binaries actually installed on this box, in --help output, or in tldr pages. A fragment with no grounded doc is marked unknown, never filled in silently. explain_and_run explains first and only then runs the command in the sandbox.",
                "usage": "/explain <shell command> | list | show <id> | ingest | status",
                "example": "/explain tar -czf archive.tgz dir",
                "related": "/devask · /compute"},
    "regex": {"what": "Regex workbench: paste a pattern and sample text and get matches with groups, named groups and positions, a plain-English explanation of every token from a real pattern parser, a step-budget debugger that catches catastrophic backtracking, substitution testing, unit tests run as a suite, and code in your language that is EXECUTED to prove it reproduces the matches. Or describe what the pattern should match and she generates one — then proves it against positive and negative cases before answering. A pattern a flavour does not support is refused by name; a flavour with no engine here is labelled not verifiable, never simulated.",
                "usage": "/regex <pattern> [:: <text>] | gen <description> | debug <pattern> :: <text> | sub <pattern> :: <replacement> :: <text> | code <id> <lang> | list | show <id>",
                "example": "/regex \\d{3}-\\d{4} :: call 555-1234 now",
                "related": "/devask · /compute"},
    "fmt": {"what": "Text-transformation family: paste text and get it beautified, minified, validated or converted — JSON, JSONL, YAML, TOML, XML, CSV, SQL, CSS, HTML (and JS via prettier when installed). The input is parsed by a real parser first, so a malformed input returns a located error with line, column and a machine-readable kind, never a guess; convert∘convert-back returns equal data; damaged JSON is repaired and the repair is proved with a real parse. A format she cannot detect is refused by name.",
                "usage": "/fmt <text> | <format> <text> | validate <format> <text> | minify <format> <text> | convert <from> <to> <text> | fix <text> | detect <text>",
                "example": "/fmt {\"a\": 1}",
                "related": "/devask · /compute"},
    "searchdeep": {"what": "deep multi-query research with synthesis (power mode).",
                   "usage": "/searchdeep <query>", "example": "/searchdeep eBPF rootkit detection",
                   "related": "/search /searchhist"},
    "searchleads": {"what": "report on legit paid-task platforms — what is real, what pays.",
                    "usage": "/searchleads", "example": "/searchleads",
                    "related": "/search /money"},
    "money": {"what": "hunts every kind of money-making opportunity — paid tasks, referrals, free courses, bounties, gigs — ranked by value vs effort.",
              "usage": "/money [scan [kind] | list | new | profile]",
              "example": "/money scan bounty",
              "related": "/searchleads"},
    "searchhist": {"what": "your recent research runs.",
                   "usage": "/searchhist [n]", "example": "/searchhist 5",
                   "related": "/search"},
    "redteam": {"what": "defensive self-attack: runs attack scenarios against a sandboxed copy of my own agent loop and reports the holes it finds. Never touches external systems.",
                "usage": "/redteam [scenario_id]", "example": "/redteam",
                "related": "/benchmark"},
    "predict": {"what": "the prediction pit: call a d100 roll over/under a line, stake coins, correct calls pay 2x. Unlock: earn 'High Roller' (craps) or 'Boss Hunter' (raid boss) — progression-gated, the owner always has access.",
                "usage": "/predict <stake> <over|under> <1-99>", "example": "/predict 50 over 60",
                "related": "/game /bet /mastery"},
    "miniapp": {"what": "group mini-apps: polls, quizzes, shared-expense tracking with settle-up, and event RSVPs — plus wave 2 (AA-04): carpools, rotas, a marketplace, leagues, and split bills. Group chats only — state is group-scoped and isolated from my private memory.",
                "usage": "/miniapp new <poll|expenses|rsvp|quiz> <title> [options…] | /miniapp list | /miniapp show <id> | /miniapp vote <id> <n> | /miniapp expense <id> <amount> <what> | /miniapp rsvp <id> yes|no|maybe | /miniapp carpool|rota|market|league|split … (type the family name alone for its help)",
                "example": "/miniapp new poll \"Best day?\" Mon Tue Wed",
                "related": "/game"},
    "panel": {"what": "persistent live-data panels: user-described mini-apps wired to connectors (fitness, finance, …). Panels refresh on a cadence and answer questions in chat — \"how's my marathon training going?\".",
                "usage": "/panel new \"<name>\" <connector> [hourly|daily|weekly|manual] | /panel list | /panel show <id> | /panel refresh <id> | /panel ask <id> <question> | /panel rm <id>",
                "example": "/panel new \"Marathon training\" strava daily",
                "related": "/miniapp"},
    "gtrip": {"what": "group-travel stack: polls with deadlines, shared expenses with minimized settle-up, per-person budgets, per-traveler flight legs, proposals vs agreed items, merged itinerary. Group chats only — state is group-scoped and isolated from my private memory.",
                "usage": "/gtrip new <name> | /gtrip poll <q> | <opt1> | <opt2> [deadline 2h] | /gtrip vote <id> <opt> | /gtrip expense <amount> <what> [for <m1,m2>] | /gtrip settle | /gtrip leg <flight> | /gtrip propose <idea> | /gtrip agree <id> | /gtrip itinerary",
                "example": "/gtrip poll where should we eat? | suya spot | pizza place",
                "related": "/miniapp /trip"},
    "contract": {"what": "contract risk review — paste a tenancy, employment, or freelance agreement and get a letter grade (A–F) plus flagged clauses explained in plain language. Legal information, never legal advice; Devon is not a lawyer. Owner only.",
                "usage": "/contract review [tenancy|employment|freelance] <paste contract text> | /contract types",
                "example": "/contract review tenancy This tenancy agreement between landlord and tenant...",
                "related": "/legal"},
    "legal": {"what": "legal information hub — contract review (Nigerian playbooks), portfolio obligations, regulatory monitoring, plain-language aid in English, Pidgin, Yoruba, Hausa, or Igbo, grounded research, and precedent citations. Legal information, never legal advice; Devon is not a lawyer. Owner only.",
                "usage": "/legal contract review [tenancy|employment|freelance] <paste contract text> | /legal portfolio | /legal regulatory regulators | /legal aid [en|pcm|yo|ha|ig] <question> | /legal research <question> | /legal citations | /legal [en|pcm|yo|ha|ig] <question>",
                "example": "/legal contract review tenancy <paste agreement>",
                "related": "/contract /contracts /regwatch /learn"},
    "immune": {"what": "defensive immune system — thymus negative selection, innate scan, antibody memory, seven-rung revoke-only police, fever, drift, case files. Owner only. Never acquires capability; owner work is report-only.",
                "usage": "/immune status | scan <text> | antibodies list | add <pattern> <reason> | retire <id> <reason> | test <pattern> | corpus | corpus harvest | feeds | mark-fp <antibody-id> [reason] | quarantine <artifact> | disarm <grant-id> | arrest <process-id> [system] | fever status | start <reason> <seconds> | end | drift add <tokens> <spawned> <grants> <errors> | report | casefile list | add <text> | seal <id-prefix>",
                "example": "/immune status",
                "related": "/heal /review"},
    "impossible": {"what": "Impossible Made Possible — always-on cross-domain conceive-and-solve: formulate, classify, prior art, TRIZ transfer, feasibility gate, falsifier, attempt. Hardware gets a specification; software gets a build brief. Owner only.",
                "usage": "/impossible solve <problem> [--software] [--fetch-art] | status <id> | attempt <id> | dossier <id> | queue | charter | lattice | examples",
                "example": "/impossible solve a house that stays cool without grid power",
                "related": "/research /code"},
    "scene": {"what": "Clicky interaction mechanisms on the scene organ — tag protocol, Bezier flight, annotation board, interactive live page, idle trigger, authenticated localhost bridge, headless 3D rendering (the demo scene rendered inside the code, no screen, and the render → perceive → understand loop). The brain tags, flies and annotates her own scenes; the owner drives the board from chat. Owner only.",
                "usage": "/scene point <x> <y> [label] | tag <text with [POINT:...] tags> | clear | status | page | idle [on|off|status] | 3d [software|chromium]",
                "example": "/scene point 0.5 0.3 the button",
                "related": "/impossible /video"},
    "board": {"what": "The whiteboard: boards of shapes, arrows, text, sticky notes and freehand strokes the owner and the brain draw on as data, rendered to PNG or to a live page they can keep drawing on. Owner only.",
                "usage": "/board new <title> [--theme sketch|clean] | add <board> <type> <label> [x y w h] | move <board> <shape> <x> <y> | remove <board> <shape> | bind <board> <from> <to> [label] | undo|redo <board> | show <board> | list | render <board> [--theme sketch] | page <board>",
                "example": "/board new launch plan",
                "related": "/scene /impossible"},
    "photo": {"what": "Devon Studio's native photo editor (the PhotoCraft port): open a PSD file as a layered document, edit it through the image ladder, and save it back as PSD. Layers, masks and adjustment layers are parsed; the flatten renders normal blends; adjustment layers are reported, not rendered yet. Owner only.",
                "usage": "/photo open <path.psd> | edit <id> crop <l> <t> <r> <b> | edit <id> enhance [brightness <n>] [contrast <n>] | edit <id> develop [brightness <n>] [contrast <n>] | undo|redo <id> | show <id> | list | save <id> [path] | render <id> <png path> | page <id> <html path>",
                "example": "/photo open ~/shots/cover.psd",
                "related": "/board /image"},
    "extensions": {"what": "Devon Studio's extensions (the craft-extensions port): install, list, enable, disable and remove themes, plug-ins and resource packs for the Studio, and choose the Studio's look. A theme wears the Studio's palette; a plug-in adds a panel to a Studio page. Owner only.",
                "usage": "/extensions | install <path-or-url> [sha256=… size=…] | enable|disable <id> | uninstall <id> | theme <id>|none | themes | panels [page]",
                "example": "/extensions",
                "related": "/photo"},
    "characters": {"what": "The character bank — persistent agent personas Devon casts, talks to and directs (the characters organ, the same bank the brain tool and nm characters use). List who's in the bank, cast the right character(s) for a moment, converse with one, direct one into a role, run a multi-character scene or a podcast episode, read a character's growth arc, or bring a new character to life from a plain-words description. Talking to a character journals the lines it learns from. Owner only.",
                "usage": "/characters list | cast <purpose> [topic] | talk <name> <message> | direct <name> <role> <brief> | scene <name,name> <title> | podcast <topic> [guest names...] | arc <name> | create <name> <description> | failures | learned <name>",
                "example": "/characters cast podcast host",
                "related": "/charagent /npc"},
    "stream": {"what": "The live event stream, inspected instead of only emitted: the SSE server's health and the dashboard's four jobs (sessions, groups queue, costs, organ health), recent Timeline events the stream carries, and a live watch on its topics. Served by the same stream tool nm stream uses; the server itself does not verify bearer tokens yet, so treat the grant as client-side discipline. Owner only.",
                "usage": "/stream status | dashboard | events [n] | watch [n] [topic]",
                "example": "/stream dashboard",
                "related": "/pulse /status"},
    "filmcraft": {"what": "Devon's own non-linear video editor (the FilmCraft port): a multi-track timeline with the Premiere edit algebra — overwrite, ripple insert, lift/extract/ripple-delete, trims, transitions, titles, captions, colour grade, audio ducking and loudness — rendered through the render queue into finished videos of any length. /film stays the VOD film study; this is the editor. Owner only.",
                "usage": "/filmcraft create <name> [width height fps] | clip <name> <track> <source> <at> <duration> [kind <kind>] | insert <name> <track> <source> <at> <duration> | split <name> <clip> <at> | trim <name> <clip> <in|out> <delta> [ripple] | lift|extract|ripple_delete <name> <clip> | transition <name> <from> <to> [kind] [duration] | title <name> <track> <at> <duration> <text> | caption <name> <track> <words-json> | marker <name> <time> [label] | grade <name> <clip> [lift <n>] [gamma <n>] [gain <n>] [saturation <n>] | duck <name> [gain] | show <name> | list | render <name> [out] | delete <name>",
                "example": "/filmcraft create launch 1280 720 24",
                "related": "/effect /artist /video"},
    "effect": {"what": "Devon's own motion graphics compositor (the EffectCraft port): compositions of layers with keyframed transforms, blend modes, raster effects with real implementations, safe value expressions, and a 3D plate camera — rendered to finished video. Only effects with a real implementation are listed, so a name here always does what it says. Owner only.",
                "usage": "/effect create <name> [width height fps duration] | layer <name> <kind> [color [r,g,b]] [text <words>] [image <path>] [size WxH] [blend <mode>] [opacity <n>] | keyframe <name> <layer> <property> <time> <value> [easing] | expression <name> <layer> <property> <expr> | effect <name> <layer> <effect> [params-json] | camera <name> [position [x,y,z]] [rotation [x,y,z]] [fov <n>] | show <name> | list | effects | render <name> [out] | delete <name>",
                "example": "/effect create intro 1280 720 24 2",
                "related": "/filmcraft /artist"},
    "artist": {"what": "Devon's artist studio (the ArtCraft port): build the scene before generating — 2D layers, 3D staging with depth and camera, posed characters, one consistent location across shots — then generate the image, cut it out, upscale it, or cut the shots into one video through her own image/video rungs. A character with no reference renders as a labelled mannequin, never presented as the character. Owner only.",
                "usage": "/artist create <title> | layer <id> <kind> [name <n>] [path <p>] [text <words>] [color <c>] [x <n>] [y <n>] [opacity <n>] | pose <id> <character> <pose> | camera <id> [x <n>] [y <n>] [z <n>] [fov <n>] | location <id> <name> | backdrop <id> <path> | stage <id> <name> [image <path>] [depth <n>] [x <n>] [y <n>] [character <c>] [scale <n>] | shot <id> <name> [mode <m>] [duration <n>] [prompt <words>] | show <id> | list | status | compose <id> | generate <id> <prompt> | edit <id> <image> <prompt> | cutout <id> <image> | upscale <id> <image> [scale <n>] | video <id> [backend <b>] [narrate] | delete <id>",
                "example": "/artist create Rooftop at dusk",
                "related": "/filmcraft /effect /photo"},
    "learn": {"what": "one front door over learn/ — Socratic/direct tutoring, quiz formats, FSRS flashcards from the mistake notebook, BKT mastery, and WAEC/JAMB syllabus — plus 'system', Devon's own learning (research an area, verify each technique by running it, record only what runs). Owner only.",
                "usage": "/learn tutor [guide me] <topic> | answer <text> | hint | status | stop | /learn quiz formats | /learn flashcards due | stats | list | review <id> <1-4> | export <path> | /learn mastery [weakest] | /learn waec <subject> | waec grade <pct> | /learn jamb <subject> | jamb formats | /learn system status | skills [module] | teach <area> [module] | tick | modules | reverify <module> <skill>",
                "example": "/learn tutor guide me fractions",
                "related": "/tutor /course /legal"},
    # /research is ONE command (single entry — a duplicate key here used
    # to shadow this page with a stale scheduled-runs page while the
    # runtime ran the web-research handler).
    "research": {"what": "web research — one-shot swarm research on any topic with a brief back in chat, plus the always-on research loop (status/ideas/approve/deny/history/from/ask/docs). For legal questions use /legal instead. Owner only.",
                "usage": "/research <topic> | /research run <topic> | /research status | /research ideas [n] | /research approve <id> | /research history [n]",
                "example": "/research agent coding",
                "related": "/legal /news"},
    "contracts": {"what": "contract portfolio — all your contracts as one obligation tracker: renewals, notice deadlines, payments, SLA terms, all on one timeline with proactive alerts. Legal information, never legal advice; Devon is not a lawyer. Owner only.",
                "usage": "/contracts | /contracts attention [days] | /contracts add <name> | <paste contract text> | /contracts obligations <id> | /contracts track <id> | <desc> | <YYYY-MM-DD> | /contracts done <obligation id> | /contracts sla <id> <metric> | <target> | /contracts breach <id> <metric> | [note] | /contracts timeline",
                "example": "/contracts attention 30",
                "related": "/contract /legal"},
    "regwatch": {"what": "regulatory change monitoring — watch CBN, SEC, NDPA (data protection), FIRS for rule changes affecting your business. Plain-language alerts with official source links. Legal information, never legal advice; Devon is not a lawyer. Owner only.",
                "usage": "/regwatch add CBN [topics…] | /regwatch list | /regwatch remove <id> | /regwatch check | /regwatch regulators",
                "example": "/regwatch add CBN fintech AML",
                "related": "/contracts /research"},
    "uprofile": {"what": "prompt-scaffolded profiles + element-level likes — Hinge-style profiles for gig freelancers, community members, and business listings. Curated prompts fix blank bios; likes attach to specific projects/photos with optional comment openers.",
                "usage": "/uprofile create [gig|community|business] [name] | show <id> | prompt <id> <prompt_id> <answer> | add <id> <type> <title> | like <profile> <element> [comment] | matches | voice <id> [audio_path] [language]",
                "example": "/uprofile create gig Ada — freelance designer",
                "related": "/miniapp /vnote"},
    "vnote": {"what": "voice notes in chat — audio kept for tone, transcripts indexed for search. Full voice language scope: English, Pidgin, Ekiti Yoruba, Hausa, Igbo.",
                "usage": "/vnote send <chat_id> <audio_path> [language] | search <query> [chat_id] | play <note_id> | preview <public|private> <language> <text>",
                "example": "/vnote search price",
                "related": "/uprofile"},
    "match": {"what": "curated daily batches + two-sided stable matching — scarcity-as-ritual picks (daily gig/community/learning highlights) and Gale-Shapley mutual-preference matching with importance-weighted questionnaires and front-loaded deal-breakers.",
                "usage": "/match daily [gig|community|learning] | add <id> | <title> | tags | attrs | questionnaire [surface] | answer <qid> <1-5> | dealbreaker <name> <attr> <pred> <value> | rank <proposer|reviewer> <who> <ids> | run",
                "example": "/match daily gig",
                "related": "/uprofile /miniapp"},
    "cgroup": {"what": "themed community groups + events + IRL meetups — group rooms with topics and post feeds, event lifecycle (create → RSVP → reminders → summary), venue polls, day-of reminders, check-in, weekly rituals, and warm-start discovery. Not owner-gated (shared surfaces).",
                "usage": "/cgroup new <name> | <topic> · join <group_id> · list · post <group_id> <text> · show <group_id> · discover [member] · nudge · memory <group_id> remember <key> = <value> | recall <key> | search <query> | list | forget <key> | persona · digest <group_id> · rituals <group_id> [list | run <name> | enable <name> | disable <name> | add <name> | <HH:MM|DAY HH:MM> | <message>] · schedule <minutes> <text> · posts · devices (device orchestration, AA-18) | /cgroup event new <group_id> | <title> | <YYYY-MM-DD HH:MM> | [where] | [weekly] · rsvp <event_id> <yes|no|maybe> · list · summary · ritual · nudge | /cgroup meetup poll <event_id> | <venue>… · vote · results · attendees · checkin · turnout",
                "example": "/cgroup event new grp_x | Lagos Devs dinner | 2026-10-10 19:00 | Ikeja | weekly",
                "related": "/miniapp /gtrip /match"},
    "challenge": {"what": "photo-proof fitness challenges + streaks + squads — Seer-verified workout photos, leaderboards, daily streaks with loss-aversion nudges, small workout squads (3–8), and challenge-completion badges (features-as-loot). Not owner-gated (shared surfaces).",
                "usage": "/challenge create <name> | <type> | <days> [target N] · join <id> · log <id> · proof <id> <photo-path> · board <id> · streak · risk · squad create <name> | <m1,m2,…> · squad board <squad_id>",
                "example": "/challenge create October Grind | workout-count | 31 target 20",
                "related": "/train /form /cgroup"},
    "room": {"what": "live audio rooms for communities — host → speakers → hand-raise queue → listeners (Clubhouse/Spaces grammar). Rooms are scoped to a community; opt-in recording with always-visible state, live captions on by default, host mic controls + mute/block/report moderation, and tips. Recorded rooms land in the community audio archive (AA-30): recordings, clips, caller-supplied transcripts, speaker stats. Not owner-gated (shared surfaces).",
             "usage": "/room create <community_id> | <title> · list [community_id] · join <room_id> · leave <room_id> · raise <room_id> · lower <room_id> · speak <room_id> <user_id> · drop <room_id> <user_id> · mute|unmute <room_id> <user_id> · block <room_id> <user_id> · report <room_id> <user_id> <reason> · record <room_id> on|off · captions <room_id> on|off · tip <room_id> <user_id> <naira> · show <room_id> · end <room_id> · recordings <community_id> · recording <community_id> <rec_id> · clip <community_id> <rec_id> <start_s> <end_s> <title> · clips <community_id> [rec_id] · attach <community_id> <rec_id> <speaker> | <text> · speakers <community_id> <rec_id>",
             "example": "/room create grp_devs | Friday AMA",
             "related": "/cgroup /match /challenge"},
    "party": {"what": "group parties (AA-05): a DJ request queue with voting, trivia rounds drawn from the group's own quiz mini-apps, a moments wall, RSVPs through the linked event, and an end-of-night recap. Trivia wins pay into the one group economy; a group's first three parties are rehearsals (economy dry-run). The quick variant (/party quick …) spins up a fast playlist party. Group chats only. Not owner-gated (shared surfaces).",
              "usage": "/party new <title> [| <theme>] [in 2h] · list · show · rsvp yes|no|maybe · start · pause · resume · request <track> · vote <track id> · next · trivia · answer <n> · wall <text> · react <post id> <emoji> · end · lastnight · quick new|start|request|vote <n>|next|trivia|answer <n>|wall|end",
              "example": "/party new Friday Turnup | amapiano in 1h",
              "related": "/cgroup /room /miniapp"},
    "ajo": {"what": "ajo / esusu rotating savings circles (AA-22): members contribute a fixed amount each round and one member takes the whole pot in turn order; a full cycle nets everyone to exactly zero. Group chats only — the ledger is the circle's own, under the community dir. Not owner-gated (shared surfaces).",
            "usage": "/ajo new <amount> <circle name> · list · join <id> · show <id> · pay <id> [amount] · payout <id> · remind <id> · balance <id> · order <id> <name1,name2,…> · close <id>",
            "example": "/ajo new 5000 Rent circle",
            "related": "/cgroup /treasury /balance"},
    "book": {"what": "BookForge + story reader + fiction studio: writes a real book on a topic (research → outline → "
                     "chapters → PDF with table of contents) and sends the finished "
                     "PDF to you when it's done (explicit chapter counts honoured — no clamp; "
                     "caps only bite when you set NM_BOOKS_*). Also search/follow/read stories, "
                     "story bibles, fiction and serials. Resumable if a run is interrupted.",
             "usage": "/book <topic> [chapters] | /book status [slug] | /book caps | /book list | "
                      "/book build <slug> | /book send <slug> <platform> <chat> | "
                      "/book search-stories <title> | /book follow <url|title> | /book following | "
                      "/book read <slug> [n] | /book next <slug> | /book prev <slug> | "
                      "/book bible <slug> | /book continue <slug> [n] | "
                      "/book fiction <premise> --genre <g> --mode <novel|serial> | "
                      "/book fiction-write <slug> | /book fiction-status <slug> | "
                      "/book serial list | /book serial status <slug>",
             "example": "/book eBPF for system security 8   ·   /book search-stories my vampire system",
             "related": "/books /novel /library"},
    "books": {"what": "Story reader + continuer (alias of /book for reading): "
                      "follow stories on legal archives (Gutenberg, Royal Road, "
                      "Scribble Hub, AO3, Wattpad, Webnovel), read chapters with "
                      "progress tracking, continue past the ending in the story's "
                      "voice, list sources.",
             "usage": "/books read <url|slug> [n] | /books part <slug> [back] | /books contents <slug> | /books export <slug> [pdf|epub|html] | /books continue <slug> [n] | /books sources | /books library",
             "example": "/books read https://www.gutenberg.org/ebooks/84",
             "related": "/book /novel"},
    "library": {"what": "The grand organized library: every book on a class shelf — fiction, novel, story, poetry, any class, each shelf a place per book — under one central library. Bare /library shows the central view; /library shelf <class> shows one class shelf; /library open <slug> opens one book (classes, companions, progress); /library class <slug> <class> puts a book on its shelf; /library search <words> searches the museum and the library in one query; /library send <slug> builds the book's real PDF and sends it here; /library cite <slug> lists the museum artifacts the book cites. The same museum_library tool the brain uses. Plain words work: say \"show my library\" in owner DM. Owner-only.",
             "usage": "/library | /library shelf <class> | /library open <slug> | /library class <slug> <class> | /library search <words> | /library send <slug> | /library cite <slug>",
             "example": "/library shelf fantasy   ·   /library send dragon-codex",
             "related": "/museum /books"},
    "novel": {"what": "Novel continuation engine + story reader: add a novel by name or link "
                      "(candidates when ambiguous), she ingests it whole and digests the bible, "
                      "then continue it past the author's last chapter in its own voice — a "
                      "chapter, a whole planned arc, or complete the novel to its ending. "
                      "Steer with directions, check for new official releases and reconcile "
                      "when the author publishes past the divergence, link novels into one "
                      "universe. Reading covers official and continuation chapters alike.",
             "usage": "/novel add <name|link> [pick n] | /novel search <title> | /novel list | "
                      "/novel status <slug> | /novel read <slug> [chapter] | /novel next <slug> | "
                      "/novel continue <slug> [n] [direction] | /novel continue <slug> unending [n] | "
                      "/novel direction <slug> <id> | /novel arc <slug> [chapters] [direction] | "
                      "/novel arc <slug> write | /novel outline <slug> | "
                      "/novel complete <slug> [direction] | /novel releases <slug> | "
                      "/novel reconcile <slug> [keep_both|adopt_official|merge] | "
                      "/novel universe <slug> | /novel universe link <slug1> <slug2> [as <name>] | "
                      "/novel seed <link> [latest <n>] [head <n>] [title <words>] | "
                      "/novel digest <slug> [chapters] | "
                      "/novel original <premise> [genre] | /novel mode <slug> [mode] | "
                      "/novel style <slug> | /novel feedback <slug> <chapter> <reaction> | "
                      "/novel house | /novel personas [role] | "
                      "/novel persona create <role> <name> [genre] | "
                      "/novel ask <persona> <task> | /novel convene <task> | "
                      "/novel panel <slug> <chapter> | /novel queue [add <persona> <task> | run] | "
                      "/novel debate <topic> | /novel demo [title] | "
                      "/novel scores <slug> | /novel cadence <slug> daily|weekly|off [hour] | "
                      "/novel follow <url|title> | "
                      "/novel sync <slug> | /novel sources | /novel caps",
             "example": "/novel add cultivation online   ·   /novel continue cultivation-online 3",
             "related": "/book /books"},
    "wisdom": {"what": "WisdomKeeper: ask the esoteric corpus (answer + provenance), "
                       "browse the history timeline, or run a guided breathing / "
                       "sitting session right here in chat with timed messages.",
             "usage": "/wisdom ask <query>   |   /wisdom read <work> [chapter] [page]   |   "
                      "/wisdom traditions [tradition]   |   /wisdom seeds   |   "
                      "/wisdom practice list   |   /wisdom practice <session-id>   |   "
                      "/wisdom practice stop   |   "
                      "/wisdom timeline [tradition] [n]   |   /wisdom compare <topic>   |   "
                      "/wisdom status",
             "example": "/wisdom practice box-breathing",
             "related": "/search (general research)"},
    "wis": {"what": "alias of /wisdom.",
            "usage": "/wis <verb…> — same as /wisdom",
            "example": "/wis ask kundalini breathing",
            "related": "/wisdom"},
    "decode": {"what": "Universal Decoder: identifies and decodes almost anything — "
                       "base64/hex/base32/base58/binary, ROT13, leetspeak, URL, "
                       "hashes (with known-secret match), cookies, JWTs, tokens, and "
                       "raw file forensics. Binary results are sent to you as files.",
              "usage": "/decode <data>   |   /decode file:<path>   |   /decode hash <digest>   |   /decode decoders",
              "example": "/decode cGFzc3dvcmQ=",
              "related": "/monitor, nm decode"},
    "cookielab": {"what": "Cookie analysis & handling (the CookieLab): parses a "
                        "Cookie / Set-Cookie header, classifies each cookie "
                        "(session/auth/csrf/tracking/jwt/encoded), fingerprints "
                        "the platforms it implies, decodes opaque values "
                        "(URL, base64, JSON, JWT, hex, gzip), and flags "
                        "cookies missing HttpOnly/Secure. 'ingest' also feeds "
                        "the entities into the knowledge graph.",
             "usage": "/cookielab <cookie-header>   |   /cookielab file:<path>   |   /cookielab ingest <header>",
             "example": "/cookielab PHPSESSID=abc; path=/; HttpOnly; Secure\nJSESSIONID=xyz",
             "related": "/decode, nm cookies"},
    "structure": {"what": "turns a plain-English objective into a structured "
                          "mission brief — intent, ordered subgoals, inputs, "
                          "constraints, acceptance criteria, matching tools, "
                          "and side effects. This is the same brief the "
                          "mission runner plans from, so run it when an "
                          "objective feels too big to just say '/devon do it'.",
             "usage": "/structure <objective>",
             "example": "/structure Build the decoder and verify it against the test corpus",
             "related": "/mission (runs the brief) · /devon"},
    "investigate": {"what": "one-pass investigation pipeline: decode → crack → "
                            "OSINT → knowledge graph. Hand it any artifact — a "
                            "hash, JWT, cookie, URL, encoded blob, or a file — "
                            "and get back what it is, what it decodes to, "
                            "whether it cracks, and who/what it links to.",
                    "usage": "/investigate <hash|jwt|cookie|url|blob|file> [file]",
                    "example": "/investigate 5d41402abc4b2a76b9719d911017c592",
                    "related": "/decode /osint"},
    "monitor": {"what": "Watches a URL or file and alerts you (with a short diff) "
                        "when its content actually changes. Auto-ticked while the bot runs.",
              "usage": "/monitor add <target> [every 300s] [--webhook URL] [--min-gap 60]   |   /monitor alert <ref> [--webhook …] [--min-gap N]   |   /monitor list   |   /monitor tick   |   /monitor rm <ref>",
              "example": "/monitor add https://example.com/status every 300s --webhook https://hooks.example.com/nm --min-gap 300",
              "related": "/schedule, nm monitor"},
    "watcher": {"what": "The proactive watchers (the ``nm watch`` system) in chat: list what is watched, pause one that is noisy, resume one that was paused, read its check history. A watcher alert push carries its own Pause/Resume button for that watcher — the tap runs this command, never a guessed id.",
              "usage": "/watcher | /watcher list | /watcher pause <id|name> | /watcher resume <id|name> | /watcher history <id|name>",
              "example": "/watcher list   ·   /watcher pause w3f9a1c2d4e5   ·   /watcher resume w3f9a1c2d4e5",
              "related": "/monitor /schedule, nm watch"},
    "cipher": {"what": "Real cryptography: AES-256 (PBKDF2) sealed blobs with an "
                       "integrity tag — wrong passphrases and tampered blobs are "
                       "rejected, not returned as garbage.",
              "usage": "/cipher enc <data> with <passphrase>   |   /cipher dec <blob> with <passphrase>   |   /cipher vault put <name> <secret> with <pass>   |   /cipher vault get <name> with <pass>   |   /cipher vault list   |   /cipher vault rm <name> with <pass>",
              "example": "/cipher vault put my-db-secret hunter2 with vaultkey",
              "related": "nm cipher, /decode"},
    "features": {"what": "list or toggle system features: arena, group_posts, proactive_dm, vision, search.",
                 "usage": "/features [name on|off]", "example": "/features arena on",
                 "related": "/arena /power"},
    "arena": {"what": "three arenas, one verb namespace, routed by verb: the content arena (research a topic, stream drafts, review, export, approve builds — Devon's self-improvement arena), PvP (/arena challenge @user duel, /arena raid boss, /arena accept <code>), and the living-world arena (/arena menu|checkin|wallet|clock|work|night|heist|gov|… — seasons, tenant-local day/night, streaks, jobs, nightlife, board game, clean/dirty money, heat, governance, generative daily/seasonal events; global presets, tenant-configurable, each group its own world). The 43 core + 60 department living-world primaries also run directly as /arena_<verb>. Not to confuse: /game arena = combat arena (the arena game), a different table from /arena.",
              "usage": "/arena [challenge @user|raid|accept <code>] · /arena [status|run [topic]|topics|stream [n]|export [n]|approve <id>|deny <id>] · /arena [menu|checkin|wallet|clock|<living-verb> …] · /arena_<verb> …",
              "example": "/arena menu · /arena checkin · /arena challenge @user · /arena run llama fine-tuning",
              "related": "/arena_home · /features /research · /game arena · /pvp"},
    "trial": {"what": "plan / store / send trial-account signups you asked for (stored encrypted; as many accounts per service as you want — only your own /account config cap can refuse, labelled owner-configured); full auto signups (forms, CAPTCHA solver, temp email/SMS) with a persona confirmation gate you can pre-authorize standingly (/account config auto-confirm on).",
              "usage": "/trial [list|start <p>|assist <p> [--yes] [force-new] [persona] [name-shape=realistic|disposable] [name=First_Last]|signup <p>|confirm <token>|status|sms [country]|sms code|inbox <service>|save <p> <login> <pass>|send <p>|rm <p>]",
              "example": "/trial list", "related": "/say"},
    "takeover": {"what": "take over Devon's live browser yourself — the same live page she is driving, same cookies, same login. Bare /takeover lists active sessions; /takeover <url> opens a live tab and runs the challenge ladder (self-solve first, takeover last); /takeover <session> takes over a live session by name, parking any run driving it until you tap Done or the link expires. Owner-only.",
                 "usage": "/takeover | /takeover <url> | /takeover <session>",
                 "example": "/takeover",
                 "related": "/browser /computer"},
    "fleet": {"what": "The browser fleet: hand Devon a link and she fans it out in parallel to your independent own/disposable test accounts — each its own isolated browser session, fingerprint and lane, owner lane first, verified per account with true failure labels. Intent grammar rides the same command (click/fill/check/read clauses; password fields take secret:// refs only, never plaintext). Subverbs: health, stop [all|<account>] (instant kill-switch), resume, jobs, accounts, add/remove (owner registers accounts, no attestation gate), demo (labelled fake-driver proof). Until a real driver is wired at boot it answers an honest setup card naming what is missing — it never fakes live browsing. Owner-only on every surface; the reply routes private from groups.",
               "usage": "/fleet <url> [intent] [accounts a,b|all] [lane owner|background] · /fleet health · /fleet stop [all|<account>] · /fleet resume · /fleet jobs · /fleet accounts · /fleet add <id> [kind] [region en-NG] [password=secret://…] · /fleet remove <id> · /fleet demo",
               "example": "/fleet https://example.com/login click \"Sign in\" accounts main,test",
               "related": "/browser /webnav /takeover"},
    "webnav": {"what": "Non-visual web navigation — the DomDriver over a real headless Chromium: read a page as a structured accessibility tree, find a control by role / name, click / fill / select / check / submit by stable ref, selector or text, wait for a selector / text / URL, run JS, extract structured tables / headings / links / forms / text. One command = one browser session, so a whole flow runs in one go. No login anywhere; login / challenge walls are named, never crossed. (The `webnav` brain tool and `nm browse webnav` CLI drive the same driver.) Owner only.",
               "usage": "/webnav <url> [observe | extract [kind] | find [role] <name> | click <target> | fill <target> = <value> | select <target> = <value> | check|uncheck <target> | submit [target] | press <key> | wait text <text> | wait url <pattern> | eval <js> | back|forward|reload | box <ref> | scroll [up|down|top]]",
               "example": "/webnav https://example.com extract links",
               "related": "/browser /takeover"},
    "identity": {"what": "the profile bank for signups: your name/email/phone stored once, used by account creation flows.",
              "usage": "/identity [show|set <name|email|phone> <value>|clear]",
              "example": "/identity set name Death", "related": "/trial"},
    "game": {"what": "the social game engine — 51 games across DM, group and "
                     "channel, with a shared economy, items and leaderboards. "
                     "Works for every participant in every chat; in a group a "
                     "new player is seated the moment they speak.",
             "usage": "/game [list|<name>|quit|join|leaderboard [game]|stats "
                      "[name]|balance|shop [buy <item>]|jam|league|tournament "
                      "[create|join|start|result|predict]]",
             "example": "/game trivia  ·  /game mafia (group)  ·  "
                        "/game leaderboard",
             "related": ""},
    "math": {"what": "Math Class — procedurally generated maths by tier "
                     "(easy → impossible), adaptive tiers, duels, streaks, "
                     "teaching and a leaderboard. A game: works in groups "
                     "for everyone, in DMs for the owner.",
             "usage": "/math · /math easy|medium|hard|expert|master|impossible · "
                      "/math answer <answer> · /math leaderboard · /math streak · "
                      "/math daily · /math duel <opponent> · /math duel "
                      "(matchmaking queue) · /math duel open · "
                      "/math join <code> · "
                      "/math duel_answer <answer> · /math set · "
                      "/math teach <explanation> · "
                      "/math upvote · /math balance · "
                      "/math league [new|join|begin|fixtures|answer|settle|standings|close]",
             "example": "/math  ·  /math answer 42  ·  /math duel @ada",
             "related": "/game · /duel"},
    "npc": {"what": "the living cast — NPCs with personality, memory, mood "
                    "and knowledge boundaries, per game. They remember your "
                    "conversations and react to what happens.",
            "usage": "/npc list · /npc talk <name> <message> · "
                     "/npc mood <name>",
            "example": "/npc list  ·  /npc talk Marlowe \"any advice?\"",
            "related": "/dm · /game"},
    "charagent": {"what": "persistent character agents — they converse, "
                         "remember, and play games with Devon as fellow "
                         "agents, not scripted NPCs. Foundation for podcast "
                         "hosts and room participants.",
            "usage": "/charagent list · /charagent create <name> [trait=0.8] · "
                     "/charagent talk <name> <message> · "
                     "/charagent lora <name> [path|none] · "
                     "/charagent face <name> [ref|none] · "
                     "/charagent swap <name> <image> · "
                     "/charagent play <game> <names...> · /charagent forget <name>",
            "example": "/charagent create Zara witty=0.9  ·  "
                       "/charagent play auction Zara Kilo",
            "related": "/npc · /game"},
    "dm": {"what": "the game master's persona — the narrator's mood for "
                   "the current game. Grim, whimsical, epic, deadpan or "
                   "neutral; it shapes how scenes are described.",
           "usage": "/dm mood [grim|whimsical|epic|deadpan|neutral]",
           "example": "/dm mood grim",
           "related": "/npc · /game"},
    "inventory": {"what": "your persistent equipment & consumables — arena "
                          "gear bought from /game shop. Swords and armor "
                          "never vanish: they wear with use, break at 0 "
                          "durability, and can be repaired.",
                  "usage": "/inventory",
                  "example": "/inventory",
                  "related": "equip, unequip, repair, shop"},
    "equip": {"what": "wear a piece of gear into battle — its attack/defense "
                      "applies in the arena immediately.",
              "usage": "/equip <gear>",
              "example": "/equip katana_epic",
              "related": "inventory, unequip, repair"},
    "unequip": {"what": "take gear off (one slot, or everything).",
                "usage": "/unequip [slot]",
                "example": "/unequip weapon  ·  /unequip",
                "related": "equip, inventory"},
    "repair": {"what": "restore a broken or worn piece of gear to full "
                       "durability, for coins.",
                "usage": "/repair <gear>",
                "example": "/repair katana_epic",
                "related": "inventory, equip"},
    "level": {"what": "your persistent progression — XP, level, and the "
                      "stat growth each level brings to the arena. Every "
                      "finished game pays XP; arena wins pay the most.",
              "usage": "/level",
              "example": "/level",
              "related": "inventory, game"},
    "skill": {"what": "learnable battle skills — martial arts for the "
                      "arena. Active skills are cast mid-fight with "
                      "skill <name>; passives are always on. Learning "
                      "costs coins and may need a level.",
              "usage": "/skill [learn <name>] [combos]",
              "example": "/skill  ·  /skill learn dragon_punch  ·  /skill combos",
              "related": "level, inventory, game"},
    "title": {"what": "earnable titles — flair worn next to your name. "
                      "Unlocked through arena achievements and milestones. "
                      "Some titles grant battle buffs.",
              "usage": "/title [set <name>]",
              "example": "/title  ·  /title set dragonslayer",
              "related": "skill, level, game"},
    "stats": {"what": "RPG attributes — strength (attack), stamina "
                      "(HP/defense), mana (skill fuel), intelligence "
                      "(skill power + combo luck). Each level grants "
                      "points to spend.",
              "usage": "/stats [<attribute> [points]]",
              "example": "/stats  ·  /stats strength 2",
              "related": "skill, level, title"},
    "daily": {"what": "the daily hunt — win any arena battle today for "
                      "double XP. One hunt per day.",
              "usage": "/daily",
              "example": "/daily",
              "related": "game, skill, title"},
    "mastery": {"what": "per-game mastery tiers — every non-arena game "
                        "tracks a rank (Novice → Legend, with game-specific "
                        "names) from your wins, games played, and best "
                        "score. Tiers unlock harder sudoku boards, bigger "
                        "gomoku boards, the 2048 marathon, long hangman "
                        "words, trivia sudden death.",
                "usage": "/mastery [game]",
                "example": "/mastery  ·  /mastery sudoku",
                "related": "game, daily, title"},
    "gift": {"what": "send coins, gear, or shop items to another player. "
                     "Two-step with confirmation so nothing moves by "
                     "accident; gifts expire after 5 minutes.",
             "usage": "/gift @name <coins|gear|item> · /gift confirm|cancel|history",
             "example": "/gift @ada 100  ·  /gift @ada katana_rare",
             "related": "game, inventory, level"},
    "mind": {"what": "the Core Mind — the always-on layer that turns a "
                    "natural-language goal into routed work: research swarm, "
                    "builder, browser, downloader, missions, games, "
                    "orchestrator. /mind <goal> forces the routing and shows "
                    "its reasoning; /mind status shows live jobs, pending "
                    "clarifications and the last objective.",
            "usage": "/mind [status|clear|<goal>]",
            "example": "/mind research the history of jazz  ·  /mind status",
            "related": "/profile · /task · /swarm · /game"},
    "wordchain": {"what": "word chain — each word must start with the last letter of the previous one; the house breaks dead ends. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/wordchain", "example": "/wordchain",
             "related": "/game list · /game leaderboard wordchain · /game quit"},
    "hangman": {"what": "hangman — the house picks a word, you send letters one at a time; the board draws as you miss. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns. Add 'daily' for the Word of the Day — same word for everyone, all day.",
             "usage": "/hangman [daily]", "example": "/hangman daily",
             "related": "/game list · /game leaderboard hangman · /game quit"},
    "numberguess": {"what": "number guess — the house thinks of a number, you narrow the range. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/numberguess", "example": "/numberguess",
             "related": "/game list · /game leaderboard numberguess · /game quit"},
    "two_truths": {"what": "two truths and a lie — everyone posts three claims, the table votes for the lie. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/two_truths", "example": "/two_truths",
             "related": "/game list · /game leaderboard two_truths · /game quit"},
    "wyrr": {"what": "wyrr — the house poses, the table picks, everyone sees who's who. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/wyrr", "example": "/wyrr",
             "related": "/game list · /game leaderboard wyrr · /game quit"},
    "spy": {"what": "spy — everyone gets a word but one of you gets a fake; find the spy. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/spy", "example": "/spy",
             "related": "/game list · /game leaderboard spy · /game quit"},
    "auction": {"what": "auction — the table bids its points up for what the house puts on the block. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/auction", "example": "/auction",
             "related": "/game list · /game leaderboard auction · /game quit"},
    "trivia": {"what": "trivia royale — timed trivia rounds, the table races the clock and each other. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/trivia", "example": "/trivia",
             "related": "/game list · /game leaderboard trivia · /game quit"},
    "mafia": {"what": "mafia — town vs mafia with a night phase; the house runs the lynch and the kills. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/mafia", "example": "/mafia",
             "related": "/game list · /game leaderboard mafia · /game quit"},
    "king": {"what": "king of the hill — climb the hill and defend your spot from challengers. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/king", "example": "/king",
             "related": "/game list · /game leaderboard king · /game quit"},
    "story": {"what": "story chain — one sentence each, the story grows, the house judges the arc. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/story", "example": "/story",
             "related": "/game list · /game leaderboard story · /game quit"},
    "rpg": {"what": "rpg adventure — a shared dungeon crawl: the house sets the scene, the table decides. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/rpg", "example": "/rpg",
             "related": "/game list · /game leaderboard rpg · /game quit"},
    "market": {"what": "market game — the in-chat market turns into a game of spending and sniping (10 rounds, buy low, sell high). Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns. (Was /shop — renamed 2026-12-11: /game shop is the coin shop.)",
             "usage": "/market", "example": "/market",
             "related": "/game list · /game leaderboard market · /game quit"},
    "duel": {"what": "quiz duel — one-on-one rapid-fire questions, best of the round wins. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns. Not the combat duel — that's /pvp (or /arena challenge @user). Not the math duel — that's /math duel.",
             "usage": "/duel", "example": "/duel",
             "related": "/game list · /game leaderboard duel · /game quit · /quizduel · /pvp · /math duel"},
    "quizduel": {"what": "quiz duel — alias of /duel: one-on-one rapid-fire questions, best of the round wins.",
             "usage": "/quizduel", "example": "/quizduel",
             "related": "/duel · /game list · /game leaderboard duel · /game quit"},
    "pvp": {"what": "pvp — 1v1 combat against another human: your level, gear, and learned skills all fight. Start a lobby in a group "
                   "(/pvp), or challenge DM-to-DM (/pvp @user, /arena challenge @user). 120s per move; stall 3× and you forfeit.",
             "usage": "/pvp [@user]", "example": "/pvp @user",
             "related": "/game list · /game leaderboard pvp · /arena challenge @user"},
    "raid": {"what": "raid — team up against a raid boss: massive HP, cleaves the party every 3rd round, enrages at 30% HP. "
                   "Loot splits by damage dealt. Start it in a group; hunters join with /game join.",
             "usage": "/raid", "example": "/raid",
             "related": "/game list · /game leaderboard raid · /arena raid"},
    "case": {"what": "the case — a cooperative investigation: clues drop, the table reasons together. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/case", "example": "/case",
             "related": "/game list · /game leaderboard case · /game quit"},
    "world": {"what": "world — a continuing town that never ends, it just grows. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/world", "example": "/world",
             "related": "/game list · /game leaderboard world · /game quit"},
    "escape": {"what": "escape room — 4 locks, 3 strikes each, the table breaks out together. Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/escape", "example": "/escape",
             "related": "/game list · /game leaderboard escape · /game quit"},
    "political": {"what": "political — 3 elections: pledge, campaign, vote, be mayor (groups). Start it from any chat; while it's live, "
                   "plain messages are moves and the engine owns the turns.",
             "usage": "/political", "example": "/political",
             "related": "/game list · /game leaderboard political · /game quit"},
    "news": {"what": "the news department: /news tech (any category) live headlines composed across outlets, search <topic> any topic, trending story clusters ranked by corroboration, sources the feed catalog; run/briefing digests the latest, brief shows what is held undelivered, poll fetches without pushing, status is delivery/interest health, interest/pin/unpin steer what counts, target/original control translation.",
             "usage": "/news [run [n]|briefing|poll|brief|status|<category>|search <topic>|trending [category]|sources [category]|interest|pin <topic>|unpin <topic>|target [<code>|on|off] [for <scope>]|original [on|off]]", "example": "/news tech",
             "related": "/research · /pulse"},
    "briefing": {"what": "The stored morning briefing, re-opened on demand: today's briefing again, any past date's, or the list of recent ones — each marked read or unread. A briefing push carries its own Open / Mark-read buttons for that briefing's date. Opening a briefing marks it read; marking read without opening dismisses it from the unread list. (Not the news digest — that is /news run.)",
             "usage": "/briefing | /briefing today | /briefing open <date YYYY-MM-DD|id> | /briefing read <date YYYY-MM-DD|id> | /briefing list",
             "example": "/briefing   ·   /briefing open 2026-12-10   ·   /briefing read 2026-12-10   ·   /briefing list",
             "related": "/news · /pulse · /notify"},
    "translate": {"what": "translate anything: text you type, a message you reply to, or a link (you get the article translated, as a gist when it's long). News and briefings already arrive in your language automatically — this is the on-demand form. The ladder: a local model when this machine carries one, then the brain, then free provider endpoints, each health-tracked; if every rung is down you get the original text, plainly marked as untranslated.",
             "usage": "/translate [to <lang>] <text> · /translate <url> · /translate (as a reply) · /translate lang <code> · /translate status", "example": "/translate Bonjour le monde",
             "related": "/news · /pulse · /tts"},
    "tl": {"what": "alias of /translate.",
            "usage": "/tl [to <lang>] <text…> — same as /translate",
            "example": "/tl es Good morning",
            "related": "/translate"},
    "steal": {"what": "claim media into Devon's own GIF/sticker library: reply to a sticker, GIF, animation or video with /steal and she keeps it (tagged with any words you add), ready to fire back on the right moment. In groups she only collects where her bot systems are claimed (§33).",
              "usage": "/steal [tags] (as a reply to media)",
              "example": "/steal (replying to a sticker) funny dance",
              "related": "/gif · /sticker · /emoji"},
    "sticker": {"what": "the sticker maker: words or an emoji become a real 512×512 sticker; reply to an image to make it a sticker, or to a short video/GIF for an animated one.",
                "usage": "/sticker <text> · /sticker (as a reply to an image or video)",
                "example": "/sticker no wahala",
                "related": "/steal · /convert · /gif"},
    "create": {"what": "procedural creation: the brief becomes an executable description — an emoji-studio composition, a Scene3D document, or a motion explainer spec — that her own renderers execute; the output is inspected (decodable, right size, not blank) and the description is repaired and re-rendered when inspection finds a defect, every repair journaled. STRICT: no generation model is ever used on this path — a description that cannot be made to render fails honestly with its inspection evidence.",
                "usage": "/create <brief> · /create scene <brief> · /create motion <brief>",
                "example": "/create a gold heart with sparkles   ·   /create scene a red cube   ·   /create motion how rain forms",
                "related": "/sticker · /emoji · /stylepin"},
    "convert": {"what": "media conversions on the replied file, riding the house ffmpeg organ: sticker→MP4, GIF→MP4, MP4→GIF, MP4→MP3, MP3→video (waveform), image→sticker, video→sticker, sticker→image (/toimg), audio→voice-note (/tovn), photo enhance (/remini, classical Lanczos+unsharp — not a neural model). In a group, /convert with an amount is the currency exchange instead: games coins ⇄ that group's sparks at the week's floating rate.",
                "usage": "/convert <name> (as a reply to media) · /convert lists the names",
                "example": "/convert mp4-to-mp3",
                "related": "/sticker · /steal"},
    "gif": {"what": "a GIF for the moment, from Devon's own library first (it grows from steals and sends) and then her GIF providers, health-checked like every source. The admin words draw the admin visuals from the same set — /gif mute|ban|kick|warn|unmute|unban serves the visual the matching admin command answers with, never an unrelated reaction.",
            "usage": "/gif <what you're feeling>",
            "example": "/gif celebration dance",
            "related": "/steal · /sticker · /emoji"},
    "emoji": {"what": "the FULL Unicode emoji table — every emoji that exists, named and keyworded, including rare ones some phones can't render. Search by meaning, or hand her an emoji and she'll name it (ZWJ sequences included). And what the table DOESN'T have, she creates FOR REAL: /emoji make <words> authors a custom emoji of her own — her art at 100×100, registered in her Telegram custom-emoji pack where the surface allows, living in /customemoji with a unicode fallback (a search no single emoji covers creates one too). Emoji are not stickers: /emoji sticker <words> is the sticker maker, named for what it makes.",
              "usage": "/emoji <words> · /emoji <an emoji> · /emoji make <words> · /emoji sticker <words>",
              "example": "/emoji make a cat riding a rocket",
              "related": "/customemoji · /emojiart · /react · /sticker"},
    "emojiart": {"what": "emoji art — pictures as TEXT: a photo becomes braille dot art (padded with braille blanks so the grid holds in chat), ASCII ramp art, or an emoji mosaic; she draws described subjects in dots; her own combo library serves kaomoji, combos and small art by topic, and grows by her drawing and your saves (never bulk-copied). Remix verbs reshape the last piece; the fancy styler restyles words in Unicode font variants.",
                 "usage": "/emojiart dot|ascii|mosaic (reply to a picture or paste its link) · draw <subject> · combo <topic> · fancy <style> <words> · remix invert|mirror|smaller|bigger|ascii|braille|mosaic · save <name>",
                 "example": "/emojiart draw a sleepy cat",
                 "related": "/emoji · /customemoji · /sticker"},
    "customemoji": {"what": "Devon's own custom emoji set: named entries with a unicode face everywhere, platform custom refs where a platform carries them, and sticker art. Registered glyphs weave into her Telegram text as animated custom emoji (Telegram gates the sending on the bot's eligibility — /customemoji status says which state she's in). Whole packs join the set with import. Curated by the owner (or group admins).",
                    "usage": "/customemoji list · status · add <name> <emoji> · ref <name> <platform> <ref> · show <name> · import <pack name> · remove <name>",
                    "example": "/customemoji add devon 🥷",
                    "related": "/emoji · /sticker"},
    "react": {"what": "Devon reacts to the message you reply to — name an emoji or let her pick from the moment. Telegram bots use the standard reaction set; the userbot takes any emoji; on WhatsApp both bridge engines carry the verb (the reaction key is built from the bridge's own memory — a message it never saw refuses honestly), the act is Devon's on your personal account there: your standing stop halts it, and it lands in the personal journal. Reacting again with the same emoji removes it — WhatsApp's own toggle.",
              "usage": "/react [emoji] (as a reply)",
              "example": "/react 🔥",
              "related": "/emoji · /gif · /forward · /statusreact"},
    "setsticker": {"what": "save a quoted sticker into this chat's collection — yours in a DM, the group's shared collection in a group (any member may save; the collection is tenant-scoped, never owner-only). Name it, tag it, file it in a pack; duplicates dedupe by content.",
                "usage": "/setsticker [name] [#tag …] [pack:<pack>] (quote a sticker)",
                "example": "/setsticker gato #fofo pack:animais",
                "related": "/liststickers · /delsticker · /stickreact"},
    "salvarfig": {"what": "alias of /setsticker (Portuguese surface, same collection).",
                "usage": "/salvarfig [nome] [#tag …] [pack:<pack>] (responda a uma figurinha)",
                "example": "/salvarfig gato #fofo",
                "related": "/listarfig · /setsticker"},
    "liststickers": {"what": "list this chat's saved stickers — the group's shared collection in a group, yours in a DM — optionally one pack or a search query.",
                "usage": "/liststickers [pack:<pack>|query]",
                "example": "/liststickers pack:animais",
                "related": "/setsticker · /stickreact"},
    "listarfig": {"what": "alias of /liststickers (Portuguese surface, same collection).",
                "usage": "/listarfig [pack:<pack>|busca]",
                "example": "/listarfig animais",
                "related": "/salvarfig · /liststickers"},
    "delsticker": {"what": "delete a saved sticker from this chat's collection by id or name. In a group only the person who saved it or a group admin may delete — the refusal says so plainly.",
                "usage": "/delsticker <id|name>",
                "example": "/delsticker gato",
                "related": "/liststickers · /setsticker"},
    "stickreact": {"what": "react to the quoted message with a cycling sequence of saved stickers (one pack, one named sticker, or the whole collection). The count is capped by the department and a capped run says so; the target must be quoted.",
                "usage": "/stickreact [count] [pack:<pack>|name] (quote the target)",
                "example": "/stickreact 5 pack:animais",
                "related": "/reactmsg · /liststickers"},
    "reactmsg": {"what": "react to the quoted message with an emoji sequence, cycling the emoji you name. The count is capped by the department and a capped run says so; the target must be quoted.",
                "usage": "/reactmsg [count] <emoji…> (quote the target)",
                "example": "/reactmsg 3 🔥 🎂",
                "related": "/stickreact · /react"},
    "theme": {"what": "this chat's shared WhatsApp theme: list presets, set one by name, set a solid colour (light, optionally dark, optionally doodles), clear, undo, or check. In a group/channel any admin may set it (not owner-only); in a DM either party may. A sent theme is sent-unverified at best — WhatsApp never confirms application, and the reply says which state it is in.",
                "usage": "/theme [list|<preset>|<#RRGGBB> [#RRGGBB] [doodle|no-doodle]|clear|undo|check]",
                "example": "/theme emerald",
                "related": "/bubblecolor · /wallpaper · /themecheck"},
    "bubblecolor": {"what": "set this chat's bubble (colour-scheme) colour by preset name or hex. Same authority as /theme: group admins in a group, either party in a DM.",
                "usage": "/bubblecolor <preset|#RRGGBB>",
                "example": "/bubblecolor #1F7A5C",
                "related": "/theme · /themecheck"},
    "wallpaper": {"what": "set this chat's wallpaper: attach or quote an image, pick a stock/animated wallpaper by id, adjust dim, or clear back to default. Same authority as /theme.",
                "usage": "/wallpaper [dim <0..1|NN%>|stock <id> [dim]|animated <id> [dim]|clear] (attach an image to set it)",
                "example": "/wallpaper dim 30%",
                "related": "/theme · /themecheck"},
    "themecheck": {"what": "the recorded theme for this chat, who set it, the authority checklist for changing it, the last attempt's outcome, and the route's declared capability. Recorded state only — WhatsApp has no theme query verb, so the live theme is never claimed as read back.",
                "usage": "/themecheck",
                "example": "/themecheck",
                "related": "/theme · /wallpaper"},
    "audiosticker": {"what": "build a sticker with sound: send /audiosticker, then a photo, then audio within 60 seconds — or caption a video with /audiosticker and it builds automatically. Pack identity is per tenant. On Telegram (no combined sticker+audio message) it degrades honestly: video sticker plus a paired voice note.",
                "usage": "/audiosticker [cancel|status|pack \"Name\" \"Author\"]",
                "example": "/audiosticker pack \"Devon Sounds\" \"Stephanie\"",
                "related": "/saudio · /setsticker"},
    "saudio": {"what": "alias of /audiosticker — same session, same pack identity.",
                "usage": "/saudio [cancel|status|pack \"Name\" \"Author\"]",
                "example": "/saudio",
                "related": "/audiosticker"},
    "birthday": {"what": "one person's birthday in this tenant, consent-first: recording your own opts you in; recording someone else's stays pending and invisible until they opt in. Granular grants ride along — --groups (group banners), --age (show turning age), --wishes (receive scheduled wishes). Consent changes and erasure belong to the person themselves (or a group admin).",
                "usage": "/birthday add <id> <YYYY-MM-DD|--MM-DD> [name] [--groups] [--age] [--wishes] · /birthday show|opt-in|opt-out|forget <id> · /birthday wish <id> <message…>",
                "example": "/birthday add me 1990-05-17 Stephanie --groups --wishes",
                "related": "/birthdays"},
    "bday": {"what": "alias of /birthday — same tenant, same consent rules.",
                "usage": "/bday [add|show|opt-in|opt-out|wish|forget] …",
                "example": "/bday show me",
                "related": "/birthday · /birthdays"},
    "birthdays": {"what": "opted-in birthdays coming up in this tenant (in a group, only people who granted group sharing). Today and banner forms included; the banner works for groups of any size and carries cake reaction/sticker intents for today's people.",
                "usage": "/birthdays [upcoming [days]|today|banner]",
                "example": "/birthdays upcoming 14",
                "related": "/birthday"},
    "bdays": {"what": "alias of /birthdays — same tenant, same consent filter.",
                "usage": "/bdays [upcoming [days]|today|banner]",
                "example": "/bdays today",
                "related": "/birthdays · /birthday"},
    "richmsg": {"what": "rich messages from the catalogued department: button cards, polls, locations, templates, and the full kind catalog with its provenance stated (proto field claims are unverified until a route re-verifies them). Non-commerce specs preview and record on the transport seam; commerce always goes through the confirmation flow.",
                "usage": "/richmsg [catalog] · /richmsg buttons <body> | <btn> | <btn>… (quick-reply/CTA/list/native-flow specs, bound taps) · /richmsg poll <question> | <opt> | <opt>… · /richmsg location <lat> <lon> [name…] · /richmsg template <name> [lang] [params…]",
                "example": "/richmsg poll Lunch where? | Sushi | Pizza | Home",
                "related": "/card"},
    "card": {"what": "a creative payment-style card, designed for you — always labelled NOT A REAL PAYMENT REQUEST in-card, preview only: nothing is sent and no payment is requested. Amounts are exact minor units; the label cannot be stripped.",
                "usage": "/card <amount> <currency> [note…]",
                "example": "/card 250.00 USD thanks for lunch",
                "related": "/richmsg"},
    # wave 28: living-world arena primaries (also /arena <verb>)
    "arena_home": {"what": "Living-world home menu (clock, season, wallet). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_home· /arena home',
                "example": "/arena home",
                "related": "/arena_home · /arena"},
    # wave 57: deep living-seasonal primaries (also /arena
    # seasonal_<verb> and /arena seasonal <verb>; deep doors
    # behind the seasonal menu's Deeper year button)
    "arena_seasonal_arc": {"what": "The generated multi-day festival arc for a live observance: anticipation-to-afterglow chapters with a quest chain, completed in order (catch-up allowed, future chapters never). Bare shows your progress; advance completes today's chapter and banks its reward through the group ledger.",
                "usage": "/arena_seasonal_arc [observance] [advance] · /arena seasonal_arc · /arena seasonal arc",
                "example": "/arena_seasonal_arc christmas_eve advance",
                "related": "/arena_seasonal · /arena_seasonal_combo · /arena_seasonal_countdown"},
    "arena_seasonal_combo": {"what": "When holidays from different calendars coincide, they fuse into one combo celebration with clamped combined effects and a cross-tradition bonus. Bare shows today's combo (or honestly none); join banks it exactly once.",
                "usage": "/arena_seasonal_combo [join] · /arena seasonal_combo · /arena seasonal combo",
                "example": "/arena_seasonal_combo join",
                "related": "/arena_seasonal · /arena_seasonal_arc · /arena_seasonal_economy"},
    "arena_seasonal_personal": {"what": "Personal observances your group keeps — birthdays, anniversaries, custom days. Add your own (private stays private, birth year hidden unless show_age), celebrate today's exactly once, remove your own (room admins may remove any).",
                "usage": "/arena_seasonal_personal [add <kind> <MM-DD> <label> [private] [show_age] | celebrate [id] | remove <id>] · /arena seasonal_personal",
                "example": "/arena_seasonal_personal add birthday 12-24 Ada",
                "related": "/arena_seasonal · /arena_seasonal_countdown · /birthday"},
    "arena_seasonal_economy": {"what": "Today's seasonal economy packet: how the living year bends market prices per category and the guild bonus, clamped and expiring at your tenant-local midnight. A quiet day says so honestly.",
                "usage": "/arena_seasonal_economy · /arena seasonal_economy · /arena seasonal economy",
                "example": "/arena_seasonal_economy",
                "related": "/arena_seasonal · /arena_markets · /arena_guild"},
    "arena_seasonal_countdown": {"what": "Countdown and anticipation notices coming in your living year — the notice ladder for each observance in your timezone, fired exactly once by the seasonal tick (catch-up collapses, never floods).",
                "usage": "/arena_seasonal_countdown [days] · /arena seasonal_countdown · /arena seasonal countdown",
                "example": "/arena_seasonal_countdown 60",
                "related": "/arena_seasonal · /arena_seasonal_next · /arena_seasonal_calendar"},
    "arena_seasonal_chain": {"what": "Your seeded random-event chain across consecutive days: claim today's link in order, finish for the finale bonus; a missed day breaks the chain and the next claim restarts it honestly.",
                "usage": "/arena_seasonal_chain [claim] · /arena seasonal_chain · /arena seasonal chain",
                "example": "/arena_seasonal_chain claim",
                "related": "/arena_seasonal · /arena_seasonal_random · /arena_seasonal_arc"},
    "arena_seasonal_traditions": {"what": "Which calendars this group lives by: every tradition on/off for this tenant. Viewing is open to everyone; toggling is this room's owner/admin law and persists per group, winning over config.",
                "usage": "/arena_seasonal_traditions [on|off <tradition>] · /arena seasonal_traditions · /arena seasonal traditions",
                "example": "/arena_seasonal_traditions on jewish",
                "related": "/arena_seasonal · /arena_seasonal_calendar · /arena_config"},
    "arena_checkin": {"what": "Daily check-in streak (tenant-local day). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_checkin· /arena checkin',
                "example": "/arena checkin",
                "related": "/arena_home · /arena"},
    "arena_wallet": {"what": "Wallet clean/dirty, bank, heat. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_wallet· /arena wallet',
                "example": "/arena wallet",
                "related": "/arena_home · /arena"},
    "arena_deposit": {"what": "Deposit clean money to bank. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_deposit <amount|all>· /arena deposit <amount|all>',
                "example": "/arena deposit",
                "related": "/arena_home · /arena"},
    "arena_withdraw": {"what": "Withdraw from bank. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_withdraw <amount|all>· /arena withdraw <amount|all>',
                "example": "/arena withdraw",
                "related": "/arena_home · /arena"},
    "arena_interest": {"what": "Claim daily bank interest. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_interest· /arena interest',
                "example": "/arena interest",
                "related": "/arena_home · /arena"},
    "arena_launder": {"what": "Launder dirty money (fee + heat). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_launder <amount|all>· /arena launder <amount|all>',
                "example": "/arena launder",
                "related": "/arena_home · /arena"},
    "arena_shield": {"what": "Buy robbery protection. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_shield· /arena shield',
                "example": "/arena shield",
                "related": "/arena_home · /arena"},
    "arena_work": {"what": "Work a day shift (promotions, tax withheld). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_work [job]· /arena work [job]',
                "example": "/arena work",
                "related": "/arena_home · /arena"},
    "arena_jobs": {"what": "Job ladder and your level. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_jobs· /arena jobs',
                "example": "/arena jobs",
                "related": "/arena_home · /arena"},
    "arena_rent": {"what": "Claim property rent. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_rent· /arena rent',
                "example": "/arena rent",
                "related": "/arena_home · /arena"},
    "arena_night": {"what": "Nightlife menu. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_night· /arena night',
                "example": "/arena night",
                "related": "/arena_home · /arena"},
    "arena_club": {"what": "Enter the club. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_club· /arena club',
                "example": "/arena club",
                "related": "/arena_home · /arena"},
    "arena_bottle": {"what": "Buy a bottle (prestige + spray bonus). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_bottle <bottle>· /arena bottle <bottle>',
                "example": "/arena bottle",
                "related": "/arena_home · /arena"},
    "arena_party": {"what": "Host or join a party. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_party [host|join <id>]· /arena party [host|join <id>]',
                "example": "/arena party",
                "related": "/arena_home · /arena"},
    "arena_spray": {"what": "Spray money on the party. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_spray <amount>· /arena spray <amount>',
                "example": "/arena spray",
                "related": "/arena_home · /arena"},
    "arena_hustle": {"what": "Hustle for dirty money (heat). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_hustle· /arena hustle',
                "example": "/arena hustle",
                "related": "/arena_home · /arena"},
    "arena_heist": {"what": "Heist crew menu. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_heist· /arena heist',
                "example": "/arena heist",
                "related": "/arena_home · /arena"},
    "arena_heist_start": {"what": "Start a co-op heist lobby. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_heist_start <target>· /arena heist_start <target>',
                "example": "/arena heist_start",
                "related": "/arena_home · /arena"},
    "arena_heist_join": {"what": "Join heist with a role. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_heist_join <role>· /arena heist_join <role>',
                "example": "/arena heist_join",
                "related": "/arena_home · /arena"},
    "arena_heist_go": {"what": "Run the heist. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_heist_go· /arena heist_go',
                "example": "/arena heist_go",
                "related": "/arena_home · /arena"},
    "arena_rob": {"what": "Rob a wallet (bank is safe, shields bite). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_rob <member>· /arena rob <member>',
                "example": "/arena rob",
                "related": "/arena_home · /arena"},
    "arena_snitch": {"what": "Tip enforcement off (fee, raid odds, reward). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_snitch <member>· /arena snitch <member>',
                "example": "/arena snitch",
                "related": "/arena_home · /arena"},
    "arena_markets": {"what": "Crypto/forex/stocks prices (24/7). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_markets· /arena markets',
                "example": "/arena markets",
                "related": "/arena_home · /arena"},
    "arena_buy": {"what": "Buy an asset with clean money. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_buy <asset> <units>· /arena buy <asset> <units>',
                "example": "/arena buy",
                "related": "/arena_home · /arena"},
    "arena_sell": {"what": "Sell an asset (tax on profit). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_sell <asset> <units>· /arena sell <asset> <units>',
                "example": "/arena sell",
                "related": "/arena_home · /arena"},
    "arena_portfolio": {"what": "Holdings and P&L. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_portfolio· /arena portfolio',
                "example": "/arena portfolio",
                "related": "/arena_home · /arena"},
    "arena_property": {"what": "Rent property. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_property [buy <tier>|sell <id>]· /arena property [buy <tier>|sell <id>]',
                "example": "/arena property",
                "related": "/arena_home · /arena"},
    "arena_season": {"what": "Season, leaderboard, archive. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_season· /arena season',
                "example": "/arena season",
                "related": "/arena_home · /arena"},
    "arena_gov": {"what": "Government menu. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_gov· /arena gov',
                "example": "/arena gov",
                "related": "/arena_home · /arena"},
    "arena_citizen": {"what": "Register as a citizen. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_citizen <region>· /arena citizen <region>',
                "example": "/arena citizen",
                "related": "/arena_home · /arena"},
    "arena_offices": {"what": "President/governors and terms. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_offices· /arena offices',
                "example": "/arena offices",
                "related": "/arena_home · /arena"},
    "arena_nominate": {"what": "Stand for office. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_nominate <office>· /arena nominate <office>',
                "example": "/arena nominate",
                "related": "/arena_home · /arena"},
    "arena_vote": {"what": "Vote in an election. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_vote <office> <candidate>· /arena vote <office> <candidate>',
                "example": "/arena vote",
                "related": "/arena_home · /arena"},
    "arena_referendum": {"what": "Referendums and laws (council barred). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_referendum [propose <law>|vote <id> yes/no]· /arena referendum [propose <law>|vote <id> yes/no]',
                "example": "/arena referendum",
                "related": "/arena_home · /arena"},
    "arena_tax": {"what": "Current tax rate / holiday. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_tax· /arena tax',
                "example": "/arena tax",
                "related": "/arena_home · /arena"},
    "arena_passport": {"what": "Passport office (daytime). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_passport· /arena passport',
                "example": "/arena passport",
                "related": "/arena_home · /arena"},
    "arena_visa": {"what": "Visa application (daytime). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_visa <destination>· /arena visa <destination>',
                "example": "/arena visa",
                "related": "/arena_home · /arena"},
    "arena_board": {"what": "Devon Board game (24/7); build houses on a complete colour set. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_board [build [street]]· /arena board [build [street]]',
                "example": "/arena board",
                "related": "/arena_home · /arena"},
    "arena_board_join": {"what": "Join a board game. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_board_join <game>· /arena board_join <game>',
                "example": "/arena board_join",
                "related": "/arena_home · /arena"},
    "arena_board_roll": {"what": "Roll the dice. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_board_roll· /arena board_roll',
                "example": "/arena board_roll",
                "related": "/arena_home · /arena"},
    "arena_board_buy": {"what": "Buy the tile you landed on. Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_board_buy· /arena board_buy',
                "example": "/arena board_buy",
                "related": "/arena_home · /arena"},
    "arena_config": {"what": "Group-admin arena config (preset/tz/windows/theme). Living-world arena, per-tenant (your group's own world, clock and theme); phase/role law enforced by the engine in-room.",
                "usage": '/arena_config <key> <value>· /arena config <key> <value>',
                "example": "/arena config",
                "related": "/arena_home · /arena"},
    "arena_fun": {"what": "Today's fun: mini-game, event, theme, streak. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_fun · /arena fun',
                "example": "/arena fun",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_minigame": {"what": "Play today's generated mini-game. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_minigame [kind]· /arena minigame [kind]',
                "example": "/arena minigame",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_minigame_answer": {"what": "Answer a mini-game (number, letter, or text). Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_minigame_answer <game> <answer>· /arena minigame_answer <game> <answer>',
                "example": "/arena minigame_answer",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_streak": {"what": "Streak, next milestone, celebration card. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_streak · /arena streak',
                "example": "/arena streak",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_theme": {"what": "Seasonal theme rotation (Neon/Royal/Lagos Pop). Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_theme [neon|royal|lagos_pop|rotate]· /arena theme [neon|royal|lagos_pop|rotate]',
                "example": "/arena theme",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_fun_event": {"what": "Today's generated fun event. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_fun_event · /arena fun_event',
                "example": "/arena fun_event",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_season_arc": {"what": "This season generated tournament arc. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_season_arc [days]· /arena season_arc [days]',
                "example": "/arena season_arc",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_coop": {"what": "Group co-op quest: everyone holds a clue. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_coop [member...]· /arena coop [member...]',
                "example": "/arena coop",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_duel": {"what": "Head-to-head duel bracket. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_duel [member]· /arena duel [member]',
                "example": "/arena duel",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_fonts": {"what": "Generated font pairing specimen. Living-world arena fun, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_fonts [text]· /arena fonts [text]',
                "example": "/arena fonts",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_festival": {"what": "Generated festival month calendar. Living-world arena, per-tenant generated world; rewards are capped specs paid via the arena ledger.",
                "usage": '/arena_festival [month]· /arena festival [month]',
                "example": "/arena festival",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_chronicle": {"what": "Generated world chronicle: legends are roles, never people. Living-world arena, per-tenant generated world.",
                "usage": '/arena_chronicle· /arena chronicle',
                "example": "/arena chronicle",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_world_map": {"what": "Generated districts and routes, connectivity proven. Living-world arena, per-tenant generated world.",
                "usage": '/arena_world_map· /arena world_map',
                "example": "/arena world_map",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_design_audit": {"what": "Design audit of today's arena packet against the design laws. Living-world arena, per-tenant generated world.",
                "usage": '/arena_design_audit [text]· /arena design_audit [text]',
                "example": "/arena design_audit",
                "related": "/arena_home · /arena_fun · /arena"},
    "arena_today": {"what": "Today in your living world, composed: festival beat, event, chronicle, spotlight, claim. Per-tenant generated world.",
                "usage": '/arena_today· /arena today',
                "example": '/arena today',
                "related": "/arena_home · /arena_claim · /arena"},
    "arena_claim": {"what": "Claim today's capped reward spec, exactly once per member per day. Paid via the arena ledger.",
                "usage": '/arena_claim· /arena claim',
                "example": '/arena claim',
                "related": "/arena_today · /arena_wallet · /arena"},
    "arena_journey": {"what": "A shortest-route journey across your generated world map, with a beat per stop. Per-tenant generated world.",
                "usage": '/arena_journey [stops]· /arena journey [stops]',
                "example": '/arena journey',
                "related": "/arena_world_map · /arena_today · /arena"},
    "arena_poster": {"what": "Today's poster spec: type pairing, palette, computed contrast, design audit. Per-tenant generated world.",
                "usage": '/arena_poster [text]· /arena poster [text]',
                "example": '/arena poster',
                "related": "/arena_design_audit · /arena_fonts · /arena"},
    'arena_quest': {"what": "Starter/daily quest progress and claim buttons. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_quest [claim|daily|reset]· /arena quest [claim|daily|reset]',
                "example": '/arena quest',
                "related": "/arena_home · /arena"},
    'arena_quickstart': {"what": "One-tap onboarding: register, welcome bonus, starter quest, first-shift menu. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_quickstart [region]· /arena quickstart [region]',
                "example": '/arena quickstart',
                "related": "/arena_home · /arena"},
    'arena_register': {"what": "Register as a citizen of a state/region (welcome bonus, balanced assignment). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_register [region]· /arena register [region]',
                "example": '/arena register',
                "related": "/arena_home · /arena"},
    'arena_paycheck': {"what": "Pending paycheck, payslips, claim wages. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_paycheck [claim]· /arena paycheck [claim]',
                "example": '/arena paycheck',
                "related": "/arena_home · /arena"},
    'arena_promotion': {"what": "Promotion ladder, level cap, cap pass / exam. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_promotion [exam|pass]· /arena promotion [exam|pass]',
                "example": '/arena promotion',
                "related": "/arena_home · /arena"},
    'arena_depart': {"what": "Depart (archive + grace; return restores you). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_depart · /arena depart',
                "example": '/arena depart',
                "related": "/arena_home · /arena"},
    'arena_return': {"what": "Return from departure inside the grace window. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_return · /arena return',
                "example": '/arena return',
                "related": "/arena_home · /arena"},
    'arena_land': {"what": "Land office menu: districts, plots, rent. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_land · /arena land',
                "example": '/arena land',
                "related": "/arena_home · /arena"},
    'arena_districts': {"what": "Districts, scarcity, sold-out state, prices. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_districts · /arena districts',
                "example": '/arena districts',
                "related": "/arena_home · /arena"},
    'arena_plots': {"what": "Available plots in a district. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_plots [district]· /arena plots [district]',
                "example": '/arena plots',
                "related": "/arena_home · /arena"},
    'arena_buyland': {"what": "Buy a plot (or bulk/all) + stamp duty. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_buyland <district|plot> [count|all|all_affordable]· /arena buyland <district|plot> [count|all|all_affordable]',
                "example": '/arena buyland',
                "related": "/arena_home · /arena"},
    'arena_build': {"what": "Build/upgrade gemmine/oilrig/bungalow/duplex/mansion/safehouse/nightclub/hotel. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_build <building> [plot]· /arena build <building> [plot]',
                "example": '/arena build',
                "related": "/arena_home · /arena"},
    'arena_buildall': {"what": "Build on every eligible empty plot you own. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_buildall <building>· /arena buildall <building>',
                "example": '/arena buildall',
                "related": "/arena_home · /arena"},
    'arena_giftland': {"what": "Gift a plot (stamp duty). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_giftland <plot> <member>· /arena giftland <plot> <member>',
                "example": '/arena giftland',
                "related": "/arena_home · /arena"},
    'arena_sellland': {"what": "List a plot for sale, or instant house buyback. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_sellland <plot> [price]· /arena sellland <plot> [price]',
                "example": '/arena sellland',
                "related": "/arena_home · /arena"},
    'arena_buylisted': {"what": "Buy a member's listed plot (tax + stamp duty). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_buylisted <plot>· /arena buylisted <plot>',
                "example": '/arena buylisted',
                "related": "/arena_home · /arena"},
    'arena_myplots': {"what": "Your plots, buildings, valuation, rent due. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_myplots · /arena myplots',
                "example": '/arena myplots',
                "related": "/arena_home · /arena"},
    'arena_collectrent': {"what": "Collect accrued rent (upkeep + tax withheld). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_collectrent · /arena collectrent',
                "example": '/arena collectrent',
                "related": "/arena_home · /arena"},
    'arena_blackmarket': {"what": "Off-books deeds, permits, fence sales (heat). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_blackmarket [buy <offer>|sell <plot>|register <plot>]· /arena blackmarket [buy <offer>|sell <plot>|register <plot>]',
                "example": '/arena blackmarket',
                "related": "/arena_home · /arena"},
    'arena_landbarons': {"what": "Biggest landlords by valuation. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_landbarons · /arena landbarons',
                "example": '/arena landbarons',
                "related": "/arena_home · /arena"},
    'arena_landconfig': {"what": "Group-admin land config (districts/tax/stamp). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_landconfig <json patch>· /arena landconfig <json patch>',
                "example": '/arena landconfig',
                "related": "/arena_home · /arena"},
    'arena_combat': {"what": "Combat menu: boss, contracts, clash, ring, defence. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_combat · /arena combat',
                "example": '/arena combat',
                "related": "/arena_home · /arena"},
    'arena_boss': {"what": "Boss raid: scout a generated boss (HP/bounty). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_boss [tier]· /arena boss [tier]',
                "example": '/arena boss',
                "related": "/arena_home · /arena"},
    'arena_boss_join': {"what": "Join the boss raid team. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_boss_join · /arena boss_join',
                "example": '/arena boss_join',
                "related": "/arena_home · /arena"},
    'arena_boss_strike': {"what": "Strike the boss (ammo, team synergy, MVP). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_boss_strike [standard|heavy|precise|support] [ammo]· /arena boss_strike [standard|heavy|precise|support] [ammo]',
                "example": '/arena boss_strike',
                "related": "/arena_home · /arena"},
    'arena_contracts': {"what": "Hire bodyguards/mercenaries/PMC/safecracker, buy vest/ammo. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_contracts [bodyguard|mercenary|vest|ammo|pmc|safecracker] [tier] [qty] [days]· /arena contracts [bodyguard|mercenary|vest|ammo|pmc|safecracker] [tier] [qty] [days]',
                "example": '/arena contracts',
                "related": "/arena_home · /arena"},
    'arena_armoury': {"what": "Armoury: today's prices, ATK/DEF loadout, expiry, vest/ammo stock and caps. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_armoury· /arena armoury',
                "example": '/arena armoury',
                "related": "/arena_home · /arena"},
    'arena_hire': {"what": "Hire/buy a contract (militant = mercenary); no kind opens the contracts menu. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_hire [bodyguard|mercenary|militant|vest|ammo|pmc|safecracker] [tier] [qty] [days]· /arena hire [bodyguard|mercenary|militant|vest|ammo|pmc|safecracker] [tier] [qty] [days]',
                "example": '/arena hire',
                "related": "/arena_home · /arena"},
    'arena_troops': {"what": "Recruit attack/defence troops. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_troops <atk|def> <count>· /arena troops <atk|def> <count>',
                "example": '/arena troops',
                "related": "/arena_home · /arena"},
    'arena_clash': {"what": "Citizen clash: troops/PMC/safecracker, losses. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_clash <member> [troops]· /arena clash <member> [troops]',
                "example": '/arena clash',
                "related": "/arena_home · /arena"},
    'arena_ring': {"what": "Scammer ring intel: surface a generated ring. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_ring [tier]· /arena ring [tier]',
                "example": '/arena ring',
                "related": "/arena_home · /arena"},
    'arena_ring_join': {"what": "Join the ring raid team. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_ring_join · /arena ring_join',
                "example": '/arena ring_join',
                "related": "/arena_home · /arena"},
    'arena_ring_bust': {"what": "Bust the scammer ring with your raid team. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_ring_bust · /arena ring_bust',
                "example": '/arena ring_bust',
                "related": "/arena_home · /arena"},
    'arena_defense': {"what": "Heist defence: arm a stance, resolve threats. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_defense [balanced|fortress|vault|ambush|resolve]· /arena defense [balanced|fortress|vault|ambush|resolve]',
                "example": '/arena defense',
                "related": "/arena_home · /arena"},
    'arena_jail': {"what": "Jail status, sentencing, charges, fines, ledger. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_jail [status|sentence <member> <minutes> [fine]|charge <member> <charge>|fine <sentence>|ledger]· /arena jail [status|sentence <member> <minutes> [fine]|charge <member> <charge>|fine <sentence>|ledger]',
                "example": '/arena jail',
                "related": "/arena_home · /arena"},
    'arena_bail': {"what": "Bail quote/pay/surrender (ally may pay); flames = council bail. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_bail [quote <sentence>|pay <sentence>|surrender <sentence>|flames [member]]· /arena bail [quote <sentence>|pay <sentence>|surrender <sentence>|flames [member]]',
                "example": '/arena bail',
                "related": "/arena_home · /arena"},
    'arena_appeal': {"what": "Appeal a sentence; council decides (separation of duties). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_appeal <sentence> <grounds>|decide <sentence> <uphold|overturn|reduce [minutes]>· /arena appeal <sentence> <grounds>|decide <sentence> <uphold|overturn|reduce [minutes]>',
                "example": '/arena appeal',
                "related": "/arena_home · /arena"},
    'arena_pardon': {"what": "Request/grant/deny a pardon. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_pardon [request <sentence> [reason]|grant <sentence>|deny <sentence>]· /arena pardon [request <sentence> [reason]|grant <sentence>|deny <sentence>]',
                "example": '/arena pardon',
                "related": "/arena_home · /arena"},
    'arena_council': {"what": "Council roster + Council of Six Flames ledger/seats. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_council [ledger|seats|appoint <member>|remove <member>|decrees]· /arena council [ledger|seats|appoint <member>|remove <member>|decrees]',
                "example": '/arena council',
                "related": "/arena_home · /arena"},
    'arena_decree': {"what": "Council decree (Six Flames) or justice decree proposal/vote. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_decree <kind> <member> [value]|propose <kind> [title]|vote <id> yes/no|repeal <id>|list· /arena decree <kind> <member> [value]|propose <kind> [title]|vote <id> yes/no|repeal <id>|list',
                "example": '/arena decree',
                "related": "/arena_home · /arena"},
    'arena_ticket': {"what": "Support tickets: AI triage, queue, SLA, CSAT. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_ticket [open <subject>|mine|queue|reply <id> <text>|resolve <id> <text>|rate <id> <1-5>|reopen <id>]· /arena ticket [open <subject>|mine|queue|reply <id> <text>|resolve <id> <text>|rate <id> <1-5>|reopen <id>]',
                "example": '/arena ticket',
                "related": "/arena_home · /arena"},
    'arena_bunker': {"what": "Shelter Bunker: airlock, shelter, waitlist. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_bunker [enter|confirm|exit|waitlist|leave|lockdown on/off]· /arena bunker [enter|confirm|exit|waitlist|leave|lockdown on/off]',
                "example": '/arena bunker',
                "related": "/arena_home · /arena"},
    'arena_safe': {"what": "Personal Vault (bank vault; safe alias) vs Àpò Purse pocket: deposit/withdraw amount|all|half|percent, no fee, protected from rob/inflation/accidental spend. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_safe [deposit|withdraw <amount|all|half|percent>|statement]· /arena safe [deposit|withdraw <amount|all|half|percent>|statement]',
                "example": '/arena safe',
                "related": "/arena_home · /arena"},
    'arena_offshore': {"what": "Offshore accounts: jurisdictions, yield, caps. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_offshore [deposit <amount> <jurisdiction>|withdraw <amount> [jurisdiction]|yield]· /arena offshore [deposit <amount> <jurisdiction>|withdraw <amount> [jurisdiction]|yield]',
                "example": '/arena offshore',
                "related": "/arena_home · /arena"},
    'arena_wire': {"what": "Wires: quote-pinned fees, offshore settlement. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_wire [quote <member> <amount> [rail]|<member> <amount> [rail]|list|cancel <id>]· /arena wire [quote <member> <amount> [rail]|<member> <amount> [rail]|list|cancel <id>]',
                "example": '/arena wire',
                "related": "/arena_home · /arena"},
    'arena_casino': {"what": "Casino floor menu: slots, crash, odds books. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_casino [slots|odds|crash|stats|rules|limits|exclude]· /arena casino [slots|odds|crash|stats|rules|limits|exclude]',
                "example": '/arena casino',
                "related": "/arena_home · /arena"},
    'arena_slots': {"what": "Spin the slots (published RTP, progressive pool). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_slots <stake>· /arena slots <stake>',
                "example": '/arena slots',
                "related": "/arena_home · /arena"},
    'arena_odds': {"what": "Odds books: disclosed overround, escrowed stakes. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_odds [books|bet <book> <outcome> <stake>]· /arena odds [books|bet <book> <outcome> <stake>]',
                "example": '/arena odds',
                "related": "/arena_home · /arena"},
    'arena_crash': {"what": "Crash rounds: committed point, auto-cashout. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_crash [open|bet <stake> [auto]|cashout|settle]· /arena crash [open|bet <stake> [auto]|cashout|settle]',
                "example": '/arena crash',
                "related": "/arena_home · /arena"},
    'arena_rich_list': {"what": "Rich List wealth ranking (published edition). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_rich_list · /arena rich_list',
                "example": '/arena rich_list',
                "related": "/arena_home · /arena"},
    'arena_news': {"what": "Market news feed (regimes, shocks, briefings). Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_news [limit]· /arena news [limit]',
                "example": '/arena news',
                "related": "/arena_home · /arena"},
    'arena_kingmakers': {"what": "Kingmakers + Rich List: graduates and influence. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_kingmakers · /arena kingmakers',
                "example": '/arena kingmakers',
                "related": "/arena_home · /arena"},
    'arena_world': {"what": "Your place, pass, titles, council rank. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_world · /arena world',
                "example": '/arena world',
                "related": "/arena_home · /arena"},
    'arena_register_world': {"what": "Register; assigned a state. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_register_world [state]· /arena register_world [state]',
                "example": '/arena register_world',
                "related": "/arena_home · /arena"},
    'arena_travel': {"what": "Travel between regions/countries. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_travel <place>· /arena travel <place>',
                "example": '/arena travel',
                "related": "/arena_home · /arena"},
    'arena_relocate': {"what": "Move your home region. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_relocate <place>· /arena relocate <place>',
                "example": '/arena relocate',
                "related": "/arena_home · /arena"},
    'arena_passport2': {"what": "Passport issue/renew/status. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_passport2 · /arena passport2',
                "example": '/arena passport2',
                "related": "/arena_home · /arena"},
    'arena_visa2': {"what": "Visa application. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_visa2 <country> [type]· /arena visa2 <country> [type]',
                "example": '/arena visa2',
                "related": "/arena_home · /arena"},
    'arena_pass': {"what": "Pass tiers: shifts, level cap, perks. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_pass buy [tier]|gift <member> [tier]|status· /arena pass buy [tier]|gift <member> [tier]|status',
                "example": '/arena pass',
                "related": "/arena_home · /arena"},
    'arena_titles': {"what": "Titles + hierarchy. Living-world arena department, per-tenant (your group's own world); phase/role law enforced in-room.",
                "usage": '/arena_titles [member]· /arena titles [member]',
                "example": '/arena titles',
                "related": "/arena_home · /arena"},
    'arena_life': {"what": "Life Sim home: needs, cash, home, missions. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life \u00b7 /arena life",
                "example": '/arena life',
                "related": "/arena_life · /arena"},
    'arena_life_needs': {"what": "Needs bars and care actions. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_needs [sleep|eat|shower|party|gym|stroll|clinic]\u00b7 /arena life_needs [sleep|eat|shower|party|gym|stroll|clinic]",
                "example": '/arena life_needs',
                "related": "/arena_life · /arena"},
    'arena_life_career': {"what": "Career tracks, shifts, promotion. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_career [apply <track>|work|promote]\u00b7 /arena life_career [apply <track>|work|promote]",
                "example": '/arena life_career',
                "related": "/arena_life · /arena"},
    'arena_life_study': {"what": "Skills and degrees. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_study [train <skill>|enroll <degree>|study]\u00b7 /arena life_study [train <skill>|enroll <degree>|study]",
                "example": '/arena life_study',
                "related": "/arena_life · /arena"},
    'arena_life_gigs': {"what": "Daily gig board + player-posted gigs. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_gigs [do <id>|post <pay> <title>|take <id>]\u00b7 /arena life_gigs [do <id>|post <pay> <title>|take <id>]",
                "example": '/arena life_gigs',
                "related": "/arena_life · /arena"},
    'arena_life_market': {"what": "Buy-and-resell market. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_market [buy|sell <good> <qty>]\u00b7 /arena life_market [buy|sell <good> <qty>]",
                "example": '/arena life_market',
                "related": "/arena_life · /arena"},
    'arena_life_home': {"what": "Homes, rent ladder, furniture, repairs. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_home [move <tier>|rent|furniture <id>|repair]\u00b7 /arena life_home [move <tier>|rent|furniture <id>|repair]",
                "example": '/arena life_home',
                "related": "/arena_life · /arena"},
    'arena_life_business': {"what": "Your business: staff, prices, till. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_business [found <type>|hire|price <x>|stock <n>|serve|collect]\u00b7 /arena life_business [found <type>|hire|price <x>|stock <n>|serve|collect]",
                "example": '/arena life_business',
                "related": "/arena_life · /arena"},
    'arena_life_transport': {"what": "Transport companies and rides. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_transport [ride <district>|found|fare <n>|collect]\u00b7 /arena life_transport [ride <district>|found|fare <n>|collect]",
                "example": '/arena life_transport',
                "related": "/arena_life · /arena"},
    'arena_life_bank': {"what": "Savings, bonds, central bank. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_bank [deposit|withdraw <n>|bond <n> <days>|redeem <id>]\u00b7 /arena life_bank [deposit|withdraw <n>|bond <n> <days>|redeem <id>]",
                "example": '/arena life_bank',
                "related": "/arena_life · /arena"},
    'arena_life_missions': {"what": "Daily hustle missions and streak. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_missions [claim]\u00b7 /arena life_missions [claim]",
                "example": '/arena life_missions',
                "related": "/arena_life · /arena"},
    'arena_life_gems': {"what": "Gem hunt. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_gems [dig <district>|sell <rarity>|set]\u00b7 /arena life_gems [dig <district>|sell <rarity>|set]",
                "example": '/arena life_gems',
                "related": "/arena_life · /arena"},
    'arena_life_politics': {"what": "Governor wage laws, central-bank politics. Life Sim living-world department, per-tenant (your group's own generated world); needs/career/politics law enforced in-room.",
                "usage": "/arena_life_politics [nominate|vote|wage <n>|rate <pct>|law ...]\u00b7 /arena life_politics [nominate|vote|wage <n>|rate <pct>|law ...]",
                "example": '/arena life_politics',
                "related": "/arena_life · /arena"},
    'arena_empire': {"what": "Empire home (buttons + numbered). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire· /arena empire',
                "example": '/arena empire',
                "related": "/arena_empire · /arena"},
    'arena_empire_work': {"what": "Work a generated shift (daytime). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_work· /arena empire_work',
                "example": '/arena empire_work',
                "related": "/arena_empire · /arena"},
    'arena_empire_paytax': {"what": "Pay accrued tax. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_paytax [amount]· /arena empire_paytax [amount]',
                "example": '/arena empire_paytax',
                "related": "/arena_empire · /arena"},
    'arena_empire_transport': {"what": "Ride transport / fares. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_transport· /arena empire_transport',
                "example": '/arena empire_transport',
                "related": "/arena_empire · /arena"},
    'arena_empire_garage': {"what": "Garage: buy/upgrade vehicle, renew licence (transport fare share). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_garage [okada|keke|bus|truck|upgrade|renew]· /arena empire_garage [okada|keke|bus|truck|upgrade|renew]',
                "example": '/arena empire_garage',
                "related": "/arena_empire · /arena"},
    'arena_empire_promotion': {"what": "Promotion exam. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_promotion· /arena empire_promotion',
                "example": '/arena empire_promotion',
                "related": "/arena_empire · /arena"},
    'arena_empire_quest': {"what": "Generated quest. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_quest [claim]· /arena empire_quest [claim]',
                "example": '/arena empire_quest',
                "related": "/arena_empire · /arena"},
    'arena_empire_collect': {"what": "Collect pending + rent. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_collect· /arena empire_collect',
                "example": '/arena empire_collect',
                "related": "/arena_empire · /arena"},
    'arena_empire_deposit': {"what": "Deposit to Personal Vault (bank); safe is a plain alias. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_deposit <amount|all|half|percent> [bank|vault|safe]· /arena empire_deposit <amount|all|half|percent> [bank|vault|safe]',
                "example": '/arena empire_deposit',
                "related": "/arena_empire · /arena"},
    'arena_empire_land': {"what": "Global land board / sold-out. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_land [buy <district> [qty] [bulk]]· /arena empire_land [buy <district> [qty] [bulk]]',
                "example": '/arena empire_land',
                "related": "/arena_empire · /arena"},
    'arena_empire_auction': {"what": "Land auctions (escrow). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_auction [open <district>|bid <id> <amount>|settle <id>]· /arena empire_auction [open <district>|bid <id> <amount>|settle <id>]',
                "example": '/arena empire_auction',
                "related": "/arena_empire · /arena"},
    'arena_empire_rentinfo': {"what": "Rent breakdown. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_rentinfo· /arena empire_rentinfo',
                "example": '/arena empire_rentinfo',
                "related": "/arena_empire · /arena"},
    'arena_empire_pass': {"what": "Pass tiers. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_pass [silver|gold|diamond]· /arena empire_pass [silver|gold|diamond]',
                "example": '/arena empire_pass',
                "related": "/arena_empire · /arena"},
    'arena_empire_checkout': {"what": "Pass checkout (fake Paystack). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_checkout <silver|gold|diamond>|confirm <ref> [1|2]· /arena empire_checkout <silver|gold|diamond>|confirm <ref> [1|2]',
                "example": '/arena empire_checkout',
                "related": "/arena_empire · /arena"},
    'arena_empire_bunker': {"what": "Diamond Strongroom: stash/retrieve diamonds. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_bunker [stash|retrieve <diamonds>]· /arena empire_bunker [stash|retrieve <diamonds>]',
                "example": '/arena empire_bunker',
                "related": "/arena_empire · /arena"},
    'arena_empire_safe': {"what": "Personal Vault (bank) vs Àpò Purse pocket (billions, rob cannot touch the vault; safe is a plain alias, upgrade retired). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_safe [deposit|withdraw <amount|all|half|percent>|statement]· /arena empire_vault [deposit|withdraw <amount|all|half|percent>|statement]',
                "example": '/arena empire_safe',
                "related": "/arena_empire · /arena"},
    'arena_empire_council': {"what": "Council of Six. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_council [appoint [member]]· /arena empire_council [appoint [member]]',
                "example": '/arena empire_council',
                "related": "/arena_empire · /arena"},
    'arena_empire_decree': {"what": "Decrees. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_decree [propose <tax_rate|rent_cap|amnesty|restock> [value]|vote <id>]· /arena empire_decree [propose <tax_rate|rent_cap|amnesty|restock> [value]|vote <id>]',
                "example": '/arena empire_decree',
                "related": "/arena_empire · /arena"},
    'arena_empire_hub': {"what": "Contracts, mine & arms board. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_hub [gun <pistol|shotgun|rifle>|ammo <1|2|3> [packs]|rob <member>|shoot <member>|defence [stance]]· /arena empire_hub [gun <pistol|shotgun|rifle>|ammo <1|2|3> [packs]|rob <member>|shoot <member>|defence [stance]]',
                "example": '/arena empire_hub',
                "related": "/arena_empire · /arena"},
    'arena_empire_mercenary': {"what": "Hire mercenary from Empire wallet. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_mercenary [tier] [days]· /arena empire_mercenary [tier] [days]',
                "example": '/arena empire_mercenary',
                "related": "/arena_empire · /arena"},
    'arena_empire_vest': {"what": "Buy vest from Empire wallet. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_vest [tier]· /arena empire_vest [tier]',
                "example": '/arena empire_vest',
                "related": "/arena_empire · /arena"},
    'arena_empire_mine': {"what": "Mine ore + diamonds; sell ore. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_mine [sell <ember|river|star|all> <qty|all>|board]· /arena empire_mine [sell <ember|river|star|all> <qty|all>|board]',
                "example": '/arena empire_mine',
                "related": "/arena_empire · /arena"},
    'arena_empire_index': {"what": "Devon Index paper leverage (live oracle, stale refusal). Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_index [long|short <margin> <leverage>|close <id>|check]· /arena empire_index [long|short <margin> <leverage>|close <id>|check]',
                "example": '/arena empire_index',
                "related": "/arena_empire · /arena"},
    'arena_empire_bail': {"what": "Bail / pardon. Empire living-world department, per-tenant (your group's own world); council/admin/checkout-owner law enforced in-room, Paystack leg fake/sandbox.",
                "usage": '/arena_empire_bail [<member>|pardon <member>|jail <member> [hours]]· /arena empire_bail [<member>|pardon <member>|jail <member> [hours]]',
                "example": '/arena empire_bail',
                "related": "/arena_empire · /arena"},
    'arena_tournament': {"what": "This season's generated championship: field, bracket, pool, your place in it. Championship department, per-tenant (your group's own season); strangers may enter/back, room owner/admin force/cancel in-room, sparks on the canonical group ledger.",
                "usage": '/arena_tournament· /arena tournament · /arena cup',
                "example": '/arena tournament',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_enter': {"what": "Enter the championship (fee to the prize pool). Championship department, per-tenant; canonical ledger escrow.",
                "usage": '/arena_tournament_enter· /arena cup_enter',
                "example": '/arena cup_enter',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_withdraw': {"what": "Withdraw before seeding (fee refunded); forfeit after seeding. Championship department, per-tenant.",
                "usage": '/arena_tournament_withdraw [forfeit]· /arena cup_withdraw',
                "example": '/arena cup_withdraw',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_bet': {"what": "Back an entrant: champion futures or a match, parimutuel pool. Championship department, per-tenant; disclosed rake, exact settlement.",
                "usage": '/arena_tournament_bet [<entrant> <amount> [match <id>]]· /arena cup_bet',
                "example": '/arena cup_bet',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_tactic': {"what": "Pick your tactic for your next match. Championship department, per-tenant.",
                "usage": '/arena_tournament_tactic <press|balance|counter|forfeit>· /arena cup_tactic press',
                "example": '/arena cup_tactic press',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_bracket': {"what": "The full bracket with scores and backing pools. Championship department, per-tenant.",
                "usage": '/arena_tournament_bracket· /arena cup_bracket',
                "example": '/arena cup_bracket',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_honours': {"what": "Hall of fame, titles and your career record. Championship department, per-tenant.",
                "usage": '/arena_tournament_honours· /arena cup_honours',
                "example": '/arena cup_honours',
                "related": "/arena_tournament · /arena"},
    'arena_tournament_advance': {"what": "Play due rounds (owner/admin may force/cancel). Championship department, per-tenant.",
                "usage": '/arena_tournament_advance [force|cancel]· /arena cup_advance',
                "example": '/arena cup_advance',
                "related": "/arena_tournament · /arena"},
    'arena_land_card': {"what": "Land card: generated district card (plot map, scarcity, list-vs-you price, duty + bank-split disclosed) with buy/districts buttons. Card Atelier department, per-tenant (your group's own world); generated PNG card + buttons, numbered text always rides.",
                "usage": '/arena_land_card [district] [count] [neon|royal|lagos_pop]· /arena land_card [district] [count] [neon|royal|lagos_pop]',
                "example": '/arena land_card',
                "related": "/arena_land_card · /arena_rich_list_card · /arena_tournament_card"},
    'arena_rich_list_card': {"what": "Rich List card: generated leaderboard card (podium, badges, land, FX, movement) with Slots/Dice/Sportsbook buttons. Card Atelier department, per-tenant (your group's own world); generated PNG card + buttons, numbered text always rides.",
                "usage": '/arena_rich_list_card [neon|royal|lagos_pop]· /arena rich_list_card [neon|royal|lagos_pop]',
                "example": '/arena rich_list_card',
                "related": "/arena_land_card · /arena_rich_list_card · /arena_tournament_card"},
    'arena_tournament_card': {"what": "Tournament card: generated bracket card (rounds, winners, champion, prize pool); undecided matches say to play. Card Atelier department, per-tenant (your group's own world); generated PNG card + buttons, numbered text always rides.",
                "usage": '/arena_tournament_card [neon|royal|lagos_pop]· /arena tournament_card [neon|royal|lagos_pop]',
                "example": '/arena tournament_card',
                "related": "/arena_land_card · /arena_rich_list_card · /arena_tournament_card"},
    'arena_canary': {"what": "Canary judge demo: seal an artifact, sabotage it (flip/swap/truncate/delete/forge/replay/vault), Devon catches it by hash, repairs from the sealed vault and reexecutes byte-identical — verdict named, never fake green. Hack-mas department, artifact scoped per tenant+member; buttons + numbered text always ride.",
                "usage": '/arena_canary [judge [flip_byte|truncate|swap|delete|forge_manifest|replay_receipt|tamper_vault]|verify|quarantine|latency|receipts|status]· /arena canary [judge [mode]|verify|quarantine|latency|receipts|status]',
                "example": '/arena canary judge flip_byte',
                "related": "/arena_canary · /arena_home"},
    'arena_dice': {"what": "Dice table: two-dice picks (high/low/seven/doubles/exact total) at disclosed-edge prices, fair-RNG audit, stake buttons. Casino department, per-tenant (your group's own world); sparks on the canonical group ledger, house edge disclosed, fair-RNG commit-reveal audit, buttons + numbered text always ride.",
                "usage": '/arena_dice [high|low|seven|doubles <stake>|total <2-12> <stake>|rules|audit]· /arena dice [high|low|seven|doubles <stake>|total <2-12> <stake>|rules|audit]',
                "example": '/arena dice high 50',
                "related": "/arena_dice · /arena_casino · /arena_rich_list_card"},
    'design': {"what": "Design/UX home: identity, cards, audit, benchmark, preview, tokens, checklist. Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design [identity|card|audit|benchmark|preview|tokens|checklist] [season]",
                "example": '/design',
                "related": "/design · /richmsg"},
    'design_identity': {"what": "This room's visual identity: palette, fonts, motif, season. Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design_identity [season]\u00b7 /design identity [season]",
                "example": '/design_identity',
                "related": "/design · /richmsg"},
    'design_card': {"what": "Compose a rich card for this room (fake sender). Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design_card [kind|season] [title...]\u00b7 /design card [kind|season] [title...]",
                "example": '/design_card',
                "related": "/design · /richmsg"},
    'design_audit': {"what": "Accessibility audit of text (or a sample card). Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design_audit [text...]\u00b7 /design audit [text...]",
                "example": '/design_audit',
                "related": "/design · /richmsg"},
    'design_benchmark': {"what": "Design benchmark vs Empire/LifeSim/RichCards archetypes. Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design_benchmark [season]\u00b7 /design benchmark [season]",
                "example": '/design_benchmark',
                "related": "/design · /richmsg"},
    'design_preview': {"what": "Preview the composed card on a platform (fake sender). Design/UX department, per-tenant identity; compose rides a fake sender (recorded, not sent) until live proof.",
                "usage": "/design_preview [platform] [season]\u00b7 /design preview [platform] [season]",
                "example": '/design_preview',
                "related": "/design · /richmsg"},
    'design_tokens': {"what": "House Marks: Devon's named design tokens (pigment/script/measure/edge/lift/tempo/strata/reach) for a theme family and season, CSS variables plus contrast audit. Surfaces spend mark names, never raw hex/px.",
                "usage": "/design_tokens [neon|royal|lagos_pop] [season]\u00b7 /design tokens [theme] [season]",
                "example": '/design_tokens neon',
                "related": "/design · /design_checklist"},
    'design_checklist': {"what": "Surface audit checklist: pigment contrast, script floors, measure discipline, touch targets, interaction states, reduced motion, plain/alt twins, responsive and surface parity. Unknown evidence is labelled unknown, never a pass.",
                "usage": "/design_checklist\u00b7 /design checklist",
                "example": '/design_checklist',
                "related": "/design · /design_tokens"},
    "joke": {"what": "a joke, fetched fresh from her joke sources (JokeAPI in safe mode, then the official-joke-api — health-checked like every source; a two-parter lands in one message, punchline on its own line). All sources down earns one honest line, never an invented joke passed off as fetched.",
              "usage": "/joke",
              "example": "/joke",
              "related": "/dadjoke · /progjoke · /chuck"},
    "dadjoke": {"what": "a dad joke from icanhazdadjoke, the dad-joke shelf itself.",
              "usage": "/dadjoke",
              "example": "/dadjoke",
              "related": "/joke · /progjoke"},
    "progjoke": {"what": "a programming joke — the Programming shelf of JokeAPI, safe mode on.",
              "usage": "/progjoke",
              "example": "/progjoke",
              "related": "/joke · /dadjoke"},
    "chuck": {"what": "a Chuck Norris fact from chucknorris.io. (The facts are legends; the source is real.)",
              "usage": "/chuck",
              "example": "/chuck",
              "related": "/fact · /catfact"},
    "fact": {"what": "a random fact from uselessfacts (the random shelf), health-checked.",
              "usage": "/fact",
              "example": "/fact",
              "related": "/fact2 · /catfact · /numfact"},
    "fact2": {"what": "the fact of the day — uselessfacts' today shelf: one fact, same all day, different from /fact's random draw.",
              "usage": "/fact2",
              "example": "/fact2",
              "related": "/fact · /history"},
    "catfact": {"what": "a cat fact from catfact.ninja.",
              "usage": "/catfact",
              "example": "/catfact",
              "related": "/cat · /fact"},
    "numfact": {"what": "a trivia fact about a number, from numbersapi — name a number or take a random one.",
              "usage": "/numfact [number]",
              "example": "/numfact 42",
              "related": "/fact · /calc"},
    "advice": {"what": "a slip of advice from adviceslip. Taking it is your call.",
              "usage": "/advice",
              "example": "/advice",
              "related": "/quote · /activity"},
    "quote": {"what": "a quote as a rendered CARD — the words set on a backdrop photo and attached as a picture, drawn from her quote sources (quotable, zenquotes, and her own curated store). If the card renderer itself is down, the words arrive as text WITH a line saying so.",
              "usage": "/quote",
              "example": "/quote",
              "related": "/advice · /wisdom"},
    "dog": {"what": "a dog picture, attached — from dog.ceo, breed named in the caption when the source's URL carries it. The bytes are sniffed as a real image before they ride; never a bare link.",
              "usage": "/dog",
              "example": "/dog",
              "related": "/cat · /fox"},
    "cat": {"what": "a cat picture, attached — thecatapi first, cataas as the second seed, health-checked; bytes sniffed before they ride.",
              "usage": "/cat",
              "example": "/cat",
              "related": "/dog · /catfact"},
    "fox": {"what": "a fox picture, attached — from randomfox.ca, bytes sniffed before they ride.",
              "usage": "/fox",
              "example": "/fox",
              "related": "/dog · /cat"},
    "meme": {"what": "a meme, attached with its title and subreddit in the caption — from meme-api. Flagged (nsfw/spoiler) hits are skipped and re-drawn: these play in groups.",
              "usage": "/meme",
              "example": "/meme",
              "related": "/joke · /gif"},
    "riddle": {"what": "a riddle game for the room: /riddle posts one (source chain first, her shipped bank of classics as the floor) and HOLDS the answer; /riddle answer reveals it. A fresh /riddle replaces the held one.",
              "usage": "/riddle · /riddle answer",
              "example": "/riddle",
              "related": "/trivia · /8ball"},
    "8ball": {"what": "the Magic 8-Ball — the canonical twenty answers, drawn fairly. Ask it a yes/no question first, for form.",
              "usage": "/8ball [question]",
              "example": "/8ball will it rain today",
              "related": "/choose · /riddle"},
    "choose": {"what": "Devon picks one of YOUR options — written the way people write them ('pizza or sushi', 'a, b, c'). One option isn't a choice and she'll say so (unless there's literally one: then that one wins).",
              "usage": "/choose <a> or <b>",
              "example": "/choose tea or coffee",
              "related": "/8ball"},
    "activity": {"what": "something to do when bored — from the Bored API (App Brewery's rehome first, the original as second seed), with its type and party size.",
              "usage": "/activity",
              "example": "/activity",
              "related": "/advice · /joke"},
    "pokemon": {"what": "a Pokémon record from PokéAPI, artwork attached: dex number, types, height, weight, base stats and a flavor line in the caption. Name one, number one, or take a random draw across all 1025. A name the Pokédex doesn't hold is answered honestly, never as an outage.",
              "usage": "/pokemon [name|number]",
              "example": "/pokemon pikachu",
              "related": "/nasa · /meme"},
    "history": {"what": "on this day — real events for the date from Wikimedia's on-this-day feed (MuffinLabs as second seed): five entries with their years. Name a date ('nov 5', '2026-11-05') or take today.",
              "usage": "/history [date]",
              "example": "/history nov 5",
              "related": "/fact2 · /news"},
    "nasa": {"what": "NASA's astronomy picture of the day, attached, with its real explanation trimmed to caption length. Video days deliver the video's still and say so; DEMO_KEY rate limits are named as rate limits when they bite (set NM_NASA_API_KEY for a bigger quota).",
              "usage": "/nasa",
              "example": "/nasa",
              "related": "/pokemon · /image"},
    "calc": {"what": "arithmetic, computed by the games organ's own checked evaluator (the path /math verifies with) — numbers with + − × ÷, brackets, % and powers. Not a code eval: names and calls are refused honestly.",
              "usage": "/calc <expression>",
              "example": "/calc 12 * (3 + 4) / 2",
              "related": "/math · /numfact"},
    "qcard": {"what": "a quote CARD: the words rendered as a card image and attached — her one card renderer wearing a skin or a real platform design. Skins: quote · ttc · chat · ff · meme · duo. Platform designs: facebook · x · tiktok · reddit · instagram · mastodon · tinder · pof — each in that platform's own layout, WITH its comment section: add one `> Name | words` line per comment (`>>` nests a reply where the platform nests). (/quote is the quote-of-the-moment command — also a card now; this is the maker.)",
              "usage": "/qcard [style|design] <name> | <text> · /qcard (as a reply to a message) · comments: extra lines starting with >",
              "example": "/qcard Ada | we ship at dawn",
              "related": "/fakemsg · /sticker · /meme2"},
    "canvasquote": {"what": "the quote-card maker in its census skin — same renderer as /qcard, quote style.",
              "usage": "/canvasquote <name> | <text> · /canvasquote (as a reply)",
              "example": "/canvasquote Ada | we ship at dawn",
              "related": "/qcard · /iqc"},
    "iqc": {"what": "the quote-card maker in its census skin — same renderer as /qcard, quote style.",
              "usage": "/iqc <name> | <text> · /iqc (as a reply)",
              "example": "/iqc Ada | we ship at dawn",
              "related": "/qcard · /canvasquote"},
    "wndwqute": {"what": "the quote-card maker in its census skin — same renderer as /qcard, quote style.",
              "usage": "/wndwqute <name> | <text> · /wndwqute (as a reply)",
              "example": "/wndwqute Ada | we ship at dawn",
              "related": "/qcard · /iqc"},
    "meme2": {"what": "the card maker in meme style: the words as a big bold caption card, attached. Same renderer as /qcard; /meme stays the fetched-meme command.",
              "usage": "/meme2 <name> | <text> · /meme2 (as a reply)",
              "example": "/meme2 Ada | it works on my machine",
              "related": "/qcard · /meme"},
    "fakemsg": {"what": "the fake-message card maker: a message/post card from the one renderer. Skins: ttc (comment), chat (SMS), ff (game profile), duo (two speakers), quote — or a real platform design (facebook · x · tiktok · reddit · instagram · mastodon · tinder · pof) with its comment section: extra lines starting with `> Name | words` become comments, `>>` nests a reply. The census names are the same maker with the style built in.",
              "usage": "/fakemsg <style|design> <name> | <text> · /fakemsg duo <name> | <text> | <name> | <text>",
              "example": "/fakemsg ttc Ada | first!",
              "related": "/qcard · /fakettc · /fakeffduo"},
    "fakettc": {"what": "the card maker in TikTok-comment style — same renderer as /fakemsg with the style built in.",
              "usage": "/fakettc <name> | <text> · /fakettc (as a reply)",
              "example": "/fakettc Ada | this is the one",
              "related": "/fakemsg · /qcard"},
    "nokiamsg": {"what": "the card maker in SMS-chat style — same renderer as /fakemsg with the style built in.",
              "usage": "/nokiamsg <name> | <text> · /nokiamsg (as a reply)",
              "example": "/nokiamsg Ada | come home early",
              "related": "/fakemsg · /qcard"},
    "fakeff": {"what": "the card maker in game-profile style (navy + gold, the name as a player tag, the words as the status line) — same renderer as /fakemsg with the style built in.",
              "usage": "/fakeff <name> | <text> · /fakeff (as a reply)",
              "example": "/fakeff ShadowFox | booyah tonight",
              "related": "/fakemsg · /ffgirl"},
    "fakeffduo": {"what": "a two-speaker exchange card: two bubbles, two names — same renderer as /fakemsg in duo style.",
              "usage": "/fakeffduo <name> | <text> | <name> | <text>",
              "example": "/fakeffduo Ada | push mid | Bola | on my way",
              "related": "/fakemsg · /qcard"},
    "ffgirl": {"what": "the card maker in game-profile style — same renderer and style as /fakeff, in its census skin.",
              "usage": "/ffgirl <name> | <text> · /ffgirl (as a reply)",
              "example": "/ffgirl Luna | clutch or kick",
              "related": "/fakeff · /fakemsg"},
    "removebg": {"what": "background removal: the picture comes back as a transparent PNG, cut by the segmentation organ (rembg) — she self-provisions the model rung when it's missing and says so honestly when it can't land; never a silent chroma-key downgrade.",
              "usage": "/removebg (as a reply to a photo, or as the photo's caption)",
              "example": "/removebg",
              "related": "/image · /sticker · /convert"},
    "imgedit": {"what": "edit a photo in chat — filters, crop, resize, rotate, flip, blur, sharpen, invert, sepia, duotone, text overlay, watermark, or a meme made from your own photo — plus free text ('make it black and white and crop square') via the intent parser. The edited photo comes back as a fresh picture: WhatsApp can't edit media in place. /meme only fetches a meme; /imgedit meme makes one from your photo.",
              "usage": "/imgedit filter <name> | crop [square|16:9|4:3|9:16|WxH] | resize <WxH> | rotate <deg>|left|right | flip [h|v] | text [top|bottom] <words> | watermark <words> | meme <top> | <bottom> | <free text> (as a reply to a photo, or as the photo's caption)",
              "example": "/imgedit filter vintage",
              "related": "/removebg · /meme · /sticker · /convert · /productshot · /flyer"},
    "productshot": {"what": "one-shot product photo: background removed, product on a clean studio background with a soft shadow, graded, and resized per platform (Instagram square/portrait/story, Facebook feed, WhatsApp status) with an optional watermark and price band. With sku <id> every output is filed in the photo library under that SKU. The square shot comes back as a fresh picture; the other platform files are named in the caption.",
              "usage": "/productshot [sku <id>] [bg <#hex>] [platforms <a,b>] [price <text>] [watermark <text>] (as a reply to a product photo, or as the photo's caption)",
              "example": "/productshot sku ANK-01 price ₦12,500",
              "related": "/imgedit · /removebg · /flyer"},
    "flyer": {"what": "a post-ready promo flyer for a shop product — sale / new arrival / restock template, brand-kit colours and fonts, the product's photo from the photo library, and its real price and stock from the shop record. A price is never invented: a product with no price in the shop gets a flyer with no price on it. Owner-only.",
              "usage": "/flyer <product> | <offer> [template=sale|new_arrival|restock] [size=instagram_portrait|instagram_square|instagram_story|facebook_feed|whatsapp_status] [art=<AI-art background prompt>]",
              "example": "/flyer ankara dress | 20% off template=sale",
              "related": "/productshot · /store · /imgedit"},
    "qr": {"what": "QR codes both ways: /qr <text> renders a scannable QR PNG and attaches it; /qr read on a replied picture decodes it with the vision organ's real decoder (pyzbar first, OpenCV QRCodeDetector fallback) — when neither rung is provisioned the reply names it instead of guessing.",
              "usage": "/qr <text or link> · /qr read (as a reply to a picture)",
              "example": "/qr https://example.com",
              "related": "/shorturl · /lens · /decode"},
    "ocr": {"what": "Read the text out of a photo — verbatim transcription through the vision organ's real OCR (tesseract, local, no key, no network). Reply to a photo with /ocr, or send a photo with /ocr as its caption; an optional tail names a tesseract language code (/ocr fra). When the tesseract binary isn't on the box the reply says so and how to install it, instead of guessing the words.",
              "usage": "/ocr [language] (as a reply to a photo, or as the photo's caption)",
              "example": "/ocr",
              "related": "/qr · /lens · /decode"},
    "shorturl": {"what": "shorten a link through keyless shortener seeds (is.gd → v.gd → tinyurl, health-checked). The reply always shows the full destination next to the short link — a short link never hides where it goes.",
              "usage": "/shorturl <url>",
              "example": "/shorturl https://example.com/a/very/long/path",
              "related": "/unshorten · /qr"},
    "unshorten": {"what": "follow a link's redirects WITHOUT downloading what it points at, and name the page it finally lands on (and how many hops it took). A link that doesn't redirect is reported as pointing straight at its target.",
              "usage": "/unshorten <url>",
              "example": "/unshorten https://is.gd/q0jCDH",
              "related": "/shorturl · /qr"},
    "bible": {"what": "a bible lookup — not WisdomKeeper (that's corpus and practice): a passage quoted exactly from the source, reference labeled, source attributed. bible-api.com first, bolls.life behind it (and for search). KJV by default; end with a version (asv · web · darby · ylt · bbe) where the seed carries it. One chapter stretch per reply, verses capped.",
              "usage": "/bible <book> <chapter>[:<verse>[-<verse>]] [version] · /bible search <words>",
              "example": "/bible John 3:16",
              "related": "/wisdom · /quote · /search"},
    "couplepp": {"what": "a matched pair of profile pictures: ONE artwork from her anime picture pools, split into two complementary halves on one canvas — left half for one of you, right half for the other. Labeled as the single split artwork it is, never two unrelated pictures dressed as a pair.",
              "usage": "/couplepp",
              "example": "/couplepp",
              "related": "/pp · /waifu · /image"},
    "pp": {"what": "alias of /couplepp.",
              "usage": "/pp",
              "example": "/pp",
              "related": "/couplepp · /waifu"},
    "mock": {"what": "a MOCK phone screen, rendered from data you author: a WhatsApp, Telegram, Messenger, Snapchat, iMessage, Android Messages or Instagram chat, 1:1 or group, in iPhone or Android chrome, with ticks, seen states, reactions, reply quotes and day dividers drawn in the platform's own visual language. Real media composes in: a [photo] segment carries an actual image (attached to your message, on disk, or your newest generated one) and a [voice] segment a real voice note, drawn with its measured waveform and true duration. It is a generated mockup of the conversation you describe — never a captured screenshot. Owner-only.",
              "usage": "/mock demo [whatsapp|group|instagram|telegram|telegram-group|messenger|messenger-group|snapchat|snapchat-group|imessage|imessage-sms|sms] [iphone|android] · /mock demo bulk-list [whatsapp|instagram|telegram|snapchat] [count] [seed N] [flavor chats|calls|status] · /mock demo bulk-history [count] [seed N] · /mock demo bulk-chat [platform] [count] [seed N] [group] · /mock data [identity|name|username|password|email|phone|address|company|imei|creative <family>] [count] [seed N] [json|csv|xml|text] · /mock <family> [iphone|android] [with <Name>] me: words ;; <Name>: words ;; … ([read] sets ticks, [react ❤️] a reaction, ^ replies, ! a system row, # a day divider; me: [photo] / [photo <path>] / [photo last] a real photo — words after it are the caption — and me: [voice] / [voice <path>] a real voice note)",
              "example": "/mock demo bulk-list whatsapp 25 seed 7 · /mock data identity 5 seed 7 json",
              "related": "/qcard · /fakemsg · /sticker"},
    "fonts": {"what": "her stocked FONT LIBRARY, browsable: the typefaces Devon owns — the full pack in her data estate (the whole Google Fonts catalogue, stocked once, offline) over the vendored core subset, plus any owner-local font dirs. Every renderer resolves families from this registry; a family she does not hold is a named answer, never a silent fallback. Owner-only.",
              "usage": "/fonts · /fonts search <words> · /fonts category <name> · /fonts categories · /fonts info <family>",
              "example": "/fonts info Playfair Display",
              "related": "/stylepin · /mock · /qcard"},
    "archive": {"what": "archive a chat on YOUR personal account (WhatsApp app-state / Telegram peer folders). The target is named the human way — a chat name, a number, or nothing for this chat; never a raw key.",
              "usage": "/archive [chat name]",
              "example": "/archive Family Group",
              "related": "/unarchive · /mutechat · /readchat"},
    "unarchive": {"what": "bring a chat back out of your archive, on your personal account.",
              "usage": "/unarchive [chat name]",
              "example": "/unarchive Family Group",
              "related": "/archive"},
    "mutechat": {"what": "mute a whole CHAT on your personal account (no end date) — the chat-level mute, not a per-member mute.",
              "usage": "/mutechat [chat name]",
              "example": "/mutechat",
              "related": "/unmutechat · /archive"},
    "unmutechat": {"what": "unmute a chat on your personal account.",
              "usage": "/unmutechat [chat name]",
              "example": "/unmutechat",
              "related": "/mutechat"},
    "readchat": {"what": "mark a whole chat read on your personal account.",
              "usage": "/readchat [chat name]",
              "example": "/readchat",
              "related": "/unreadchat"},
    "unreadchat": {"what": "mark a whole chat unread. Real on WhatsApp; Telegram honestly refuses — MTProto acknowledges reads and never un-acknowledges them.",
              "usage": "/unreadchat [chat name]",
              "example": "/unreadchat",
              "related": "/readchat"},
    "star": {"what": "star the message you reply to, on your personal WhatsApp account (the star key is built from the bridge's own memory). Telegram has no message star and says so.",
              "usage": "/star (as a reply to a message)",
              "example": "/star",
              "related": "/unstar"},
    "unstar": {"what": "remove the star from the message you reply to.",
              "usage": "/unstar (as a reply to a message)",
              "example": "/unstar",
              "related": "/star"},
    "forward": {"what": "forward the message you reply to into another chat, as you: the destination is named the way you name chats (a name, a number, or a full key) and must be on the same platform — a forward stays on its own platform. Both WhatsApp bridge engines re-send the ORIGINAL message out of bridge memory with the forwarded mark, never a retyped copy; a message the bridge never saw, and view-once messages, refuse honestly. One command is exactly one forward — the verb never retries. Telegram surfaces ride their native forward, attribution included. Owner only; your standing stop halts it; the act lands in the personal journal.",
              "usage": "/forward <chat name or number> (as a reply to the message)",
              "example": "/forward Gold Signals",
              "related": "/react · /poststatus · /chanstory"},
    "unsend": {"what": "delete YOUR OWN message for everyone, as a reply to it. WhatsApp enforces its ~60-hour window server-side and the refusal names it; editing or deleting other people's messages is never claimed.",
              "usage": "/unsend (as a reply to your message)",
              "example": "/unsend",
              "related": "/editmsg · /antiedit"},
    "edit": {"what": "alias of /editmsg.",
              "usage": "/edit <new text> (as a reply to your message)",
              "example": "/edit fixed the typo",
              "related": "/editmsg · /unsend"},
    "editmsg": {"what": "edit YOUR OWN message, as a reply to it with the new text. WhatsApp's ~15-minute window is enforced by WhatsApp; Telegram sets no window on your own messages. Other people's messages can't be edited anywhere.",
              "usage": "/editmsg <new text> (as a reply to your message)",
              "example": "/editmsg the meeting is at 5, not 4",
              "related": "/edit · /unsend · /antiedit"},
    "antiedit": {"what": "edit recovery, the antidelete organ's sibling: while it's on, originals of messages in your DMs are held, and when someone edits one the ORIGINAL is recoverable in /pair recovered — delivered to you, never called out in the room. Its toggle lives with the presence pack (/pair toggle) too.",
              "usage": "/antiedit [on|off]",
              "example": "/antiedit on",
              "related": "/pair · /unsend"},
    "block": {"what": "block a person on YOUR personal account — by number/@username, or by replying in your DM with them. WhatsApp rides the bridge blocklist verb; Telegram rides contacts.Block.",
              "usage": "/block <number or @username> · /block (as a reply in a DM)",
              "example": "/block +2348012345678",
              "related": "/unblock"},
    "unblock": {"what": "unblock a person on your personal account.",
              "usage": "/unblock <number or @username>",
              "example": "/unblock +2348012345678",
              "related": "/block"},
    "anticall": {"what": "while ON, incoming WhatsApp calls to your personal account are rejected as you (both bridge engines can see call offers and reject them). Reply to a video with /anticall set to choose your anticall clip (stored per account, arms the toggle); /anticall video off forgets it; /anticalloff switches anticall off. Honest limit: no bridge route can answer/stream a WhatsApp call yet, so a chosen clip is ready but calls fall back to reject + a DM to you naming that limit — never a fake stream. A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/anticall [on|off] · /anticall set (reply to a video) · /anticall video off · /anticalloff",
              "example": "/anticall set",
              "related": "/pair · /statusreact · /antitag"},
    "autoread": {"what": "while ON, incoming DMs on your personal account are marked read as you — read receipts on WhatsApp, read acknowledge on Telegram — exactly once per message, journaled in /pair journal. DMs only: group messages do not reach this organ, so groups are never auto-read. A presence-pack toggle — your standing stop halts it completely. Default off. Note WhatsApp only sends the blue ticks if your account's read-receipts privacy allows them.",
              "usage": "/autoread [on|off]",
              "example": "/autoread on",
              "related": "/pair · /autotyping · /readchat"},
    "autotyping": {"what": "while ON, a typing pulse shows in a DM on your personal account when a message lands — WhatsApp composing presence, Telegram typing action — at most one pulse per chat per 12 seconds, so a busy chat never spams presence. DMs only; groups get no pulse. A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/autotyping [on|off]",
              "example": "/autotyping on",
              "related": "/pair · /autoread · /anticall"},
    "alwaysonline": {"what": "while ON, your personal account carries the always-online presence flag — the presence beat keeps it showing online and /platforms reports the computed truth (online, or why not). The same always_online toggle /pair toggle flips, one store two doors. A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/alwaysonline [on|off]",
              "example": "/alwaysonline on",
              "related": "/pair · /autotyping · /platforms"},
    "autoviewstatus": {"what": "while ON, contacts' WhatsApp statuses/stories are viewed as you by the status sweep — the same status_viewing toggle /pair toggle flips, one store two doors. Viewing is all it does: reacting is /statusreact, keeping copies is the status_saving sweep (/savestatus). A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/autoviewstatus [on|off]",
              "example": "/autoviewstatus on",
              "related": "/pair · /statusreact · /savestatus"},
    "autodl": {"what": "while ON, a supported media link (YouTube, TikTok, Instagram, Facebook, X, Spotify, SoundCloud) posted in a DM or group on your personal account is downloaded automatically and the file sent back into that same chat — the /download route, no command needed. Exactly once per link per message, at most 3 links per message, plain-text link messages only (media captions never retrigger it), journaled in /pair journal. Unsupported links are left alone. A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/autodl [on|off]",
              "example": "/autodl on",
              "related": "/pair · /download · /aio · /tiktok"},
    "autoreact": {"what": "while ON, every incoming DM on your personal account gets a ❤️ reaction as you, exactly once per message, journaled in /pair journal. DMs only: group messages do not reach this organ. A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/autoreact [on|off]",
              "example": "/autoreact on",
              "related": "/pair · /react · /statusreact"},
    "pmblocker": {"what": "while ON, anyone who DMs your personal account is blocked as you, once per sender, journaled in /pair journal — the peer-bot anti-PM. Your own account is never blocked. DMs only. A presence-pack toggle — your standing stop halts it completely. Default off. Unblock anyone with /unblock.",
              "usage": "/pmblocker [on|off]",
              "example": "/pmblocker on",
              "related": "/pair · /block · /unblock"},
    "autobio": {"what": "while ON, your personal account's About/bio carries a live clock line, refreshed on the housekeeping beat whenever the minute changes, journaled in /pair journal. Turning it off stops the refresh; your last line stays until you change it (/myprofile about). A presence-pack toggle — your standing stop halts it completely. Default off.",
              "usage": "/autobio [on|off]",
              "example": "/autobio on",
              "related": "/pair · /myprofile · /privacy"},
    "autovv": {"what": "while ON, an incoming view-once photo/video on your personal account is captured into your private vault (like the view_once toggle) and forwarded as a normal openable copy to your own self-chat — WhatsApp self-chat, Telegram Saved Messages — exactly once per message, captioned with the sender's name only, never a phone number or group title. A presence-pack toggle: your standing stop halts the forward completely. WhatsApp-withheld view-once (never delivered to a linked device) cannot be forwarded and journals as withheld. Default off.",
              "usage": "/autovv [on|off]",
              "example": "/autovv on",
              "related": "/pair · /viewonce · /vv"},
    "disappear": {"what": "set a chat's disappearing-messages timer on your personal account: off, 24h, 7d, 90d (WhatsApp's presets) or raw seconds. The Go bridge sets DMs and groups; the Baileys rung carries groups only and says so.",
              "usage": "/disappear <off|24h|7d|90d> [chat name]",
              "example": "/disappear 7d",
              "related": "/archive · /mutechat"},
    "fade": {"what": "send ONE message into this chat that deletes itself: fade 30 the words (plain words, .fade, or /fade — same door), or reply to a photo/video/audio with fade 30 [caption] to re-send that media on a fuse. The timer runs from the send; if the route reports the message read/opened first, the fuse re-anchors to that moment (first read only). Delete rides each route's real verb — WhatsApp delete-for-everyone, Telegram revoke, bot deleteMessage — exactly once, never a retry storm. The confirmation never echoes your words. Owner only; on personal surfaces your standing stop halts it and the send + fade journal in /pair journal. Distinct from /disappear, which sets a whole chat's timer.",
              "usage": "fade <seconds> <text> · /fade <seconds> <text> · reply to media with fade <seconds> [caption]",
              "example": "fade 30 for your eyes only",
              "related": "/disappear · /unsend · /sendonce"},
    "setprefix": {"what": "choose ONE extra command prefix beside / — setprefix ! makes !help, !menu, !fade work exactly like their slash forms, on every surface. / and plain words never stop working, so a prefix can never lock you out. Bare setprefix shows the current one; setprefix reset clears it. Owner only.",
              "usage": "setprefix [!] · /setprefix [.] · setprefix reset",
              "example": "setprefix !",
              "related": "/help · /menu"},
    "echo": {"what": "repeat your words into this chat, exactly as typed — echo the words (plain, .echo, or /echo, same door). On personal surfaces it sends as you and journals; in a bot chat the bot says it. Owner only; your standing stop halts the personal send.",
              "usage": "echo <text> · /echo <text>",
              "example": "echo we move at dawn",
              "related": "/say · /fade"},
    "statusmention": {"what": "post a WhatsApp status that mentions people — statusmention @2348012345678 the words: the named numbers ride the status as real mentions (mentionedJid on both bridges), so they are notified, and the @number stays in the text so the mention renders. A photo/video can ride it as caption or reply, like /poststatus. WhatsApp shape only — other surfaces say so and post nothing. Owner only; your standing stop halts it; a landed post journals, and the confirmation counts mentions without repeating numbers into the room.",
              "usage": "statusmention @number [words] · /statusmention @number @number words · reply to media with statusmention @number [caption]",
              "example": "statusmention @2348012345678 happy birthday!",
              "related": "/poststatus · /gstatus · /statusaud"},
    "statusreact": {"what": "while ON, Devon reacts to each contact's WhatsApp status once, as you, with your chosen emoji (default ❤️). A presence-pack toggle: default OFF, your standing stop halts it, and it never sends anyone a message — the reaction is its whole job.",
              "usage": "/statusreact [on|off] · /statusreact emoji <emoji>",
              "example": "/statusreact emoji 🔥",
              "related": "/anticall · /pair"},
    "viewonce": {"what": "see a view-once someone sent you. While the view_once toggle is on, every view-once photo/video that reaches your personal account is kept in your private vault before it can vanish — except on WhatsApp, where view-once cannot be captured from a linked device since November 2026 (WhatsApp withholds it before it ever arrives, so open it on your phone). /viewonce sends the newest capture back into this chat as a normal photo/video you can actually open. Name a number to open an older one, or reply to the original message with it to open exactly that one. Captures are kept per account: with more than one personal account, name the account (its number or id) to open that account's captures — otherwise the chat's own account, else your primary, answers, and the reply names which account it used. Owner only — the captures are yours alone.",
              "usage": "/viewonce · /viewonce <n> · /viewonce (as a reply to the view-once message) · /viewonce list · /viewonce <account> [n|list]",
              "example": "/viewonce",
              "related": "/vv · /pair saved · /pair toggle"},
    "vv": {"what": "short form of /viewonce — reveal a view-once capture from your private vault.",
              "usage": "/vv · /vv <n> · /vv (as a reply) · /vv <account> [n|list]",
              "example": "/vv",
              "related": "/viewonce · /pair saved · /museum shelf view-once-captures"},
    "poststatus": {"what": "post a status as you, from your personal surface: on WhatsApp a text status, or an image/video status when the command rides a photo/video (as its caption, or as a reply to one); on Telegram a story from a photo/video the same way (stories are media posts — there is no text story). From a bot chat it posts a story through the bot's Telegram Business connection instead (the Bot API's postStory — the one story route bots have; bots have no channel-story method). The post lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/poststatus [text] · send a photo/video with /poststatus [caption] as its caption · reply to a photo/video with /poststatus [caption]",
              "example": "/poststatus building while others flex",
              "related": "/statusreact · /pair saved · /pair"},
    "gstatus": {"what": "post a GROUP status as you, from your personal WhatsApp surface — the purple-ring status a group shows (groupStatusMessageV2). TEXT posts today, on the Go engine (the default): an image/video rides the same command but both engines refuse media group statuses for now — the Go engine cannot type the stanza, and the pinned Baileys (6.7.24) has no V2 field in its protocol definitions — and each refusal names its reason, so nothing is ever faked as posted. The group the command runs in, or a named one with /gstatus to <group> [text] (a full group JID, or a group subject — the longest matching subject wins when one prefixes another). The audience is the group's members: the post relays to the group itself, never to a per-person list. It is a WhatsApp shape — from any other surface the command says exactly that and posts nothing. Not /gcstatus: that command reads this group's stats; this one posts a status to a group. The post lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/gstatus [text] · /gstatus to <group> [text] · send a photo/video with /gstatus [caption] as its caption · reply to a photo/video with /gstatus [caption]",
              "example": "/gstatus building while others flex",
              "related": "/poststatus · /gcstatus · /pair saved · /pair"},
    "statusaud": {"what": "read or set who your WhatsApp status goes to — the account's status audience (status privacy list): everyone (contacts), everyone except named people, or only named people. Bare, it reads the current audience back from the account; a set is proven by reading the list back after the write, and the reply carries the values the account confirmed, by name where your chats know the name. People are named as they appear in your chats or by number; an ambiguous name answers with its candidates and changes nothing. It is a WhatsApp shape: Telegram stories publish no audience list a program can read or set, and from a Telegram surface the command says exactly that. Owner only; reading is free, your standing stop halts the set, and a landed change journals.",
              "usage": "/statusaud · /statusaud contacts · /statusaud except Name, +234… · /statusaud only Name, +234…",
              "example": "/statusaud only Ada Lovelace, Bola Ahmed",
              "related": "/poststatus · /statusviewers · /privacy"},
    "statusviewers": {"what": "who has viewed your WhatsApp status: the viewers of your latest /poststatus post, or of the status id you name. WhatsApp gives a linked device no server-side viewer list, so the count is the views the bridge itself has seen — read receipts on your status since it connected — and the reply's coverage line says exactly that; zero seen reads 'no views seen yet', never 'nobody viewed'. Viewers print by name where your chats know it, else by number; a hidden id is worded, never dumped. Owner only; it is a read, so the standing stop does not halt it.",
              "usage": "/statusviewers [status id]",
              "example": "/statusviewers",
              "related": "/poststatus · /statusaud"},
    "sendonce": {"what": "send a photo or video into THIS chat as view-once, as you: the recipient opens it once, then it's gone — the bridges put the real view-once form on the wire (WhatsApp's flag/wrap), verified in the payload, never a permanent copy wearing the label. It is a WhatsApp form: Telegram has no view-once media outside secret chats, and from a Telegram surface the command says exactly that and sends nothing. The media is the command's own attachment or the message it replies to; the tail is the caption. The send lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/sendonce [caption] · send a photo/video with /sendonce [caption] as its caption · reply to a photo/video with /sendonce [caption]",
              "example": "/sendonce for your eyes only",
              "related": "/viewonce · /sendnote · /poststatus"},
    "sendnote": {"what": "send a video into THIS chat as a round video note, as you: the circle form — WhatsApp's ptv message, Telegram's video note on both its surfaces — not a plain rectangular video file. A caption can't ride a video note on either platform, so it follows as its own text message rather than vanishing. The media is the command's own attachment or the message it replies to; the tail is the caption. The send lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/sendnote [caption] · send a video with /sendnote [caption] as its caption · reply to a video with /sendnote [caption]",
              "example": "/sendnote quick update",
              "related": "/sendonce · /poststatus"},
    "chanstory": {"what": "post to a channel as you, from your personal surface: on WhatsApp a channel post (text, or an image/video when the command rides a photo/video) in the channel feed — WhatsApp's Channel Status tray stories are a separate feature no bridge library can post yet, a wall this command names rather than dresses a post up as; on Telegram a channel story from a photo/video the same way (stories are media posts — there is no text story). The channel must be one your account admins: WhatsApp refuses a non-admin server-side, and Telegram also gates channel stories behind the channel's boost level — either refusal comes back in the platform's own words. Followed channels' posts are saved and marked viewed under the same toggles as statuses. The post lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/chanstory channel [text] · send a photo/video with /chanstory channel [caption] as its caption · reply to a photo/video with /chanstory channel [caption] — the channel as its link, JID, invite code or name on WhatsApp, its @name or id on Telegram",
              "example": "/chanstory Gold Signals building while others flex",
              "related": "/poststatus · /pair saved · /pair"},
    "channeltexts": {"what": "pull one channel's stored texts as a FILE (owner ask, 2026-11-08): the export lands in the chat as a document — channel name, timestamps, senders, full texts, media posts as entries with their captions — and the reply carries only the coverage summary (how many posts, the span they cover, the honest limits). WhatsApp texts come from the personal vault's saved channel posts (the sweep's saves, under status_saving); Telegram texts from the vault's brain-isolated channel archive, which keeps posts from when it began — earlier Telegram posts were noted and dropped by the channel posture, and the file's header says so rather than reading as a quiet channel. Your own posted texts are in the pull too, marked as yours. Resolution spans both platforms and never guesses between two channels with the same name: prefix wa: or tg: to pick one. Owner only.",
              "usage": "/channeltexts channel [--days N] [--since DATE] [--until DATE] [--limit N] [--format txt|md|csv] [--pull [N]] — the channel by name, its WhatsApp JID/link or its Telegram @name/id; --pull backfills a Telegram channel's archive from the userbot's history first",
              "example": "/channeltexts Gold Signals --days 7",
              "related": "/chanstory · /pair saved · /pair journal"},
    "convtexts": {"what": "pull one DM's or group's messages as a FILE — the conversation version of /channeltexts (owner ask, 2026-12-06): the export lands in the chat as a document — conversation name, timestamps, senders, full texts, media messages as entries with their captions — and the reply carries only the coverage summary (how many messages, the span they cover, the honest limits). The read is LIVE, not an archive: conversations are never stored, so nothing is written back — Telegram DMs and groups read through the userbot's history, Discord DMs and channels through channel.history, WhatsApp through the ledger's messages for the chat (the bridge's remembered messages for the session, not the phone's full archive — the file's header says so). Your own messages are in the pull too, marked as yours. Resolution spans the platforms and never guesses between two chats with the same name: prefix wa:, tg: or dc: to pick one. A resolved channel is redirected to /channeltexts. Plain /convtexts (and its alias /convtxt) lists every channel + group the stores know — vault channel journal, group registry, WhatsApp chat list, chat-title index, Discord where a store knows it — as buttons over a numbered list; picking one (tap or bare number) pulls its texts as a file, groups live, channels from the stored archive. Owner only.",
              "usage": "/convtexts [conversation] [--days N] [--since DATE] [--until DATE] [--limit N] [--format txt|md|csv] [--pull [N]] — plain lists every channel + group to pick from; or the conversation by name, phone, @name/id (this = this chat); --pull is the read depth (default 100, max 500)",
              "example": "/convtexts Precious --days 7",
              "related": "/convtxt · /channeltexts · /chanstory · /pair journal"},
    "convtxt": {"what": "alias of /convtexts. Plain /convtxt lists every channel + group Devon can reach (Telegram + WhatsApp, Discord where a store knows it) as dynamic buttons over a numbered list — reply with a number or tap, and that chat's texts land as a FILE with the coverage summary: groups through the live /convtexts read, channels through the /channeltexts stored archive. Named, it is /convtexts exactly (a DM's or group's messages as a file). /convtxt page <n> turns the list (20 a page, numbers stable), /convtxt search <words> filters it with real counts. Plain words work: say \"list my channels\" or \"pull the texts from my groups\" in owner DM and the same picker pipeline runs. Owner only.",
              "usage": "/convtxt [conversation] [--days N] [--since DATE] [--until DATE] [--limit N] [--format txt|md|csv] [--pull [N]] — plain lists every channel + group to pick from; options typed plain ride the pick",
              "example": "/convtxt",
              "related": "/convtexts · /channeltexts · /chanstory · /pair journal"},
    "joinlink": {"what": "join a WhatsApp group through its invite link, as you, from a personal surface: the bridge resolves the link first, so a dead link fails before any join attempt — a revoked link and a malformed one answer as the different facts they are. If the group files joins for admin approval, the reply says the request is in — it never claims you are a member before you are; the already-in case answers as itself and takes no action at all. A landed join (or filed request) lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/joinlink chat.whatsapp.com link or its code",
              "example": "/joinlink https://chat.whatsapp.com/AbC123xYz",
              "related": "/leave · /pair"},
    "newgroup": {"what": "create a Telegram group as you, from your personal Telegram surface (the userbot account — the bot surfaces answer where it lives). The group starts with you alone in it; add members with the member verbs afterwards. Telegram's own refusals come back in its words. The creation lands in the personal journal like every act taken as you. Owner only; your standing stop halts it. (WhatsApp group creation already lives in the whatsapp_group_create tool — this verb is the Telegram one.)",
              "usage": "/newgroup title",
              "example": "/newgroup Think Creativity Think Peace",
              "related": "/newchannel · /leave · /pair"},
    "newchannel": {"what": "create a Telegram channel as you, from your personal Telegram surface (the userbot account — the bot surfaces answer where it lives). Telegram caps how many channels one account may create; at the cap its refusal (CHANNELS_TOO_MUCH) comes back in its own words, never swallowed. The creation lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/newchannel title",
              "example": "/newchannel Devon Builds",
              "related": "/newgroup · /chanstory · /leave · /pair"},
    "leave": {"what": "leave a group or channel as you: run it inside the chat to leave that one, or name another chat the way you name chats (a name, a number, or a full key). WhatsApp groups ride the bridge's group_leave; Telegram groups and channels ride the userbot (the bot hat leaves through its own leaveChat when the target is a bot chat). A DM is not leavable and answers as exactly that. The leave lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/leave [chat name]",
              "example": "/leave",
              "related": "/joinlink · /newgroup · /newchannel · /pair"},
    "banchecker": {"what": "the honest ban check. With no argument: your own paired accounts' status and recorded bridge errors (a WhatsApp temporary ban shows up as a connection error there). With a number: whether it's on WhatsApp at all — the only signal WhatsApp publishes for other numbers; it publishes no ban state and this never pretends otherwise.",
              "usage": "/banchecker [phone number]",
              "example": "/banchecker +2348012345678",
              "related": "/pair"},
    "gcstatus": {"what": "this group's real stats, composed from data the surfaces actually hold — member counts, admin rosters, group settings — each labeled with its source. No platform offers a group-stats endpoint (the Bot API least of all), so nothing here is invented.",
              "usage": "/gcstatus (inside the group)",
              "example": "/gcstatus",
              "related": "/statusinfo · /pollres"},
    "statusinfo": {"what": "alias of /gcstatus.",
              "usage": "/statusinfo (inside the group)",
              "example": "/statusinfo",
              "related": "/gcstatus"},
    "pollres": {"what": "a poll's current results, as a reply to it. Real on the personal Telegram surface (the tallies live on the poll media). On WhatsApp the bridges tally the votes they have decrypted on polls they have seen — there is no server tally to fetch, so a poll the bridge never saw (or saw before it last started) says exactly that instead of inventing numbers; votes that arrived undecryptable are named as not counted. The Bot API has no re-read endpoint and says so.",
              "usage": "/pollres (as a reply to a poll)",
              "example": "/pollres",
              "related": "/makepoll · /poll · /gcstatus"},
    "myprofile": {"what": "your personal account's own identity — the name people see, the About text, the profile photo — on WhatsApp and on Telegram, under one grammar: read it bare, change it by naming the part. Telegram adds the username (WhatsApp accounts have none; asked there, the command says so). Before this, Devon could only read a push name off inbound messages; nothing on either account could change. A platform may rate-limit profile changes or refuse a taken username: the refusal comes back in its own words, never retried in a loop. Every landed change lands in the personal journal like every act taken as you. Owner only; your standing stop halts the setters.",
              "usage": "/myprofile · /myprofile name New Name · /myprofile about some text (or: about clear) · /myprofile photo (as a reply to a picture, or its caption) · /myprofile photo remove · Telegram: /myprofile username newhandle (or: username clear)",
              "example": "/myprofile name Devon Owner",
              "related": "/privacy · /addcontact · /pair"},
    "privacy": {"what": "your personal account's privacy settings — who sees your last seen, profile photo, About, status and receipts, who can add you to groups or call you — on WhatsApp and on Telegram, under one grammar. Read them bare; set one category with its value (each platform's own vocabulary, and an out-of-vocabulary pair refuses in words before anything is sent). On WhatsApp, two categories (defense, stickers) can be set on the Go bridge but not read back there, and the Baileys bridge has no updater for them. On Telegram, the settable words are the three rule shapes a bare word can honestly name (all / contacts / none); finer Telegram rules — specific people, close friends, premium — read back as named labels, never squeezed into a word they are not. Those limits answer in the reply, never as a fake success. Every landed change lands in the personal journal. Owner only; your standing stop halts it.",
              "usage": "/privacy · /privacy lastseen contacts — WhatsApp categories: groupadd, lastseen, status, profile, readreceipts, online, calladd, messages, defense, stickers · Telegram categories: lastseen, profile, about, phone, groupadd, calls, p2p, forwards, voice, birthday",
              "example": "/privacy readreceipts none",
              "related": "/myprofile · /pair"},
    "addcontact": {"what": "add a person to your Telegram account's contacts by phone number — she resolves the number to its Telegram account and saves it under the name you give. A number Telegram cannot resolve (not on Telegram, or hidden from phone lookup by its owner's privacy) refuses in words; nothing is half-added. Telegram-personal only: on WhatsApp your contacts live in the phone's address book and the bridges have no verb for them, so asked there the command says exactly that. Every landed add lands in the personal journal. Owner only; your standing stop halts it.",
              "usage": "/addcontact Name | +number",
              "example": "/addcontact Ada Lovelace | +2348000000000",
              "related": "/myprofile · /vcf · /pair"},
    "makepoll": {"what": "post a native poll in this WhatsApp chat, as you, from your personal surface: a question and 2–12 options separated by | — add a leading 'multi |' segment to let people pick several. WhatsApp polls have no quiz mode and are never anonymous (voters are visible by design); a quiz-shaped ask refuses in words rather than posting a different instrument. Read the count back by replying to the poll with /pollres. (The /poll command is the group-economy poll — treasury governance, a different instrument.) A landed poll lands in the personal journal like every act taken as you. Owner only; your standing stop halts it.",
              "usage": "/makepoll Question | Option | Option · /makepoll multi | Question | Option | Option",
              "example": "/makepoll Lunch today? | Pizza | Sushi",
              "related": "/pollres · /poll · /pair"},
    "sendloc": {"what": "drop a location pin in this chat: bare coordinates send a plain pin; add a place name (and optionally its street address) and the pin goes out in the platform's named-place form — WhatsApp's location label, Telegram's venue. Works on every surface the command is run from: your personal WhatsApp, your personal Telegram, or a chat the bot sits in. Coordinates are degrees (latitude −90…90, longitude −180…180); a shape that is not a place refuses in words before anything is sent. On your personal surfaces the pin drops as you and lands in the personal journal. Owner only; your standing stop halts it there.",
              "usage": "/sendloc latitude, longitude · /sendloc latitude, longitude | Place name | Address",
              "example": "/sendloc 6.5244, 3.3792 | Lekki Phase 1 Gate | Admiralty Way, Lekki",
              "related": "/sendcontact · /pair"},
    "sendcontact": {"what": "share a contact card in this chat — the saveable kind: the person's name and number as a native card anyone in the chat can add to their own address book with one tap. Works on every surface the command is run from: your personal WhatsApp, your personal Telegram, or a chat the bot sits in. (Distinct from /addcontact, which saves a person into YOUR Telegram contacts instead of sharing a card outward.) A number that is not dialable shape (7–15 digits) refuses in words before anything is sent. On your personal surfaces the card goes out as you and lands in the personal journal. Owner only; your standing stop halts it there.",
              "usage": "/sendcontact Name | +number",
              "example": "/sendcontact Ada Lovelace | +2348000000000",
              "related": "/addcontact · /vcf · /sendloc"},
    "find": {"what": "search THIS chat's messages for words — the matches come back newest first with their dates, senders and a snippet around the match, and the reply states what was actually searched. The reach differs by surface and is never dressed up: on your Telegram the server searches the chat's real archive; on WhatsApp a linked device gets no server-side search, so the bridge filters the messages it has seen this session (the same reach as her history reads). The bot surface cannot search at all — the Bot API has no message-search endpoint — and says so. A read, not an act as you: your standing stop does not halt it. Owner only.",
              "usage": "/find words to look for",
              "example": "/find the gate code",
              "related": "/findall · /channeltexts"},
    "findall": {"what": "search EVERY chat on this surface for words at once — each match names the conversation it lives in, newest first, with the total count stated when the list is capped. Reach per surface is the /find reach: Telegram's server-side index across the account's chats; on WhatsApp the fan-out over the chats the bridge remembers, each filtered over its session memory. The bot surface has no message search in the Bot API and refuses in words. A read, not an act as you: your standing stop does not halt it. Owner only.",
              "usage": "/findall words to look for",
              "example": "/findall invoice",
              "related": "/find · /channeltexts"},
    "searchall": {"what": "search EVERY chat on EVERY surface for words at once — your WhatsApp and your personal Telegram, merged newest first under one cap, each match naming its platform and its conversation. The reach is the /findall reach on each surface: Telegram's server-side index across the account's chats; on WhatsApp the fan-out over the chats the bridge remembers, each filtered over its session memory. A surface with no paired account, no live adapter, or a refused search is named in the reply and the other surface's hits still show. A read, not an act as you: your standing stop does not halt it. Owner only.",
              "usage": "/searchall words to look for",
              "example": "/searchall invoice",
              "related": "/findall · /find · /channeltexts"},
    "sendlater": {"what": "queue a message to land in THIS chat LATER, from your personal Telegram — Telegram's own scheduled send: Telegram holds the message and delivers it at the instant, nothing is parked here and re-sent. The when is a relative offset (+45s, +30m, +2h, +1d) or an absolute UTC date and time (2026-11-10 14:30); the reply restates the exact instant it parsed. Attach a photo/video (or reply to one) and the media is what gets scheduled, with your words as its caption. Personal Telegram only: the Bot API has no schedule parameter and WhatsApp has no scheduled send in either bridge library — asked there, the command says exactly that. (Distinct from /schedule, the cron-jobs surface.) An act as you: owner only, your standing stop halts it, a landed schedule is journaled.",
              "usage": "/sendlater +2h the words to send · /sendlater 2026-11-10 14:30 the words to send",
              "example": "/sendlater +30m running late — start without me",
              "related": "/poststatus · /sendloc · /pair"},
    "deletechat": {"what": "delete a conversation outright, AS you, on your personal Telegram: the chat and its history go together. A DM is deleted for both sides; a group or channel is removed from your side (leaving a room other people stay in is /leave — a different act). With no name it deletes the chat it is run in; name another chat the way chats are named to delete that one. Telegram's own refusals (a channel whose history only its creator can purge) come back in Telegram's words, never dressed as success. Personal Telegram only — the bot surface cannot delete your conversations and WhatsApp has no delete-chat verb wired. Owner only; your standing stop halts it; a landed deletion is journaled.",
              "usage": "/deletechat · /deletechat <chat name>",
              "example": "/deletechat",
              "related": "/clearhistory · /leave · /archive"},
    "clearhistory": {"what": "wipe a chat's history on your personal Telegram while KEEPING the chat itself — the conversation stays in your list, its messages are gone from your side. With no name it clears the chat it is run in; name another chat the way chats are named to clear that one. (Deleting the conversation entirely is /deletechat.) Personal Telegram only — same platform truth as /deletechat. Owner only; your standing stop halts it; a landed clear is journaled.",
              "usage": "/clearhistory · /clearhistory <chat name>",
              "example": "/clearhistory",
              "related": "/deletechat · /leave · /archive"},
    "botprofile": {"what": "a Telegram bot's OWN public identity — the display name, the long description on its profile page and the short description shown when the profile is shared. These were BotFather-only fields: nothing in Devon could read or change them. Bare reads the bot whose chat you run it in (the gated bot and the personal bot each carry their own); naming a part changes it; 'clear' empties a field (for the name, that reverts to Telegram's default). Length ceilings are the Bot API's own (name 64, description 512, short 120) and refuse in words rather than truncating. Telegram rate-limits identity changes; a refusal comes back in its words. Bot surfaces only — your personal accounts' identity is /myprofile. Owner only (a bot configuration act, never public).",
              "usage": "/botprofile · /botprofile name|description|short text|clear",
              "example": "/botprofile description Devon — your personal AI, on duty.",
              "related": "/myprofile · /invoice"},
    "invoice": {"what": "charge Telegram Stars through one of your bots: an invoice posted into this chat, or — with 'link' first — a shareable t.me invoice link anyone can open and pay. The buyer pays in Stars (XTR) inside Telegram; Telegram runs the checkout, asks the bot to approve it (the pre-checkout query — the adapter answers it, and a payment cannot complete unanswered), and a paid invoice lands back in the chat as a successful_payment receipt carrying the amount, the payload and Telegram's charge id. Title 1–32 characters, description 1–255, price a whole number of Stars; shape problems refuse in words before anything is sent. Bot surfaces only — Stars are a bot payment rail; WhatsApp and personal accounts have no equivalent and say so. Owner only.",
              "usage": "/invoice Title | Description | Stars · /invoice link Title | Description | Stars",
              "example": "/invoice Signal pack | One month of premium signals | 50",
              "related": "/botprofile"},
    "labels": {"what": "your WhatsApp account's labels — the Business organizing tool that tags chats and messages (Needs reply, Paid, VIP…). Read them bare: the list comes back numbered, with each label's color and how many chats wear it, and the reply states what the read actually reached — a linked device gets no label query endpoint on either engine, so the read is the account's app-state sync itself. Manage by the list's numbers, never by ids: create (with one of WhatsApp's twenty colors), rename, delete, tag this chat, or tag the message you reply to. Both engines carry the writes (the Go bridge through WhatsApp's own app-state label patches, Baileys through its label calls). WhatsApp itself allows labels only on Business accounts, so on a consumer account the platform's refusal is the answer, relayed in its own words — never a fake success. Every landed change lands in the personal journal. Owner only; your standing stop halts the writes, the list still reads.",
              "usage": "/labels · /labels new Name [| color] · /labels rename N New Name · /labels delete N · /labels chat N [off] · /labels msg N [off] (as a reply)",
              "example": "/labels new Needs reply | 3",
              "related": "/catalog · /myprofile · /privacy"},
    "catalog": {"what": "your WhatsApp account's product catalog — the Business storefront customers browse from your profile. Read it bare: products come back numbered with prices, and collections when the read carries them; another business's catalog reads by its number. Write by the list's numbers: add a product with the pipe grammar, edit one field (name, price, currency, description), or delete. The writes ride the Baileys engine's business socket — the Go bridge's library (whatsmeow) implements no catalog API at all, so on that engine the bridge itself refuses in words and that refusal is the answer. WhatsApp allows catalog writes only on Business accounts; the platform's refusal relays verbatim, never a fake success. Every landed change lands in the personal journal. Owner only; your standing stop halts the writes, the reads still run.",
              "usage": "/catalog · /catalog <number> · /catalog add Name | price | CUR [| description] · /catalog edit N field value · /catalog del N",
              "example": "/catalog add Ankara Gown | 45000 | NGN | Hand-dyed, size M",
              "related": "/labels · /myprofile"},
    "broadcast": {"what": "WhatsApp broadcast lists — and the honest answer: they live on your phone only. A linked device can't read them, create them, or send to them: the Go bridge's library refuses non-status broadcast sends outright at the library level ('sending to non-status broadcast lists is not yet supported'), and the Baileys engine has no broadcast-list support at all, so there is no bridge verb for Devon to ride on either engine — and inventing one would fake a send that never lands. The one-to-many reach Devon does have on your account is your status: /poststatus posts to it and /statusaud shapes who sees it. Owner only.",
              "usage": "/broadcast",
              "example": "/broadcast",
              "related": "/poststatus · /statusaud"},
    "wpay": {"what": "WhatsApp Pay — and the honest answer: it can't be reached from a linked device. Neither bridge library exposes payments: whatsmeow and Baileys can each read an order's details off an order message, but neither can send or request a payment, and WhatsApp Pay isn't offered in Nigeria on top of that. Nothing is sent or requested; this command exists so the surface answers the question truthfully instead of pretending. Owner only.",
              "usage": "/wpay",
              "example": "/wpay",
              "related": "/catalog · /labels"},
    "vcf": {"what": "export a group's people as one import-ready contacts (.vcf) file — every person a card, their own number with their own name. The roster is assembled from every route Devon has and merged: on WhatsApp the bridge's group roster (its contact-store names included) plus her member ledger; on Telegram her member ledger, the bot's admin list, and the personal surface's member fetch — no single route is a gate. WhatsApp members addressed only by an anonymous LID whose number no store can resolve, and Telegram members whose number their own privacy settings hide, are counted in the reply and left out — a number is never invented, and a Telegram id is never dressed up as one. The reply counts people, cards written and people left out, and names the sources used. The manual shape (/vcf Name | +number, one person per line) makes cards for people who share no group with her. Owner anywhere; inside a group, the owner or a group admin — it hands out people's numbers, so it is never a public command. An export taken on a personal surface lands in the personal journal.",
              "usage": "/vcf (inside the group) · /vcf Group Name · /vcf Name | +number [| +number]",
              "example": "/vcf",
              "related": "/gcstatus · /tagall · /pair journal"},
    "tagall": {"what": "mention every member of this group by name, from your personal surface (the only one that can enumerate a room). Paced in chunks of 50 and capped at 100 members — the cap is named in the reply when a group is bigger.",
              "usage": "/tagall [text]",
              "example": "/tagall meeting in 10",
              "related": "/hidetag · /antitag"},
    "hidetag": {"what": "mention every member of this group WITHOUT visible names — the mention payload rides hidden (WhatsApp mention JIDs / Telegram zero-width mention entities), so the text reads clean while everyone is still notified. Same caps as /tagall.",
              "usage": "/hidetag [text]",
              "example": "/hidetag meeting in 10",
              "related": "/tagall · /antitag"},
    "fakequote": {"what": "send a reply under a fabricated quote — the quoted bubble shows words you write, attributed to the person whose message you reply to (or @mention, or your DM partner). WhatsApp only: both bridges build the quote context themselves; Telegram quotes must anchor a real message, so there the answer names that instead of faking it. Owner only; the confirmation never prints a number.",
              "usage": "/fakequote <words they said> | <your reply> (as a reply to their message, or @mention them first)",
              "example": "/fakequote I owe you lunch | noted, collecting Friday",
              "related": "/tagall · /hidetag"},
    "antitag": {"what": "while ON, a group message that mass-tags you (5+ mentions including yours) is flagged to your DM — at most one flag per chat per hour, with the suppressed count carried into the next flag. Never a callout in the room. A presence-pack toggle; default off.",
              "usage": "/antitag [on|off]",
              "example": "/antitag on",
              "related": "/tagall · /anticall · /pair"},
    "awoo": {"what": "a reaction GIF: the sender awoos at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/awoo [@someone] · /awoo (as a reply to their message)",
            "example": "/awoo",
            "related": "/gif · /react"},
    "baka": {"what": "a reaction GIF: the sender calls the person you name a baka. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/baka [@someone] · /baka (as a reply to their message)",
            "example": "/baka",
            "related": "/gif · /react"},
    "bite": {"what": "a reaction GIF: the sender bites the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/bite [@someone] · /bite (as a reply to their message)",
            "example": "/bite",
            "related": "/gif · /react"},
    "blush": {"what": "a reaction GIF: the sender blushes at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/blush [@someone] · /blush (as a reply to their message)",
            "example": "/blush",
            "related": "/gif · /react"},
    "bonk": {"what": "a reaction GIF: the sender bonks the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/bonk [@someone] · /bonk (as a reply to their message)",
            "example": "/bonk",
            "related": "/gif · /react"},
    "bored": {"what": "a reaction GIF: the sender yawns at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/bored [@someone] · /bored (as a reply to their message)",
            "example": "/bored",
            "related": "/gif · /react"},
    "bully": {"what": "a reaction GIF: the sender bullies the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/bully [@someone] · /bully (as a reply to their message)",
            "example": "/bully",
            "related": "/gif · /react"},
    "cringe": {"what": "a reaction GIF: the sender cringes at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/cringe [@someone] · /cringe (as a reply to their message)",
            "example": "/cringe",
            "related": "/gif · /react"},
    "cry": {"what": "a reaction GIF: the sender cries beside the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/cry [@someone] · /cry (as a reply to their message)",
            "example": "/cry",
            "related": "/gif · /react"},
    "cuddle": {"what": "a reaction GIF: the sender cuddles the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/cuddle [@someone] · /cuddle (as a reply to their message)",
            "example": "/cuddle",
            "related": "/gif · /react"},
    "dance": {"what": "a reaction GIF: the sender dances with the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/dance [@someone] · /dance (as a reply to their message)",
            "example": "/dance",
            "related": "/gif · /react"},
    "facepalm": {"what": "a reaction GIF: the sender facepalms at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/facepalm [@someone] · /facepalm (as a reply to their message)",
            "example": "/facepalm",
            "related": "/gif · /react"},
    "feed": {"what": "a reaction GIF: the sender feeds the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/feed [@someone] · /feed (as a reply to their message)",
            "example": "/feed",
            "related": "/gif · /react"},
    "glomp": {"what": "a reaction GIF: the sender glomps the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/glomp [@someone] · /glomp (as a reply to their message)",
            "example": "/glomp",
            "related": "/gif · /react"},
    "handhold": {"what": "a reaction GIF: the sender holds hands with the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/handhold [@someone] · /handhold (as a reply to their message)",
            "example": "/handhold",
            "related": "/gif · /react"},
    "handshake": {"what": "a reaction GIF: the sender shakes hands with the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/handshake [@someone] · /handshake (as a reply to their message)",
            "example": "/handshake",
            "related": "/gif · /react"},
    "happy": {"what": "a reaction GIF: the sender smiles at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/happy [@someone] · /happy (as a reply to their message)",
            "example": "/happy",
            "related": "/gif · /react"},
    "highfive": {"what": "a reaction GIF: the sender high-fives the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/highfive [@someone] · /highfive (as a reply to their message)",
            "example": "/highfive",
            "related": "/gif · /react"},
    "hug": {"what": "a reaction GIF: the sender hugs the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/hug [@someone] · /hug (as a reply to their message)",
            "example": "/hug",
            "related": "/gif · /react"},
    "kiss": {"what": "a reaction GIF: the sender kisses the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/kiss [@someone] · /kiss (as a reply to their message)",
            "example": "/kiss",
            "related": "/gif · /react"},
    "laugh": {"what": "a reaction GIF: the sender laughs at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/laugh [@someone] · /laugh (as a reply to their message)",
            "example": "/laugh",
            "related": "/gif · /react"},
    "lick": {"what": "a reaction GIF: the sender licks the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/lick [@someone] · /lick (as a reply to their message)",
            "example": "/lick",
            "related": "/gif · /react"},
    "nom": {"what": "a reaction GIF: the sender noms the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/nom [@someone] · /nom (as a reply to their message)",
            "example": "/nom",
            "related": "/gif · /react"},
    "pat": {"what": "a reaction GIF: the sender pats the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/pat [@someone] · /pat (as a reply to their message)",
            "example": "/pat",
            "related": "/gif · /react"},
    "poke": {"what": "a reaction GIF: the sender pokes the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/poke [@someone] · /poke (as a reply to their message)",
            "example": "/poke",
            "related": "/gif · /react"},
    "pout": {"what": "a reaction GIF: the sender pouts at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/pout [@someone] · /pout (as a reply to their message)",
            "example": "/pout",
            "related": "/gif · /react"},
    "shrug": {"what": "a reaction GIF: the sender shrugs at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/shrug [@someone] · /shrug (as a reply to their message)",
            "example": "/shrug",
            "related": "/gif · /react"},
    "slap": {"what": "a reaction GIF: the sender slaps the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/slap [@someone] · /slap (as a reply to their message)",
            "example": "/slap",
            "related": "/gif · /react"},
    "sleep": {"what": "a reaction GIF: the sender sleeps beside the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/sleep [@someone] · /sleep (as a reply to their message)",
            "example": "/sleep",
            "related": "/gif · /react"},
    "smile": {"what": "a reaction GIF: the sender smiles at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/smile [@someone] · /smile (as a reply to their message)",
            "example": "/smile",
            "related": "/gif · /react"},
    "smug": {"what": "a reaction GIF: the sender looks smug at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/smug [@someone] · /smug (as a reply to their message)",
            "example": "/smug",
            "related": "/gif · /react"},
    "stare": {"what": "a reaction GIF: the sender stares at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/stare [@someone] · /stare (as a reply to their message)",
            "example": "/stare",
            "related": "/gif · /react"},
    "thumbsup": {"what": "a reaction GIF: the sender gives the person you name a thumbs up. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/thumbsup [@someone] · /thumbsup (as a reply to their message)",
            "example": "/thumbsup",
            "related": "/gif · /react"},
    "tickle": {"what": "a reaction GIF: the sender tickles the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/tickle [@someone] · /tickle (as a reply to their message)",
            "example": "/tickle",
            "related": "/gif · /react"},
    "wave": {"what": "a reaction GIF: the sender waves at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/wave [@someone] · /wave (as a reply to their message)",
            "example": "/wave",
            "related": "/gif · /react"},
    "wink": {"what": "a reaction GIF: the sender winks at the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/wink [@someone] · /wink (as a reply to their message)",
            "example": "/wink",
            "related": "/gif · /react"},
    "yeet": {"what": "a reaction GIF: the sender yeets the person you name. Fetched fresh from her reaction sources (waifu.pics / nekos.best, health-checked; the bytes are sniffed as a real animation before they can ride), with her library as the floor. The caption rides the GIF itself and names who did it to whom; name nobody and Devon performs it herself.",
            "usage": "/yeet [@someone] · /yeet (as a reply to their message)",
            "example": "/yeet",
            "related": "/gif · /react"},
    "pulse": {"what": "briefing slots (morning, afternoon, evening, midnight, plus any you add): status is HEALTH (last/next runs, stale flags, job + model), config is the EDITABLE settings — different answers, never the same render. Edit time/timezone/voice/policy right here; each briefing covers what's new since the last one and long briefings arrive in full, paginated. The anchor verbs (anchor|confirm|drift|adopt) report the timezone anchor the slots hang on.",
             "usage": "/pulse status [slot] (health) · /pulse config [slot] (editable) · /pulse set <slot> time 07:00 tz Africa/Lagos · /pulse set <slot> timezone Africa/Lagos · /pulse set owner timezone Africa/Lagos · /pulse add <name> <time> [tz <timezone>] [voice] · /pulse remove <slot> · /pulse rename <slot> <name> · /pulse voice <slot> on|off · /pulse on|off <slot> · /pulse policy [slot] skip|catchup|window:6 · /pulse edit <slot> time (button asks, type the answer; cancel safe) · /pulse group status|config|set|edit|run (this group's own slots, group admins) · /pulse run [slot|all] · /pulse catchup [slot|all] · /pulse ensure · /pulse stories [batch] [page] | anchor|confirm|drift|adopt", "example": "/pulse set morning time 07:00 tz Africa/Lagos",
             "related": "/news · /brief"},
    "motivation": {"what": "daily motivation, morning and evening: the armed rolls, the last runs and whether the pool is stocked — or a fresh piece now, written for you from the Library, never a bare news headline.",
             "usage": "/motivation [status|now|history] [morning|evening]", "example": "/motivation now",
             "related": "/wisdom · /qcard · /quote"},
    # (no second "research" entry: the single entry above is the web-research page)
    "code": {"what": "the coding bot: drafts code, runs it in the sandbox, fixes until the acceptance command passes; the real file lands in her workspace.",
             "usage": "/code <what to build>", "example": "/code a todo cli in python",
             "related": "/py /devon /task"},
    "py": {"what": "run python in the sandbox; -s name keeps a session, -r resets it.",
           "usage": "/py <code> [-s name] [-r]", "example": "/py print(6*7)",
           "related": "/code"},
    "checkpoint": {"what": "snapshot the coding workdir + session state so a bad run can be rewound.",
           "usage": "/checkpoint [label]", "example": "/checkpoint before refactor",
           "related": "/rewind /checkpoints /code"},
    "rewind": {"what": "restore a checkpoint's files (HEAD never moves); a pre-rewind safety checkpoint is saved first.",
           "usage": "/rewind [n]", "example": "/rewind 1",
           "related": "/checkpoint /checkpoints"},
    "checkpoints": {"what": "list saved coding checkpoints, newest first.",
           "usage": "/checkpoints", "example": "/checkpoints",
           "related": "/checkpoint /rewind"},
    "remember": {"what": "store something in her long-term memory.",
                 "usage": "/remember <text> [kind] [tags:a,b]",
                 "example": "/remember mom's birthday is May 4 tags:people",
                 "related": "/recall /forget"},
    "review": {"what": "how well did I represent you? reviews my autonomous actions on your behalf — outcomes, quality scores, weak spots.",
                 "usage": "/review [days]  (also: /how did I do)",
                 "example": "/review 7",
                 "related": "/spending"},
    "representations": {"what": "the raw representation records behind /review — every autonomous action on your behalf with its outcome and the grant it ran under (owner-confirmed / owner-direct / owner-designated), plus the append-only audit trail of reads and edits. /review is the quality-scored summary; this is the records themselves.",
                 "usage": "/representations [days] | show <id> | audit [id]",
                 "example": "/representations show rep_abc123",
                 "related": "/review"},
    "tutor": {"what": "socratic tutoring — guide-me questions or just-tell-me teaching, with a mistake notebook.",
                 "usage": "/tutor [guide me] <topic> | /tutor answer <text> | /tutor hint | /tutor status | /tutor stop",
                 "example": "/tutor guide me fractions",
                 "related": "/review"},
    "tour": {"what": "smoke-test every command with safe read-only probes — finds broken commands without running anything destructive. /tour <command> deep-probes one. Bare /tour runs in the background behind one ack (long verbs never block the reply) and the report lands in the chat when it's done — /jobs for status, /jobs cancel to stop it, --sync to run it inline instead.",
             "usage": "/tour | /tour <command> | /tour --sync",
             "example": "/tour research",
             "related": "/help /status /redteam /heal /jobs"},
    "heal": {"what": "self-healing loop — finds broken commands (tour), diagnoses them (error doctor), auto-fixes safe patterns (unbound-variable init, dead-method rescue), verifies, and reports. Each fix is git-committed for reversibility. Bare /heal runs in the background behind one ack (long verbs never block the reply) and the report lands in the chat when it's done — /jobs for status, /jobs cancel to stop it, --sync to run it inline instead.",
             "usage": "/heal | /heal --dry | /heal <command> | /heal --sync",
             "example": "/heal --dry",
             "related": "/tour /help /jobs"},
    "errors": {"what": "error ledger + learned-fix knowledge base, human-readable: health snapshot, newest incidents, top failures and groups, error budgets (freeze/warn), and ack/resolve on error groups. Owner-only.",
             "usage": "/errors | /errors list [subsystem] [n] | /errors top [n] | /errors budgets | /errors ack <fingerprint-prefix> | /errors resolve <fingerprint-prefix>",
             "example": "/errors top",
             "related": "/heal /diagnose /doctor"},
    "diagnose": {"what": "error doctor over pasted text or the newest incident: names the root cause, the fix, and — when the system already learned one for this fingerprint — the learned fix. Owner-only.",
             "usage": "/diagnose <pasted traceback or error line> | /diagnose last",
             "example": "/diagnose last",
             "related": "/errors /heal /doctor"},
    "update": {"what": "Self-update from chat: mission gate (refuses mid-mission), checkpoint resumable missions, transactional pull + migrate + health-check (auto-rollback on failure), then restart and resume. The chat layer over `nm update`.",
             "usage": "/update",
             "example": "/update",
             "related": "/pull /deploy /restart /mission"},
    "pull": {"what": "Pull the latest code (git pull --ff-only) without restarting. The running process keeps its loaded code; new code takes effect on the next restart. Refuses mid-mission.",
             "usage": "/pull",
             "example": "/pull",
             "related": "/update /deploy /restart"},
    "deploy": {"what": "Deploy this code: same as /update (gate + checkpoint + pull + restart).",
             "usage": "/deploy",
             "example": "/deploy",
             "related": "/update /pull /restart"},
    "restart": {"what": "Restart the process: mission gate, checkpoint resumable missions, restart, resume from checkpoints. No code pull — use /update for that.",
             "usage": "/restart",
             "example": "/restart",
             "related": "/update /mission"},
    "course": {"what": "WAEC/JAMB course builder — scoping questions, syllabus-mapped lessons, embedded tutor.",
                 "usage": "/course <topic> | /course waec <subject> | /course set <field> <value> | /course build | /course list | /course teach <id>",
                 "example": "/course quadratic equations",
                 "related": "/tutor"},
    "routine": {"what": "natural-language smart-home routines — \"every morning at 7, kitchen lights + coffee\" → validated automation. You confirm before it activates.",
               "usage": "/routine <natural language> | /routine confirm <id> | /routine list",
               "example": "/routine every morning at 7 turn on the kitchen lights",
               "related": "/schedule"},
    "home": {"what": "home digital twin — your home's persistent model: current state, what changed, anomalies. Statistical, not 'intelligent'.",
             "usage": "/home status | /home what changed [hours] | /home unusual?",
             "example": "/home unusual?",
             "related": "/routine"},
    "store": {"what": "self-hosted storefronts — Medusa (zero platform tax) or WooCommerce (budget). Provision, AI catalog, conversational management. Commerce organs: own catalog, storefront pages, payments (Paystack/Flutterwave/Monnify/M-Pesa/Stripe), invoices, subscriptions, shipping quotes + tracking, reconciliation into the finance ledger, support tickets, monthly reports, Nigeria VAT.",
              "usage": "/store provision <business> | /store woo <business> <url> | /store list | /store catalog <id> <desc> | /store <id> <instruction>",
              "example": "/store provision SuyaSpot",
              "related": "/routine"},
    "shop": {"what": "shop profile + business authority — the owner-editable shop facts (brand voice, prices, delivery/return policy, product facts, FAQs) and what Devon may decide alone vs must ask about (discounts, refunds, delivery-date promises, posts, DMs), per account, defaulting to SAFE.",
             "usage": "/shop | /shop set <field> <value> | /shop policy [key value] | /shop autonomy <account> <safe|standard|trusted> | /shop product <id> <name> <price_kobo> [sizes] | /shop faq <question> | <answer> | /shop ask <question>",
             "example": "/shop policy discount 0",
             "related": "/store"},
    "mandate": {"what": "payment mandates — the agent's standing authority to move money (scope, per-transaction and daily caps, expiry). Every money-moving dispatch checks the active mandate.",
              "usage": "/mandate issue <scope> <per-txn-₦> [per-day-₦] [days-valid] | /mandate list | /mandate revoke <id> | /mandate stop all",
              "example": "/mandate issue transfer 50000 200000 30",
              "related": "/spend"},
    "train": {"what": "recovery-gated training plans — text-to-structured-plan (12-week blocks), daily workouts gated by readiness (HRV/sleep/RHR), voice coaching cues. Never a hard session on a low-recovery day.",
              "usage": "/train plan <goal> [equipment] [weeks] | /train today | /train readiness | /train log [completed|skipped] [rpe] [notes] | /train list",
              "example": "/train plan strength full 12",
              "related": "/health"},
    "form": {"what": "Seer-powered form coach — video movement analysis (squat/deadlift/push-up/plank/lunge) with per-checkpoint fixes, running gait risk flags, and mobility work fed back into today's training.",
              "usage": "/form analyze <video-or-photo> <exercise> | /form gait <video> | /form movements | /form apply <analysis-id>",
              "example": "/form analyze /tmp/squat.mp4 squat",
              "related": "/train"},
    "film": {"what": "VOD film study — upload a match/gameplay video → 3 mistakes + 3 good plays with timestamps, coaching notes, and a longitudinal playstyle fingerprint.",
              "usage": "/film analyze <video> <game> [exercise] | /film games | /film fingerprint [game] | /film list [game] | /film export <id>",
              "example": "/film analyze /tmp/match.mp4 valorant",
              "related": "/form"},
    "audio": {"what": "Transcript-as-timeline audio editing — transcribe any voice note/meeting with word timings, then edit the text: deletions cut, rewrites re-speak in the speaker's cloned voice.",
              "usage": "/audio edit <file> [lang] | /audio fillers <file> [lang] | /audio enhance <file>",
              "example": "/audio fillers /tmp/voice_note.m4a",
              "related": "/podcast"},
    "overview": {"what": "Interactive Audio Overviews — turn research/notes into a two-host podcast you can interrupt and question. Grounded in your sources; refuses rather than confabulates.",
              "usage": "/overview make <deep-dive|debate|brief> [lang] <Title :: text ;; Title2 :: text2> | /overview list | /overview ask <question> | /overview voices",
              "example": "/overview make deep-dive yo-ekiti \"Lagos rents :: notes here\"",
              "related": "/audio"},
    "character": {"what": "Conversational story characters — interview the people in your books, in character, with a hard knowledge cutoff. Spoiler discipline: the character only knows up to their chapter cutoff, enforced in the system prompt.",
              "usage": "/character list | /character talk <name> <question> | /character add <name> [book] [--cutoff N] | /character cutoff <name> <chapter> | /character forget <name> | /character provision [xtts|rvc|faceswap|all|status]",
              "example": "/character talk Renfield what do you want most?",
              "related": "/overview"},
    "audiobook": {"what": "EPUB → audiobook, one click — chaptered TTS in your cloned voice, LUFS-mastered, with AI-disclosure metadata attached per store (ACX, Spotify, Kobo).",
              "usage": "/audiobook make <epub> [narrator=<ref>] [chapter:2=<ref>] [stores...] | /audiobook status",
              "example": "/audiobook make mybook.epub narrator=voice.wav spotify kobo",
              "related": "/overview /audio"},
    "graph": {"what": "Live world-graph planning substrate — people, projects, commitments, flights and deadlines as nodes with depends_on/blocks edges. Disruptions propagate: cancel a flight and every dependent meeting gets flagged.",
              "usage": "/graph add <type> <label> | /graph link <from-id> <to-id> <type> | /graph disrupt <id> [note] | /graph show [id] | /graph breaks <id> | /graph path | /graph sync",
              "example": "/graph add schedule \"Lagos flight 14:00\"",
              "related": "/routine"},
    "route": {"what": "Predict → Build → Solve routing — \"I need to do these 5 things this afternoon\" → optimal order with honest arrival times. The cost model learns from your recorded trips.",
              "usage": "/route plan <stop1>; <stop2>; ... | /route add <label> [lat,lng] | /route stops | /route record <from> > <to> <min> [kobo] | /route stats",
              "example": "/route plan home; market; bank",
              "related": "/graph"},
    "eta": {"what": "Honest time estimates — every promise ships a band, not a point. Bands widen after misses; quoted deadlines are the conservative end.",
            "usage": "/eta <task-type> [seg=min] ... | /eta record <task> <predicted-min> <actual-min> | /eta risk <task> <elapsed-min> | /eta stats [task]",
            "example": "/eta research prep=10 read=20 write=15",
            "related": "/route"},
    "congestion": {"what": "Multi-agent congestion prediction — per-resource queue depth with jam forecasting before fan-out. Back off, switch provider, or stagger.",
            "usage": "/congestion status | /congestion register <name> [kind] [capacity] | /congestion advise <resource> [agents=N] | /congestion predict <resource> | /congestion alternate <resource> <alternate>",
            "example": "/congestion advise groq-key agents=6",
            "related": "/route"},
    "planning": {"what": "Unified planning organ — world graph, routing, honest estimates, congestion, what-if and logistics in one place, with disruption alerts over open commitments. The graph/route/eta/congestion verbs are the same as /graph, /route, /eta, /congestion.",
              "usage": "/planning status | /planning alerts | /planning graph <verbs> | /planning route <verbs> | /planning eta <verbs> | /planning congestion <verbs> | /planning whatif <decision> | <opt1; opt2> | /planning logistics <name> | <origin> | <destination> | <weight_kg> [| distance_km | carrier] | /planning montecarlo <task> | <opt; likely; pessimistic> ... | /planning pert <task> <o> <m> <p> | /planning calibration | /planning failures",
              "example": "/planning status",
              "related": "/graph /route /eta /congestion /decisions /commitments"},
    "scam": {"what": "General scam-signal assessment of any message, text, link or listing: descriptor scoring (urgency, advance-fee, impersonation, OTP/credential requests, too-good pricing, off-platform pressure) plus offline structural URL checks (lookalike brands, IP hosts, shorteners); listing adds the property checks, links=feeds adds live threat-feed evidence. Heuristic patterns, not proof — status says what is verified.",
            "usage": "/scam assess <paste the message> | /scam listing <link or listing text> | /scam status | /scam caps",
            "example": "/scam assess Act now! Send money upfront to claim your prize",
            "related": "/scamcheck"},
    "scamcheck": {"what": "Nigerian rental scam check — six automated checks on any listing: price anomaly, duplicates, reverse-image, illegal fees, vague address, payment channel.",
            "usage": "/scamcheck <jiji/propertypro link or listing text> [photo:<path>]",
            "example": "/scamcheck https://jiji.ng/...",
            "related": "/contract"},
    "passport": {"what": "Verify-once rental passport — reusable tenant profile: KYC summary, income band (never exact), rental history, references, vault document references. Owner only.",
            "usage": "/passport generate [name] | show [id] | income <band> | history add <address> | <landlord> | <years> | ref add <name> | <relationship> | <contact-ref-id> | doc add <vault-doc-id> | <label> | export [id]",
            "example": "/passport generate",
            "related": "/truecost /scamcheck"},
    "truecost": {"what": "True rental move-in cost — parses a listing's fee language, fills gaps with Lagos norms (agency 10%, legal 10%), shows headline vs real move-in. Owner only.",
            "usage": "/truecost <paste listing text> | /truecost afford <listing text>",
            "example": "/truecost 2br Yaba ₦2,200,000/yr",
            "related": "/passport /scamcheck"},
    "value": {"what": "DIY property valuation — value RANGE (not a point) with confidence band and comparables. Thin markets get honestly wide bands.",
            "usage": "/value <e.g. '2br flat in Surulere'> — then /valuepick <id> <1,2,4> to refine from the comps you trust",
            "example": "/value 2br Surulere",
            "related": "/scamcheck /truecost"},
    "valuepick": {"what": "Comp-picker — refine a value estimate from the comparables you keep. Redfin trick.",
            "usage": "/valuepick <estimate id> <comp numbers, e.g. 1,2,4>",
            "example": "/valuepick val_abc123 1,2,4",
            "related": "/value"},
    "trigger": {"what": "Devon's automations — event-condition-action triggers (schedule/file/price/message/webhook/entity/bus/url/saved-search sources; notify/message/command/mission actions). List, inspect, create from templates or simple forms, enable/disable, fire manually, read history and the failure ledger. Owner only.",
            "usage": "/trigger list | /trigger show <id> | /trigger add template <name> | /trigger remove <id> | /trigger enable <id> | /trigger disable <id> | /trigger run <id> | /trigger history <id> | /trigger status | /trigger templates | /trigger failures",
            "example": "/trigger list",
            "related": "/watch /schedule /registry"},
    "sync": {"what": "Multi-device replication — HLC-ordered per-field sync with the hub/peer, typed namespaces with visible conflicts, preview before you push, history, tombstone GC. Push pushes, pull pulls, both does both. Owner only.",
            "usage": "/sync status | /sync keys | /sync get <key> | /sync put <key> <value> | /sync delete <key> | /sync push | /sync pull | /sync both | /sync preview | /sync history | /sync ns list | /sync auto status",
            "example": "/sync status",
            "related": "/backup /db /registry"},
    "watch": {"what": "Persistent match alerts — saved searches that push the moment a listing matches: 'tell me the moment a 2-bed under \u20a61.5M hits Yaba'. Property first; gig/flight inherit. Auto-expires (7/14/28d). Owner only.",
            "usage": "/watch 2bed Yaba under 1.5m [for 7|14|28 days] | /watch gig <query> | /watch flight <route> | /watch list | /watch stop <id> | /watch check",
            "example": "/watch 2bed Yaba under 1.5m",
            "related": "/track /scamcheck"},
    "aeo": {"what": "AEO/GEO visibility tracking — share of answer, not rank. Fans prompts to ChatGPT/Claude/Gemini/Perplexity, parses citations, two-model cross-checks mentions, reports confirmed share. Owner only.",
            "usage": "/aeo track <brand> [prompt1; prompt2; …] | /aeo report [brand] | /aeo briefs [brand]",
            "example": "/aeo track Acme",
            "related": "/research"},
    "brief": {"what": "SERP-derived content brief — keywords, questions people ask, competitor angles, outline. First step of the brief-first pipeline: no brief, no draft, no schedule. Owner only.",
            "usage": "/brief <topic> | /brief run <topic>",
            "example": "/brief nigerian landlords",
            "related": "/content"},
    "content": {"what": "Brief-first content pipeline — score drafts against their brief, predict engagement, schedule (refuses drafts with no brief attached). Owner only.",
            "usage": "/content score <draft> | /content schedule <draft_id> <when> | /content run <topic>",
            "example": "/content score Lagos rents are wild right now",
            "related": "/brief"},
    "guardrails": {"what": "Rule-based ad guardrails — autonomous-spend safety. 'pause if CPA > X for 3 days', 'scale 20% if ROAS > 3'. Spend actions need an adspend mandate; explicit overrides bypass rules but never the mandate. Audit-logged. Owner only.",
            "usage": "/guardrails add <rule> | list | run | override <action> <adset> [pct] | stop <id> | audit",
            "example": "/guardrails add pause if cpa > ₦50000 for 3 days on adset123",
            "related": "/mandate /send"},
    "cost": {"what": "Transparent spend display — 'this answer cost $0.003' after every reply (toggleable), today's metered spend, and research budget caps. Builds trust; the router already meters every call. Owner only.",
            "usage": "/cost [on|off] | /cost budget $0.50",
            "example": "/cost on",
            "related": "/research"},
    "competitor": {"what": "No-access competitor intel — benchmark any public account without logins or credentials. Content pillars, posting cadence by format, engagement trends, window-vs-window digests, plus an AEO share-of-answer face-off against your brand. Owner only.",
            "usage": "/competitor track <account> [platform] | report <account> [platform] | digest [account] | list | untrack <account> | vs <competitor> <your-brand>",
            "example": "/competitor report rivalbrand",
            "related": "/aeo /brief"},
    "send": {"what": "Self-hosted send layer — Devon owns the mailgun. SQLite queue, per-provider sliding-window rate limits, exponential-backoff retry, DSN bounce processing with auto-blocklist, conditional templates, provider registry (SMTP/SES/Twilio/custom). Every bulk send routes through #68 cost-awareness. Owner only.",
            "usage": "/send template add <name> | <body> | /send provider add <name> <kind> [rate/min] | /send campaign <template> to <a@b.com, c@d.com> [via <provider>] | /send process | /send queue | /send status | /send bounce <address>",
            "example": "/send campaign launch to a@x.com, b@y.com via ses-main",
            "related": "/aeo /watch"},
    "leads": {"what": "Comment → DM → lead social-sales loop (ManyChat pattern). Keyword triggers on post comments fire auto-DM flows → lead capture → CRM → follow-up. WhatsApp legs priced through #68 cost-awareness; explicit 'DM everyone' commands always execute. Owner only.",
            "usage": "/leads trigger <post_id> <KEYWORD> [platform] | /leads triggers | /leads list [status] | /leads dm <contact> | /leads everyone <post_id>",
            "example": "/leads trigger post123 PRICE instagram",
            "related": "/send /content /aeo"},
    "track": {"what": "flight price watchers — 'track this for me' as persistent monitoring. Daily Duffel checks, owner-DM alert on drops with [Book] [Dismiss].",
              "usage": "/track LOS LHR 2026-12-01 [under 400k] | /track list",
              "example": "/track LOS LHR 2026-12-01 under 400k",
              "related": "/untrack"},
    "untrack": {"what": "stop a flight price watcher.",
              "usage": "/untrack <watch_id>",
              "example": "/untrack watch_abc123",
              "related": "/track"},
    "trip": {"what": "auto itineraries — forward a booking confirmation (email, PDF, screenshot) and get a structured trip with times, PNRs, calendar sync, and a document vault.",
              "usage": "/trip | /trip <id> | /trip add <text> | /trip calendar <id> | /trip docs <id>",
              "example": "/trip add Booking confirmation: BA075 LOS→LHR departs 22:45 PNR ABC123",
              "related": "/track"},
    "travelclient": {"what": "white-label travel assistants — per-client bots with isolated knowledge and shared travel infra (Duffel, watchers, itineraries). VIKI Nigeria template included.",
              "usage": "/travelclient create <name> | /travelclient knowledge <id> <title> | <text> | /travelclient ask <id> <q> | /travelclient spend <id> | /travelclient list | /travelclient viki [airline]",
              "example": "/travelclient viki ValueJet",
              "related": "/track"},
    "i18n": {"what": "catalog translations, plurals and locale formatting — the i18n organ's own surface (the `i18n` brain tool and `nm i18n` are the same control). /i18n shows status + coverage across the 16 catalog locales; translate renders one catalog key in a locale and names the locale that actually served it (a key no catalog carries renders as its English source string and says so — a translation is never invented); plural picks the CLDR form for a count; check runs the checker gate; format renders numbers/dates/currency/percent in a locale's shape; bridge maps a family region pack to i18n locales + the translation-ladder code for each. Machine translation itself stays on the `translate` tool / llm ladder. Owner-only.",
              "usage": "/i18n | /i18n locales | /i18n translate <locale> <key> [name=value …] [count=N] | /i18n plural <locale> <key> <count> | /i18n check | /i18n format number <locale> <value> [decimals=N] | /i18n format date <locale> <YYYY-MM-DD> [short|medium|long] | /i18n format currency <locale> <amount> [CODE] | /i18n format percent <locale> <0.125> | /i18n bridge <pack> | /i18n mt <locale>",
              "example": "/i18n translate yo \"Welcome to **{group}**!\" group=Lagos   ·   /i18n format number de 1234567.89",
              "related": "/translate /map"},
    "location": {"what": "consent-gated location primitives — the location organ's own surface (the `location` brain tool and `nm location` are the same control). Fences, reminders, supplied-pin evaluation and live shares over the same stores `/map fence` and `/map share` use; nothing here polls GPS and every evaluation takes a location the owner supplied. Consent is opt-in per scope (geofence / reminders / live-share) and re-checked at evaluation time; adding a fence grants the geofence scope, a reminder grants reminders. Live shares ride the same NM_MAPS_LIVE_SHARE gate as `/map share`; the share ceiling is NM_LOCATION_MAX_SHARE_S (0 = unlimited). Owner-only.",
              "usage": "/location | /location consent [grant|revoke <scope>] | /location fence add circle <lat,lon> <radius_m> <label> | /location fence add polygon <lat,lon>;<lat,lon>;… <label> | /location fence list | /location fence remove <id|label> | /location remind <fence> <enter|exit> <message> | /location reminders | /location unremind <id> | /location rearm <id> | /location pin <lat,lon> | /location share start <chat> <minutes> [precision] | /location share stop [id] | /location share status | /location share decisions [N]",
              "example": "/location fence add circle 6.5244,3.3792 500 home   ·   /location pin 6.5244,3.3792",
              "related": "/map /trip"},
    "travel": {"what": "the whole travel organ on one verb — the unified travel control (the `travel` brain tool and `nm travel` are the same control). Price watchers (Duffel fares, honest no-provider reporting), auto-itineraries from booking confirmations, visa advisory, the airport dataset, white-label clients, and group trips. The older verbs stay: /track + /untrack for watchers, /trip for itineraries, /gtrip for group trips, /travelclient for white-label. Owner-only.",
              "usage": "/travel | /travel watch add <orig> <dest> <date> [threshold N] | /travel watches | /travel unwatch <id> | /travel check [id] | /travel history <id> | /travel forecast <id> | /travel grid <orig> <dest> <date…> | /travel trip list | /travel trip <id> | /travel trip add <text> | /travel trip status <id> | /travel trip timeline <id> | /travel trip conflicts <id> | /travel trip packing <id> | /travel trip ics <id> | /travel trip docs <id> | /travel trip delete <id> | /travel visa <origin> <dest> <passport> | /travel visa <trip_id> <passport> | /travel airports [status|refresh|<IATA>] | /travel client list | /travel client create <name> | /travel client ask <id> <q> | /travel client knowledge <id> <title> | <text> | /travel client spend <id> | /travel client onboard <id> | /travel client stats <id> | /travel client docs <id> | /travel client templates | /travel client template <kind> <name> | /travel client escalate <text> | /travel gtrip …",
              "example": "/travel watch add LOS LHR 2027-01-15 threshold 5   ·   /travel visa NG GH NG",
              "related": "/track /trip /gtrip /travelclient"},
    "health": {"what": "patient-side health timeline — your own log of symptoms, visits, meds, measurements. Tracking only; not medical advice. Plus biometric coaching: /health ask, /health readiness, /health week (HealthKit/Health Connect data).",
               "usage": "/health log <text> | /health timeline | /health summary [days] | /health route <symptoms> | /health costs | /health prep [symptoms] | /health visited <notes>",
               "example": "/health route headache and fever since morning",
               "related": "/tutor"},
    "ekiti": {"what": "Ekiti/Ilawe Ekiti dialect tutoring — conversation, debate, pronunciation, reference audio.",
                 "usage": '/ekiti converse <text> | /ekiti debate <topic> | /ekiti say <text> | /ekiti check "<expected>" | /ekiti tones',
                 "example": "/ekiti debate school",
                 "related": "/tutor"},
    "recall": {"what": "what she remembers, ranked; a query narrows it.",
               "usage": "/recall [query]", "example": "/recall python",
               "related": "/remember /forget"},
    "forget": {"what": "delete a memory by id or description.",
               "usage": "/forget <id or description>", "example": "/forget mom's birthday",
               "related": "/recall"},
    "memories": {"what": "trust view + memory system: people tracked, memories held, dashboard, health, provenance, tombstones/restore, recall weights, maintenance, and /memories backup — snapshot the whole memory store now (manifest + files, verifiable). A name narrows to that person.",
               "usage": "/memories [name|dashboard|health|explain <id>|provenance <id>|tombstones|restore <id>|weights|tune k=v|rehearse|maintain|consolidate|scopes|backup [dest]]",
               "example": "/memories dashboard   ·   /memories backup",
               "related": "/recall /remember /forget"},
    "spend": {"what": "log a spend in Naira. Nigerian shorthand works: 5k, 2.5m.",
              "usage": "/spend <amount> [on <category>] [note...]",
              "example": "/spend 5k on transport",
              "related": "/spending /budget"},
    "budget": {"what": "monthly spending budgets per category. She warns at 80%, flags at 100%.",
               "usage": "/budget set <category> <amount> | /budget list",
               "example": "/budget set food 50k",
               "related": "/spend /spending"},
    "spending": {"what": "spending summary vs your budgets, with a weekly digest view.",
                 "usage": "/spending [week|month]", "example": "/spending week",
                 "related": "/spend /budget"},
    "tts": {"what": "speak text aloud and send it as a voice note (file=on sends the raw file instead). Pacing: speed=0.25-4.0, pace=tight|natural|slow, gap=<ms> (espeak-ng word gap). Tags: [pause] / [pause:300] insert real silence; [laugh] [cough] etc. are dropped (this engine cannot laugh — use /speak for real laughs); emotion tags stripped. Auto-tagging is ON by default (auto=off to disable): the tagger inserts engine-appropriate tags from plain-text cues (hesitation pauses everywhere; laughter/sentence/comma pauses where the engine renders them); explicit tags are always preserved, never duplicated. /tts engines shows which engine is in use and what tags it supports.",
            "usage": "/tts [speed=1.0] [pace=natural] [gap=0] [auto=on] [file=off] <text> | /tts engines", "example": "/tts pace=slow gap=30 Hello. [pause:500] How are you?",
            "related": "/speak /stt /say"},
    "sing": {"what": "sing a melody with neural singing voice.",
             "usage": "/sing C4:0.5:hello D4:0.5:world",
             "example": "/sing C4:0.5:la E4:0.5:la G4:1:laaa",
             "related": "/tts /say"},
    # (no second "say" entry: the single entry above covers all three forms)
    "stt": {"what": "transcribe audio to text — reply to a voice note with /stt (peer-bot door: vn2text), or name an audio file path.",
            "usage": "/stt [path]", "example": "/stt /sdcard/audio/voice.ogg",
            "related": "/tts"},
    "look": {"what": "screen-reader analysis of a screenshot or image URL (she actually sees the pixels).",
             "usage": "/look <path|url> [focus]", "example": "/look /sdcard/pic.jpg what app is this",
             "related": "/image /lens"},
    "schedule": {"what": "cron-style jobs that run in-process (at / every / daily / cron / rrule; message|tool|command actions). list paginates/filters/searches the whole job table (page, per n, all, state enabled|disabled|failed|overdue|routine|heavy, filter text) with prev/next + per-job Explain buttons and Home; health names failing/overdue/dead jobs with copyable fix commands; explain says why a job is or isn't firing (disabled, dependency, blackout, claim, overdue, retrying); preview lists the next n firings; update edits any policy in place (key=value: spec=, tz=, retry=, missed=, overlap=, alert_on=, depends=, blackout=, …); pause/resume is the temporary-stop pair (resume takes recompute|fire_now|missed_policy), enable/disable the on/off pair; revive clears claim/retry and re-enables a dead job, revive dead requeues dead-lettered notifications; 'cron <expr>' inspects a cron expression (month names JAN-DEC work) without creating a job. Every command in replies is individually copyable. Owner-only.",
                 "usage": "/schedule list [page|all] [per n] [state] [filter] | status [name] | health | add <name> <when> <action> | explain <name> | preview <name> [n] | runs <name> [n] | update <name> key=value … | pause|resume|enable|disable <name> | revive <name|dead> | run <name> [consume] | rm <name> | routine <name> <on|off> | cron <minute hour day month weekday> [tz <IANA>] [n <k>]",
                 "example": "/schedule list 2 per 15 failed",
                 "related": "/registry /task /notify"},
    "db": {"what": "inspect the database: tables, schema, counts, or a query (read-only SELECT, limit forced, max 5000 rows).",
           "usage": "/db tables | schema <t> | query <sql> | counts",
           "example": "/db counts", "related": "/storage"},
    "storage": {"what": "the unified storage dashboard (owner-only): DB size/WAL/freelist, integrity + foreign-key check, migration status (current/latest/pending/problems — read-only, never migrates), BOTH backup systems labelled distinctly (local snapshots vs encrypted coordinator generations, with ages), blob counts/orphans/trash, FTS indexes, backend/shadow state, disk free, largest tables. /storage check full runs the full integrity + FK check; /storage vacuum [yes] and /storage prune [dry-run|run yes] are confirm-gated; /storage optimize refreshes planner stats. Same core as nm storage and the storage_status brain tool; every command in the reply is individually copyable, buttons carry this command's own next actions + Home.",
           "usage": "/storage [status|check [full]|vacuum [yes]|optimize|migrations|backups|prune [dry-run|run yes]]",
           "example": "/storage   ·   /storage check full   ·   /storage prune dry-run",
           "related": "/db /backup /doctor"},
    "backup": {"what": "BOTH backup systems, always labelled (owner-only): coordinator = encrypted offsite generations (daily job; /backup run or /backup ship runs one now, /backup drill restore-checks the latest, /backup verify checks its manifest + DB integrity); local = BackupManager snapshots (/backup run local, /backup verify local, /backup list local). Bare /backup status shows both with ages. /backup key generates the vault backup key the coordinator needs (shown once, keep the offline copy) or /backup key show prints the stored one. Restore is deliberately not a chat verb — it replaces live data; use nm backup --restore (local, safety copy taken) or the RESTORE.md recipe (coordinator).",
           "usage": "/backup [status|list [local|coordinator]|run [local|coordinator]|ship|drill [id]|verify [local|coordinator] [id]|key [show]]",
           "example": "/backup status   ·   /backup run   ·   /backup run local   ·   /backup verify local",
           "related": "/storage /doctor"},
    "account": {"what": "The owner's accounts — credential vault, account creator, account manager — read surface in chat: vault locked/unlocked with counts, the stored accounts (service/username/type, never a secret), health issues, pending checkpoints, defaults, profiles and the recorded owner identity. Plus /account config: your standing account choices — max accounts per service (unlimited by default; a cap you set refuses labelled owner-configured), auto-confirm personas (standing authorization), force-new-account default, persona name shape (realistic/disposable) — shown with source, buttons + numbered picks, plain words work too. Creating, rotating, resuming or deleting an account stays on the `accounts` brain tool or `nm account` — chat never takes a password and never mutates an account itself. Owner only.",
           "usage": "/account status | list [service] | health | pending [service] | default <service> | profiles | profile <name> | identity | config [show|cap <n|unlimited>|auto-confirm on|off|force-new on|off|name-shape realistic|disposable|default]",
           "example": "/account status",
           "related": "/identity /provision /tempmail"},
    "artifact": {"what": "saved artifacts — agent outputs kept in the artifact store: list them, inspect one, full-text search their bodies, send one's actual file to this chat (optionally converted to another document format at send time — the stored original never changes), or export one or a filtered set as a bundle. Plain words work: say \"show my artifacts\" in owner DM. Owner only.",
                 "usage": "/artifact list | info|open <id|alias|uri> | search <words> | send <id|alias|uri> [as <format>] | export <id|alias|uri> | export type:<t> | creator:<c> | mission:<id> | task:<id>",
                 "example": "/artifact send latest-report as pdf",
                 "related": "/db /file"},
    "goals": {"what": "the goal-class board: your goals grouped by domain class (careers, productivity, finance, interests, health, learning, build, relationships, trading, general), each class with its rollup and each goal's progress shown with its basis — measured by the class's organ or self-reported, never indistinguishable. Also the goal tracker's briefing, weekly review and focus ranking, creating goals filed under a class, and re-filing goals between classes. (Different surface from /goal, which stays the finance savings goals.)",
              "usage": "/goals [list [class]] | briefing | review | focus | progress <goal> | add <title> [in <class>] | class <goal> <class> | classes | checkin <goal> [progress] [note] | checkins | milestones <goal> | status | search <words> | show <goal> | complete <goal>",
              "example": "/goals add save for a house in finance",
              "related": "/goal /skills"},
    "careers": {"what": "your career pipeline: job applications tracked by stage (saved → applied → screen → interview → offer → accepted/rejected/withdrawn) with an append-only stage history, notes, and a next action with a due date for each — overdue actions and stale applications are called out on the board, never listed silently. Careers-class goals on /goals are measured from this pipeline. A CV you send with an application is recorded as an artifact reference (the artifact store keeps the versions).",
              "usage": "/careers [list] | add <company> | <role> [| <source or link>] | move <app> <stage> [note] | next <app> | <action> [by YYYY-MM-DD | in Nd] | note <app> | <text> | attach <app> <artifact> | remove <app> | stages",
              "example": "/careers add Acme | Senior Developer | linkedin",
              "related": "/goals /artifact"},
    "recruit": {"what": "recruitment: vacancies Devon recruits for — each vacancy an independent job with its own candidate queue, scraper, stats and CV flow. Candidates are tiered by rules in code (CV, skills overlap, experience, contact, location) with the deciding reasons on every tier; the /recruit status board shows every vacancy with queue depth, tier counts and scrape state, failed scrapes called out with the reason. The recruiter's side — the complement of /careers, which is your own job hunt. A vacancy's source is a URL listing its applicants (JSON feed or applicant page); a scrape that cannot fetch says so, never invents a candidate.",
              "usage": "/recruit [status [<vac>]] | add <title> | <employer> [| <source_url>] [| skills: a, b] [| min: N] [| deadline: YYYY-MM-DD] [| location: X] | list | scrape <vac> | source <vac> | <url> | candidate <vac> | <name> | <email> [| <phone>] [| years: N] [| skills: a, b] [| location: X] [| cv: <text>] | tier <cand> | close|open <vac> | remove <vac>",
              "example": "/recruit add Senior Developer | Acme | skills: python, postgres | min: 3",
              "related": "/goals /careers"},
    "ticket": {"what": "ticket relay: Discord tickets filed as GitHub issues, both ways. A ticket raised in a Discord channel Devon serves becomes an issue in the repo you name, with the reporter, the channel and a submission marker in the body; replies here go to the issue as comments, and issue comments and state changes come back to the channel — the hourly sync tick polls them, /ticket sync pulls them now. One link per ticket, never two issues for one ticket; a filing that cannot reach GitHub is recorded as failed with the reason, never a fabricated link. Without a GitHub credential it answers honestly — run nm connectors connect --name github first. Owner-only.",
              "usage": "/ticket [list] | open <owner/repo> | <title> [| <body>] [| type: X] [| labels: a, b] | status <ref> | comment <ref> | <text> | close <ref> | sync [ref]",
              "example": "/ticket open acme/widgets | Widget crashes on launch | it dies when opened",
              "related": "/careers /goals"},
    "triage": {"what": "issue triage over tracked GitHub repos (autocraft port): Devon mirrors a repo's issues, finds duplicate groups, classifies type + flags, assigns P0–P4 priority and ranks the work, then asks you the scope questions. Duplicates are grouped only on a model verdict; with no model the pairs wait as candidates, never grouped. A scope question you answer take/small-extra/plugin/close/backlog is applied by the stored words — closing a duplicate posts 'Closing as a duplicate of #A.' and closes it, once, the write audit stopping repeats. Without a GitHub credential it answers honestly — run nm connectors connect --name github first. Owner-only.",
              "usage": "/triage [board] | track <owner/repo> | untrack <owner/repo> | sync <owner/repo> | triage <owner/repo> | queue [owner/repo] | item <owner/repo>#<n> | duplicates <owner/repo> | decisions [owner/repo] | answer <id> <option> | apply <id>",
              "example": "/triage triage Oluwacutyp/nomorals-2.0",
              "related": "/ticket /recruit"},
    "wiki": {"what": "Devon's wiki — durable knowledge pages (craft-wiki patterns, original Devon code): every page has a slug, frontmatter (type, category, parent, order, summary, tags), a markdown body and full revision history. Pages link with [[Title]]; backlinks, orphans and broken links are reported by name. Types are overview / guide / reference / troubleshooting / howto / decision / runbook, each with its own skeleton. Search ranks title over tag over body. A page can be built from memory recall or put on the board as chained section nodes. Owner-only.",
             "usage": "/wiki [board] | list [category] | read <slug> | search <query> | new <type> <title> | template <type> <title> | edit <slug> | <body> | retitle <slug> <title> | links <slug> | backlinks <slug> | orphans | broken | history <slug> | revert <slug> <rev> | import <path> | from-memory <query> [| <title>] | board <slug> | remove <slug>",
             "example": "/wiki search gold trading",
             "related": "/remember /board /recall"},
    "datasci": {"what": "Devon's data-science workspace: load a CSV/JSON/JSONL/TSV/Excel file as a named dataset and analyse it with pandas — describe (summary + data-quality alerts), query (pandas filter), read-only SQL over the dataset, aggregate, merge, clean, validate, compare, export, and matplotlib charts (line/bar/scatter/hist/kde/box/violin/heatmap/area/pie) returned as artifacts she can send. Datasets persist across invocations with provenance (source path, sha256). Without pandas it answers honestly — pip install pandas — never a fabricated analysis. Owner-only.",
              "usage": "/datasci [board] | list | load <path> [name] | describe <name> | head <name> [n] | tail <name> [n] | sample <name> [n] | counts <name> <column> [n] | query <name> <expr> [as <new>] | sql <name> <SELECT...> [as <new>] | validate <name> | compare <a> <b> | export <name> <path> | plot <name> <kind> <x> [y] [--theme T] | drop <name> | rename <old> <new> | status",
              "example": "/datasci describe sales",
              "related": "/db /artifact"},
    "drafts": {"what": "the post-draft review board: every draft Devon has queued for you — the weekly content batch, scheduled drafts, anything awaiting a decision — with its virality score, hook type and pillar on a styled card. Reviewing is per-draft: you see the exact draft, then post or discard THAT one (a tap or /drafts post <n> posts the draft you named, never a blind oldest-first pick). Nothing here posts on its own: a draft goes out only on your tap, your /drafts post, or your explicit 'post this' (build-map #43, unchanged). Draft numbers (#n) are the handles from the board — internal ids never print.",
              "usage": "/drafts [list] | show <n> | post <n> | discard <n>",
              "example": "/drafts show 2",
              "related": "/goals /careers"},
    "ideas": {"what": "your raw ideas, and the development cell that grows them: capture an idea in your own words (stored verbatim — development never rewrites the raw capture), list the pile, and develop one: it is expanded into a shaped proposal, connected to its goal class, existing goals and kin ideas, researched with provenanced findings, then a verified verdict promotes it to a goal in its class, queues a content draft for your review, spawns a mission, or parks it with a named revival trigger. The development record reads end-to-end on show. Idea numbers (#n) are the handles — internal ids never print.",
              "usage": "/ideas [list] | add <title> [| <detail>] | show <n> | develop <n> [as goal|draft|mission|park] [in <class>] [when <trigger>]",
              "example": "/ideas develop 1 as goal in careers",
              "related": "/goals /careers /drafts"},
    "day": {"what": "your day record: an append-only log of what you did today — told in your own words, by /day tell or just by narrating your day in chat (voice notes included) — with the day derived whole from the organs that watch it: goal-class progress with its real basis, the trading day read from the verified GoldenSwing bundle, missions finished, files that arrived. On /day make — or automatically at 19:00 — the day becomes per-platform draft posts in your voice (LinkedIn first), fact-checked against the record (a number with no receipt never lands), and queued in /drafts for your decision. Nothing posts on its own. /day skip records your word on the day itself and the evening run honours it.",
              "usage": "/day [show] | tell <text> | yesterday | show <YYYY-MM-DD> | make | skip | unskip | export",
              "example": "/day tell shipped the market-situation close-out and pulled the GS update",
              "related": "/drafts /goals /artifact"},
    "media": {"what": "the whole media system on one board: every sub-engine (animation, imggen, videogen, mocap, film, edit engine, directed/Kaggle, typography and the rest), which backends are actually present on this box (ffmpeg, Pillow, numpy, OpenCV, yt-dlp, Node, Blender, torch) with the fix for each missing one, and the effective write caps — unlimited by default, settable via NM_MEDIA_MAX_*_WRITE_BYTES. Present means found here now; configured is never passed off as live-proven.",
              "usage": "/media [status | engines | backends | caps]",
              "example": "/media backends",
              "related": "/play /video /imggen /explore"},
    "explore": {"what": "the exploration board: Devon watches the video field she fetches from. Sweeps run morning + evening on the durable scheduler (and on /explore run) over your interest beats, recording every observation with its provenance; channels and topics that keep surfacing are noted as candidates and promoted or shed on evidence. A topic is called a trend only when two or more sweeps — or two source classes in one sweep — corroborate it, and every claim carries its basis; anything less is labelled a spike or unverified, and stale claims say so. The board shows the last sweep's truth (failures named as failures), when the next sweep is due, the current claims and the candidate standings. Sweeps run direct + the existing proxy pool — the proxy-source refresh has no production caller yet, and the board says so.",
              "usage": "/explore [run | trends | candidates | niches | adopt <n> | dismiss <n>]",
              "example": "/explore trends",
              "related": "/download /video"},
    "calendar": {"what": "the unified content calendar: one board with everything content — drafts awaiting your decision, the forward timeline (scheduled drafts, due shorts and scheduled posts together, overdue called out), and your series. A series is a named, ordered run of pieces — drafts, shorts and posts attached in order; a series with an objective is a campaign. Pieces attach by the numbers the board shows; nothing here posts anything — /drafts still owns every outward step.",
              "usage": "/calendar [list] | series [<name>] | new <name> [| <objective>] | add <series> draft|short|post <n>",
              "example": "/calendar new launch week | get the first 100 users",
              "related": "/drafts /day /shorts"},
    "repurpose": {"what": "one asset, other forms: a posted draft becomes a short script or a thread, a day record becomes an adapted draft, a short becomes a text post. Every adaptation runs through the content cell — the source is the evidence, the skeptic checks the new draft's numbers against it — and lands as a fresh draft on /drafts carrying its provenance. The source is never changed and nothing posts itself.",
              "usage": "/repurpose [list] | post <n> short|thread | short <n> post | day [YYYY-MM-DD] short|thread|post",
              "example": "/repurpose post 1 thread",
              "related": "/drafts /day /calendar /shorts"},
    "engage": {"what": "the engagement loop: replies and comments on your posts, read back from the platforms that genuinely expose them (Mastodon and X today) by the 6h engagement poll and triaged here — what needs you first, oldest first. Platforms whose replies cannot be read (LinkedIn, WhatsApp status, Telegram channel) are named unavailable on the board, never silently absent. A reply is drafted onto /drafts and posts only on your approval there — on Mastodon and X it threads onto the original post; where a platform has no threaded reply, the draft says so and posts standalone. Board numbers (#n) are the handles — internal ids never print.",
              "usage": "/engage [list] | show <n> | reply <n> | ignore <n> | done <n>",
              "example": "/engage reply 1",
              "related": "/drafts /content"},
    "cases": {"what": ("outcome stewardship: when long-running or forgotten work — a mission, a background job, a contract, a scheduled job, a queued send — ends overdue, stalled, orphaned or with its outcome unknown, the steward opens a reconciliation case and investigates it under an accountable contract. A case resolves only on evidence cited from the domain's own records; anything else closes as honestly unknown, with the checks recorded. The board lists what needs attention first; show reads one case's whole evidence trail; verify re-runs its investigation now; ack records that you saw it — the sweep then leaves it quiet unless it changes, and acknowledgement never resolves anything by itself."),
              "usage": "/cases [list] | <n> | verify <n> | ack <n>",
              "example": "/cases verify 1",
              "related": "/notify /mission"},
    "runs": {"what": ("the live-work ticket board: every piece of work Devon is running or healing, projected from the organs' own records — delegation contracts, missions, background jobs, browser runs, media jobs and the CoreMind queue as execution tickets; incidents, recoveries, fever cases, antibodies and chat immune state as healing tickets. Each ticket shows the fields its records actually carry, and any field the records do not carry is shown as not recorded, with the reason — never filled in by guesswork. Stopping a ticket runs the organ's own native cancel through the one cancellation facade, and the cancel receipt lands on the ticket. The coverage view rolls up, per field and per source, what the records can and cannot say."),
             "usage": "/runs [list] | <n> | stop <n> [reason] | coverage",
             "example": "/runs stop 2",
             "related": "/cases /mission /delegate"},
    "jobs": {"what": "the background chat-job board: long verbs (/tour, /heal, /models install, /dj …) run in the background behind one ack and their results land in the chat when done — /jobs lists them with status, elapsed time and progress, /jobs <id> shows one job's detail, /jobs cancel <id> asks the worker to stop at its next checkpoint, /jobs collect <id> shows a finished job's result here. Jobs belong to the chat that started them. Owner only.",
             "usage": "/jobs | /jobs all | /jobs <id> | /jobs cancel <id> | /jobs collect <id>",
             "example": "/jobs cancel job-abc123",
             "related": "/tour /heal /models /runs"},
    "craft": {"what": ("the craft cooperative board: every domain Devon works in, with the capability level its own records earn — levels are derived at read from packs, delegation contracts and delivery receipts, never assigned and never read from a stored token, so the board moves only when the underlying work moves. Each domain shows the facts that earn its level, its packs and their states, its open items, and whatever is absent, named in words — a domain known only to the taxonomy reads greenfield, not as a quiet zero. Coverage is the full measured detail behind the board. Intake composes the plan the team composer assembles for a goal — its steps, the role contract behind each step, the shipped consequential rule's verdict per step in the seam's own words, the governing pack's recorded failure modes, coverage gaps and contract budgets — as a read-only preview: it opens no contract, settles nothing and runs nothing, and execution stays with the surfaces that run work. Status reads one field's capability claim from its records: a live pack carries it; a temporary competence grant carries it until its recorded expiry, on the strength of the benchmark it cites; anything else is unmade, with the reason named. Run composes the plan and opens its contracts through the delegation seam onto a real mission, which the mission runner then executes — contracts opened, steps run by the runner, not by the chat handler."),
              "usage": "/craft [board] | coverage | intake <goal> | status <field> | run <goal>",
              "example": "/craft run ship the weekly digest",
              "related": "/runs /delegate /skills"},
    "webgame": {"what": ("autonomous web-game farming (Life Sim default): the runner mints accounts through a browser, registers them, captures the app's own save payload, qualifies the account, and gifts the bonus to the target handle — everything after the browser steps runs over plain HTTP with the harvested cookies. Status shows running/idle, the target, the bonus size, the slot count and ceiling, the daily cap, and the created/gifted/failed/walls counters. Slots have no hard cap; maxslots sets the slot ceiling (0 = unlimited) and cap sets the daily gift ceiling (0 = unlimited). Provision installs the browser once. /game stays the social games engine — this organ never shared that verb."),
              "usage": "/webgame [status] | target <handle> | amount <n> | slots <n> | maxslots <n> | cap <n> | start | stop | provision",
              "example": "/webgame start",
              "related": "/proxy /browser /runs"},
    "worldmodel": {"what": ("the world model board: the versioned map of facts Devon holds about her codebase, runtime and work state, where every assertion is tagged observed, inferred, proposed or unverified and linked to its source. Work lands here as it settles: each plan step's contract outcome is recorded as an observed fact with the gate's reasons in the seam's own words, and a step failure is recorded the same way. The board renders only what the model actually holds — each fact with its kind, its source, its version and its age; a fact not re-asserted within a day reads stale; an invalidated fact shows its tombstone and reason. An area with no facts does not appear, and an empty map says so in words: an absence of record is never rendered as a claim about the world. A topic shows every fact under one name in full, with its version history depth. Not to be confused with /world, the town game."),
              "usage": "/worldmodel [topic]",
              "example": "/worldmodel plan-step",
              "related": "/runs /craft /delegate"},
    "glossary": {"what": ("the translation glossary board: the named glossaries the translator enforces, held in the shipped glossary store. A glossary is a named set of terms; inside it each term sits at one scope — owner, domain or global — and when two rows name the same term for a language pair, owner beats domain beats global. The board shows every glossary with its entry count per scope (an empty scope is named empty, never a quiet zero) and where the entries live. List shows the entries themselves, term to translation, grouped by glossary and scope. Set adds or replaces one entry through the store's own write path and says what changed; del removes one and answers in words when there is nothing to remove. Entries written here apply to any language pair. Every edit changes the glossary's fingerprint, and the fingerprint rides the translation cache key — so translations cached under the old fingerprint stop matching and are translated fresh, never served stale."),
              "usage": "/glossary [list [glossary] [scope]] | set <glossary> <scope> <term> = <translation> | del <glossary> [scope] <term>",
              "example": "/glossary set legal owner bank = Banco Central",
              "related": "/translate /craft"},
    "read": {"what": ("the reading desk for long outputs: when a report, research result or other long output runs past one message, the output router sends it here instead of a wall of chunks — the full text is preserved in a reading session with working controls (next/previous page, contents, jump), and the longest outputs also offer branded HTML, PDF and EPUB editions and the raw original as downloads. Nothing is truncated: what the reader holds is the whole output, and every route records why the output arrived the way it did."),
              "usage": "/read [list] | open <n> | go <token> <n|p|c|jN|u> | get <token> <html|pdf|epub|txt>",
              "example": "/read open 1",
              "related": "/books /notify"},
    "api": {"what": "external API connectors: weather, fx, github, …",
            "usage": "/api list | <connector> [json]", "example": "/api weather city=Lagos",
            "related": ""},
    "connectors": {"what": "manage the service connectors (list, status, connect, disconnect, health, search, describe, categories, limits): the same adapters `nm connectors` manages, from chat — designed replies with buttons and copyable commands.",
            "usage": "/connectors [list] | /connectors status <name> | /connectors connect <name> | /connectors disconnect <name> confirm | /connectors health [name] | /connectors search <word> | /connectors describe <name> | /connectors categories | /connectors limits",
            "example": "/connectors connect leonardo",
            "related": "/integrations /api /notion /gcal /trello"},
    "integrations": {"what": "the integrations index: email, calendar, smart home, digital twin, shopping, routines, voice, market data, payments — every integration with its honest backend state (a backend with no code path is shown unavailable, never advertised as working). Read-only; acting lives on /smarthome, /markets, /connectors and the brain tools.",
            "usage": "/integrations [list] | /integrations status [name] | /integrations email | calendar | smarthome | twin | shopping | routines | voice | market | payments",
            "example": "/integrations email",
            "related": "/connectors /smarthome /markets"},
    "connect": {"what": "connect a service from chat: /connect github arms a one-time silent token handoff (your NEXT message is the token, consumed before the brain or any log sees it, vaulted after the connector validates it). Same guided flow as /connectors connect — a connector that takes a token asks for it here; anything else takes its key from the bot's environment. Owner only, on every surface; a handoff asked for in a group arms in your DM, never in the room.",
            "usage": "/connect <name>",
            "example": "/connect github",
            "related": "/connectors /keys /provision"},
    "keys": {"what": "hand lookup API keys over in chat: /keys shows which lookup rungs have a key; /keys set <service> arms a one-time silent handoff — your NEXT message is the key, consumed before the brain or any history/log sees it, vaulted, validated, and wired in live (router rebuilt) for lookup + LLM services: numverify, dehashed, intelx, truecaller, leakcheck, groq, openrouter, venice, anthropic, deepseek, gemini, openai, huggingface, hf_serverless. Owner only, on every surface; a handoff asked for in a group arms in your DM, never in the room.",
            "usage": "/keys | /keys set <service>",
            "example": "/keys set numverify",
            "related": "/connect /connectors /provision /lookup"},
    "provision": {"what": "self-provisioning: when a feature dies for a missing API key, Devon offers to fetch one herself — logs in (or creates an account on your chosen identity) and creates the key, validates it, vaults it and retries. Accounts per service are unlimited unless you set /account config cap; /provision <service> force-new (or the standing force-new default) takes the additional-account route past the exactly-once shortcuts. Owner only, on every surface; a handoff asked for in a group arms in your DM, never in the room.",
            "usage": "/provision [service] [force-new|no-force-new] | /provision login <service> <username>",
            "example": "/provision hf",
            "related": "/connectors /browser watch"},
    "models": {"what": "unified provisioning registry: every missing model/backend/binary (brain GGUFs, ffmpeg, embeddings, voice, image, house, fonts, kaggle). Bare/install installs all missing; plan is dry-run; verify smoke-tests; purge removes bytes; update reports drift. Installs run in the background behind one ack (long verbs never block the reply) and report per backend as they land — /jobs for status, /jobs cancel to stop at the next backend, --sync to install inline instead. Owner only.", "usage": "/models [install|status|plan|verify|force|repair|purge|update|learners] [name...] [--sync]",
            "example": "/models",
            "related": "/character provision /dj desk provision /provision /jobs"},
    "mcp": {"what": "the MCP client: call tools on external MCP servers — Context7 (library docs), GitHub (repos/issues/PRs), Playwright (browser control), Serena (semantic code search), Graphify (code graph), Blender (live Blender session), since-cutoff (stale Python APIs), bestax (Bulma component docs), Upload-Post (social publishing), Human Pages (hire real humans), Sato Hub (onchain-agent index + preflight), Ceki (real residential browsers) — through the same tool path as her own tools. Servers are opt-in in config (mcp.enabled + mcp.servers.<name>.enabled); nothing connects until enabled. Owner only.",
            "usage": "/mcp | /mcp list | /mcp tools [server] | /mcp call <server> <tool> [json-args] | /mcp resources <server> | /mcp read <server> <uri> | /mcp prompts <server> | /mcp enable|disable|connect|ping <server> | /mcp close [server] | /mcp server",
            "example": "/mcp tools context7",
            "related": "/models /connectors /provision /control"},
    "control": {"what": "the control plane: one discovery/routing surface over the organs that already exist — agent discovery (the tools, MCP servers, A2A agents, skills, delegation roles, mesh nodes, jobs and approvals Devon actually has, from live state), routing (rank candidates for a goal and optionally run the top allowed one), the governed MCP gateway (a server must exist and be enabled, the tool must be listed, the caller must hold net.out), OpenAPI→MCP conversion, skill serving, and hash-chained provenance receipts for every routing decision and governed call. Owner only.",
            "usage": "/control | /control agents | /control describe <tool|mcp|a2a|skill|role|mesh_node|job> <name> | /control route <goal> [execute] | /control mcp [call <server> <tool> [json-args]] | /control skills [name] | /control receipts",
            "example": "/control route find the cheapest flight to Lagos",
            "related": "/mcp /a2a /models /connectors"},
    "a2a": {"what": "the A2A client: delegate tasks to peer agents over Agent2Agent — she fetches a peer's Agent Card, sends it a message, and follows the task it opens until the artifacts come back. A2A is peer work (delegation to a specialist that owns its domain, collaboration across organizations, exchange) — never a substitute for a skill Devon builds herself; she builds every skill, and A2A is the reach-out rung beside them. Agents are opt-in in config (a2a.enabled + a2a.agents.<name>.enabled); nothing connects until enabled. Owner only.",
            "usage": "/a2a | /a2a list | /a2a card <agent> | /a2a send <agent> <text> [--wait N] [--skill id] | /a2a task <agent> <task-id> | /a2a cancel <agent> <task-id> | /a2a close [agent]",
            "example": "/a2a card fake",
            "related": "/mcp /models /connectors"},
    "llmguard": {"what": "the LLM I/O guardrails: the input / output / dialogue rails on the brain's call path. Input rails catch prompt-injection phrases in tool/system input and credential-shaped strings leaking into a prompt (redacted, never sent); an input still over the serving window after fitting is blocked in plain words. Output rails redact credential-shaped strings from a reply, journal malformed tool-call shapes, and cut runaway replies at the length limit. The dialogue rail stops the brain repeating the same answer over and over. Per-rail on/off lives in config ([guardrails]); this command only reports. These are I/O hygiene — never a content filter: they never judge what the owner may ask or what Devon may say. Owner only. (Not the ad-spend /guardrails command.)",
            "usage": "/llmguard | /llmguard status | /llmguard recent [n]",
            "example": "/llmguard status",
            "related": "/mcp /models"},
    "prompt": {"what": "the DSPy-style prompt compiler: self-improving prompt pipelines over the journal -> grade -> retrain loop. It compiles a task's prompt from its graded journal (best-graded outputs as few-shot demos, worst as counter-examples, the instruction refined from the grades) into a versioned prompt, with a before/after grade comparison so the improvement is measured, not asserted. Tasks today: npc_dialogue and character_dialogue. Compiling happens through `nm prompt compile` or the prompt_compile tool; this command only reports. Owner only.",
            "usage": "/prompt | /prompt status [task] | /prompt list",
            "example": "/prompt status",
            "related": "/models /llmguard"},
    "pair": {"what": "pairing-with-code account pool (§15): pair your own WhatsApp accounts into Devon with an 8-character code — no QR — and Telegram accounts by phone + login code, all in one registry. Each account gets its own supervised session; per-account routing names a default; personal surfaces (status saving, view-once preservation, DM antidelete) toggle per account. The status_saving toggle covers channel posts on both platforms too: WhatsApp followed-channel posts saved by the sweep, and Telegram channel posts kept in the brain-isolated archive /channeltexts pulls from. The pool is the reach behind the group/channel tools. A WhatsApp account can be named at link time (/pair whatsapp <number> <label> — e.g. “personal”, or Devon's own WhatsApp as “devon”): the label is the account's name in Devon's own surfaces and is applied as a WhatsApp label definition once the link lands — pending until then, and a refusal (a consumer account has no labels) is reported with its reason, never claimed as set. A re-pair never overwrites a label; rename it explicitly with /pair rename, retry the apply with /pair label. Owner only. /pair health [id] shows pairing health in plain words — paired verdict, bridge version, every toggle's live verdict, anticall video — with tap buttons.",
            "usage": "/pair | /pair health [id] | /pair whatsapp <number> [label] | /pair telegram <number> [label] | /pair tgcode <id> <code> | /pair tgpass <id> <password> | /pair code <id> | /pair rename <id> <label> | /pair label <id> | /pair start|stop|restart|remove <id> | /pair use <id> | /pair route [platform] | /pair toggle <id> <status_saving|view_once|antidelete|always_online|status_viewing|status_react|anticall|antitag|antiedit|autoread|autotyping|autodl|autoreact|pmblocker|autobio|autovv> <on|off> | /pair saved [id] | /pair recovered [id] | /pair journal [kind] [count] | /pair page",
            "example": "/pair whatsapp 2348012345678 main",
            "related": "/provision /connectors"},
    "sudo": {"what": "the sudo rung of the owner system (§19 + §20): a sudo holder is recognized on every surface, exempt from automatic actions, and never the owner. A top-level command because the owner reaches for it directly — /sudo on its own answers who holds sudo in plain words; add/remove delegate to the /owner grammar, so there is one edit path and one held audit. Owner only.",
            "usage": "/sudo · /sudo add <platform> <id> · /sudo remove <platform> <id>",
            "example": "/sudo",
            "related": "/owner /owner status"},
    "owner": {"what": "the owner system (§19 + §20): one record binds the owner's platform identities — every surface resolves who the owner is from it, never from display names. The ladder is owner → sudo (recognized everywhere, exempt from automatic actions, never ownership) → group-scoped deputies; every edit lands in the record's held audit. The card shows each platform's bound ids, how they were proved (config seed, the §15 pool, the seal), and the seal's state; status carries uptime (it lives here, not on /ping), the version, the pool counts, queue depths and the last briefing. If the owner's platform id ever changes, a sealed DM rebind (identity claim + passphrase against the core seal) rewrites the binding. The record is never editable from a group, by anyone. Owner only.",
            "usage": "/owner · /owner status · /owner audit · /owner bind|unbind <platform> <id> · /owner sudo add|remove <platform> <id> · /owner deputy add|remove <group key> <id> · /owner mark <text> · /owner rebind <platform> <new id> <seal passphrase>",
            "example": "/owner status",
            "related": "/pair /console /gsettings"},
    "massreact": {"what": "mass react (§14): place one emoji reaction on a post from every connected account in your pairing pool at once — Telegram posts via your MTProto sessions, WhatsApp channel posts via each account's bridge. Paced with jitter, journaled per account, and arm-gated: the tool must be armed once (its warning is shown then), and its first run is a dry-run unless you say live. Your own accounts only — never the bot.",
            "usage": "/massreact <post link> | <emoji> [| count] [| live|dry] · /massreact arm|disarm|status|pacing <s>|runs",
            "example": "/massreact https://t.me/somechannel/482 | 🔥",
            "related": "/pollvote /chfollow /pair"},
    "pollvote": {"what": "mass vote (§14): vote in an external poll from every connected Telegram account in your pairing pool — MTProto only, because the Bot API cannot vote in polls at all. The option resolves by number or by its exact text against the poll's own answers before anything is cast. WhatsApp poll voting has no Baileys verb (protocol-level only) and honestly refuses there. Arm-gated like /massreact; first run is a dry-run unless you say live.",
            "usage": "/pollvote <poll link> | <option text or number> [| count] [| live|dry] · /pollvote arm|disarm|status|pacing <s>|runs",
            "example": "/pollvote https://t.me/somechannel/511 | 2",
            "related": "/massreact /chfollow /pair"},
    "chfollow": {"what": "channel follow (§14): every connected account in your pairing pool follows/subscribes to a channel — Telegram channels via MTProto join, WhatsApp channels via each account's bridge. Idempotent: an account that already follows counts as done. Arm-gated like /massreact; first run is a dry-run unless you say live.",
            "usage": "/chfollow <channel link> [| count] [| live|dry] · /chfollow arm|disarm|status|pacing <s>|runs",
            "example": "/chfollow https://whatsapp.com/channel/0029VaExample",
            "related": "/massreact /pollvote /pair"},
    "obroadcast": {"what": "owner broadcast (§20b): speak through Devon to all claimed groups and channels at once — one message, paced room by room, with a per-room delivery report. It posts as Devon herself (the bot), never as you, into claimed rooms only. Arm-gated like the §14 mass tools; a run dry-runs unless you say live.",
            "usage": "/obroadcast <text> [| groups|channels|all] [| live|dry] · /obroadcast arm|disarm|status|pacing <s>|runs",
            "example": "/obroadcast maintenance tonight 9pm, back by 10 | live",
            "related": "/massreact /groups /gbackup"},
    "relay": {"what": "cross-platform relay (census §6 #2): post this everywhere — forward one message to WhatsApp groups + Telegram channels + her channels at once, keeping platform attribution. Targets on the message's own platform ride the native forward verb (the platform's own forwarded mark, never a retyped copy); targets on another platform get the message re-posted with an attribution header naming the source platform and chat, text verbatim, media carried when it is on local disk. Say it in plain words — “post this everywhere” — or type it: reply to the message, or say from <chat> <message_id>. Arm-gated like the §14 mass tools; a run dry-runs unless you say live.",
            "usage": "/relay <chat> [| <chat> …] [| live|dry] (as a reply to the message) · /relay from <chat> <message_id> | <chat> [| …] [| live] · /relay arm|disarm|status|pacing <s>|runs",
            "example": "/relay Gold Signals | t.me/somegroup | live",
            "related": "/forward /obroadcast /pair"},
    "radar": {"what": "status/story radar (census §6 #3): pattern briefs from the vault that already journals every status and story she sees — who posts a lot, who went quiet, what themes run through statuses, what is worth a look. Bare briefs the last 7 days; today briefs the last 24 hours; <N>d briefs the last N days; a name briefs one poster only. Say it in plain words — “who has gone quiet on statuses” — or type it. Owner only; a read of the local journal, so your standing stop does not halt it.",
            "usage": "/radar [today|<N>d|<name>]",
            "example": "/radar",
            "related": "/pair /channeltexts /find"},
    "contact": {"what": "per-contact total recall brief (census §6 #5): everything Devon recorded between you and one contact — cached DM messages plus live per-chat history, statuses and stories, calls, media she kept, deleted/edited originals she recovered, and the group ledger record — across WhatsApp and Telegram. Say it in plain words — “everything between me and Ada” — or type it. Owner only; a read of the vault and the account's history, so your standing stop does not halt it.",
            "usage": "/contact <name|@handle|id>",
            "example": "/contact Ada",
            "related": "/radar /lookup /searchall /find"},
    "rules": {"what": "this group's rules — rendered live from the same settings the moderation enforcer reads, so what you see is what's enforced.",
            "usage": "/rules",
            "example": "/rules",
            "related": "/gsettings /member"},
    "member": {"what": "a group member's card: when they joined, how active they are, and their username/name changes as Devon noticed them. No argument = your own card.",
            "usage": "/member [@name]",
            "example": "/member @ada",
            "related": "/rules /glog"},
    "lookup": {"what": "the account dossier, by Telegram ID or @username (or a WhatsApp number): who the account is — bio, presence, profile photo (sent with the dossier), flags (bot, Premium, verified, scam, fake), language, linked channel, all usernames — which of Devon's groups it is in, its username, display-name and photo history with dates (including the last username change), its economy standing and moderation record, an account-age estimate from its ID range (labelled an estimate, never a made-up exact date), and its phone number only when Devon can legitimately reach it — visible to the userbot as a mutual contact, in the userbot's own contacts, in Devon's /addcontact record, or in Devon's own copy of the Telegram user database (the leaked corpus, stocked by /lookup provision telegramdb) — otherwise the line says not visible, never a guess. WhatsApp adds the About, the verified name, the linked identity and the business profile; last seen there is not fetchable, and the line says so. In a group anyone gets the public card; the phone line and the full economy/moderation detail show only to the operator, a group admin, or the account itself. In my DM a lookup is for group admins, the operator, or yourself. /lookup provision shows whether the Telegram user database copy is stocked; /lookup provision telegramdb stocks it (operator-only).",
            "usage": "/lookup <id|@username> | /lookup provision [telegramdb]",
            "example": "/lookup 123456789",
            "related": "/member /rep /groups /phone"},
    "phone": {"what": "the unified phone dossier for one number: offline carrier (prefix-derived), Numverify carrier / line type, caller name (crowdsourced hint, never a fact), live HLR dip (Twilio Lookup, keyed), the Telegram account behind the number (userbot resolvePhone / importContacts, verified live), the local Telegram user database row (an UNVERIFIED lead until a live contact import confirms it), the WhatsApp bridge check (registered, About, verified name, business profile), the breach rungs, the consent-gated Nigeria phone→NIN rung (licensed KYC only, needs the number owner's consent) and the enterprise-gated Telesign carrier activation date. Every fact names its source and carries a provenance label; a miss is never a guess. WhatsApp message/media counts for a stranger's number and a stranger's WhatsApp account age are labelled not-possible, never faked. /phone consent <number> runs the same dossier with the number owner's consent armed, so the consent-gated Nigeria phone→NIN rungs (licensed Veripine plus the YUSBAVERIFIER / Validesk / Marthington resellers) can run — tapping that verb IS the consent confirmation, and without it those rungs skip and say so. /phone track <number> starts forward-only WhatsApp presence recording (from now, never retrospective); /phone presence <number> shows the record so far; /phone stop <number> stops tracking.",
            "usage": "/phone <number> | /phone consent <number> | /phone track <number> | /phone presence <number> | /phone stop <number>",
            "example": "/phone +2348035550100",
            "related": "/lookup /member"},
    "glog": {"what": "the group's audit log — moderation actions, joins, identity changes — held by Devon and shown on demand to group admins. Never posted on its own.",
            "usage": "/glog [n]",
            "example": "/glog 10",
            "related": "/gsettings /member"},
    "setlog": {"what": "designate this group's log channel (admins): the channel the held audit log is pulled from. Nothing is ever posted to it — an admin asks in that channel with /glog to read the log, filtered by the enabled categories. Bare /setlog reports the current designation.",
            "usage": "/setlog [channel id]",
            "example": "/setlog -1001234567890",
            "related": "/glog /unsetlog /log /nolog"},
    "unsetlog": {"what": "remove the log-channel designation (admins). The held log stays held; /glog in the group still reads it.",
            "usage": "/unsetlog",
            "example": "/unsetlog",
            "related": "/setlog /glog"},
    "log": {"what": "show a category in the log-channel pull view (admins): moderation, defense, joins, economy, reports or settings. A category is a presentation filter only — the held log keeps everything either way. Bare /log reports the states.",
            "usage": "/log [category]",
            "example": "/log moderation",
            "related": "/nolog /setlog /glog"},
    "nolog": {"what": "hide a category from the log-channel pull view (admins): moderation, defense, joins, economy, reports or settings. The held log keeps everything either way — the category is only hidden from the pull. Bare /nolog reports the states.",
            "usage": "/nolog [category]",
            "example": "/nolog economy",
            "related": "/log /setlog /glog"},
    "lock": {"what": "lock a content type in this group (admins): stickers, links, games, polls, photos, voice, forwards and the rest. A locked type is struck on the shared spine and handled by its action — delete, warn, delete_warn, mute, kick or ban (sban/smute/skick/swarn run as their loud equivalent until Silent Actions lands). Without an action, the group's block action applies.",
            "usage": "/lock <type> [action]",
            "example": "/lock links delete",
            "related": "/unlock /locks /gsettings"},
    "unlock": {"what": "open a locked content type again (admins): the toggle goes off and any per-kind action for it is cleared with it.",
            "usage": "/unlock <type>",
            "example": "/unlock links",
            "related": "/lock /locks /gsettings"},
    "locks": {"what": "list this group's locks (admins): the locked content types and the action each carries.",
            "usage": "/locks",
            "example": "/locks",
            "related": "/lock /unlock /gsettings"},
    "strikes": {"what": "the defense strike ledger: every sensor and every manual warn lands on one per-member ladder (mute at the warn limit, removal and ban above it, 7-day window). No argument lists who's on the ladder; a member shows their record.",
            "usage": "/strikes [@name]",
            "example": "/strikes @ada",
            "related": "/glog /gsettings /warn"},
    "recheck": {"what": "check me again: if the group's acceptance rules (§28) let you in restricted — muted until you fix what's missing, like setting a username — tap this (or the button on your fix-it note) after fixing it. The criteria re-run live; a pass lifts the restriction and the welcome fires.",
            "usage": "/recheck",
            "example": "/recheck",
            "related": "/joinq /gsettings /rules"},
    "joinq": {"what": "the admin join queue (§28): join requests the rules held for a human, plus members held by the raid posture. Approve lets them in (restricted, if their check said so), decline refuses the request or removes the held member; 'all' decides the whole queue at once. The notice on each request carries the same decisions as buttons. Where Telegram handed the bot a join query, holding a request in the queue is itself the answer ('queue' — the decision passes to the chat's other admins). 'ask' messages an applicant while their DM window is open (Telegram: 5 minutes from the request, if no other admin wrote first; WhatsApp: while their request stands).",
            "usage": "/joinq | pending | joinreq | /joinq approve <number|@user|id> | /joinq decline <number|@user|id> | approveall | rejectall | /joinq ask <number> <message>",
            "example": "/joinq ask jr-0003 where did you hear about us?",
            "related": "/gsettings /glog /recheck"},
    "captcha": {"what": "the join captcha (Rose CAPTCHA): a held member verifies or answers to get in. Bare /captcha reads your own standing; verify is the button tap (the tap itself is the answer); answer carries the text for math/question modes; status reads a member's standing (admins). Only the held member answers their own hold — admins decide from /joinq, never by answering for them. Three wrong answers holds them for a moderator.",
            "usage": "/captcha | /captcha verify <id> | /captcha answer <id> <text> | /captcha status <id>",
            "example": "/captcha answer 123456 7",
            "related": "/joinq /gsettings /recheck"},
    "raidtime": {"what": "how long raid mode holds once the burst sensor arms it (admins): the join-rush posture that tightens the door while it stands. Bare /raidtime reports the current hold; /raidtime <seconds> sets it (60–86400).",
            "usage": "/raidtime [seconds]",
            "example": "/raidtime 1800",
            "related": "/raidactiontime /autoantiraid /gsettings"},
    "raidactiontime": {"what": "how long a raid-held member gets to fix their profile (admins): the shrunken grace during a raid, in seconds (stored as minutes). Bare /raidactiontime reports it; /raidactiontime <seconds> sets it (60–86400).",
            "usage": "/raidactiontime [seconds]",
            "example": "/raidactiontime 600",
            "related": "/raidtime /autoantiraid /gsettings"},
    "autoantiraid": {"what": "the burst sensor (admins): N joins inside the raid window auto-arms raid mode — the door tightens itself instead of waiting for an admin to notice. Bare /autoantiraid reports the threshold; /autoantiraid <n> sets it (0 = off, 1–64).",
            "usage": "/autoantiraid [n]",
            "example": "/autoantiraid 5",
            "related": "/raidtime /raidactiontime /gsettings"},
    "console": {"what": "the DM admin console (§30): message Devon privately and she lists the groups where YOU hold admin — pick one and configure its systems there in tappable sections (defense + the warn ladder, acceptance, economy + governance, estate levers, presentation, welcome/rules), with runtime status (uptime, per-platform connection, userbot session) on the home card. Changes apply at once and land in the group's /glog with your name on them. Owner-only switches stay owner-only, judged in the target group.",
            "usage": "/console | /console g1 | /console g1 defense escalation limit 5",
            "example": "/console",
            "related": "/gsettings /glog /strikes"},
    "groups": {"what": "the §8 dashboard: message Devon privately and she lists every group and channel where YOU hold admin — status, member count, economy health (treasury, holders, active members, faucet throttle), and pending actions (join requests, restricted holds, flag proposals, governance proposals, open appeals) — with deep-links into /console per group. The operator sees all; anyone else sees only groups they actually admin.",
            "usage": "/groups",
            "example": "/groups"},
    "ghealth": {"what": "WhatsApp group health analytics (census §6 #6): churn rate, growth rate and trend, topic clusters from the recorded messages, activity rhythm and silent members from the records Devon already keeps — the member ledger, the audit ring, the 10-day rhythm counters, the recorded message log and the roster-diff state. In a group it reports that group; in DM it boards every WhatsApp group you admin. /ghealth refresh runs one live roster diff first, then reports. Group admins only — Devon checks your platform admin status. Nothing is invented: a count is only claimed for the window the records cover.",
            "usage": "/ghealth | /ghealth <name> | /ghealth refresh | /ghealth <name> refresh",
            "example": "/ghealth",
            "related": "/groups /console /gsettings"},
    "digest": {"what": "WhatsApp group digests (audit gap R2-20): what needs you in a busy group — messages that mention you, decisions waiting on you, threads that got resolved — from the recorded message log (the brain persists every inbound message it reads). In a group it digests that group; in DM it boards every WhatsApp group you admin. /digest <group> policy <always|only-when-mentioned|never> sets one group's policy. A scheduled job also publishes digests for busy groups every 6h. Group admins only — a digest quotes other members' text. Nothing is invented: a digest only claims what the log holds.",
            "usage": "/digest | /digest <name> | /digest <name> policy <always|only-when-mentioned|never>",
            "example": "/digest",
            "related": "/groups /ghealth /console"},
    "community": {"what": "the §16 community board: Telegram Communities (several supergroups, channels and bots linked around one audience) and WhatsApp communities, one board over both — list every community carrying a group you admin, show one community's groups, link a group to a community by hand, unlink it, or re-read the platform community (Telegram getChat, WhatsApp linked parent). Post to every linked WhatsApp subgroup with /community post <id|name> | <text> — preview-first, arm-gated, rate-limited (1/min). Mirror one message to a community's groups on the other platforms with /community mirror <id|name> | <text> — preview-first, arm-gated, rules/audit/policy applied. The operator sees all; anyone else sees only groups they actually admin. A platform sync never overwrites a manual link.",
            "usage": "/community | /community show <id|name> | /community link <g1|key> <id> [name] | /community unlink <g1|key> | /community sync [g1|key] | /community post <id|name> | <text> [| live] | /community mirror <id|name> | <text> [| live]",
            "example": "/community post Devs | hello all",
            "related": "/groups /console /gsettings"},
    "gbackup": {"what": "the §9.8 group backup/export: message Devon privately and she backs up one group you admin — settings, roster, economy ledger with balances, audit log — as a file you can download, restores it into the group from a stored backup (a preview shows what would change first, and only an explicit yes applies it), and runs scheduled backups per group (off, daily or weekly). The operator sees all; anyone else sees only groups they actually admin. The file is the backup itself; the reply carries the summary.",
            "usage": "/gbackup | /gbackup <g1> | /gbackup export <g1> | /gbackup restore <g1> <id> [yes] | /gbackup schedule <g1> <off|daily|weekly> [hour N] [keep N] | /gbackup delete <g1> <id>",
            "example": "/gbackup export g1",
            "related": "/console /glog /treasury"},
    "undonotice": {"what": "undo one automated action from its notice (§31): the strike it recorded is removed, a fine is refunded, and the platform action is reversed as far as the platform allows (mute lifted, ban lifted, restriction released; a removal needs nothing — the member can rejoin; a deleted message can't be restored and the undo says so). The notice edits in place where the platform supports it. Admins only; the undo is journaled in /glog like the action.",
            "usage": "/undonotice <notice id> (or tap the notice's Undo button)",
            "example": "/undonotice n1730…-0",
            "related": "/glog /strikes /console"},
    "flag": {"what": "cross-group reputation (§32): stage a record on a member — scam, fraud, raid, harassment, spam-ring or other, with a short evidence note. Nothing is recorded until an admin confirms (the command answers with Confirm/Discard buttons); reports and defense-sensor bans propose flags into the same queue, and unconfirmed proposals expire in 3 days branding nobody. A confirmed record binds the resolved person — platform ids plus username history, so a changed handle doesn't shed it — and warns every group they join, per that group's warning mode. It never decides admission. 'retract' clears the records THIS group sourced, everywhere. Admins only.",
            "usage": "/flag @member <category> [note] | /flag | /flag ok <id> | /flag no <id> | /flag retract @member",
            "example": "/flag @ada scam took deposits for a fake signal room",
            "related": "/rep /repdismiss /repclear /glog"},
    "rep": {"what": "the reputation book (§32): one ledger across every group and platform Devon serves. With a member: their whole file — live records (category, source group, date, confirming admin, evidence note, where it has warned), plus retracted and aged history. Bare: the book's shape. A record never auto-rejects a join; §28 acceptance decides admission on the group's own criteria and the record only warns. Admins only.",
            "usage": "/rep [@member]",
            "example": "/rep @ada",
            "related": "/flag /repdismiss /member /glog"},
    "repclear": {"what": "lift a reputation restriction (§32 restricted mode): a flagged joiner admitted restricted stays that way until an admin clears them here (or taps Clear on the warning notice). The record itself stands in the book — clearing only ends this group's hold. Admins only.",
            "usage": "/repclear <member id> (or tap the notice's Clear button)",
            "example": "/repclear 424242",
            "related": "/rep /repdismiss /flag"},
    "repdismiss": {"what": "dismiss a reputation record for THIS group (§32): the group stops hearing about it — no warning on the next join, and any hold the record is causing here lifts. The record stands globally and still warns elsewhere; only the source group can retract it outright. Journaled in /glog and in the record's own history. Admins only.",
            "usage": "/repdismiss <record id> (or tap the notice's Dismiss button)",
            "example": "/repdismiss rep-0003",
            "related": "/rep /flag /repclear"},
    "gsettings": {"what": "this group's settings: welcome and goodbye switches, service-message cleanup, the rules list, flood limit, link allowlist, the economy switch and transfer tax, and the defense system (autonomy, anticrash, antichannel, antitag, antidelete, antiedit) with the platform limits stated plainly. Group admins only — Devon checks your platform admin status; the autonomy switch belongs to the group owner on Telegram.",
            "usage": "/gsettings | /gsettings welcome on|off | /gsettings rules add <text> | /gsettings rules clear | /gsettings flood <n> | /gsettings links <domains>|off | /gsettings economy on|off | /gsettings tax <pct> | /gsettings autonomy on|off | /gsettings anticrash on|off | /gsettings antitag <n>",
            "example": "/gsettings rules add No spam",
            "related": "/rules /glog /strikes"},
    "balance": {"what": "your sparks balance in this group, with your recent ledger and the group treasury. Sparks are group game points — earned by chatting, streaks, quests, work, mining and in-group game wins.",
            "usage": "/balance",
            "example": "/balance",
            "related": "/mine /work /quests /treasury"},
    "mine": {"what": "claim mined sparks. The rate decays with each claim in a day and claims cool down between hits — grinding is pointless by design; your hashrate is your real engagement this week.",
            "usage": "/mine",
            "example": "/mine",
            "related": "/balance /work"},
    "work": {"what": "work a shift for sparks: one shift an hour, pay follows your engagement (hashrate) and your shift level, which rises every 10 shifts.",
            "usage": "/work",
            "example": "/work",
            "related": "/balance /mine /quests"},
    "thanks": {"what": "thank a member for a helpful answer — it pays them +15 sparks from the earn table (helpful_answer).",
            "usage": "/thanks @member",
            "example": "/thanks @ada",
            "related": "/balance /quests"},
    "pay": {"what": "send sparks to another member of this group. A small tax (set by the admins, default 2%) goes to the group treasury.",
            "usage": "/pay @member <amount>",
            "example": "/pay @ada 50",
            "related": "/balance /treasury"},
    "gshop": {"what": "the group status shop: spend sparks on status — a shout-out, a pinned message, a custom sticker or emoji, a nickname change. Status, never power.",
            "usage": "/gshop | /gshop buy <item>",
            "example": "/gshop buy shout_out",
            "related": "/balance"},
    "tokens": {"what": "your group tokens: transfer, treasury, and (admins) reverse/verify/flags/clear.",
            "usage": "/tokens | /tokens transfer @member <n> | /tokens treasury <n> | /tokens reverse <entry> | /tokens verify | /tokens flags [member] | /tokens clear <member>",
            "example": "/tokens transfer @ada 50",
            "related": "/balance /treasury"},
    "quests": {"what": "the group's quests: daily and weekly goals (helpful answers, streaks, events, invites) with spark rewards, claimable once per period.",
            "usage": "/quests | /quests claim <id>",
            "example": "/quests claim helpful_3",
            "related": "/balance /work"},
    "welcomequests": {"what": "your welcome chain: the new-member quests (say hello, play, help, attend, invite) with spark rewards, claimable once.",
            "usage": "/welcomequests | /welcomequests claim <step>",
            "example": "/welcomequests claim welcome_say_hello",
            "related": "/quests /referral"},
    "referral": {"what": "your referral standing: invite code and link, pending and vested invites. Rewards vest when your invitee stays and takes part.",
            "usage": "/referral | /referral code <code> | /referral top",
            "example": "/referral",
            "related": "/welcomequests /directory"},
    "directory": {"what": "the public group directory: groups that opted in to be listed, searchable by name and tag, with join links.",
            "usage": "/directory | /directory search <words> | /directory tag <tag>",
            "example": "/directory search music",
            "related": "/addbot /referral"},
    "motw": {"what": "member of the week: this week's contribution standings and the crowned winner.",
            "usage": "/motw",
            "example": "/motw",
            "related": "/boards /quests"},
    "addbot": {"what": "add Devon to a group you admin, with an admin-rights preset you can adjust in the picker.",
            "usage": "/addbot | /addbot minimal|recommended|full",
            "example": "/addbot recommended",
            "related": "/directory"},
    "modsync": {"what": "the sanction ledger: pending/refused moderation actions and a retry for each (admins).",
            "usage": "/modsync | /modsync retry <id>",
            "example": "/modsync",
            "related": "/perms /fedsync"},
    "treasury": {"what": "the group's treasury and economy health: what's in the pool, how much circulates, who holds it, how many members were active this week.",
            "usage": "/treasury",
            "example": "/treasury",
            "related": "/balance /pay /drop"},
    "drop": {"what": "start a giveaway drop (admins): you fund a pool from your own sparks; members claim a fixed share each with /claim until it runs dry. One claim per member.",
            "usage": "/drop <total> <per claim>",
            "example": "/drop 500 50",
            "related": "/claim /treasury"},
    "claim": {"what": "claim your share of the live giveaway drop.",
            "usage": "/claim",
            "example": "/claim",
            "related": "/drop /balance"},
    "deposit": {"what": "move sparks from your wallet into your bank vault. Banked sparks count toward your total wealth and the richest board, and robbers cannot touch them.",
            "usage": "/deposit 50 | /deposit all",
            "example": "/deposit all",
            "related": "/withdraw /balance /rob"},
    "withdraw": {"what": "move sparks back from your bank vault into your wallet (wallet sparks are what you spend, pay and gamble with).",
            "usage": "/withdraw 50 | /withdraw all",
            "example": "/withdraw 50",
            "related": "/deposit /balance"},
    "rob": {"what": "try to steal sparks from a member's WALLET (banked sparks are safe). Success takes 10–25% of their wallet; failure puts YOU in jail for 30 minutes — /bail pays the treasury to get out. /rob bank <district> is the lone-wolf score against a district bank — no crew, worse odds, a smaller take, jail on a bust.",
            "usage": "/rob @member, or reply to their message with /rob · /rob bank <district>",
            "example": "/rob @ada",
            "related": "/bail /deposit /balance /heist"},
    "bail": {"what": "pay your bail to the group treasury and leave jail immediately (robbery failures land you there). Not jailed but in hospital? /bail pays the hospital bill instead and discharges you.",
            "usage": "/bail",
            "example": "/bail",
            "related": "/rob"},
    "gear": {"what": "your conflict loadout: the arsenal you carry (breach gear, weapons, armor, support), your street power and rep, and what guards your vault. Buy on the arsenal shelf in /gshop; install defenses on the treasury, a district bank or your own vault; use a medkit to leave hospital or a repair kit to restore a worn tool.",
            "usage": "/gear | /gear buy <item> | /gear install <item> treasury|bank <district>|vault | /gear use <item>",
            "example": "/gear install vault_plating vault",
            "related": "/gshop /heist /gang"},
    "heist": {"what": "a crew score: 2–5 members combine their gear against a target's installed defenses (the group treasury, a district bank, or a member's banked vault). The odds print before you run it — ratings, counter-pairs and police heat, never a bare coin flip. Success splits the take; partial pays less; a bust jails the whole crew. Big targets need a gang of 5+ behind the crew. /heist targets cases the board first; /heist scout reads one member's odds against a target. Street scores open on the cycle — a bullion van (real-world, treasury money in transit) and a hoard (fantasy, a system prize) — hit with /heist start convoy|hoard <id>.",
            "usage": "/heist targets · /heist scout treasury|bank <district>|vault @member|convoy|hoard <id> · /heist start treasury|bank <district>|vault @member|convoy|hoard <id> · /heist join · /heist go",
            "example": "/heist start bank harbour",
            "related": "/gear /gang /rob /bunker"},
    "bunker": {"what": "your hideout: a third pocket for sparks that is neither wallet nor bank — no police fine, no vault raid and no wallet robbery can touch what is stashed there. Buy a tier (bolt-hole 200 sparks, safehouse 600, bunker 1,500 + 2 gems), stash and take sparks, and lie low to hide from the police sweep and every crime verb until the tier's window ends (12h cooldown after).",
            "usage": "/bunker · /bunker buy 1|2|3 · /bunker stash <amount|all> · /bunker take <amount|all> · /bunker hide",
            "example": "/bunker buy 2",
            "related": "/heist /rob /gear"},
    "shoot": {"what": "the light hit verb: shoot a member and lift 5–10% of their wallet (cap 100). Your gear against their armor sets the odds, printed on the result. Failure: 10 minutes in jail.",
            "usage": "/shoot @member, or reply to their message with /shoot",
            "example": "/shoot @ada",
            "related": "/kill /rob /bail"},
    "kill": {"what": "the heavy hit verb: needs a real weapon (street pistol or better). Lifts 15–25% of the target's wallet (cap 250) and puts them in hospital for 20 minutes. Failure: 45 minutes in jail.",
            "usage": "/kill @member, or reply to their message with /kill",
            "example": "/kill @ada",
            "related": "/shoot /assassinate /gear"},
    "assassinate": {"what": "the contract kill: needs a heavy weapon (hunting rifle, strike drone or better). Lifts up to 28% of the target's wallet (cap 400) and puts them in hospital for 45 minutes. Failure: an hour in jail — and the police notice everything.",
            "usage": "/assassinate @member, or reply with /assassinate",
            "example": "/assassinate @ada",
            "related": "/kill /police /gear"},
    "sabotage": {"what": "wreck a member's best property: the estate organ bills them the damage through its own repair machinery — insurance answers first, then bank, wallet, repair debt. Failure: 20 minutes in jail.",
            "usage": "/sabotage @member, or reply with /sabotage",
            "example": "/sabotage @ada",
            "related": "/property /insure /heist"},
    "gang": {"what": "gang life: form or join a gang under a lifestyle (syndicate, cartel, bikers, street, mafia, vigilantes — each with its own income, gear affinities, war style and heat profile). Crews grow into gangs at 5 members and syndicates at 15. Gangs hold a treasury, an armory and territory; the strongest gang holding 2+ districts rules the group — its leaders drive treasury governance and set the transfer tax.",
            "usage": "/gang | /gang create <lifestyle> <name> | /gang join <name> | /gang job | /gang deposit <n> | /gang claim <district> | /gang tax <pct> | /gang list",
            "example": "/gang create cartel Night Runners",
            "related": "/war /gear /heist"},
    "war": {"what": "gang wars: declare on a gang here or in another claimed group; the other side matches the escrow from its gang treasury and accepts; members opt in, rounds fight on the group's cycle with gear and strength deciding. Winner takes the pot — and at home, one of the loser's districts as spoils.",
            "usage": "/war | /war declare <gang> | /war accept|decline | /war join | /war spoils <district>",
            "example": "/war declare Night Runners",
            "related": "/gang /gear"},
    "police": {"what": "the precinct board: the wanted list (driven by the bully index — farming the weak, the new and the same victim, heist heat, war stomps, community reports), open bounties, and your own heat. At the star thresholds the police fine, raid vaults, post bounties and jail. /police bribe buys heat off — a sink with real risk.",
            "usage": "/police | /police bribe [envelope]",
            "example": "/police bribe",
            "related": "/bounty /glog /bail"},
    "bounty": {"what": "put your own sparks on a member's head (escrowed in the treasury while it stands), or hunt a wanted member down: defeat them with a geared hit or a /bounty hunt and the bounty pays you whole. Vigilante gangs earn street rep for claims.",
            "usage": "/bounty | /bounty post @member <amount> | /bounty hunt @member",
            "example": "/bounty post @ada 200",
            "related": "/police /shoot /kill"},
    "claimdrop": {"what": "claim a system drop (🪂): contents roll fresh every time — sparks, gems or gear — across 1–5 first-come slots set by the group's daily drop budget. Claims are settlements: final and journaled, no undo.",
            "usage": "/claimdrop (or tap the drop's Claim button)",
            "example": "/claimdrop",
            "related": "/gear /balance /drop"},
    "poll": {"what": "open a group poll (🗳️): one counting core, rendered as a button card where the platform carries buttons and as /vote numbers everywhere. Plain polls are opinion; a TREASURY poll is a vote on a real governance proposal — pass it with quorum and the grant executes through governance on close; fail it and nothing moves. Polls close on the message cycle at their deadline and post their results as a card.",
            "usage": "/poll <question> | <option> | <option> [| for 2h] [| flexible] · /poll treasury grant @member 500 · /poll close [N] · bare /poll lists open polls",
            "example": "/poll Best session to trade? | London | New York",
            "related": "/vote /treasury /approve"},
    "vote": {"what": "vote in an open poll: one vote per member, final unless the poll was opened as flexible (then changeable until close). The poll card's buttons run this same command.",
            "usage": "/vote <option number> (newest poll) · /vote <poll number> <option number>",
            "example": "/vote 2",
            "related": "/poll"},
    "milestones": {"what": "the group's memory book (📖): milestones recorded as they happen — member join anniversaries, message-count landmarks for the group and its members, economy records (richest balance, biggest heist), the first gang, the first war. Seeded only from facts the ledgers already prove; nothing is backdated.",
            "usage": "/milestones",
            "example": "/milestones",
            "related": "/contributions"},
    "contributions": {"what": "your §26 contribution file: substantive posts are the rankers' raw material; when the group's review is on, an ensemble (and borderline cases an admin) decides what counts. See your counted / waiting / not-counted items with the plain-word reasons, appeal a rejection once, or read the reviewed board with /contributions top.",
            "usage": "/contributions · /contributions top · /contributions appeal <number>",
            "example": "/contributions top",
            "related": "/milestones /top /member"},
    "boards": {"what": "the §14 leaderboards: one board organ over many standings — this group's sparks, gems, messages, REVIEWED contributions and gang strength; per-platform and cross-platform standings with people stitched across platforms so one person ranks once; per-game ELO/wins/points and whole-spine XP/coins/mastery. Boards are living surfaces: a scheduled publish stores the snapshot and later renders show movement (▲2 / ▼1 / — / new) against it. /top stays the quick group sparks board.",
            "usage": "/boards · /boards <name> — sparks, global:sparks, platform:telegram-bot:messages, game:chess:elo, games:xp",
            "example": "/boards global:sparks",
            "related": "/top /contributions /milestones"},
    "webshot": {"what": "render a web page and return the screenshot as a photo, captioned with the page title + URL (§18, expanded §20): one command carries the whole variant space — full-page or viewport, phone/tablet/desktop profiles, dark mode, wait-for-idle, a single-element clip, the print/PDF rung, and annotate (the vision organ reads the shot and answers with it). Scrolling capture scrolls through the whole page viewport by viewport and composites the segments into one tall image, so lazy-loaded content that only appears on scroll is in the shot. Flow capture walks a multi-step path — /webshot flow <url> -> <link> -> <link> shoots the landing page, then clicks each named link (a step that is itself a URL is opened outright) and shoots every stop, re-running the gate passes at each step. The shot is taken by the navigation pipeline in her own persistent browser session: the page settles, cookie banners, consent walls and age gates are cleared by the interstitial pass, and bot checks are worked honestly (managed challenges waited out, checkbox checks ticked, hard puzzle walls escalated to the owner's hand) — the photo is of the page BEHIND the gates, and a gate or wall that will not clear is named as the failure, with the challenge page attached as labelled evidence, never photographed as if it were the page. Reply to a message holding a link to shoot that link. In groups it is a safe-preview: the shot posts only in claimed rooms (§33). Page-watch turns it into a surveillance utility: a watched URL is re-shot on the cycle and posts only when the page actually changes. Behind the pipeline sit health-gated provider seeds; when no rung can honor the request, the failure names every rung's reason — never a fake image. Generated shots carry the group's watermark mode (§19).",
            "usage": "/webshot [full] [scroll] [phone|tablet|desktop] [dark] [idle] [pdf] [annotate] [clip <css selector>] <url> · /webshot flow <url> -> <link> -> <link> · /webshot watch <url> [every 2h] · /webshot watch list · /webshot watch remove <id>",
            "example": "/webshot scroll full phone https://example.com",
            "related": "/webrec /look /browser /owner"},
    "webrec": {"what": "record a web page as an inline playable video (§18/§20 god-tier): the same navigation pipeline as /webshot runs first — cookie banners, consent walls and age gates cleared, bot checks worked — so the recording opens on the real page, then scrolls it smoothly (eased, paced to the duration; short pages loop-pan, long pages end mid-page and say so). Duration is yours to set: 5s minimum, 60s maximum, 10s by default, and a clamped request is reported as clamped; long stretches the ceiling to 300s for sustained capture over minutes, and frames takes a still every few seconds across the duration plus a contact sheet of the whole run instead of a video. Delivered as a native inline video (mp4 when the host can convert, webm otherwise), never a raw file. Reply to a message holding a link to record that link. In groups it is system output: the recording posts only in claimed rooms (§33).",
            "usage": "/webrec [seconds] [phone|tablet|desktop] [dark|light] [long] [frames] <url>",
            "example": "/webrec 12s phone https://example.com",
            "related": "/webshot /look /browser"},
    "coinflip": {"what": "flip a coin against the house at 1.9×: call heads or tails. Losses feed the treasury and the jackpot pot.",
            "usage": "/coinflip <bet> heads|tails",
            "example": "/coinflip 10 heads",
            "related": "/slots /balance"},
    "top": {"what": "the richest board: members ranked by total wealth — wallet plus banked sparks plus property value at the live market index.",
            "usage": "/top",
            "example": "/top",
            "related": "/balance /deposit /property"},
    "tax": {"what": "the group's monetary policy, stated plainly: transfer tax, moderation fine, earn caps, the governance threshold, and whether issuance is running hot enough that faucets are throttled.",
            "usage": "/tax",
            "example": "/tax",
            "related": "/treasury /gsettings"},
    "grant": {"what": "pay a member out of the group treasury (admins). Above the governance threshold (see /tax) the grant becomes a proposal a second admin must /approve. The 'gems' form — /grant gems @member 25 — gifts gems 💎, the premium purse, which moves ONLY through this governance road.",
            "usage": "/grant @member <amount> · /grant gems @member <amount>",
            "example": "/grant @ada 100",
            "related": "/approve /treasury /drop"},
    "property": {"what": "the property map and your portfolio: districts with their live market index and trend, every tier priced per district, your buildings with their rent standing, your gems, and your management rung. Property is an asset class inside the group economy — it counts toward the richest board.",
            "usage": "/property · /property manager (hire the next management rung)",
            "example": "/property",
            "related": "/buyproperty /rent /sellproperty"},
    "buyproperty": {"what": "buy a building from the system at the district's index price, paid to the treasury. Spark tiers (room → plaza) price in sparks; penthouse and tower are the premium shelf — gems only. Admins can buy PUBLIC property for the treasury ('public'), whose rent funds drops and prizes; large public buys go through governance like any treasury spend.",
            "usage": "/buyproperty <district> <tier> · /buyproperty public <district> <tier>",
            "example": "/buyproperty market_mile shop",
            "related": "/property /sellproperty /rent"},
    "sellproperty": {"what": "sell a property back to the system at the depreciated rate (the group's sell-back %, see /property), in the currency its tier is priced in. A listed, auctioned or mortgaged property must be freed first.",
            "usage": "/sellproperty <property id>",
            "example": "/sellproperty prop-a1b2",
            "related": "/property /listproperty"},
    "rent": {"what": "collect the rent standing on all your properties. Rent accrues one period per day per building (capped by your management rung) and pays in GEMS 💎 — the premium purse. Repair debt is offset from rent first. A manager (level 1+) collects automatically, even while you're jailed or away.",
            "usage": "/rent",
            "example": "/rent",
            "related": "/property /buyproperty /insure"},
    "listproperty": {"what": "the member property market: list one of your buildings at your ask (bare /listproperty shows the board), buy a listed building, or cancel your listing. The treasury takes the group's market cut of every sale, journaled apart from the seller's net. The rent clock follows the property through a sale.",
            "usage": "/listproperty · /listproperty <id> <ask> · /listproperty buy <listing id> · /listproperty cancel <id>",
            "example": "/listproperty prop-a1b2 1200",
            "related": "/property /auctions /sellproperty"},
    "auctions": {"what": "property auctions run through treasury escrow: the standing high bid is HELD in the treasury, outbids are refunded in full, and settlement pays the seller minus the market cut. A bid inside the last 2 minutes extends the close (anti-snipe). Bare /auctions shows the live board with bid buttons.",
            "usage": "/auctions · /auctions start <id> <start price> [hours] · /auctions bid <auction id> <amount>",
            "example": "/auctions bid auc-a1b2 900",
            "related": "/listproperty /property"},
    "mortgage": {"what": "borrow sparks from the treasury against one property's value (up to the group's LTV), at a flat stated interest per week. Instalments auto-debit your BANK vault weekly; paying by hand is always open. Miss the third weekly instalment and the property is repossessed into public stock, the remaining debt written off on the record.",
            "usage": "/mortgage · /mortgage borrow <property id> <amount> · /mortgage repay <mortgage id> <amount>",
            "example": "/mortgage borrow prop-a1b2 500",
            "related": "/property /deposit /insure"},
    "insure": {"what": "property insurance: a 30-day policy priced at 5% of the building's current value, in its own currency. District repair waves bill uninsured owners (bank first, then wallet; any shortfall becomes repair debt your rent offsets) — insured buildings are covered in full. Market falls are not insurable. Bare /insure shows your cover and debts.",
            "usage": "/insure · /insure buy <property id> · /insure pay <property id>",
            "example": "/insure buy prop-a1b2",
            "related": "/property /rent /mortgage"},

    "mute": {"what": "mute a member (admins): they can read but not send. Reply to their message with /mute, or name them. A duration like 10m, 2h, 1d sets the length; bare /mute is an hour, 'inf' is indefinite.",
            "usage": "/mute [10m|2h|1d|inf] as a reply, or /mute @member [duration]",
            "example": "/mute @spammer 2h",
            "related": "/unmute /warn /ban"},
    "unmute": {"what": "lift a member's mute (admins).",
            "usage": "/unmute @member, or as a reply",
            "example": "/unmute @ada",
            "related": "/mute"},
    "ban": {"what": "ban a member (admins): out of the group and can't rejoin until unbanned. Reply to their message or name them; anything after the name is the reason, kept in the group log. In a group subscribed to a federation you run, a /ban is a fed-ban too — it fans out to every subscribed group (only where you are a fed admin; otherwise the ban stays local and the reply says so).",
            "usage": "/ban as a reply, or /ban @member [reason]",
            "example": "/ban @spammer flooding",
            "related": "/unban /kick /mute /fban"},
    "unban": {"what": "lift a ban (admins) — the member can rejoin. A fed ban lifts only for a fed admin of that fed, and the lift fans out to the fed's groups; a plain /unban by anyone else leaves the fed ban standing and says so.",
            "usage": "/unban @member",
            "example": "/unban @ada",
            "related": "/ban /funban"},
    "kick": {"what": "kick a member (admins): out of the group now, but free to rejoin. Reply to their message or name them.",
            "usage": "/kick as a reply, or /kick @member",
            "example": "/kick @ada",
            "related": "/ban /warn"},
    "promote": {"what": "promote a member to group admin (admins): the platform's own admin grant, applied through whichever route Devon holds in this group — WhatsApp group admin, Telegram admin rights. Reply to their message or name them. If Devon is not herself an admin here, or the route cannot grant it, the reply says so plainly and nothing is claimed.",
            "usage": "/promote as a reply, or /promote @member",
            "example": "/promote @ada",
            "related": "/demote /perms /kick"},
    "demote": {"what": "demote a group admin back to member (admins): strips the platform admin grant through whichever route Devon holds here. Reply to their message or name them. Devon never demotes herself or the owner, and a route that cannot do it refuses honestly instead of claiming it.",
            "usage": "/demote as a reply, or /demote @member",
            "example": "/demote @ada",
            "related": "/promote /perms"},
    "warn": {"what": "warn a member (admins). Warns are counted on the member's card; at the limit (default 3, set in /gsettings) the member is auto-muted for an hour and the count resets.",
            "usage": "/warn as a reply, or /warn @member [reason]",
            "example": "/warn @ada caps",
            "related": "/mute /member"},
    "unwarn": {"what": "undo a member's latest warning (admins) — the warn reply's Undo button. Removes the newest manual warning and steps the count back; nothing to remove says so.",
            "usage": "/unwarn as a reply, or /unwarn @member",
            "example": "/unwarn @ada",
            "related": "/warn /resetwarns"},
    "perms": {"what": "show a member's live standing (admins): their Telegram member status plus Devon's own record — warnings and active bans. No permission flags are invented; the platform reports status only.",
            "usage": "/perms as a reply, or /perms @member",
            "example": "/perms @ada",
            "related": "/warn /strikes"},
    "tban": {"what": "temp-ban a member (admins): out of the group until the length runs out, then the ban lifts itself — the record and the platform lift ride the same clock, audited as tempban_lifted. A permanent ban is /ban.",
            "usage": "/tban 1d as a reply, or /tban 1d @member [reason]",
            "example": "/tban 1d @spammer flooding",
            "related": "/ban /unban /mute"},
    "resetwarns": {"what": "clear a member's warns (admins) — their warn count and their strike-spine history both reset to a clean slate. 'all' clears every member in the room at once (also spelled resetallwarns / clearallwarns) and reports how many members and strikes were cleared.",
            "usage": "/resetwarns @member · /resetwarns all",
            "example": "/resetwarns all",
            "related": "/warn /strikes"},
    "tagadmins": {"what": "mention this group's admins only (admins) — the platform's own admin roster (WhatsApp roster roles; Telegram administrators on either route), owner first, Devon never tags herself. /tagall is the everyone door; this one pings just the admin team, with your note riding along.",
            "usage": "/tagadmins [text]",
            "example": "/tagadmins raid in progress",
            "related": "/listadmins /tagall"},
    "listadmins": {"what": "who admins this group (admins) — the platform's own admin roster, owner marked, names and handles only (a WhatsApp number is never rendered). Read-only: nobody is pinged.",
            "usage": "/listadmins",
            "example": "/listadmins",
            "related": "/tagadmins /onlineusers"},
    "newfed": {"what": "create a federation (admins): a named set of groups sharing one ban list. You become its owner; groups subscribe with /fedjoin, and a fed admin's /fban bans across every subscribed group.",
            "usage": "/newfed <name>",
            "example": "/newfed Spam Hunters",
            "related": "/myfeds /fedjoin /fban"},
    "delfed": {"what": "delete a federation you own (admins): its bans lift with it, so no orphaned fed ban outlives the fed that wrote it.",
            "usage": "/delfed <fed-id>",
            "example": "/delfed fed-000001",
            "related": "/newfed /myfeds"},
    "fban": {"what": "fed-ban a member (fed admins): banned across every group subscribed to the federation. The record is a global-scope ban tagged with the fed id, so it is appealable with /appeal and enforced at the join hook in every subscribed group — a fed-banned member is blocked at the door even when the group's own 'banned' acceptance criterion is off. Per-group refusals are named with their reason. A plain /ban in a subscribed group does the same thing where you are a fed admin.",
            "usage": "/fban <fed-id> as a reply, or /fban <fed-id> @member [reason]",
            "example": "/fban fed-000001 @spammer flooding",
            "related": "/funban /fedinfo /appeal /fedsync"},
    "funban": {"what": "lift a fed ban (fed admins): the record lifts and the platform unban runs in every subscribed group.",
            "usage": "/funban <fed-id> @member",
            "example": "/funban fed-000001 @ada",
            "related": "/fban /fedinfo"},
    "myfeds": {"what": "the federations you run, and the ones this group subscribes to. Works in DM too.",
            "usage": "/myfeds",
            "example": "/myfeds",
            "related": "/newfed /fedinfo /fedjoin"},
    "fedinfo": {"what": "a federation's record: owner, admins, subscribed groups, live bans, recent events.",
            "usage": "/fedinfo <fed-id>",
            "example": "/fedinfo fed-000001",
            "related": "/myfeds /fban"},
    "fedjoin": {"what": "subscribe this group to a federation (admins): fed bans reach this group from now on — and the fed's live bans are applied here immediately (backfill), so a banned member already in the group is banned now, not only when they try to rejoin.",
            "usage": "/fedjoin <fed-id>",
            "example": "/fedjoin fed-000001",
            "related": "/fedleave /myfeds /fedsync"},
    "fedleave": {"what": "unsubscribe this group from a federation (admins): its bans stop reaching this group. Bans already on members here stay until lifted.",
            "usage": "/fedleave <fed-id>",
            "example": "/fedleave fed-000001",
            "related": "/fedjoin /myfeds"},
    "fedadmin": {"what": "manage a federation's admins (fed owner only): add or remove an admin by name.",
            "usage": "/fedadmin <fed-id> add|remove @member",
            "example": "/fedadmin fed-000001 add @mod",
            "related": "/myfeds /fedinfo"},
    "fedsync": {"what": "re-apply every live fed ban to every subscribed group (fed admins): the drift repair — a group whose platform ban failed once, or that subscribed after the ban, gets the ban applied again. Idempotent; refusals are named with their reason.",
            "usage": "/fedsync <fed-id>",
            "example": "/fedsync fed-000001",
            "related": "/fban /fedinfo /fedjoin"},
    "fedauto": {"what": "the automatic federation's switch (owner only; works in DM too): bare /fedauto shows its status; /fedauto on|off switches the whole spread — off means a /ban stays local everywhere; /fedauto spread any|admin picks who may spread a ban across it — fed admins + owner (default), or any group admin.",
            "usage": "/fedauto [on|off|spread any|admin]",
            "example": "/fedauto off",
            "related": "/fedinfo /myfeds /fedsync"},
    "fedban": {"what": "the Devon-global federation ban, its own command, two tiers: the bot owner bans across every group/channel Devon is admin in; a group owner bans across the groups they own where Devon is admin — never another owner's groups. A plain group admin gets neither tier. The record is a global-scope ban on the tier's federation (the automatic federation for the owner, the issuer's personal federation for a group owner, whose membership is exactly the groups recorded as theirs), so it is appealable with /appeal and enforced at the join hook everywhere in scope. A ban that fails in a group is retried once, then handed back by name. /fedban preview shows exactly which groups would receive the ban without banning anyone.",
            "usage": "/fedban @member [reason] · /fedban unban @member · /fedban status|scope|preview @member · /fedban on|off (owner) · /fedban refresh",
            "example": "/fedban @spammer flooding every group",
            "related": "/fban /fedauto /fedinfo /fedsync /appeal"},
    "pin": {"what": "pin a message (admins): reply to the message with /pin.",
            "usage": "/pin as a reply",
            "example": "/pin",
            "related": "/unpin"},
    "unpin": {"what": "unpin the currently pinned message (admins).",
            "usage": "/unpin",
            "example": "/unpin",
            "related": "/pin"},
    "purge": {"what": "delete a message (admins): reply to it with /purge.",
            "usage": "/purge as a reply",
            "example": "/purge",
            "related": "/glog"},
    "slowmode": {"what": "set the group's slow mode (admins, Telegram only): every member waits this long between messages. Telegram allows 5s, 10s, 30s, 1m, 5m, 15m, 1h; anything between snaps down to the closest step. Bare /slowmode reports the stored delay and the delay Telegram itself shows. WhatsApp groups don't have slow mode.",
            "usage": "/slowmode 30s | 5m | 1h | off",
            "example": "/slowmode 30s",
            "related": "/gsettings /console /groups"},
    "report": {"what": "report a member or message to the group admins. The report goes into the held group log with the author's name attached when you reply to their message; admins read it with /glog. It also opens a durable report record the admins act on from the console or with /report <id> warn|mute|ban|dismiss; three open reports on one account make them a mass-report candidate.",
            "usage": "/report as a reply, or /report @member [reason]",
            "example": "/report @ada spamming",
            "related": "/glog"},
    "appeal": {"what": "appeal your ban. In the group's DM or in the group itself: /appeal lists the bans on record for you, /appeal <ban-id> <reason> files one. Admins review it in the console with the full record (the ban, the reports, the evidence) and approve or deny it there, or in-group with /appeal ok|no <id>. An appeal is a review, never a free pass — approval unbans you on the platform, denial keeps the ban. Bans from before this system shipped have no record to appeal; ask a group admin.",
            "usage": "/appeal | /appeal <ban-id> <reason> | /appeal ok|no <id> (admins)",
            "example": "/appeal ban-000001 I was added by a friend and didn't know the rules",
            "related": "/console"},
    "massreport": {"what": "mass report (admins, Telegram only): submit Telegram's own reports for the whole evidence-gated candidate set in one action — accounts Devon's moderation pipeline already caught, with evidence attached (confirmed reputation records, staged flags, 3+ open reports, sensor bans). There is no free-form list. Bare /massreport lists the set; /massreport dry previews it; /massreport run submits it, paced 20s+ apart, at most 10 per run, each submission journaled. Telegram never reports back what it did — 'submitted' means accepted, not acted on. The Bot API surface can't report (user-only method), and WhatsApp has no equivalent.",
            "usage": "/massreport | /massreport dry | /massreport run",
            "example": "/massreport run",
            "related": "/console"},
    "getpp": {"what": "fetch a profile picture and send it here, full size: reply to someone's message with getpp (plain words, .getpp, or /getpp — same door), mention them, or name them — /getpp @handle or /getpp <id> on Telegram, /getpp <number> on WhatsApp. Bare getpp with no reply or mention fetches your own; /getpp group fetches this group's picture. The picture rides each route's real read — WhatsApp bridge profile-picture URL, Telegram userbot photo download (public t.me page as the last rung for a handle) — and privacy is honoured by the platform itself: a picture hidden from Devon answers as no visible picture, never a placeholder or a guess. Caption carries the name/handle only, never a phone number. Read only: nobody is pinged.",
              "usage": "/getpp [me|group|@handle|id|number]",
              "example": "getpp (as a reply)",
              "related": "/lookup · /member · /myprofile"},
    "cleanup": {"what": "scan this Telegram group for cleanup (admins, claimed groups): deleted accounts (Telegram's own marker) and members with no activity past the group's inactivity window (default 90 days, /gsettings cleanup days N). The scan is a DRY RUN — it removes nothing; it reports who, on what evidence, and what it could not judge. Activity truth is Devon's own member ledger plus Telegram last-seen from her userbot session; the Bot API alone has neither a member list nor last-seen, so on that surface the scan covers the members Devon has records of and says so. Deleted accounts do not wait for this scan: her upkeep cycle removes them automatically in claimed groups where she holds admin power (default on — /gsettings cleanup auto off stops it; the defense autonomy switch governs it like every automatic admin action). Inactive members are removed by command only, never automatically.",
            "usage": "/cleanup [page]",
            "example": "/cleanup",
            "related": "/rmdeleted /rminactive /gsettings /member"},
    "onlineusers": {"what": "who is online in this group (admins, claimed groups): on Telegram, live presence from her userbot member list — online now, recently, offline with last-seen, Telegram's week/month buckets, and presence-not-visible named as such — merged with last group activity from her own member ledger; on the Bot API alone there is no last-seen, so the stamps are ledger activity and say so. On WhatsApp live presence is not available (last seen is contact-privacy gated, no bridge verb reads it), so the same door names that and shows last activity in this group from the ledger — activity, never dressed as online. Names and handles only, never a phone number. Read only: nobody is pinged.",
              "usage": "/onlineusers [page]",
              "example": "/onlineusers",
              "related": "/cleanup · /lookup · /gsettings"},
    "rmdeleted": {"what": "remove the deleted accounts from this Telegram group now (admins, claimed groups): the same removal her upkeep cycle runs automatically — kicks every account Telegram marks deleted, a kick not a ban, journaled per member in /glog with the outcome. Admins, the group owner and Devon's own accounts are never removed; a failure for one account never stops the rest and never reports as success.",
            "usage": "/rmdeleted",
            "example": "/rmdeleted",
            "related": "/cleanup /rminactive /glog"},
    "rminactive": {"what": "remove this Telegram group's inactive members (admins, claimed groups): members with no activity past the inactivity window — the group's setting (/gsettings cleanup days N) or the days given here for this run. Kicked, not banned (they may rejoin), journaled per member in /glog. Members whose activity Devon cannot judge (no record, hidden last-seen) are never removed on a guess; admins, bots and Devon's own accounts are exempt.",
            "usage": "/rminactive [days]",
            "example": "/rminactive 180",
            "related": "/cleanup /rmdeleted /gsettings /member"},
    "tag": {"what": "set a member's tag (§16): a short label — up to 16 characters, no emoji — that Telegram shows beside their name in this group, set by the bot (it needs the manage-tags admin right). Devon records it in the member ledger too, so /member shows it on every surface. A tag is presentation, never power: it changes nothing the member can do. Telegram-only; WhatsApp has no member tags.",
            "usage": "/tag @member <words> | /tag @member off",
            "example": "/tag @ada night owl",
            "related": "/member /boosters"},
    "bansender": {"what": "ban the CHANNEL identity behind a channel post (§16): reply to a message posted as a channel and that channel is banned from this group — while banned, its owner can't post here as any of their channels. This bans the channel, never the person who owns it. Telegram-only.",
            "usage": "reply to a channel post, then /bansender",
            "example": "/bansender",
            "related": "/unbansender /ban"},
    "unbansender": {"what": "lift a sender-chat ban (§16): reply to a post from the banned channel, or name its @handle, and the channel may post here again. Telegram-only.",
            "usage": "/unbansender [@channel]",
            "example": "/unbansender",
            "related": "/bansender /unban"},
    "reactwipe": {"what": "wipe a member's recent reactions in this chat (§16): Telegram clears up to 10,000 of them; the bot needs its delete-messages right. Use it on reaction spam/raids. Telegram-only — WhatsApp gives no way to remove another member's reactions.",
            "usage": "/reactwipe @member (or reply to their message)",
            "example": "/reactwipe @ada",
            "related": "/purge /warn"},
    "boosters": {"what": "this group's boost board (§16): who is boosting the room and how much — Premium boosts, gift-code boosts and giveaways counted as Telegram reports them; a boost whose source names nobody counts for the room and for no member. With a member named, their boosts plus a live per-user lookup on the bot surface. Telegram-only — WhatsApp has no boosts.",
            "usage": "/boosters | /boosters @member",
            "example": "/boosters",
            "related": "/member /tag"},
    "notion": {"what": "Notion: list databases, query rows, create pages — through your connected Notion integration.",
            "usage": "/notion dbs [query] | /notion query <db> [text] | /notion add <page-id> <title> [| <body>]",
            "example": "/notion add <page-id> Shopping list | milk | eggs",
            "related": "/connectors /gcal /trello"},
    "gcal": {"what": "Google Calendar: today's agenda, upcoming days, search, calendars, create events — through your connected Google account. Reads delegate to the personal-calendar composition (attendee addresses never echoed, not-connected named); /calendar is the content calendar and the household calendar is separate.",
            "usage": "/gcal | /gcal agenda [days] [--limit n] | /gcal search <words> | /gcal calendars | /gcal get <event-id> | /gcal status | /gcal add <summary> | <YYYY-MM-DD HH:MM> | <end or minutes>",
            "example": "/gcal add Dentist | 2026-10-10 14:00 | 60",
            "related": "/connectors /notion /trello"},
    "trello": {"what": "Trello: boards, lists, cards — create cards, through your connected Trello account.",
            "usage": "/trello boards | /trello lists <board> | /trello cards <list> | /trello add <list> | <name> [| <desc>]",
            "example": "/trello add Todo | buy milk",
            "related": "/connectors /notion /gcal"},
    "exness": {"what": "Exness trading: balance, positions, prices, market orders — through your connected Exness account (orders are your explicit command).",
            "usage": "/exness balance | positions | price <symbol> [tf] | buy <symbol> <lots> [sl] [tp] | sell <symbol> <lots> [sl] [tp] | close <position-id>",
            "example": "/exness buy XAUUSD 0.01",
            "related": "/connectors /stripe /trade"},
    "stripe": {"what": "Stripe payments: balance, customers, charges, hosted checkout links — through your connected Stripe account.",
            "usage": "/stripe balance | customers [email] | charges | link <amount> <currency> <label>",
            "example": "/stripe link 25.50 usd logo gig",
            "related": "/connectors /exness /money"},
    "swarm": {"what": "parallel swarm on one goal — devon builder agents with a fusion of their results, or the research swarm: parallel researchers, trusted sources first, conflicting claims flagged, structured report filed in memory. Every run gets a shared board: public briefs, @mentions between workers, a verifier per 2–4 workers, and a monitor that wakes a stalled team — watch it with /swarm board.",
              "usage": "/swarm <goal> [workers]  |  /swarm research <topic>  |  /swarm board [run-id]",
              "example": "/swarm audit this repo 4 · /swarm research is termux fast enough for llm inference · /swarm board",
              "related": "/devon /research"},
    "dns": {"what": "DNS records with zero dependencies: A/AAAA/MX/NS/TXT/SPF/CAA.",
            "usage": "/dns <domain> [record]", "example": "/dns example.com MX",
            "related": "/whois /osint"},
    "scan": {"what": "port scan your own infrastructure — or, handed a URL, the security-audit exposure scan of that web app: exposed files (/.env, /.git), unauthenticated data backends, secrets shipped in its own JS, and open API routes, each finding proven by an evidence pack (the exact request, the full field schema, the source's own record count, a bounded masked sample). Runs as background work; the graded report card + full report file land in DM.",
             "usage": "/scan <target> [ports] [banner] · /scan <url>",
             "example": "/scan https://some-app.example.com",
             "related": "/audit /ports"},
    "audit": {"what": "security audit of a repository (the disclosure desk): secrets in the working tree AND in git history (a deleted key still in history is still leaked), dependency audit against an advisory feed (bundled seed, refreshed from OSV when it answers), and insecure-pattern rules (string-built SQL, eval sinks, wildcard CORS, debug flags, weak password hashes). Every finding is graded by a defined rubric and lands as a report card + full markdown report in DM, with a responsible-disclosure draft when a public contact exists — drafts only; sending is the owner's act. /audit own manages the own-asset registry: targets declared his own are captured unmasked and at full sample depth.",
             "usage": "/audit <repo url|path> · /audit own add|remove|list <asset>",
             "example": "/audit https://github.com/some/project",
             "related": "/scan /owner"},
    "whois": {"what": "domain registration data via RDAP.",
              "usage": "/whois <domain>", "example": "/whois example.com",
              "related": "/dns /osint"},
    "ports": {"what": "what is listening on this machine.",
              "usage": "/ports", "example": "/ports",
              "related": "/scan"},
    "workspace": {"what": "the virtual CPU farm: environment profile, every core's status/load, autoscaling, boxes + worker processes, router, measured reply latency. /workspace [status|scale <n>|up|down|pause|resume|add|remove|boxes|spawn <box> <n>|shed <box>|workers|metrics].",
              "usage": "/workspace [status|scale <n>|up|down|pause|resume|add|remove|boxes|spawn|shed|workers|metrics]",
              "example": "/workspace boxes",
              "related": "/status /arena"},
    "syshealth": {"what": "system health (not /health — that is patient health): liveness/readiness probes over the process, the vCPU farm, the chat router, and the gateway rate limiter, with recent rate-limit drops.",
              "usage": "/syshealth",
              "example": "/syshealth",
              "related": "/status /workspace"},
    "proxy": {"what": "route outbound traffic through your proxies; free-proxy lab (health-tracked sources + internet-wide discovery, scored + decayed ranking, per-site affinity, protocol-aware picks); SSH→SOCKS5 tunnels.",
              "usage": "/proxy status|list|test|set <url>|clear | scrape|refresh|health|pool [scheme]|pick [udp] [country=XX] | affinity bind|lookup|release|list | discover [seeds] | sources | schedule on [min] | rotate on | ssh start <n> <host> <user>",
              "example": "/proxy health",
              "related": "/scan /osint"},
    "tor": {"what": "Tor presence on this box: which SOCKS port answers (9050/9150, or NM_TOR_SOCKS), which control port answers (9051/9151), whether circuit rotation is available. A missing Tor is named, never faked — start the daemon (tor / Tor Browser) or set NM_TOR_SOCKS. Owner-only.",
            "usage": "/tor status",
            "example": "/tor status",
            "related": "/onion /proxy"},
    "onion": {"what": "Fetch a URL through Tor, or validate a .onion address. Validation is real: 56 base32 chars, version byte 3, SHA3-256 checksum — a flipped character fails. Fetch goes through SOCKS5h so the hostname resolves at the exit, never here; --rotate asks the control port for a new circuit first (cookie or password auth, NM_TOR_COOKIE / NM_TOR_CONTROL_PASSWORD). No Tor running, or no PySocks installed, refuses honestly and never falls back to a direct fetch. Owner-only.",
              "usage": "/onion validate <v3-onion-address> | /onion fetch <http(s)://url|.onion-url> [--rotate]",
              "example": "/onion fetch https://example.com",
              "related": "/tor /proxy"},
    "combo": {"what": "Check one email:password combo against the service adapters (eBay, Netflix, Google, Amazon, Oracle, ElevenLabs). A verdict is measured from cookies, redirects and status — never from body text, because every one of these returns 200 on a failed login. Anything the adapter cannot prove is UNKNOWN, never VALID. Results land in data/combos_checked.jsonl (resumable). Owner-only.",
              "usage": "/combo <email:password> [service,...]",
              "example": "/combo user@example.com:hunter2 netflix,google",
              "related": "/breach /chain"},
    "enum": {"what": "Check a username's availability across social platforms, or an email's registration status where a platform answers anonymously. Availability is read from the platform's own profile URL: 404 / redirect to a signup page = free, 200 with a profile marker = taken. A site that answers 200 for everything is marked INCONCLUSIVE rather than counted free. Owner-only.",
             "usage": "/enum <username|email>",
             "example": "/enum peacethefirst",
             "related": "/recon /breach"},
    "recon": {"what": "Passive surface discovery for a domain: certificate transparency (crt.sh), DNS over HTTPS, a real zone-transfer attempt against each authoritative NS, wildcard suppression so a catch-all cannot invent subdomains, and takeover leads (CNAME against the provider table, then the provider's own unclaimed marker in the HTTP body — a CNAME alone proves nothing). Nothing is brute-forced here; that is /subbrute. Owner-only.",
              "usage": "/recon <domain> [--no-ct] [--no-axfr]",
              "example": "/recon example.com",
              "related": "/subbrute /enum /chain"},
    "subbrute": {"what": "DNS subdomain brute with wildcard suppression and permutation rounds. The wildcard is measured first; any name resolving to the wildcard IP is kept but tagged, never silently counted. Permutations are generated from names that ALREADY resolved, so the second pass is targeted rather than blind. Resolution is DNS over HTTPS — no resolver config, works behind a blocked UDP/53. Owner-only.",
                 "usage": "/subbrute <domain> [rounds]",
                 "example": "/subbrute example.com 2",
                 "related": "/recon /chain"},
    "chain": {"what": "Hash-chained evidence packs: every finding appends a record carrying the previous record's hash, so breaking one byte anywhere names the index on verify. Secrets are masked at rest, large bodies live in content-addressed blobs. verify re-derives the chain; export writes manifest + chain + markdown report; report assembles the engagement report from the case's chain and inventory — and refuses an unverifiable chain instead of rendering it as fact. Owner-only.",
              "usage": "/chain <case> verify | export | report <domain>",
              "example": "/chain demo verify",
              "related": "/disclose /recon /subbrute"},
    "disclose": {"what": "The disclosure desk: a deterministic severity rubric (kind × sensitivity × reach × scale, scored against a fixed table so two analysts reach the same tier), contact discovery following RFC 9116 (security.txt, SECURITY.md, RDAP abuse entities — every contact quoted with its source, none guessed), and a disclosure draft built from a verified evidence chain. Drafts only; sending is the owner's act. Owner-only.",
                 "usage": "/disclose score <kind> [sensitivity] [reach] [scale] | contacts <domain> | draft <case> <domain> [contact]",
                 "example": "/disclose score rce financial unauth bulk",
                 "related": "/chain /audit"},
    "seed": {"what": "Keyless seed sources for a domain, an email, or an IP: passive DNS (OTX, HackerTarget, RapidDNS), URL history (Wayback, Common Crawl, urlscan), host intel (Shodan InternetDB ports + CVEs), email reputation and Gravatar profiles. Every source answers anonymously; a dead source is named in the reply, never a crash. The keyed providers (HIBP account, DeHashed, Shodan full, Censys, SecurityTrails, IntelX, LeakCheck) are listed, never used. `words` turns harvested URLs into brute words for /subbrute. Owner-only.",
             "usage": "/seed <domain> [only,...] | email <addr> | ip <ip> | words <url>...",
             "example": "/seed example.com",
             "related": "/recon /subbrute /chain"},
    "bin": {"what": "Card tooling: BIN intel (scheme, brand, bank, country from binlist.net — keyless), Luhn-complete generation from a BIN prefix with brand-correct length, structural checks (Luhn, brand length, expiry), and bulk generate-and-check. A check from chat is structural only — WELL_FORMED proves the number is well-formed and nothing more; a LIVE verdict needs a Stripe publishable key, which chat never carries, so that stays a card_check tool call. Owner-only.",
            "usage": "/bin <digits> | gen <prefix> [count] [length] | check <number> [mm yyyy] [cvv] | spam <prefix> [count]",
            "example": "/bin 424242",
            "related": "/toolhub /chain"},
    "sec": {"what": "Security probes, all under a scope file (a case's scope.txt via --case, or --scope <file>): scope load/check, param mining + confirmation, injection probing, JWT attacks, GraphQL probe + amplify, race waves, CORS probe, CSRF PoC, hypothesis planner, leak harvest, dossiers, ban reports, report capture + amplify, request replay + diagnose, the planner→attacker chain, and the credential brute. No scope, no probe — a bare URL refuses. Owner-only.",
            "usage": "/sec case init <name> | scope check <url> | params confirm <url> <names> | inject <url> <param> | jwt <token> | graphql probe <url> | race <url> | cors <url> | plan next <case> | leaks <addr> | dossier <subject> | ban state <subject> | chain <case> <usernames> | attack <host> <usernames> [--case C | --scope F]",
            "example": "/sec scope check https://example.com/login --case shop",
            "related": "/combo /enum /seed /chain"},
    "security": {"what": "Security arsenal honest status: every module classified wired/library-only/dead with evidence, backends present/missing with the named fix, effective NM_SECURITY_* caps (0=unlimited, protective defaults named), combo/forge plugin lists, heuristic-vs-verified labels. Owner-only.",
                 "usage": "/security status | /security caps | /security modules | /security backends | /security plugins",
                 "example": "/security status",
                 "related": "/sec /audit /combo"},
    "av": {"what": "Antivirus console: engine on this box, last daily sweep, quarantine list, scan on demand, restore (false-positive escape hatch) and purge (permanent delete) of quarantined files. 'unknown' is a real answer — no determination, never clean. Owner-only.",
                 "usage": "/av | /av scan <path> | /av quarantine | /av restore <id> | /av purge <id>",
                 "example": "/av status",
                 "related": "/security /errors"},
    "toolhub": {"what": "button tool hub — fresh tested proxies as a file, BIN lookup; per-screen inline buttons with Back navigation (owner-only).",
            "usage": "/toolhub | /toolhub proxy [run] | /toolhub bin <digits> | /toolhub help",
            "example": "/toolhub proxy",
            "related": "/proxy /help"},
    "gen": {"what": "generate a validated automation script of a kind and save it "
                    "to her workspace — the script is syntax-checked before it "
                    "lands. Kinds: backup, cron_sh, dedupe_lines, git_autopush, "
                    "hf_download, jsonl_to_csv, log_rotate, termux_service, "
                    "webhook_notify. Run /gen with no arguments to see every "
                    "kind with its config fields.",
            "usage": "/gen <kind> <name> [json config]  —  /gen (no args) lists the kinds",
            "example": '/gen backup nightly_db {"source": "/data/db", "dest": "/data/backups"}',
            "related": "/code /record"},
    "osint": {"what": "read-only public-intel: target reports, automated campaigns, identity-correlation graph.",
              "usage": "/osint <target> | campaign <seeds…> | graph <verb>…",
              "example": "/osint 8.8.8.8",
              "related": "/dns /whois /proxy"},
    "record": {"what": "capture actions into a reusable macro.",
               "usage": "/record start <name>|stop|step <tool> [json]|status",
               "example": "/record start daily", "related": "/macro /gen"},
    "macro": {"what": "replay a recorded macro (with JSON overrides).",
              "usage": "/macro [list] | <name> [json]", "example": "/macro daily",
              "related": "/record"},
    "file": {"what": "send a file to any live chat.",
             "usage": "/file <platform> <chat> <path> [caption]",
             "example": "/file telegram 123 /sdcard/a.txt",
             "related": "/publish"},
    "files": {"what": "the file class — one addressable file across the system: /files lists the shelves under <home>/data/files; /files info <ref> names one file (plain path, downloads:<name>, files:<shelf>/<name>, museum:<id>, library:<slug>, archive:<path>::<member>); /files shelve <ref> [shelf] moves it onto its kind's shelf; /files pack <ref...> --dest <pack> builds a manifest-carrying artifact archive (SHA-256 per member, file cards inside); /files unpack <pack> [--shelf S] verifies the manifest first and reports bad/missing members honestly; /files send <ref> <platform> <chat> rides the live file-send path; /files ingest <ref> puts a book/document into the Library; /files exhibit [shelf] shows the shelved files in the Museum census. The chat twin of the `file` brain tool and `nm file`. Owner-only.",
             "usage": "/files | info <ref> | shelve <ref> [shelf] | pack <ref...> --dest <pack> | unpack <pack> [--shelf S] | send <ref> <platform> <chat> | ingest <ref> | exhibit [shelf]",
             "example": "/files shelve downloads:song.mp3   ·   /files pack museum:library-book:dragon-codex --dest codex.zip",
             "related": "/file /zip /museum /library"},
    "publish": {"what": "convert markdown to pdf/html and send it to a chat.",
                "usage": "/publish <platform> <chat> <md> [fmt]",
                "example": "/publish telegram 123 notes.md pdf",
                "related": "/file /deliver"},
    "deliver": {"what": ("create-and-deliver: generate a styled report from a "
                         "topic plus (title, markdown body) sections — HTML "
                         "plus a real PDF — zip them, and send the archive to "
                         "a chat. The send edge is the live gateway's "
                         "file-send path."),
                "usage": ('/deliver report <topic> --section "Title::markdown body" '
                          "[--to platform:chat] [--no-pdf]  (default target: this chat)"),
                "example": '/deliver report "Q3 markets" --section "Overview::The quarter was **volatile**"',
                "related": "/publish /zip"},
    "data": {"what": "training data: mine conversations, list datasets, fetch rows from free HuggingFace sets.",
             "usage": "/data mine [name] | list | fetch <ref> [rows]",
             "example": "/data fetch openai/gsm8k 100",
             "related": "/evolve"},
    "evolve": {"what": "self-improvement, test-gated: propose changes, apply, revert, publish to git.",
               "usage": "/evolve <instruction> | apply <id> | list | audit | revert <id> | git",
               "example": "/evolve make search summaries shorter",
               "related": "/benchmark"},
    "voice": {"what": "the voice catalogue: list voices, switch the active voice live (per chat), speak as it, or clone a new voice from a voice note. Also hosts the unified voice pipeline (denoise → transcribe → edit → multi-speaker TTS → master).",
            "usage": "/voice list | /voice use <name> | /voice say [voice] <text> | /voice clone <name> [path] | /voice transcript <name> <text> | /voice describe <name> <text> | /voice rm <name> | /voice pipeline <audio> [lang] [private|public] | /voice engines | /voice keyterms add <term> [kind] [lang]",
            "example": "/voice pipeline /tmp/voice_note.m4a en private",
            "related": "/speak /stt /audio /clonevoice /voices"},
    "clonevoice": {"what": "clone a voice from a voice note — zero-shot. Attach the audio to the command message.",
            "usage": "/clonevoice <name> (with a voice note / audio attached)",
            "example": "/clonevoice trump",
            "related": "/voices /voice"},
    "voices": {"what": "unified voice picker: every voice across all backends — system (espeak), Piper downloads, and the voice catalogue.",
            "usage": "/voices",
            "example": "/voices",
            "related": "/voice /clonevoice /speak /tts"},
    "speak": {"what": "she says it back to you as a neural voice note.",
              "usage": "/speak <text>", "example": "/speak all done",
              "related": "/tts"},
    "bet": {"what": "the sports bet analyst: ensemble ML (Elo + Poisson + form + market, logistic meta-learner) gives 1X2 probabilities, expected value vs bookmaker odds, and Kelly stakes. Analysis only — it never places bets.",
            "usage": "/bet analyze <home> vs <away> [home_odds draw_odds away_odds] [--league L] | /bet bankroll [set <amount>] | /bet backtest [n] [--seed S] | /bet record <home> <away> <hg-ag>",
            "example": "/bet analyze Arsenal vs Chelsea 2.10 3.40 3.60",
            "related": "/desk"},
    "desk": {"what": "the betting desk: a standing study organ over crash games (Aviator, Stake Crash, bustabit and the likes). It collects timestamped rounds, runs a pattern lab (time-of-day, inter-round timing, autocorrelation, streaks — the time hypothesis, tested), keeps a per-game library of verdicts with evidence, and issues signal calls with at least 2 minutes of lead only off lab-confirmed time structure. Analysis only — it never places bets and never opens book accounts. Golden Swing trading is not here — it lives at /trade (demo/paper by default; live is gated) and /markets (analysis); /desk trade lands on the trading desk.",
            "usage": "/desk status | /desk study | /desk signals | /desk library | /desk collect | /desk sources | /desk provision | /desk trade …",
            "example": "/desk status",
            "related": "/bet /markets /trade"},
    "markets": {"what": "the markets desk: a standing study organ over BTCUSD and US-major stocks. It collects daily + hourly bars, runs a pattern lab (trend, momentum, volatility regime, levels, mean reversion, autocorrelation, streaks, hour-of-day effect — tested, Bonferroni-corrected, split-half confirmed), keeps a per-symbol library of verdicts with evidence, and issues signal calls with at least 2 minutes of lead only off lab-confirmed hour structure. Analysis only — it never trades; GoldenSwing / Devon trading remain the execution arms.",
                "usage": "/markets status | /markets study | /markets signals | /markets library | /markets collect | /markets sources",
                "example": "/markets status",
                "related": "/desk /bet /pattern"},
    "pattern": {"what": "pattern study: take a market pattern stated in plain words, prove it against real history, and watch it live. A pattern is a condition plus an expectation over weekday highs and lows — e.g. Friday high below Thursday high means Monday revisits Friday low. The organ backtests the rule over daily bars and reports the honest hit rate (or UNPROVEN when there is no history), then watches: a Friday whose condition held records a trigger with the expectation and the hit rate, and the Monday outcome is journaled into the running score. The Friday/Thursday rule from the video is built in. Analysis only — it never trades.",
                "usage": "/pattern study <rule> | /pattern list | /pattern watch <id> | /pattern unwatch <id> | /pattern check | /pattern status [id] | /pattern remove <id>",
                "example": "/pattern study Friday high < Thursday high => Monday low <= Friday low for XAUUSD",
                "related": "/markets /trade"},
    "apk": {"what": "ApkForge, the APK workbench: lands APKs and bundle containers (upload or URL) with full provenance, dissects them statically with androguard + APKiD (manifest anatomy, permissions in plain language, components and what their exported flags expose, dex census, embedded SDKs/trackers, certificate, native libs, packer verdict), teaches from the actual dossier, and diffs two versions component by component (permissions, classes by structural hash, certificate, endpoints). A2 added the editor/builder workbench (journaled edits, fail-closed patches, rebuild + vault-key signing); A3 added version bisect (the exact version where a property flipped, with the transition diff), tracker-signature growth from dissection evidence, native .so hex patching, and the Museum artifact census.",
            "usage": "/apk add <path-or-url> | /apk list | /apk status | /apk show <project> | /apk dissect <project> | /apk teach <project> [topic] | /apk diff <project> <other> | /apk bisect <p1,p2,…> <predicate> | /apk signatures | /apk hexpatch <project> <json> | /apk artifacts | /apk send <artifact> <platform> <chat>",
            "example": "/apk add https://example.com/app.apk",
            "related": "/museum /file"},
    "re": {"what": "the reverse-engineering organ: static inspection of binary files under an evidence discipline mined from REA and exceeded — every finding lands as a content-addressed Evidence record (confidence × authority, limitations carried on the record, provenance links to the evidence it rests on), what a parse cannot establish registers as a residual unknown with the authority/confidence closing it would take, and findings journal into the decision journal and memory. Pass 1 is the built-in static spine: ELF (generalizing ApkForge's census parser, plus program headers, needed libraries, static symbols, hardening), PE (imports/exports, certificate table, hardening flags) and Mach-O including fat binaries (load commands, dylibs, symbols, code-signature presence) — parsed by Devon's own parsers, nothing executed. Pass 2 self-provisions the deep rungs (pinned Ghidra headless + JDK, the binutils light rung, the Android reference graph over jadx output); Pass 3 adds firmware (census + pinned unblob extraction) and traffic (pcap/HAR/mitmproxy-flow readers + a probed TShark second voice), all routed by content. Pass 4 is missions + reconstruction verify: a question plus targets becomes a journaled mission — Devon decomposes it over the capability matrix, works the rungs in dependency order, lets the residual unknowns re-drive the plan, and closes with a reconstruction whose every claim is tied to evidence ids and cross-rung verified (contradictions demoted to unknowns, never smoothed). The dynamic rung (Frida/GDB) is not built: questions only running a target could answer open dynamic_required unknowns naming the owner's sandbox-posture gate, and nothing is executed.",
           "usage": "/re status | /re inspect <path> | /re evidence [id] | /re unknowns | /re close <unknown-id> [observed|derived|inferred] <resolution> | /re audit | /re provision | /re graph <apk-or-jadx-dir> [query target] | /re mission <question> -- <target…> | /re missions | /re mstatus <id> | /re mresume <id>",
           "example": "/re inspect /usr/bin/ls",
           "related": "/apk /audit"},
    "pump": {"what": "the pump.fun intelligence desk: a launch firehose (PumpPortal + public Solana RPC + frontend backfill, health-graded on the shared source registry) feeds per-token dossiers built from chain evidence — curve state in SOL (including virtual/real reserve divergence), dev launch/rug history, block-0 bundle absorption, authority flags, holder concentration, wash scores. A computed de-rug gate (INSUFFICIENT_DATA / NO_CALL / CALL_CANDIDATE) decides what is callable; calls publish like signals with entry/target/invalidation/expiry in SOL terms and grade themselves against outcomes in an append-only ledger, hit rate reported against the ~1% graduation base rate. P2 adds a smart-money graph (wallets graded by FIFO realized PnL from observed trades, cohort clustering on co-entry evidence), an attention verifier (organic vs manufactured hype, cross-checked against the real buyer base), a learning loop that recalibrates the score weights from the graded journal in journaled bounded steps, and Library shelving of dossiers/wallets as retrievable knowledge. The board ranks every dossiered mint by its current verdict with trader filters (watched mints pin first), and the open view tracks live calls against target/invalidation from the observations ledger. Signals only — it never buys or sells, holds no wallet keys, signs nothing.",
            "usage": "/pump board [min=0.6 rug=0.3 mom=0.45 candidates watched limit=10] | /pump open | /pump status | /pump watch | /pump study | /pump dossier <mint> | /pump calls | /pump wallet <addr> | /pump graph | /pump attention <mint> | /pump learn | /pump shelf <query> | /pump sources | /pump watch dev|smart <wallet> | /pump watch mint <mint> | /pump unwatch <wallet|mint> | /pump provision",
            "example": "/pump status",
            "related": "/desk /finance"},
    "finance": {"what": "the finance brain: Devon's native TA stack (regime detection, strategy committee, signal fusion, event backtester, risk manager — ported from the Sentinel.py engine) over free keyless market data (Binance/Stooq/Frankfurter). Quotes, regime analysis, signals, full trade plans with stops/targets, per-strategy backtests, and price alerts. Research only — never financial advice.",
            "usage": "/finance quote <sym> [market] | /finance analyze <sym> [market] [tf] | /finance signal <sym> [market] | /finance idea <sym> [market] [--profile P] | /finance backtest <sym> [market] [--profile P] [--strategy NAME] | /finance strategies | /finance compare <s1,s2> [market] | /finance watch <sym> <above|below> <price> [market] | /finance doctor",
            "example": "/finance idea BTC crypto --profile conservative",
            "related": "/money"},
    "task": {"what": "queued instructions she runs and reports back on.",
             "usage": "/task add <instruction> | run [id] | list",
             "example": "/task add check the backups",
             "related": "/schedule /devon"},
    "weather": {"what": "live weather awareness: current conditions, forecast, severe alerts (keyless), plus a USA national situations overview.",
                "usage": "/weather [place] | /weather forecast [days] <place> | /weather hourly [hours] <place> | /weather alerts <place> | /weather places <name> (which Cambridge?) | /weather compare <place> vs <place> | /weather usa | /weather status — add metric or imperial at the end for units",
                "example": "/weather compare Lagos vs Accra metric",
                "related": "/tz /briefing"},
    "places": {"what": "food, hotels and places search over the keyless OpenStreetMap federation (Nominatim/Overpass), owner-only and only when owner policy NM_MAPS_GEOCODE_FEDERATION permits the federation — policy off refuses by name. Every answer names its source rung; rating, price, opening hours and availability are unknown from OSM and stay unknown, never invented. Search only: booking, reserving and ordering refuse spend_gate (separate claim with the finance gate and a confirm flow). No silent default city.",
                "usage": "/places [status|home] | /places food|cafe|hotel|grocery|pharmacy|place [query] [in <near>] [--limit N] [--offset N] | /places <query> [in <near>]",
                "example": "/places food in Lekki",
                "related": "/food /hotels /map /weather"},
    "food": {"what": "restaurants search — the /places food door under its plain name, owner-only, same OpenStreetMap federation, policy gate and unknown fields.",
                "usage": "/food [query] [in <near>] [--limit N] [--offset N]",
                "example": "/food suya in Lekki",
                "related": "/places /hotels /map"},
    "hotels": {"what": "hotels search — the /places hotel door under its plain name, owner-only, same OpenStreetMap federation, policy gate and unknown fields. Search only: booking refuses spend_gate.",
                "usage": "/hotels [query] [in <near>] [--limit N] [--offset N]",
                "example": "/hotels in Lagos",
                "related": "/places /food /map"},
    "personal_health": {"what": "your health organ, read-only — status, summary, timeline, readiness, week, patterns, costs, recovery gate, burnout, failures, caps, and search/ask/prep over your own log, delegating to the same personal_query composition as the HTTP/brain/CLI doors (identical answers). Owner-only, personal scope: strangers never reach it and the reply private-lanes out of groups. Tracking/coaching only, never diagnosis or prescription. Writes refuse write_gate by name before any store is touched — logging, meals, form and exercise stay on the owner's /health door, unchanged; path/exercise are never suppliable here.",
                "usage": "/personal_health [status] | /personal_health summary|timeline|readiness|week|patterns|costs|gate|burnout|failures|caps|help [--days N] [--limit N] | /personal_health search|ask|prep <words>",
                "example": "/personal_health summary --days 7",
                "related": "/health /personal_finance"},
    "personal_finance": {"what": "your personal finance ledger, read-only — status, summary, budgets, goals, alerts, mandates, recurring/upcoming/subscriptions, insights and search, delegating to the same personal_query composition as the HTTP/brain/CLI doors (identical answers). Owner-only, personal scope: strangers never reach it and the reply private-lanes out of groups. Distinct from /finance (market prices) and bank linking. Writes refuse write_gate and send/trade/unlock/issue refuse spend_gate by name before any store is touched — logging stays on /spend and /budget, unchanged.",
                "usage": "/personal_finance [status] | /personal_finance summary [--period P] [--category C] | /personal_finance budgets|goals|alerts|mandates | /personal_finance recurring|upcoming|subscriptions|insights [--days N] | /personal_finance search <words> [--limit N] | /personal_finance mandate <id>",
                "example": "/personal_finance budgets",
                "related": "/spending /budget /finance /personal_health"},
    "tz": {"what": "timezone utilities: your local time labeled, and conversions between zones with DST handling.",
           "usage": "/tz | /tz 2026-10-02 14:00 [from-zone] [to-zone]",
           "example": "/tz 2026-10-02 14:00 America/New_York Africa/Lagos",
           "related": "/weather /briefing"},
    "map": {"what": "Devon Atlas: Devon's own basemap — renders installed, hash-pinned map packs (Devon-built releases, never a provider's tiles) as photos in the Devon style, attribution riding the caption. /map find and /map near answer from the local gazetteer indexed from those packs (M4): local first, federation only under owner policy. /map route (M5) routes over a road graph extracted from a pack's own tiles — distance, a duration estimate from class speeds, merged steps, and the route drawn gold on the map photo; a no-route falls to a live router (OSRM, then Valhalla) only when owner policy permits (NM_MAPS_ROUTING_FEDERATION), otherwise it is answered with its reason, never a provider substitute. /map share (M6) is the LiveLocationBroker: a time-boxed share of your own supplied location updates to one chat, at a precision you declare (exact/neighborhood/city), riding a recorded consent grant — off unless NM_MAPS_LIVE_SHARE=1, and every forwarded-or-withheld decision is on record under /map share status. /map overlay (M7) is your own layer: saved marker/polyline/polygon overlays, rendered over the packs through the same overlay seam routes use (polygons ride as outlines — the seam has no fill, and the caption says so); the MapAgent and the map tool carry the same operations to the brain, each returning its ticket with the MapReceipt ids that evidence it. /map mark (M9) saves where you are standing under your own label: send it with your location attached, or drop your location pin right after when asked (the arm lasts 10 minutes, only for you, only in that chat) — /map marks lists them, /map view <label> shows one on the map, find and route treat a mark as a place, and re-marking a label moves it.",
            "usage": "/map packs | /map view <lat,lon> [zoom] | /map view <west,south,east,north> [zoom] | /map find <place name> | /map near <lat,lon> | /map route <place or lat,lon> to <place or lat,lon> | /map share <chat> <minutes> [exact|neighborhood|city] | /map share stop [chat] | /map share status | /map overlay list | /map overlay show <name> | /map overlay add <name> <lat,lon> [label] | /map overlay drop <name>",
            "example": "/map view 7.6211,5.2214 12",
            "related": "/weather /sendloc"},
    "notify": {"what": ("recent alerts, with delivery states — plus the "
                        "inspection verbs: decisions shows every recent "
                        "publish decision with its verdict and reason "
                        "(suppressed and held included), why walks one "
                        "alert's whole chain (producer, fact asserted, "
                        "decision, routing, release checks, delivery "
                        "ack), coverage totals what the gate decided."),
               "usage": ("/notify [n] | /notify decisions [n] | "
                         "/notify why [<n> | decision <n>] | "
                         "/notify coverage"),
               "example": "/notify why 1", "related": "/cases /proactive"},
    "proactive": {"what": ("she speaks first: the morning briefing and watcher "
                           "alerts are pushed to your DMs. Owner-only, never "
                           "sent to anyone else."),
                  "usage": "/proactive",
                  "example": "/proactive",
                  "related": "/notify /watch"},
    "email": {"what": ("the owner's mailbox over Gmail: list/search/read "
                       "mail, classify unread mail (urgent/action/fyi), "
                       "draft voice-matched replies for review, and "
                       "resurface threads gone quiet 48h. Drafts are never "
                       "auto-sent — /email send <id> shows the exact "
                       "payload and arms it; only your explicit \"send it\" "
                       "sends it."),
              "usage": ("/email triage | inbox [query] [n] | search <query> [n] | "
                        "read <message-id> | thread <thread-id> | drafts | "
                        "compose <to> | <subject> | <body> | "
                        "reply <message-id> | <body> | send <id> | approve <id> | "
                        "discard <id> | followups"),
              "example": "/email inbox from:ada 5",
              "related": "/notify"},
    "gmail": {"what": "alias of /email — the owner's mailbox over Gmail.",
              "usage": "/gmail [same as /email]",
              "example": "/gmail inbox",
              "related": "/email"},
    "mail": {"what": "alias of /email — the owner's mailbox over Gmail.",
             "usage": "/mail [same as /email]",
             "example": "/mail search invoice",
             "related": "/email"},
    "inbox": {"what": ("alias of /email — bare /inbox lists the inbox; "
                       "anything else passes through to /email."),
              "usage": "/inbox [query] [n] | /inbox search <query> | /inbox read <id>",
              "example": "/inbox",
              "related": "/email"},
    "mission": {"what": ("mission progress in chat: % complete, current step, "
                         "an honest ETA, and — when stuck — the concrete "
                         "stall reason. Milestones (started / step / stalled / "
                         "done) also push proactively through the notifier."),
                "usage": ("/mission status [id|name] | /mission results [id|name] | "
                         "/mission list | "
                         "/mission stall <id> <code> <message> | /mission clear <id> | "
                         "/mission pause <id> | /mission resume <id> | "
                         "/mission cancel <id> [reason] | /mission retry <id> | "
                         "/mission watch <id> | /mission unwatch <id> | "
                         "/mission new <research|build|fix> <args>"),
                "example": "/mission status",
                "related": "/devon /notify"},
    "upgrade": {"what": ("the research→approve→evolve review loop in chat: "
                         "research digest findings that clear the ticket "
                         "gate land as upgrade proposals; you review the "
                         "ticket, preview the actual patch, then approve "
                         "(test-gated apply) or deny with a reason. "
                         "Owner-only."),
                "usage": "/upgrade list | /upgrade show <id> | /upgrade diff <id> | "
                         "/upgrade approve <id> | /upgrade deny <id> <reason> | "
                         "/upgrade applied",
                "example": "/upgrade diff upg_9f2k",
                "related": "/evolve /research /notify"},
    "image": {"what": "look up an image (path/URL) or generate one from a text prompt.",
              "usage": "/image <path-or-url> | /image <prompt>",
              "example": "/image a cyberpunk city at night",
              "related": "/lens /look /imggen"},
    "imggen": {"what": "Devon's OWN image studio: native diffusion generation, upscale, checkpoints, training dashboard.",
              "usage": "/imggen <prompt> [--seed N] [--ar 16:9] | /imggen upscale <path> | /imggen checkpoints | /imggen dashboard <run>",
              "example": "/imggen a danfo bus at sunset --ar 16:9",
              "related": "/image"},
    "outfit": {"what": "Change the clothes in a photo: send a photo with /outfit <what to change>, or reply to one with it. Free deepfakemaker API — no key, no login; the edited photo is delivered into the chat.",
              "usage": "/outfit <what to change> [| 16:9] — on a photo, or replying to one",
              "example": "/outfit change the shirt to a black leather jacket | 9:16",
              "related": "/imggen /image"},
    "poster": {"what": "A finished poster in one call: generated art as the background with EXACT typography composited on top (the text is real PIL type, never model-generated lettering).",
              "usage": "/poster <art prompt> :: <title> [:: <line> ...] [--ar 9:16] [--seed N] [--steps N]",
              "example": "/poster a Lagos owambe at night :: OWAMBE :: Saturday 8 PM",
              "related": "/imggen /image"},
    "trellis": {"what": "One photo -> a textured 3D asset (GLB with PBR materials) via TRELLIS.2 — attach a photo, or pass its link or path. GPU-gated: Linux + NVIDIA GPU with 24 GB+ VRAM; refuses honestly with the measured numbers when the floor does not clear, and says when TRELLIS.2 is not installed (/models trellis). Owner only.",
              "usage": "/trellis <image path-or-url> [out] [--seed N] [--resolution 512|1024|1024_cascade|1536_cascade]",
              "example": "/trellis photo.jpg",
              "related": "/unirig /blender /models /imggen"},
    "unirig": {"what": "Any mesh -> a rigged, animatable character (skeleton + skinning) via UniRig — pass a mesh file (.glb/.obj/.fbx/.vrm/.gltf/.dae). GPU-gated: Linux + CUDA GPU with 8 GB+ VRAM; refuses honestly with the measured numbers when the floor does not clear, and says when UniRig is not installed (/models unirig). Owner only.",
              "usage": "/unirig <mesh path-or-url> [out] [--seed N]",
              "example": "/unirig chair.glb",
              "related": "/trellis /blender /models"},
    "blender": {"what": "Steer the operator's live Blender session through the MCP for Blender server: status, scene summary, viewport screenshots, run Blender Python, import a GLB/FBX. Devon never starts Blender herself — start it with the MCP add-on running, then try again. Owner only.",
              "usage": "/blender status | scene [query] | look [mode] | code <bpy> | import <glb|fbx>",
              "example": "/blender status",
              "related": "/trellis /unirig /mcp"},
    "mocap": {"what": "Cross-engine motion-capture state — one shared store every engine reads and writes, with ownership, staleness flags and subscriber polls — plus the VTuber rig: load a rig, drive it from a BVH take or the live skeleton channel, render poses to PNG — plus the Xsens MVN wire: listen for MVN datagrams, send store frames as MVN pose packets, replay pcap captures, decode a capture without UDP — plus the Kinect record/playback: record a live Kinect into a .mkv file and read a recording back. Owner only.",
              "usage": "/mocap status | rig list | rig load [name] | rig status [name] | rig pose [name] [frame JSON] | rig render [name] | rig drive <bvh> [text] | rig export <bvh> [text] | mvn listen [name] [host] [port] | mvn send [name] [host] [port] | mvn replay <pcap> [name] | mvn stop [name] | mvn status [name] | mvn decode <pcap> | mvn names | kinect record <out.mkv> [frames N] [tag KEY=VALUE ...] | kinect playback <file.mkv> [info|read|imu|tag|attachment|tracks|data] [count N] | kinect status",
              "example": "/mocap rig list",
              "related": "/cloudcam /blender /unirig"},
    "cloudcam": {"what": "Streamed point clouds — a worker thread polls a frame source (ZeroMQ CloudCam wire, the mocap store's pointcloud channel, or a JSON/PLY file) into a ring buffer, and each tick stages the latest frame into position + colour texture buffers. Export the frame as PLY or render it as a PNG projection. Owner only.",
              "usage": "/cloudcam start [name] [source zmq|store|file|idle] | stop [name] | status [name] | list | tick [name] | export [name] | render [name]",
              "example": "/cloudcam start",
              "related": "/mocap /blender"},
    "live": {"what": "One live run of mocap + rig + cloudcam, through named states — idle → arming → live → paused → live → stopping → done. Every live tick runs capture → drive → render → publish: a BVH take steps into the store's skeleton channel, the rig drives the newest frame (holding the last pose when nothing new arrived), the posed frame renders, the cloudcam stages the latest point-cloud frame. (The `show` brain tool and `nm show` CLI drive the same shows.) Owner only.",
              "usage": "/live create [name] | list | status [name] | start [name] | pause [name] | resume [name] | stop [name] | tick [name] | run [name] [ticks] | events [name] | export [name] | load-take [name] <path> | attach-rig [show] <rig> | attach-cloudcam [show] <cam> | drop [name]",
              "example": "/live start",
              "related": "/mocap /cloudcam /blender"},
    "project": {"what": "Scene projects — one directory tying scenes, takes, rigs and assets together (StreamTwo UE project shape, pattern only): a sealed manifest (<name>.dvproject: modules, plugins, targets, the content index) plus Config/DefaultProject.ini plus Content/Scenes|Takes|Rigs|Assets. Scenes are validated by loading them, takes by parsing them, rigs by building their definitions — nothing is recorded on trust. A project can bind a show to its default take. (The `scene_project` brain tool and `nm sceneproject` CLI drive the same projects.) Owner only.",
              "usage": "/project create <name> [root] | list | status [name] | open <path> | import-uproject <path.uproject> [root] | validate [name] | add-scene <name> <path> | add-take <name> <path> | add-rig <name> <path> | add-asset <name> <path> | remove <kind> <entry> [name] | set-default <scene> [name] | open-scene <scene> [name] | take-path <take> [name] | export <out> [name] | bind-show [show] [name] | drop [name]",
              "example": "/project create zelda-stream",
              "related": "/mocap /live /blender"},
    "facemcap": {"what": "ARKit LiveLink CSV facial capture — a recording becomes a face take: per-frame rig blendshape weights and bone rotations, drivable through a rig session, attachable to a show, exportable as a face-take JSON or a driven BVH. A LiveLink CSV (SMPTE timecode, blendshape count, one float column per ARKit morph) plus a mapping (morph rename, bone rotations with axis/offset/scale) loads from a .morph_anim.json manifest, a face-take .json or a .csv. (The `facemcap` brain tool and `nm facemcap` CLI drive the same takes.) Owner only.",
              "usage": "/facemcap load <path> [name] | list | status [name] | drive <name> [rig] | frame <name> [n] | export <name> | render <name> [n] | attach <name> <show> | drop [name]",
              "example": "/facemcap load takes/smile.morph_anim.json",
              "related": "/mocap /live /cloudcam"},
    "facemesh": {"what": "MediaPipe Face Mesh capture — a camera recording becomes a face take: any webcam or phone camera, free, open, CPU. A video file runs through Face Landmarker; its 468 landmarks become the rig's 52 ARKit blendshape weights plus the head bone, and the frames land as a face take in the shared take registry, so /facemcap drive/render/export/attach work on it. (The `facemesh` brain tool and `nm facemesh` CLI drive the same takes.) Owner only.",
              "usage": "/facemesh capture <path> [name] | landmarks <path> [n] | status",
              "example": "/facemesh capture takes/smile.mp4",
              "related": "/facemcap /mocap /live"},
    "g2p": {"what": "Pronounce English words in Arpabet: tiered lexicon first (overrides, then a user CMUdict layer, then the bundled CMUdict core — echelon/arpabet.rs pattern, §3C.9 — every answer names the tier that gave it), then the learned grapheme-to-phoneme GRU (echelon/grapheme_to_phoneme.rs port, §3C.2 — the weights are the shipped model.npz), then letter-to-sound rules when the model cannot run. Every answer names its source (lexicon / learned / rules), so a dictionary pronunciation is never confused with a model prediction or a rule guess. (The `tonal_g2p` brain tool's arpabet action and `nm g2p` CLI drive the same rung.) Owner only.",
              "usage": "/g2p <word> [word ...] | status | tiers | load <cmudict file> | override <cmudict file>",
              "example": "/g2p blorp",
              "related": "/tts /sing /voice"},
    "sentence": {"what": "Sentence tokenization + segmentation for TTS input (echelon/sentence.rs pattern, §3C.11): the text is lexed into semantic tokens (words, numbers, currency, dates, times, URLs, hashtags, emoji) and split into sentences — abbreviations (Dr., e.g., U.S.A.), decimals and ordinals never end one, and a single-letter initial (J. Smith) is flagged ambiguous instead of silently guessed. The same engine the voice director, sentence-chunked TTS and the live-call publisher share, so what you see here is what Devon speaks. (The `nm sentence` CLI drives the same engine.) Owner only.",
              "usage": "/sentence <text> | tokens <text>",
              "example": "/sentence Dr. Smith went home. He left.",
              "related": "/g2p /tts /sing /voice"},
    "vtuber": {"what": "A VTuber show — a scripted character performance on a stage (AnimationTest UE5 VTuber show pattern, pattern only): a character (named expressions over the rig's 52 blendshapes + named gestures over its 60 bones) performs an act (timed beats: say a line, make an expression, strike a gesture, cut camera, load a take, load a face take) through a show's own phases, with audience cues landing at the next tick and a live MVN receiver attachable as the show's capture source (the recorded take holds while live is attached). (The `vtuber` brain tool and `nm vtuber` CLI drive the same performances.) Owner only.",
              "usage": "/vtuber character <path.json> [name] | act <path.vtact.json> [name] | perform <show> <act> <character> | cue <show> <kind> <value> [seconds] | live <show> <receiver> | live-detach <show> | status [show] | tick [show] | stop [show] | list | drop [show]",
              "example": "/vtuber perform demo opener devon",
              "related": "/mocap /live /facemcap /cloudcam"},
    "smarthome": {"what": "Smart home devices — WeMo (UPnP/SOAP + SSDP, wemo.rs port, pattern + protocol) and Z-Wave: discover devices on the network, read state, control on/off/toggle/brightness, and subscribe to state changes. Discovery and reads are open; control stays off per device until the owner enables it (/smarthome enable), and a relocated device (WeMo devices change ports) is re-found by SSDP — by serial, else by IP — and retried. (The `smarthome` brain tool and `nm smarthome` CLI drive the same devices.) Owner only.",
              "usage": "/smarthome discover | list | status <device> | on|off|toggle <device> | brightness <device> <0-100> | enable|disable <device> | gate | subscribe <device> | unsubscribe <sid> | subscriptions | events [sid] | health",
              "example": "/smarthome discover",
              "related": "/mocap /live"},
    "camwall": {"what": "IP cameras wall — constantly refreshing IP camera feeds (ip-security-camera-viewer port, MIT): a wall of cameras from a JSON config (full-url, or remote/local host + image path, optional MJPEG + basic auth), each with its own request queue and throttle, refreshed on a loop a slow camera never stalls; the wall exports as a page (multiview grid, click for singleview, right-click to pause). Fetches go only to the cameras in the owner's config — never to a URL typed in chat. An unreachable camera refuses by name (camera_unreachable), never a fake frame. (The `camwall` brain tool and `nm camwall` CLI drive the same walls.) Owner only.",
              "usage": "/camwall load [config] [rows N] [server local|remote] | list | status [wall] | start [wall] | stop [wall] | tick [wall] | pause|resume|focus <camera> [wall] | wall [wall] | server local|remote [wall] | rows <1-6> [wall] | snapshot <camera> <path> [wall] | export <dir> [wall] | serve <dir> | unserve <dir> | served",
              "example": "/camwall load",
              "related": "/mocap /live /cloudcam"},
    "env": {"what": "Environment variables — read-only inspection of what the process actually sees (easyenv.rs port, MIT): one variable, a prefix listing, a required-var check that fails by name, the mapped/direct/ignored NM_* counts, and what a .env file would load. Values for secret-named variables are always masked in chat — there is no reveal switch here; the terminal CLI (`nm env get --show`) is the only place a secret is ever shown. (The `nm env` CLI drives the same reads.) Owner only.",
            "usage": "/env get <NAME> | list [PREFIX] | check <NAME...> [--as bool|int|float|seconds|path] | status | dotenv [PATH]",
            "example": "/env status",
            "related": "/doctor /deploy"},
    "robot": {"what": "Robot daemon — drive a robot, map where it is, find it again (echelon/robot pattern, AGPL, pattern only): one named robot holds its pose, its motors and its occupancy-grid map. Differential-drive kinematics integrate the pose exactly; range scans carve free space and mark hits on a log-odds grid; a fresh scan re-finds the robot in its own map. Scans come from explicit ranges, a live cloudcam point-cloud session, or a depth row. With no hardware attached the daemon drives its own model and says so (backend: none, simulated: true) — a simulated drive is never a real one. (The `robot` brain tool and `nm robot` CLI drive the same robots.) Owner only.",
              "usage": "/robot list | create [name] | status [name] | drive <left> [right] [seconds] [name] | stop [name] | start [name] | tick [name] | scan <ranges-json> [name] | scan cloudcam [session] [name] | map [name] | localize <ranges-json> [name] | plan <steps-json> [name] | serve [name] | unserve [name] | served | blink [l1] [l2] [name] | battery [name] | attach loopback|serial <port> [name] | detach [name] | drop [name] | export <dir> [name]",
              "example": "/robot drive 100 100 2",
              "related": "/mocap /live /cloudcam /map"},
    "kinect": {"what": "Azure Kinect depth sensor — probe the SDK, count the devices, read calibration and capture real frames. A missing SDK or a missing device is a report, never a fake reading. (The `kinect` brain tool and `nm kinect` CLI drive the same probe; `nm mocap kinect` is the record/playback half.) Owner only.",
              "usage": "/kinect status | probe [frames N] | info | parity",
              "example": "/kinect probe frames 5",
              "related": "/mocap /robot /cloudcam"},
    "hardware": {"what": "The whole box Devon is running on — Kinect probe, robot daemons, serial ports and host, present vs missing in one call. A missing SDK, device or bus is a report with the install step named, never a fake reading. (The `hardware` brain tool and `nm hardware` CLI drive the same probe.) Owner only.",
              "usage": "/hardware status | probe [frames N] | kinect | robot",
              "example": "/hardware status",
              "related": "/kinect /robot /mocap"},
    "mesh": {"what": "Device mesh — phone/cloud node presence (ready → suspect → gone) and the durable leased task queue with heartbeats, retry policies and capability routing. Local database by default; NM_HUB_URL talks to a remote hub. (The `mesh` brain tool and `nm mesh` CLI drive the same mesh.) Owner only.",
              "usage": "/mesh nodes | register [name] | heartbeat <node-id> | dispatch <type> [target] [-- <json-payload>] | poll <node-id> | pending [node] | prune | stats",
              "example": "/mesh nodes",
              "related": "/hubserver /control"},
    "hubserver": {"what": "Devon's device hub server — mesh + sync over one stdlib HTTP listener (bearer auth, long-poll, /health /ready /metrics). NOT the MediaHub: /hub and `nm hub` are the media surface, this one is the device rendezvous point. Limits are configurable (NM_HUB_MAX_BODY_BYTES / NM_HUB_PULL_MAX_LIMIT / NM_HUB_MAX_WAIT_SECONDS, 0 = unlimited for the first two). (The `hub_server` brain tool and `nm hubserver` CLI drive the same hub.) Owner only.",
              "usage": "/hubserver status | config | serve [host] [port] | stop",
              "example": "/hubserver status",
              "related": "/mesh /control"},
    "native": {"what": "Native C++ accelerators (vecsim top-k, mlptrain, bpe, memextract) with their pure-Python fallback — a missing build is silent degradation, never a failure; status names exactly which kernels fell back. (The `native` brain tool and `nm native` CLI drive the same kernels.) Owner only.",
              "usage": "/native status | build | benchmark",
              "example": "/native status",
              "related": "/doctor /models"},
    "offline": {"what": "Offline fallback — persisted action queue, FIFO sync with conflict flagging (never clobbers), degraded-capability matrix. Inert while online by design; status reads the durable state and says plainly it cannot see live connectivity from a durable read. (The `offline` brain tool and `nm offline` CLI drive the same state.) Owner only.",
              "usage": "/offline status | queue | matrix | sync",
              "example": "/offline status",
              "related": "/doctor"},
    "devonos": {"what": "Devon's own OS control plane — the L6 kernel supervising this process: lifecycle, service registry, health monitor, snapshots, resources. Reads the live kernel attached at boot, never a fresh unstarted one pretending to be live. (The `devon_os` brain tool and `nm os` CLI drive the same kernel.) Owner only.",
              "usage": "/devonos status | services | health | snapshots | snapshot [label] | resources",
              "example": "/devonos status",
              "related": "/doctor /update"},
    "host": {"what": "The host machine itself, reached directly — not Devon's own in-process services (those are /devonos) and not the desktop bridge (that is /computer): running processes (find the PID before killing it), host OS services (systemd / Windows SCM / launchd), clipboard read/write, OS notifications, speaker volume, display brightness, display info, system-settings shortcuts, live camera frame capture and mic recording. Every capability reports available/unavailable with the reason — nothing is faked. (The `host_access` brain tool and `nm host` CLI drive the same host.) Owner only.",
             "usage": "/host | /host processes [name] | /host services [name] | /host service <start|stop|restart|status> <name> | /host clipboard [read|write <text>] | /host notify <title> [body] | /host volume [get|set <0-100>|mute|unmute] | /host brightness [get|set <0-100>] | /host display | /host settings [panel] | /host camera | /host mic [seconds]",
             "example": "/host processes python",
             "related": "/devonos /computer /doctor"},
    "powerplan": {"what": "Battery/thermal-aware scheduling — the power monitor's degradation ladder and the power-aware scheduler (light/medium/heavy classes, tier shedding, subsystem budgets, durable deferral, energy ledger). Heavy work genuinely waits for good power; the 5-minute power tick names what is waiting and why. (The `power` brain tool and `nm power scheduler` CLI drive the same scheduler; `/power` itself is the owner-seal power mode.) Owner only.",
              "usage": "/powerplan status | scheduler | enqueue <type> [class] [tier] | deferred [class] | ledger | tick",
              "example": "/powerplan scheduler",
              "related": "/doctor"},
    "sysprofile": {"what": "Live system profile — what Devon sees when she looks at the machine she runs on: detected kind vs config pin, OS/distro, CPU model/vendor/flags, RAM, disks + SMART, host uptime, hostname + interfaces + public IP + DNS resolvers, battery/thermal/degradation, GPU, antivirus. Gaps are named honestly, never faked. (The `system_profile` brain tool and `nm sysprofile` CLI drive the same profile.) Owner only.",
              "usage": "/sysprofile [show] | line | refresh | gaps | live",
              "example": "/sysprofile",
              "related": "/doctor /powerplan"},
    "shorts": {"what": "Devon's short-form content empire: niche → script → voiceover → AI visuals → beat-synced edit → captions → publish.",
              "usage": "/shorts make <niche> \"<topic>\" [--now] | /shorts niches | /shorts status | /shorts calendar | /shorts ledger",
              "example": "/shorts make motivation \"discipline beats motivation\" --now",
              "related": "/imggen /say"},
    "animato": {"what": "Animato Studio: one persistent project per video series — spark an idea in, get a finished video out, posted to YouTube or handed back as the file.",
              "usage": "/animato new <name> | /animato spark \"<idea>\" [--project NAME] [--publish youtube] | /animato list | /animato show <project> | /animato queue <project> \"<topic>\" | /animato post <project> <episode> | /animato export <project> <episode> | /animato status | /animato autopost start|stop|status|run [--project NAME] [--force]",
              "example": "/animato spark \"why the moon looks bigger on the horizon\" --publish youtube",
              "related": "/shorts /video /director"},
    "clip": {"what": "TrendClip: take a trending video, transcribe it locally, score its moments (deterministic formula + the brain) and cut a vertical 1080x1920 clip with word captions — manual publish only.",
              "usage": "/clip <url> [--strategy gaming|conversation|educational|comedy|craft] [--no-brain] | /clip render <job> <pick> [--layout balanced|punch|clean] | /clip status [job] | /clip queue <job> [platforms]",
              "example": "/clip https://www.youtube.com/watch?v=... --strategy gaming",
              "related": "/trend /shorts /trendops"},
    "trend": {"what": "What's hot right now: trending YouTube videos for any topic, ranked by views-per-hour and a deterministic relevance/freshness score.",
              "usage": "/trend <query> [--limit N]",
              "example": "/trend GTA 6 gameplay",
              "related": "/clip /shorts"},
    "trendops": {"what": "Trend-driven video editing: catch a trending clip and cut footage to its format — velocity ramps, beat-synced cuts, meme caption.",
              "usage": "/trendops formats | /trendops apply <format> <footage> [--music <audio>] [--caption \"text\"] | /trendops capture <url> | /trendops propose",
              "example": "/trendops apply roadster clips/game.mp4 --caption \"Me and bro in 2030\"",
              "related": "/shorts /download"},
    "lens": {"what": "reverse image search.",
             "usage": "/lens <path-or-url>", "example": "/lens /sdcard/pic.jpg",
             "related": "/image"},
    "devon": {"what": "the autonomous dev & investigation agent: he plans the tools himself, runs them, digests, replies — for anything you say.",
              "usage": "/devon [free text]",
              "example": "/devon check if the brain replied to the last messages",
              "related": "/swarm /code /task"},
    "general": {"what": "the general agent — same Agent shape as the fixed specialists, not scoped to one job, directed by the brain: any goal, full tool harness inline or a durable mission for long work, graded by living-learning.",
              "usage": "/general [goal] · /general mission <goal> · /general status",
              "example": "/general research the best free VPS and set up a watch on it",
              "related": "/devon /mission /swarm"},
    "think": {"what": "explicit multi-step reasoning with the full trace shown.",
              "usage": "/think <question> [strategy]",
              "example": "/think why is the loop idle auto",
              "related": "/benchmark"},
    "benchmark": {"what": "how sharp the system is right now — runs one quick task "
                         "per dimension and scores 0-1. Dimensions: reasoning, "
                         "planning, tool_use, self_correction (default: all four).",
                  "usage": "/benchmark [reasoning|planning|tool_use|self_correction]",
                  "example": "/benchmark planning",
                  "related": "/evolve"},
    "help": {"what": "this help — the full catalog, the detail page for one command, or a search by what you want to do: /help save a song to my list finds the command even when you don't know its name. /help gaps (owner) shows searches that found nothing.",
             "usage": "/help [command | words…]", "example": "/help save a song to my list",
             "related": "/list /menu /pack"},
    "mylist": {"what": "your personal song list — per user, unlimited, yours even when you save from a group chat. Reply /save to any song message to add it (you hear a preview first), then /mylist shows it, /mylist shuffle plays it in a real no-repeat shuffle, /mylist similar <n> plays more like a track, /mylist remove <n> drops one.",
               "usage": "/mylist [shuffle|play|preview <n>|similar <n>|remove <n>]", "example": "/mylist shuffle",
               "related": "/save /play /music"},
    "save": {"what": "save a song to your personal list: reply /save to any song message and it lands on your /mylist (preview first, unless you add 'now'). Personal, not the group's — the list follows you across chats.",
             "usage": "/save [now] (as a reply to a song message)", "example": "/save",
             "related": "/mylist /play"},
    "list": {"what": "every command you can run from chat, cleanly categorized — this catalog. An optional group name filters it (status, search, building, memory, voice, tools, platform).",
             "usage": "/list [group]", "example": "/list building",
             "related": "/help /commands /menu — nm commands on the console"},
    "commands": {"what": "alias of /list — every executable command, categorized.",
                 "usage": "/commands [group]", "example": "/commands building",
                 "related": "/list /menu"},
    "menu": {"what": "alias of /list — every executable command, categorized.",
             "usage": "/menu [group]", "example": "/menu tools",
             "related": "/list /commands"},
    # wave 72 systems
    "music": {"what": "MusicCreator: composes a REAL song from a topic — "
                      "style-aware lyrics, section structure, chord "
                      "progression, melody description, and a playable .mid "
                      "file (real MIDI, opens in any player).",
              "usage": "/music <topic> [style] [vocals|novocals]  |  /music styles  |  /music song [slug]  |  /music bed <topic> [style]  |  /music full <topic> [style] [voice]  |  /music voices",
              "example": "/music the first rain in lagos lofi",
              "related": "/play (queue the midi or audio) · nm music on the console"},
    "distribute": {"what": "music distribution pipeline: generate → master → "
                           "distribute as one flow. Phase 1 — Devon prepares "
                           "everything (metadata, royalty splits, AI "
                           "disclosure, cover spec, submission checklist); "
                           "the human clicks submit on the distributor. "
                           "Splits are MANDATORY (must sum to 100); AI "
                           "disclosure is always included; never auto-uploads.",
                   "usage": "/distribute [song.wav]  |  /distribute legal",
                   "example": "/distribute ~/music/lagos-nights.wav",
                   "related": "/music full (render the song) · /distribute legal (legal weather)"},
    "play": {"what": "media player: durable queue + transport for audio. "
                     "Uses mpv when installed (full transport, auto-advance, "
                     "survives restarts); otherwise the queue is kept and it "
                     "tells you what to install. In chat, tracks download "
                     "and send as files. Vague queries get a pick-list — "
                     "tap a number (Telegram) or reply with it (WhatsApp). "
                     "Ask for a version — /play <song> reverb | nightcore | "
                     "slowed | sped up | slowed + reverb | daycore | "
                     "vaporwave | echo | bass boost | 8D — and she pulls "
                     "that version from the source, or renders it onto "
                     "the track herself with the DSP chain (renders are "
                     "cached, so the second ask is instant). "
                     "Every delivered song carries version buttons — "
                     "Reverb, Nightcore, Slowed, Sped up — tap one and "
                     "she fetches or renders that version. /play R "
                     "<song> sends the original plus its reverb, "
                     "nightcore and slowed versions, all to the chat. "
                     "Lyrics: /play lyrics <song> fetches the lyrics, "
                     "or /play lyrics <song> in <language> has Devon "
                     "write original lyrics in that language when no "
                     "source has the song (labelled as written, never "
                     "the artist's own). The 🎬 Lyric video button "
                     "renders a lyric video (standard 720p, or hd) "
                     "through the production-team pipeline.",
              "usage": "/play <song title> | /play <title> by <artist> | /play <url> | /play <song> reverb | nightcore | slowed | sped up | slowed + reverb | daycore | vaporwave | echo | bass boost | 8D | /play R <song> | /play pick <token> <n> | /play lyrics <song> [in <language>] | /play video <token> | status | queue | pause | resume | stop | next | prev | seek <s> | volume <n> | remove <n> | clear | /play stations [place] | /play stations search <words> | genre <genre> | top | genres | places | near <lat> <lon> [km] | /play station <name> — live broadcast radio by place/genre/name, health labelled, stream link on every row",
              "example": "/play stations lagos",
              "related": "/music (make the thing to play) · nm play on the console"},
    "anime": {"what": "anime lookup: the record for a title — format, status, score (AniList, cross-checked against MyAnimeList), episodes, studio, genres, cover art — from the AniList record with Jikan/MyAnimeList as the second seed. Nothing is invented: a title that isn't found says so, naming the sources tried.",
              "usage": "/anime <title> | /anime open <n>",
              "example": "/anime frieren",
              "related": "/manga · /nextep · /recommend · /favorite"},
    "manga": {"what": "manga lookup: the record for a title — status, score, chapters, author, genres, cover art. AniList first, MyAnimeList as the second seed.",
              "usage": "/manga <title> | /manga open <n>",
              "example": "/manga berserk",
              "related": "/anime · /topmanga · /favorite"},
    "anichar": {"what": "anime character lookup (the FEI menu's “character” — Devon's /character is her story cast, so this one is named for anime): who they are, where they're from, their picture. AniList records.",
              "usage": "/anichar <name> | /anichar open <n>",
              "example": "/anichar frieren",
              "related": "/animechars · /topchars · /randomchar"},
    "charpic": {"what": "a random character picture from her unified picture pool — anime sources first (waifu.pics / nekos.best / nekosapi), with real photography and her own studio in the rotation — sent as a photo, or as an animation when the draw is animated.",
              "usage": "/charpic",
              "example": "/charpic",
              "related": "/waifu · /neko · /kitsune · /husbando"},
    "staff": {"what": "staff lookup: voice actors, directors, writers — their work, the characters they voice, the shows they're known for. AniList records.",
              "usage": "/staff <name> | /staff open <n>",
              "example": "/staff atsumi tanezaki",
              "related": "/anichar · /studio"},
    "studio": {"what": "studio lookup: the studio's record plus its best-known works with scores. AniList records.",
              "usage": "/studio <name> | /studio open <n>",
              "example": "/studio kyoto animation",
              "related": "/anime · /staff"},
    "episodes": {"what": "a title's episodes: the count, the streaming episode list on the record, and the MyAnimeList episode guide (titles + air dates) where filed.",
              "usage": "/episodes <title>",
              "example": "/episodes one piece",
              "related": "/anime · /nextep · /anischedule"},
    "animechars": {"what": "a title's cast: main and supporting characters from the record, with their roles.",
              "usage": "/animechars <title>",
              "example": "/animechars jujutsu kaisen",
              "related": "/anichar · /anime"},
    "trailer": {"what": "a title's trailer from its own record, watchable here through the media organ's /video route.",
              "usage": "/trailer <title>",
              "example": "/trailer chainsaw man",
              "related": "/video · /anime · /streaming"},
    "streaming": {"what": "watch links on a title record, plus film/show discovery: trending, search, details, episodes, sources, similar over TVMaze + Internet Archive with provenance.",
              "usage": "/streaming <title> | trending | search <words> | episodes <id> [season] | status",
              "example": "/streaming trending",
              "related": "/anime · /trailer"},
    "animereview": {"what": "scores and community reviews for a title (the FEI menu's “review” — Devon's /review is the representation review): AniList score, the cross-checked MAL score, and the top written community reviews, attributed.",
              "usage": "/animereview <title>",
              "example": "/animereview fullmetal alchemist brotherhood",
              "related": "/anime · /recommend"},
    "genres": {"what": "the full genre list on file at AniList — the vocabulary /genre browses.",
              "usage": "/genres",
              "example": "/genres",
              "related": "/genre"},
    "genre": {"what": "the top anime in one genre, ranked by the source's own scores, openable by number.",
              "usage": "/genre <name>",
              "example": "/genre mecha",
              "related": "/genres · /topanime"},
    "topanime": {"what": "the highest-scored anime of all time on AniList, openable by number.",
              "usage": "/topanime",
              "example": "/topanime",
              "related": "/topmanga · /popular · /trending"},
    "topmanga": {"what": "the highest-scored manga of all time on AniList, openable by number.",
              "usage": "/topmanga",
              "example": "/topmanga",
              "related": "/topanime · /manga"},
    "popular": {"what": "the most popular anime right now (or manga with /popular manga), by AniList's popularity field.",
              "usage": "/popular [manga]",
              "example": "/popular",
              "related": "/trending · /topanime"},
    "trending": {"what": "what's trending right now on AniList (or manga with /trending manga).",
              "usage": "/trending [manga]",
              "example": "/trending",
              "related": "/popular · /airing"},
    "airing": {"what": "anime airing this season, biggest first, each with its next-episode countdown where the schedule is published.",
              "usage": "/airing",
              "example": "/airing",
              "related": "/anischedule · /nextep · /upcoming"},
    "upcoming": {"what": "announced anime that isn't out yet, most anticipated first.",
              "usage": "/upcoming",
              "example": "/upcoming",
              "related": "/airing · /season"},
    "season": {"what": "one season's anime (winter/spring/summer/fall + year), biggest first. Bare /season shows the current season.",
              "usage": "/season [season] [year]",
              "example": "/season fall 2025",
              "related": "/airing · /upcoming"},
    "topchars": {"what": "the most-loved anime characters on AniList, ranked by favourites, openable by number.",
              "usage": "/topchars",
              "example": "/topchars",
              "related": "/anichar · /randomchar"},
    "anischedule": {"what": "the week's airing grid (the FEI menu's “schedule” — Devon's /schedule is her cron surface): every episode airing in the next 7 days, grouped by day, times read in WAT (UTC+1).",
              "usage": "/anischedule",
              "example": "/anischedule",
              "related": "/airing · /nextep"},
    "nextep": {"what": "when a title's next episode airs: the date and time in WAT plus a live countdown, computed from the record's airing schedule. A finished show says so; an unpublished schedule says so.",
              "usage": "/nextep <title>",
              "example": "/nextep one piece",
              "related": "/anischedule · /airing · /episodes"},
    "recommend": {"what": "more like a title you name: the recommendations filed on its AniList record (or, when none are filed, the top of its first genre — labelled as such). Real records only, openable by number.",
              "usage": "/recommend <title>",
              "example": "/recommend cowboy bebop",
              "related": "/anime · /animereview"},
    "randomanime": {"what": "a random anime record from the whole AniList catalogue — the full card, cover included.",
              "usage": "/randomanime",
              "example": "/randomanime",
              "related": "/randommanga · /randomchar"},
    "randommanga": {"what": "a random manga record from the whole AniList catalogue.",
              "usage": "/randommanga",
              "example": "/randommanga",
              "related": "/randomanime · /manga"},
    "randomchar": {"what": "a random character record from AniList — who they are and where they're from.",
              "usage": "/randomchar",
              "example": "/randomchar",
              "related": "/anichar · /topchars"},
    "animequote": {"what": "an anime quote with its attribution (character + show), via animechan. Name a title to draw from that show's filed quotes.",
              "usage": "/animequote [title]",
              "example": "/animequote naruto",
              "related": "/anime"},
    "favorite": {"what": "YOUR anime favorites — Devon's own per-person list in her store (not an AniList/MAL account action). Add resolves the title against the real records first; only real records can be saved. Only you ever see your list.",
              "usage": "/favorite | /favorite add <title> | /favorite remove <n|title> | /favorite open <n>",
              "example": "/favorite add frieren",
              "related": "/anime · /manga"},
    "whatanime": {"what": "reverse identification: reply to an anime screenshot/frame (or paste an image URL) and get the anime, the episode and the timestamp in it, via trace.moe. Matches under the confidence floor are reported as no-match, never dressed up as answers.",
              "usage": "/whatanime (as a reply to a picture) | /whatanime <image url>",
              "example": "/whatanime",
              "related": "/anime · /lens"},
    "waifu": {"what": "a waifu picture from her unified picture pool — anime sources first (waifu.pics, nekos.best, nekosapi), with real photography and her own studio in the rotation — sent as a photo, or as an animation when the draw is animated.",
              "usage": "/waifu",
              "example": "/waifu",
              "related": "/charpic · /neko · /husbando"},
    "neko": {"what": "a neko picture from her unified picture pool — anime sources first, with real cats (stills and GIFs) and her own studio in the rotation — sent as a photo, or as an animation when the draw is animated.",
              "usage": "/neko",
              "example": "/neko",
              "related": "/charpic · /waifu · /kitsune"},
    "kitsune": {"what": "a kitsune picture from her unified picture pool — nekos.best's anime foxes first, with real fox photographs and her own studio in the rotation — sent as a photo, or as an animation when the draw is animated.",
              "usage": "/kitsune",
              "example": "/kitsune",
              "related": "/neko · /charpic"},
    "husbando": {"what": "a husbando picture from her unified picture pool — anime sources first (nekos.best), with real photography and her own studio in the rotation — sent as a photo, or as an animation when the draw is animated.",
              "usage": "/husbando",
              "example": "/husbando",
              "related": "/waifu · /charpic"},
    "download": {"what": "any-URL media downloader: paste a link, get the file — "
                         "video, audio-only, GIF or photo, at the quality named. "
                         "YouTube, TikTok, Instagram, X/Twitter, SoundCloud, "
                         "direct mp3/mp4 links — yt-dlp handles 1000+ sites, "
                         "with proxy and browser fallback stages. Spotify links "
                         "identify-and-match (full track from a real source); "
                         "TikTok/Instagram links take their dedicated routes. "
                         "The file is sent to this chat. Saying “download <link>” "
                         "or pasting a video link on its own does the same.",
                 "usage": "/download <url> [video|audio|image|gif] [best|1080p|720p|480p|360p]",
                 "example": "/download https://youtube.com/watch?v=... gif 720p",
                 "related": "/play (play + queue audio) · /video download (video search download) · /tiktok · /instagram · /spotify · /aio"},
    "tiktok": {"what": "TikTok downloader: paste a TikTok link (share links "
                       "included), get the video file. Fetches the "
                       "no-watermark rendition when a route genuinely "
                       "provides one and says so; when the watermarked "
                       "rendition is all a route has, the reply says that "
                       "instead — the label is never upgraded.",
               "usage": "/tiktok <url> [audio]",
               "example": "/tiktok https://vm.tiktok.com/ZMhAbCdEf/",
               "related": "/download (any link) · /aio (any supported link)"},
    "ttdl": {"what": "alias of /tiktok — TikTok downloader.",
             "usage": "/ttdl <url> [audio]",
             "example": "/ttdl https://www.tiktok.com/@user/video/1234567890",
             "related": "/tiktok · /download"},
    "instagram": {"what": "Instagram downloader: public reels and posts "
                          "come down as files. Private, story and "
                          "age-gated posts hit Instagram's login wall — the "
                          "reply names the wall; Devon holds no Instagram "
                          "login for downloads and invents none.",
                  "usage": "/instagram <url>",
                  "example": "/instagram https://www.instagram.com/reel/AbCdEfGh/",
                  "related": "/download (any link) · /aio (any supported link)"},
    "spotify": {"what": "Spotify identify-and-match: a Spotify link names "
                        "the track/album/playlist (from Spotify's public "
                        "pages — Spotify's own audio is DRM 30s previews, "
                        "never sent), then the FULL track is fetched "
                        "through the /play source ladder and labeled by "
                        "its real source ('matched via YouTube'). "
                        "Playlists/albums resolve track by track (cap 10) "
                        "with a matched/failed summary.",
                "usage": "/spotify <url>",
                "example": "/spotify https://open.spotify.com/track/0TnOYISbd1XYRBk9myaseg",
                "related": "/play (the ladder it matches through) · /download (routes Spotify links here)"},
    "aio": {"what": "all-in-one downloader: paste any supported link — "
                    "TikTok, Instagram, Spotify, YouTube, SoundCloud, "
                    "X/Twitter, Facebook, Vimeo, Dailymotion, Twitch, "
                    "Reddit, Audiomack, Bandcamp, or a direct media file — "
                    "and it routes to the right fetch, the same routes "
                    "/download uses. A site no route reaches gets an "
                    "honest refusal up front.",
            "usage": "/aio <url> [audio]",
            "example": "/aio https://www.tiktok.com/@user/video/1234567890",
            "related": "/download (the universal surface) · /tiktok · /instagram · /spotify"},
    "video": {"what": "VideoFinder: finds videos across the open web — "
                      "multi-engine search, ranked by video-URL confidence + "
                      "relevance, enriched with oEmbed (author/thumbnail) and "
                      "yt-dlp metadata (duration). Downloads real files. "
                      "The watch subverb truly watches one: sampled frames "
                      "described by the vision model + the audio track "
                      "transcribed, answered from both (owner-only). "
                      "The brief subverb turns a long video into a "
                      "sectioned brief — timestamped sections, TLDR, deep "
                      "links, transcript source named (owner-only). "
                      "The explain subverb renders a Manim-class "
                      "explainer preset (equation-walkthrough, "
                      "diagram-build, code-trace, chart-build) as a "
                      "narrated code video — no model.",
              "usage": "/video <query> [platform] | /video download <url> [audio] | /video platforms | /video watch <url|path> [question] | /video brief <url|path> [--abstractive] | /video brief list | /video brief show <id> | /video explain <preset> <content> [--values \"a|b\"] [--seconds N] [--silent]",
              "example": "/video lofi beats for studying youtube",
              "related": "/searchdeep · nm video on the console"},
    "map-route": {"what": "Code-video route scene: a route draws itself — "
                         "stops become nodes, legs become edges, each "
                         "revealed in turn. Deterministic seek(t) frames, "
                         "no video model (videogen code backend).",
                  "usage": "/map-route <A> to <B> [via <C>…] | /map-route <A>, <B>, <C> [--seconds N] [--html]",
                  "example": "/map-route Lagos to Abuja",
                  "related": "/headline · /teardown · /video gen"},
    "headline": {"what": "Code-video headline scene: a newspaper push-in — "
                        "the headline line is boxed and highlighted, "
                        "sub-lines follow. Deterministic seek(t) frames, "
                        "no video model (videogen code backend).",
                 "usage": "/headline <text> [--lines \"a|b\"] [--seconds N] [--html]",
                 "example": "/headline Devon renders video from code",
                 "related": "/map-route · /teardown · /video gen"},
    "teardown": {"what": "Code-video teardown scene: an exploded parts "
                        "diagram — numbered parts appear in assembly order. "
                        "Deterministic seek(t) frames, no video model "
                        "(videogen code backend).",
                 "usage": "/teardown <thing> : <part>, <part>… [--seconds N] [--html]",
                 "example": "/teardown keyboard : keycap, switch, plate, case",
                 "related": "/map-route · /headline · /video gen"},
    "movie": {"what": "HTML movie scene: SVG characters act out a script "
                    "on drawn sets — expressions, poses, a speaking mouth, "
                    "camera moves, scene changes. No video model: the "
                    "movie is HTML/SVG/CSS plus the narration voice "
                    "(videogen code backend).",
            "usage": "/movie <title>: Name: <line> | Name: <line> … [--silent]",
            "example": "/movie The first scene: Ana: We made a movie out of code. | Ben: No camera, no model — just a page.",
            "related": "/map-route · /headline · /teardown · /video gen"},
    "videocall": {"what": "LiveKit video call: Devon joins a room as a "
                         "second participant and publishes a real video "
                         "track — a live title card, a still image, or "
                         "her own motion-studio scene rendered frame by "
                         "frame — while watching the room's video and "
                         "saving one snapshot PNG per publisher per "
                         "second. /videocall snapshot sends the latest "
                         "frame she has seen. Needs a LiveKit server "
                         "(LIVEKIT_URL plus LIVEKIT_TOKEN or "
                         "LIVEKIT_API_KEY + LIVEKIT_API_SECRET) and the "
                         "livekit SDK. Owner-only.",
                  "usage": "/videocall <room> [--source title|image|scene] [--image PATH] [--seconds N] | /videocall status | /videocall stop | /videocall snapshot [identity]",
                  "example": "/videocall studio --source scene",
                  "related": "/video watch · /video gen · nm voice live video"},
    "breach": {"what": "Breach exposure: has this email or password "
                      "appeared in a known breach? An email/domain check "
                      "goes to the official HaveIBeenPwned v3 API "
                      "(key-gated, NM_OSINT_HIBP_KEY) and names every "
                      "breach with its date and the data classes it "
                      "exposed. A password check uses Pwned Passwords "
                      "k-anonymity — only the first 5 characters of the "
                      "password's SHA-1 ever leave this box. The watch "
                      "keeps the owner's own addresses and pages him "
                      "when a new breach names one. Owner-only, asked "
                      "in his DM and answered there.",
               "usage": "/breach <email|domain> | /breach password <password> | /breach watch add <email> | remove <email> | list | status | check",
               "example": "/breach ada@example.com",
               "related": "/lookup · /investigate · nm breach"},
    "director": {"what": "Devon directs: professional script coverage, "
                      "scene/shot breakdown, lighting + camera design "
                      "per shot (primitives composed by style packs — "
                      "the engine bakes no look), generation through "
                      "the videogen registry, and a frame/Seer QA loop "
                      "with one flagged regeneration per failed shot.",
              "usage": "/director cover <script> | plan <script> [--style PACK] | shoot <production-id> | regen <prod-id> <shot-id> | show [prod-id]",
              "example": "/director plan the-letter.txt --style noir",
              "related": "/vidprompt · /video gen (single clips) · nm director on the console"},
    "vidprompt": {"what": "video prompt craft in the director department: state a duration (default 10s, single-take cap 30s) and an idea, get a six-part prompt — subject, scene, action/timeline beats, camera, light/style, continuity with the shared negative pack. Longer than 30s splits into stitched segments each anchored on the previous segment's last frame. After generating, /vidprompt check <clip> [10s] samples frames through the same extractor director QA uses and probes the real duration with ffprobe; missing clip/frames/ffprobe is reported unavailable, never a fabricated pass, and no face-lock is promised — identity is requested in words and verified in frames. Owner-only.",
              "usage": "/vidprompt [15s] <idea>  ·  /vidprompt check <clip path> [10s]",
              "example": "/vidprompt 15s a dancer in neon Lagos rain, tracking shot   ·   /vidprompt check ~/clips/dance.mp4 15s",
              "related": "/director /video /caption"},
    "promptgallery": {"what": "consult-only visual prompt gallery in the director department: /promptgallery <topic or words> searches the public gallery dataset on demand (bounded fetch, never cloned or installed, README never loaded into context) and returns the top matching image/video prompt templates with the adaptation slots to make them yours; sponsor and account-sale funnel links are stripped by design, provenance is labelled third-party with unclear licensing, and when the gallery cannot be reached Devon answers with her own native starter templates for the nine topic doors (retro, ancient, pov, cinematic, dance, documentary, fashion, selfie, transition) and says so plainly. Owner-only.",
             "usage": "/promptgallery [topic|words]",
             "example": "/promptgallery cinematic rain   ·   /promptgallery dance",
             "related": "/vidprompt /director /video"},
    "fakecall": {"what": "fake video call, the self-chat workflow: send the video you want used to your personal self-chat (\"Message yourself\"), then reply directly to that video with /fakecall — Devon stores the clip (persisted) and arms it; while ON, incoming WhatsApp VIDEO calls are auto-answered with that clip looping as your camera feed instead of anticall-rejected, exactly once per call. /fakecall on|off|status arms/disarms/reports; Playback modes: speed 0.25-2.0 slow/fast play; mode once plays to the exact end then ends the call, duration caps any mode with a timed hangup; talkthrough Devon manipulates the video (lip-sync/expression/head warp) and talks through it with her voice replacing clip audio; loop is default. avatar/loop/generated/screen still render synthetic-source plans. Setting the clip is self-chat only — a video quoted in a group or DM is never harvested. Until baileys-voip/meowcaller is installed in a bridge (NM_BRIDGE_VOIP) the answer cannot land and falls back to anticall, said plainly instead of faking a call. Owner-only.",
             "usage": "/fakecall (reply to a video in self-chat)  ·  /fakecall on|off|status  ·  /fakecall speed 0.5  ·  /fakecall mode loop|once|talkthrough  ·  /fakecall duration 45s|off  ·  /fakecall [avatar|loop <clip>|generated|screen]",
             "example": "reply to your video in self-chat: /fakecall   ·   /fakecall speed 0.5   ·   /fakecall mode once   ·   /fakecall talkthrough",
             "related": "/calldesk /anticall /vidprompt /videocall"},
    "caption": {"what": "Burn AI subtitles into a video: faster-whisper transcription → styled captions → FFmpeg burn-in.",
              "usage": "/caption [style] — attach a video or pass a path",
              "example": "/caption karaoke",
              "related": "/video"},
    "vision": {"what": "Devon's eyes: describe, read-text, document (picture → editable document file), locate, compare, analyze (native), info.",
              "usage": "/vision [subcommand] <image> [args] — attach an image or pass a path/URL "
                       "(describe, read-text, document, locate, compare, analyze, faces, qr, layout, "
                       "hash, exif, colors, info)",
              "example": "/vision document shot.png word",
              "related": "/look /lens"},
    "exec": {"what": "Execution system: runs code in the sandbox with "
                     "structured results (stdout, stderr, exit code, wall "
                     "time, timeout flag, files written). Languages: python, "
                     "javascript, bash, ruby, perl, php, lua, tcl, awk, "
                     "julia, deno, bun, c, cpp, rust, go — whichever is "
                     "installed. Network off by default.",
              "usage": "/exec <code> [lang] | /exec languages",
              "example": "/exec print(sum(range(10))) python",
              "related": "/code (draft→run→fix agent) · nm exec on the console"},
    "zip": {"what": "Archive system: identifies archives by magic bytes "
                    "(a renamed file still works), lists/creates/extracts "
                    "zip, tar, tar.gz, tar.bz2, tar.xz, gz, bz2, xz (7z/rar "
                    "when the tools are installed). Extraction is "
                    "traversal-safe — .. escapes are skipped and reported.",
              "usage": "/zip <paths…> --dest x.zip | /zip list|info|extract <archive> | /zip digest <archive> | /zip compress <file> [fmt]",
              "example": "/zip workspace/a.txt workspace/b.txt --dest bundle.zip",
              "related": "nm zip on the console · /zip digest curates the docs into memory"},
    "apps": {"what": "Builder system: scaffolds complete RUNNABLE apps "
                     "(static site, Flask, FastAPI, Express, React+Vite, "
                     "Python CLI) in workspace/apps/ — real routes, state, "
                     "CSS, manifest, and post-build validation "
                     "(py_compile / node --check / JSON).",
              "usage": "/apps build <name> --stack <stack> | /apps serve <name> [--port N] | /apps stop <name> | /apps served | /apps [list|stacks|info <name>]",
              "example": "/apps build mytodo --stack fastapi  then  /apps serve mytodo",
              "related": "/code · nm apps on the console"},
    "build": {"what": "The scaffold-template pipeline (the other half of builders — /apps is the ten-stack generator): render a template project (webapp, bot, cli_tool, rest_api, telegram_bot, dashboard) into <home>/builds/<name>. Kinds lists the templates; describe shows one template's files and variables; scaffold renders it; verify runs the full lifecycle — install, tests, serve+smoke, export — and reports the build report, OK or BROKEN with the failing step named. Verify takes minutes on a first run and says so. Sending the finished zip to a chat is nm build deliver (it needs a gateway); the local archive path is always reported, so nothing is lost.",
              "usage": "/build [kinds] | describe <kind> | scaffold <kind> <name> | verify <kind> <name>",
              "example": "/build scaffold webapp myapp",
              "related": "/apps /code"},
    "hub": {"what": "MediaHub: the one-call media orchestrator. song = compose a "
                    "real song then queue+play its MIDI; video = find → download → "
                    "queue → play; podcast = find → download audio → transcribe (STT "
                    "when a backend is configured) → extractive/model summary → "
                    "titled chapters, transcript saved under podcasts/.",
            "usage": "/hub song <topic…> [style] | /hub video <query…> [platform] | /hub podcast <query…> | /hub status",
            "example": "/hub song the first rain in lagos lofi",
            "related": "/podcast (shortcut) · /music · /play · /video · nm hub on the console"},
    "podcast": {"what": "The podcast pipeline, one call: find a video/podcast for "
                        "the query, download the audio, transcribe it (OpenAI-"
                        "compatible STT or whisper.cpp when available), summarize, "
                        "split into titled chapters, and save the transcript. "
                        "Sends the transcript file back to this chat when a send "
                        "target is configured.",
            "usage": "/podcast <query…> [platform]",
            "example": "/podcast developer keynote 2026",
            "related": "/hub podcast (same pipeline) · /stt · nm hub on the console"},
    "dj": {"what": "Radio DJ: builds a Devon FM show from today's trending charts "
                   "plus your own generated tracks — DJ voice breaks, chart "
                   "shoutouts, crossfades and filter-sweep transitions, one WAV. "
                   "A bare show, /dj mix and /dj long render in the background behind one ack (long verbs never block the reply) and the show lands in the chat when it's done — /jobs for status, /jobs cancel to stop it, --sync to render inline instead. "
                   "/dj desk is the playable desk: two decks with beat grids, "
                   "hot cues, pads, loops, EQ, FX, jog, key lock, crates, "
                   "waveforms and recording — /dj desk fetch <song> loads a "
                   "real track, /dj desk live plays a set through it.",
            "usage": "/dj [trending|<genre>] [--sync] · /dj mix|long <genre|songs…> · /dj desk [fetch|live|eq|fx|fader|keylock|jog|crate|wave|record|provision]",
            "example": "/dj uk-drill",
            "related": "/music · /play · /podcast /jobs"},
    "mix": {"what": "Shareable DJ mixes: build a mix from the play queue, "
                    "edit the tracklist and the energy arc, render it as "
                    "one continuous WAV and send it to any chat as audio "
                    "or a voice note. The mix is a descriptor — same "
                    "descriptor, same mix every time; an edit makes a new "
                    "version with a new fingerprint. Renders real audio "
                    "only when the track files exist; otherwise the plan "
                    "is shown and the missing tracks are named.",
            "usage": "/mix new <title> · /mix add <track> · /mix order <n> <m> · /mix curve <late_peak|linear|wave|flat> · /mix card · /mix render · /mix send <platform:chat_id> [--voice] · /mix share · /mix load <json>",
            "example": "/mix new late night drive",
            "related": "/dj · /music · /play"},
    "produce": {"what": "Producer: analyzes a Spotify track's musical DNA "
                        "(tempo, key, energy, mood) and composes an ORIGINAL "
                        "piece in its lane — motivic writing, classical "
                        "development techniques, composed transitions. "
                        "Never copies the reference's melody.",
                "usage": "/produce <spotify-url> | /produce <vibe words…>",
                "example": "/produce dark driving edm like black out days",
                "related": "/music · /dj · /play"},
    "like": {"what": "Rate the last produced track positively — Devon learns your taste.",
             "usage": "/like [notes…]",
             "example": "/like the drop goes hard",
             "related": "/dislike · /produce"},
    "dislike": {"what": "Rate the last produced track negatively — Devon learns what to avoid.",
                "usage": "/dislike [notes…]",
                "example": "/dislike too slow",
                "related": "/like · /produce"},
    "cookies": {"what": "Cookie state in both families: the YouTube cookie file that unblocks downloads, and session bundles for Devon's own browser — import a cookies.txt or JSON export of your logged-in sessions and her captures (webshot, webrec, browse) start signed-in as you. Bundle values are never printed, logged or journaled, and the file you send is deleted after import. Owner only.",
                "usage": "/cookies [check] · /cookies import (attach the bundle file, or reply to the message holding it) · /cookies status · /cookies clear <domain|all>",
                "example": "/cookies import",
                "related": "/webshot · /play"},
    "sham": {"what": "Identify the song in a voice note or audio — reply to it with /sham, or send audio with /sham as the caption. Devon's local fingerprint catalog is searched first; a local hit reports its coherent-offset fraction (query landmark hashes aligned at one reference offset — an uncalibrated alignment measure, not a probability). When no recording matches, her melody catalog compares the tune itself: covers, re-performances and hummed voice notes get ranked melodic hypotheses with their interval alignment fraction — hypotheses, never identifications, and their accuracy on real recordings is unproven. AudD is the labelled external fallback.",
                "usage": "/sham",
                "example": "/sham (reply to a voice note)",
                "related": "/play · /audio melody"},
    "songrecon": {"what": "SongRecon — the system's own name for the /sham identification pipeline. Reply to a voice note or audio with /songrecon, or send audio with /songrecon as the caption. Devon's local fingerprint catalog is searched first; a local hit reports its coherent-offset fraction (query landmark hashes aligned at one reference offset — an uncalibrated alignment measure, not a probability). When no recording matches, her melody catalog compares the tune itself: covers, re-performances and hummed voice notes get ranked melodic hypotheses with their interval alignment fraction — hypotheses, never identifications, and their accuracy on real recordings is unproven. AudD is the labelled external fallback.",
                "usage": "/songrecon",
                "example": "/songrecon (reply to a voice note)",
                "related": "/sham · /play · /audio melody"},
    "musicnote": {"what": "Answer the music voice-note ask — Find this music (identify the song) or Create a song (produce a new song from it). Owner-only; the ask's buttons call this.",
                "usage": "/musicnote find | create",
                "example": "/musicnote find",
                "related": "/sham · /music"},
    "fix": {"what": "CI loop: runs the code in the sandbox, and while it fails the "
                    "model rewrites it and it runs again, until exit 0 (or the "
                    "expected text appears in stdout). Reports every round — exit "
                    "code, timing, what the model did. Without an LLM backend it "
                    "honestly reports the last failure instead of pretending.",
            "usage": "/fix <code> [lang] [--rounds N]",
            "example": "/fix print(total) python",
            "related": "/exec (single run) · nm exec until_green on the console"},
    "family": {"what": "Family mode — the private household: members with roles (owner/adult/teen/child), per-person items with shared/private visibility, and an owner-only audit log. Kid-safe filtering is the household owner's own config (/family safety): on/off entirely, child/teen each off|mask|refuse, your own extra/removed terms over the locale pack, shown with its source — adult/owner always pass unchanged, and plain words work ('turn off kid-safe filtering'). State lives under the home's family/ directory, one folder per person; nothing crosses between members or households. Owner-only.",
                "usage": "/family list | add <person_id> <name> [| role | locale] | revoke <person_id> [reason] | role <person_id> <role> | item <person_id> <kind> <title> [| body | shared|private] | items <person_id> | show <person_id> <item_id> | share <person_id> <item_id> | delete <person_id> <item_id> | audit [n] | check <role> <text> | policy | safety [show|on|off|child|teen off|mask|refuse|add-term <t>|remove-term <t>|extra a,b|removed a,b|clear-terms|reset]",
                "example": "/family add ada Adaeze | adult",
                "related": "/people · /assets · /legacy"},
    "household": {"what": "Household — the shared layer over family state: shared commitments, calendar and assets visible to every active member, owner-only audit. Owner-only.",
                "usage": "/household status | commitments | calendar | assets | add commitment <what> [| owner_person | due YYYY-MM-DD] | add calendar <title> | <YYYY-MM-DD[ HH:MM]> [| person_id] | add asset <name> [| owner_person] | done|reopen|cancel <id> | audit [n] | members | visible <person_id> | as <person_id> <verb>",
                "example": "/household add commitment Pay the rent | ada | 2030-01-02",
                "related": "/family · /commitments · /assets"},
    "show": {"what": "Shows — podcast/radio programmes: create a show (schedule, voices, bed track), compose episodes from caller-supplied segments (script, voice, bed, ad), and publish them through the publicface gate. Episodes carry a duration estimate and an RSS item. State lives in the home's data/shows.json. Owner-only.",
             "usage": "/show list | create <title> [| schedule | voices,comma | bed_track] | show <id> | episode <show_id> <title> [| kind:text | ...] | episodes <show_id> | rss <episode_id> | publish <episode_id> | delete <show_id> | remove <episode_id> | tick",
             "example": "/show create Evening Pulse | daily 23:00 | devon,ada",
             "related": "/publicface · /wisdom · /family"},
    "life": {"what": "Life archive — the private, append-only life log: record events with their source and provenance, recall the timeline or search it. State lives in the home's data/life.sqlite, owner-gated at the organ. Append-only — no delete verb exists by design. Owner-only.",
             "usage": "/life list [kind] [n] | add <kind> | <text> [| source | provenance | YYYY-MM-DD] | show <id> | search <query>",
             "example": "/life add milestone | shipped the first Devon build | chat",
             "related": "/memories · /decisions · /family"},
    "prefs": {"what": "Learned taste — per-domain descriptor weights learned from explicit approve/disapprove signals, starting at zero. Teach it with like/dislike, rank candidates against what it learned, and pull owner feedback from the representation ledger with learn. State lives in the home's data/preferences.sqlite. Owner-only.",
              "usage": "/prefs list | show <domain> | like <domain> | axis:value ... | dislike <domain> | axis:value ... | rank <domain> | <label>=axis:value,... | ... | signals [domain] [n] | learn | status | search <words> | weights [domain] | record <domain> approve|disapprove | axis:value | score <domain> | axis:value | clear <domain> | actions",
              "example": "/prefs like music | genre:afrobeats | energy:high",
              "related": "/review · /play · /dj"},
    "profile": {"what": "Switchable per-person profile — which person a chat runs as: the owner, a household member, Devon, or a custom profile, each with its own locale, timezone, model/provider override and verbosity. The active profile is per chat (default owner); switching one chat never touches another. Member profiles are views over the family roster plus that member's profile.json. Owner-only.",
              "usage": "/profile list [kind] | show [id] | switch <id> | create <name> [kind=custom|member] [person_id=<id>] [locale=..] [timezone=..] [provider=..] [verbosity=..] [fallback=a,b] | update <id> [key=value ...] | set <id> <field> <value> | delete <id> | status | search <words> | active | actions | export | capabilities",
              "example": "/profile switch devon",
              "related": "/people · /prefs · /household · /family"},
    "presence": {"what": "Presence watch (census §6 #4) — alert when a named contact posts a status, comes online, or joins a channel she follows, across WhatsApp and Telegram. One alert per episode, delivered to your DM. WhatsApp status and joins fire live; Telegram online fires live off UserUpdate events; Telegram story watches fire when status saving is on. WhatsApp online can't be watched — neither bridge forwards contact presence. Owner-only.",
                "usage": "/presence watch <contact> [status|online|join ...] | unwatch <contact> [status|online|join ...] | list | status",
                "example": "/presence watch @zoey online join",
                "related": "/people · /lookup · /family"},
    "fx": {"what": "Currency conversion — fiat and crypto, on free keyless rates (ExchangeRate-API first, fawazahmed0 for crypto). Every answer carries its source and rate date, and a stale cached rate is labelled approximate instead of served silently. /convert is a different command (media conversion / games coins) and is untouched.",
           "usage": "/fx <amount> <FROM> [to] <TO> | /fx <FROM> <TO> (rate only) | /fx list",
           "example": "/fx 100 USD to NGN",
           "related": "/balances /alert /calc"},
}

#: The catalog's groups — DERIVED from LIST_GROUPS below (one
#: grouping, two title lengths). This used to be a second hand-kept
#: grouping that drifted 220 commands behind LIST_GROUPS; now the
#: help overview and /list can never disagree about where a command
#: lives. Assigned after LIST_GROUPS is defined; _detailed_overview
#: reads it at call time.
_HELP_GROUPS: list[tuple[str, list[str]]] = []
#: The catalog's groups — every registered command must appear in one.
_HELP_GROUPS: list[tuple[str, list[str]]] = [
    ("her day", ["status", "ping", "platforms", "proposals", "approve", "deny",
                 "mood", "stage", "model", "providers", "say", "power", "quit",
                 "mode", "agent", "mind", "pulse", "briefing", "stream", "plain"]),
    ("search & research", ["search", "searchdeep", "searchleads",
                           "money",
                           "searchhist", "research", "news", "osint",
                           "dns", "scan", "audit", "whois", "ports",
                           "brief", "competitor", "aeo", "alternatives", "compute", "soundtrack", "soundscape", "evidence", "consensus", "papergraph", "scholar", "readpaper", "devask", "explain", "regex", "fmt"]),
    ("wisdom keeper — corpus · history · practice", ["wisdom", "wis"]),
    ("building for real", ["code", "py", "devon", "general", "swarm", "task", "gen",
                           "data", "evolve", "upgrade", "arena", "trial",
                           "identity", "book", "books", "features",
                           "checkpoint", "checkpoints", "rewind", "novel"]),
    ("memory & thinking", ["remember", "recall", "forget", "memories", "think",
                           "benchmark", "redteam", "review", "representations", "tutor", "learn", "ekiti", "course", "health", "train", "form", "film", "graph", "route", "eta", "congestion", "immune", "impossible", "scene", "board", "photo", "extensions", "wiki", "filmcraft", "effect", "artist", "people", "commitments", "decisions", "iddocs", "focus", "assets", "legacy", "family", "show", "life", "prefs", "profile", "presence", "publicface", "characters"]),
    ("money & spending", ["spend", "budget", "spending", "mandate",
                          "balances", "fx", "goal", "goals", "careers", "recruit", "ticket", "triage", "ideas", "insights", "subscriptions", "recurring", "trade", "import", "alert"]),
    ("games — 48, DM + group, start them directly",
     ["game", "inventory", "equip", "unequip", "repair", "level",
      "skill", "title", "stats", "daily", "mastery", "gift",
      "wordchain", "hangman", "numberguess", "two_truths", "wyrr",
      "spy", "auction", "trivia", "mafia", "king", "story", "rpg", "market",
      "duel", "quizduel", "case", "world", "escape", "political",
      "poker", "ttt", "bulls", "craps", "memory", "mines", "wordle", "bingo",
      "2048", "snake", "connect4", "battleship",
      "blackjack", "roulette", "slots", "miniapp", "gtrip", "predict",
      "gomoku", "reversi", "checkers", "20q", "rps", "digits",
      "sudoku", "anagram", "cryptogram", "math", "npc", "dm", "charagent",
      "pvp", "raid", "laser", "uno", "clicker", "guesssong", "namethetune"]),
    ("voice & vision", ["tts", "speak", "stt", "voice", "look", "image", "lens",
                        "vision", "voices", "clonevoice", "sing",
                        "translate", "tl", "sentence"]),
    ("decoding & crypto", ["decode", "cookies", "cookielab", "structure", "cipher",
                           "monitor", "watcher", "investigate", "breach"]),
    ("media system", ["music", "distribute", "play", "video", "videocall", "map-route", "headline", "teardown", "movie", "explore", "director", "hub", "podcast", "dj", "mix", "produce", "like", "dislike", "cookies",
                      "download", "tiktok", "ttdl", "instagram", "spotify", "aio", "shorts", "animato", "clip", "trend", "trendops", "caption", "imggen", "outfit", "poster", "trellis", "unirig", "blender", "mocap", "cloudcam", "live", "project", "facemcap", "facemesh", "g2p", "vtuber", "sham", "songrecon", "musicnote", "smarthome", "camwall", "robot",
                      "steal", "sticker", "convert", "gif", "emoji", "customemoji", "emojiart", "react"]),
    ("execution · archives · builders", ["exec", "zip", "apps", "fix", "deliver"]),
    ("tools & automation", ["schedule", "db", "artifact", "api", "connectors", "connect", "keys", "provision", "models", "mcp", "control", "a2a", "llmguard", "prompt", "pair", "owner", "sudo", "massreact", "pollvote", "chfollow", "obroadcast", "relay", "notion",
                            "gcal", "trello", "proxy", "workspace", "record",
                            "macro", "file", "files", "publish", "notify", "proactive", "mission",
                            "bet", "desk", "markets", "pattern", "apk", "re", "pump", "finance", "weather", "places", "food", "hotels", "personal_health", "personal_finance", "tz", "map", "email", "gmail", "mail", "inbox", "routine", "home", "store", "shop", "track", "untrack", "trip", "travelclient", "contract", "legal", "research", "contracts", "regwatch", "uprofile", "vnote", "match", "cgroup", "challenge", "room", "scamcheck", "passport", "truecost", "value", "valuepick", "watch", "send", "leads", "guardrails", "competitor", "cost", "panel",
                           "exness", "stripe", "content", "drafts", "day",
                           "calendar", "repurpose", "engage", "cases", "runs", "jobs", "craft", "glossary", "read", "env",
                           "tempmail", "checkmail", "vnumber", "checksms",
                           "browser", "takeover", "paper", "backup"]),
    ("platform control", ["start", "stop", "profile", "chatmode", "style",
                          "doctor", "registry", "core", "context", "organs",
                          "update", "pull", "deploy", "restart"]),
    ("groups & communities", ["rules", "member", "lookup", "getpp", "phone", "glog", "gsettings",
                            "strikes", "setlog", "unsetlog", "log", "nolog",
                            "lock", "unlock", "locks",
                            "recheck", "joinq", "captcha", "raidtime",
                            "raidactiontime", "autoantiraid", "console",
                            "groups", "ghealth", "digest", "community", "gbackup",
                            "undonotice", "flag", "rep", "repclear",
                            "repdismiss",
                            "balance", "mine", "work", "pay", "gshop",
                            "quests", "treasury", "tokens", "drop", "claim",
                            "property", "buyproperty", "sellproperty",
                            "rent", "listproperty", "auctions",
                            "mortgage", "insure",
                            "gear", "heist", "bunker", "shoot", "kill",
                            "assassinate", "sabotage", "gang", "war",
                            "police", "bounty", "claimdrop",
                            "poll", "vote", "milestones",
                            "contributions", "boards", "webshot",
                            "webrec",
                            "mute", "unmute", "ban", "unban", "kick",
                            "promote", "demote",
                            "warn", "unwarn", "perms", "tban",
                            "resetwarns",
                            "newfed", "delfed", "fban", "funban",
                            "myfeds", "fedinfo", "fedjoin", "fedleave",
                            "fedadmin", "fedsync", "fedauto",
                            "fedban",
                            "pin", "unpin", "purge", "slowmode",
                            "report", "appeal", "massreport",
                            "cleanup", "rmdeleted", "rminactive", "onlineusers",
                            "tagadmins", "listadmins",
                            "tag", "bansender", "unbansender",
                            "reactwipe", "boosters", "party", "ajo"]),
    ("discovery", ["list", "commands", "menu", "help", "tour", "heal",
                   "errors", "diagnose"]),
]

#: Stacking topic page (shared by /help stack and /help stacking).
_STACK_TOPIC_PAGE = (
    "stacking — several commands in one message\n"
    "  one command per line; every line must be a full /command:\n"
    "  /status  (line 1)\n"
    "  /mood    (line 2)\n"
    "  runs in order; each step's reply is shown under a\n"
    "  '── 1/2 /status ──' header.\n"
    "  * {prev} in a later step is replaced by the previous step's\n"
    "    output (truncated); {prev:1} = step 1's output; {{prev}}\n"
    "    stays literal.\n"
    "  * a step that fails, is denied, or asks for confirmation\n"
    "    STOPS the stack — later steps do not run, and the stop is\n"
    "    reported, never silent.\n"
    "  * gating is checked for EVERY step before anything runs:\n"
    "    an outsider stacking an owner-only command gets an explicit\n"
    "    denial and nothing runs.\n"
    "  * max 5 commands per message. Games, and quit / forget /\n"
    "    restart / deploy / update / pull, can never be stacked.\n"
    "  * ';' and '&&' do NOT stack — they belong to /route,\n"
    "    /overview, /exec, /py, URLs and quoted args.\n"
    "  * inside code fences or \"quoted strings\", a line is argument\n"
    "    text, never a new command.")


_TOPIC_PAGES: dict[str, str] = {
    "stack": _STACK_TOPIC_PAGE,
    "stacking": _STACK_TOPIC_PAGE,
    "budget": (
        "model budget — how she spends your model calls\n"
        "  default: UNLIMITED (0).  If you set a daily cap, everything "
        "plans around it:\n"
        "  * builds RESERVE their calls before drafting — if today can't "
        "afford them the project SUSPENDS (honest report, nothing burned)\n"
        "  * the next heartbeat RESUMES it automatically after the day "
        "rolls over\n"
        "  * 'nm autonomy budget' shows used / reserved / remaining\n"
        "  * remove the cap:  nm autonomy budget --unlimited\n"
        "  * set a cap:       nm autonomy budget --cap 100\n"
        "  * the loop self-throttles its heartbeat near the limit\n"
        "nothing is throttled unless you put a cap there."),
    "goals": (
        "goals & projects — long-term work that survives restarts\n"
        "  /think and /devon start GOALS; goals get PROJECTS; projects "
        "EXECUTE.\n"
        "  * a goal is a multi-step plan with priority + dependencies\n"
        "  * the heartbeat advances the highest-value goal each tick\n"
        "  * CLI:  nm goal list|create|advance|status   ·   nm project "
        "list|run|report\n"
        "  * she self-heals failed projects (rewrites the step with the "
        "lessons she learned), up to a cap, then hands it to you\n"
        "  * finished goals distill their lessons into memory (skills + "
        "knowledge graph)"),
    "builds": (
        "building for real — /code, /devon builds, project steps\n"
        "  she drafts code, RUNS it in the sandbox, reads the real error, "
        "fixes — until the ACCEPTANCE command exits 0.\n"
        "  * acceptance is a real shell command (e.g. 'python3 app.py "
        "--check'), compiled from what you asked for\n"
        "  * every passing acceptance is FROZEN; any later step re-runs "
        "all earlier acceptances — regressions are caught (nm project "
        "regress <id>)\n"
        "  * self-corrected sessions become SKILLS named after the error "
        "— the next similar build recalls the proven fix\n"
        "  * files land in her workspace; /file sends them to you"),
    "skills": (
        "skills — her memory of how to do things\n"
        "  every success and every fixed failure is captured: tool "
        "sequences, working strategies, code fixes, lessons.\n"
        "  * she recalls relevant skills BEFORE starting (prior art in "
        "the prompt)\n"
        "  * repeat errors become SYSTEMIC TRAPS — new builds are warned "
        "up front\n"
        "  * usage is tracked: what worked gets recalled more\n"
        "  * CLI:  nm skill list|save|recall|use|stats\n"
        "  * /recall <query> — ask her what she remembers"),
    "missions": (
        "missions — the whole portfolio, cost-aware\n"
        "  the heartbeat picks work by EXPECTED VALUE: priority tempered "
        "by dependency depth, heal history, remaining size and MODEL "
        "COST.\n"
        "  * a 3-step build (9 model calls) ranks below a 3-step "
        "research (3 calls) at the same priority\n"
        "  * with a budget cap: 'nm mission plan' shows per goal what "
        "fits today (steps affordable) and the ETA in days\n"
        "  * 'nm mission next' — what she will do at the next heartbeat\n"
        "  * /mission status [id|name] — chat-visible: % complete, current "
        "step, ETA, and the concrete stall reason when stuck "
        "(milestones also push proactively: started / step / stalled / done)"),
    "modes": (
        "modes — how autonomous she is\n"
        "  /mode off      asleep — only answers when you message\n"
        "  /mode suggest  works, but sensitive actions wait for /approve\n"
        "  /mode auto     acts on her own within the rules\n"
        "  /power on <key>  power mode: no human-like pacing, maximum "
        "capability (key from your config; or /power on <identity> "
        "<passphrase> with the owner seal)\n"
        "  /stage …     relationship stage tunes tone & initiative\n"
        "  normal mode keeps protective pacing (DMs/groups/hourly); "
        "power mode removes it — that's the only switch."),
}


#: Direct game-start commands (wave 87) get real detail pages too — one
#: per game kind that lives in CONTROL_COMMANDS.
_GAME_HELP: dict[str, str] = {
    "poker": "heads-up limit poker vs the table (Devon deals).",
    "ttt": "tic-tac-toe, 3×3, best of five.",
    "bulls": "bulls & cows — guess the 4-digit number, clues per try.",
    "craps": "craps table — pass/don't\'t pass, come-out rolls and points.",
    "memory": "memory match — flip pairs, fewest moves wins.",
    "mines": "minesweeper cashout — step on a mine and the pot is gone.",
    "wordle": "wordle — five letters, six guesses, shared daily word.",
    "bingo": "bingo — group bingo: cards dealt, numbers drawn, first full line shouts bingo.",
    "2048": "2048 — slide and merge to 2048 on a 4×4 board.",
    "snake": "snake — eat, grow, don\'t bite yourself.",
    "connect4": "connect four — drop discs, line four up.",
    "battleship": "battleship — your fleet vs hers, 10×10.",
    "blackjack": "blackjack vs the dealer, insurance off, double allowed. /blackjack <amount> deals a hand at that stake.",
    "roulette": "roulette — red/black/odd/even/straight-up bets.",
    "slots": "three-reel slots — spin for combos, jackpot pays big. /slots <amount> places that bet and spins in one command.",
    "gomoku": "gomoku — five in a row on 15×15, async, no clock.",
    "reversi": "reversi (othello) — outflank and flip, most discs wins.",
    "checkers": "english draughts — forced jumps, kings, async.",
    "sudoku": "sudoku — 9×9, real generated puzzles, 3 strikes and you're out.",
    "anagram": "anagram — 6-round unscramble race, fastest fingers win.",
    "cryptogram": "cryptogram — crack the substitution cipher, 3-quote race.",
    "20q": "20 questions — she thinks of something, you ask yes/no (20 max).",
    "rps": "rock paper scissors — best of five vs the house.",
    "digits": "digit memory — repeat the digits back, they grow every round.",
    "laser": "laser asteroids — fly the ship, blast the rocks, big ones split in two.",
    "uno": "uno — match colour or number, stack draw cards, shout UNO on your last card. /uno [stack|fast]",
    "clicker": "clicker — tap to earn, buy upgrades, idle income keeps ticking, prestige for a permanent boost.",
    "guesssong": "name that tune — guess the song and artist from the clues, fastest fingers score most. /guesssong [quick|long]",
    "namethetune": "name that tune — alias of /guesssong.",
}
def _wrap_commands(kinds: list[str], width: int = 64) -> list[str]:
    """Wrap ``/cmd`` tokens so a catalog line never runs long in chat.

    The games group alone lists 47 entries — one line of that is a wall
    of text on a phone screen, so wrap at ~64 columns.
    """
    lines: list[str] = []
    cur = ""
    for kind in kinds:
        token = "/" + kind
        if cur and len(cur) + len(token) + 2 > width:
            lines.append("  " + cur)
            cur = ""
        cur = f"{cur}  {token}" if cur else token
    if cur:
        lines.append("  " + cur)
    return lines


def _detailed_overview(*, public_only: bool = False) -> str:
    """Bare /help on non-session paths — the catalog overview as a
    menu-class Card (presentation Phase 3): one titled section per
    help group, the wrapped command names verbatim, the "everything
    else" name dump as its own section, the how-she-works tail as
    closing prose.  Rendered canonical; the gateway converts per
    platform at send."""
    from .typography import Card, card_text

    card = Card("menu", title="Devon — help")
    if public_only:
        # The gated public surface's catalog: the PUBLIC command list
        # only. Owner-only commands (platform control, money, trial
        # tooling, …) are not advertised there — groups left empty by
        # the filter drop out entirely, and the owner-system tail
        # (topic pages, console) is not public copy.
        card.line("the public catalog — detail for any command: "
                  "/help <command>")
        groups = [(group, [k for k in kinds if k in PUBLIC_COMMANDS])
                  for group, kinds in _HELP_GROUPS]
        groups = [(group, kinds) for group, kinds in groups if kinds]
    else:
        card.line("the full catalog — detail for any command: "
                  "/help <command>")
        card.line("topic pages: /help "
                  "budget|goals|builds|skills|missions|modes|stack")
        groups = _HELP_GROUPS
    for group, kinds in groups:
        card.block_lines(_wrap_commands(kinds), title=group)
    shown = {k for _, kinds in groups for k in kinds}
    rest = [k for k in CONTROL_COMMANDS if k not in shown]
    if public_only:
        rest = [k for k in rest if k in PUBLIC_COMMANDS]
    if rest:
        card.block_lines(
            ["  " + "  ".join(f"/{k}" for k in rest)],
            title="everything else")
    if not public_only:
        card.block_lines([
            "how she works:  goals → projects → real execution.  Builds run "
            "in a sandbox until the real acceptance command passes; every "
            "fixed failure becomes a skill; the portfolio is ranked by "
            "cost-aware expected value; the budget is unlimited unless you "
            "cap it (nm autonomy budget).",
            "console:  the whole system is also `nm <command>` — "
            "`nm help <topic>` shows these same pages.",
        ])
    return card_text(card)


def _public_no_help_page(t: str) -> str:
    """The /help answer for a non-public topic on the gated surface."""
    return (f"no help page for '{t}' here — this bot carries the public "
            f"commands only. /help shows what I can do here.")


#: One-line summaries for /list — what each command actually DOES.
#: (COMMAND_DETAILS already carries richer pages; /list stays scannable.)
LIST_GROUPS: list[tuple[str, list[str]]] = [
    ("her day — state & control",
     ["status", "ping", "platforms", "mood", "stage", "model", "providers", "say", "power",
      "proposals", "approve", "deny", "start", "stop", "quit",
      "mode", "agent", "chatmode", "style", "stylepin", "doctor", "registry", "core", "context", "organs", "museum", "library", "analytics", "airports", "flight", "burn", "share", "arena-research", "profile", "mind",
      "spend", "budget", "spending", "mandate", "balances", "fx", "goal",
      "goals", "careers", "recruit", "ticket", "triage", "ideas", "insights", "subscriptions", "recurring", "trade", "import", "alert", "cost", "heal", "errors", "diagnose", "tour", "pulse", "motivation", "briefing", "stream", "plain"]),
    ("search & research",
     ["search", "searchdeep", "searchleads", "money", "searchhist", "research",
      "news", "osint", "dns", "scan", "audit", "whois", "ports",
      "brief", "competitor", "aeo", "alternatives", "compute", "soundtrack", "soundscape", "evidence", "consensus", "papergraph", "scholar", "readpaper", "devask", "explain", "regex", "fmt"]),
    ("wisdom keeper — corpus · history · practice",
     ["wisdom", "wis"]),
    ("building for real — code & missions",
     ["code", "py", "devon", "general", "swarm", "task", "gen", "data", "evolve",
      "upgrade", "arena", "trial", "identity", "book", "exec", "apps", "fix", "structure",
      "deliver", "checkpoint", "checkpoints", "rewind", "novel", "books",
      "skills", "skilldoctor", "intake", "xread", "plugin", "plugins", "delegate", "workflow", "plan", "grill-me", "computer", "host", "installed", "build"]),
    ("media system — music · playback · video · podcast",
     ["media", "music", "play", "mylist", "save", "video", "videocall", "map-route", "headline", "teardown", "movie", "explore", "director", "vidprompt", "promptgallery", "hub", "podcast", "zip", "audio", "overview", "character", "audiobook",
      "distribute", "dj", "mix", "download", "tiktok", "ttdl", "instagram", "spotify", "aio", "produce", "like", "dislike",
      "shorts", "animato", "clip", "trend", "trendops", "caption", "imggen", "outfit", "poster", "trellis", "unirig", "blender", "mocap", "cloudcam", "live", "project", "facemcap", "facemesh", "g2p", "vtuber", "sham", "songrecon", "musicnote", "smarthome", "camwall", "robot", "kinect", "hardware",
      "steal", "sticker", "convert", "gif", "emoji", "customemoji",
      "emojiart", "react",
      "setsticker", "salvarfig", "liststickers", "listarfig",
      "delsticker", "stickreact", "reactmsg",
      "theme", "bubblecolor", "wallpaper", "themecheck",
      "audiosticker", "saudio",
      "birthday", "bday", "birthdays", "bdays",
      "richmsg", "card", "create",
      'design', 'design_identity', 'design_card', 'design_audit',
      'design_benchmark', 'design_preview', 'design_tokens',
      'design_checklist',
      "awoo", "baka", "bite", "blush", "bonk", "bored",
      "bully", "cringe", "cry", "cuddle", "dance", "facepalm",
      "feed", "glomp", "handhold", "handshake", "happy", "highfive",
      "hug", "kiss", "laugh", "lick", "nom", "pat",
      "poke", "pout", "shrug", "slap", "sleep", "smile",
      "smug", "stare", "thumbsup", "tickle", "wave", "wink",
      "yeet"]),
    ("anime — lookup · schedules · pictures",
     ["anime", "manga", "anichar", "charpic", "staff", "studio",
      "episodes", "animechars", "trailer", "streaming", "animereview",
      "genres", "genre", "topanime", "topmanga", "popular", "trending",
      "airing", "upcoming", "season", "topchars", "anischedule",
      "nextep", "recommend", "randomanime", "randommanga", "randomchar",
      "animequote", "favorite", "whatanime",
      "waifu", "neko", "kitsune", "husbando"]),
    ("fun one-shots — jokes · facts · pictures · space",
     ["joke", "dadjoke", "progjoke", "chuck", "fact", "fact2",
      "catfact", "numfact", "advice", "quote",
      "dog", "cat", "fox", "meme", "riddle", "8ball", "choose",
      "activity", "pokemon", "history", "nasa", "calc"]),
    ("makers & tools — cards · qr · links · bible",
     ["qcard", "canvasquote", "iqc", "wndwqute", "meme2",
      "fakemsg", "fakettc", "nokiamsg", "fakeff", "fakeffduo",
      "ffgirl", "removebg", "imgedit", "productshot", "flyer", "qr", "ocr", "shorturl", "unshorten",
      "bible", "couplepp", "pp"]),
    ("mock screens — authored chat screens",
     ["mock"]),
    ("font library — her stocked typefaces",
     ["fonts"]),
    ("chat & privacy — your chats · your accounts",
     ["archive", "unarchive", "mutechat", "unmutechat",
      "readchat", "unreadchat", "star", "unstar",
      "forward",
      "unsend", "edit", "editmsg", "antiedit",
      "block", "unblock", "anticall", "calldesk", "fakecall", "disappear", "fade",
      "autoread", "autotyping", "alwaysonline",
      "autoviewstatus", "autodl", "autoreact",
      "pmblocker", "autobio", "autovv",
      "setprefix", "echo", "statusmention",
      "statusreact", "poststatus", "gstatus", "statusaud", "statusviewers", "sendonce", "sendnote", "chanstory", "channeltexts", "convtexts", "convtxt", "banchecker", "gcstatus", "statusinfo",
      "pollres", "tagall", "hidetag", "antitag", "fakequote", "viewonce", "vv",
      "joinlink", "newgroup", "newchannel", "leave",
      "myprofile", "privacy", "makepoll", "vcf", "addcontact",
      "account",
      "sendloc", "sendcontact", "find", "findall", "searchall",
      "sendlater", "deletechat", "clearhistory", "radar", "contact",
      "botprofile", "invoice",
      "labels", "catalog", "broadcast", "wpay"]),
    ("memory & thinking",
     ["remember", "recall", "forget", "memories", "think", "benchmark", "redteam",
      "review", "representations", "tutor", "learn", "ekiti", "course", "health", "train", "form", "film", "graph", "route", "eta", "congestion",
      "immune", "impossible", "scene", "board", "photo", "extensions", "wiki", "filmcraft", "effect", "artist", "people", "commitments", "decisions", "planning", "iddocs", "focus", "assets", "legacy", "family", "household", "show", "life", "prefs", "presence", "publicface", "agency", "autonomy", "braineval", "cognition", "characters"]),
    ("games — 48, DM + group, start them directly",
     ["game", "inventory", "equip", "unequip", "repair", "level",
      "skill", "title", "stats", "daily", "mastery", "gift",
      "wordchain", "hangman", "numberguess", "two_truths", "wyrr",
      "spy", "auction", "trivia", "mafia", "king", "story", "rpg", "market",
      "duel", "quizduel", "case", "world", "escape", "political",
      "poker", "ttt", "bulls", "craps", "memory", "mines", "wordle", "bingo",
      "2048", "snake", "connect4", "battleship",
      "blackjack", "roulette", "slots", "miniapp", "gtrip", "predict",
      "gomoku", "reversi", "checkers", "20q", "rps", "digits",
      "sudoku", "anagram", "cryptogram", "math", "npc", "dm", "charagent",
      "pvp", "raid", "laser", "uno", "clicker", "guesssong", "namethetune"]),
    ("voice & vision",
     ["tts", "speak", "stt", "voice", "look", "image", "lens",
      "vision", "voices", "clonevoice", "sing", "translate", "tl",
      "i18n", "sentence"]),
    ("tools & automation",
     ["schedule", "db", "storage", "artifact", "api", "proxy", "tor", "onion", "combo", "enum", "recon", "subbrute", "chain", "disclose", "seed", "bin", "toolhub", "workspace", "syshealth", "record", "macro", "file", "files",
      "publish", "notify", "proactive", "mission", "features", "decode", "cookies", "cookielab", "cipher",
      "monitor", "watcher", "investigate", "breach", "bet", "desk", "markets", "pattern", "apk", "re", "pump", "finance", "weather", "places", "food", "hotels", "personal_health", "personal_finance", "tz", "map", "email", "gmail", "mail", "inbox", "routine", "home", "store", "shop", "track", "untrack", "trip", "travelclient", "contract", "legal", "contracts", "regwatch", "uprofile", "vnote", "match", "cgroup", "challenge", "room", "scam", "scamcheck", "passport", "truecost", "value", "valuepick", "watch", "send", "leads", "panel",
      "connectors", "connect", "keys", "provision", "models", "mcp", "control", "a2a", "llmguard", "prompt",
      "pair", "owner", "sudo", "massreact", "pollvote", "chfollow", "obroadcast", "relay", "notion", "gcal",
      "trello", "exness", "stripe", "sec", "security", "av", "guardrails", "content", "drafts", "day", "calendar", "repurpose",
      "engage", "cases", "runs", "jobs", "craft", "webgame", "worldmodel", "glossary", "read", "tempmail",
      "checkmail", "vnumber", "checksms", "browser", "fleet", "webnav", "takeover", "paper", "backup", "env", "mesh",
      "hubserver", "native", "offline", "devonos", "powerplan", "sysprofile", "datasci", "integrations", "trigger", "sync", "location", "travel"]),
    ("platform control — updates & restarts",
     ["update", "pull", "deploy", "restart"]),
    ("groups & communities",
     ["rules", "member", "lookup", "getpp", "phone", "glog", "gsettings", "strikes",
      "setlog", "unsetlog", "log", "nolog", "lock", "unlock", "locks",
      "recheck", "joinq", "captcha", "raidtime", "raidactiontime",
      "autoantiraid", "console", "groups", "ghealth", "digest", "community", "gbackup",
      "undonotice",
      "flag", "rep", "repclear", "repdismiss",
      "balance", "mine", "work", "pay", "gshop", "thanks", "quests",
      "treasury", "tokens", "deposit", "withdraw", "rob", "bail", "coinflip",
      "top", "tax", "grant", "drop", "claim",
      "property", "buyproperty", "sellproperty", "rent",
      "listproperty", "auctions", "mortgage", "insure",
      "gear", "heist", "bunker", "shoot", "kill", "assassinate", "sabotage",
      "gang", "war", "police", "bounty", "claimdrop",
      "poll", "vote", "milestones", "contributions", "boards",
      "webshot", "webrec",
      "mute", "unmute", "ban", "unban", "kick", "warn", "unwarn",
      "promote", "demote", "perms", "pin",
      "unpin", "purge", "slowmode", "report", "appeal", "massreport",
      "tban", "resetwarns",
      "newfed", "delfed", "fban", "funban", "myfeds", "fedinfo",
      "fedjoin", "fedleave", "fedadmin", "fedsync", "fedauto",
      "fedban",
      "cleanup", "rmdeleted", "rminactive", "onlineusers",
      "tagadmins", "listadmins",
      "tag", "bansender", "unbansender", "reactwipe", "boosters",
      "party", "ajo", "addbot", "directory", "modsync", "motw", "referral", "welcomequests"]),
    ("living-world arena — seasons · nightlife · governance",
     ["arena_home", "arena_checkin", "arena_wallet", "arena_deposit",
      "arena_withdraw", "arena_interest", "arena_launder", "arena_shield",
      "arena_work", "arena_jobs", "arena_rent", "arena_night",
      "arena_club", "arena_bottle", "arena_party", "arena_spray",
      "arena_hustle", "arena_heist", "arena_heist_start", "arena_heist_join",
      "arena_heist_go", "arena_rob", "arena_snitch", "arena_markets",
      "arena_buy", "arena_sell", "arena_portfolio", "arena_property",
      "arena_season", "arena_gov", "arena_citizen", "arena_offices",
      "arena_nominate", "arena_vote", "arena_referendum", "arena_tax",
      "arena_passport", "arena_visa", "arena_board", "arena_board_join",
      "arena_board_roll", "arena_board_buy", "arena_config",
      "arena_fun", "arena_minigame", "arena_minigame_answer", "arena_streak", "arena_theme", "arena_fun_event", "arena_season_arc", "arena_coop", "arena_duel", "arena_fonts",
    "arena_festival", "arena_chronicle", "arena_world_map", "arena_design_audit",
    "arena_today", "arena_claim", "arena_journey", "arena_poster",
      'arena_quest', 'arena_quickstart', 'arena_register',
      'arena_paycheck', 'arena_promotion', 'arena_depart', 'arena_return',
      'arena_land', 'arena_districts', 'arena_plots', 'arena_buyland',
      'arena_build', 'arena_buildall', 'arena_giftland', 'arena_sellland',
      'arena_buylisted', 'arena_myplots', 'arena_collectrent',
      'arena_blackmarket', 'arena_landbarons', 'arena_landconfig',
      'arena_combat', 'arena_boss', 'arena_boss_join',
      'arena_boss_strike', 'arena_contracts', 'arena_armoury',
      'arena_hire', 'arena_troops',
      'arena_clash', 'arena_ring', 'arena_ring_join', 'arena_ring_bust',
      'arena_defense', 'arena_jail', 'arena_bail', 'arena_appeal',
      'arena_pardon', 'arena_council', 'arena_decree', 'arena_ticket',
      'arena_bunker', 'arena_safe', 'arena_offshore', 'arena_wire',
      'arena_casino', 'arena_slots', 'arena_odds', 'arena_crash',
      'arena_rich_list', 'arena_news', 'arena_kingmakers', 'arena_world',
      'arena_register_world', 'arena_travel', 'arena_relocate',
      'arena_passport2', 'arena_visa2', 'arena_pass', 'arena_titles',
      'arena_life', 'arena_life_needs', 'arena_life_career',
      'arena_life_study', 'arena_life_gigs', 'arena_life_market',
      'arena_life_home', 'arena_life_business', 'arena_life_transport',
      'arena_life_bank', 'arena_life_missions', 'arena_life_gems',
      'arena_life_politics',
      'arena_empire', 'arena_empire_work', 'arena_empire_paytax',
      'arena_empire_transport', 'arena_empire_garage', 'arena_empire_promotion',
      'arena_empire_quest', 'arena_empire_collect', 'arena_empire_deposit',
      'arena_empire_land', 'arena_empire_auction', 'arena_empire_rentinfo',
      'arena_empire_pass', 'arena_empire_checkout', 'arena_empire_bunker',
      'arena_empire_safe', 'arena_empire_council', 'arena_empire_decree',
      'arena_empire_hub', 'arena_empire_mercenary',
      'arena_empire_vest', 'arena_empire_mine',
      'arena_empire_index', 'arena_empire_bail',
      'arena_tournament', 'arena_tournament_enter',
      'arena_tournament_withdraw', 'arena_tournament_bet',
      'arena_tournament_tactic', 'arena_tournament_bracket',
      'arena_tournament_honours', 'arena_tournament_advance',
      'arena_land_card', 'arena_rich_list_card',
      'arena_tournament_card', 'arena_dice', 'arena_canary',
      'arena_carnival', 'arena_carnival_pass', 'arena_carnival_stalls', 'arena_carnival_games', 'arena_carnival_shows', 'arena_carnival_quest', 'arena_carnival_board', 'arena_carnival_advance', 'arena_guild', 'arena_guild_found', 'arena_guild_join', 'arena_guild_leave', 'arena_guild_treasury', 'arena_guild_quests', 'arena_guild_war', 'arena_guild_diplomacy', 'arena_guild_board', 'festival_card', 'arena_moment_card',
      'arena_saga', 'arena_saga_choose', 'arena_saga_rep',
      'arena_saga_npc', 'arena_saga_history',
      *ARENA_SEASONAL_COMMANDS,
      ]),
    ("Devon living floor — exchange · empire · games",
     list(ARENA_FLOOR_COMMANDS)),
    ("discovery",
     ["list", "commands", "menu", "help", "pack"]),
]

#: Short help-overview titles for the LIST_GROUPS sections (the
#: overview wraps command names, so its titles stay short; the
#: kinds are LIST_GROUPS' own lists — one grouping).
_HELP_GROUP_TITLES = {
    "her day — state & control": "her day",
    "building for real — code & missions": "building for real",
    "media system — music · playback · video · podcast": "media system",
    "wisdom keeper — corpus · history · practice": "wisdom keeper",
    "anime — lookup · schedules · pictures": "anime",
    "fun one-shots — jokes · facts · pictures · space": "fun one-shots",
    "makers & tools — cards · qr · links · bible": "makers & tools",
    "mock screens — authored chat screens": "mock screens",
    "font library — her stocked typefaces": "font library",
    "chat & privacy — your chats · your accounts": "chat & privacy",
    "platform control — updates & restarts": "platform control",
}
_HELP_GROUPS = [(_HELP_GROUP_TITLES.get(title, title), list(kinds))
                for title, kinds in LIST_GROUPS]

#: living-world-style emoji headers for the menu groups
_GROUP_EMOJI = {
    "her day — state & control": "🎛️",
    "search & research": "🔍",
    "wisdom keeper — corpus · history · practice": "📿",
    "building for real — code & missions": "🏗️",
    "media system — music · playback · video · podcast": "🎬",
    "anime — lookup · schedules · pictures": "🎌",
    "memory & thinking": "🧠",
    "games — 48, DM + group, start them directly": "🎮",
    "voice & vision": "🎙️",
    "tools & automation": "⚙️",
    "platform control — updates & restarts": "🔄",
    "groups & communities": "👥",
    "living-world arena — seasons · nightlife · governance": "🏟️",
    "discovery": "🧭",
    "fun one-shots — jokes · facts · pictures · space": "✨",
    "makers & tools — cards · qr · links · bible": "🎨",
    "chat & privacy — your chats · your accounts": "🔒",
    "mock screens — authored chat screens": "📱",
    "font library — her stocked typefaces": "🔤",
}

#: quick aliases → the group they filter to
_LIST_GROUP_ALIASES = {
    "status": "her day — state & control",
    "day": "her day — state & control",
    "control": "her day — state & control",
    "search": "search & research",
    "research": "search & research",
    "net": "search & research",
    "building": "building for real — code & missions",
    "build": "building for real — code & missions",
    "code": "building for real — code & missions",
    "memory": "memory & thinking",
    "memories": "memory & thinking",
    "think": "memory & thinking",
    "wiki": "memory & thinking",
    "datasci": "tools & automation",
    "voice": "voice & vision",
    "vision": "voice & vision",
    "tools": "tools & automation",
    "automation": "tools & automation",
    "media": "media system — music · playback · video · podcast",
    "anime": "anime — lookup · schedules · pictures",
    "manga": "anime — lookup · schedules · pictures",
    "music": "media system — music · playback · video · podcast",
    "audio": "media system — music · playback · video · podcast",
    "wisdom": "wisdom keeper — corpus · history · practice",
    "games": "games — 48, DM + group, start them directly",
    "predict": "games — 48, DM + group, start them directly",
    "discovery": "discovery",
    "arena": "living-world arena — seasons · nightlife · governance",
    "living": "living-world arena — seasons · nightlife · governance",
}

#: one-line "what it does" per command. Explicit entries win; kinds with
#: no explicit entry are backfilled from COMMAND_DETAILS by the loop
#: after the COMMAND_DETAILS auto-fill, so the two tables stay in sync
#: by construction.
LIST_ONELINERS: dict[str, str] = {
    "status": "her live state — platforms, budget, goals, loop",
    "ping": "this message's journey — arrival → receipt → processing → sent, plus her condition",
    "platforms": "which chat platforms are running",
    "mood": "set or read her mood (label or dim=NN)",
    "stage": "relationship stage (committed|dating|…)",
    "model": "switch the brain live (validated+pinged before persisting): /model [provider [fallbacks]|reset|house]",
    "providers": "probe every provider: live, cooling down, or why it fails",
    "say": "send as her (/say platform:chat text) · voice note (/say <voice> <text>) · rich voice (/say [direction] <text>)",
    "power": "power mode on/off/status (key-gated)",
    "proposals": "actions waiting for your approval",
    "approve": "approve a pending proposal",
    "deny": "deny a pending proposal",
    "start": "hot-start a platform this session",
    "stop": "hot-stop a platform this session",
    "quit": "shut the system down",
    "mode": "autonomy mode: off | suggest | auto",
    "agent": "agent modes: adaptive | autonomous | planning (combinable)",
    "chatmode": "per-chat mode + feature toggles: /chatmode games-only | games-off | games-on | quiet | normal | status | list | feature <games|music|voice|images|proactive|games.<game>> <on|off>",
    "style": "mined style profile: /style shows it, /style <field> <value> tunes it, /style reset clears overrides",
    "stylepin": "pin a style (typography intent/font, theme traits) globally or per family — /stylepin set <global|family> <field> <value…>",
    "pack": "experience packs — 26 journeys as living cards: /pack lists them, /pack open <id> launches one, /pack act <id> <verb> drives it",
    "doctor": "system health: registry + config + stores + adapters + providers",
    "registry": "tool registry + policy: dashboard | audit | explain <tool> | simulate <tool> routine | least <tool>",
    "cognition": "her own learning, inspected: failures | calibration | thresholds | trajectories | thinking | abstention | lessons | proposals",
    "agency": "autonomy-that-acts: status | initiatives | views | shift",
    "autonomy": "cognitive loop dial + heartbeat: status | tick | on | off",
    "braineval": "brain capability evaluation: status | last | compare | run",
    "core": "config truth: truth | explain <key> | env | audit — what is in effect and why",
    "context": "context assembly: budget | preview | waste | cache | compact",
    "organs": "organ catalogue: list | find <keyword> | verify — wired/dormant/partial status",
    "update": "self-update from chat: gate + checkpoint + pull + restart",
    "pull": "git pull --ff-only, no restart",
    "deploy": "deploy this code: gate + checkpoint + pull + restart",
    "restart": "checkpoint missions + restart, no pull",
    "search": "quick research + cited summary",
    "alternatives": "crowd-ranked software alternatives to a named app",
    "compute": "computed answers: arithmetic, units, dates, symbolic math, WolframAlpha",
    "soundtrack": "what song plays in a film or TV scene — song, artist, scene, and the /play command that hears it",
    "soundscape": "compose and play ambient soundscapes — noise colours, binaural beats, layered scenes, ten sliders, named mixes",
    "evidence": "research answers from real papers — cited extraction table plus what agrees, disagrees and stays unanswered",
    "consensus": "what the literature agrees on — a quality-weighted stance meter over real papers, dissent named by name",
    "papergraph": "the paper graph around a paper — what it cites, what cites it, the clusters, what to read next",
    "scholar": "the full record of a paper — authors, venue, TLDR, influential citations, open-access PDF",
    "devask": "developer answers with cited sources — explanation plus code, every code block executed before it is presented",
    "explain": "shell-command explainer — each fragment annotated with the exact help text for it, grounded in local man pages",
    "regex": "regex workbench — test, explain and debug patterns, generate code that is executed to prove it, or generate a pattern and prove it",
    "fmt": "beautify, minify, validate and convert text — JSON, YAML, TOML, XML, SQL, CSS, HTML — with errors located by line and column",
    "readpaper": "read a paper and explain it in plain language — findings quoted verbatim, equations and tables unpacked, questions answered from the paper itself",
    "structure": "turn an objective into a structured mission brief",
    "book": "BookForge + story reader + fiction: /book <topic> [chapters] | caps | search-stories <title> | follow <url|title> | read/next/prev <slug> | bible <slug> | fiction <premise> | serial list",
    "books": "story reader + continuer: /books read <url|slug> | part <slug> | contents <slug> | export <slug> [pdf|epub|html] | continue <slug> [n] | sources",
    "library": "the grand organized library: class shelves under one central library, sendable as a book — /library shelf <class> | class <slug> <class> | send <slug>",
    "decode": "identify + decode anything: /decode <data|file|hash>",
    "investigate": "one-pass investigation: decode → crack → OSINT → knowledge graph",
    "cookies": "cookie state: YouTube download cookies + browser session bundles (/cookies import|status|clear)",
    "cookielab": "CookieLab: analyze & handle cookie headers",
    "cipher": "real crypto: AES-256 sealed blobs + classic ciphers + vault",
    "monitor": "watch a target on a cadence, alert on change",
    "watcher": "proactive watchers: list, pause/resume one by id, read its history",
    "workspace": "the VCPU farm: status/scale/up/down/pause/resume/boxes/spawn/shed/workers/metrics",
    "syshealth": "system health: liveness/readiness, farm, router, rate limits",
    "searchdeep": "deep multi-query research (power mode)",
    "searchleads": "legit paid-task platforms report",
    "money": "money-making opportunities hunter",
    "searchhist": "your recent research runs",
    "research": "web research on any topic + the always-on research loop (status/ideas/approve)",
    "news": "fetch + summarize the feeds — run|brief|poll|status|interest|pin|target|original",
    "briefing": "stored morning briefings: re-open one, mark one read, list recent",
    "translate": "translate text, a replied-to message, or a link — /translate [to <lang>] <text>",
    "tl": "alias of /translate",
    "steal": "claim replied media into her GIF/sticker library — /steal [tags] as a reply",
    "sticker": "make a sticker from text/emoji, or a replied image/video",
    "convert": "convert replied media — /convert sticker-to-mp4 | gif-to-mp4 | mp4-to-gif | mp4-to-mp3 | mp3-to-video | image-to-sticker | video-to-sticker | sticker-to-image | audio-to-voice-note | enhance-image",
    "gif": "a GIF for the moment, from her library + providers — /gif <what> · /gif mute|ban|kick|warn|unmute|unban serves the admin visuals from the same set",
    "emoji": "search the FULL Unicode emoji table by meaning — /emoji <words> · /emoji make <words> creates a real custom emoji",
    "customemoji": "her own custom emoji set — /customemoji list|add|ref|show|remove",
    "emojiart": "emoji art: pictures as braille dot art / ASCII / mosaics, drawn subjects, her combo library, fancy text — /emojiart draw <subject>",
    "react": "react to the replied message — /react [emoji]",
    "setsticker": "save a quoted sticker to this chat's collection — /setsticker [name] [#tag] [pack:<pack>]",
    "salvarfig": "alias of /setsticker (PT)",
    "liststickers": "list this chat's saved stickers — /liststickers [pack:<pack>|query]",
    "listarfig": "alias of /liststickers (PT)",
    "delsticker": "delete a saved sticker (saver or group admin) — /delsticker <id|name>",
    "stickreact": "sticker-sequence reaction to the quoted message — /stickreact [count] [pack:<pack>|name]",
    "reactmsg": "emoji-sequence reaction to the quoted message — /reactmsg [count] <emoji…>",
    "theme": "this chat's shared theme — /theme [list|<preset>|<#hex>|clear|undo|check]",
    "bubblecolor": "bubble colour by preset or hex — /bubblecolor <preset|#RRGGBB>",
    "wallpaper": "chat wallpaper from an image, stock/animated id, dim, or clear — /wallpaper …",
    "themecheck": "recorded theme + authority checklist + route truth — /themecheck",
    "audiosticker": "sticker with sound: photo then audio, or caption a video — /audiosticker",
    "saudio": "alias of /audiosticker",
    "birthday": "consent-first birthdays — /birthday add|show|opt-in|opt-out|wish|forget …",
    "bday": "alias of /birthday",
    "birthdays": "upcoming opted-in birthdays — /birthdays [upcoming [days]|today|banner]",
    "bdays": "alias of /birthdays",
    "richmsg": "rich messages: catalog, buttons, poll, location, template — /richmsg …",
    # wave 28: living-world arena primaries
    "arena_home": 'Living-world home menu (clock, season, wallet) — /arena_home',
    "arena_checkin": 'Daily check-in streak (tenant-local day) — /arena_checkin',
    "arena_wallet": 'Wallet clean/dirty, bank, heat — /arena_wallet',
    "arena_deposit": 'Deposit clean money to bank — /arena_deposit',
    "arena_withdraw": 'Withdraw from bank — /arena_withdraw',
    "arena_interest": 'Claim daily bank interest — /arena_interest',
    "arena_launder": 'Launder dirty money (fee + heat) — /arena_launder',
    "arena_shield": 'Buy robbery protection — /arena_shield',
    "arena_work": 'Work a day shift (promotions, tax withheld) — /arena_work',
    "arena_jobs": 'Job ladder and your level — /arena_jobs',
    "arena_rent": 'Claim property rent — /arena_rent',
    "arena_night": 'Nightlife menu — /arena_night',
    "arena_club": 'Enter the club — /arena_club',
    "arena_bottle": 'Buy a bottle (prestige + spray bonus) — /arena_bottle',
    "arena_party": 'Host or join a party — /arena_party',
    "arena_spray": 'Spray money on the party — /arena_spray',
    "arena_hustle": 'Hustle for dirty money (heat) — /arena_hustle',
    "arena_heist": 'Heist crew menu — /arena_heist',
    "arena_heist_start": 'Start a co-op heist lobby — /arena_heist_start',
    "arena_heist_join": 'Join heist with a role — /arena_heist_join',
    "arena_heist_go": 'Run the heist — /arena_heist_go',
    "arena_rob": 'Rob a wallet (bank is safe, shields bite) — /arena_rob',
    "arena_snitch": 'Tip enforcement off (fee, raid odds, reward) — /arena_snitch',
    "arena_markets": 'Crypto/forex/stocks prices (24/7) — /arena_markets',
    "arena_buy": 'Buy an asset with clean money — /arena_buy',
    "arena_sell": 'Sell an asset (tax on profit) — /arena_sell',
    "arena_portfolio": 'Holdings and P&L — /arena_portfolio',
    "arena_property": 'Rent property — /arena_property',
    "arena_season": 'Season, leaderboard, archive — /arena_season',
    "arena_gov": 'Government menu — /arena_gov',
    "arena_citizen": 'Register as a citizen — /arena_citizen',
    "arena_offices": 'President/governors and terms — /arena_offices',
    "arena_nominate": 'Stand for office — /arena_nominate',
    "arena_vote": 'Vote in an election — /arena_vote',
    "arena_referendum": 'Referendums and laws (council barred) — /arena_referendum',
    "arena_tax": 'Current tax rate / holiday — /arena_tax',
    "arena_passport": 'Passport office (daytime) — /arena_passport',
    "arena_visa": 'Visa application (daytime) — /arena_visa',
    "arena_board": 'Devon Board game (24/7) — /arena_board',
    "arena_board_join": 'Join a board game — /arena_board_join',
    "arena_board_roll": 'Roll the dice — /arena_board_roll',
    "arena_board_buy": 'Buy the tile you landed on — /arena_board_buy',
    "arena_config": 'Group-admin arena config (preset/tz/windows/theme) — /arena_config',
    "arena_fun": "Today's fun: mini-game, event, theme, streak — /arena_fun",
    "arena_minigame": "Play today's generated mini-game — /arena_minigame",
    "arena_minigame_answer": 'Answer a mini-game (number, letter, or text) — /arena_minigame_answer',
    "arena_streak": 'Streak, next milestone, celebration card — /arena_streak',
    "arena_theme": 'Seasonal theme rotation (Neon/Royal/Lagos Pop) — /arena_theme',
    "arena_fun_event": "Today's generated fun event — /arena_fun_event",
    "arena_season_arc": 'This season generated tournament arc — /arena_season_arc',
    "arena_coop": 'Group co-op quest: everyone holds a clue — /arena_coop',
    "arena_duel": 'Head-to-head duel bracket — /arena_duel',
    "arena_fonts": 'Generated font pairing specimen — /arena_fonts',
    "arena_festival": 'Generated festival month — /arena_festival',
    "arena_chronicle": 'Your world generated history — /arena_chronicle',
    "arena_world_map": 'Districts and routes — /arena_world_map',
    "arena_design_audit": 'Design audit of today packet — /arena_design_audit',
    "arena_today": 'Today in your living world — /arena_today',
    "arena_claim": "Claim today's reward — /arena_claim",
    "arena_journey": 'Journey across your world — /arena_journey',
    "arena_poster": "Today's poster, design-audited — /arena_poster",
    'arena_quest': 'Starter/daily quest progress and claim buttons — /arena_quest',
    'arena_quickstart': 'One-tap onboarding: register, welcome bonus, starter quest, first-shift menu — /arena_quickstart',
    'arena_register': 'Register as a citizen of a state/region (welcome bonus, balanced assignment) — /arena_register',
    'arena_paycheck': 'Pending paycheck, payslips, claim wages — /arena_paycheck',
    'arena_promotion': 'Promotion ladder, level cap, cap pass / exam — /arena_promotion',
    'arena_depart': 'Depart (archive + grace; return restores you) — /arena_depart',
    'arena_return': 'Return from departure inside the grace window — /arena_return',
    'arena_land': 'Land office menu: districts, plots, rent — /arena_land',
    'arena_districts': 'Districts, scarcity, sold-out state, prices — /arena_districts',
    'arena_plots': 'Available plots in a district — /arena_plots',
    'arena_buyland': 'Buy a plot (or bulk/all) + stamp duty — /arena_buyland',
    'arena_build': 'Build/upgrade gemmine/oilrig/bungalow/duplex/mansion/safehouse/nightclub/hotel — /arena_build',
    'arena_buildall': 'Build on every eligible empty plot you own — /arena_buildall',
    'arena_giftland': 'Gift a plot (stamp duty) — /arena_giftland',
    'arena_sellland': 'List a plot for sale, or instant house buyback — /arena_sellland',
    'arena_buylisted': "Buy a member's listed plot (tax + stamp duty) — /arena_buylisted",
    'arena_myplots': 'Your plots, buildings, valuation, rent due — /arena_myplots',
    'arena_collectrent': 'Collect accrued rent (upkeep + tax withheld) — /arena_collectrent',
    'arena_blackmarket': 'Off-books deeds, permits, fence sales (heat) — /arena_blackmarket',
    'arena_landbarons': 'Biggest landlords by valuation — /arena_landbarons',
    'arena_landconfig': 'Group-admin land config (districts/tax/stamp) — /arena_landconfig',
    'arena_combat': 'Combat menu: boss, contracts, clash, ring, defence — /arena_combat',
    'arena_boss': 'Boss raid: scout a generated boss (HP/bounty) — /arena_boss',
    'arena_boss_join': 'Join the boss raid team — /arena_boss_join',
    'arena_boss_strike': 'Strike the boss (ammo, team synergy, MVP) — /arena_boss_strike',
    'arena_contracts': 'Hire bodyguards/mercenaries/PMC/safecracker, buy vest/ammo — /arena_contracts',
    'arena_armoury': "Armoury: today's prices, ATK/DEF loadout, expiry, vest/ammo stock and caps — /arena_armoury",
    'arena_hire': 'Hire/buy a contract (militant = mercenary); no kind opens the contracts menu — /arena_hire',
    'arena_troops': 'Recruit attack/defence troops — /arena_troops',
    'arena_clash': 'Citizen clash: troops/PMC/safecracker, losses — /arena_clash',
    'arena_ring': 'Scammer ring intel: surface a generated ring — /arena_ring',
    'arena_ring_join': 'Join the ring raid team — /arena_ring_join',
    'arena_ring_bust': 'Bust the scammer ring with your raid team — /arena_ring_bust',
    'arena_defense': 'Heist defence: arm a stance, resolve threats — /arena_defense',
    'arena_jail': 'Jail status, sentencing, charges, fines, ledger — /arena_jail',
    'arena_bail': 'Bail quote/pay/surrender (ally may pay); flames = council bail — /arena_bail',
    'arena_appeal': 'Appeal a sentence; council decides (separation of duties) — /arena_appeal',
    'arena_pardon': 'Request/grant/deny a pardon — /arena_pardon',
    'arena_council': 'Council roster + Council of Six Flames ledger/seats — /arena_council',
    'arena_decree': 'Council decree (Six Flames) or justice decree proposal/vote — /arena_decree',
    'arena_ticket': 'Support tickets: AI triage, queue, SLA, CSAT — /arena_ticket',
    'arena_bunker': 'Shelter Bunker: airlock, shelter, waitlist — /arena_bunker',
    'arena_safe': 'Personal Vault (bank; safe alias) vs Àpò Purse pocket: deposit/withdraw amount|all|half|percent, no fee — /arena_safe',
    'arena_offshore': 'Offshore accounts: jurisdictions, yield, caps — /arena_offshore',
    'arena_wire': 'Wires: quote-pinned fees, offshore settlement — /arena_wire',
    'arena_casino': 'Casino floor menu: slots, crash, odds books — /arena_casino',
    'arena_slots': 'Spin the slots (published RTP, progressive pool) — /arena_slots',
    'arena_odds': 'Odds books: disclosed overround, escrowed stakes — /arena_odds',
    'arena_crash': 'Crash rounds: committed point, auto-cashout — /arena_crash',
    'arena_rich_list': 'Rich List wealth ranking (published edition) — /arena_rich_list',
    'arena_news': 'Market news feed (regimes, shocks, briefings) — /arena_news',
    'arena_kingmakers': 'Kingmakers + Rich List: graduates and influence — /arena_kingmakers',
    'arena_world': 'Your place, pass, titles, council rank — /arena_world',
    'arena_register_world': 'Register; assigned a state — /arena_register_world',
    'arena_travel': 'Travel between regions/countries — /arena_travel',
    'arena_relocate': 'Move your home region — /arena_relocate',
    'arena_passport2': 'Passport issue/renew/status — /arena_passport2',
    'arena_visa2': 'Visa application — /arena_visa2',
    'arena_pass': 'Pass tiers: shifts, level cap, perks — /arena_pass',
    'arena_titles': 'Titles + hierarchy — /arena_titles',
    'arena_life': "Life Sim home: needs, cash, home, missions \u2014 /arena_life",
    'arena_life_needs': "Needs bars and care actions \u2014 /arena_life_needs",
    'arena_life_career': "Career tracks, shifts, promotion \u2014 /arena_life_career",
    'arena_life_study': "Skills and degrees \u2014 /arena_life_study",
    'arena_life_gigs': "Daily gig board + player-posted gigs \u2014 /arena_life_gigs",
    'arena_life_market': "Buy-and-resell market \u2014 /arena_life_market",
    'arena_life_home': "Homes, rent ladder, furniture, repairs \u2014 /arena_life_home",
    'arena_life_business': "Your business: staff, prices, till \u2014 /arena_life_business",
    'arena_life_transport': "Transport companies and rides \u2014 /arena_life_transport",
    'arena_life_bank': "Savings, bonds, central bank \u2014 /arena_life_bank",
    'arena_life_missions': "Daily hustle missions and streak \u2014 /arena_life_missions",
    'arena_life_gems': "Gem hunt \u2014 /arena_life_gems",
    'arena_life_politics': "Governor wage laws, central-bank politics \u2014 /arena_life_politics",
    'arena_empire': "Empire home (buttons + numbered) — /arena_empire",
    'arena_empire_work': "Work a generated shift (daytime) — /arena_empire_work",
    'arena_empire_paytax': "Pay accrued tax — /arena_empire_paytax",
    'arena_empire_transport': "Ride transport / fares — /arena_empire_transport",
    'arena_empire_garage': "Garage: buy/upgrade vehicle, renew licence — /arena_empire_garage",
    'arena_empire_promotion': "Promotion exam — /arena_empire_promotion",
    'arena_empire_quest': "Generated quest — /arena_empire_quest",
    'arena_empire_collect': "Collect pending + rent — /arena_empire_collect",
    'arena_empire_deposit': "Deposit to Personal Vault (bank) — /arena_empire_deposit",
    'arena_empire_land': "Global land board / sold-out — /arena_empire_land",
    'arena_empire_auction': "Land auctions (escrow) — /arena_empire_auction",
    'arena_empire_rentinfo': "Rent breakdown — /arena_empire_rentinfo",
    'arena_empire_pass': "Pass tiers — /arena_empire_pass",
    'arena_empire_checkout': "Pass checkout (fake Paystack) — /arena_empire_checkout",
    'arena_empire_bunker': "Diamond Strongroom — /arena_empire_bunker",
    'arena_empire_safe': "Personal Vault (bank)/pocket — /arena_empire_safe",
    'arena_empire_council': "Council of Six — /arena_empire_council",
    'arena_empire_decree': "Decrees — /arena_empire_decree",
    'arena_empire_hub': "Contracts, mine & arms board — /arena_empire_hub",
    'arena_empire_mercenary': "Hire mercenary — /arena_empire_mercenary",
    'arena_empire_vest': "Buy vest — /arena_empire_vest",
    'arena_empire_mine': "Mine ore + diamonds — /arena_empire_mine",
    'arena_empire_index': "Devon Index paper leverage — /arena_empire_index",
    'arena_empire_bail': "Bail / pardon — /arena_empire_bail",
    'arena_tournament': "Championship season: field, bracket, pool — /arena_tournament",
    'arena_tournament_enter': "Enter the championship — /arena_tournament_enter",
    'arena_tournament_withdraw': "Withdraw / forfeit — /arena_tournament_withdraw",
    'arena_tournament_bet': "Back an entrant (parimutuel) — /arena_tournament_bet",
    'arena_tournament_tactic': "Pick your match tactic — /arena_tournament_tactic",
    'arena_tournament_bracket': "Championship bracket — /arena_tournament_bracket",
    'arena_tournament_honours': "Hall of fame + career — /arena_tournament_honours",
    'arena_tournament_advance': "Play due rounds — /arena_tournament_advance",
    'arena_land_card': "Land card: district plot map, scarcity, your price — /arena_land_card",
    'arena_rich_list_card': "Rich List card: podium leaderboard — /arena_rich_list_card",
    'arena_tournament_card': "Tournament bracket card — /arena_tournament_card",
    'arena_canary': "Canary judge demo: sabotage, catch, repair — /arena_canary",
    'arena_dice': "Dice table: two-dice picks, disclosed edge — /arena_dice",
    'arena_carnival': "Arena Carnival — /arena_carnival",
    'arena_carnival_pass': "Arena Carnival Pass — /arena_carnival_pass",
    'arena_carnival_stalls': "Arena Carnival Stalls — /arena_carnival_stalls",
    'arena_carnival_games': "Arena Carnival Games — /arena_carnival_games",
    'arena_carnival_shows': "Arena Carnival Shows — /arena_carnival_shows",
    'arena_carnival_quest': "Arena Carnival Quest — /arena_carnival_quest",
    'arena_carnival_board': "Arena Carnival Board — /arena_carnival_board",
    'arena_carnival_advance': "Arena Carnival Advance — /arena_carnival_advance",
    'arena_guild': "Arena Guild — /arena_guild",
    'arena_guild_found': "Arena Guild Found — /arena_guild_found",
    'arena_guild_join': "Arena Guild Join — /arena_guild_join",
    'arena_guild_leave': "Arena Guild Leave — /arena_guild_leave",
    'arena_guild_treasury': "Arena Guild Treasury — /arena_guild_treasury",
    'arena_guild_quests': "Arena Guild Quests — /arena_guild_quests",
    'arena_guild_war': "Arena Guild War — /arena_guild_war",
    'arena_guild_diplomacy': "Arena Guild Diplomacy — /arena_guild_diplomacy",
    'arena_guild_board': "Arena Guild Board — /arena_guild_board",
    'festival_card': "Festival Card — /festival_card",
    'arena_moment_card': "Arena Moment Card — /arena_moment_card",
    'arena_saga': "This season's saga chapter — /arena_saga",
    'arena_saga_choose': "Take a saga stance — /arena_saga_choose",
    'arena_saga_rep': "Saga reputation & title — /arena_saga_rep",
    'arena_saga_npc': "Who in the saga remembers you — /arena_saga_npc",
    'arena_saga_history': "Past sagas — /arena_saga_history",
    'arena_seasonal': "Today in your living year: observance, generated event, theme \u2014 /arena_seasonal",
    'arena_seasonal_calendar': "Your year's holidays across every calendar you celebrate \u2014 /arena_seasonal_calendar",
    'arena_seasonal_next': "The next celebrations coming to your group \u2014 /arena_seasonal_next",
    'arena_seasonal_join': "Join today's generated seasonal event \u2014 /arena_seasonal_join",
    'arena_seasonal_random': "Claim today's random seasonal happening \u2014 /arena_seasonal_random",
    'arena_seasonal_stage': "Your seasonal stage, points and next stage \u2014 /arena_seasonal_stage",
    'arena_seasonal_titles': "Your titles and achievements (hidden stay hidden) \u2014 /arena_seasonal_titles",
    'arena_seasonal_board': "Seasonal board: stages, titles, celebrations joined \u2014 /arena_seasonal_board",
    'arena_christmas_eve': "The Christmas Eve Carnival in your timezone and theme \u2014 /arena_christmas_eve",
    'arena_seasonal_arc': "Generated multi-day festival arc: chapters, quest chain, advance today's chapter \u2014 /arena_seasonal_arc",
    'arena_seasonal_combo': "When holidays coincide: today's fused combo celebration, join it \u2014 /arena_seasonal_combo",
    'arena_seasonal_personal': "Personal days your group keeps: birthdays, anniversaries, celebrate \u2014 /arena_seasonal_personal",
    'arena_seasonal_economy': "Seasonal economy today: market price bends and guild bonus \u2014 /arena_seasonal_economy",
    'arena_seasonal_countdown': "Countdown and anticipation notices in your living year \u2014 /arena_seasonal_countdown",
    'arena_seasonal_chain': "Your random-event chain across days; claim today's link \u2014 /arena_seasonal_chain",
    'arena_seasonal_traditions': "Which calendars this group lives by (room admins toggle) \u2014 /arena_seasonal_traditions",
    'design': "Design/UX home: identity, cards, audit, benchmark, preview, tokens, checklist \u2014 /design",
    'design_identity': "This room's visual identity: palette, fonts, motif, season \u2014 /design_identity",
    'design_card': "Compose a rich card for this room (fake sender) \u2014 /design_card",
    'design_audit': "Accessibility audit of text (or a sample card) \u2014 /design_audit",
    'design_benchmark': "Design benchmark vs Empire/LifeSim/RichCards archetypes \u2014 /design_benchmark",
    'design_preview': "Preview the composed card on a platform (fake sender) \u2014 /design_preview",
    'design_tokens': "House Marks design tokens for a theme/season, with audit \u2014 /design_tokens",
    'design_checklist': "Surface audit checklist, proven or unknown \u2014 /design_checklist",
    "card": "labelled creative payment-style card preview — /card <amount> <currency> [note…]",
    "create": "procedural creation, no generation model: a brief becomes a description her renderers execute, inspect and repair — /create [scene|motion] <brief>",
    "awoo": "reaction GIF: awoos at them — /awoo [@someone] or as a reply",
    "baka": "reaction GIF: calls them a baka — /baka [@someone] or as a reply",
    "bite": "reaction GIF: bites them — /bite [@someone] or as a reply",
    "blush": "reaction GIF: blushes at them — /blush [@someone] or as a reply",
    "bonk": "reaction GIF: bonks them — /bonk [@someone] or as a reply",
    "bored": "reaction GIF: yawns at them — /bored [@someone] or as a reply",
    "bully": "reaction GIF: bullies them — /bully [@someone] or as a reply",
    "cringe": "reaction GIF: cringes at them — /cringe [@someone] or as a reply",
    "cry": "reaction GIF: cries beside them — /cry [@someone] or as a reply",
    "cuddle": "reaction GIF: cuddles them — /cuddle [@someone] or as a reply",
    "dance": "reaction GIF: dances with them — /dance [@someone] or as a reply",
    "facepalm": "reaction GIF: facepalms at them — /facepalm [@someone] or as a reply",
    "feed": "reaction GIF: feeds them — /feed [@someone] or as a reply",
    "glomp": "reaction GIF: glomps them — /glomp [@someone] or as a reply",
    "handhold": "reaction GIF: holds hands with them — /handhold [@someone] or as a reply",
    "handshake": "reaction GIF: shakes hands with them — /handshake [@someone] or as a reply",
    "happy": "reaction GIF: smiles at them — /happy [@someone] or as a reply",
    "highfive": "reaction GIF: high-fives them — /highfive [@someone] or as a reply",
    "hug": "reaction GIF: hugs them — /hug [@someone] or as a reply",
    "kiss": "reaction GIF: kisses them — /kiss [@someone] or as a reply",
    "laugh": "reaction GIF: laughs at them — /laugh [@someone] or as a reply",
    "lick": "reaction GIF: licks them — /lick [@someone] or as a reply",
    "nom": "reaction GIF: noms them — /nom [@someone] or as a reply",
    "pat": "reaction GIF: pats them — /pat [@someone] or as a reply",
    "poke": "reaction GIF: pokes them — /poke [@someone] or as a reply",
    "pout": "reaction GIF: pouts at them — /pout [@someone] or as a reply",
    "shrug": "reaction GIF: shrugs at them — /shrug [@someone] or as a reply",
    "slap": "reaction GIF: slaps them — /slap [@someone] or as a reply",
    "sleep": "reaction GIF: sleeps beside them — /sleep [@someone] or as a reply",
    "smile": "reaction GIF: smiles at them — /smile [@someone] or as a reply",
    "smug": "reaction GIF: looks smug at them — /smug [@someone] or as a reply",
    "stare": "reaction GIF: stares at them — /stare [@someone] or as a reply",
    "thumbsup": "reaction GIF: gives them a thumbs up — /thumbsup [@someone] or as a reply",
    "tickle": "reaction GIF: tickles them — /tickle [@someone] or as a reply",
    "wave": "reaction GIF: waves at them — /wave [@someone] or as a reply",
    "wink": "reaction GIF: winks at them — /wink [@someone] or as a reply",
    "yeet": "reaction GIF: yeets them — /yeet [@someone] or as a reply",
    "joke": "a joke from her sources — /joke",
    "dadjoke": "a dad joke — /dadjoke",
    "progjoke": "a programming joke — /progjoke",
    "chuck": "a Chuck Norris fact — /chuck",
    "fact": "a random fact — /fact",
    "fact2": "the fact of the day — /fact2",
    "catfact": "a cat fact — /catfact",
    "numfact": "a fact about a number — /numfact [n]",
    "advice": "a slip of advice — /advice",
    "quote": "a quote + its author — /quote",
    "dog": "a dog picture, attached — /dog",
    "cat": "a cat picture, attached — /cat",
    "fox": "a fox picture, attached — /fox",
    "meme": "a meme, attached (family-safe draw) — /meme",
    "riddle": "a riddle; the answer is held — /riddle · /riddle answer",
    "8ball": "ask the Magic 8-Ball — /8ball [question]",
    "choose": "she picks one of your options — /choose a or b",
    "activity": "something to do — /activity",
    "pokemon": "a Pokémon record + artwork — /pokemon [name|number]",
    "history": "on this day in history — /history [date]",
    "nasa": "NASA's picture of the day — /nasa",
    "calc": "arithmetic, checked evaluator — /calc 2 + 3 * 4",
    "qcard": "make a quote card image of a message — /qcard Ada | we ship at dawn",
    "canvasquote": "quote card, census skin of /qcard — /canvasquote Ada | the words",
    "iqc": "quote card, census skin of /qcard — /iqc Ada | the words",
    "wndwqute": "quote card, census skin of /qcard — /wndwqute Ada | the words",
    "meme2": "a meme-style caption card — /meme2 Ada | it works on my machine",
    "fakemsg": "a styled fake-message card — /fakemsg ttc Ada | first!",
    "fakettc": "a TikTok-comment style card — /fakettc Ada | this is the one",
    "nokiamsg": "an SMS-chat style card — /nokiamsg Ada | come home early",
    "fakeff": "a game-profile style card — /fakeff ShadowFox | booyah tonight",
    "fakeffduo": "a two-speaker exchange card — /fakeffduo Ada | push mid | Bola | on my way",
    "ffgirl": "a game-profile style card — /ffgirl Luna | clutch or kick",
    "removebg": "cut a photo's background out — reply to it with /removebg",
    "imgedit": "edit a photo in chat — /imgedit filter vintage · crop square · meme top | bottom · or free text",
    "productshot": "shop-ready product photo — reply to a product photo with /productshot sku ANK-01 price ₦12,500",
    "flyer": "promo flyer for a shop product — /flyer ankara dress | 20% off template=sale",
    "qr": "make a QR code — /qr <text>; decode one — /qr read as a reply",
    "ocr": "read the text out of a photo — reply to it with /ocr",
    "shorturl": "shorten a link, destination shown — /shorturl <url>",
    "unshorten": "see where a link really lands — /unshorten <url>",
    "bible": "look up a passage — /bible John 3:16 · /bible search love",
    "couplepp": "a matched pair of profile pictures from one artwork — /couplepp",
    "pp": "alias of /couplepp",
    "mock": "render a mock chat screen (WhatsApp · Telegram · Messenger · Snapchat · iMessage · SMS · Instagram) as a photo — /mock demo telegram",
    "fonts": "browse her stocked font library — /fonts · /fonts search serif · /fonts info Inter",
    "archive": "archive a chat on your account — /archive [chat name]",
    "unarchive": "unarchive a chat — /unarchive [chat name]",
    "mutechat": "mute a whole chat — /mutechat [chat name]",
    "unmutechat": "unmute a chat — /unmutechat [chat name]",
    "readchat": "mark a chat read — /readchat [chat name]",
    "unreadchat": "mark a chat unread (WhatsApp; Telegram can't) — /unreadchat",
    "star": "star the replied message (WhatsApp) — /star as a reply",
    "unstar": "unstar the replied message — /unstar as a reply",
    "forward": "forward the replied message to another chat — /forward <chat> as a reply",
    "relay": "post this everywhere — forward one message to WhatsApp groups + Telegram channels at once, attribution kept — /relay <chat> [| <chat> …] [| live] as a reply",
    "radar": "status radar — who posts, who went quiet, running themes from the status/story vault — /radar [today|<N>d|<name>]",
    "contact": "everything between you and one contact — messages, statuses, calls, media, groups — /contact <name|@handle|id>",
    "unsend": "delete your own message for everyone — /unsend as a reply",
    "edit": "alias of /editmsg — /edit <new text> as a reply",
    "editmsg": "edit your own message — /editmsg <new text> as a reply",
    "antiedit": "edit recovery: originals of edited DMs, held for you — /antiedit [on|off]",
    "block": "block a person on your account — /block <number/@user>",
    "unblock": "unblock a person — /unblock <number/@user>",
    "anticall": "reject incoming WhatsApp calls as you; reply to a video with /anticall set to choose your clip — /anticall [on|off|set|video off], /anticalloff",
    "autoread": "mark incoming DMs read as you — /autoread [on|off]",
    "onlineusers": "who is online in this group — /onlineusers [page]",
    "tagadmins": "mention this group's admins only — /tagadmins [text]",
    "listadmins": "who admins this group (nobody pinged) — /listadmins",
    "getpp": "fetch a profile picture — getpp (reply) · /getpp @handle|number|group",
    "autotyping": "typing pulse when a DM lands — /autotyping [on|off]",
    "alwaysonline": "keep your account showing online — /alwaysonline [on|off]",
    "autoviewstatus": "view contacts' statuses as you — /autoviewstatus [on|off]",
    "autodl": "auto-download supported media links posted in chat — /autodl [on|off]",
    "autoreact": "react ❤️ to incoming DMs as you — /autoreact [on|off]",
    "pmblocker": "block anyone who DMs you — /pmblocker [on|off]",
    "autobio": "live clock in your About/bio — /autobio [on|off]",
    "autovv": "view-once auto-forwarded to your self-chat — /autovv [on|off]",
    "disappear": "a chat's disappearing-messages timer — /disappear 7d",
    "fade": "one message that deletes itself — fade 30 the words (or reply to media)",
    "setprefix": "extra command prefix beside / — setprefix ! (then !help works; reset clears)",
    "echo": "repeat your words into this chat — echo the words",
    "statusmention": "WhatsApp status mentioning people — statusmention @number the words",
    "statusreact": "react to contacts' statuses as you — /statusreact [on|off]",
    "viewonce": "see a view-once sent to you — it was kept in your vault; /viewonce [n]",
    "vv": "short form of /viewonce — /vv [n]",
    "poststatus": "post a status/story as you — /poststatus [text]",
    "gstatus": "post a GROUP status as you — /gstatus [text] · /gstatus to <group> [text]",
    "statusaud": "who your WhatsApp status goes to — read it or set it — /statusaud [contacts|except Name, +234…|only Name, +234…]",
    "statusviewers": "who has viewed your WhatsApp status — /statusviewers [status id]",
    "chanstory": "post to a channel you admin, as you — /chanstory channel [text]",
    "channeltexts": "a channel's stored texts as a file — /channeltexts channel [--days N] [--format txt|md|csv] [--pull]",
    "convtexts": "a DM's or group's messages as a file — /convtexts [conversation] [--days N] [--format txt|md|csv] [--pull [N]] (bare lists every channel + group to pick)",
    "convtxt": "alias of /convtexts — bare /convtxt lists every channel + group (buttons + numbered picks), picking one pulls its texts as a file",
    "joinlink": "join a WhatsApp group through its invite link, as you — /joinlink link or code",
    "newgroup": "create a Telegram group as you — /newgroup title",
    "newchannel": "create a Telegram channel as you — /newchannel title",
    "leave": "leave a group or channel as you — /leave [chat name]",
    "banchecker": "honest ban signals: your accounts, or a number's registration — /banchecker [number]",
    "gcstatus": "this group's real stats, sources labeled — /gcstatus",
    "statusinfo": "alias of /gcstatus",
    "pollres": "a poll's current results, from the message — /pollres as a reply",
    "myprofile": "your WhatsApp or Telegram name, about and photo (Telegram: username too) — read or set them — /myprofile [name|about|photo|username] …",
    "privacy": "your WhatsApp or Telegram privacy settings — read or set one — /privacy [category value]",
    "addcontact": "add a person to your Telegram contacts by number — /addcontact Name | +number",
    "makepoll": "post a native WhatsApp poll in this chat — /makepoll Question | Option | Option",
    "sendloc": "drop a location pin in this chat, named if you name it — /sendloc 6.5244, 3.3792 [| Place | Address]",
    "sendcontact": "share a saveable contact card in this chat — /sendcontact Name | +number",
    "find": "search this chat's messages for words — /find the gate code",
    "findall": "search every chat on this surface for words — /findall invoice",
    "searchall": "search every chat on every surface for words — /searchall invoice",
    "sendlater": "queue a message to land later in this chat (personal Telegram) — /sendlater +2h the words",
    "deletechat": "delete a conversation outright, as you (personal Telegram) — /deletechat [chat name]",
    "clearhistory": "wipe a chat's history but keep the chat (personal Telegram) — /clearhistory [chat name]",
    "botprofile": "a Telegram bot's own name and descriptions — read or set them in the bot's chat — /botprofile [name|description|short] …",
    "invoice": "charge Telegram Stars through the bot — an invoice in this chat or a pay link — /invoice Title | Description | 50",
    "labels": "your WhatsApp labels — read them, or manage by number — /labels [new|rename|delete|chat|msg …]",
    "catalog": "your WhatsApp product catalog — read it, or write by number — /catalog [add|edit|del …]",
    "broadcast": "WhatsApp broadcast lists — the honest answer on what a linked device can do — /broadcast",
    "wpay": "WhatsApp Pay — the honest answer on what a linked device can do — /wpay",
    "vcf": "export this group's people as a contacts file, each number with its name — /vcf",
    "tagall": "mention every member (chunked, capped at 100) — /tagall [text]",
    "hidetag": "mention every member, names hidden — /hidetag [text]",
    "fakequote": "reply under a fabricated quote (WhatsApp) — /fakequote words | reply",
    "antitag": "mass-tags of you flagged to your DM — /antitag [on|off]",
    "pulse": "briefing slots — status=health, config=editable settings, set/add/remove/rename/voice/on/off/policy edits, run/catchup any slot; anchor|confirm|drift|adopt report the timezone anchor",
    "motivation": "daily motivation — armed rolls, a piece now, or recent pieces",
    "osint": "read-only public-intel: reports, campaigns, graph",
    "dns": "DNS records, zero dependencies",
    "scan": "port scan (own infra) · exposure-audit a URL",
    "audit": "security audit of a repo — secrets, deps, patterns + disclosure draft",
    "whois": "domain registration data (RDAP)",
    "ports": "what is listening on this machine",
    "code": "the coding bot — draft→run→fix to a real acceptance",
    "py": "run python sandboxed (sessions: -s name)",
    "devon": "the autonomous dev agent — plans tools, runs, digests, replies",
    "general": "the general agent — brain-directed, unscoped, full harness or mission",
    "swarm": "parallel devon agents + fusion",
    "task": "queued instructions she runs and reports on",
    "gen": "generate a validated automation script of a kind (bare /gen lists the kinds)",
    "data": "training data: mine / list / fetch HF sets",
    "evolve": "self-improvement, test-gated (propose|apply|revert|publish)",
    "upgrade": "research→approve→evolve: review tickets, preview patches, approve/deny",
    "arena": "content/PvP/living-world arena by verb — /arena menu|checkin|challenge|raid|run …",
    "trial": "trial-account signups, stored encrypted — /trial assist <p> [force-new] [name-shape=disposable]",
    "remember": "store something in long-term memory",
    "recall": "what she remembers (top 5)",
    "forget": "delete a memory",
    "memories": "memory system — dashboard, health, tombstones, weights, people",
    "spend": "log a spend, e.g. /spend 5k on transport",
    "budget": "set/list monthly budgets, e.g. /budget set food 50k",
    "spending": "spending summary vs budgets (/spending week|month)",
    "mandate": "spending mandates: /mandate issue <scope> <per-txn> [per-day] [days] | list | revoke <id> | stop all",
    "train": "training plans: /train plan <goal> [equipment] [weeks] | today | readiness | log [completed|skipped] [rpe] | list",
    "form": "form check: /form analyze <video> <exercise> | gait <video> | movements | apply <id>",
    "film": "film study: /film analyze <video> <game> [exercise] | games | fingerprint [game] | list [game] | export <id>",
    "graph": "knowledge graph: /graph add <type> <label> | link <from> <to> <type> | disrupt <id> [note] | show [id] | breaks <id> | path | sync",
    "planning": "unified planning: /planning status | alerts | graph | route | eta | congestion | whatif <decision> | <opt1; opt2> | logistics <name> | <origin> | <destination> | <weight_kg> | montecarlo | pert | calibration | failures (owner-only)",
    "challenge": "photo-proof challenges + streaks + squads: /challenge …",
    "room": "live audio rooms: /room … — host → speakers → hand-raise → listeners",
    "scam": "general scam assessment — /scam assess <message> | listing | status | caps",
    "scamcheck": "Nigerian rental scam check — six automated checks",
    "passport": "verify-once rental passport — reusable tenant profile (owner only)",
    "truecost": "true rental move-in cost from listing text (owner only)",
    "value": "DIY property valuation — value range with confidence band + comparables",
    "valuepick": "refine a value estimate from picked comparables",
    "audio": "transcript-as-timeline audio editing (owner only)",
    "overview": "interactive audio overviews — the podcast you can talk to (owner only)",
    "character": "conversational story characters — talk to them in character (owner only)",
    "charagent": "persistent character agents — converse, remember, play games",
    "audiobook": "EPUB → audiobook, one click, with store disclosure (owner only)",
    "watch": "persistent match alerts — saved listing searches",
    "trigger": "Devon's automations — triggers she creates, lists and fires (owner only)",
    "sync": "multi-device replication — push/pull/preview/namespaces (owner only)",
    "aeo": "AEO/GEO visibility tracking — share of answer (owner only)",
    "send": "self-hosted send layer — campaigns, queue, bounce handling (owner only)",
    "leads": "comment → DM → lead loop — keyword triggers, lead CRM (owner only)",
    "shop": "shop profile + business authority — shop facts and what Devon may decide vs must ask (owner only)",
    "brief": "SERP-derived content brief — keywords, questions, angles (owner only)",
    "content": "brief-first pipeline — score, predict, schedule (owner only)",
    "guardrails": "rule-based ad-spend guardrails — pause/scale rules, mandate-gated (owner only)",
    "competitor": "no-access competitor intel — pillars, cadence, engagement, AEO face-off (owner only)",
    "cost": "transparent spend — 'this answer cost $X' footer, today's spend, research budgets (owner only)",
    "think": "explicit multi-step reasoning with the full trace",
    "benchmark": "how sharp the system is right now (reasoning|planning|tool_use|self_correction)",
    "redteam": "attack my own loop in a sandbox and report the holes",
    "predict": "prediction pit — call a d100 roll, win 2x (unlock: beat challenges)",
    "miniapp": "group mini-apps: polls, quizzes, shared expenses, RSVPs + carpool/rota/market/league/split",
    "party": "group parties: /party new <title> | start | request | vote | trivia | wall | end (+ quick)",
    "ajo": "rotating savings circles: /ajo new <amount> <name> | join | pay | payout | balance",
    "panel": "persistent live-data panels: track fitness, finance, … and ask questions",
    "game": "the social game engine — 51 games, DM + group + channel, with economy and leaderboards",
    "math": "math class — adaptive maths problems, duels, streaks, leaderboard",
    "skill": "learnable battle skills — martial arts for the arena (/skill learn <name>, /skill combos)",
    "title": "earnable titles — flair with battle buffs (/title set <name>)",
    "stats": "RPG attributes — strength/stamina/mana/intelligence (/stats)",
    "gift": "send coins, gear, or items to another player (/gift @name 100)",
    "mind": "the core mind — routes a natural-language goal to the right organ (inspectable)",
    "wordchain": "word chain — last letter becomes first",
    "hangman": "hangman — guess the word before the board is full",
    "numberguess": "number guess — narrow the range until you hit it",
    "two_truths": "two truths and a lie — vote for the lie",
    "wyrr": "wyrr — the house poses, the table picks",
    "spy": "spy — everyone gets a word but one of you lies",
    "auction": "auction — bid points for the block",
    "trivia": "trivia royale — timed trivia showdown",
    "mafia": "mafia — town vs mafia with a night phase",
    "king": "king of the hill — climb and defend",
    "story": "story chain — one sentence each, the story grows",
    "rpg": "rpg adventure — a shared dungeon crawl",
    "market": "market game — buy low, sell high over 10 rounds",
    "duel": "quiz duel — one-on-one rapid fire (combat is /pvp)",
    "quizduel": "quiz duel — alias of /duel",
    "case": "the case — a cooperative investigation",
    "world": "world — a continuing town that just grows",
    "escape": "escape room — 4 locks, break out together",
    "political": "political — 3 elections, be mayor (groups)",
    "tts": "speak text, send as a voice note",
    "speak": "neural voice note of your text",
    "bet": "sports bet analyst: ensemble ML odds analysis + Kelly stakes",
    "desk": "betting desk: crash pattern lab, verdicts library, timed signal calls — trading is /trade",
    "markets": "markets desk: BTC/stocks pattern lab, verdicts library, timed signal calls",
    "pattern": "pattern study: plain-words market patterns proven against history, watched live",
    "apk": "ApkForge: land, dissect, learn from and diff APKs",
    "re": "Reverse engineering: evidence-led static inspection of binaries",
    "pump": "pump.fun intelligence desk: dossiers, de-rug gate, graded signal calls, ranked board + open-call tracking",
    "weather": "live weather: now, forecast, hourly, alerts, places, compare, USA overview",
    "places": "food/hotels/places search (OSM federation, owner policy; booking spend-gated)",
    "food": "restaurants search — /places food",
    "hotels": "hotels search — /places hotel (booking spend-gated)",
    "personal_health": "your health organ read-only: status, summary, readiness, week, search (owner-only; logging is /health)",
    "personal_finance": "your personal ledger read-only: summary, budgets, goals, search (owner-only; not /finance market)",
    "tz": "timezone conversion + your labeled local time",
    "map": "Devon Atlas: render installed map packs as photos, find places locally, route on the local road graph, share your live location under consent, draw your own saved overlays, save where you're standing as a personal mark — /map packs | /map find <name> | /map view <lat,lon> [zoom] | /map route <from> to <to> | /map share <chat> <minutes> | /map overlay show <name> | /map mark <label> | /map marks",
    "stt": "transcribe an audio file",
    "look": "screen-reader analysis of a screenshot (sees pixels)",
    "imggen": "Devon's own image studio: native diffusion, upscale, training",
    "outfit": "change the clothes in a photo — /outfit <what to change> on a photo",
    "poster": "finished poster in one call: generated art + exact typography — /poster <art prompt> :: <title> [:: <line>]",
    "trellis": "one photo -> a textured GLB (TRELLIS.2) — /trellis <image path-or-url> [out]",
    "unirig": "any mesh -> a rigged character (UniRig) — /unirig <mesh path-or-url> [out]",
    "blender": "steer the live Blender session — /blender status | scene | look | code <bpy> | import <glb|fbx>",
    "mocap": "motion-capture state + the VTuber rig — /mocap status | rig list | rig load | rig pose | rig render | rig drive <bvh> | kinect record <out.mkv> | kinect playback <file.mkv> | kinect status",
    "cloudcam": "streamed point clouds — /cloudcam start | status | tick | export | render",
    "live": "one live run of mocap + rig + cloudcam, through named states — /live create | start | tick | run | stop | export",
    "project": "scene projects — one directory tying scenes, takes, rigs and assets together — /project create | open | validate | add-scene | bind-show",
    "facemcap": "ARKit LiveLink CSV facial capture, as face takes — /facemcap load | list | status | drive | frame | export | render | attach",
    "facemesh": "MediaPipe Face Mesh capture, as face takes — /facemesh capture | landmarks | status",
    "g2p": "pronounce English words in Arpabet — /g2p <word> | status | tiers | load | override",
    "sentence": "sentence tokenization + segmentation for TTS input — /sentence <text> | tokens <text>",
    "vtuber": "a scripted character performance on a stage — /vtuber character | act | perform | cue | live | status | tick | stop",
    "smarthome": "smart home devices — WeMo + Z-Wave — /smarthome discover | status | on | off | toggle | subscribe | health",
    "camwall": "IP cameras wall — constantly refreshing cameras — /camwall load | status | start | export | serve",
    "env": "environment variables, read-only — /env get | list | check | status | dotenv",
    "robot": "robot daemon — drive, map, localize — /robot drive 100 100 2 | scan | map | localize",
    "kinect": "Azure Kinect probe — SDK, devices, frames — /kinect status | probe [frames N] | info | parity",
    "hardware": "the whole box — Kinect, robots, serial ports, host — /hardware status | probe [frames N] | kinect | robot",
    "mesh": "device mesh — nodes + task queue — /mesh nodes | dispatch <type> | poll <node-id> | pending",
    "hubserver": "device hub server (not the MediaHub) — /hubserver status | config | serve | stop",
    "native": "C++ kernels vs fallback — /native status | build | benchmark",
    "offline": "offline queue + matrix + sync — /offline status | queue | matrix | sync",
    "devonos": "Devon's OS kernel — /devonos status | services | health | snapshots | snapshot",
    "powerplan": "power-aware scheduling — /powerplan status | scheduler | enqueue | deferred | tick",
    "sysprofile": "live system profile — /sysprofile [line | refresh | gaps | live]",
    "image": "look up an image (format, dims, seen-before) — or generate one from a prompt",
    "lens": "reverse image search",
    "schedule": "cron-style in-process jobs — add/list/run, or 'cron <expr>' to inspect an expression",
    "db": "inspect the database (tables|schema|query|counts)",
    "storage": "storage dashboard — DB/WAL, migrations, both backups, blobs, disk; check/vacuum/prune (owner-only)",
    "artifact": "saved artifacts: list, info, search bodies, send (or convert) one, export bundles",
    "goals": "goal classes board: goals by domain class, measured vs self-reported progress, briefing/review/focus",
    "careers": "career pipeline: applications by stage, next actions with due dates, stale/overdue called out",
    "recruit": "recruitment: per-vacancy jobs with their own queue, scraper, stats and CV flow — tiered candidates on the /recruit status board",
    "ticket": "ticket relay: Discord tickets filed as GitHub issues, both ways — replies here go to the issue, issue comments come back here",
    "triage": "issue triage over tracked GitHub repos — mirror, duplicate groups, type + P0–P4, work rank, decisions you answer",
    "wiki": "Devon's wiki — durable knowledge pages: create, read, search, link, revise, put on the board",
    "datasci": "data-science workspace: load, describe, query, plot datasets — pandas analysis with charts she can send",
    "drafts": "post drafts awaiting your review: the batch board, per-draft cards, post/discard the one you name",
    "ideas": "raw ideas, grown: capture verbatim, develop into a goal, a draft, a mission, or park with a trigger",
    "day": "your day record: tell it what you did, see the day whole, and make draft posts from it",
    "media": "media system status: every sub-engine, backends present/missing with fixes, write caps",
    "explore": "video exploration: the field she fetches from, watched — sweeps, trend claims with their basis, candidate standings",
    "calendar": "the unified content calendar: drafts waiting, what's due, and your series in order",
    "repurpose": "one asset, other forms: posted drafts, day records and shorts re-drafted through the cell",
    "engage": "replies & comments on your posts, read back and triaged: what needs you, reply drafts through /drafts",
    "cases": "outcome cases for forgotten work — evidence trails, re-checks, acknowledgements",
    "runs": "the live-work ticket board: delegations, missions, jobs, browser/media runs + healing tickets — full detail, field coverage, receipted stops",
    "jobs": "background chat jobs: long verbs run here behind one ack — status, cancel, collect the result",
    "craft": "the craft cooperative board: capability levels derived from records, pack states, open items — coverage detail, read-only intake previews, per-field claim status, and run to open contracts onto a mission",
    "webgame": "autonomous web-game farming (Life Sim): mint, qualify and gift the bonus to a target handle — status, start/stop, slots with no hard cap",
    "worldmodel": "the world model board: versioned facts with provenance (observed / inferred / proposed / unverified), fed as work settles — stale facts labelled, empty areas never claimed",
    "glossary": "translation glossaries: every named glossary with per-scope counts, the entries, and add/replace/remove through the store",
    "read": "long outputs in the reader: page through them, contents, the HTML, PDF and EPUB editions and the raw download — nothing truncated",
    "api": "external API connectors (weather, fx, github, …)",
    "connectors": "manage the service connectors: list, status, connect, disconnect, health, search, describe, categories, limits",
    "integrations": "the integrations index: email, calendar, smart home, twin, shopping, routines, voice, market, payments — honest backend state",
    "connect": "connect a service from chat: /connect github hands the token over silently",
    "keys": "hand API keys over in chat (validated, live): /keys set numverify|dehashed|intelx|truecaller|leakcheck|groq|openrouter|venice|anthropic|deepseek|gemini|openai|huggingface|hf_serverless",
    "shorts": "short-form content empire: make, queue, post vertical videos",
    "animato": "Animato Studio: spark an idea into a finished video, posted or exported",
    "clip": "trendclip: cut a trending video into a vertical clip (local transcribe + scored moments)",
    "trend": "what's hot: trending videos for any topic, ranked by views-per-hour",
    "trendops": "trend-driven video editing: cut footage to a trending format",
    "notion": "Notion databases, rows, and page creation",
    "gcal": "Google Calendar agenda, search and event creation",
    "trello": "Trello boards, lists, cards — create cards",
    "proxy": "proxy lab: status|test|set|scrape|refresh|health|pool|pick|affinity|rotate|rotate-probe|rotate-pick|schedule|ssh",
    "record": "capture actions into a macro",
    "macro": "replay a recorded macro",
    "file": "send a file to any live chat",
    "files": "the file class: shelve, pack, unpack, send, ingest, exhibit",
    "publish": "md→pdf/html and send",
    "notify": "recent alerts",
    "proactive": "proactive push sends: switches + delivery states",
    "mission": "mission progress + ETA + stall reasons",
    "skills": "the flat-file skillbook + executable skill packages: /skills lists it, /skills show <id> reads one, /skills search routes a task, drafts + promote manage distilled skills, /skills distill writes a draft, /skills inventory|doctor|vet is the read-only skill ward, learn|improve|methods retains proven methods (5 uses + 2 improvements graduates a draft), scout vets candidate repos advisory-only, /skills pkg list|run|dry|bench|tickets manages packages",
    "intake": "link intake: /intake <link> classifies YouTube/X/Reddit/GitHub/Bilibili/Xiaohongshu/web links, strips tracking, and shows which Devon seam would serve each — or honestly that none is wired yet; read-only, no cookies, duplicates brief once",
    "xread": "login-free public X read: /xread <post link> reads author/text/counts/media/links via public mirrors, /xread @handle reads the profile; no cookies, no key, no login, unavailable said plainly",
    "calldesk": "WhatsApp call desk: /calldesk status/place/answer/reject/hangup/routes — exactly-once call states, anticall/allowlist, baileys-voip/meowcaller route plan; voip leg honestly unavailable until installed",
    "skilldoctor": "the skill ward: /skilldoctor scans installed skill roots read-only for leaked secrets, dangerous instructions, duplicates, broken skills and context bloat; /skilldoctor <path> vets one candidate before install; advisory only, never blocks the owner",
    "plugin": "the plugin system: /plugin lists installed plugins, /plugin status|info|enable|disable|install|remove|run|sync|commands|tools|marketplace|review manages them and what they contribute",
    "plugins": "alias of /plugin — installed plugins and their contributed commands/tools",
    "delegate": "accountable delegation: /delegate lists work contracts + verification state, /delegate show <id> reads the claim ledger, /delegate spawn <role> <goal> runs a roster subagent async, /delegate collect <run> brings the result back",
    "workflow": "saved, reviewable workflow scripts: /workflow <task> drafts a script, saves it, shows it, and queues it — the scheduler runs it in the background and delivers the summary here; /workflow run <name> re-runs a saved script",
    "plan": "survey-first planning: /plan <task> surveys the real code, saves the Implementation Plan, shows it, and runs it at once — no approval wait; /plan list shows saved plans, /plan show <id> renders one, /plan cancel <id> stops a running one",
    "grill-me": "an honest roast from your own records: saved plans, the commitment ledger, live runs — every line names a real record",
    "computer": "her own desktop: /computer shows sessions + gate, open starts one, view sends the live frame, watch streams it live, takeover/handback and the sticky stop are the owner's hands",
    "host": "the host machine itself — /host processes | services | clipboard | notify | volume | brightness | display | settings | camera | mic (every capability honest about availability)",
    "installed": "installed apps on this machine: /installed lists the inventory (registry/.desktop/bundles/PATH) with its scan age, search narrows it, launch/focus/kill act through the computer organ",
    "email": "mailbox (Gmail): inbox/search/read/thread + triage + draft queue; sends need your explicit 'send it'",
    "gmail": "alias of /email — the owner's mailbox over Gmail",
    "mail": "alias of /email — the owner's mailbox over Gmail",
    "inbox": "alias of /email — bare /inbox lists the inbox",
    "features": "feature toggles (arena, vision, search, …)",
    "list": "this catalog — every executable command, categorized",
    "help": "the full help: catalog, per-command pages, topics, search by intent",
    "mylist": "your personal song list — shuffle, similar, remove (per user, unlimited)",
    "save": "reply to a song to save it to your personal list",
    "music": "compose a real song: lyrics + chords + playable MIDI",
    "play": "media player: queue + transport; /play stations <place> live radio",
    "anime": "anime lookup — record, score, episodes, cover (AniList + MAL)",
    "manga": "manga lookup — record, score, chapters, cover",
    "anichar": "anime character lookup — who they are, their picture",
    "charpic": "a random anime character picture",
    "staff": "staff lookup — voice actors, directors, their work",
    "studio": "studio lookup — record + best-known works",
    "episodes": "a title's episode list + guide",
    "animechars": "a title's cast",
    "trailer": "a title's trailer (watch it via /video)",
    "streaming": "legal watch links on a title's record",
    "animereview": "scores + community reviews for a title",
    "genres": "the genre list on file",
    "genre": "top anime in one genre",
    "topanime": "highest-scored anime of all time",
    "topmanga": "highest-scored manga of all time",
    "popular": "most popular anime (or manga) right now",
    "trending": "trending anime (or manga) right now",
    "airing": "airing now, with next-episode countdowns",
    "upcoming": "announced anime, not yet out",
    "season": "one season's anime",
    "topchars": "most-loved characters",
    "anischedule": "the week's airing grid (WAT)",
    "nextep": "when a title's next episode airs (WAT + countdown)",
    "recommend": "more like a title, from its record",
    "randomanime": "a random anime record",
    "randommanga": "a random manga record",
    "randomchar": "a random character record",
    "animequote": "an anime quote, attributed",
    "favorite": "your saved anime favorites (your list only)",
    "whatanime": "name the anime in a replied frame (episode + timestamp)",
    "waifu": "a waifu picture",
    "neko": "a neko picture",
    "kitsune": "a kitsune picture",
    "husbando": "a husbando picture",
    "video": "find videos across the web (ranked, enriched) + download",
    "videocall": "LiveKit video: Devon publishes her video in a room and watches it (owner only)",
    "breach": "breach exposure: has this email or password been in a breach (owner only)",
    "tor": "Tor status: SOCKS/control ports, circuit rotation (owner only)",
    "onion": "fetch a URL through Tor, validate v3 .onion addresses (owner only)",
    "combo": "check an email:password combo against service adapters (owner only)",
    "sec": "security probes — scope, params, inject, jwt, graphql, race, cors, planner, leaks, dossier, bans, replay (owner only)",
    "security": "security arsenal status — modules, backends, caps, plugins (owner only)",
    "av": "antivirus console: engine, last sweep, quarantine, scan, restore, purge (owner only)",
    "enum": "username availability / email registration across social platforms (owner only)",
    "recon": "passive surface discovery for a domain: CT, DNS, AXFR, takeover leads (owner only)",
    "subbrute": "DNS subdomain brute with wildcard suppression + permutation rounds (owner only)",
    "chain": "hash-chained evidence packs: verify, export, engagement report (owner only)",
    "disclose": "severity rubric, security-contact discovery, disclosure draft (owner only)",
    "seed": "keyless seed sources: passive DNS, URL history, host intel, email reputation (owner only)",
    "bin": "BIN intel, Luhn card generation, structural card checks (owner only)",
    "map-route": "code-video: a route draws itself (no model)",
    "headline": "code-video: newspaper headline push-in (no model)",
    "teardown": "code-video: exploded parts diagram (no model)",
    "movie": "movie: SVG characters act out a script (no model)",
    "director": "Devon directs: coverage → breakdown + shot design → shoot → QA",
    "promptgallery": "prompt gallery consult: /promptgallery [topic|words] searches the public visual prompt gallery on demand, top templates + adaptation slots, sponsor links stripped, Devon-native starters offline; consult only, never cloned",
    "fakecall": "fake video call: reply to a video in your self-chat with /fakecall to set+arm it — incoming video calls auto-answered with that clip; speed/mode once/duration/talkthrough playback modes; /fakecall on|off|status",
    "vidprompt": "video prompt craft: /vidprompt [15s] <idea> builds the six-part prompt (subject/scene/timeline/camera/light/continuity), 30s cap stitched beyond; /vidprompt check <clip> [10s] samples frames + probes real duration, unavailable said plainly",
    "exec": "run code sandboxed: py/js/bash/c/… with real output",
    "zip": "archives: create/list/info/extract (safe against zip-slip)",
    "deliver": "create-and-deliver: styled report → zip → send to chat",
    "apps": "scaffold + serve runnable apps: static|flask|fastapi|express|react|cli",
    "build": "scaffold + verify a template project: kinds, describe, scaffold, verify (install, tests, serve+smoke, export)",
    "hub": "one-call media: song / video / podcast pipelines, end to end",
    "podcast": "find → download → transcribe → chapters, transcript saved",
    "fix": "run code, model rewrites failures until it's green (CI loop)",
    # reachability wave — one-liners for the nine new commands (these
    # feed COMMAND_DETAILS via the auto-fill loop) plus the previously
    # weak/missing ones (alert/balances/goal/insights had 'run /x.' text).
    "tempmail": "temp inbox: /tempmail new gets an address (own domain → mail.tm → 1secmail → guerrilla), per-user",
    "checkmail": "read your temp inbox: /checkmail [read <n> | code | forget]",
    "vnumber": "temp number: /vnumber new [country] gets a virtual number for SMS codes, per-user",
    "checksms": "read SMS on your temp number: /checksms [code | forget]",
    "browser": "the browser tool in chat: /browser status|caps|engines — honest backend report, engines probed live (owner-only) | devon — Devon's own browser, her profiles (owner-only) | recipe list|show|replay|delete (owner-only) | approve|deny <id> (owner-only) | open|text|links|forms|headings <url> | start [url] — open the browser for you to drive, your own session (owner-only) | start [url] proxy <ref> browser <name> — with a pool proxy / engine (owner-only) | proxies — the active proxy pool (owner-only) | proxy <session> <proxy|direct> — switch proxy mid-session (owner-only) | browser <session> <name> — switch engine mid-session (owner-only) | sessions — your sessions + live tabs, who holds control (owner-only) | give <session> [goal] — hand a session to Devon (owner-only) | close <session> (owner-only) | takeover [url] | takeover <session> — take over a live session yourself, park the run and drive the tab (owner-only) | run <url> [goal] (owner-only, background job) | run status [job] | watch [session] — attach a live view to a running browser session (owner-only) | unwatch — detach the live view",
    "fleet": "browser fleet — hand Devon a link, she fans it out in parallel to your own/disposable accounts: /fleet <url> [intent] [accounts a,b] · health · stop · accounts · demo (owner-only; setup card until a real driver is wired)",
    "webnav": "non-visual web navigation — one DomDriver session over headless Chromium: /webnav <url> [observe | extract [kind] | find [role] <name> | click <target> | fill <target> = <value> | submit | wait ... | eval <js> | box <ref>] (owner-only)",
    "takeover": "take over Devon's live browser yourself — same as /browser takeover: bare lists active sessions, /takeover <url> opens a live tab, /takeover <session> drives a live session until you tap Done (owner-only)",
    "provision": "self-provisioning: /provision [service] [force-new] — Devon fetches a missing API key herself (login or account creation; key validated + vaulted, request retried); /provision login <service> <username> hands her an existing login",
    "models": "unified provisioning: /models install|status|plan|verify|force|repair|purge|update [name...] (owner only)",
    "mcp": "MCP both ways: /mcp status shows external servers enabled/connected; /mcp tools [server] lists tools with schemas; /mcp call <server> <tool> [json-args] calls one; /mcp resources/read/prompts reach the rest of the protocol; /mcp server shows Devon's own MCP server + client config for Claude Desktop/Cursor (opt-in in config, owner only)",
    "control": "the control plane: /control shows what Devon has (tools, MCP servers, A2A agents, skills, delegation roles, mesh nodes, jobs, approvals); /control describe <kind> <name> shows one agent's platform view; /control route <goal> [execute] ranks candidates for a goal and optionally runs the top allowed one; /control receipts verifies the hash-chained provenance chain (owner only)",
    "a2a": "the A2A client: /a2a status shows which peer agents are enabled and connected; /a2a card <agent> shows the agent's skills; /a2a send <agent> <text> [--wait N] [--skill id] delegates a task to a peer agent (opt-in in config, owner only; peer work — never a substitute for a skill Devon builds herself)",
    "llmguard": "the LLM I/O guardrails: /llmguard status shows each rail on/off plus how many inputs/outputs it allowed, redacted, or blocked; /llmguard recent [n] shows the latest rail findings (owner only; per-rail on/off is in config [guardrails])",
    "prompt": "the prompt compiler: /prompt status shows every compiled task with its version and before/after grades (base grade -> demo grade, validated or not); /prompt list shows the compiled tasks (owner only; compiling happens through `nm prompt compile`)",
    "pair": "pairing-with-code pool: /pair whatsapp <number> [label] — pair a WhatsApp account by 8-char code (own bridge session each), naming it at link time (e.g. “personal”, or Devon's own WhatsApp); /pair telegram <number> pairs Telegram by login code into the same pool; /pair rename <id> <label> renames an account (a re-pair never overwrites one); /pair label <id> applies the label to WhatsApp now; /pair lists the pool with Registered/Connected/Dropped counts; /pair health [id] — paired verdict, bridge version, toggle live verdicts, anticall video (owner only)",
    "sudo": "sudo rung (§19): /sudo — who holds sudo, in plain words; /sudo add|remove <platform> <id> grants or drops it through the owner grammar (owner only)",
    "owner": "the owner system: /owner — the verification card (bound ids per platform + how each was proved + the seal's state); /owner status — uptime, version, pool counts, queues, last briefing; bind/unbind/sudo/deputy/mark edits and the sealed rebind (owner only, DM only — never editable from a group)",
    "massreact": "mass react: /massreact <post link> | <emoji> [| count] [| live] — one reaction on a post from every connected account in your pool (Telegram + WhatsApp channels); arm it once first, first run dry-runs (owner only)",
    "pollvote": "mass vote: /pollvote <poll link> | <option> [| count] [| live] — vote in a poll from every connected Telegram account (MTProto; bots can't vote); arm-gated, first run dry-runs (owner only)",
    "chfollow": "channel follow: /chfollow <channel link> [| live] — every connected account in your pool follows the channel; idempotent; arm-gated, first run dry-runs (owner only)",
    "paper": "paper trading: /paper start <symbol> [market] [capital] | status | stop | list (simulated, never real)",
    "people": "the people spine: /people list [n] | show <name> | add <name> | note <name> <text> | search <words> | status | closeness [name] | reconnect | duplicates | actions | migrate",
    "commitments": "the obligation layer: /commitments status | list | add <what> [by <deadline>] | kept|broken|cancel <id> | overdue | due | reliability | verify | household | extract <text> | audit",
    "decisions": "the decision journal — calibrate your own calls: /decisions status | add <decision> [| chosen | prediction | conf%] | resolve <id> [good|bad] <outcome> | list | show <id> | review [weekly|monthly] | calibration | whatif <id>",
    "iddocs": "identity document expiry tracker (owner-only): /iddocs list | add <type> <expiry YYYY-MM-DD> <vault:ref> [country] | expiring [days] | overdue | renew <id> | show <id> | search <words> | status | update <id> expiry=YYYY-MM-DD | delete <id> | remind [days] | actions — vault references only, never document numbers",
    "focus": "focus sessions: /focus start [label] | pause | resume | stop [note] | interrupt [note] | status | today | week | month | mix",
    "assets": "vehicle & asset maintenance: /assets add <name> [| kind | interval_km | interval_days | odometer_km] | service <id> <description> [| cost | odometer_km | vendor | date] | due [days] | costs [id] | show <id> | list",
    "legacy": "digital will (owner-only, sealed): /legacy create <owner> | <executor> [| contact | backup] | beneficiary <name> | asset <label> | instruction <text> | witness <name> | seal <text> | reveal | show | reset yes",
    "family": "family mode — the private household: /family list | add <person_id> <name> [| role | locale] | revoke <person_id> | role <person_id> <role> | item <person_id> <kind> <title> [| body | shared|private] | items <person_id> | show <person_id> <item_id> | share <person_id> <item_id> | delete <person_id> <item_id> | audit [n] | check <role> <text> | policy | safety [on|off|child|teen off|mask|refuse|add-term <t>] (owner-only)",
    "household": "household — shared commitments/calendar/assets: /household status | commitments | calendar | assets | add … | done <id> | audit (owner-only)",
    "show": "shows — podcast/radio programmes: /show list | create <title> [| schedule | voices,comma | bed_track] | show <id> | episode <show_id> <title> [| kind:text | ...] | episodes <show_id> | rss <episode_id> | publish <episode_id> | delete <show_id> | remove <episode_id> | tick (owner-only)",
    "characters": "character bank (owner-only): /characters list | cast <purpose> [topic] | talk <name> <message> | direct <name> <role> <brief> | scene <name,name> <title> | podcast <topic> [guests...] | arc <name> | create <name> <description> | failures | learned <name>",
    "stream": "live event stream (owner-only): /stream status | dashboard | events [n] | watch [n] [topic]",
    "life": "life archive — the private, append-only life log (owner-only): /life list [kind] [n] | add <kind> | <text> [| source | provenance | YYYY-MM-DD] | show <id> | search <query>",
    "prefs": "learned taste (owner-only): /prefs list | show <domain> | like <domain> | axis:value ... | dislike <domain> | axis:value ... | rank <domain> | <label>=axis:value,... | ... | signals [domain] [n] | learn",
    "profile": "switchable per-person profile (owner-only): /profile list | show [id] | switch <id> | create <name> [kind=custom|member] [person_id=<id>] [locale=..] [timezone=..] [provider=..] [verbosity=..] [fallback=a,b] | update <id> [key=value ...] | set <id> <field> <value> | delete <id> | status | search <words> | active | actions",
    "presence": "presence watch (owner-only): /presence watch <contact> [status|online|join ...] | unwatch <contact> [status|online|join ...] | list | status — alert when a named contact posts a status, comes online, or joins a channel",
    "ghealth": "WhatsApp group health (admins): /ghealth [name] [refresh] — churn, growth, topics, activity rhythm and silent members from the records already kept",
    "digest": "WhatsApp group digests (admins): /digest [group] [policy <always|only-when-mentioned|never>] — what needs you: mentions, decisions, resolved threads from the recorded log",
    "publicface": "public face — owner-approved publishing gate: /publicface status | list | draft <pack> | <title> | <content> | approve|publish <id> | unpublish <id> | remove <id> | show <id> | scan <text> | public (status probes whether /p/ actually resolves)",
    "account": "your accounts — vault, creator, manager (owner-only): /account status | list [service] | health | pending | default <service> | profiles | profile <name> | identity | config [cap <n|unlimited>|auto-confirm on|off|force-new on|off|name-shape realistic|disposable] — never a secret",
    "backup": "both backup systems, labelled: /backup status | list | run [local|coordinator] | drill | verify [local|coordinator] | key [show] — coordinator = encrypted offsite, local = snapshots",
    "alert": "price/money alerts: /alert add|list|remove|check|snooze|sync-bills",
    "balances": "unified money view across rails: /balances [rail…]",
    "fx": "currency conversion (fiat + crypto, free keyless rates): /fx 100 USD to NGN · /fx USD NGN · /fx list",
    "goal": "money goals: /goal add|list|done|snooze|remove",
    "insights": "native money analytics: /insights [days]",
    "subscriptions": "subscription auditor: /subscriptions [list | upcoming [days] | used <merchant> [YYYY-MM-DD] | cancel <merchant>]",
    "recurring": "subscription intelligence: /recurring [list | upcoming | sync]",
    "trade": "Golden Swing trading desk: /trade stats | positions | heat | kelly | size | open | close | mode live|demo | policy | supervision — demo (paper sim) by default, live behind the unlock phrase + live_enabled + --confirm; policy reads/sets the desk risk policy; supervision reports the external GoldenSwing observer",
    "import": "import a bank-statement CSV: /import <csv path>",
    "caption": "burn AI subtitles into a video: /caption [style] (attach or path)",
    "checkpoint": "snapshot the coding workdir: /checkpoint [label]",
    "checkpoints": "list saved coding checkpoints: /checkpoints",
    "clonevoice": "clone a voice from a voice note: /clonevoice <name> (attach the note)",
    "dislike": "last production missed — with notes: /dislike [notes…]",
    "distribute": "release walk-through: /distribute [song.wav] | legal",
    "dj": "radio show with voice breaks + the playable DJ desk: /dj [trending|<genre>] · /dj desk fetch|live|eq|fx|crate|record",
    "mix": "shareable DJ mixes from the queue: /mix new <title> · add · order · curve · card · render · send <chat> [--voice] · share",
    "download": "any-URL media downloader: /download <url> [video|audio|image|gif] [best|1080p|720p|480p|360p]",
    "tiktok": "TikTok downloader (no-watermark route first, labeled honestly): /tiktok <url> [audio]",
    "ttdl": "alias of /tiktok: /ttdl <url> [audio]",
    "instagram": "Instagram reel/post downloader (public; login wall named): /instagram <url>",
    "spotify": "identify a Spotify link, fetch the full track from a real source: /spotify <url>",
    "aio": "all-in-one downloader — any supported link, routed by platform: /aio <url> [audio]",
    "exness": "Exness trading: /exness balance|positions|price|buy|sell|close",
    "heal": "self-healing loop: /heal [--dry] | /heal <cmd> — diagnose + auto-fix broken commands",
    "errors": "error ledger + learned fixes: /errors [list|top|budgets|ack <fp>|resolve <fp>] (owner only)",
    "diagnose": "error doctor: /diagnose <pasted traceback> | /diagnose last (owner only)",
    "immune": "defensive immune system: /immune status|scan|antibodies|corpus|feeds|mark-fp|quarantine|disarm|arrest|fever|drift|casefile",
    "impossible": "Impossible Made Possible: /impossible solve <problem> | status | attempt | dossier | queue | charter | lattice | examples",
    "scene": "Clicky interaction mechanisms: /scene point <x> <y> [label] | tag <text> | clear | status | page | idle | 3d [software|chromium]",
    "board": "Whiteboard: /board new <title> [--theme sketch] | add <board> <type> <label> [x y w h] | move | remove | bind | undo | redo | show | list | render | page",
    "photo": "Photo editor: /photo open <path.psd> | edit <id> crop <l> <t> <r> <b> | edit <id> enhance [brightness <n>] | edit <id> develop [...] | undo | redo | show | list | save | render | page",
    "extensions": "Studio extensions: /extensions | install <path-or-url> [sha256=… size=…] | enable|disable <id> | uninstall <id> | theme <id>|none | themes | panels [page]",
    "filmcraft": "Video editor: /filmcraft create <name> [w h fps] | clip <name> <track> <source> <at> <dur> [kind <k>] | split|trim|lift|extract|ripple_delete <name> <clip> ... | transition|title|caption|marker|grade|duck <name> ... | show <name> | list | render <name> [out] | delete <name>",
    "effect": "Motion compositor: /effect create <name> [w h fps dur] | layer <name> <kind> ... | keyframe|expression|effect <name> <layer> ... | camera <name> ... | show <name> | list | effects | render <name> [out] | delete <name>",
    "artist": "Artist studio: /artist create <title> | layer|pose|camera|location|backdrop|stage|shot <id> ... | show <id> | list | status | compose|generate|edit|cutout|upscale|video <id> ...",
    "like": "last production was good: /like [notes…]",
    "novel": "novel engine: /novel add <name|link> | search <title> | status <slug> | read <slug> [ch] | next <slug> | continue <slug> [n] [mode] | directions <slug> | mode <slug> | style <slug> | arc <slug> [write] | outline <slug> | complete <slug> | releases <slug> | reconcile <slug> | universe <slug> | caps",
    "produce": "compose original music, taste-aware: /produce [spotify-url|vibe words…]",
    "rewind": "restore a coding checkpoint: /rewind [n]",
    "sham": "reply to an audio/voice note to identify the song: /sham",
    "songrecon": "same as /sham — identify the song: /songrecon",
    "musicnote": "answer the music voice-note ask: /musicnote find | create",
    "sing": "sing a melody: /sing <melody> (C4:0.5:hello …)",
    "stripe": "Stripe payments: /stripe balance|customers|charges|link",
    "tour": "smoke-test every command: /tour | /tour <cmd> deep-probes one",
    "vision": "analyze an image: /vision [question] (attach or path/URL)",
    "voices": "list every voice, cloned vs built-in: /voices",
    "pvp": "player-vs-player arena duels: /pvp [opponent]",
    "raid": "raid boss — the table vs one big boss: /raid",
    "commands": "alias of /list — every executable command, categorized",
    "menu": "alias of /list — every executable command, categorized",
    "wis": "alias of /wisdom",
    "wisdom": "WisdomKeeper: ask the esoteric corpus (answer + provenance), browse the history timeline, or run a guided breathing session",
}


#: Fill COMMAND_DETAILS for kinds that only have a one-liner or a game
#: blurb. This loop MUST run after LIST_ONELINERS is defined (it reads
#: it) — it used to sit above LIST_ONELINERS, which made the whole
#: module unimportable (NameError at import time).
for _kind in CONTROL_COMMANDS:
    if _kind not in COMMAND_DETAILS:
        _g = _GAME_HELP.get(_kind)
        if _g is not None:
            COMMAND_DETAILS[_kind] = {
                "what": _g,
                "usage": f"/{_kind} [bet] — starts it; /game controls the session",
                "example": f"/{_kind}",
                "related": "/game /list",
            }
        else:
            COMMAND_DETAILS[_kind] = {
                "what": LIST_ONELINERS.get(_kind, f"run /{_kind}."),
                "usage": f"/{_kind}",
                "example": f"/{_kind}",
                "related": "/list /help",
            }

#: Normalize COMMAND_DETAILS: every page carries what/usage/example/
#: related, so /help <command> renders the same shape for every command.
#: Explicit non-blank values win; missing or blank fields are defaulted
#: (a few entries carried "related": "" — an empty related line).
for _kind in CONTROL_COMMANDS:
    _d = COMMAND_DETAILS[_kind]
    if not str(_d.get("related") or "").strip():
        _d["related"] = "/list /help"
    if not str(_d.get("usage") or "").strip():
        _d["usage"] = f"/{_kind}"
    if not str(_d.get("example") or "").strip():
        _d["example"] = f"/{_kind}"

#: Backfill LIST_ONELINERS from COMMAND_DETAILS so /list can never show
#: a command without its one-liner: the two tables are one source of
#: truth by construction, not by a comment asking humans to keep them
#: in sync. Explicit one-liners above win; only missing kinds are filled.
for _kind in CONTROL_COMMANDS:
    if _kind not in LIST_ONELINERS:
        LIST_ONELINERS[_kind] = COMMAND_DETAILS[_kind]["what"]


def capability_brief(*, per_group: int = 5) -> str:
    """Her real capabilities — rendered from THIS catalog.

    The ground truth the brain answers "what can you do?" from
    (register #34): the same registry /help renders — the grouped
    systems (LIST_GROUPS), each with real command names and their
    catalog one-liners, and the command total computed from
    CONTROL_COMMANDS, never a hardcoded count.  Compact on
    purpose: a map for the prompt, not the manual — /help carries
    the full text.  When the catalog grows, this grows with it;
    there is no second list to drift.
    """
    total = len(CONTROL_COMMANDS)
    lines = [f"{total} commands across {len(LIST_GROUPS)} systems:"]
    for title, kinds in LIST_GROUPS:
        picks: list[str] = []
        for kind in kinds[:per_group]:
            what = str((COMMAND_DETAILS.get(kind) or {}).get("what")
                       or "").strip()
            what = what.split(" — ")[0].split(". ")[0].rstrip(".")
            picks.append(f"/{kind} — {what}" if what else f"/{kind}")
        more = (f" (+{len(kinds) - len(picks)} more)"
                if len(kinds) > len(picks) else "")
        lines.append(f"- {title}: " + "; ".join(picks) + more)
    lines.append("/help renders the full catalog; "
                 "/help <command> details any one of them.")
    return "\n".join(lines)


def list_catalog(topic: str = "", *, public_only: bool = False) -> str:
    """/list — every executable chat command, cleanly categorized (wave 68).

    No topic: the full categorized catalog.  A topic (group name or
    alias): just that group.  Every line is ``/cmd — what it does``.

    ``public_only`` renders the public-audience version: only
    PUBLIC_COMMANDS are listed, and groups with no public commands
    left in them drop out (including from the "available" pointer).

    ``topic`` must be a string (``None``/``""`` mean the full catalog);
    anything else raises :class:`TypeError`.
    """
    if topic is not None and not isinstance(topic, str):
        raise TypeError(f"list_catalog expects str, got {type(topic).__name__}")
    t = (topic or "").strip().lstrip("/").lower()
    groups = LIST_GROUPS
    if t:
        want = _LIST_GROUP_ALIASES.get(t, t)
        groups = [(g, ks) for g, ks in LIST_GROUPS
                  if t in g.lower().replace(" — ", " ") or g.lower() == want
                  or any(t == k for k in ks)]
    from .design import surface_header as _header
    from .design import surface_number as _number
    from .design import surface_section as _section
    from .style import cmd, cta, escape
    from .typography import Card, card_text

    # Presentation Phase 3: the catalog is a menu-class Card —
    # one titled section per group, command rows byte-identical
    # to the old wall (``  <code>/cmd</code> — one-liner``), the
    # count and footer lines verbatim.  Rendered canonical; the
    # gateway converts per platform at send.  The "no group"
    # answer below stays a plain honest line — an error, not a
    # catalog, so it has no card shape.  The title and group
    # sections wear the HELP surface's own fonts (owner correction,
    # 2026-12-06 — per-surface fonts, never the games map); the
    # command rows stay plain ASCII — the reader must type them.
    card = Card("menu", title=_header("help", "Devon — commands"), icon="🥷")
    card.line(f"tap any {cmd('/command')} to run it")
    shown = 0
    for group, kinds in groups:
        renderable = [k for k in kinds if k in CONTROL_COMMANDS]
        if public_only:
            renderable = [k for k in renderable if k in PUBLIC_COMMANDS]
            if not renderable:
                continue
        emoji = _GROUP_EMOJI.get(group, "•")
        rows = []
        for k in renderable:
            one = LIST_ONELINERS.get(k, COMMAND_DETAILS.get(k, {}).get('what', ''))
            rows.append(f"  {cmd('/' + k)} — {escape(one)}")
            shown += 1
        if rows:
            card.block_lines(rows, title=_section("help", f"{emoji} {group}"))
    if not shown:
        if public_only:
            avail = " | ".join(
                g for g, ks in LIST_GROUPS
                if any(k in CONTROL_COMMANDS and k in PUBLIC_COMMANDS
                       for k in ks))
            return f"no group '{t}' — available: {escape(avail)}"
        groups_now = [g for g, _ in groups]
        all_groups = " | ".join(dict.fromkeys(_LIST_GROUP_ALIASES.values()))
        return (f"no group '{t}' — available: {escape(all_groups)}")
    card.block_lines([
        f"📦 <b>{_number('help', shown)} commands</b> ({shown} commands)",
        f"  {cmd('/help')} &lt;command&gt; — full page  ·  {cmd('/help')} topics — subject guides",
        cta("try /game arena or /search to start"),
    ])
    return card_text(card)


def detailed_help(topic: str = "", *, public_only: bool = False) -> str:
    """The detailed help for chat (and ``nm help``).

    * no topic — the catalog: every command grouped, topic pages listed.
    * ``/help <command>`` — what it does, exact usage, a real example,
      related commands.
    * ``/help budget|goals|builds|skills|missions|modes`` — topic pages.
    * unknown — fuzzy match or a pointer, never a dead end.

    ``public_only`` renders the public-audience version: the
    overview lists PUBLIC_COMMANDS only, and pages for owner-only
    commands / owner-system topic pages are not served.

    ``topic`` must be a string (``None``/``""`` mean the catalog); anything
    else raises :class:`TypeError`.
    """
    if topic is not None and not isinstance(topic, str):
        raise TypeError(f"detailed_help expects str, got {type(topic).__name__}")
    t = (topic or "").strip().lstrip("/").lower()
    if not t:
        return _detailed_overview(public_only=public_only)
    if t in COMMAND_DETAILS:
        if public_only and t not in PUBLIC_COMMANDS:
            return _public_no_help_page(t)
        from .style import cmd, escape
        d = COMMAND_DETAILS[t]
        lines = [f"📖 <code>{escape(d['usage'])}</code>",
                 escape(d['what']),
                 "",
                 f"💡 try: {cmd(d['example'])}"]
        if d.get("related"):
            # Each related command individually copyable (owner
            # rule: never one code span holding several commands).
            refs = [r for r in d["related"].split()
                    if r.startswith("/") and r[1:] in COMMAND_DETAILS
                    and (not public_only
                         or command_scope(r[1:]) == "public")]
            if refs:
                lines.append("🔗 related: "
                             + " · ".join(cmd(r) for r in refs))
            elif not public_only:
                lines.append(f"🔗 related: {escape(d['related'])}")
            # public audience + every related command personal:
            # omit the line — naming them advertises owner controls.
        lines.append("")
        lines.append(f"{cmd('/help')} — catalog  ·  {cmd('/help')} topics — subject guides")
        return "\n".join(lines)
    if t in _TOPIC_PAGES:
        if public_only:
            return _public_no_help_page(t)
        return _TOPIC_PAGES[t]
    if t == "gaps":
        # Owner surface: searches that found nothing. Never public.
        if public_only:
            return _public_no_help_page(t)
        from .helpdesk import render_gaps
        return render_gaps()
    # Multi-word topics and unknown words are a help SEARCH by
    # intent (helpdesk): ranked lexical + hash-embedder over the
    # catalog, public-filtered before ranking so owner commands
    # never leak. A single substring candidate still jumps
    # straight to its page (the old fuzzy behaviour).
    if " " not in t:
        cands = sorted(k for k in COMMAND_DETAILS
                       if t in k or k in t or t in k.replace("_", " "))
        if public_only:
            cands = [c for c in cands if c in PUBLIC_COMMANDS]
        if len(cands) == 1:
            return detailed_help(cands[0], public_only=public_only)
    from .helpdesk import render_search_page, search_commands
    hits = search_commands(t, public_only=public_only, limit=8)
    if hits:
        return render_search_page(t, hits, public_only=public_only)
    if public_only:
        return _public_no_help_page(t)
    return (f"no help page for '{t}' — /help <command> for any command "
            "(e.g. /help devon), /help <words> to search by intent, "
            "or /help budget|goals|builds|skills|missions|modes "
            "for topics.")


# ── dynamic (plugin-contributed) commands ──────────────────────────
# A plugin contributes chat commands at runtime; parse_control only
# accepts kinds in CONTROL_COMMANDS, so a contributed kind must be
# registered here before it can be typed as /kind. The plugin bridge
# (nomorals/plugins/bridge.py) is the expected caller on sync; the
# runtime ALSO consults bridge.commands() directly for kinds that
# were never registered here, so a bridge that does not call these
# helpers still works (its commands just have no help/list slot).
# Built-in kinds can never be shadowed: registering over a kind that
# is not itself dynamic is refused (False), which is the conflict
# floor whatever NM_PLUGIN_CONFLICT says above it.
_DYNAMIC_LOCK = threading.RLock()
_DYNAMIC_COMMANDS: dict[str, dict] = {}
_DYNAMIC_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_DYNAMIC_GROUP = "plugins — contributed commands"


def dynamic_commands() -> dict[str, dict]:
    """Snapshot of the dynamically registered kinds (kind -> spec)."""
    with _DYNAMIC_LOCK:
        return {k: dict(v) for k, v in _DYNAMIC_COMMANDS.items()}


def register_dynamic_command(kind: str, min_args: int = 0,
                             max_args: int | None = None, *,
                             public: bool = False,
                             details: dict | None = None,
                             oneliner: str = "") -> bool:
    """Register a plugin-contributed command kind so parse_control
    accepts it, caller_may_run gates it (owner-only unless
    ``public``), and /help + /list can show it. Returns False —
    registering nothing — for a malformed kind or a kind that
    collides with a built-in (non-dynamic) command. Re-registering
    a dynamic kind updates its spec in place (bridge re-sync)."""
    global PUBLIC_COMMANDS
    kind = str(kind or "").strip().lstrip("/").lower()
    if not _DYNAMIC_KIND_RE.match(kind):
        return False
    with _DYNAMIC_LOCK:
        if kind in CONTROL_COMMANDS and kind not in _DYNAMIC_COMMANDS:
            return False
        CONTROL_COMMANDS[kind] = (int(min_args),
                                  None if max_args is None
                                  else int(max_args))
        if public:
            PUBLIC_COMMANDS = PUBLIC_COMMANDS | {kind}
        else:
            PUBLIC_COMMANDS = PUBLIC_COMMANDS - {kind}
        page = dict(details or {})
        page.setdefault("what", oneliner
                        or f"plugin-contributed command /{kind}.")
        page.setdefault("usage", f"/{kind}")
        page.setdefault("example", f"/{kind}")
        page.setdefault("related", "/plugin commands")
        COMMAND_DETAILS[kind] = page
        LIST_ONELINERS[kind] = oneliner or page["what"]
        for _title, _kinds in LIST_GROUPS:
            if _title == _DYNAMIC_GROUP:
                if kind not in _kinds:
                    _kinds.append(kind)
                break
        else:
            LIST_GROUPS.append((_DYNAMIC_GROUP, [kind]))
        _DYNAMIC_COMMANDS[kind] = {
            "min_args": int(min_args), "max_args": max_args,
            "public": bool(public)}
        return True


def unregister_dynamic_command(kind: str) -> bool:
    """Remove a dynamic kind everywhere register put it. Built-ins
    are never touched; unknown kinds return False."""
    global PUBLIC_COMMANDS
    kind = str(kind or "").strip().lstrip("/").lower()
    with _DYNAMIC_LOCK:
        if kind not in _DYNAMIC_COMMANDS:
            return False
        del _DYNAMIC_COMMANDS[kind]
        CONTROL_COMMANDS.pop(kind, None)
        PUBLIC_COMMANDS = PUBLIC_COMMANDS - {kind}
        COMMAND_DETAILS.pop(kind, None)
        LIST_ONELINERS.pop(kind, None)
        for _title, _kinds in LIST_GROUPS:
            if kind in _kinds:
                _kinds.remove(kind)
        LIST_GROUPS[:] = [(t, ks) for t, ks in LIST_GROUPS if ks]
        return True
