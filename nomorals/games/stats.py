"""RPG attributes: strength, stamina, mana, intelligence.

The fourth pillar next to gear, levels, and skills.  Every player has
four attributes that shape how they fight:

* **Strength** — raw muscle.  Each point adds to physical attack.
* **Stamina** — endurance.  Each point adds max HP and a little defense.
* **Mana** — the fuel for techniques.  Active skills cost mana to cast;
  it regenerates a little every turn.  Running dry means fighting
  bare-handed until it recovers.
* **Intelligence** — battle sense.  Each point sharpens skill power and
  raises dual-cast combo success rates.

Attributes grow two ways:

1. **Level-ups** grant attribute points (3 per level) — how those
   points are used is the player's choice (see ``LEVELUP_MODES``):
   auto-spent, manually spent, or prompt-to-choose at level-up.
   Unspent points never expire.
2. **Gear** can carry attribute bonuses (a warlord's belt grants
   strength, a sage's robe grants intelligence).

Storage: ``game_attributes`` holds base attributes + unspent points per
player. Gear bonuses are folded in at battle setup, never stored.
Level-up mode/allocation preferences live in ``game_levelup_prefs``
(one row per player; see :meth:`StatStore.get_levelup_pref`).
"""
from __future__ import annotations

import time
from typing import Any

from ..core.ids import new_id
from ..core.logging_setup import get_logger
from .engine_failures import record_failure

__all__ = [
    "STAT_NAMES", "StatBlock", "StatStore",
    "POINTS_PER_LEVEL", "MANA_REGEN_PER_TURN",
    "LEVELUP_MODES", "LEVELUP_MODE_DEFAULT",
    "LEVELUP_ALLOCS", "LEVELUP_ALLOC_DEFAULT",
    "apply_stats_to_fighter", "describe_stats",
]

_log = get_logger(__name__)

#: The four attributes, in display order.
STAT_NAMES = ("strength", "stamina", "mana", "intelligence")

#: Attribute points granted per player level (level 1 starts with 0).
POINTS_PER_LEVEL = 3

#: Level-up point modes (CR-2/P2). ALL of them are implemented and the
#: player picks one per player (``StatStore.set_levelup_pref``) — no
#: mode is chosen unilaterally for them:
#:
#: * ``"auto"`` (default) — new points are spent at grant time, so the
#:   next battle's fighter reflects the level-up with no manual step.
#:   The allocation is the ``alloc`` choice below.
#: * ``"manual"`` — points stay unspent and are spent by hand with
#:   ``/stats``. They are surfaced prominently wherever the level-up
#:   is shown (finish message, profile sheet, battle intro) so they
#:   are never silently sitting there.
#: * ``"prompt"`` — points stay unspent and the level-up message
#:   prompts the player to choose where they go right there
#:   (``/stats <attr>``), instead of auto-spending or staying quiet.
#:
#: Surfacing happens in EVERY mode: the finish message always carries
#: the points line, and the profile sheet always shows the unspent
#: balance — auto-spend never hides what happened.
LEVELUP_MODES = ("auto", "manual", "prompt")
LEVELUP_MODE_DEFAULT = "auto"

#: Auto-spend allocations (only used when mode == ``"auto"``):
#:
#: * ``"balanced"`` (default) — even split across strength/stamina.
#: * ``"balanced_all"`` — even split across all four attributes.
#: * ``"last_used"`` — all points into the attribute the player last
#:   spent points on with ``/stats`` (falls back to ``"balanced"``
#:   when they have never spent any).
#: * ``"strength"`` / ``"stamina"`` / ``"mana"`` / ``"intelligence"``
#:   — all points into that one player-chosen attribute.
LEVELUP_ALLOCS = ("balanced", "balanced_all", "last_used", "strength",
                  "stamina", "mana", "intelligence")
LEVELUP_ALLOC_DEFAULT = "balanced"

#: Mana restored at the start of each of the player's turns.
MANA_REGEN_PER_TURN = 8

#: Base mana pool before bonuses.
BASE_MANA = 30


