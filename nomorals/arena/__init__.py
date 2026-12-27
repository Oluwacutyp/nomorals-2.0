"""Arena: living-world economy/governance department.

Wave 26 benchmarked living-world-class arena bots and surpassed them
globally: tenant-configured clock/theme/currency/locale with
world presets as seeds, seasons, check-in streaks, jobs,
nightlife, co-op heists, board, wallet/bank with clean/dirty
money + heat/raids/snitching/laundering, 24/7 markets + rent,
daytime passport/visa, president/governors, referendum laws +
tax holidays, button menus for WA/TG with numbered fallback, and
a generative living-world event engine (seeded + injectable
LLM/anticipation generator, novelty eval, lifecycle, culture
learning).

Wave 27 closes the declared-but-unwired gaps arena-side:

* :mod:`.scheduling` — canonical ``schedule_jobs`` registrar
  seam (heartbeat + daily backstop cron, dry-run validation),
  exactly-once tick-slot ledger, bounded catch-up/coalescing,
  per-tenant fairness batching.  Integrator binds the
  ``__arena_tick__`` tool to ``run_tick_batch``.
* :mod:`.commands` — all 43 ``COMMAND_INTENTS`` as catalog data
  plus a full dispatch surface (arg parsing, implicit ids, menu
  reply -> leaf dispatch, help).  Integrator adds ONE route.
* :mod:`.living` — NPCs, factions, news and social dynamics:
  generative real random daily/seasonal happenings and season
  arcs, seeded reproducibility + headline novelty, tenant
  isolation, catch-up digests.

Wave 28 binds both seams into the boot path: ``.binding``
registers the tick tool body (known-tenant enumeration,
persisted fairness, ledger notify), routes the 57 primaries +
``/arena <living-verb>`` + menu replies with tenant/member/
role/message-id exactly-once, and preserves the PvP/content
``/arena`` verbs untouched.

Waves 281-282 add the Treasury Card (``.treasury_card``):
text + image wallet card, quick actions carrying their leaf
arguments, honest aggregated net worth across departments,
living generated daily/seasonal state in the rotating
Neon Empire / Royal Ledger / Lagos Pop identity.

Wave-by-wave arena reports are in git history
(compacted wave 62).
"""
# Wave-50 naming: importing the canonical modules registers
# their hidden pre-rename import aliases (rich_list/land_card/
# board tails) so old import paths keep resolving.
from . import board as _board  # noqa: F401
from . import land_card as _land_card  # noqa: F401
from . import rich_list as _rich_list  # noqa: F401
from .binding import (
                       ALL_ARENA_KINDS,
                       ARENA_KINDS,
                       ARENA_MENU_KINDS,
                       ARENA_VERBS,
                       CARD_KINDS,
                       CARD_MENU_KINDS,
                       CARNIVAL_KINDS,
                       CARNIVAL_MENU_KINDS,
                       DEPARTMENT_KINDS,
                       DEPARTMENT_MENU_KINDS,
                       DESIGN_KINDS,
                       DESIGN_MENU_KINDS,
                       DICE_KINDS,
                       DICE_MENU_KINDS,
                       EMPIRE_KINDS,
                       EMPIRE_MENU_KINDS,
                       GUILD_KINDS,
                       GUILD_MENU_KINDS,
                       LIFE_KINDS,
                       LIFE_MENU_KINDS,
                       PRESERVED_ARENA_VERBS,
                       SEASONAL_KINDS,
                       SEASONAL_MENU_KINDS,
                       TOURNAMENT_KINDS,
                       TOURNAMENT_MENU_KINDS,
                       ArenaCommandContext,
                       ArenaResult,
                       classify_arena_verb,
                       deliver_arena_notifications,
                       ensure_arena_tick_jobs_at_boot,
                       handle_arena_command,
                       handle_arena_menu_text,
                       is_arena_kind,
                       notify_destination,
                       resolve_arena,
                       run_arena_tick_tool,
)
from .careers import CareerBook
from .carnival import (
                       CARNIVAL_COMMAND_INTENTS,
                       CarnivalError,
                       CarnivalGrounds,
                       audit_carnival,
                       carnival_integrator_bundle,
                       declared_carnival_commands,
                       generate_carnival,
                       resolve_carnival_policy,
)
from .casino import CasinoEngine
from .clock import local_date, phase_at
from .combat import CombatDepartment
from .commands import (
                       HANDLERS,
                       catalog_entries,
                       dispatch,
                       dispatch_menu_reply,
                       help_text,
                       parse_command_text,
                       resolve_command,
)
from .config import PRESETS, format_money, resolve_config
from .departments import (
                       CARD_INTENTS,
                       CARNIVAL_INTENTS,
                       DEPARTMENT_INTENTS,
                       DICE_INTENTS,
                       EMPIRE_INTENTS,
                       GUILD_INTENTS,
                       LIFE_INTENTS,
                       SEASONAL_INTENTS,
                       TOURNAMENT_INTENTS,
                       DepartmentHub,
                       all_catalog_entries,
                       card_catalog_entries,
                       carnival_catalog_entries,
                       department_catalog_entries,
                       dice_catalog_entries,
                       empire_catalog_entries,
                       guild_catalog_entries,
                       life_catalog_entries,
                       resolve_department_command,
                       resolve_departments,
                       seasonal_catalog_entries,
                       tournament_catalog_entries,
)
from .engine import Arena, ArenaError
from .events import (
                       advance_events,
                       calendar_anchors,
                       culture_profile,
                       generate_event,
                       novelty_score,
                       validate_candidate,
)
from .festival import (
                       FESTIVAL_COMMAND_INTENTS,
                       design_audit,
                       generate_festival_month,
                       generate_world_map,
                       world_chronicle,
)
from .guilds import (
                       GUILD_COMMAND_INTENTS,
                       GuildError,
                       GuildHall,
                       audit_guilds,
                       declared_guild_commands,
                       generate_charter,
                       generate_quest_board,
                       guild_integrator_bundle,
                       resolve_guild_policy,
)
from .justice import Justice
from .land import LandOffice
from .life_sim import LIFE_SIM_INTENTS, LifeSim, generate_life_world
from .living import advance_living, headline_novelty, living_effects, living_snapshot, news_feed
from .markets import MarketEngine
from .menus import (
                       COMMAND_INTENTS,
                       MENUS,
                       build_menu,
                       declared_commands,
                       parse_reply,
                       render_numbered,
                       render_telegram,
                       render_whatsapp,
)
from .quests import QuestBook
from .scheduling import (
                       ARENA_TICK_BACKSTOP_JOB,
                       ARENA_TICK_JOB,
                       ARENA_TICK_TOOL,
                       catch_up_plan,
                       dry_run_plan,
                       ensure_arena_tick_jobs,
                       plan_tick_batch,
                       run_tick_batch,
                       tenant_daily_spec,
                       tick_job_specs,
                       tick_slot,
)
from .seasonal import (
                       SEASONAL_COMMAND_INTENTS,
                       SEASONAL_DEEP_COMMAND_INTENTS,
                       SeasonalError,
                       SeasonalGrounds,
                       audit_seasonal,
                       christmas_eve_carnival,
                       declared_seasonal_commands,
                       declared_seasonal_deep_commands,
                       seasonal_integrator_bundle,
)
from .snapshots import SnapshotCorrupt, SnapshotStore, regenerate_packet, snapshot_world
from .tick_hooks import (
                       ArenaDepartments,
                       EconomyBinding,
                       build_departments,
                       career_slice,
                       carnival_snapshot_path,
                       claim_and_pay,
                       departments_for,
                       guild_snapshot_path,
                       life_snapshot_path,
                       load_carnival_snapshot,
                       load_guild_snapshot,
                       load_life_snapshot,
                       load_seasonal_snapshot,
                       publish_carnival_hooks,
                       publish_guild_hooks,
                       publish_seasonal_hooks,
                       quest_slice,
                       run_department_ticks,
                       save_carnival_snapshot,
                       save_guild_snapshot,
                       save_life_snapshot,
                       save_seasonal_snapshot,
                       seasonal_snapshot_path,
)
from .today import (
                       LIVING_DAY_COMMAND_INTENTS,
                       ClaimLedger,
                       contrast_ratio,
                       generate_journey,
                       living_day_packet,
                       poster_packet,
)
from .tournament import (
                       TOURNAMENT_COMMAND_INTENTS,
                       TournamentError,
                       TournamentHall,
                       audit_tournament,
                       declared_tournament_commands,
                       generate_championship,
                       resolve_tournament_policy,
                       tournament_integrator_bundle,
)
from .treasury_card import (
                       DEEP_DOORS,
                       PLAIN_HINTS,
                       QUICK_ACTIONS,
                       TreasuryCardError,
                       aggregate_snapshot,
                       build_treasury_packet,
                       core_snapshot,
                       living_wallet_state,
                       treasury_integrator_bundle,
)
from .vaults import Vaults
from .wave46_saga import (
                       SAGA_COMMAND_INTENTS,
                       advance_saga,
                       choose_stance,
                       declared_saga_commands,
                       dispatch_saga,
                       generate_saga,
                       npc_greeting,
                       npc_memory_view,
                       reputation_view,
                       resolve_saga_policy,
                       saga_department_brief,
                       saga_menu_payloads,
                       saga_view,
                       title_for,
)
from .world import World

