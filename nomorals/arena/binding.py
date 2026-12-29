"""Boot-path binding: the living-world arena on the real surfaces.

Wave 28 (builder A).  Wave 27 built everything arena-side and
named the two integrator bindings left: (1) bind the
``__arena_tick__`` scheduler tool to ``run_tick_batch`` over the
known tenants with persisted fairness + ledger-delivered notify,
and call ``ensure_arena_tick_jobs`` at boot; (2) route the 53
catalog primaries through control/WA/parity dispatching
``commands.dispatch`` with tenant/member/role/message-id, menu
replies included, reply + notify exactly once, existing
``/arena`` PvP/content verbs preserved.  This module IS those
bindings, arena-owned so the partner-runtime builder needs
exactly two call sites (see git history):

* boot: ``ensure_arena_tick_jobs_at_boot(context)`` beside the
  other ``ensure_*_jobs(self._scheduler)`` calls;
* dispatch: ``handle_arena_command(kind, tail, ctx)`` for the
  53 primaries + ``/arena <living-verb>``, returning ``None``
  for preserved PvP/content verbs so the existing handler runs
  untouched, plus ``handle_arena_menu_text(text, ctx)`` for
  button payloads / bare-number menu replies.

The scheduler tool itself is registered in
``nomorals/tools/autonomy.py`` (the scheduler dispatch table,
beside ``__economy_claim_tick__``) and calls
:func:`run_arena_tick_tool` here.

Laws:

* **Multi-tenant, public-first.** Tenant = the room
  (``platform:chat_id``) or the sender's DM workspace; member =
  the platform sender id (canonicalised by the engine); role =
  the caller's role IN THAT ROOM (group owner/admin/moderator/
  member).  The system owner is not a tenant principal: owner
  identity alone never grants arena config in someone else's
  group (engine law, preserved here).
* **Exactly once, end to end.** The platform message id becomes
  the dispatch op_id (scoped tenant+member+command): a
  redelivered/cross-surface copy replays the engine receipt,
  returns ``duplicate=True`` with an EMPTY reply and NO notify —
  the first surface already answered.  Notify intents deliver
  through the shared notification ledger with tenant-scoped
  claims (wave-28 engine fix); a duplicate firing suppresses
  in the ledger, never re-sends.
* **Preserved verbs.** ``/arena challenge|raid|accept`` (PvP)
  and the content-arena verbs (``status|run|topics|stream|
  export|approve|deny|promote|ship|apply|reject|scores|sample|
  schedule|topic|builds|stats|interval``) are NOT living-world
  verbs: classification returns ``None`` and the existing
  handler owns them, byte for byte.  Living verbs are exactly
  the 53 catalog verbs (plus ``menu``/``clock`` read aliases
  wave 26 declared); no verb is claimed by both.
* **Fair tick.** Known tenants come from the arena's own state
  directory (tenant-stamped files, stem-decode fallback);
  fairness state persists beside arena state (atomic write,
  cross-process lock) so the starvation bound survives
  restarts; one tenant's failure never blocks the batch; the
  tick is background-only — interactive commands never queue
  behind it (separate lanes, engine file lock per tenant).
* **Honest delivery.** Group intents go to the tenant room;
  member intents go to that member's DM on the tenant's
  platform, never leaked into the room.  An underivable
  destination is a named failure in the ledger (failover/retry
  stays possible), never a silent drop and never a group leak.
  No gateway/ledger resolved = intents returned as
  ``notify_pending`` for the caller, labelled, not faked sent.

Fake transports only in tests; no network in this module.

Wave 31 — core-verb quest feeding.  Every successful core
verb (checkin/daily, work, deposit, heist, club, markets,
citizen, board, …) feeds the events it proves
(``engine.quest_events_for``) into the department hub's
QuestBook exactly once: the feed op_id derives from the
command op_id, so a redelivered message replays the quest
receipt (and heals a crash between verb and feed) while the
reply itself stands down as a duplicate.  Mutating verbs
auto-start the starter + daily quest; progress and claim/
next-step buttons ride the reply.  Menu replies resolve
against the most recently opened session (core vs quest), so
a bare number always means the menu the member just saw.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .commands import catalog_entries, dispatch, dispatch_menu_reply, resolve_command
from .engine import Arena, quest_events_for
from .scheduling import ARENA_TICK_TOOL, DEFAULT_INTERVAL_S, ensure_arena_tick_jobs, run_tick_batch

__all__ = [
    "ARENA_KINDS", "ARENA_VERBS", "PRESERVED_ARENA_VERBS",
    "DEPARTMENT_KINDS", "DEPARTMENT_MENU_KINDS",
    "ALL_ARENA_KINDS", "ARENA_MENU_KINDS",
    # wave 33: Life Sim + Design/UX primaries
    "LIFE_KINDS", "LIFE_MENU_KINDS",
    "DESIGN_KINDS", "DESIGN_MENU_KINDS",
    # wave 49: Empire primaries
    "EMPIRE_KINDS", "EMPIRE_MENU_KINDS",
    # wave 51: Championship primaries
    "TOURNAMENT_KINDS", "TOURNAMENT_MENU_KINDS",
    # wave 51: Card Atelier primaries
    "CARD_KINDS", "CARD_MENU_KINDS",
    # Dice table primary
    "DICE_KINDS", "DICE_MENU_KINDS",
    # Hack-mas canary primary
    "CANARY_KINDS", "CANARY_MENU_KINDS",
    # wave 54: Carnival + Guilds primaries
    "CARNIVAL_KINDS", "CARNIVAL_MENU_KINDS",
    "GUILD_KINDS", "GUILD_MENU_KINDS",
    "MOTION_KINDS", "MOTION_MENU_KINDS",
    # wave 55: Saga primaries (wave-46 department, wave-47
    # routing bundle — finally integrated, TG + WA)
    "SAGA_KINDS", "SAGA_MENU_KINDS",
    # wave 56: Living Seasonal primaries (wave-55 department
    # integrated, TG + WA + numbered)
    "SEASONAL_KINDS", "SEASONAL_MENU_KINDS",
    "ArenaCommandContext", "ArenaResult",
    "classify_arena_verb", "is_arena_kind",
    "handle_arena_command", "handle_arena_menu_text",
    "resolve_arena", "deliver_arena_notifications",
    "notify_destination",
    "load_fairness", "save_fairness", "fairness_path",
    "feed_core_quest_events",
    "run_arena_tick_tool", "ensure_arena_tick_jobs_at_boot",
    "DEFAULT_TICK_BUDGET",
]

#: The 61 catalog primaries, in catalog order.  Pinned against
#: ``commands.catalog_entries()`` at import: a new intent that
#: is not routed here (or a routed kind with no intent) fails
#: loudly at boot, not silently in a group.
ARENA_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in catalog_entries())
ARENA_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in catalog_entries())
assert len(ARENA_KINDS) == 61, ARENA_KINDS

#: Wave-30: the 60 department primaries (quests/
#: careers, land, combat, justice/vaults, markets/casino,
#: world), pinned against departments.DEPARTMENT_KINDS by
#: tests.  Literal here so binding stays import-light; the
#: hub itself is imported lazily at dispatch.
DEPARTMENT_KINDS: tuple[str, ...] = (
    'arena_quest', 'arena_quickstart', 'arena_register', 'arena_paycheck',
    'arena_promotion', 'arena_depart', 'arena_return', 'arena_land',
    'arena_districts', 'arena_plots', 'arena_buyland', 'arena_build',
    'arena_buildall', 'arena_giftland', 'arena_sellland', 'arena_buylisted',
    'arena_myplots', 'arena_collectrent', 'arena_blackmarket',
    'arena_landbarons', 'arena_landconfig', 'arena_combat', 'arena_boss',
    'arena_boss_join', 'arena_boss_strike', 'arena_contracts',
    'arena_armoury', 'arena_hire', 'arena_troops', 'arena_clash', 'arena_ring', 'arena_ring_join',
    'arena_ring_bust', 'arena_defense', 'arena_jail', 'arena_bail',
    'arena_appeal', 'arena_pardon', 'arena_council', 'arena_decree',
    'arena_ticket', 'arena_bunker', 'arena_safe', 'arena_offshore',
    'arena_wire', 'arena_casino', 'arena_slots', 'arena_odds',
    'arena_crash', 'arena_rich_list', 'arena_news', 'arena_kingmakers',
    'arena_world', 'arena_register_world', 'arena_travel', 'arena_relocate',
    'arena_passport2', 'arena_visa2', 'arena_pass', 'arena_titles'
)
DEPARTMENT_MENU_KINDS: frozenset[str] = frozenset({
    'arena_boss', 'arena_bunker', 'arena_casino', 'arena_combat',
    'arena_contracts', 'arena_armoury', 'arena_hire',
    'arena_council', 'arena_defense', 'arena_districts',
    'arena_jail', 'arena_land', 'arena_odds', 'arena_pass', 'arena_quest',
    'arena_quickstart', 'arena_ring', 'arena_safe', 'arena_ticket',
    'arena_world', 'arena_rich_list',
    'arena_news', 'arena_kingmakers'})

#: Wave-33 Life Sim primaries (13), pinned against
#: departments.LIFE_KINDS / life_sim.LIFE_SIM_INTENTS by
#: tests.  Literal here so binding stays import-light.
LIFE_KINDS: tuple[str, ...] = (
    'arena_life', 'arena_life_needs', 'arena_life_career',
    'arena_life_study', 'arena_life_gigs', 'arena_life_market',
    'arena_life_home', 'arena_life_business',
    'arena_life_transport', 'arena_life_bank',
    'arena_life_missions', 'arena_life_gems',
    'arena_life_politics',
)
LIFE_MENU_KINDS: frozenset[str] = frozenset({"arena_life"})
#: Wave-49 Empire primaries (24), pinned against
#: departments.EMPIRE_KINDS / wave48 integrator bundle by
#: tests.  Literal here so binding stays import-light.  Every
#: primary opens the empire menu (buttons + numbered).
EMPIRE_KINDS: tuple[str, ...] = (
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
EMPIRE_MENU_KINDS: frozenset[str] = frozenset(EMPIRE_KINDS)
#: Wave-51 Championship primaries (8), pinned against
#: departments.TOURNAMENT_KINDS / tournament intents by tests.
#: Literal here so binding stays import-light.  Every primary
#: opens the dynamic championship menu (buttons + numbered).
TOURNAMENT_KINDS: tuple[str, ...] = (
    'arena_tournament', 'arena_tournament_enter',
    'arena_tournament_withdraw', 'arena_tournament_bet',
    'arena_tournament_tactic', 'arena_tournament_bracket',
    'arena_tournament_honours', 'arena_tournament_advance',
)
TOURNAMENT_MENU_KINDS: frozenset[str] = frozenset(
    TOURNAMENT_KINDS)
#: Wave-51 Card Atelier primaries (3), pinned against
#: departments.CARD_KINDS / card_delivery intents by tests.
#: Literal here so binding stays import-light.  Every primary
#: opens its card menu (buttons + numbered, photo packet in
#: the result; live photo/tap not yet probed).
CARD_KINDS: tuple[str, ...] = (
    'arena_land_card', 'arena_rich_list_card',
    'arena_tournament_card',
)
CARD_MENU_KINDS: frozenset[str] = frozenset(CARD_KINDS)
#: Dice table primary (1), pinned against
#: departments.DICE_KINDS / dice intents by tests.  Literal
#: here so binding stays import-light.  Every reply opens the
#: dice menu (stake buttons + numbered).
DICE_KINDS: tuple[str, ...] = (
    'arena_dice',
)
DICE_MENU_KINDS: frozenset[str] = frozenset(DICE_KINDS)
#: Wave-54 Carnival primaries (8), pinned against
#: departments.CARNIVAL_KINDS / carnival intents by tests.
#: Literal here so binding stays import-light.  Every primary
#: opens the dynamic carnival menu (buttons + numbered).
CARNIVAL_KINDS: tuple[str, ...] = (
    'arena_carnival', 'arena_carnival_pass',
    'arena_carnival_stalls', 'arena_carnival_games',
    'arena_carnival_shows', 'arena_carnival_quest',
    'arena_carnival_board', 'arena_carnival_advance',
)
CARNIVAL_MENU_KINDS: frozenset[str] = frozenset(
    CARNIVAL_KINDS)
#: Wave-54 Guild primaries (9), pinned against
#: departments.GUILD_KINDS / guild intents by tests.
#: Literal here so binding stays import-light.  Every primary
#: opens the dynamic guild menu (buttons + numbered).
GUILD_KINDS: tuple[str, ...] = (
    'arena_guild', 'arena_guild_found', 'arena_guild_join',
    'arena_guild_leave', 'arena_guild_treasury',
    'arena_guild_quests', 'arena_guild_war',
    'arena_guild_diplomacy', 'arena_guild_board',
)
GUILD_MENU_KINDS: frozenset[str] = frozenset(GUILD_KINDS)
#: Wave-54 Motion Card primaries (2).
MOTION_KINDS: tuple[str, ...] = ('festival_card', 'arena_moment_card')
MOTION_MENU_KINDS: frozenset[str] = frozenset(MOTION_KINDS)
#: Wave-55 Saga primaries (5), pinned against
#: departments.SAGA_KINDS / wave46 SAGA_COMMAND_INTENTS by
#: tests.  Literal here so binding stays import-light; the
#: wave-47 routing module is imported lazily at dispatch.
#: Every primary opens the saga menu (stance buttons while a
#: chapter is unchosen, rep/npc/history/home always).
SAGA_KINDS: tuple[str, ...] = (
    'arena_saga', 'arena_saga_choose', 'arena_saga_rep',
    'arena_saga_npc', 'arena_saga_history',
)
SAGA_MENU_KINDS: frozenset[str] = frozenset(SAGA_KINDS)
#: Wave-56/57 Living Seasonal primaries (16 = 9 + 7 deep),
#: pinned against
#: departments.SEASONAL_KINDS / seasonal intents by tests.
#: Literal here so binding stays import-light.  Every
#: primary opens the dynamic seasonal menu (join the named
#: live observance, equip an owned title — buttons +
#: numbered, refusals included).
SEASONAL_KINDS: tuple[str, ...] = (
    'arena_seasonal', 'arena_seasonal_calendar',
    'arena_seasonal_next', 'arena_seasonal_join',
    'arena_seasonal_random', 'arena_seasonal_stage',
    'arena_seasonal_titles', 'arena_seasonal_board',
    'arena_christmas_eve',
    # wave 57 deep primaries
    'arena_seasonal_arc', 'arena_seasonal_combo',
    'arena_seasonal_personal', 'arena_seasonal_economy',
    'arena_seasonal_countdown', 'arena_seasonal_chain',
    'arena_seasonal_traditions',
)
SEASONAL_MENU_KINDS: frozenset[str] = frozenset(SEASONAL_KINDS)
#: Hack-mas canary primary (1), pinned against
#: departments.CANARY_KINDS by tests.  Literal here so
#: binding stays import-light.  Every reply opens the
#: canary_home menu (judge/verify/quarantine buttons +
#: numbered); artifact scoped per tenant+member at dispatch.
CANARY_KINDS: tuple[str, ...] = (
    'arena_canary',
)
CANARY_MENU_KINDS: frozenset[str] = frozenset(CANARY_KINDS)
#: Wave-33 Design/UX primaries (6: /design + the five declared
#: design.* actions), pinned against
#: social.chat.design_wiring.DESIGN_KINDS by tests.  Design
#: dispatch delegates to design_wiring (fake sender); it rides
#: this binding so menu taps/numbers share one recency law.
#: Devon living-floor primaries: live exchange, nuke/insurance/
#: bunker/ICU, inflation shop, state-aware support, land by
#: country — /arena floor_* namespace, bare verbs unclaimed.
FLOOR_KINDS: tuple[str, ...] = (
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
    'arena_floor_notes', 'arena_floor_antibadword', 'arena_floor_addbadword', 'arena_floor_delbadword', 'arena_floor_listbannedwords', 'arena_floor_threads', 'arena_floor_docai', 'arena_floor_emojimix', 'arena_floor_logo', 'arena_floor_define', 'arena_floor_country', 'arena_floor_movieinfo', 'arena_floor_asawo', 'arena_floor_club', 'arena_floor_beg', 'arena_floor_clanshield', 'arena_floor_clanheat', 'arena_floor_rr', 'arena_floor_scamraid', 'arena_floor_rumour', 'arena_floor_lowkey', 'arena_floor_bank', 'arena_floor_cars', 'arena_floor_cashout', 'arena_floor_cf', 'arena_floor_cityheist', 'arena_floor_dare', 'arena_floor_devjoke', 'arena_floor_dice', 'arena_floor_eightball', 'arena_floor_exit', 'arena_floor_flip', 'arena_floor_forcesurrender', 'arena_floor_gameshop', 'arena_floor_guess', 'arena_floor_hack', 'arena_floor_hospital', 'arena_floor_img', 'arena_floor_insurance', 'arena_floor_jail', 'arena_floor_leaderboard', 'arena_floor_livescore', 'arena_floor_loveserver', 'arena_floor_mathgame', 'arena_floor_move', 'arena_floor_nextmatch', 'arena_floor_pardon', 'arena_floor_quoteofday', 'arena_floor_rank', 'arena_floor_roll', 'arena_floor_roseday', 'arena_floor_run', 'arena_floor_scamhunt', 'arena_floor_secrets', 'arena_floor_sell', 'arena_floor_shayari', 'arena_floor_ship', 'arena_floor_spray', 'arena_floor_surrender', 'arena_floor_tictactoe', 'arena_floor_topgamers', 'arena_floor_transfer', 'arena_floor_truth', 'arena_floor_tweet', 'arena_floor_urban', 'arena_floor_settlematch', 'arena_floor_hug', 'arena_floor_kiss', 'arena_floor_slap', 'arena_floor_bite', 'arena_floor_pat', 'arena_floor_poke', 'arena_floor_cuddle', 'arena_floor_dance', 'arena_floor_wave', 'arena_floor_wink', 'arena_floor_blush', 'arena_floor_cry', 'arena_floor_happy', 'arena_floor_sleep', 'arena_floor_smile', 'arena_floor_smug', 'arena_floor_stare', 'arena_floor_tickle', 'arena_floor_punch', 'arena_floor_smack', 'arena_floor_compliment', 'arena_floor_flirt', 'arena_floor_glance', 'arena_floor_goodnight', 'arena_floor_insult', 'arena_floor_roast', 'arena_floor_simp', 'arena_floor_stupid', 'arena_floor_cheers', 'arena_floor_bonk', 'arena_floor_bully', 'arena_floor_cringe', 'arena_floor_facepalm', 'arena_floor_feed', 'arena_floor_handhold', 'arena_floor_highfive', 'arena_floor_kill', 'arena_floor_lick', 'arena_floor_nom', 'arena_floor_pout', 'arena_floor_yeet', 'arena_floor_awoo', 'arena_floor_baka', 'arena_floor_wasted', 'arena_floor_animechar', 'arena_floor_youtubemedia', 'arena_floor_acertijo', 'arena_floor_addcash', 'arena_floor_givecash', 'arena_floor_adv', 'arena_floor_alive', 'arena_floor_animuquote', 'arena_floor_answer', 'arena_floor_antidisrespect', 'arena_floor_antigames', 'arena_floor_blur', 'arena_floor_boooooooot', 'arena_floor_bountydrop', 'arena_floor_claimbounty', 'arena_floor_buyvip', 'arena_floor_cap', 'arena_floor_claimjackpot', 'arena_floor_megajackpot', 'arena_floor_clean', 'arena_floor_coffee', 'arena_floor_confirm', 'arena_floor_cancel', 'arena_floor_dailycap', 'arena_floor_del', 'arena_floor_delvoice', 'arena_floor_forbeslist', 'arena_floor_globallb', 'arena_floor_groupstatus', 'arena_floor_invitebonus', 'arena_floor_iplookup', 'arena_floor_kingmaker', 'arena_floor_kingmakers', 'arena_floor_livematch', 'arena_floor_mathfact', 'arena_floor_sciencefact', 'arena_floor_pelicula', 'arena_floor_ref', 'arena_floor_remove', 'arena_floor_respectwatch', 'arena_floor_reward', 'arena_floor_rvo', 'arena_floor_savestatus', 'arena_floor_score', 'arena_floor_scores', 'arena_floor_speed', 'arena_floor_stackoverflow', 'arena_floor_stsexclude', 'arena_floor_stsinclude', 'arena_floor_switchfake', 'arena_floor_tier', 'arena_floor_vo', 'arena_floor_waste', 'arena_floor_fakemode', 'arena_floor_myschedules', 'arena_floor_schedule', 'arena_floor_unschedule', 'arena_floor_setchannel', 'arena_floor_sniff', 'arena_floor_stealthsend', 'arena_floor_targetregion', 'arena_floor_torchvoice', 'arena_floor_sora', 'arena_floor_purge4h', 'arena_floor_tagnotadmin', 'arena_floor_warnings', 'arena_floor_devonai', 'arena_floor_play', 'arena_floor_leave', 'arena_floor_season',
    'arena_floor_heist', 'arena_floor_taxes', 'arena_floor_apk', 'arena_floor_modmake', 'arena_floor_travel', 'arena_floor_buypassport', 'arena_floor_torchpass', 'arena_floor_anticall', 'arena_floor_antichannel', 'arena_floor_antigroupstatus', 'arena_floor_antiviewchannel', 'arena_floor_sellplot', 'arena_floor_giftplot', 'arena_floor_upgrade', 'arena_floor_bridgequeue', 'arena_floor_councilspend',
    'arena_floor_dashboard', 'arena_floor_landmap', 'arena_floor_bridgedrain', 'arena_floor_provision',
    'arena_floor_buybot', 'arena_floor_redeem', 'arena_floor_webdashboard',
    'arena_floor_slots', 'arena_floor_slotodds',
    'arena_floor_embassy', 'arena_floor_appeal', 'arena_floor_stamps', 'arena_floor_travelhistory',
    'arena_floor_mathboard',
    'arena_floor_pres', 'arena_floor_referendum', 'arena_floor_impeach', 'arena_floor_debate',
)
FLOOR_MENU_KINDS: frozenset[str] = frozenset(FLOOR_KINDS)
DESIGN_KINDS: tuple[str, ...] = (
    'design', 'design_identity', 'design_card', 'design_audit',
    'design_benchmark', 'design_preview', 'design_tokens',
    'design_checklist',
)
DESIGN_MENU_KINDS: frozenset[str] = frozenset(DESIGN_KINDS)

ALL_ARENA_KINDS: tuple[str, ...] = \
    ARENA_KINDS + DEPARTMENT_KINDS + LIFE_KINDS \
    + EMPIRE_KINDS + TOURNAMENT_KINDS + CARD_KINDS + DICE_KINDS \
    + CARNIVAL_KINDS + GUILD_KINDS + MOTION_KINDS + SAGA_KINDS \
    + SEASONAL_KINDS + CANARY_KINDS + FLOOR_KINDS
ARENA_MENU_KINDS: frozenset[str] = frozenset({
    "arena_home", "arena_night", "arena_heist", "arena_gov",
    # wave 55: board replies (incl. refusals) open board_menu
    "arena_board", "arena_board_join", "arena_board_roll",
    "arena_board_buy",
}) | DEPARTMENT_MENU_KINDS | LIFE_MENU_KINDS \
    | EMPIRE_MENU_KINDS | TOURNAMENT_MENU_KINDS \
    | CARD_MENU_KINDS | DICE_MENU_KINDS \
    | CARNIVAL_MENU_KINDS | GUILD_MENU_KINDS | MOTION_MENU_KINDS \
    | SAGA_MENU_KINDS | SEASONAL_MENU_KINDS \
    | CANARY_MENU_KINDS | FLOOR_MENU_KINDS
#: /arena <verb|alias> -> department primary.
_DEPARTMENT_VERBS: dict[str, str] = {
    'quest': 'arena_quest',
    'quests': 'arena_quest',
    'quickstart': 'arena_quickstart',
    'start2': 'arena_quickstart',
    'register': 'arena_register',
    'register2': 'arena_register',
    'paycheck': 'arena_paycheck',
    'promotion': 'arena_promotion',
    'exam': 'arena_promotion',
    'depart': 'arena_depart',
    'leave2': 'arena_depart',
    'return': 'arena_return',
    'return2': 'arena_return',
    'land': 'arena_land',
    'landmenu': 'arena_land',
    'districts': 'arena_districts',
    'plots': 'arena_plots',
    'buyland': 'arena_buyland',
    'buyplot': 'arena_buyland',
    'build': 'arena_build',
    'buildall': 'arena_buildall',
    'giftland': 'arena_giftland',
    'sellland': 'arena_sellland',
    'buylisted': 'arena_buylisted',
    'myplots': 'arena_myplots',
    'collectrent': 'arena_collectrent',
    'blackmarket': 'arena_blackmarket',
    'landbarons': 'arena_landbarons',
    'landconfig': 'arena_landconfig',
    'combat': 'arena_combat',
    'boss': 'arena_boss',
    'boss_join': 'arena_boss_join',
    'boss_strike': 'arena_boss_strike',
    'strike': 'arena_boss_strike',
    'contracts': 'arena_contracts',
    'armoury': 'arena_armoury',
    'armory': 'arena_armoury',
    'hire': 'arena_hire',
    'militant': 'arena_hire',
    'troops': 'arena_troops',
    'clash': 'arena_clash',
    'ring': 'arena_ring',
    'ring_join': 'arena_ring_join',
    'ring_bust': 'arena_ring_bust',
    'bust': 'arena_ring_bust',
    'defense': 'arena_defense',
    'defence': 'arena_defense',
    'jail': 'arena_jail',
    'jailstatus': 'arena_jail',
    'bail': 'arena_bail',
    'appeal': 'arena_appeal',
    'appeal2': 'arena_appeal',
    'pardon': 'arena_pardon',
    'council': 'arena_council',
    'decree': 'arena_decree',
    'ticket': 'arena_ticket',
    'support2': 'arena_ticket',
    'bunker': 'arena_bunker',
    'safe': 'arena_safe',
    'offshore': 'arena_offshore',
    'wire': 'arena_wire',
    'casino': 'arena_casino',
    'slots': 'arena_slots',
    'slots2': 'arena_slots',
    'odds': 'arena_odds',
    'crash': 'arena_crash',
    'rich_list': 'arena_rich_list',
    'richlist': 'arena_rich_list',
    'news': 'arena_news',
    'marketnews': 'arena_news',
    'kingmakers': 'arena_kingmakers',
    'world': 'arena_world',
    'world2': 'arena_world',
    'register_world': 'arena_register_world',
    'travel': 'arena_travel',
    'relocate': 'arena_relocate',
    'passport2': 'arena_passport2',
    'visa2': 'arena_visa2',
    'pass': 'arena_pass',
    'titles': 'arena_titles',
}

#: /arena <verb|alias> -> Life Sim primary (declared aliases
#: only; bare kinds are never stolen — /life stays the personal
#: life command, /market the game).
_LIFE_VERBS: dict[str, str] = {
    'life': 'arena_life', 'lifesim': 'arena_life',
    'life_needs': 'arena_life_needs', 'needs': 'arena_life_needs',
    'life_career': 'arena_life_career',
    'lifecareer': 'arena_life_career',
    'life_study': 'arena_life_study', 'study': 'arena_life_study',
    'life_gigs': 'arena_life_gigs', 'gigs': 'arena_life_gigs',
    'life_market': 'arena_life_market',
    'lifemarket': 'arena_life_market',
    'life_home': 'arena_life_home', 'lifehome': 'arena_life_home',
    'life_business': 'arena_life_business',
    'business': 'arena_life_business',
    'life_transport': 'arena_life_transport',
    'transport': 'arena_life_transport',
    'life_bank': 'arena_life_bank', 'lifebank': 'arena_life_bank',
    'life_missions': 'arena_life_missions',
    'hustle_missions': 'arena_life_missions',
    'life_gems': 'arena_life_gems', 'gemhunt': 'arena_life_gems',
    'life_politics': 'arena_life_politics',
    'lifepolitics': 'arena_life_politics',
}
#: /arena <verb> -> Empire primary (wave 49; bare verbs are
#: never stolen — /work, /land, /pass stay their existing
#: kinds, only the empire* namespace routes here).
_EMPIRE_VERBS: dict[str, str] = {
    'empire': 'arena_empire',
    'empire_work': 'arena_empire_work',
    'empire_paytax': 'arena_empire_paytax',
    'empire_transport': 'arena_empire_transport',
    'empire_garage': 'arena_empire_garage',
    'empire_promotion': 'arena_empire_promotion',
    'empire_quest': 'arena_empire_quest',
    'empire_collect': 'arena_empire_collect',
    'empire_deposit': 'arena_empire_deposit',
    'empire_land': 'arena_empire_land',
    'empire_auction': 'arena_empire_auction',
    'empire_rentinfo': 'arena_empire_rentinfo',
    'empire_pass': 'arena_empire_pass',
    'empire_checkout': 'arena_empire_checkout',
    'empire_bunker': 'arena_empire_bunker',
    'empire_safe': 'arena_empire_safe',
    # Personal Vault plain alias for the same primary;
    # safe folded into the bank vault, no second door.
    'empire_vault': 'arena_empire_safe',
    'empire_council': 'arena_empire_council',
    'empire_decree': 'arena_empire_decree',
    'empire_hub': 'arena_empire_hub',
    'empire_mercenary': 'arena_empire_mercenary',
    'empire_vest': 'arena_empire_vest',
    'empire_mine': 'arena_empire_mine',
    'empire_index': 'arena_empire_index',
    'empire_bail': 'arena_empire_bail',
}
#: /arena <verb> -> Championship primary (wave 51; bare cup
#: aliases live only in the /arena namespace).
_TOURNAMENT_VERBS: dict[str, str] = {
    'tournament': 'arena_tournament',
    'cup': 'arena_tournament',
    'tournament_enter': 'arena_tournament_enter',
    'cup_enter': 'arena_tournament_enter',
    'tournament_withdraw': 'arena_tournament_withdraw',
    'cup_withdraw': 'arena_tournament_withdraw',
    'tournament_bet': 'arena_tournament_bet',
    'cup_bet': 'arena_tournament_bet',
    'tournament_tactic': 'arena_tournament_tactic',
    'cup_tactic': 'arena_tournament_tactic',
    'tournament_bracket': 'arena_tournament_bracket',
    'cup_bracket': 'arena_tournament_bracket',
    'tournament_honours': 'arena_tournament_honours',
    'cup_honours': 'arena_tournament_honours',
    'hall_of_fame': 'arena_tournament_honours',
    'tournament_advance': 'arena_tournament_advance',
    'cup_advance': 'arena_tournament_advance',
}
#: /arena <verb> -> Card Atelier primary (wave 51; bare
#: land/rich_list verbs stay their existing primaries).
_CARD_VERBS: dict[str, str] = {
    'land_card': 'arena_land_card',
    'landcard': 'arena_land_card',
    'rich_list_card': 'arena_rich_list_card',
    'richlistcard': 'arena_rich_list_card',
    'rich_card': 'arena_rich_list_card',
    'tournament_card': 'arena_tournament_card',
    'tournamentcard': 'arena_tournament_card',
    'cup_card': 'arena_tournament_card',
}
#: /arena <verb> -> Dice table primary (bare dice lives only
#: in the /arena namespace; no bare kind is stolen).
_DICE_VERBS: dict[str, str] = {
    'dice': 'arena_dice',
    'dice_table': 'arena_dice',
}
#: /arena <verb> -> Canary primary (bare canary lives only
#: in the /arena namespace; no bare kind is stolen).
_CANARY_VERBS: dict[str, str] = {
    'canary': 'arena_canary',
    'judge_canary': 'arena_canary',
}
#: /arena <verb> -> Carnival primary (wave 54; bare
#: carnival/fair aliases live only in the /arena namespace).
_CARNIVAL_VERBS: dict[str, str] = {
    'carnival': 'arena_carnival',
    'fair': 'arena_carnival',
    'carnival_pass': 'arena_carnival_pass',
    'fair_pass': 'arena_carnival_pass',
    'carnival_stalls': 'arena_carnival_stalls',
    'fair_stalls': 'arena_carnival_stalls',
    'carnival_games': 'arena_carnival_games',
    'fair_games': 'arena_carnival_games',
    'carnival_shows': 'arena_carnival_shows',
    'fair_shows': 'arena_carnival_shows',
    'carnival_quest': 'arena_carnival_quest',
    'fair_quest': 'arena_carnival_quest',
    'carnival_board': 'arena_carnival_board',
    'fair_board': 'arena_carnival_board',
    'carnival_advance': 'arena_carnival_advance',
    'fair_advance': 'arena_carnival_advance',
}
#: /arena <verb> -> Guild primary (wave 54; bare guild
#: aliases live only in the /arena namespace).
_GUILD_VERBS: dict[str, str] = {
    'guild': 'arena_guild',
    'guilds': 'arena_guild',
    'guild_found': 'arena_guild_found',
    'guild_join': 'arena_guild_join',
    'guild_leave': 'arena_guild_leave',
    'guild_treasury': 'arena_guild_treasury',
    'guild_contribute': 'arena_guild_treasury',
    'guild_quests': 'arena_guild_quests',
    'guild_war': 'arena_guild_war',
    'guild_diplomacy': 'arena_guild_diplomacy',
    'guild_pacts': 'arena_guild_diplomacy',
    'guild_board': 'arena_guild_board',
}
_MOTION_VERBS: dict[str, str] = {
    'festival_card': 'festival_card',
    'festivalcard': 'festival_card',
    'motion_festival': 'festival_card',
    'arena_moment_card': 'arena_moment_card',
    'moment_card': 'arena_moment_card',
    'arena_moment': 'arena_moment_card',
}
#: /arena <verb> -> Saga primary (wave 55; bare saga/renown
#: aliases live only in the /arena namespace, and the nested
#: /arena saga choose|rep|npc|history forms route in
#: handle_arena_command).
_SAGA_VERBS: dict[str, str] = {
    'saga': 'arena_saga',
    'saga_choose': 'arena_saga_choose',
    'saga_rep': 'arena_saga_rep',
    'renown': 'arena_saga_rep',
    'saga_npc': 'arena_saga_npc',
    'saga_history': 'arena_saga_history',
}
#: /arena <verb> -> Living Seasonal primary (wave 56; bare
#: seasonal/holidays/christmas_eve aliases live only in the
#: /arena namespace, and the nested /arena seasonal
#: calendar|next|join|… forms route in handle_arena_command).
_SEASONAL_VERBS: dict[str, str] = {
    'seasonal': 'arena_seasonal',
    'today_fest': 'arena_seasonal',
    'seasonal_calendar': 'arena_seasonal_calendar',
    'holidays': 'arena_seasonal_calendar',
    'seasonal_next': 'arena_seasonal_next',
    'seasonal_join': 'arena_seasonal_join',
    'seasonal_random': 'arena_seasonal_random',
    'seasonal_stage': 'arena_seasonal_stage',
    'seasonal_titles': 'arena_seasonal_titles',
    'seasonal_board': 'arena_seasonal_board',
    'seasonal_arc': 'arena_seasonal_arc',
    'seasonal_combo': 'arena_seasonal_combo',
    'seasonal_personal': 'arena_seasonal_personal',
    'seasonal_economy': 'arena_seasonal_economy',
    'seasonal_countdown': 'arena_seasonal_countdown',
    'seasonal_chain': 'arena_seasonal_chain',
    'seasonal_traditions': 'arena_seasonal_traditions',
    'christmas_eve': 'arena_christmas_eve',
    'christmas_eve_carnival': 'arena_christmas_eve',
}
# Pre-rename /arena verbs: hidden aliases to the same primaries,
# never catalogued (git history).
_EMPIRE_VERBS.update({
    verb.replace("empire", "septorch"): kind
    for verb, kind in list(_EMPIRE_VERBS.items())})
#: Pre-rename primary kinds -> current kind (hidden aliases).
LEGACY_EMPIRE_KINDS: dict[str, str] = {
    kind.replace("arena_empire", "arena_septorch"): kind
    for kind in EMPIRE_KINDS}
#: Wave-50 naming: pre-rename rich-list/board primaries and
#: /arena verbs, hidden aliases to the same leaves.
LEGACY_ARENA_KINDS: dict[str, str] = {
    **LEGACY_EMPIRE_KINDS,
    "arena_floor_septorchai": "arena_floor_devonai",
    "arena_forbes": "arena_rich_list",
    "arena_monopoly": "arena_board",
    "arena_monopoly_join": "arena_board_join",
    "arena_monopoly_roll": "arena_board_roll",
    "arena_monopoly_buy": "arena_board_buy",
    # Board-build door spellings ride arena_board's build
    # verb (handle_arena_command prepends "build").
    "arena_board_build": "arena_board",
    "arena_monopoly_build": "arena_board",
}
_LEGACY_VERBS: dict[str, str] = {
    "floor_septorchai": "arena_floor_devonai",
    "forbes": "arena_rich_list",
    "monopoly": "arena_board",
    "monopoly_join": "arena_board_join",
    "monopoly_roll": "arena_board_roll",
    "monopoly_buy": "arena_board_buy",
    "board_build": "arena_board",
    "monopoly_build": "arena_board",
    # Plain garage words in the /arena namespace only.
    "garage": "arena_empire_garage",
    "licence": "arena_empire_garage",
    "license": "arena_empire_garage",
}
#: ``/arena <verb>`` forms the living world owns beyond the 43
#: verbs: wave 26 declared ``menu``/``clock`` in the catalog
#: section; ``home`` is the menu verb proper.
_EXTRA_LIVING_VERBS = {"menu": "arena_home",
                       "clock": "arena_clock"}

#: Verbs owned by the pre-existing ``/arena`` handlers — PvP
#: (runtime_games._control_arena) and the content/self-
#: improvement arena.  Classification returns None for these;
#: the existing handler runs untouched.
PRESERVED_ARENA_VERBS: frozenset[str] = frozenset({
    # PvP / raid boss
    "challenge", "raid", "accept",
    # content / self-improvement arena
    "status", "run", "topics", "stream", "export", "approve",
    "deny", "promote", "ship", "apply", "reject", "scores",
    "sample", "schedule", "topic", "builds", "stats",
    "interval",
})
assert not (set(ARENA_VERBS) & PRESERVED_ARENA_VERBS), \
    "living verb collides with a preserved /arena verb"
assert not (set(_DEPARTMENT_VERBS) & PRESERVED_ARENA_VERBS), \
    "department verb collides with a preserved /arena verb"
assert not (set(DEPARTMENT_KINDS) & set(ARENA_KINDS)), \
    "department primary collides with a core primary"
assert not (set(_LIFE_VERBS) & PRESERVED_ARENA_VERBS), \
    "life verb collides with a preserved /arena verb"
assert not (set(LIFE_KINDS) & set(ARENA_KINDS)), \
    "life primary collides with a core primary"
assert not (set(LIFE_KINDS) & set(DEPARTMENT_KINDS)), \
    "life primary collides with a department primary"
assert not (set(_EMPIRE_VERBS) & PRESERVED_ARENA_VERBS), \
    "empire verb collides with a preserved /arena verb"
assert not (set(EMPIRE_KINDS) & set(ARENA_KINDS)), \
    "empire primary collides with a core primary"
assert not (set(EMPIRE_KINDS) & set(DEPARTMENT_KINDS)), \
    "empire primary collides with a department primary"
assert not (set(EMPIRE_KINDS) & set(LIFE_KINDS)), \
    "empire primary collides with a life primary"
assert not (set(_TOURNAMENT_VERBS) & PRESERVED_ARENA_VERBS), \
    "tournament verb collides with a preserved /arena verb"
assert not (set(TOURNAMENT_KINDS) & set(ARENA_KINDS)), \
    "tournament primary collides with a core primary"
assert not (set(TOURNAMENT_KINDS) & set(DEPARTMENT_KINDS)), \
    "tournament primary collides with a department primary"
assert not (set(TOURNAMENT_KINDS) & set(LIFE_KINDS)), \
    "tournament primary collides with a life primary"
assert not (set(TOURNAMENT_KINDS) & set(EMPIRE_KINDS)), \
    "tournament primary collides with an empire primary"
assert not (set(_CARD_VERBS) & PRESERVED_ARENA_VERBS), \
    "card verb collides with a preserved /arena verb"
assert not (set(CARD_KINDS) & set(ARENA_KINDS)), \
    "card primary collides with a core primary"
assert not (set(CARD_KINDS) & set(DEPARTMENT_KINDS)), \
    "card primary collides with a department primary"
assert not (set(CARD_KINDS) & set(TOURNAMENT_KINDS)), \
    "card primary collides with a tournament primary"
assert not (set(_DICE_VERBS) & PRESERVED_ARENA_VERBS), \
    "dice verb collides with a preserved /arena verb"
assert not (set(DICE_KINDS) & set(ARENA_KINDS)), \
    "dice primary collides with a core primary"
assert not (set(DICE_KINDS) & set(DEPARTMENT_KINDS)), \
    "dice primary collides with a department primary"
assert not (set(DICE_KINDS) & set(TOURNAMENT_KINDS)), \
    "dice primary collides with a tournament primary"
assert not (set(DICE_KINDS) & set(CARD_KINDS)), \
    "dice primary collides with a card primary"
assert not (set(_CANARY_VERBS) & PRESERVED_ARENA_VERBS), \
    "canary verb collides with a preserved /arena verb"
assert not (set(CANARY_KINDS) & set(ALL_ARENA_KINDS)
            - set(CANARY_KINDS)), \
    "canary primary collides with a prior primary"
assert not (set(_CARNIVAL_VERBS) & PRESERVED_ARENA_VERBS), \
    "carnival verb collides with a preserved /arena verb"
assert not (set(CARNIVAL_KINDS) & set(ALL_ARENA_KINDS)
            - set(CARNIVAL_KINDS)), \
    "carnival primary collides with a prior primary"
assert not (set(_GUILD_VERBS) & PRESERVED_ARENA_VERBS), \
    "guild verb collides with a preserved /arena verb"
assert not (set(GUILD_KINDS) & set(ALL_ARENA_KINDS)
            - set(GUILD_KINDS)), \
    "guild primary collides with a prior primary"
assert not (set(_CARNIVAL_VERBS) & set(_GUILD_VERBS)), \
    "carnival/guild verbs collide"
assert not (set(_SEASONAL_VERBS) & PRESERVED_ARENA_VERBS), \
    "seasonal verb collides with a preserved /arena verb"
assert not (set(SEASONAL_KINDS) & set(ALL_ARENA_KINDS)
            - set(SEASONAL_KINDS)), \
    "seasonal primary collides with a prior primary"
assert not (set(_SEASONAL_VERBS) & set(_CARNIVAL_VERBS)
            | set(_SEASONAL_VERBS) & set(_GUILD_VERBS)
            | set(_SEASONAL_VERBS) & set(_SAGA_VERBS)), \
    "seasonal verbs collide with a prior department"

#: Tenants served per heartbeat firing by default.  Bounded so a
#: fleet of groups can never monopolise the background lane;
#: fairness rotation serves everyone within ceil(N/budget)
#: firings (15m heartbeat).  ``NM_ARENA_TICK_BUDGET=0`` = all.
DEFAULT_TICK_BUDGET = 128


def is_arena_kind(kind: str) -> bool:
    token = str(kind or "").strip().lower()
    return token in ALL_ARENA_KINDS or token in LEGACY_ARENA_KINDS


_FLOOR_VERBS: dict[str, str] = {
    'floor_' + kind[len('arena_floor_'):]: kind
    for kind in FLOOR_KINDS}


def classify_arena_verb(verb: str) -> str | None:
    """``/arena <verb>`` -> living-world primary kind, or None
    when the verb belongs to the preserved PvP/content handler
    (or to nobody — the existing handler's unknown-verb path,
    a topic run, stays exactly as it was)."""
    token = str(verb or "").strip().lower().split("@")[0]
    if not token or token in PRESERVED_ARENA_VERBS:
        return None
    if token in _EXTRA_LIVING_VERBS:
        return _EXTRA_LIVING_VERBS[token]
    entry = resolve_command(token)
    if entry is not None and entry["verb"] == token:
        return entry["name"]
    return (_DEPARTMENT_VERBS.get(token)
            or _LIFE_VERBS.get(token)
            or _EMPIRE_VERBS.get(token)
            or _TOURNAMENT_VERBS.get(token)
            or _CARD_VERBS.get(token)
            or _DICE_VERBS.get(token)
            or _CANARY_VERBS.get(token)
            or _CARNIVAL_VERBS.get(token)
            or _GUILD_VERBS.get(token)
            or _MOTION_VERBS.get(token)
            or _SAGA_VERBS.get(token)
            or _SEASONAL_VERBS.get(token)
            or _LEGACY_VERBS.get(token)
            or _FLOOR_VERBS.get(token))


# ── command context / result ────────────────────────────────────

@dataclass(frozen=True)
class ArenaCommandContext:
    """Who is asking, where — built by the dispatcher from the
    inbound message (same shape discipline as wave26's
    CommandContext).  Everything tenant/authority-shaped
    derives from this; handlers never guess an identity."""

    platform: str = "whatsapp"
    chat_id: str = ""
    chat_key: str = ""          # platform:chat_id, when known
    chat_kind: str = "dm"       # dm | group | channel
    sender_id: str = ""
    sender_name: str = ""
    is_owner: bool = False      # system owner (NOT a tenant role)
    is_group_owner: bool = False
    is_group_admin: bool = False
    is_moderator: bool = False
    tenant_id: str = ""         # explicit override wins
    message_id: str = ""        # platform message id (op_id)
    surface: str = ""           # parity surface id, when known

    @property
    def tenant(self) -> str:
        if self.tenant_id:
            return self.tenant_id
        if self.chat_key:
            return self.chat_key
        platform = (self.platform or "chat").strip().lower()
        if self.chat_kind in ("group", "channel") and self.chat_id:
            return f"{platform}:{self.chat_id}"
        return f"{platform}:user:{self.sender_id or self.chat_id}"

    @property
    def member(self) -> str:
        return str(self.sender_id or "").strip()

    @property
    def role(self) -> str:
        """The caller's role IN THIS TENANT.  System-owner
        identity deliberately does not appear: in a stranger's
        group the owner is a member unless the room made them
        admin (tenant sovereignty).  In their own DM workspace
        the sender owns the tenant."""
        if self.is_group_owner:
            return "group_owner"
        if self.is_group_admin:
            return "group_admin"
        if self.is_moderator:
            return "moderator"
        if self.chat_kind not in ("group", "channel"):
            return "group_owner"
        return "member"


@dataclass
class ArenaResult:
    """One dispatched arena command, ready for the surface.

    ``reply`` is the text to send (empty ONLY when
    ``duplicate`` — another surface already answered this
    message id).  ``menu`` carries the platform render spec
    (WhatsApp buttons/list or Telegram keyboard) when the
    command opened a menu; the numbered text is always in
    ``reply`` so a button-less route loses nothing.
    ``notify_delivered`` / ``notify_pending`` account for every
    notify intent: delivered through the ledger, suppressed as
    duplicate, failed with a reason, or pending for the caller
    when no transport resolved — never silently dropped."""

    ok: bool
    command: str | None
    reply: str
    tenant: str
    member: str
    role: str
    duplicate: bool = False
    result: dict[str, Any] = field(default_factory=dict)
    menu: dict[str, Any] | None = None
    wa_route: dict[str, Any] | None = None
    notify_delivered: list[dict[str, Any]] = field(
        default_factory=list)
    notify_pending: list[dict[str, Any]] = field(
        default_factory=list)


# ── arena / ledger / transport resolution ───────────────────────

_ARENA_CACHE: dict[tuple[str, str], Arena] = {}
_ARENA_CACHE_LOCK = threading.Lock()


def resolve_arena(context: Any = None, *,
                  arena: Arena | None = None) -> Arena:
    """The living-world Arena for this process/context.

    Explicit ``arena=`` (tests) > ``context.extras[
    "living_arena"]`` (integrator-bound; NOT ``extras["arena"]``
    — that name belongs to the content arena) > env
    ``NM_ARENA_DATA_DIR``/``NM_ARENA_ECONOMY_DIR`` > the engine
    defaults (the same store wave 26's ``/arena`` branch used).
    Cached per store so every surface shares one lock domain."""
    if arena is not None:
        return arena
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) \
            and extras.get("living_arena") is not None:
        return extras["living_arena"]
    data_dir = os.environ.get("NM_ARENA_DATA_DIR") or ""
    economy_dir = os.environ.get("NM_ARENA_ECONOMY_DIR") or ""
    key = (data_dir, economy_dir)
    with _ARENA_CACHE_LOCK:
        cached = _ARENA_CACHE.get(key)
        if cached is None:
            cached = Arena(
                data_dir=data_dir or None,
                economy_dir=economy_dir or None)
            _ARENA_CACHE[key] = cached
        return cached


def _resolve_ledger(context: Any, explicit: Any = None) -> Any:
    if explicit is not None:
        return explicit
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) \
            and extras.get("notification_ledger") is not None:
        return extras["notification_ledger"]
    db = getattr(context, "db", None)
    if db is not None:
        from ..social.chat.notification_ledger import notification_ledger_for
        return notification_ledger_for(db)
    return None


def _resolve_gateway(context: Any, explicit: Any = None) -> Any:
    if explicit is not None:
        return explicit
    gateway = getattr(context, "gateway", None)
    if gateway is not None:
        return gateway
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        return extras.get("gateway")
    return None


def notify_destination(tenant: str, member: str
                       ) -> tuple[str, str] | None:
    """(platform, chat_key) a notify intent goes to, or None
    when it cannot be derived honestly.

    ``member == "group"`` -> the tenant room itself.  A real
    member -> their DM on the tenant's platform (WhatsApp
    digits/LID, Telegram numeric id).  Anything else returns
    None: the caller records a named delivery failure instead
    of leaking personal text into the room or guessing."""
    platform, _, chat = str(tenant or "").partition(":")
    platform = platform.strip().lower()
    member = str(member or "").strip()
    if not platform or not chat:
        return None
    if member in ("", "group"):
        return platform, f"{platform}:{chat}"
    if platform == "whatsapp":
        if member.startswith("lid:"):
            digits = member[4:]
            return ("whatsapp", f"whatsapp:{digits}@lid") \
                if digits.isdigit() else None
        digits = "".join(c for c in member if c.isdigit())
        if digits and len(digits) >= 7:
            return "whatsapp", f"whatsapp:{digits}@s.whatsapp.net"
        return None
    if platform.startswith("telegram"):
        if member.lstrip("-").isdigit():
            return platform, f"{platform}:{member}"
        return None
    # other platforms: the member id IS the DM chat id shape
    # (discord user id, local name); the gateway refuses
    # honestly if the route cannot serve it
    return platform, f"{platform}:{member}"


def deliver_arena_notifications(
        intents: Iterable[dict[str, Any]], *,
        context: Any = None, ledger: Any = None,
        gateway: Any = None, transport: Callable | None = None,
        surface: str = "arena",
        now: float | None = None) -> dict[str, Any]:
    """Deliver notify intents exactly once through the shared
    ledger.  ``transport(tenant, member, text, intent)`` is the
    fake/real seam; without one, the resolved gateway sends
    (system-notification stamped, so the gateway's own outbound
    guard composes).  No ledger or no transport = intents come
    back ``pending`` — labelled, never faked delivered."""
    rows = [dict(i) for i in (intents or [])]
    if not rows:
        return {"delivered": [], "pending": []}
    # Wave 63 sibling audit: personal + group intents for one
    # event (world decree) are two notices only while their
    # destinations differ.  In a DM-shaped tenant both resolve
    # to the same chat — keep the personal (detailed) one, drop
    # the group echo for that event/destination.
    _personal: set[tuple[str, str]] = set()
    for _row in rows:
        _member = str(_row.get("member") or "group")
        if _member in ("", "group"):
            continue
        _dest = notify_destination(
            str(_row.get("tenant") or ""), _member)
        _event = str(_row.get("event_key")
                     or _row.get("key") or "")
        if _dest and _event:
            _personal.add((_dest[1], _event))
    if _personal:
        _kept = []
        for _row in rows:
            _member = str(_row.get("member") or "group")
            if _member in ("", "group"):
                _dest = notify_destination(
                    str(_row.get("tenant") or ""), _member)
                _event = str(_row.get("event_key")
                             or _row.get("key") or "")
                _base = _event[:-len(":group")] \
                    if _event.endswith(":group") else _event
                if _dest and (_dest[1], _base) in _personal:
                    continue
            _kept.append(_row)
        rows = _kept
    ledger = _resolve_ledger(context, ledger)
    if transport is None:
        gw = _resolve_gateway(context, gateway)
        if gw is not None:
            def transport(tenant, member, text, intent, _gw=gw):
                dest = notify_destination(tenant, member)
                if dest is None:
                    raise ValueError(
                        f"no derivable destination for member "
                        f"{member!r} in tenant {tenant!r}")
                platform, chat_key = dest
                result = _gw.send(
                    platform, chat_key, text,
                    system_notification=True,
                    notification_event_id=str(
                        intent.get("event_key") or ""),
                    notification_class="arena")
                if result is not None and \
                        getattr(result, "ok", True) is False:
                    raise RuntimeError(
                        str(getattr(result, "error", "")
                            or "gateway send failed"))
                return str(getattr(result, "message_id", "")
                           or "")
    if ledger is None or transport is None:
        return {"delivered": [], "pending": rows,
                "reason": "no_ledger" if ledger is None
                else "no_transport"}

    def _transport(person: str, text: str,
                   intent: dict[str, Any]) -> str:
        return str(transport(
            str(intent.get("tenant") or ""),
            str(intent.get("member") or "group"),
            text, intent) or "")

    delivered = Arena.deliver_notifications(
        rows, ledger, _transport, surface=surface, now=now)
    return {"delivered": delivered, "pending": []}


# ── command dispatch ────────────────────────────────────────────

def _op_id(ctx: ArenaCommandContext, command: str) -> str:
    """Scoped exactly-once op_id from the platform message id.
    No message id = no op_id: a legitimately repeated command
    is never false-deduped."""
    if not ctx.message_id:
        return ""
    material = (f"{ctx.tenant}|{ctx.member}|{command}|"
                f"{ctx.message_id}")
    digest = hashlib.sha256(material.encode()).hexdigest()[:24]
    return f"arena-cmd:{digest}"


def _menu_render(out: dict[str, Any], ctx: ArenaCommandContext
                 ) -> tuple[dict[str, Any] | None,
                            dict[str, Any] | None]:
    """(menu spec, WA route pick) for a menu-opening result."""
    result = out.get("result") or {}
    platform = (ctx.platform or "").strip().lower()
    if platform == "whatsapp" and result.get("whatsapp"):
        route = None
        try:
            from ..social.chat.wa_routes import arena_wa_route
            route = arena_wa_route(
                out.get("command") or "arena_home",
                chat_kind=ctx.chat_kind)
        except Exception:  # noqa: BLE001 - render never sinks
            route = None
        return dict(result["whatsapp"]), route
    if platform.startswith("telegram") \
            and result.get("telegram"):
        return dict(result["telegram"]), None
    return None, None


def _finish(out: dict[str, Any], ctx: ArenaCommandContext, *,
            context: Any, ledger: Any, gateway: Any,
            transport: Callable | None,
            now: float | None) -> ArenaResult:
    result = out.get("result") or {}
    duplicate = bool(result.get("duplicate")
                     or out.get("duplicate"))
    menu, wa_route = (None, None) if duplicate else \
        _menu_render(out, ctx)
    notify = [] if duplicate else [
        {**intent, "tenant": ctx.tenant}
        for intent in (out.get("notify") or [])]
    delivery = deliver_arena_notifications(
        notify, context=context, ledger=ledger,
        gateway=gateway, transport=transport,
        surface=ctx.surface or "arena", now=now)
    return ArenaResult(
        ok=bool(out.get("ok")), command=out.get("command"),
        # exactly-once reply: a duplicate message id was
        # already answered by the first surface — stand down
        reply="" if duplicate else str(out.get("reply") or ""),
        tenant=ctx.tenant, member=ctx.member, role=ctx.role,
        duplicate=duplicate, result=result, menu=menu,
        wa_route=wa_route,
        notify_delivered=delivery["delivered"],
        notify_pending=delivery["pending"])


def _resolve_hub(context, arena, departments):
    from .departments import resolve_departments
    return resolve_departments(context, arena=arena,
                               hub=departments)


_MENU_EXPLORE_SOURCES = {
    "home": "home", "night_menu": "nightlife",
    "heist_menu": "heist", "gov_menu": "gov",
    "wallet": "wallet", "work_menu": "jobs",
    "markets_menu": "markets", "passport_menu": "passport",
    "board_menu": "board",
}


def feed_core_quest_events(out, ctx, *, context, engine,
                           departments, op_id, now, args=(),
                           events=None):
    """Feed a core result's quest events into the hub QuestBook
    exactly once and surface progress/buttons (wave 31).

    Duplicate results still feed (same derived op_ids replay
    the quest receipt; a crash between verb and first feed
    heals) but never surface — the first surface answered.
    A feed failure is named on the reply; the core verb that
    already succeeded is never un-happened by its quest."""
    result = out.get("result") or {}
    if not isinstance(result, dict):
        return out
    if events is None:
        events = quest_events_for(
            out.get("command") or "", ctx.member, result, args)
    if not events:
        return out
    duplicate = bool(result.get("duplicate")
                     or out.get("duplicate"))
    # no message id = each call is a legitimately distinct verb;
    # mint a unique feed base so repeats count (work x2) without
    # ever false-deduping, while message-id feeds derive from
    # the command op and replay exactly
    if not op_id:
        material = (f"{ctx.tenant}|{ctx.member}|"
                    f"{out.get('command')}|{time.time_ns()}")
        base_op = "arena-feed:" + hashlib.sha256(
            material.encode()).hexdigest()[:24]
    else:
        base_op = op_id
    guild_summary = None
    try:
        hub = _resolve_hub(context, engine, departments)
        summary = hub.feed_quest_events(
            ctx.tenant, ctx.member, events, base_op=base_op,
            now=now)
        # wave 54: the same proven core events feed a claimed
        # guild quest exactly once (work/checkin/deposit/…)
        guild_summary = hub.feed_guild_events(
            ctx.tenant, ctx.member, events, base_op=base_op,
            now=now)
    except Exception as exc:  # noqa: BLE001 - named, verb stands
        summary = {"ok": False, "errors": [{
            "reason": "quest_feed_error",
            "detail": f"{type(exc).__name__}: {exc}"[:200]}]}
        hub = None
    out = dict(out)
    result = dict(result)
    result["quest_feed"] = summary
    if guild_summary and (guild_summary.get("fed")
                          or guild_summary.get("errors")):
        result["guild_quest_feed"] = guild_summary
        if guild_summary.get("notify") and not duplicate:
            out["notify"] = list(out.get("notify") or []) \
                + guild_summary["notify"]
        if not duplicate:
            for done in guild_summary.get("completed") or []:
                if done.get("reply"):
                    out["reply"] = (str(out.get("reply") or "")
                                    + "\n\n⚜ "
                                    + str(done["reply"]))
    out["result"] = result
    if duplicate:
        return out
    mutating = any(e.get("mutating") for e in events)
    # mutating verbs earn the quest buttons; read/menu verbs
    # keep their own menu and session (a bare number must mean
    # the menu just shown) and only note a fresh completion
    surface = bool(mutating and (summary.get("advanced")
                                 or summary.get("completed")
                                 or summary.get("claimable_total")))
    if not mutating and summary.get("completed"):
        lines = (summary.get("progress") or {}).get("lines") or []
        if lines:
            out["reply"] = (str(out.get("reply") or "")
                            + "\n\n🎯 Quest update:\n"
                            + "\n".join(lines)
                            + "\n🎁 Claim: /arena quest claim")
    if surface and hub is not None:
        lines = (summary.get("progress") or {}).get("lines") or []
        body = "🎯 Quest update:\n" + "\n".join(lines)
        try:
            menu = hub.open_quest_menu(
                ctx.tenant, ctx.member, "",
                float(now if now is not None else time.time()))
            result.update(menu)
            out["reply"] = (str(out.get("reply") or "")
                            + "\n\n" + menu["numbered"])
        except Exception as exc:  # noqa: BLE001 - named
            out["reply"] = (str(out.get("reply") or "")
                            + "\n\n" + body
                            + "\n⚠️ Quest buttons unavailable ("
                            + type(exc).__name__ + ").")
    if summary.get("errors"):
        out["reply"] = (str(out.get("reply") or "")
                        + "\n⚠️ Quest progress could not be "
                          "recorded ("
                        + str(summary["errors"][0].get("reason"))
                        + ") — the action itself stands; "
                          "retrying the command heals it.")
    return out


def _normalize_saga_out(out: dict[str, Any]) -> dict[str, Any]:
    """Saga result -> the hub result shape runtime binds.

    Wave-47 results carry ``result["menu"]`` as a payload dict
    and ``result["actions"]``; every other department carries
    ``result["menu"]`` as the menu id plus
    ``result["menu_actions"]``.  Without this the runtime
    bound the home menu's actions under saga labels."""
    out = dict(out)
    result = dict(out.get("result") or {})
    menu = result.get("menu")
    actions = []
    if isinstance(menu, dict):
        actions = list(menu.get("actions") or [])
    actions = actions or list(result.get("actions") or [])
    if actions:
        result["menu_actions"] = [
            {"id": str(a.get("id") or ""),
             "label": str(a.get("label") or a.get("id") or ""),
             "command": str(a.get("command") or ""),
             "args": "", "handler": "saga_action"}
            for a in actions if isinstance(a, dict)
            and a.get("id")][:10]
    result["menu"] = "saga"
    out["result"] = result
    return out