class StatBlock:
    """One player's attributes: base values + unspent points."""

    __slots__ = ("strength", "stamina", "mana", "intelligence",
                 "unspent", "level_applied")

    def __init__(self, strength: int = 0, stamina: int = 0,
                 mana: int = 0, intelligence: int = 0,
                 unspent: int = 0, level_applied: int = 1) -> None:
        self.strength = max(0, int(strength))
        self.stamina = max(0, int(stamina))
        self.mana = max(0, int(mana))
        self.intelligence = max(0, int(intelligence))
        self.unspent = max(0, int(unspent))
        # highest player level whose points have been granted
        self.level_applied = max(1, int(level_applied))

    def to_dict(self) -> dict[str, int]:
        return {"strength": self.strength, "stamina": self.stamina,
                "mana": self.mana, "intelligence": self.intelligence,
                "unspent": self.unspent, "level_applied": self.level_applied}

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "StatBlock":
        d = d or {}
        return cls(strength=d.get("strength", 0),
                   stamina=d.get("stamina", 0),
                   mana=d.get("mana", 0),
                   intelligence=d.get("intelligence", 0),
                   unspent=d.get("unspent", 0),
                   level_applied=d.get("level_applied", 1))

    def total(self, name: str, gear_bonus: int = 0) -> int:
        """Base + gear bonus for one attribute."""
        return max(0, int(getattr(self, name, 0)) + int(gear_bonus or 0))


def apply_stats_to_fighter(fighter: dict[str, Any], stats: StatBlock,
                           gear_bonus: dict[str, int] | None = None) -> None:
    """Fold RPG attributes into a battle-ready fighter dict.

    Mutates the fighter in place:

    * strength → +1 attack per point (1 assigned point = 2 effective)
    * stamina → +6 max HP per point, +1 defense per 2 points
    * mana → sets the fighter's mana pool (base 30 + 4 per mana point)
    * intelligence → +2% skill/technique damage per point (applied via
      ``combat.skill_power_mult`` on every striking skill and dual-cast
      payoff), plus +1% dual-cast success per point

    Gear bonuses (from ``gear_stat_bonuses``) stack on top.
    """
    gear_bonus = gear_bonus or {}
    str_ = stats.total("strength", gear_bonus.get("strength", 0))
    sta = stats.total("stamina", gear_bonus.get("stamina", 0))
    man = stats.total("mana", gear_bonus.get("mana", 0))
    int_ = stats.total("intelligence", gear_bonus.get("intelligence", 0))

    fighter["atk"] = int(fighter.get("atk", 10)) + str_
    hp_gain = sta * 6
    fighter["max_hp"] = int(fighter.get("max_hp", 50)) + hp_gain
    fighter["hp"] = int(fighter.get("hp", 50)) + hp_gain
    fighter["def"] = int(fighter.get("def", 5)) + sta // 2
    fighter["mana"] = BASE_MANA + man * 4
    fighter["max_mana"] = BASE_MANA + man * 4
    fighter["intelligence"] = int_
    fighter["stat_strength"] = str_
    fighter["stat_stamina"] = sta


