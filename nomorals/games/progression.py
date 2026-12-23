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
from contextlib import nullcontext as _nullcontext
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
#
# Exactly-once XP ledger (wave-14K root-cause repair). Slice 190
# (merge e0222db3) made a failed XP write inside the atomic settle
# ABORT the whole finish (``defer=False`` -> StorageError -> settle
# rollback x3 -> "nothing was paid"), because a background replay of
# a relative increment plus the settle retry's own award would apply
# the XP twice. The abort was the regression Stephanie hit live: on
# a busy box the bounded settle write fails, the level-up fanfare
# and its stat points never fire in the reply, and the recovery
# sweep later settles silently — level up, no points line, unspent
# auto-spent out of sight. Suppression/abort is not a fix; the root
# cause is that a relative increment had no durable identity.
#
# ``game_xp_awards`` gives every keyed award one: the claim row is
# inserted in the same transaction as the settle (an aborted settle
# rolls the claim back, so its retry re-claims cleanly), the XP
# increment and the ``applied`` flip land in one transaction, and
# only the caller that flips ``applied`` 0->1 moves XP. A deferred
# award therefore survives as a pending ledger row the owner can
# see, applies exactly once whenever the writer frees, and the
# level-up + stat-point grant fire immediately from the expected
# total (CR-1) instead of being aborted away.

def _ensure_xp_awards(db: Any) -> bool:
    if db is None:
        return False
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS game_xp_awards ("
            "award_key TEXT PRIMARY KEY, player_key TEXT NOT NULL, "
            "amount INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '', "
            "pre_xp INTEGER NOT NULL DEFAULT 0, "
            "applied INTEGER NOT NULL DEFAULT 0, "
            "created_at REAL NOT NULL DEFAULT 0, "
            "applied_at REAL NOT NULL DEFAULT 0)")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_game_xp_awards_pending "
            "ON game_xp_awards(applied, player_key)")
        return True
    except Exception:  # noqa: BLE001
        return False


def xp_award_state(db: Any, award_key: str) -> dict[str, Any] | None:
    """One ledger row as a dict (``None`` = no such award)."""
    if not _ensure_xp_awards(db):
        return None
    try:
        row = db.query_one(
            "SELECT award_key, player_key, amount, reason, pre_xp, "
            "applied, created_at, applied_at FROM game_xp_awards "
            "WHERE award_key = ?", (str(award_key),))
        return dict(row) if row else None
    except Exception:  # noqa: BLE001
        return None


def pending_xp_awards(db: Any, player_key: str = "") -> list[dict[str, Any]]:
    """Owner-visible owed XP: keyed awards claimed but not yet applied."""
    if not _ensure_xp_awards(db):
        return []
    try:
        if player_key:
            rows = db.query(
                "SELECT award_key, player_key, amount, reason, pre_xp, "
                "applied, created_at, applied_at FROM game_xp_awards "
                "WHERE applied = 0 AND player_key = ? "
                "ORDER BY created_at", (str(player_key),)) or []
        else:
            rows = db.query(
                "SELECT award_key, player_key, amount, reason, pre_xp, "
                "applied, created_at, applied_at FROM game_xp_awards "
                "WHERE applied = 0 ORDER BY created_at") or []
        return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001
        return []