def _dispatch_saga(ctx, command, args, *, engine, now):
    from .wave47_saga_routing import dispatch_saga_command
    out = dispatch_saga_command(
        engine, ctx.tenant, ctx.member, command, args,
        role=ctx.role, now=now, message_id=ctx.message_id,
        platform=ctx.platform)
    return _normalize_saga_out(out)


def handle_arena_command(
        kind: str, tail: str, ctx: ArenaCommandContext, *,
        context: Any = None, arena: Arena | None = None,
        departments: Any = None,
        ledger: Any = None, gateway: Any = None,
        transport: Callable | None = None,
        now: float | None = None,
        rng: Any = None) -> ArenaResult | None:
    """Dispatch one arena command.  ``None`` = not ours.

    Accepts the 43 core primaries, the 60 department
    primaries, and the ``arena`` kind with a living/department
    verb or alias tail (``/arena checkin``, ``/arena quest``,
    ``/arena menu``).  ``/arena`` with a preserved PvP/content
    verb — or an unknown verb, which the content handler treats
    as a topic — returns None so the existing handler runs
    untouched.  Core dispatches through ``commands.dispatch``,
    departments through ``DepartmentHub.dispatch``, both with
    tenant/member/role/message-id exactly-once."""
    token = str(kind or "").strip().lower().lstrip("/")
    token = token.split("@")[0]
    args: list[str] = []
    if token == "arena":
        parts = str(tail or "").strip().split()
        if not parts:
            # bare /arena is the content arena's status page —
            # preserved, not claimed by the living world
            return None
        command = classify_arena_verb(parts[0])
        if command is None:
            return None
        args = parts[1:]
        if parts[0].lower() in ("board_build",
                                "monopoly_build"):
            args = ["build"] + args
    elif token in LEGACY_ARENA_KINDS:
        command = LEGACY_ARENA_KINDS[token]
        args = str(tail or "").strip().split()
        if token in ("arena_board_build",
                     "arena_monopoly_build"):
            args = ["build"] + args
    elif token in ALL_ARENA_KINDS or token in DESIGN_KINDS:
        command = token
        args = str(tail or "").strip().split()
    else:
        return None
    if command == "arena_saga" and args:
        # /arena saga choose 1 == /arena saga_choose 1: the
        # saga home verb routes a leading sub-verb to its
        # primary (wave-47 nested grammar)
        _saga_sub = {"choose": "arena_saga_choose",
                     "stance": "arena_saga_choose",
                     "pick": "arena_saga_choose",
                     "rep": "arena_saga_rep",
                     "reputation": "arena_saga_rep",
                     "renown": "arena_saga_rep",
                     "npc": "arena_saga_npc",
                     "memory": "arena_saga_npc",
                     "people": "arena_saga_npc",
                     "history": "arena_saga_history",
                     "past": "arena_saga_history",
                     "status": "arena_saga",
                     "chapter": "arena_saga"}
        sub = _saga_sub.get(args[0].lower())
        if sub:
            command, args = sub, args[1:]
    if command == "arena_life" and args:
        # /arena life needs eat == /arena needs eat: the life
        # home verb routes a leading sub-verb to its primary
        sub = _LIFE_VERBS.get(args[0].lower())
        if sub and sub != "arena_life":
            command, args = sub, args[1:]
    if not ctx.member:
        return ArenaResult(
            ok=False, command=command,
            reply="arena needs a sender — run it from your "
                  "account in the chat.",
            tenant=ctx.tenant, member="", role=ctx.role)
    engine = resolve_arena(context, arena=arena)
    if command == "arena_clock":
        clock = engine.clock(ctx.tenant, now=now)
        return ArenaResult(
            ok=bool(clock.get("ok")), command=command,
            reply=(f"🕰 {clock.get('world', 'arena')} — "
                   f"{clock.get('weekday', '')} "
                   f"{clock.get('local_time', '')} "
                   f"{clock.get('timezone', '')} · "
                   f"{'/'.join(clock.get('phases') or []) or 'closed'}"),
            tenant=ctx.tenant, member=ctx.member, role=ctx.role,
            result=clock)
    if command in SAGA_KINDS:
        out = _dispatch_saga(ctx, command, args,
                             engine=engine, now=now)
        return _finish(out, ctx, context=context,
                       ledger=ledger, gateway=gateway,
                       transport=transport, now=now)
    if command in DESIGN_KINDS:
        from ..social.chat.design_wiring import handle_design_command
        out = handle_design_command(
            command, args, ctx.tenant, ctx.member,
            platform=ctx.platform,
            op_id=_op_id(ctx, command), now=now,
            context=context)
        return _finish(out, ctx, context=context,
                       ledger=ledger, gateway=gateway,
                       transport=transport, now=now)
    if command in FLOOR_KINDS:
        from .floor_feeds import default_feed
        from .living_floor import Floor

        def _floor_bank_gate(tenant, member, verb, amount):
            # One bank rule at the floor door: clean-money
            # deposit, frozen-vault withdraw (same law as
            # engine/vaults/empire).
            if verb == "deposit":
                clean = int(engine.wallet(
                    tenant, member).get("clean") or 0)
                if int(amount) > clean:
                    return {"reason": "dirty_money",
                            "clean": clean,
                            "reply": (
                                "🚫 Only clean money can "
                                "enter the Personal Vault "
                                f"(clean {clean:,}); launder "
                                "first. Nothing moved.")}
            if verb == "withdraw":
                from .vaults import Vaults
                frozen = Vaults(
                    engine.economy,
                    data_dir=engine.data_dir).bank_frozen(
                        tenant, member)
                if frozen.get("frozen"):
                    return {"reason": "account_frozen",
                            "reply": (
                                "🚫 Personal Vault frozen "
                                "by council/admin; balance "
                                "held intact.")}
            return None

        floor = Floor(engine.data_dir, feed_fn=default_feed(),
                      economy=engine.economy,
                      bank_gate=_floor_bank_gate)
        # Wave9 runtime bind: the live WhatsApp adapter (extras
        # whatsapp_adapter, or the gateway's whatsapp adapter)
        # becomes the floor bridge executor, gated by sticky
        # owner stop + degraded-brain observe-only.  No adapter
        # = unbound, and bridge verbs refuse by name as before.
        _extras = getattr(context, "extras", None)
        _extras = _extras if isinstance(_extras, dict) else {}
        _adapter = _extras.get("whatsapp_adapter")
        if _adapter is None and _extras.get("gateway") is not None:
            _for = getattr(_extras["gateway"], "_adapter_for",
                           None)
            if callable(_for):
                try:
                    _adapter = _for("whatsapp")
                except Exception:  # noqa: BLE001
                    _adapter = None
        if _adapter is not None:
            from .floor_bridge import bind_runtime_bridge
            _gate = _extras.get("brain_gate")
            _brain_ok = _extras.get("brain_ok")
            if _brain_ok is None and _gate is not None:
                _brain_ok = lambda: not bool(  # noqa: E731
                    getattr(_gate, "degraded_now", False))
            bind_runtime_bridge(
                floor, _adapter,
                owner_stopped=_extras.get(
                    "owner_stopped", False),
                brain_ok=True if _brain_ok is None
                else _brain_ok)
        out = floor.dispatch(
            ctx.tenant, ctx.member,
            command[len('arena_floor_'):], args, role=ctx.role,
            now=now, op_id=_op_id(ctx, command) or None)
        out = dict(out)
        out['command'] = command
        menu = out.pop('menu', None)
        if menu:
            result = dict(out.get('result') or {})
            result['whatsapp'] = menu.get('whatsapp')
            result['telegram'] = menu.get('telegram')
            result['numbered'] = menu.get('numbered')
            out['result'] = result
        return _finish(out, ctx, context=context,
                       ledger=ledger, gateway=gateway,
                       transport=transport, now=now)
    if command in DEPARTMENT_KINDS or command in LIFE_KINDS \
            or command in EMPIRE_KINDS \
            or command in TOURNAMENT_KINDS \
            or command in CARD_KINDS \
            or command in DICE_KINDS \
            or command in CANARY_KINDS \
            or command in CARNIVAL_KINDS \
            or command in GUILD_KINDS \
            or command in MOTION_KINDS \
            or command in SEASONAL_KINDS:
        hub = _resolve_hub(context, engine, departments)
        out = hub.dispatch(command, ctx.tenant, ctx.member,
                           args, role=ctx.role,
                           op_id=_op_id(ctx, command), now=now,
                           display_name=ctx.sender_name)
    else:
        op_id = _op_id(ctx, command)
        out = dispatch(engine, ctx.tenant, ctx.member, command,
                       args, role=ctx.role, now=now,
                       op_id=op_id, rng=rng)
        if command in ("arena_board", "arena_board_join",
                       "arena_board_roll", "arena_board_buy") \
                and not (out.get("result") or {}).get(
                    "duplicate"):
            # Wave 55: board replies open board_menu like
            # every department reply — a refusal (no clean
            # money, no game) must not dead-end buttonless
            # on TG or WA while carnival/guild carry menus.
            try:
                opened = engine.open_menu(
                    ctx.tenant, ctx.member, "board_menu",
                    now=now,
                    op_id=f"{op_id}:board-menu" if op_id else "")
                result = dict(out.get("result") or {})
                result.update({
                    "menu": opened.get("menu"),
                    "numbered": opened.get("numbered"),
                    "whatsapp": opened.get("whatsapp"),
                    "telegram": opened.get("telegram"),
                    "actions": opened.get("actions")})
                out = {**out, "result": result,
                       "reply": (str(out.get("reply") or "")
                                 + "\n\n"
                                 + str(opened.get("numbered")
                                       or "")).strip()}
            except Exception:  # noqa: BLE001 - reply stands
                pass
        out = feed_core_quest_events(
            out, ctx, context=context, engine=engine,
            departments=departments, op_id=op_id, now=now,
            args=args)
    return _finish(out, ctx, context=context, ledger=ledger,
                   gateway=gateway, transport=transport, now=now)


