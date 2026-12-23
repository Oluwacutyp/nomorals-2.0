"""Arena: living-world economy/governance department (wave 26).

Benchmarked against Septorch-class arena bots and built to
surpass them globally: tenant-configured clock/theme/currency/
locale with world presets as seeds, seasons, check-in streaks,
jobs, nightlife, co-op heists, monopoly, wallet/bank with
clean/dirty money + heat/raids/snitching/laundering, 24/7
markets + rent, daytime passport/visa, president/governors,
referendum laws + tax holidays, button menus for WA/TG with
numbered fallback, and a generative living-world event engine
(seeded + injectable LLM/anticipation generator, novelty eval,
lifecycle, culture learning).

Integrator contract: declared command intents in
:mod:`.menus` (``COMMAND_INTENTS``); dispatch to :class:`Arena`
methods by action/command name; call :meth:`Arena.tick`
periodically per tenant; deliver ``notify`` intents through the
shared notification ledger.  See docs/WAVE26_ARENA.md.
"""
from .clock import local_date, phase_at
from .config import PRESETS, format_money, resolve_config
from .engine import Arena, ArenaError
from .events import (advance_events, calendar_anchors,
                     culture_profile, generate_event,
                     novelty_score, validate_candidate)
from .menus import (COMMAND_INTENTS, MENUS, build_menu,
                    declared_commands, parse_reply,
                    render_numbered, render_telegram,
                    render_whatsapp)

__all__ = [
    "Arena", "ArenaError", "PRESETS", "resolve_config",
    "format_money", "phase_at", "local_date",
    "MENUS", "COMMAND_INTENTS", "declared_commands", "build_menu",
    "parse_reply", "render_numbered", "render_telegram",
    "render_whatsapp", "generate_event", "advance_events",
    "novelty_score", "validate_candidate", "culture_profile",
    "calendar_anchors",
]