def apply_pending_xp_award(store: Any, award_key: str) -> bool:
    """Apply one pending keyed award exactly once.

    The ``applied`` flip and the XP increment commit in ONE
    transaction, and only the flip winner increments — concurrent
    retries, a settle replay, and the backfill sweep can all call
    this and the XP still lands once. Returns True when this call
    applied it (or it was already applied), False when it is still
    pending and a later retry should try again. Never raises.
    """
    db = getattr(store, "db", None)
    if not _ensure_xp_awards(db):
        return False
    lock = getattr(store, "_lock", None)
    try:
        # RLock on PlayerStore: the background retry already holds it.
        with lock if lock is not None else _nullcontext():
            with db.transaction():
                row = db.query_one(
                    "SELECT player_key, amount, applied "
                    "FROM game_xp_awards WHERE award_key = ?",
                    (str(award_key),))
                if row is None:
                    return False
                if int(row["applied"] or 0):
                    return True
                cur = db.execute(
                    "UPDATE game_xp_awards SET applied = 1, "
                    "applied_at = ? WHERE award_key = ? AND applied = 0",
                    (time.time(), str(award_key)))
                if cur is not None and getattr(cur, "rowcount", 1) == 0:
                    return True  # a concurrent applier won the flip
                amount = max(0, int(row["amount"] or 0))
                if amount:
                    # The store's own bounded increment (the seam a
                    # held writer fails): if it cannot land, raising
                    # rolls the flip back with it, so the award stays
                    # honestly pending instead of marked-applied.
                    once = getattr(store, "_add_xp_once", None)
                    if callable(once):
                        if not once(str(row["player_key"]), amount):
                            raise RuntimeError(
                                "xp award write did not land")
                    else:  # pragma: no cover - legacy stores
                        db.execute(
                            "UPDATE game_players SET xp = xp + ?, "
                            "updated_at = ? WHERE player_key = ?",
                            (amount, time.time(),
                             str(row["player_key"])))
        return True
    except Exception:  # noqa: BLE001 - still pending; retry later
        return False


def award_xp(store: Any, player: Any, amount: int,
             reason: str = "", *, defer: bool = True,
             award_key: str = "") -> tuple[int, list[int]]:
    """Add XP to a player's profile. Returns (new_level, levels_gained).

    ``levels_gained`` holds every level crossed (usually 0-1 entries;
    several on a big award). Never raises — progression must never
    break a game finish — UNLESS ``defer=False`` without an
    ``award_key`` (the legacy slice-190 loud path, kept for callers
    that have no durable award identity).

    With ``award_key`` the award is claimed in ``game_xp_awards``
    first (see the ledger note above): a duplicate claim returns the
    ORIGINAL crossing without moving XP again; a write that cannot
    land now leaves a pending row for
    :func:`apply_pending_xp_award` and the crossing is derived from
    the expected total (CR-1), so the level-up event and its stat
    points fire in this finish instead of being aborted away.

    Without a key the increment is the single atomic UPDATE
    (``PlayerStore.add_xp``); ``add_xp`` returns ``None`` when the
    write was deferred — never ``0`` (CR-1) — and the crossing is
    likewise derived from the expected total.
    """
    amount = max(0, int(amount))
    try:
        prof = store.get(player.key, name=player.name,
                         platform=player.platform)
    except Exception:  # noqa: BLE001
        if not defer and not award_key:
            raise
        return 1, []
    old_xp = max(0, int(prof.xp))
    old_level = level_for_xp(old_xp)
    if award_key:
        db = getattr(store, "db", None)
        if _ensure_xp_awards(db):
            try:
                cur = db.execute(
                    "INSERT OR IGNORE INTO game_xp_awards (award_key, "
                    "player_key, amount, reason, pre_xp, applied, "
                    "created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                    (str(award_key), str(player.key), amount,
                     str(reason or ""), old_xp, time.time()))
                claimed = not (cur is not None
                               and getattr(cur, "rowcount", 1) == 0)
            except Exception:  # noqa: BLE001
                claimed = None
            if claimed is False:
                # Duplicate claim: this award already exists (pending
                # or applied) — report its original crossing, move
                # nothing. Exactly-once, never a second increment.
                row = xp_award_state(db, award_key) or {}
                pre = max(0, int(row.get("pre_xp") or 0))
                amt = max(0, int(row.get("amount") or 0))
                new_level = level_for_xp(pre + amt)
                return new_level, list(
                    range(level_for_xp(pre) + 1, new_level + 1))
            if claimed:
                # Try to land it now, through the same flip the
                # deferred retry uses. A held writer leaves the row
                # pending; the caller queues the retry post-commit.
                apply_pending_xp_award(store, award_key)
                new_level = level_for_xp(old_xp + amount)
                return new_level, list(
                    range(old_level + 1, new_level + 1))
        # No db / claim could not land: fall through to the legacy
        # path below with deferral on — the receipt the caller
        # stores (xp_applied=False) is the recovery signal, and the
        # level-up still fires from the expected total.
        defer = True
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