#: Native department button payload prefixes (wave 29 menus).
_DEPARTMENT_PAYLOAD_PREFIXES = (
    "mkt:", "casino:", "world:", "justice:", "vault:", "land:",
    "life:", "empire:", "septorch:", "cup:", "carnival:",
    "guild:", "seasonal:")
# septorch: pre-rename payloads; cup: championship native;
# carnival:/guild: wave-54 native payloads;
# seasonal: wave-56 native payloads


def _ix_action_id(bare: str) -> str:
    """Full action id a bound wire id names (indirection
    resolved through the registry; "" when stale/unknown)."""
    from ..social.chat.interactive import resolve_wire_action_id
    return resolve_wire_action_id(bare)


def _hub_session_claims(session, raw: str) -> bool:
    """Does this hub menu session resolve the reply?  Mirror of
    DepartmentHub._handle_menu_inner session resolution, as a
    peek: number in range, exact id/command/label, or an
    arena:/ix: action the session minted."""
    if not session:
        return False
    actions = session.get("actions") or []
    bare = raw.lstrip("/")
    action_id = ""
    if bare.startswith("ix:"):
        from ..social.chat.interactive import resolve_wire_action_id
        action_id = resolve_wire_action_id(bare)
    elif bare.startswith("arena:"):
        action_id = bare.split(":", 1)[1].strip()
    # paginated hub session (schema v1): claim nav ids and
    # current-page digits/labels only — a digit printed on
    # another page is not this menu's reply.  Unknown schema
    # claims nothing here; the hub refuses it by name.
    pagination = session.get("pagination")
    if isinstance(pagination, dict):
        try:
            from .menu_pagination import session_from_dict
            page_session = session_from_dict(pagination)
        except Exception:  # noqa: BLE001 - peek never raises
            return bool(action_id.startswith("menuPage"))
        if page_session.paginated.paginated:
            if action_id:
                if page_session.paginated.nav_target(
                        action_id) is not None:
                    return True
                return any(a.get("id") == action_id
                           for a in actions)
            return page_session.parse_reply(bare) is not None
    if action_id:
        return any(a.get("id") == action_id for a in actions)
    if bare.isdigit():
        return 1 <= int(bare) <= len(actions)
    low = bare.lower()
    return any(low in (str(a.get("id") or "").lower(),
                       str(a.get("command") or "").lower(),
                       str(a.get("label") or "").lower())
               for a in actions)


