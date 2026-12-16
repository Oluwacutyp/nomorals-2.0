"""Games caps — every converted hard cap in the package, resolved.

Each resolver returns the live value of its ``NM_GAMES_*`` env knob
(read at call time, so a knob takes effect without a restart); ``0``
means unlimited unless the docstring says otherwise. Defaults
reproduce today's behaviour, except where today's behaviour silently
truncates user-visible data — those default to unlimited (see
:func:`max_memories`, :func:`max_name_chars` is in craftlibs).

The laser constants (``MAX_X``/``MAX_Y``/health/velocities in
``games/laser/constants.py``) are deliberately NOT here: they are
game-design parameters (arena size, ship stats, physics), not caps —
``0 = unlimited`` has no meaning for an arena width. See the slice-6
report for the full left-with-reason list.

The registry lives in :mod:`nomorals.core.limits`; the caps-status
view (``/core caps``, ``nm core caps``) lists every knob here.
"""

from __future__ import annotations

__all__ = [
    "alt_flag_threshold",
    "arena_house_power_cap",
    "arena_style_bonus_cap",
    "bank_cap",
    "idle_room_ttl_s",
    "join_fail_limit",
    "math_queue_ttl_s",
    "math_queue_widen_s",
    "max_memories",
    "min_fights_for_tuning",
    "open_duel_ttl_s",
    "raise_max_avg_duration_s",
    "stale_reclaim_seconds",
    "teach_upvote_cap_from_env",
    "upgrade_max",
    "wa_chunk_limit",
]


def _resolve(env_key: str, default: int | float, *, what: str,
             protective: bool = False) -> int | float:
    """Env value: unset/invalid -> ``default``; 0 -> unlimited (0)."""
    from ..core.limits import register_cap

    return register_cap(env_key, default, area="games", what=what,
                        protective=protective)


def arena_house_power_cap() -> float:
    """How far above the player's power the arena house may sit
    (default 0.35 = +35%, +50% with forbidden techniques — the
    forbidden bonus is +0.15 over this knob). 0 = uncapped: the
    house rolls whatever it rolls, and the player meets it."""
    value = float(_resolve("NM_GAMES_ARENA_HOUSE_POWER_CAP", 0.35,
                           what="arena house power headroom over the player"))
    return max(0.0, value)


def arena_style_bonus_cap() -> int:
    """Most style-bonus XP (flawless / crit / combo) paid per arena
    win (default 0 = unlimited: the whole bonus lands).

    The old hard cut at +30 was the one hard cap in the arena XP
    path — a clean fight's bonus stalled no matter how clean it
    was. The default here is unlimited, so today's +30 only
    returns when the knob is set; set it to opt back into a cap.
    """
    return int(_resolve("NM_GAMES_ARENA_STYLE_BONUS_CAP", 0,
                        what="most style-bonus XP per arena win"))


def max_memories() -> int:
    """Most memories kept per NPC.

    The old hard cut at 50 silently dropped the lowest-salience
    memories, so the default here is unlimited (0); set the knob to
    opt back into a cap. When a cap is set, ``remember()`` reports
    how many memories fell off.
    """
    return int(_resolve("NM_GAMES_NPC_MAX_MEMORIES", 0,
                        what="most memories kept per NPC"))


def bank_cap() -> int:
    """Most questions kept in the trivia bank (default 260).

    Drops past the cap are counted in the persisted ``expired``
    tally and surfaced by ``TriviaForge.stats()``, so the cap is
    not a silent truncation and its default is preserved.
    """
    return int(_resolve("NM_GAMES_TRIVIA_BANK_CAP", 260,
                        what="most questions kept in the trivia bank"))


def teach_upvote_cap_from_env() -> int | None:
    """Env teaching-bonus cap; None when unset/0 (unlimited)."""
    value = int(_resolve("NM_GAMES_TEACH_UPVOTE_CAP", 0,
                         what="most paid upvotes per explanation"))
    return None if value == 0 else value


