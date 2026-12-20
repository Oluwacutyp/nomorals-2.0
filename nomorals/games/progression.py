"""Persistent player progression: XP, levels, stat growth.

One shared level across every game (arena, RPG, all 40+ others).  The
curve is deliberately rewarding, not grindy: the first levels pop after
a battle or two, and every level visibly moves arena stats.

XP curve
--------
``xp_for_level(n)`` is the *cumulative* XP needed to reach level ``n``::

    xp_for_level(n) = 30 * n * (n - 1)

So level 2 needs 60 XP, level 3 needs 180, level 5 needs 600, level 10
needs 2,700.  An arena win pays 100 XP — level 2 lands after one good
battle; later levels take a few bouts each, never a grind.

Stat growth (arena)
-------------------
Each level above 1 grants: +4 max HP, +1 attack, +1 defense every two
levels.  The house scales at half the player's bonus so fights stay
competitive while progression always feels powerful.

Storage
-------
XP lives on the player profile (``game_players.xp``, migration 70).
Level is *derived* from XP — single source of truth, no drift.
"""
from __future__ import annotations

import time
from typing import Any

# ── the curve ────────────────────────────────────────────────────────────────

#: XP for one arena win / loss. Wins pay more than double — winning
#: should always feel like the fastest way up.
ARENA_WIN_XP = 100
ARENA_LOSS_XP = 40

#: generic games (everything that isn't the arena): small but nonzero,
#: so every table moves the bar.
GAME_WIN_XP = 30
GAME_DRAW_XP = 18
GAME_LOSS_XP = 12

#: bonus XP multipliers for special kills
ELITE_KILL_MULT = 1.5
BOSS_KILL_MULT = 2.5

# NOTE (user rule, 2026-12-09): arena XP is deliberately UNCAPPED.
# No cap on XP gain, multipliers, or multi-level jumps per fight —
# the audit's note about stacked multipliers is not a defect to fix.
# Balance comes from the other side: foes scale with the player's
# level/power (house share, rank stats, myth-foe ascension, and the
# power cap in games/ambitious.py), never from limiting the player.
# There is intentionally no MAX_TOTAL_XP_MULT / cap_xp_amount here.
#
# RULING (slice 4, 2026-12-13): the same rule covers the onboarding
# boost. Its old decaying daily cap on the boosted bonus
# (1,000 XP day 1 -> 400 day 7) contradicted this rule and silently
# truncated the advertised x2, so it is now an opt-in knob in
# games/onboarding.py (NM_GAMES_ONBOARDING_BOOST_CAP_XP /
# NM_GAMES_ONBOARDING_BOOST_CAP_COINS), unlimited by default, with
# the old schedule kept as the "decay" preset. Anti-farming is the
# one-boost-per-verified-identity rule, not a ceiling. Every XP path
# — base, boosted, quest, tournament, season — pays in full unless
# a cap is deliberately opted in, and an opted-in cap always
# reports what it held back.


def xp_for_level(level: int) -> int:
    """Cumulative XP required to *reach* ``level`` (level 1 = 0)."""
    level = max(1, int(level))
    return 30 * level * (level - 1)


def level_for_xp(xp: int) -> int:
    """Invert the curve: what level does this XP total earn?"""
    xp = max(0, int(xp))
    level = 1
    # quadratic inversion would be cute; the loop is clearer and
    # levels stay small (a million XP is still only level ~160).
    while xp_for_level(level + 1) <= xp:
        level += 1
    return level


def xp_progress(xp: int) -> tuple[int, int, int]:
    """(level, xp into current level, xp needed for next level)."""
    level = level_for_xp(xp)
    base = xp_for_level(level)
    span = xp_for_level(level + 1) - base
    return level, max(0, int(xp) - base), span


def xp_bar(xp: int, width: int = 10) -> str:
    """Progress bar to the next level: the typography layer's one
    board-preset bar (:func:`...social.chat.typography.progress_bar`)
    plus the ``145/240 (lvl 3)`` counts. The bar itself is not
    composed here — the private glyph copy this replaces is what
    read as broken in the settle wall (2026-11-06)."""
    level, into, span = xp_progress(xp)
    frac = (into / span) if span else 1.0
    from ..social.chat.typography import progress_bar
    return f"{progress_bar(frac, width)} {into}/{span} (lvl {level})"