def _core_session_claims(session, raw: str) -> bool:
    """Does the live core menu session resolve the reply?
    Paginated sessions (schema v1) claim nav ids and
    current-page digits/labels only; unknown schema claims
    nav-shaped taps only so the engine refuses by name.
    Legacy sessions keep the full-menu parse."""
    if not session or not session.get("live"):
        return False
    pagination = session.get("pagination")
    if isinstance(pagination, dict):
        try:
            from .menu_pagination import session_from_dict
            page_session = session_from_dict(pagination)
        except Exception:  # noqa: BLE001 - peek never raises
            bare = raw.lstrip("/")
            action_id = ""
            if bare.startswith("ix:"):
                action_id = _ix_action_id(bare)
            elif bare.startswith("arena:"):
                action_id = bare.split(":", 1)[1].strip()
            return action_id.startswith("menuPage")
        return page_session.parse_reply(raw) is not None
    from .menus import build_menu, parse_reply
    menu = build_menu(str(session.get("menu") or "home"))
    return parse_reply(raw, menu) is not None


def _session_opened_at(session) -> float:
    if not session:
        return 0.0
    opened = session.get("opened_at")
    if opened:
        return float(opened)
    # legacy sessions: fixed 1800s TTL both sides
    return float(session.get("expires_at") or 0) - 1800.0