def gear_stat_bonuses(loadout: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Sum the RPG stat bonuses of equipped gear pieces."""
    out = {name: 0 for name in STAT_NAMES}
    for piece in (loadout or {}).values():
        for name in STAT_NAMES:
            out[name] += int((piece or {}).get(f"stat_{name}", 0))
    return out


def describe_stats(stats: StatBlock,
                   gear_bonus: dict[str, int] | None = None) -> str:
    """Human-readable stat sheet, with the concrete combat effects
    each attribute actually buys."""
    gear_bonus = gear_bonus or {}
    int_total = int(getattr(stats, "intelligence")) \
        + int(gear_bonus.get("intelligence", 0))
    # The sheet is a table — it rides the design system's stat_block,
    # never space-padded columns (a proportional font breaks the
    # alignment). Totals and the unspent balance are key numbers.
    from ..social.chat.design import (
        number as _number,
    )
    from ..social.chat.design import (
        stat_block as _stat_block,
    )
    descs = {
        "strength": "physical attack (+1 atk/pt)",
        "stamina": "max HP + defense (+6 HP, +1 def/2pts)",
        "mana": "skill fuel (base 30 + 4/pt, +8 regen)",
        "intelligence": (f"skill damage +{_number(int_total * 2)}% · "
                         f"combo luck +{_number(int_total)}%"),
    }
    rows: list[tuple[str, str]] = []
    for name in STAT_NAMES:
        base = int(getattr(stats, name))
        bonus = int(gear_bonus.get(name, 0))
        total = base + bonus
        extra = f" (+{_number(bonus)} gear)" if bonus else ""
        rows.append((name.capitalize(),
                     f"{_number(total)} — {descs[name]}{extra}"))
    rows.append(("Unspent points", _number(stats.unspent)))
    return _stat_block(rows)


class StatStore:
    """Persistent per-player RPG attributes. Backed by ``game_attributes``.

    Level-up points are granted at the actual level-up event in the
    game engine (see ``engine.py`` award path). The grant is idempotent:
    the atomic UPDATE only fires when ``level_applied`` still matches,
    so points for a level can never be granted twice.

    Display paths (``/stats``) must NEVER grant — they only read.
    A battle-setup mirror in the engine tops up any points missed due
    to transient failures, as a safety net.
    """

    def __init__(self, db: Any) -> None:
        self.db = db

    # ── schema ─────────────────────────────────────────────────────────────
    def _ensure(self) -> None:
        if self.db is None:
            return
        try:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS game_attributes ("
                "id TEXT PRIMARY KEY, player_key TEXT NOT NULL UNIQUE, "
                "strength INTEGER NOT NULL DEFAULT 0, "
                "stamina INTEGER NOT NULL DEFAULT 0, "
                "mana INTEGER NOT NULL DEFAULT 0, "
                "intelligence INTEGER NOT NULL DEFAULT 0, "
                "unspent INTEGER NOT NULL DEFAULT 0, "
                "level_applied INTEGER NOT NULL DEFAULT 1, "
                "updated_at REAL NOT NULL DEFAULT 0)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_game_attributes_player "
                "ON game_attributes(player_key)")
        except Exception:  # noqa: BLE001
            _log.debug("game_attributes ensure failed", exc_info=True)

    # ── reads ──────────────────────────────────────────────────────────────
    def get(self, player_key: str) -> StatBlock:
        """This player's attributes (fresh block if never seen)."""
        self._ensure()
        if self.db is None:
            return StatBlock()
        try:
            rows = self.db.query(
                "SELECT strength, stamina, mana, intelligence, unspent, "
                "level_applied FROM game_attributes WHERE player_key = ?",
                (player_key,))
            if rows:
                r = rows[0]
                return StatBlock(
                    strength=r["strength"], stamina=r["stamina"],
                    mana=r["mana"], intelligence=r["intelligence"],
                    unspent=r["unspent"],
                    level_applied=r["level_applied"])
        except Exception:  # noqa: BLE001
            _log.debug("game_attributes read failed", exc_info=True)
        return StatBlock()

    # ── level-up grants ────────────────────────────────────────────────────
    def grant_level_points(self, player_key: str,
                           level: int) -> tuple[int, "StatBlock"]:
        """Top up unspent points for levels gained.

        Returns (points_added, updated_stats). The stats block is the
        freshly-saved state — callers should use it directly instead of
        doing a separate read that might hit a transient failure.

        Atomic: the UPDATE only applies when level_applied still matches
        what we read, so two concurrent grants can't double-count the
        same levels.
        """
        level = max(1, int(level))
        self._ensure()
        if self.db is None:
            return 0, StatBlock()
        # ensure a row exists (idempotent)
        try:
            self.db.execute(
                "INSERT OR IGNORE INTO game_attributes (id, player_key, "
                "level_applied) VALUES (?, ?, 1)",
                (new_id(), player_key))
        except Exception:  # noqa: BLE001
            pass
        stats = self.get(player_key)
        if level <= stats.level_applied:
            return 0, stats
        new_levels = level - stats.level_applied
        points = new_levels * POINTS_PER_LEVEL
        try:
            cursor = self.db.execute(
                "UPDATE game_attributes SET unspent = unspent + ?, "
                "level_applied = ?, updated_at = ? "
                "WHERE player_key = ? AND level_applied = ?",
                (points, level, time.time(), player_key,
                 stats.level_applied))
            # rowcount 0 = someone else applied these levels first.
            # (None cursor = mock DB in tests — trust the write.)
            if cursor is not None and getattr(cursor, "rowcount", 1) == 0:
                # someone else applied these levels first — re-read
                return 0, self.get(player_key)
        except Exception:  # noqa: BLE001
            _log.warning("grant_level_points failed", exc_info=True)
            return 0, stats
        return points, self.get(player_key)

    # ── level-up preferences ─────────────────────────────────────────
    def _ensure_prefs(self) -> None:
        if self.db is None:
            return
        try:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS game_levelup_prefs ("
                "player_key TEXT PRIMARY KEY, mode TEXT NOT NULL "
                "DEFAULT 'auto', alloc TEXT NOT NULL DEFAULT "
                "'balanced', last_used TEXT NOT NULL DEFAULT '', "
                "updated_at REAL NOT NULL DEFAULT 0)")
        except Exception:  # noqa: BLE001
            _log.debug("game_levelup_prefs ensure failed", exc_info=True)

    def get_levelup_pref(self, player_key: str) -> dict[str, str]:
        """This player's level-up mode + auto-spend allocation.

        Defaults: mode ``"auto"``, alloc ``"balanced"``. A missing
        row, a missing table, or no db all read as the defaults —
        the preference is never load-bearing for a grant.
        """
        pref = {"mode": LEVELUP_MODE_DEFAULT,
                "alloc": LEVELUP_ALLOC_DEFAULT, "last_used": ""}
        if self.db is None:
            return pref
        self._ensure_prefs()
        try:
            rows = self.db.query(
                "SELECT mode, alloc, last_used FROM game_levelup_prefs "
                "WHERE player_key = ?", (player_key,))
            if rows:
                r = rows[0]
                if str(r["mode"]) in LEVELUP_MODES:
                    pref["mode"] = str(r["mode"])
                if str(r["alloc"]) in LEVELUP_ALLOCS:
                    pref["alloc"] = str(r["alloc"])
                if str(r["last_used"] or "") in STAT_NAMES:
                    pref["last_used"] = str(r["last_used"])
        except Exception:  # noqa: BLE001
            _log.debug("level-up pref read failed", exc_info=True)
        return pref

    def set_levelup_pref(
            self, player_key: str, mode: str | None = None,
            alloc: str | None = None) -> dict[str, str]:
        """Set this player's level-up mode and/or auto-spend
        allocation. Invalid values are ignored (the current value
        stands); omitted values are left alone. Returns the
        effective preference after the write. No db = the in-memory
        default is returned unchanged (nothing persists)."""
        pref = self.get_levelup_pref(player_key)
        if mode is not None and str(mode) in LEVELUP_MODES:
            pref["mode"] = str(mode)
        if alloc is not None and str(alloc) in LEVELUP_ALLOCS:
            pref["alloc"] = str(alloc)
        if self.db is None:
            return pref
        self._ensure_prefs()
        try:
            self.db.execute(
                "INSERT INTO game_levelup_prefs (player_key, mode, "
                "alloc, last_used, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(player_key) DO UPDATE SET mode = "
                "excluded.mode, alloc = excluded.alloc, "
                "last_used = excluded.last_used, "
                "updated_at = excluded.updated_at",
                (player_key, pref["mode"], pref["alloc"],
                 pref["last_used"], time.time()))
        except Exception:  # noqa: BLE001
            _log.warning("level-up pref save failed", exc_info=True)
        return pref

    def _record_last_used(self, player_key: str, name: str) -> None:
        """Remember the attribute the player last spent points on
        (feeds the ``"last_used"`` auto-spend allocation). Best
        effort — a failed write never breaks the spend itself."""
        if self.db is None or name not in STAT_NAMES:
            return
        self._ensure_prefs()
        try:
            pref = self.get_levelup_pref(player_key)
            self.db.execute(
                "INSERT INTO game_levelup_prefs (player_key, mode, "
                "alloc, last_used, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(player_key) DO UPDATE SET "
                "last_used = excluded.last_used, "
                "updated_at = excluded.updated_at",
                (player_key, pref["mode"], pref["alloc"], name,
                 time.time()))
        except Exception:  # noqa: BLE001
            _log.debug("level-up last_used record failed", exc_info=True)

    def grant_and_auto_spend(
            self, player_key: str, level: int
            ) -> tuple[int, dict[str, int], "StatBlock"]:
        """Grant level-up points for ``level`` honoring the player's
        level-up preference, and return ``(points_granted, spent,
        stats)``.

        * mode ``"auto"`` (default): the new points are spent at
          grant time per the player's allocation — ``"balanced"``
          splits them evenly across strength/stamina, ``"balanced_all"``
          splits them evenly across all four attributes, ``"last_used"``
          puts them all into the last attribute the player spent on
          (balanced fallback when none), and a named attribute puts
          them all there. ``spent`` maps attribute → points spent.
        * mode ``"manual"`` or ``"prompt"``: the points stay unspent
          (``spent == {}``) — the caller surfaces them / prompts for
          a choice instead of spending them.

        Only the *newly granted* points are ever auto-spent; points
        the player was already holding stay unspent. The grant
        itself is idempotent via ``level_applied`` (see
        :meth:`grant_level_points`), so a re-run spends nothing
        twice. A spend that fails leaves the remainder unspent and
        is logged loudly — never silently swallowed.
        """
        points, stats = self.grant_level_points(player_key, level)
        if points <= 0:
            return 0, {}, stats
        pref = self.get_levelup_pref(player_key)
        if pref["mode"] != "auto":
            return points, {}, stats
        alloc = pref["alloc"]
        plan: dict[str, int] = {}
        if alloc in STAT_NAMES:
            plan[alloc] = points
        elif alloc == "last_used" and pref["last_used"] in STAT_NAMES:
            plan[pref["last_used"]] = points
        elif alloc == "balanced_all":
            # even split across all four attributes; the remainder
            # (points % 4) goes to the earliest attributes in
            # display order, so no point is ever dropped.
            share, rem = divmod(points, len(STAT_NAMES))
            for i, name in enumerate(STAT_NAMES):
                plan[name] = share + (1 if i < rem else 0)
        else:  # "balanced" (and any unknown value): even str/sta split
            plan["strength"] = (points + 1) // 2
            plan["stamina"] = points // 2
        before = self.get(player_key)
        spent: dict[str, int] = {}
        for name, pts in plan.items():
            if pts <= 0:
                continue
            ok, _msg = self.spend(player_key, name, pts)
            if not ok:
                record_failure(
                    "stats.auto_spend",
                    RuntimeError(
                        f"auto-spend of {pts} point(s) into {name} "
                        f"for {player_key} failed; points stay unspent"))
        fresh = self.get(player_key)
        for name in plan:
            got = int(getattr(fresh, name)) - int(getattr(before, name))
            if got > 0:
                spent[name] = got
        return points, spent, fresh

    # ── spending ───────────────────────────────────────────────────────────
    def spend(self, player_key: str, name: str,
              points: int = 1, stats: "StatBlock | None" = None) -> tuple[bool, str]:
        """Spend unspent points on one attribute.

        Atomic: the UPDATE only fires when unspent still covers the
        spend, so two concurrent spends can't double-spend the same
        points. The optional ``stats`` is used for the display message
        only, never trusted for the balance check.
        """
        name = (name or "").strip().lower()
        if name not in STAT_NAMES:
            return False, (f"unknown attribute — choose from "
                           f"{', '.join(STAT_NAMES)}.")
        points = max(1, int(points))
        self._ensure()
        if self.db is None:
            return False, "stats storage is unavailable."
        from ..social.chat.design import number as _number
        try:
            before = self.get(player_key)
            cursor = self.db.execute(
                f"UPDATE game_attributes SET {name} = {name} + ?, "
                f"unspent = unspent - ?, updated_at = ? "
                f"WHERE player_key = ? AND unspent >= ?",
                (points, points, time.time(), player_key, points))
            # rowcount 0 = insufficient funds (or a concurrent spend won).
            if cursor is not None and getattr(cursor, "rowcount", 1) == 0:
                cur = self.get(player_key)
                return False, (f"only {_number(cur.unspent)} unspent "
                               f"point(s) — level up to earn more.")
            fresh = self.get(player_key)
            # None cursor = mock DB: verify the spend actually landed.
            if fresh.unspent >= before.unspent:
                return False, (f"only {_number(fresh.unspent)} unspent "
                               f"point(s) — level up to earn more.")
            total = int(getattr(fresh, name))
            # remember what the player last spent on — it feeds the
            # "last_used" auto-spend allocation for future level-ups.
            self._record_last_used(player_key, name)
            return True, (f"{name.capitalize()} +{_number(points)} → "
                          f"{_number(total)} "
                          f"({_number(fresh.unspent)} unspent left).")
        except Exception:  # noqa: BLE001
            _log.warning("stat spend failed", exc_info=True)
            return False, "couldn't spend the points — try again."

    def _save(self, player_key: str, stats: StatBlock) -> None:
        self._ensure()
        if self.db is None:
            return
        try:
            self.db.execute(
                "INSERT INTO game_attributes (id, player_key, strength, stamina, "
                "mana, intelligence, unspent, level_applied, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(player_key) DO UPDATE SET "
                "strength=excluded.strength, stamina=excluded.stamina, "
                "mana=excluded.mana, intelligence=excluded.intelligence, "
                "unspent=excluded.unspent, "
                "level_applied=excluded.level_applied, "
                "updated_at=excluded.updated_at",
                (new_id(), player_key, stats.strength, stats.stamina,
                 stats.mana, stats.intelligence, stats.unspent,
                 stats.level_applied, time.time()))
        except Exception:  # noqa: BLE001
            _log.warning("game_attributes save failed", exc_info=True)