__all__ = [
    "ArenaDepartments", "EconomyBinding", "build_departments",
    "departments_for", "run_department_ticks", "career_slice",
    "quest_slice",
    "QuestBook", "CareerBook", "LandOffice", "CombatDepartment",
    "LifeSim", "LIFE_SIM_INTENTS", "generate_life_world",
    "Justice", "Vaults", "MarketEngine", "CasinoEngine", "World",
    "Arena", "ArenaError", "PRESETS", "resolve_config",
    "format_money", "phase_at", "local_date",
    "MENUS", "COMMAND_INTENTS", "declared_commands", "build_menu",
    "parse_reply", "render_numbered", "render_telegram",
    "render_whatsapp", "generate_event", "advance_events",
    "novelty_score", "validate_candidate", "culture_profile",
    "calendar_anchors",
    # wave 27: scheduling seam
    "ARENA_TICK_JOB", "ARENA_TICK_BACKSTOP_JOB", "ARENA_TICK_TOOL",
    "tick_job_specs", "tenant_daily_spec", "dry_run_plan",
    "ensure_arena_tick_jobs", "tick_slot", "catch_up_plan",
    "plan_tick_batch", "run_tick_batch",
    # wave 27: command catalog surface
    "catalog_entries", "resolve_command", "parse_command_text",
    "dispatch", "dispatch_menu_reply", "help_text", "HANDLERS",
    # wave 27: living world depth
    "advance_living", "living_snapshot", "news_feed",
    "living_effects", "headline_novelty",
    # wave 28: boot-path binding (tick tool + command routing)
    "ARENA_KINDS", "ARENA_VERBS", "PRESERVED_ARENA_VERBS",
    # wave 30: department command surface
    "DEPARTMENT_KINDS", "DEPARTMENT_MENU_KINDS",
    "ALL_ARENA_KINDS", "ARENA_MENU_KINDS",
    "DEPARTMENT_INTENTS", "DepartmentHub",
    "department_catalog_entries", "all_catalog_entries",
    # wave 33: Life Sim + Design/UX wiring
    "LIFE_KINDS", "LIFE_MENU_KINDS", "LIFE_INTENTS",
    "life_catalog_entries", "DESIGN_KINDS",
    # wave 49: Empire wiring
    "EMPIRE_KINDS", "EMPIRE_MENU_KINDS",
    "EMPIRE_INTENTS", "empire_catalog_entries",
    # wave 51: Championship wiring
    "TOURNAMENT_KINDS", "TOURNAMENT_MENU_KINDS",
    "TOURNAMENT_INTENTS", "tournament_catalog_entries",
    # wave 51: Card Atelier wiring
    "CARD_KINDS", "CARD_MENU_KINDS",
    "CARD_INTENTS", "card_catalog_entries",
    # Dice table wiring
    "DICE_KINDS", "DICE_MENU_KINDS",
    "DICE_INTENTS", "dice_catalog_entries",
    # wave 54: Carnival + Guilds wiring
    "CARNIVAL_KINDS", "CARNIVAL_MENU_KINDS",
    "CARNIVAL_INTENTS", "carnival_catalog_entries",
    "GUILD_KINDS", "GUILD_MENU_KINDS",
    "GUILD_INTENTS", "guild_catalog_entries",
    "carnival_snapshot_path", "load_carnival_snapshot",
    "save_carnival_snapshot", "publish_carnival_hooks",
    "guild_snapshot_path", "load_guild_snapshot",
    "save_guild_snapshot", "publish_guild_hooks",
    # wave 56/57: Living Seasonal wiring (16 primaries)
    "SEASONAL_COMMAND_INTENTS",
    "SEASONAL_DEEP_COMMAND_INTENTS",
    "declared_seasonal_commands",
    "declared_seasonal_deep_commands",
    "SEASONAL_KINDS", "SEASONAL_MENU_KINDS",
    "SEASONAL_INTENTS", "seasonal_catalog_entries",
    "seasonal_snapshot_path", "load_seasonal_snapshot",
    "save_seasonal_snapshot", "publish_seasonal_hooks",
    "DESIGN_MENU_KINDS", "life_snapshot_path",
    "load_life_snapshot", "save_life_snapshot",
    "resolve_department_command", "resolve_departments",
    "ArenaCommandContext", "ArenaResult", "classify_arena_verb",
    "is_arena_kind", "handle_arena_command",
    "handle_arena_menu_text", "resolve_arena",
    "deliver_arena_notifications", "notify_destination",
    "run_arena_tick_tool", "ensure_arena_tick_jobs_at_boot",
    # wave 38: festival living world + design audit
    "FESTIVAL_COMMAND_INTENTS", "generate_festival_month",
    "world_chronicle", "generate_world_map", "design_audit",
    # wave 39: living day composed + claim ledger + poster
    "LIVING_DAY_COMMAND_INTENTS", "living_day_packet",
    "ClaimLedger", "generate_journey", "poster_packet",
    "contrast_ratio",
    # wave 40: claim payout binding
    "claim_and_pay",
    # wave 41: world snapshot persistence
    "SnapshotStore", "SnapshotCorrupt", "snapshot_world",
    "regenerate_packet",
    # wave 46: saga — generated seasonal story arc, NPC memory,
    # reputation/titles (tick hook "saga" in tick_hooks)
    "SAGA_COMMAND_INTENTS", "declared_saga_commands",
    "resolve_saga_policy", "generate_saga", "advance_saga",
    "choose_stance", "saga_view", "reputation_view", "title_for",
    "npc_greeting", "npc_memory_view", "saga_department_brief",
    "saga_menu_payloads", "dispatch_saga",
    # championship: generated tournament season, bracket,
    # parimutuel backing, titles/honours, news/saga hooks
    "TOURNAMENT_COMMAND_INTENTS", "TournamentError",
    "TournamentHall", "audit_tournament",
    "declared_tournament_commands", "generate_championship",
    "resolve_tournament_policy", "tournament_integrator_bundle",
    # carnival: generated fairground edition, stalls/games/
    # stage, conserved pool, learning, news/saga hooks
    "CARNIVAL_COMMAND_INTENTS", "CarnivalError",
    "CarnivalGrounds", "audit_carnival",
    "carnival_integrator_bundle",
    "declared_carnival_commands", "generate_carnival",
    "resolve_carnival_policy",
    # guilds: generated charters, treasury, diplomacy, wars,
    # guild quests, NPC guilds, learning, news/saga hooks
    "GUILD_COMMAND_INTENTS", "GuildError", "GuildHall",
    "audit_guilds", "declared_guild_commands",
    "generate_charter", "generate_quest_board",
    "guild_integrator_bundle", "resolve_guild_policy",
    # waves 281-282: Treasury Card (living wallet card,
    # quick actions, aggregated net worth, deep doors)
    "TreasuryCardError", "QUICK_ACTIONS", "DEEP_DOORS",
    "PLAIN_HINTS", "core_snapshot", "aggregate_snapshot",
    "living_wallet_state", "build_treasury_packet",
    "treasury_integrator_bundle",
]