def handle_arena_menu_text(
        text: str, ctx: ArenaCommandContext, *,
        context: Any = None, arena: Arena | None = None,
        departments: Any = None,
        ledger: Any = None, gateway: Any = None,
        transport: Callable | None = None,
        now: float | None = None,
        rng: Any = None) -> ArenaResult | None:
    """Button payload / bare number / label menu reply.
    ``None`` = not an arena menu reply (no live session, or the
    text does not resolve against it) — ordinary chat and other
    systems' picks are never eaten.  A claimed reply dispatches
    the leaf command for real, exactly once per message id,
    and the leaf feeds quests like any core/department verb
    (wave 31).  When both a core menu session and a hub
    (quest/department) session resolve the reply, the most
    recently opened menu wins — a bare number means the menu
    the member just saw; ties go to the hub session, which a
    quest update opens after the core verb in the same turn."""
    raw = str(text or "").strip()
    if not raw or not ctx.member:
        return None
    engine = resolve_arena(context, arena=arena)
    bare = raw.lstrip("/")
    # wave 31 exactly-once: a menu-reply message id already
    # processed stands down BEFORE session resolution — the
    # quest menu its first leaf opened must not re-interpret
    # the duplicate number as a claim pick
    menu_op = _op_id(ctx, "menu_reply")
    if menu_op:
        try:
            seen_hub = _resolve_hub(context, engine, departments)
            if seen_hub.menu_reply_seen(menu_op):
                return ArenaResult(
                    ok=True, command=None, reply="",
                    tenant=ctx.tenant, member=ctx.member,
                    role=ctx.role, duplicate=True,
                    result={"ok": True, "duplicate": True})
        except Exception:  # noqa: BLE001 - engine receipts guard
            pass
    # host-wire: devon economy plain words + devon-<token>
    # button taps (shops/browse/war/quick buy/next actions/
    # vault/paycheck) route WA+TG through arena.host_wire;
    # exact phrases only, ordinary chat returns None there.
    try:
        from .host_wire import handle_host_text
        host_out = handle_host_text(raw, ctx, context=context)
    except Exception:  # noqa: BLE001 - host route never eats chat
        host_out = None
    if host_out is not None:
        return host_out
    # wave 33 design payloads: design:<action> and bound taps
    # arena:design[_<verb>] route to design_wiring, never the hub
    if bare.startswith("design:") or bare == "arena:design" \
            or bare.startswith("arena:design_"):
        from ..social.chat.design_wiring import handle_design_menu_text
        design_out = handle_design_menu_text(
            raw, ctx.tenant, ctx.member, platform=ctx.platform,
            op_id=menu_op, now=now, context=context)
        if design_out is None:
            return None
        return _finish(design_out, ctx, context=context,
                       ledger=ledger, gateway=gateway,
                       transport=transport, now=now)
    # wave 55 saga payloads: native saga:<action>, bound
    # arena:saga[_choose_N|_rep|_npc|_history] and ix: tails
    # are distinctive — they claim without a live session (a
    # stale stance tap answers with the current chapter,
    # chooses nothing), never the hub/core arbitration.
    def _saga_menu_result():
        from .wave47_saga_routing import handle_saga_menu_text
        saga_out = handle_saga_menu_text(
            engine, ctx.tenant, ctx.member, raw,
            role=ctx.role, now=now,
            message_id=ctx.message_id, platform=ctx.platform)
        if saga_out is None:
            return None
        if saga_out.get("delegate"):
            return handle_arena_command(
                "arena_home", "", ctx, context=context,
                arena=engine, departments=departments,
                ledger=ledger, gateway=gateway,
                transport=transport, now=now, rng=rng)
        return _finish(_normalize_saga_out(saga_out), ctx,
                       context=context, ledger=ledger,
                       gateway=gateway, transport=transport,
                       now=now)

    _saga_tail = ""
    if bare.startswith("saga:"):
        _saga_tail = bare.split(":", 1)[1].strip()
        _saga_tail = {"choose_1": "saga_choose_1",
                      "choose_2": "saga_choose_2",
                      "choose_3": "saga_choose_3",
                      "rep": "saga_rep", "npc": "saga_npc",
                      "history": "saga_history",
                      "home": "saga"}.get(_saga_tail,
                                           _saga_tail)
        raw = f"arena:{_saga_tail}"
        bare = raw
    _distinctive_saga = (
        (bare.startswith("arena:")
         and bare.split(":", 1)[1].strip() in (
             "saga", "saga_choose_1", "saga_choose_2",
             "saga_choose_3", "saga_rep", "saga_npc",
             "saga_history"))
        or (bare.startswith("ix:")
            and _ix_action_id(bare) in (
                "saga_choose_1", "saga_choose_2",
                "saga_choose_3", "saga_rep", "saga_npc",
                "saga_history"))
        or bare in ("saga_choose_1", "saga_choose_2",
                    "saga_choose_3", "saga_rep", "saga_npc",
                    "saga_history"))
    if _distinctive_saga:
        # a live core Play/World session also claims
        # arena:saga (the door) — either route lands on the
        # saga primary; the saga route also records its
        # session, so it owns the tap outright
        saga_result = _saga_menu_result()
        if saga_result is not None:
            return saga_result
    hub_out = None
    if bare.startswith(_DEPARTMENT_PAYLOAD_PREFIXES):
        hub = _resolve_hub(context, engine, departments)
        hub_out = hub.handle_menu_text(
            raw, ctx.tenant, ctx.member, role=ctx.role,
            op_id=_op_id(ctx, "menu_reply"), now=now,
            display_name=ctx.sender_name)
    else:
        session = engine.menu_session(ctx.tenant, ctx.member,
                                      now=now)
        core_claims = _core_session_claims(session, raw)
        hub = None
        hub_session = None
        try:
            hub = _resolve_hub(context, engine, departments)
            hub_session = hub.menu_session(
                ctx.tenant, ctx.member, now=now)
        except Exception:  # noqa: BLE001 - core path still owns
            hub = None
        hub_claims = _hub_session_claims(hub_session, raw)
        # wave 33: design menu session is a third claimant; the
        # most recently opened menu wins the bare number/label
        design_session = None
        try:
            from ..social.chat.design_wiring import design_menu_session
            design_session = design_menu_session(
                ctx.tenant, ctx.member, now=now,
                context=context)
        except Exception:  # noqa: BLE001 - arena paths still own
            design_session = None
        design_claims = _hub_session_claims(design_session, raw)
        if design_claims:
            design_opened = _session_opened_at(design_session)
            rivals = []
            if core_claims:
                rivals.append(_session_opened_at(session))
            if hub_claims:
                rivals.append(_session_opened_at(hub_session))
            if not rivals or design_opened >= max(rivals):
                from ..social.chat.design_wiring import handle_design_menu_text
                design_out = handle_design_menu_text(
                    raw, ctx.tenant, ctx.member,
                    platform=ctx.platform, op_id=menu_op,
                    now=now, context=context)
                if design_out is not None:
                    return _finish(
                        design_out, ctx, context=context,
                        ledger=ledger, gateway=gateway,
                        transport=transport, now=now)
        # wave 55: saga menu session is a fourth claimant;
        # most recently opened menu wins the bare number
        saga_session = None
        try:
            from .wave47_saga_routing import saga_menu_session
            saga_session = saga_menu_session(
                engine, ctx.tenant, ctx.member, now=now)
            if not saga_session.get("live"):
                saga_session = None
        except Exception:  # noqa: BLE001 - other paths own
            saga_session = None
        if saga_session and _hub_session_claims(
                saga_session, raw):
            saga_opened = _session_opened_at(saga_session)
            rivals = []
            if core_claims:
                rivals.append(_session_opened_at(session))
            if hub_claims:
                rivals.append(_session_opened_at(hub_session))
            if design_claims:
                rivals.append(
                    _session_opened_at(design_session))
            if not rivals or saga_opened >= max(rivals):
                saga_result = _saga_menu_result()
                if saga_result is not None:
                    return saga_result
        if core_claims and hub_claims:
            core_opened = _session_opened_at(session)
            hub_opened = _session_opened_at(hub_session)
            if hub_opened >= core_opened:
                core_claims = False
        if core_claims:
            out = dispatch_menu_reply(
                engine, ctx.tenant, ctx.member, raw,
                role=ctx.role, now=now, op_id=menu_op, rng=rng)
            if out.get("delegate") and out.get("command"):
                # wave 55 Play/World door: department leaf
                # (carnival/guild/saga/land/Rich List/…)
                # dispatches for real through its primary
                if hub is not None:
                    hub.record_menu_reply(menu_op, ctx.tenant)
                return handle_arena_command(
                    str(out["command"]), "", ctx,
                    context=context, arena=engine,
                    departments=departments, ledger=ledger,
                    gateway=gateway, transport=transport,
                    now=now, rng=rng)
            if out.get("opened_menu"):
                source = _MENU_EXPLORE_SOURCES.get(
                    str(out["opened_menu"]), "home")
                out = feed_core_quest_events(
                    out, ctx, context=context, engine=engine,
                    departments=departments, op_id=menu_op,
                    now=now, events=[{
                        "member": ctx.member, "event": "explore",
                        "amount": 1, "source": source,
                        "mutating": False,
                        "command": "arena_home"}])
            elif out.get("command"):
                # leaf op identity matches commands.dispatch_
                # menu_reply's derived leaf op_id
                out = feed_core_quest_events(
                    out, ctx, context=context, engine=engine,
                    departments=departments,
                    op_id=f"{menu_op}:leaf" if menu_op else "",
                    now=now)
            if hub is not None:
                hub.record_menu_reply(menu_op, ctx.tenant)
            return _finish(out, ctx, context=context,
                           ledger=ledger, gateway=gateway,
                           transport=transport, now=now)
        # department hub: arena:<action> / ix: tail / number /
        # label against its persisted session, native actions
        if hub is None:
            hub = _resolve_hub(context, engine, departments)
        hub_out = hub.handle_menu_text(
            raw, ctx.tenant, ctx.member, role=ctx.role,
            op_id=_op_id(ctx, "menu_reply"), now=now,
            display_name=ctx.sender_name)
    if hub_out is None:
        return None
    if hub_out.get("core_command"):
        # department/quest button into the core surface (back
        # home, check-in, work, deposit-all, …): dispatch for
        # real, quest feeding included
        return handle_arena_command(
            str(hub_out["core_command"]),
            " ".join(hub_out.get("core_args") or []), ctx,
            context=context, arena=engine,
            departments=departments, ledger=ledger,
            gateway=gateway, transport=transport, now=now,
            rng=rng)
    return _finish(hub_out, ctx, context=context, ledger=ledger,
                   gateway=gateway, transport=transport, now=now)