# ── stat growth ──────────────────────────────────────────────────────────────

def level_stat_bonus(level: int) -> dict[str, int]:
    """Arena stat bonus for a player level. Level 1 = no bonus."""
    steps = max(0, int(level) - 1)
    return {
        "max_hp": 4 * steps,
        "atk": 1 * steps,
        "def": steps // 2,
    }


def describe_level_up(new_level: int) -> str:
    """The level-up fanfare with the concrete gains.

    Reports the *delta* for this level only (M-1): every level above
    1 adds +4 max HP, +1 atk and +1 def every two levels, so the
    per-level gain is the same each time — the cumulative total is
    shown separately so a level-5 fanfare no longer reads as if one
    level granted "+16 max HP, +4 atk".
    """
    from ..social.chat.design import header as _header
    from ..social.chat.design import number as _number
    new_level = max(1, int(new_level))
    bonus = level_stat_bonus(new_level)
    prev = level_stat_bonus(new_level - 1)
    delta = {k: bonus[k] - prev[k] for k in bonus}
    bits = [f"+{_number(delta['max_hp'])} max HP",
            f"+{_number(delta['atk'])} atk"]
    if delta["def"]:
        bits.append(f"+{_number(delta['def'])} def")
    total_bits = [f"+{_number(bonus['max_hp'])} max HP",
                  f"+{_number(bonus['atk'])} atk"]
    if bonus["def"]:
        total_bits.append(f"+{_number(bonus['def'])} def")
    return (f"⭐ {_header('LEVEL UP')} — you're level "
            f"{_number(new_level)}! "
            f"({', '.join(bits)} this level; "
            f"{', '.join(total_bits)} total in the arena)")


# ── awarding ─────────────────────────────────────────────────────────────────

def award_xp(store: Any, player: Any, amount: int,
             reason: str = "", *, defer: bool = True) -> tuple[int, list[int]]:
    """Add XP to a player's profile. Returns (new_level, levels_gained).

    ``levels_gained`` holds every level crossed (usually 0-1 entries;
    several on a big award).  Never raises — progression must never
    break a game finish — UNLESS ``defer=False``: a caller that
    settles inside a transaction — the engine's settle (slice 190)
    — passes ``defer=False`` so a failed award aborts the settle
    (rollback, retry) instead of queuing a background replay that
    the retry's own inline award would double (24 instead of 12).
    With the default ``defer=True`` the never-raises contract is
    unchanged.

    The increment is a single atomic UPDATE (``PlayerStore.add_xp``),
    so two games finishing at once can't lose one award — the old
    read-modify-write-upsert could.

    ``add_xp`` returns ``None`` when the write was deferred to a
    background retry (or the re-read failed) — never ``0`` (CR-1):
    ``level_for_xp(0) == 1`` used to make a deferred award look like
    no level was crossed at all. On ``None`` the levels gained are
    computed from the *expected* total (pre-write XP + amount); the
    XP itself lands via the retry, and the grant is idempotent, so
    the level-up event survives the deferral instead of being lost.
    """
    amount = max(0, int(amount))
    try:
        prof = store.get(player.key, name=player.name,
                         platform=player.platform)
    except Exception:  # noqa: BLE001
        if not defer:
            raise
        return 1, []
    old_xp = max(0, int(prof.xp))
    old_level = level_for_xp(old_xp)
    add_xp = getattr(store, "add_xp", None)
    try:
        if callable(add_xp):
            new_xp = add_xp(player.key, amount, defer=defer)
        else:  # pragma: no cover — legacy stores without add_xp
            prof.xp = max(0, int(prof.xp) + amount)
            prof.updated_at = time.time()
            store._upsert(prof)
            new_xp = prof.xp
    except Exception:  # noqa: BLE001
        if not defer:
            raise
        return old_level, []
    if new_xp is None:
        # Deferred write / re-read failure: the XP lands later via
        # the retry, so the level crossing is real — derive it from
        # the expected total rather than treating it as no gain.
        new_xp = old_xp + amount
    new_level = level_for_xp(new_xp)
    gained = list(range(old_level + 1, new_level + 1))
    return new_level, gained


def generic_game_xp(won: bool | None) -> int:
    """Default XP for any non-arena game outcome."""
    if won is True:
        return GAME_WIN_XP
    if won is False:
        return GAME_LOSS_XP
    return GAME_DRAW_XP