def join_fail_limit() -> int:
    """Failed /math join attempts before lockout (default 5).

    Protective abuse guard (join codes are short by design); 0 =
    no lockout.
    """
    return int(_resolve("NM_GAMES_MATH_JOIN_FAIL_LIMIT", 5,
                        what="failed /math join attempts before lockout",
                        protective=True))


def wa_chunk_limit() -> int:
    """WhatsApp game-output chunk size, chars (default 3000).

    The chunker is lossless, so this is a rendering budget, never a
    truncation; 0 = one unsplit chunk.
    """
    return int(_resolve("NM_GAMES_WA_CHUNK_LIMIT", 3000,
                        what="WhatsApp game-output chunk size, chars"))


def upgrade_max() -> int:
    """Most upgrade levels per building (default 3).

    Game rule, not a truncation — the default is preserved; 0 =
    uncapped upgrades.
    """
    return int(_resolve("NM_GAMES_UPGRADE_MAX", 3,
                        what="most upgrade levels per building"))


def min_fights_for_tuning() -> int:
    """Fewest fights before difficulty tuning is trusted (default 10).

    A minimum-sample threshold, not a cap; 0 = tune on any sample.
    """
    return int(_resolve("NM_GAMES_MIN_FIGHTS_FOR_TUNING", 10,
                        what="fewest fights before difficulty tuning"))


def raise_max_avg_duration_s() -> float:
    """Fastest avg fight duration that still auto-raises difficulty.

    A tuning threshold, not a cap (default 60s); 0 = never
    auto-raise.
    """
    return float(_resolve("NM_GAMES_RAISE_MAX_AVG_DURATION_S", 60.0,
                          what="fastest avg fight duration that still "
                               "auto-raises difficulty"))


def idle_room_ttl_s() -> float:
    """Idle seconds before a game room is reaped (default 3600).

    0 = rooms are never reaped for idleness.
    """
    return float(_resolve("NM_GAMES_IDLE_ROOM_TTL_S", 3600.0,
                          what="idle seconds before a game room is reaped"))


def stale_reclaim_seconds() -> float:
    """Seconds before a stale game room is reclaimed (default 900).

    The creator/admin reclaim window is this long; other humans get
    twice it. 0 = rooms are never reclaimed for staleness.
    """
    return float(_resolve("NM_GAMES_STALE_RECLAIM_SECONDS", 900.0,
                          what="seconds before a stale game room is "
                               "reclaimed"))


def open_duel_ttl_s() -> float:
    """Open /math duel lifetime, seconds (default 3600).

    0 = an open duel never expires.
    """
    return float(_resolve("NM_GAMES_OPEN_DUEL_TTL_S", 3600.0,
                          what="open /math duel lifetime, seconds"))


def math_queue_ttl_s() -> float:
    """Math matchmaking queue entry lifetime, seconds (default 600).

    0 = queue entries never expire.
    """
    return float(_resolve("NM_GAMES_MATH_QUEUE_TTL_S", 600.0,
                          what="math matchmaking queue entry lifetime, "
                               "seconds"))


def math_queue_widen_s() -> float:
    """Seconds before matchmaking widens the tier (default 120).

    0 = never widen (wait for an exact-tier opponent forever).
    """
    return float(_resolve("NM_GAMES_MATH_QUEUE_WIDEN_S", 120.0,
                          what="seconds before matchmaking widens the tier"))


def alt_flag_threshold() -> int:
    """Distinct holders before an alt is flagged (default 3).

    A tuning threshold, not a truncation; 0 = never flag on holders.
    """
    return int(_resolve("NM_GAMES_ALT_FLAG_THRESHOLD", 3,
                        what="distinct holders before an alt is flagged"))


# ── registry population ────────────────────────────────────────────────
# Call every resolver once at import so the caps-status view
# (``/core caps``, ``nm core caps``) sees every knob without needing
# a call first. Each call is a cheap env read; later calls
# re-register idempotently. Keep this list in sync with the resolvers
# above — the slice-6 guard test fails if a resolver is missing here.
for _resolver in tuple(globals()[name] for name in __all__):
    _resolver()
del _resolver