# ── tick: fairness persistence + tool body + boot ───────────────

def fairness_path(arena: Arena) -> Path:
    return Path(arena.data_dir) / "_tick_fairness.json"


_FAIRNESS_LOCK = threading.Lock()


def load_fairness(arena: Arena) -> dict[str, Any]:
    """Persisted fairness state; corrupt/missing = fresh (the
    starvation bound restarts from never-served, it does not
    wedge the tick)."""
    try:
        data = json.loads(
            fairness_path(arena).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"served_at": {}}
    served = data.get("served_at") if isinstance(data, dict) \
        else None
    if not isinstance(served, dict):
        return {"served_at": {}}
    return {"served_at": {
        str(k): float(v) for k, v in served.items()
        if isinstance(v, (int, float))}}


def save_fairness(arena: Arena, fairness: dict[str, Any]) -> None:
    """Atomic, cross-process-locked fairness persistence beside
    arena state (same store, same backup unit)."""
    path = fairness_path(arena)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _FAIRNESS_LOCK:
        lock_path = path.with_suffix(".lock")
        with open(lock_path, "a+", encoding="utf-8") as lock_fh:
            try:
                import fcntl
                fcntl.flock(lock_fh, fcntl.LOCK_EX)
            except Exception:  # noqa: BLE001 - Windows/no fcntl
                fcntl = None  # type: ignore[assignment]
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(fairness),
                               encoding="utf-8")
                os.replace(tmp, path)
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_fh, fcntl.LOCK_UN)


def _tick_budget(explicit: int | None) -> int | None:
    if explicit is not None:
        return None if explicit <= 0 else int(explicit)
    raw = (os.environ.get("NM_ARENA_TICK_BUDGET") or "").strip()
    if raw:
        try:
            value = int(raw)
            return None if value <= 0 else value
        except ValueError:
            pass
    return DEFAULT_TICK_BUDGET


def run_arena_tick_tool(
        context: Any = None, *, action: str = "tick",
        tenant: str = "", budget: int | None = None,
        now: float | None = None, arena: Arena | None = None,
        ledger: Any = None, gateway: Any = None,
        transport: Callable | None = None,
        generator: Callable | None = None,
        living_generator: Callable | None = None,
        ensure_jobs: bool = True) -> dict[str, Any]:
    """The ``__arena_tick__`` scheduler tool body.

    Enumerates known tenants from arena state, runs one fair
    ``run_tick_batch`` (heartbeat/backstop/per-tenant action all
    ride the same slot ledger, so overlapping firings advance
    each world once), persists fairness, delivers notify
    through the ledger, and self-heals job registration when a
    scheduler is resolvable (a firing proves the heartbeat
    exists; ensuring also installs the backstop).  Never raises:
    a scheduler job that throws is a job that stops being
    trusted — failures come back as named fields."""
    moment = float(now if now is not None else time.time())
    try:
        engine = resolve_arena(context, arena=arena)
        known = engine.known_tenants()
        tenants = [tenant] if tenant else known["tenants"]
        fairness = load_fairness(engine)
        batch = run_tick_batch(
            engine, tenants, now=moment,
            budget=_tick_budget(budget), fairness=fairness,
            interval_s=DEFAULT_INTERVAL_S,
            generator=generator,
            living_generator=living_generator,
            source=str(action or "tick"))
        save_fairness(engine, batch["fairness"])
        delivery = deliver_arena_notifications(
            batch["notify"], context=context, ledger=ledger,
            gateway=gateway, transport=transport,
            surface="arena-tick", now=moment)
        jobs = None
        if ensure_jobs:
            scheduler = _resolve_scheduler(context)
            if scheduler is not None:
                jobs = ensure_arena_tick_jobs(scheduler)
        return {
            "ok": bool(batch["ok"]), "tool": ARENA_TICK_TOOL,
            "action": str(action or "tick"), "at": moment,
            "slot": batch["slot"],
            "tenants_known": len(known["tenants"]),
            "tenants_skipped": known["skipped"],
            "served": batch["served"],
            "deferred": batch["deferred"],
            "results": batch["results"],
            "errors": batch["errors"],
            "starvation_bound_passes":
                batch["starvation_bound_passes"],
            "notify_delivered": delivery["delivered"],
            "notify_pending": delivery["pending"],
            "jobs": jobs,
        }
    except Exception as exc:  # noqa: BLE001 - job never throws
        return {"ok": False, "tool": ARENA_TICK_TOOL,
                "action": str(action or "tick"), "at": moment,
                "error": f"{type(exc).__name__}: {exc}"[:300]}


def _resolve_scheduler(context: Any) -> Any:
    if context is None:
        return None
    scheduler = getattr(context, "scheduler", None)
    if scheduler is not None and hasattr(scheduler, "list_jobs"):
        return scheduler
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        return extras.get("scheduler")
    # a bare scheduler passed as the context (boot call sites
    # that hold self._scheduler, not the context)
    if hasattr(context, "list_jobs"):
        return context
    return None


def ensure_arena_tick_jobs_at_boot(
        context_or_scheduler: Any, *,
        dry_run_first: bool = True) -> dict[str, Any]:
    """Boot registration: dry-run validate, then idempotent
    ensure (owner disable/edits and run history survive).
    Call beside the other ``ensure_*_jobs`` boot calls with
    either the context or the scheduler itself.  No scheduler
    resolved = named ``ok: False``, never a boot crash."""
    scheduler = _resolve_scheduler(context_or_scheduler)
    if scheduler is None:
        return {"ok": False, "reason": "no_scheduler",
                "tool": ARENA_TICK_TOOL}
    try:
        if dry_run_first:
            ensure_arena_tick_jobs(None, dry_run=True)
        return ensure_arena_tick_jobs(scheduler)
    except Exception as exc:  # noqa: BLE001 - boot never sinks
        return {"ok": False, "tool": ARENA_TICK_TOOL,
                "error": f"{type(exc).__name__}: {exc}"[:300]}


def floor_dot_route(event, *, bridge_up=True):
    """Bare dot-command routing into the WA bridge (wave7).

    ``event`` is the real bridge message shape (whatsapp.py
    protocol): {type:message, id, chat:{id,kind,title},
    from:{id,name,alt?}, text, ts, key:{remoteJid,id,
    participant,participantAlt,fromMe}}.  Returns the arena
    floor dispatch route, a named refusal dict when the bridge
    is absent/down, or None when the text is not a floor
    dot-command (ordinary chat is never eaten).  LID addressing:
    participantAlt/from.alt (phone JID) wins over the LID.
    """
    if not isinstance(event, dict):
        return None
    text = str(event.get("text") or "").strip()
    if not text.startswith("."):
        return None
    from .living_floor import parse_floor_text
    parsed = parse_floor_text(text)
    if parsed is None:
        return None
    verb, args = parsed
    if not bridge_up:
        return {"ok": False, "command": f"arena_floor_{verb}",
                "reply": "📡 WhatsApp bridge is down/absent — "
                         f".{verb} cannot run until the bridge "
                         "reconnects (named refusal, not "
                         "silence)"}
    chat = event.get("chat") or {}
    key = event.get("key") or {}
    frm = event.get("from") or {}
    tenant = str(chat.get("id") or key.get("remoteJid") or "")
    member = str(key.get("participantAlt") or frm.get("alt")
                 or key.get("participant") or frm.get("id")
                 or "")
    return {"ok": True, "command": f"arena_floor_{verb}",
            "verb": verb, "args": args, "tenant": tenant,
            "member": member,
            "op_id": str(event.get("id") or key.get("id") or "")}
