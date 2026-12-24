"""Player identity, persistent profiles, and the leaderboard.

A *player* is one human (or the AI, ``ai``) identified per platform by
``platform:sender``.  The same person on Telegram and Discord is two
player keys — genuinely different networks don't share identity — but
endpoints on the *same* network do: ``telegram`` (userbot),
``telegram-bot`` (gated BotFather bot) and ``telegram-personal`` (personal
BotFather bot) see the same Telegram user IDs, so
``GAME_IDENTITY_ALIASES`` folds them into one game key.  The *profile*
system is global: every game played in any chat on any platform updates
one per-player ledger of wins, losses, points, streaks and per-game
stats, which is what the leaderboard ranks.

Everything persists to ``game_players`` so a player's record survives
restarts and accumulates across sessions.  The store is deliberately
dependency-free (just the shared ``Database``), so it works in CLI,
chat, tests and the engine all at once.
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import nullcontext as _nullcontext
from dataclasses import dataclass, field
from typing import Any

from ..core.errors import StorageError
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from .failures import record_failure

__all__ = ["AI_PLAYER", "Player", "PlayerStore", "Leaderboard",
           "GAME_IDENTITY_ALIASES", "SOFT_DELETE_RESTORE_S",
           "canonical_whatsapp_sender_id", "sender_id_label"]

_log = get_logger(__name__)

# How long one profile write may wait on the DB writer before it
# fails fast (see _write). A settle's credit is real money — it
# must never hold a command's reply hostage, and it must never be
# silently lost either (the old code waited the full 30s lock
# timeout, then swallowed the failure at debug level). So a write
# that cannot land now is retried in the background (see
# _retry_write_later) until it lands, for up to this long — the
# longest writer hold seen live is ~950s.
_WRITE_TIMEOUT_S = 0.5
_WRITE_RETRY_S = 30 * 60

def _caller_sets_username(caller_platform: str,
                          stored_username: str) -> bool:
    """True when a sighting from ``caller_platform`` may overwrite the
    stored Telegram username.

    Both BotFather endpoints see the same @handle, so either may report
    it — but the userbot (``telegram``) is the authority on conflicts,
    mirroring the display-name rule.  A ``telegram-bot`` /
    ``telegram-personal`` sighting only fills in a username when none is
    stored yet; it never overwrites one.
    """
    caller = (caller_platform or "").strip().lower()
    if not caller:
        return False
    canonical = GAME_IDENTITY_ALIASES.get(caller)
    if canonical is not None:
        return not (stored_username or "").strip()
    return True


#: Soft-deleted profiles auto-restore when the player plays again inside
#: this window; afterwards the row may be purged and a fresh profile
#: starts from zero.
SOFT_DELETE_RESTORE_S = 48 * 3600

#: The house seat. The AI joins, plays, and is ranked like anyone else.
AI_PLAYER = "ai"

#: Platforms that share one underlying network identity. ``telegram``
#: (the userbot), ``telegram-bot`` (the gated BotFather bot) and
#: ``telegram-personal`` (the personal BotFather bot) all see the same
#: Telegram user IDs, so a human's XP, gear, skills and attributes
#: must follow them across the three endpoints — otherwise a duel started
#: from one side sees a fresh level-1 profile from another, and the
#: owner would become a second player key with a second wallet, a
#: second profile, a second leaderboard slot, split coins and reset
#: streaks.  The alias applies to the *game key* only; ``Player.platform``
#: keeps the real endpoint so message routing is untouched.
GAME_IDENTITY_ALIASES = {
    "telegram-bot": "telegram",
    "telegram-personal": "telegram",
}


def _caller_sets_display_name(stored_platform: str,
                              caller_platform: str) -> bool:
    """True when a sighting from ``caller_platform`` may overwrite the
    stored display name.

    Endpoints on the same network share one profile (see
    ``GAME_IDENTITY_ALIASES``), but they don't see the same name: the
    userbot reports the account display name (``Mary``) while the
    BotFather bot reports the username (``chfjdhx``).  The canonical
    endpoint — the userbot (``telegram``) — is the name authority: its
    sightings always refresh the stored name, so a rename takes effect
    everywhere.  A sighting from an aliased endpoint (``telegram-bot``)
    may only fill in a name when no canonical name exists yet; it must
    never clobber one.  Sightings from unrelated platforms always
    refresh (each network owns its own profile).
    """
    caller = (caller_platform or "").strip().lower()
    stored = (stored_platform or "").strip().lower()
    if not caller:
        return False
    canonical = GAME_IDENTITY_ALIASES.get(caller)
    if canonical is not None:
        # Aliased endpoint: only set when the canonical name isn't set.
        return stored != canonical
    return True


def is_placeholder_name(name: str) -> bool:
    """True for synthetic ``user_<numeric_id>`` sender labels.

    The Telegram adapter emits these when the sender entity can't be
    resolved (e.g. group messages from uncached users).  They carry no
    real display information: they must never overwrite a stored
    display name, and they must never be recorded as identity
    sightings (which would then try to merge a nonexistent legacy
    ``telegram:user_<id>`` profile on every read).
    """
    n = (name or "").strip()
    return n.startswith("user_") and n[5:].isdigit() and len(n) > 5


def canonical_whatsapp_sender_id(*candidates: str) -> str:
    """One WhatsApp human, one game sender id.

    WhatsApp addresses the same person two ways: the phone JID
    (``<number>@s.whatsapp.net``) and the privacy LID
    (``<lid>@lid``).  Which form an event carries depends on the
    account's addressing migration, so keying a player off the raw
    form mints TWO players for one human (register #29).  The
    phone form is canonical — it is the person's number, stable
    across migrations — so when any candidate carries it, it wins;
    a bare digit string (no domain) is that same number; otherwise
    the first non-empty candidate stands (an LID-only sender keeps
    their LID key until a phone form is ever seen for them).
    """
    ids = [(c or "").strip() for c in candidates]
    ids = [c for c in ids if c]
    if not ids:
        return ""
    for cand in ids:
        if cand.endswith("@s.whatsapp.net") or cand.endswith("@c.us"):
            return cand
    for cand in ids:
        if "@" not in cand and cand.lstrip("+").isdigit():
            return cand
    return ids[0]


def sender_id_label(sender_id: str) -> str:
    """The honest display label for a sender id: its user part.

    A member whose display name genuinely never arrived is shown
    as their number/id — a real fact about them — never as the
    literal placeholder "unknown" (register #29).
    """
    s = (sender_id or "").strip()
    if not s:
        return ""
    return s.split("@", 1)[0].strip()


@dataclass(frozen=True)
class Player:
    """One seat at the table: who they are and where they're playing."""

    key: str            # "platform:sender" (or "ai")
    platform: str       # telegram|whatsapp|discord|local|ai
    name: str           # display name
    is_ai: bool = False
    username: str = ""  # platform handle without "@" (Telegram username);
    # stored on the profile and used for @mention lookup (gifting, pvp).
    # Same value on every endpoint of one network.

    @classmethod
    def from_sender(cls, platform: str, sender: str, name: str = "",
                    username: str = "") -> "Player":
        sender = (sender or "").strip() or "unknown"
        # One human, one game identity: aliased platforms (telegram-bot →
        # telegram) share the same underlying network IDs, so the key
        # uses the canonical platform. ``platform`` itself is kept as
        # the real endpoint for message routing.
        key_platform = GAME_IDENTITY_ALIASES.get(
            (platform or "").lower(), platform)
        return cls(
            key=f"{key_platform}:{sender}",
            platform=platform,
            name=(name or sender)[:40],
            is_ai=False,
            username=(username or "").strip().lstrip("@")[:32],
        )

    @classmethod
    def house(cls) -> "Player":
        return cls(key=AI_PLAYER, platform="ai", name="The House", is_ai=True)


@dataclass
class Profile:
    """One player's durable competitive record."""

    key: str
    name: str = ""
    platform: str = ""
    username: str = ""          # Telegram handle without "@"; the @mention
    # lookup key for gifting/pvp. Same on every endpoint.
    deleted_at: float = 0.0     # soft-delete timestamp; 0 = live. A
    # deleted profile auto-restores if the player plays again within
    # SOFT_DELETE_RESTORE_S, and may be purged after that window.
    coins: int = 0
    points: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0
    streak: int = 0                 # >0 winning streak, <0 losing streak
    best_streak: int = 0
    games_played: int = 0
    xp: int = 0                      # persistent progression (see progression.py)
    per_game: dict[str, dict[str, Any]] = field(default_factory=dict)
    items: dict[str, int] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    # Runtime-only provenance, never persisted (see to_dict/from_row):
    # True when this profile was fabricated because its DB read
    # failed — the row may still hold a real level-27 record. A
    # fabricated profile must NEVER be written over a real row
    # (2026-12-04: exactly that clobbered the owner's profile to
    # level 1). Mutators check it and replay their delta instead.
    _read_failed: bool = field(default=False, compare=False, repr=False)

    @property
    def win_rate(self) -> float:
        decided = self.wins + self.losses
        return self.wins / decided if decided else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "name": self.name, "platform": self.platform,
            "username": self.username, "deleted_at": self.deleted_at,
            "coins": self.coins, "points": self.points, "wins": self.wins,
            "losses": self.losses, "draws": self.draws, "streak": self.streak,
            "best_streak": self.best_streak, "games_played": self.games_played,
            "per_game": self.per_game, "items": self.items,
            "xp": self.xp,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Profile":
        def _load(key: str) -> dict[str, Any]:
            try:
                return json.loads(row.get(key) or "{}")
            except Exception as exc:  # noqa: BLE001
                record_failure("players.from_row_load", exc)
                return {}
        return cls(
            key=row["player_key"], name=row.get("display") or "",
            platform=row.get("platform") or "",
            username=(row.get("username") or "").strip().lstrip("@"),
            deleted_at=float(row.get("deleted_at") or 0.0),
            coins=int(row.get("coins") or 0), points=int(row.get("points") or 0),
            wins=int(row.get("wins") or 0), losses=int(row.get("losses") or 0),
            draws=int(row.get("draws") or 0), streak=int(row.get("streak") or 0),
            best_streak=int(row.get("best_streak") or 0),
            games_played=int(row.get("games_played") or 0),
            xp=int(row.get("xp") or 0),
            per_game=_load("per_game"), items=_load("items"),
            created_at=float(row.get("created_at") or time.time()),
            updated_at=float(row.get("updated_at") or time.time()),
        )


class PlayerStore:
    """Persistent per-player ledgers.

    All mutations are transactional; readers never block writers (SQLite
    read while the writer holds the write lock is fine on the busy
    timeout the shared Database already configures).

    Read-modify-write sequences (balance checks, item grants) run under
    an in-process lock so two concurrent purchases for the same player
    can't both pass the affordability check on a stale read — the
    classic double-spend.  SQLite serializes the writes anyway, but the
    Python-side check has to be atomic with the write.

    The lock is class-level (shared by every PlayerStore instance in
    this process) because stores are constructed ad-hoc in several
    places (engine, gear migration, handlers) — a per-instance lock
    would not serialize two stores wrapping the same database.
    """

    _LOCK = threading.RLock()

    def __init__(self, db: Any) -> None:
        self.db = db
        self._lock = PlayerStore._LOCK

    # ── reads ────────────────────────────────────────────────────────────────
    def get(self, key: str, *, name: str = "", platform: str = "",
            username: str = "") -> Profile:
        """Fetch a profile, creating a fresh one on first sight.

        Row creation is atomic (INSERT OR IGNORE under the store lock)
        so two threads racing to create the same player can't clobber
        each other's subsequent writes with a stale xp=0 profile.

        When the key is a stable-ID key (``telegram:<numeric_id>``) and a
        display name is supplied, the sighting is recorded and EVERY
        legacy display-name-keyed profile ever sighted for that
        sender_id is folded into the ID key first — see
        :meth:`_merge_all_legacy_names`.  A rename (or the
        userbot/bot username split) can no longer orphan the older
        profiles.

        The display name is refreshed when the caller is authoritative:
        the userbot (``telegram``) is the name authority for the aliased
        Telegram endpoints, so its sightings always update the name (a
        rename takes effect); a ``telegram-bot`` sighting never
        overwrites a userbot-set name.  The Telegram ``username``
        follows the same authority rule and is stored for @mention
        lookup (gifting, PvP challenges).

        Soft-delete: a profile deleted via ``/game delete`` auto-restores
        when the player plays again within ``SOFT_DELETE_RESTORE_S``;
        after that window the row is purged and a fresh profile starts.
        """
        username = (username or "").strip().lstrip("@")[:32]
        with self._lock:
            # ID-keyed lookup: sweep every legacy name-keyed profile
            # ever sighted for this sender_id into the ID key (records
            # the current sighting when a name is supplied).  Runs on
            # every ID-keyed read so orphaned profiles are recovered on
            # any game interaction — not just XP/coin-granting ones.
            # The userbot-canonical ``telegram:<id>`` profile is always
            # the survivor; aliased ``telegram-bot`` sightings resolve
            # to it via Player.from_sender.
            self._merge_all_legacy_names(key, name, platform, username)
            row = None
            read_failed = False
            try:
                row = self.db.query_one(
                    "SELECT * FROM game_players WHERE player_key = ?", (key,)
                )
            except Exception as exc:  # noqa: BLE001
                # LOUD, never a debug-log swallow (2026-12-04): a
                # failed read used to return a fresh xp=0 profile
                # that the next write persisted over the real row.
                # The failure is recorded and the fabrication is
                # flagged, so no mutator can mistake it for a new
                # player.
                read_failed = True
                record_failure("players.get_read", exc)
                _log.warning("game_players read failed for %s: %s",
                             key, exc)
            if row is not None:
                prof = Profile.from_row(row)
                if prof.deleted_at:
                    if (time.time() - prof.deleted_at
                            <= SOFT_DELETE_RESTORE_S):
                        # Back within the restore window: resurrect.
                        self._clear_deleted(key)
                        prof.deleted_at = 0.0
                        _log.info("game profile %s restored from soft-delete",
                                  key)
                    else:
                        # Window expired: purge and start fresh below.
                        self._purge_profile(key)
                        _log.info("game profile %s purged after delete window",
                                  key)
                        row = None
            if row is not None:
                prof = Profile.from_row(row)
                if (name and name != prof.name
                        and not is_placeholder_name(name)
                        and _caller_sets_display_name(prof.platform,
                                                      platform)):
                    self._refresh_display(key, name, platform)
                    prof.name = name
                    if platform:
                        prof.platform = platform
                    prof.updated_at = time.time()
                if (username and username.lower() != (prof.username or "").lower()
                        and _caller_sets_username(platform, prof.username)):
                    self._refresh_username(key, username)
                    prof.username = username
                    prof.updated_at = time.time()
                return prof
            prof = Profile(key=key, name=name, platform=platform,
                           username=username)
            if key != AI_PLAYER and self.db is not None:
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "INSERT OR IGNORE INTO game_players (player_key, "
                            "platform, display, username, deleted_at, coins, "
                            "points, wins, losses, "
                            "draws, streak, best_streak, games_played, xp, "
                            "per_game, items, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                prof.key, prof.platform, prof.name,
                                prof.username, 0.0, prof.coins,
                                prof.points, prof.wins, prof.losses, prof.draws,
                                prof.streak, prof.best_streak, prof.games_played,
                                prof.xp, json.dumps(prof.per_game),
                                json.dumps(prof.items), prof.created_at,
                                prof.updated_at,
                            ),
                        )
                except Exception:  # noqa: BLE001
                    # The create did not land: the row's existence is
                    # unproven, so the fresh profile below carries
                    # the fabrication flag (see the read failure
                    # above) instead of reading as a new player.
                    read_failed = True
                    _log.debug("game_players create failed", exc_info=True)
                # Re-read: another thread may have created it first.
                try:
                    row = self.db.query_one(
                        "SELECT * FROM game_players WHERE player_key = ?", (key,)
                    )
                except Exception as exc:  # noqa: BLE001
                    record_failure("players.get_reread", exc)
                    read_failed = True
                    row = None
                if row is not None:
                    return Profile.from_row(row)
            prof._read_failed = read_failed
            return prof

    def get_for(self, player: "Player") -> Profile:
        """Fetch a profile for a Player object, passing through identity.

        Convenience wrapper around :meth:`get` that extracts key, name,
        platform, and username from the Player.  This ensures the
        username-based legacy merge in :meth:`_merge_all_legacy_names`
        actually runs — calling ``get(player.key)`` with just the key
        drops the username and the merge is silently skipped.
        """
        return self.get(
            player.key,
            name=getattr(player, "name", "") or "",
            platform=getattr(player, "platform", "") or "",
            username=getattr(player, "username", "") or "",
        )

    def set_display_name(self, key: str, name: str,
                         *, platform: str = "") -> Profile:
        """Explicitly rename a profile (e.g. the user changed their name).

        Unlike the guarded refresh inside :meth:`get`, this is
        authoritative — it always applies.  Prefer userbot-sourced
        names: a name set here from the ``telegram-bot`` endpoint will
        be overwritten again on the next userbot sighting.
        """
        name = (name or "").strip()[:40]
        with self._lock:
            prof = self.get(key)  # ensure the row exists; no name touch
            if not name or name == prof.name:
                return prof
            self._refresh_display(key, name, platform or prof.platform)
            prof.name = name
            if platform:
                prof.platform = platform
            prof.updated_at = time.time()
            return prof

    def _refresh_display(self, key: str, name: str, platform: str) -> None:
        """Targeted display/platform UPDATE. Caller must hold ``self._lock``."""
        if self.db is None:
            return
        try:
            with self.db.transaction():
                if platform:
                    self.db.execute(
                        "UPDATE game_players SET display = ?, platform = ?, "
                        "updated_at = ? WHERE player_key = ?",
                        (name, platform, time.time(), key),
                    )
                else:
                    self.db.execute(
                        "UPDATE game_players SET display = ?, "
                        "updated_at = ? WHERE player_key = ?",
                        (name, time.time(), key),
                    )
        except Exception:  # noqa: BLE001
            _log.debug("game_players display refresh failed", exc_info=True)

    def _refresh_username(self, key: str, username: str) -> None:
        """Targeted username UPDATE. Caller must hold ``self._lock``."""
        username = (username or "").strip().lstrip("@")[:32]
        if self.db is None or not username:
            return
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE game_players SET username = ?, updated_at = ? "
                    "WHERE player_key = ?",
                    (username, time.time(), key),
                )
        except Exception:  # noqa: BLE001
            _log.debug("game_players username refresh failed", exc_info=True)

    def find_by_username(self, username: str) -> Profile | None:
        """Find a live profile by Telegram username (no "@", any case).

        Usernames are unique per Telegram account, so unlike display
        names this is unambiguous.  Soft-deleted profiles are skipped.
        """
        label = (username or "").strip().lstrip("@").lower()
        if not label or self.db is None:
            return None
        try:
            row = self.db.query_one(
                "SELECT * FROM game_players WHERE lower(username) = ? "
                "AND COALESCE(deleted_at, 0) = 0 LIMIT 1",
                (label,),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("players.find_by_username", exc)
            return None
        return Profile.from_row(row) if row else None

    # ── soft delete ───────────────────────────────────────────────────
    # Deleting a profile marks it with a timestamp instead of dropping
    # the row.  Playing again within SOFT_DELETE_RESTORE_S resurrects
    # it untouched (see get()); after the window the row is purged and
    # a fresh profile starts from zero.

    def soft_delete(self, key: str) -> bool:
        """Mark a profile deleted. Returns False when no live row exists."""
        with self._lock:
            if self.db is None:
                return False
            try:
                cur = self.db.execute(
                    "UPDATE game_players SET deleted_at = ?, updated_at = ? "
                    "WHERE player_key = ? AND COALESCE(deleted_at, 0) = 0",
                    (time.time(), time.time(), key),
                )
                return cur.rowcount > 0
            except Exception:  # noqa: BLE001
                _log.debug("game_players soft_delete failed", exc_info=True)
                return False

    def _clear_deleted(self, key: str) -> None:
        """Resurrect a soft-deleted profile. Caller must hold the lock."""
        if self.db is None:
            return
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE game_players SET deleted_at = 0, updated_at = ? "
                    "WHERE player_key = ?",
                    (time.time(), key),
                )
        except Exception:  # noqa: BLE001
            _log.debug("game_players clear_deleted failed", exc_info=True)

    def _purge_profile(self, key: str) -> None:
        """Hard-delete a profile and its per-player rows.

        Only called after the soft-delete restore window expired.
        Caller must hold the lock.
        """
        if self.db is None:
            return
        try:
            tables = [str(r["name"]) for r in (
                self.db.query(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")
                or [])]
        except Exception as exc:  # noqa: BLE001
            record_failure("players.purge_tables", exc)
            return
        try:
            with self.db.transaction():
                for t in ("game_players", "game_gear", "game_skills",
                          "game_attributes", "game_titles", "game_stats",
                          "game_wallet"):
                    if t in tables:
                        try:
                            self.db.execute(
                                f"DELETE FROM {t} WHERE player_key = ?", (key,))
                        except Exception:  # noqa: BLE001
                            _log.debug("purge %s failed for %s", t, key,
                                       exc_info=True)
        except Exception:  # noqa: BLE001
            _log.debug("game_players purge failed", exc_info=True)

    def fold_alias_key(self, id_key: str, alias_key: str) -> None:
        """Fold a same-human alias-keyed profile into the ID key.

        WhatsApp addresses one person by phone JID and by LID;
        profiles minted under the LID form before the resolution
        fold existed (register #29) are the same human's record,
        not a second player.  The merge is the nothing-dropped
        legacy merge (sums, maxes, unions) — after it, the alias
        row is gone and the ID key holds everything.  No-op when
        either key is empty, the keys match, or no alias row
        exists.  Best-effort: never raises.
        """
        if not id_key or not alias_key or id_key == alias_key \
                or self.db is None:
            return
        with self._lock:
            self._merge_one_legacy_key(id_key, alias_key)

    # ── stable-ID identity: sighting registry ──────────────────────────
    # One human can be sighted under several display names (userbot
    # reports "Mary", the BotFather bot reports "chfjdhx", and renames
    # happen).  Every (platform, sender_id, name) sighting is recorded
    # so the lazy legacy-name merge can fold ALL of one human's
    # name-keyed profiles into their ID key — not just the row matching
    # the current display name.  Without this, a rename orphans the
    # older profiles (they stay in the DB, invisible to ID-keyed
    # lookups — exactly the "lost level 24" incident).

    def _record_identity_sighting(self, canon: str, sender_id: str,
                                  name: str) -> None:
        """Remember that ``sender_id`` was sighted as ``name``.

        Best-effort: never raises.  No-op when the sightings table
        doesn't exist yet (pre-migration-77 DBs degrade to the
        single-name merge).
        """
        name = (name or "").strip()
        if not name or self.db is None:
            return
        try:
            self.db.execute(
                "INSERT OR REPLACE INTO game_identity_names "
                "(platform, sender_id, name, last_seen) VALUES (?, ?, ?, ?)",
                (canon, sender_id, name, time.time()))
        except Exception:  # noqa: BLE001
            _log.debug("identity sighting record failed", exc_info=True)

    def _known_names(self, canon: str, sender_id: str) -> list[str]:
        """Every display name ever sighted for one sender_id."""
        if self.db is None:
            return []
        try:
            rows = self.db.query(
                "SELECT name FROM game_identity_names "
                "WHERE platform = ? AND sender_id = ?",
                (canon, sender_id)) or []
            return [str(r["name"]) for r in rows
                    if str(r["name"]).strip()]
        except Exception as exc:  # noqa: BLE001
            record_failure("players.known_names", exc)
            return []

    def _legacy_candidate_keys(self, canon: str, name: str) -> list[str]:
        """Legacy name-keyed candidates for one display name.

        The canonical-platform key plus every aliased platform's key —
        a DB that missed migration 76 may still hold
        ``telegram-bot:<name>`` rows.
        """
        keys = [f"{canon}:{name}"]
        for alias, target in GAME_IDENTITY_ALIASES.items():
            if target == canon and alias != canon:
                keys.append(f"{alias}:{name}")
        return keys

    def _merge_all_legacy_names(self, id_key: str, name: str,
                                platform: str, username: str = "") -> None:
        """Fold EVERY legacy name-keyed profile for one human into the ID key.

        Records the current sighting, then merges the legacy rows for
        ALL names ever sighted for this sender_id — not just the
        current display name.  Only names sighted with THIS sender_id
        are merged, so another player's ``telegram:Bob`` is never
        touched.  Caller must hold ``self._lock``.

        Also merges legacy profiles by username match: if the caller
        supplies a Telegram username, any legacy name-keyed profile
        whose stored username matches (case-insensitive) is folded in.
        This catches profiles created via the name-fallback path before
        sightings existed (e.g. ``telegram:chfjdhx`` for a user whose
        ID key is ``telegram:7541672134``).
        """
        if self.db is None:
            return
        name = (name or "").strip()
        username = (username or "").strip().lstrip("@").lower()
        if is_placeholder_name(name):
            # Synthetic label, not a real sighting — don't record it and
            # don't try to merge a nonexistent `telegram:user_<id>` legacy
            # row on every read.
            name = ""
        plat_part, _, sender_part = (id_key or "").partition(":")
        if not sender_part.isdigit():
            return  # not an ID key — nothing to merge into
        canon = GAME_IDENTITY_ALIASES.get(plat_part.strip().lower(),
                                          plat_part.strip())
        if name:
            self._record_identity_sighting(canon, sender_part, name)
        names = {name} if name else set()
        names.update(self._known_names(canon, sender_part))
        for n in sorted(names):
            if not n:
                continue
            for legacy_key in self._legacy_candidate_keys(canon, n):
                if legacy_key == id_key:
                    continue
                self._merge_one_legacy_key(id_key, legacy_key)
        # Username-based merge: catch legacy profiles that share this
        # human's Telegram username but were never sighted under the ID
        # key (created via name-fallback before sightings existed).
        if username:
            try:
                rows = self.db.query(
                    "SELECT player_key FROM game_players "
                    "WHERE lower(username) = ? "
                    "AND COALESCE(deleted_at, 0) = 0",
                    (username,),
                ) or []
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_username_rows", exc)
                rows = []
            # ALSO match by key: legacy profiles created before username
            # tracking have NULL/empty username columns, but their key's
            # name part IS the username (e.g. telegram:chfjdhx for a user
            # whose username is chfjdhx). Check candidate keys across all
            # aliased platforms, case-insensitively.
            try:
                key_rows = self.db.query(
                    "SELECT player_key FROM game_players "
                    "WHERE COALESCE(deleted_at, 0) = 0",
                ) or []
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_key_rows", exc)
                key_rows = []
            seen_keys = set()
            for r in rows:
                try:
                    seen_keys.add(str(r["player_key"]))
                except Exception as exc:  # noqa: BLE001
                    record_failure("players.merge_seen_key", exc)
            for r in key_rows:
                try:
                    k = str(r["player_key"])
                except Exception as exc:  # noqa: BLE001
                    record_failure("players.merge_key_cast", exc)
                    continue
                if k in seen_keys:
                    continue
                k_plat, _, k_name = k.partition(":")
                k_canon = GAME_IDENTITY_ALIASES.get(k_plat.strip().lower(),
                                                    k_plat.strip())
                # Key matches if canonical platform matches and the name
                # part equals the username (case-insensitive).
                if k_canon == canon and k_name.strip().lower() == username:
                    seen_keys.add(k)
                    rows.append(r)
            for r in rows:
                try:
                    legacy_key = str(r["player_key"])
                except Exception as exc:  # noqa: BLE001
                    record_failure("players.merge_legacy_key_cast", exc)
                    continue
                if legacy_key == id_key:
                    continue
                # Only merge name-keyed legacy profiles, never another
                # ID-keyed profile (that would be a different human).
                _, _, legacy_sender = legacy_key.partition(":")
                if legacy_sender.isdigit():
                    continue
                self._merge_one_legacy_key(id_key, legacy_key)

    def merge_legacy_names(self, id_key: str,
                           names: list[str]) -> dict[str, Any]:
        """Fold named legacy profiles into an ID key (recovery entry point).

        Used by ``scripts/game_recover.py`` on the phone.  Names are
        matched with a contains/``LIKE`` sweep (not exact match), so
        ``--name "Vrede peace"`` finds
        ``telegram:Vrede peace 🥷🟫🖤`` even when the emoji can't be
        retyped.  Safe to call any time — already-merged names are
        cheap no-ops.  Returns
        ``{"id_key": ..., "merged": [legacy keys actually folded]}``.
        """
        merged: list[str] = []
        with self._lock:
            plat_part, _, sender_part = (id_key or "").partition(":")
            canon = GAME_IDENTITY_ALIASES.get(plat_part.strip().lower(),
                                              plat_part.strip())
            platforms = [canon]
            for alias, target in GAME_IDENTITY_ALIASES.items():
                if target == canon and alias != canon:
                    platforms.append(alias)
            for n in names or []:
                n = (n or "").strip()
                if not n:
                    continue
                if sender_part.isdigit():
                    self._record_identity_sighting(canon, sender_part, n)
                for legacy_key in self._resolve_legacy_keys(platforms, n):
                    if legacy_key == id_key or legacy_key in merged:
                        continue
                    try:
                        row = self.db.query_one(
                            "SELECT 1 FROM game_players "
                            "WHERE player_key = ?", (legacy_key,))
                    except Exception as exc:  # noqa: BLE001
                        record_failure("players.merge_existence", exc)
                        row = None
                    if row is not None:
                        self._merge_one_legacy_key(id_key, legacy_key)
                        merged.append(legacy_key)
        return {"id_key": id_key, "merged": merged}

    def _resolve_legacy_keys(self, platforms: list[str],
                             name: str) -> list[str]:
        """Legacy keys matching one display name, exact-first then LIKE.

        Exact candidates come first so a real ``telegram:Mary`` row is
        preferred; the ``LIKE`` sweep then catches names with emoji or
        suffixes (``telegram:Vrede peace 🥷🟫🖤`` from ``--name
        "Vrede peace"``).  Names are matched against the name part of
        the key only — an ID-style name can never fold a stranger's
        numeric-keyed row.
        """
        if self.db is None:
            return []
        keys: list[str] = []
        for p in platforms:
            keys.append(f"{p}:{name}")
        # LIKE sweep for emoji/suffix variants; escape wildcards.
        esc = (name.replace("\\", "\\\\")
                   .replace("%", "\\%")
                   .replace("_", "\\_"))
        try:
            for p in platforms:
                rows = self.db.query(
                    "SELECT player_key FROM game_players "
                    "WHERE player_key LIKE ? ESCAPE '\\'",
                    (f"{p}:{esc}%",)) or []
                for r in rows:
                    k = r["player_key"]
                    if k not in keys:
                        keys.append(k)
        except Exception as exc:  # noqa: BLE001
            record_failure("players.resolve_legacy_keys", exc)
        return keys

    def _merge_legacy_name_key(self, id_key: str, name: str,
                               platform: str) -> None:
        """Fold the legacy display-name-keyed profile(s) for one name.

        Before stable ``sender_id`` keys, profiles were keyed by display
        name (``telegram:Mary``), so one human could own several profiles
        — ``telegram:Mary`` (userbot sighting) vs ``telegram:chfjdhx``
        (BotFather sighting).  This folds the legacy row(s) for a single
        display name into the ID key; :meth:`_merge_all_legacy_names`
        sweeps every name ever sighted for the sender.  Nothing is
        dropped:

        - xp: keep the HIGHER (same human — don't double-count levels)
        - coins/points/wins/losses/draws/games_played: summed
        - streak: larger absolute value wins; best_streak: max
        - per_game/items JSON ledgers: union, ID side wins conflicts
        - gear: renamed (instance ids are globally unique, no clashes)
        - skills: union by slug
        - attributes: spent attributes keep the max per column;
          ``unspent`` is re-derived from the merged
          ``level_applied`` minus what was spent (M-3) — never
          max() per column, which could mark levels applied whose
          points were never granted
        - titles: union by title_id, preserving an active title
        - game_stats: summed counters, max best_score

        Caller must hold ``self._lock``.  No-op when the key isn't an
        ID key, when no legacy row exists, or when the DB is down.
        After the merge the legacy row is gone, so repeat calls are a
        single cheap SELECT.
        """
        if self.db is None:
            return
        name = (name or "").strip()
        if not name:
            return
        plat_part, _, sender_part = (id_key or "").partition(":")
        if not sender_part.isdigit():
            return  # not an ID key — nothing to merge into
        canon = GAME_IDENTITY_ALIASES.get(plat_part.strip().lower(),
                                          plat_part.strip())
        legacy_key = f"{canon}:{name}"
        if legacy_key == id_key:
            return
        for legacy_key in self._legacy_candidate_keys(canon, name):
            if legacy_key != id_key:
                self._merge_one_legacy_key(id_key, legacy_key)

    def _merge_one_legacy_key(self, id_key: str, legacy_key: str) -> None:
        """Fold a single legacy name-keyed profile row into an ID key.

        Merge rules — nothing is dropped:

        - xp: keep the HIGHER (same human — don't double-count levels)
        - coins/points/wins/losses/draws/games_played: summed
        - streak: larger absolute value wins; best_streak: max
        - per_game/items JSON ledgers: union, ID side wins conflicts
        - gear: renamed (instance ids are globally unique, no clashes)
        - skills: union by slug
        - attributes: spent attributes keep the max per column;
          ``unspent`` is re-derived from the merged
          ``level_applied`` minus what was spent (M-3)
        - titles: union by title_id, preserving an active title
        - game_stats: summed counters, max best_score

        Caller must hold ``self._lock``.  No-op when the legacy row
        doesn't exist or the DB is down.  After the merge the legacy
        row is gone, so repeat calls are a single cheap SELECT.
        """

        def _q1(sql: str, args: tuple = ()) -> Any:
            try:
                return self.db.query_one(sql, args)
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_q1", exc)
                return None

        def _qall(sql: str, args: tuple = ()) -> list:
            try:
                return self.db.query(sql, args) or []
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_qall", exc)
                return []

        def _cols(table: str) -> list[str]:
            try:
                rows = self.db.query(f"PRAGMA table_info({table})") or []
                return [str(r["name"]) for r in rows]
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_cols", exc)
                return []

        def _tables() -> set[str]:
            try:
                rows = self.db.query(
                    "SELECT name FROM sqlite_master WHERE type = 'table'") or []
                return {str(r["name"]) for r in rows}
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_tables", exc)
                return set()

        have = _tables()
        if "game_players" not in have:
            return
        legacy_row = _q1("SELECT * FROM game_players WHERE player_key = ?",
                         (legacy_key,))
        if legacy_row is None:
            return

        player_cols = _cols("game_players")
        col_list = player_cols or []
        if isinstance(legacy_row, dict):
            leg = dict(legacy_row)
        else:
            leg = dict(zip(col_list, legacy_row)) if col_list else {}
        if not leg:
            return

        # Ensure the ID-keyed row exists before merging into it.
        id_row = _q1("SELECT * FROM game_players WHERE player_key = ?",
                     (id_key,))
        if id_row is None:
            # Fresh ID key, legacy exists: rename the legacy row outright
            # across every per-player table — nothing to combine.
            try:
                with self.db.transaction():
                    for t in ("game_players", "game_gear", "game_skills",
                              "game_attributes", "game_titles", "game_stats"):
                        if t in have:
                            self.db.execute(
                                f"UPDATE {t} SET player_key = ? "
                                "WHERE player_key = ?",
                                (id_key, legacy_key))
            except Exception:  # noqa: BLE001
                _log.debug("id-identity merge: legacy rename failed",
                           exc_info=True)
            return
        if isinstance(id_row, dict):
            cur = dict(id_row)
        else:
            cur = dict(zip(col_list, id_row)) if col_list else {}

        def _num(d: dict, k: str) -> int:
            try:
                return int(d.get(k, 0) or 0)
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_num", exc)
                return 0

        def _fnum(d: dict, k: str) -> float:
            try:
                return float(d.get(k, 0) or 0)
            except Exception as exc:  # noqa: BLE001
                record_failure("players.merge_fnum", exc)
                return 0.0

        def _jmerge(k: str) -> str:
            def _load(d: dict) -> dict:
                try:
                    v = json.loads(d.get(k) or "{}")
                    return v if isinstance(v, dict) else {}
                except Exception as exc:  # noqa: BLE001
                    record_failure("players.merge_jload", exc)
                    return {}
            merged = _load(leg)
            merged.update(_load(cur))  # ID side wins conflicts
            return json.dumps(merged)

        a_streak, c_streak = _num(leg, "streak"), _num(cur, "streak")
        streak = a_streak if abs(a_streak) > abs(c_streak) else c_streak
        sets: dict[str, Any] = {
            "xp": max(_num(leg, "xp"), _num(cur, "xp")),
            "coins": _num(leg, "coins") + _num(cur, "coins"),
            "points": _num(leg, "points") + _num(cur, "points"),
            "wins": _num(leg, "wins") + _num(cur, "wins"),
            "losses": _num(leg, "losses") + _num(cur, "losses"),
            "draws": _num(leg, "draws") + _num(cur, "draws"),
            "games_played": _num(leg, "games_played") + _num(cur, "games_played"),
            "streak": streak,
            "best_streak": max(_num(leg, "best_streak"),
                               _num(cur, "best_streak")),
            # The ID row's display was just set from the authoritative
            # sighting; keep it, fall back to the legacy name.
            "display": cur.get("display") or leg.get("display") or "",
            "created_at": min(_fnum(leg, "created_at"),
                              _fnum(cur, "created_at")),
            "updated_at": max(_fnum(leg, "updated_at"),
                              _fnum(cur, "updated_at")),
            "per_game": _jmerge("per_game"),
            "items": _jmerge("items"),
        }
        # Only write columns that actually exist.
        pcols = set(col_list)
        sets = {k: v for k, v in sets.items() if k in pcols}
        try:
            with self.db.transaction():
                if sets:
                    set_sql = ", ".join(f"{k} = ?" for k in sets)
                    self.db.execute(
                        f"UPDATE game_players SET {set_sql} "
                        "WHERE player_key = ?",
                        (*sets.values(), id_key))
                self.db.execute(
                    "DELETE FROM game_players WHERE player_key = ?",
                    (legacy_key,))
        except Exception:  # noqa: BLE001
            _log.debug("id-identity merge: game_players merge failed",
                       exc_info=True)
            return

        def _rename(table: str) -> None:
            if table in have:
                try:
                    self.db.execute(
                        f"UPDATE {table} SET player_key = ? "
                        "WHERE player_key = ?",
                        (id_key, legacy_key))
                except Exception:  # noqa: BLE001
                    _log.debug("id-identity merge: rename %s failed", table,
                               exc_info=True)

        # Gear: instance ids are globally unique — plain rename.
        _rename("game_gear")

        # Skills: drop legacy dupes by slug, then rename.
        if "game_skills" in have:
            try:
                with self.db.transaction():
                    canon_slugs = {str(r["slug"]) for r in _qall(
                        "SELECT slug FROM game_skills WHERE player_key = ?",
                        (id_key,))}
                    for r in _qall(
                            "SELECT slug FROM game_skills WHERE player_key = ?",
                            (legacy_key,)):
                        slug = str(r["slug"])
                        if slug in canon_slugs:
                            self.db.execute(
                                "DELETE FROM game_skills WHERE player_key = ? "
                                "AND slug = ?", (legacy_key, slug))
                    self.db.execute(
                        "UPDATE game_skills SET player_key = ? "
                        "WHERE player_key = ?", (id_key, legacy_key))
            except Exception:  # noqa: BLE001
                _log.debug("id-identity merge: game_skills merge failed",
                           exc_info=True)

        # Attributes: UNIQUE(player_key) — merge by level range (M-3).
        # Spent attributes keep the max per column (real points, never
        # double-counted), but ``unspent`` is RE-DERIVED from the merged
        # level_applied minus what was spent — never max() per column.
        # The old max() merge could pair one row's high level_applied
        # with the other row's low unspent, marking levels applied
        # whose points were never granted. Total points ever granted
        # for a level_applied of N is (N-1) * POINTS_PER_LEVEL; what
        # was not spent is still unspent, the rest is gone.
        if "game_attributes" in have:
            try:
                with self.db.transaction():
                    lr = _q1("SELECT strength, stamina, mana, intelligence, "
                             "unspent, level_applied FROM game_attributes "
                             "WHERE player_key = ?", (legacy_key,))
                    cr = _q1("SELECT strength, stamina, mana, intelligence, "
                             "unspent, level_applied FROM game_attributes "
                             "WHERE player_key = ?", (id_key,))
                    if lr and cr:
                        from .stats import POINTS_PER_LEVEL
                        attr_cols = ("strength", "stamina", "mana",
                                     "intelligence")
                        merged_attrs = [
                            max(int(lr.get(c, 0) or 0),
                                int(cr.get(c, 0) or 0)) for c in attr_cols]
                        merged_level = max(
                            int(lr.get("level_applied", 1) or 1),
                            int(cr.get("level_applied", 1) or 1))
                        earned = max(
                            0, (merged_level - 1) * POINTS_PER_LEVEL)
                        merged_unspent = max(
                            0, earned - sum(merged_attrs))
                        merged = [*merged_attrs, merged_unspent,
                                  merged_level]
                        self.db.execute(
                            "UPDATE game_attributes SET strength = ?, "
                            "stamina = ?, mana = ?, intelligence = ?, "
                            "unspent = ?, level_applied = ? "
                            "WHERE player_key = ?", (*merged, id_key))
                        self.db.execute(
                            "DELETE FROM game_attributes WHERE player_key = ?",
                            (legacy_key,))
                    else:
                        self.db.execute(
                            "UPDATE game_attributes SET player_key = ? "
                            "WHERE player_key = ?", (id_key, legacy_key))
            except Exception:  # noqa: BLE001
                _log.debug("id-identity merge: game_attributes failed",
                           exc_info=True)

        # Titles: UNIQUE(player_key, title_id) — dedupe, rename, keep active.
        if "game_titles" in have:
            try:
                with self.db.transaction():
                    id_titles = {str(r["title_id"]) for r in _qall(
                        "SELECT title_id FROM game_titles WHERE player_key = ?",
                        (id_key,))}
                    legacy_active = [str(r["title_id"]) for r in _qall(
                        "SELECT title_id FROM game_titles WHERE player_key = ? "
                        "AND active = 1", (legacy_key,))]
                    id_has_active = bool(_q1(
                        "SELECT 1 FROM game_titles WHERE player_key = ? "
                        "AND active = 1", (id_key,)))
                    for r in _qall(
                            "SELECT title_id FROM game_titles WHERE player_key = ?",
                            (legacy_key,)):
                        tid = str(r["title_id"])
                        if tid in id_titles:
                            self.db.execute(
                                "DELETE FROM game_titles WHERE player_key = ? "
                                "AND title_id = ?", (legacy_key, tid))
                    self.db.execute(
                        "UPDATE game_titles SET player_key = ? "
                        "WHERE player_key = ?", (id_key, legacy_key))
                    if legacy_active and not id_has_active:
                        self.db.execute(
                            "UPDATE game_titles SET active = 1 "
                            "WHERE player_key = ? AND title_id = ?",
                            (id_key, legacy_active[0]))
                        self.db.execute(
                            "UPDATE game_titles SET active = 0 "
                            "WHERE player_key = ? AND title_id != ?",
                            (id_key, legacy_active[0]))
            except Exception:  # noqa: BLE001
                _log.debug("id-identity merge: game_titles merge failed",
                           exc_info=True)

        # Per-game stats: PK(player_key, game_name) — sum, max best.
        if "game_stats" in have:
            try:
                with self.db.transaction():
                    for row in _qall(
                            "SELECT game_name, games_played, games_won, "
                            "total_score, best_score, total_time, created_at "
                            "FROM game_stats WHERE player_key = ?",
                            (legacy_key,)):
                        gname = str(row["game_name"])
                        cr2 = _q1(
                            "SELECT games_played, games_won, total_score, "
                            "best_score, total_time, created_at "
                            "FROM game_stats WHERE player_key = ? AND "
                            "game_name = ?", (id_key, gname))
                        if cr2:
                            self.db.execute(
                                "UPDATE game_stats SET games_played = ?, "
                                "games_won = ?, total_score = ?, "
                                "best_score = ?, total_time = ?, "
                                "created_at = ? "
                                "WHERE player_key = ? AND game_name = ?",
                                (int(row["games_played"] or 0)
                                 + int(cr2["games_played"] or 0),
                                 int(row["games_won"] or 0)
                                 + int(cr2["games_won"] or 0),
                                 int(row["total_score"] or 0)
                                 + int(cr2["total_score"] or 0),
                                 max(int(row["best_score"] or 0),
                                     int(cr2["best_score"] or 0)),
                                 float(row["total_time"] or 0)
                                 + float(cr2["total_time"] or 0),
                                 min(float(row["created_at"] or 0),
                                     float(cr2["created_at"] or 0)),
                                 id_key, gname))
                            self.db.execute(
                                "DELETE FROM game_stats WHERE player_key = ? "
                                "AND game_name = ?", (legacy_key, gname))
                    self.db.execute(
                        "UPDATE game_stats SET player_key = ? "
                        "WHERE player_key = ?", (id_key, legacy_key))
            except Exception:  # noqa: BLE001
                _log.debug("id-identity merge: game_stats merge failed",
                           exc_info=True)

        _log.info("id-identity merge: folded %s into %s", legacy_key, id_key)

    def all(self, limit: int = 500) -> list[Profile]:
        try:
            rows = self.db.query(
                "SELECT * FROM game_players "
                "WHERE COALESCE(deleted_at, 0) = 0 "
                "ORDER BY points DESC LIMIT ?",
                (limit,),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("players.all_rows", exc)
            return []
        return [Profile.from_row(r) for r in rows]

    # ── writes ───────────────────────────────────────────────────────────────
    def add_xp(self, player_key: str, amount: int,
               *, defer: bool = True) -> int | None:
        """Atomically add XP. Returns the new XP total.

        Returns ``None`` — never ``0`` — when the write was deferred
        to the background retry, or the re-read after a landed write
        failed (CR-1): ``0`` is a valid-looking XP total
        (``level_for_xp(0) == 1``) and callers used it to conclude no
        level was crossed, permanently losing the level-up event even
        though the XP itself landed later. ``None`` means "unknown,
        derive the crossing from the expected total instead".

        Single UPDATE — two concurrent awards can't lose one.  Creates
        the row first if the player is new.

        ``defer`` (default True) keeps the long-standing behaviour:
        a write that cannot land now is retried in the background.
        A caller that settles inside a transaction — the engine's
        settle (slice 190) — passes ``defer=False``: the increment
        is relative, so a background replay PLUS the retry's own
        inline award applies the XP twice (24 instead of 12). With
        ``defer=False`` the failure raises instead, and the
        settle's abort-and-retry awards the XP exactly once.
        """
        amount = max(0, int(amount))
        with self._lock:
            self.get(player_key)  # ensure the row exists
            if not self._add_xp_once(player_key, amount):
                if not defer:
                    # Exactly-once-or-loud (slice 190): the XP did
                    # not land and no replay was queued — the caller
                    # retries the whole settle instead of letting a
                    # background replay double-award the XP.
                    raise StorageError(
                        "game_players add_xp did not land for "
                        f"{player_key}: refusing to defer a "
                        "no-defer XP award")
                # the writer is held: the XP lands in the
                # background instead of holding the reply for
                # the full lock timeout (and being silently lost
                # after it, as before). A single UPDATE in one
                # transaction is atomic, so a retry after a
                # rollback applies it exactly once.
                self._retry_write_later(
                    "game_players add_xp",
                    lambda: self._add_xp_once(player_key, amount))
                return None
            try:
                row = self.db.query_one(
                    "SELECT xp FROM game_players WHERE player_key = ?",
                    (player_key,),
                )
                return int(row["xp"]) if row else None
            except Exception as exc:  # noqa: BLE001
                record_failure("players.add_xp", exc)
                return None

    def _add_xp_once(self, player_key: str, amount: int) -> bool:
        """One bounded attempt at the XP increment. Returns whether
        it landed. Caller must hold ``self._lock``."""
        if self.db is None:
            return True
        try:
            _wt = getattr(self.db, "write_timeout", None)
            _ctx = _wt(_WRITE_TIMEOUT_S) \
                if callable(_wt) else _nullcontext()
            with _ctx, self.db.transaction():
                # Upsert, not a bare UPDATE: a new player whose row
                # was never created (the ensure-row in add_xp could
                # not land while the writer was held) must still
                # receive the XP — a bare UPDATE would match zero
                # rows and report success with the XP silently lost.
                # On conflict only xp/updated_at move; every other
                # column keeps the stored value.
                self.db.execute(
                    "INSERT INTO game_players (player_key, platform, "
                    "display, username, deleted_at, coins, points, "
                    "wins, losses, draws, streak, best_streak, "
                    "games_played, xp, per_game, items, created_at, "
                    "updated_at) VALUES (?, '', '', '', 0.0, 0, 0, 0, "
                    "0, 0, 0, 0, 0, ?, '{}', '{}', ?, ?) "
                    "ON CONFLICT(player_key) DO UPDATE SET "
                    "xp = game_players.xp + excluded.xp, "
                    "updated_at = excluded.updated_at",
                    (player_key, amount, time.time(), time.time()),
                )
            return True
        except Exception:  # noqa: BLE001
            _log.debug("game_players add_xp failed", exc_info=True)
            return False

    @staticmethod
    def _apply_outcome(prof: Profile, *, won: bool | None,
                       game: str, points: int = 0, coins: int = 0,
                       score: int = 0) -> None:
        """Apply one finished game's delta onto a profile (pure
        mutation — the caller owns the read and the write, so the
        same delta can be replayed onto a freshly re-read row)."""
        prof.games_played += 1
        prof.points += max(0, points)
        prof.coins = max(0, prof.coins + coins)
        stats = prof.per_game.setdefault(
            game, {"played": 0, "wins": 0, "points": 0, "best": 0}
        )
        stats["played"] = int(stats.get("played") or 0) + 1
        stats["points"] = int(stats.get("points") or 0) + max(0, points)
        stats["best"] = max(int(stats.get("best") or 0), score)
        if won is True:
            prof.wins += 1
            stats["wins"] = int(stats.get("wins") or 0) + 1
            prof.streak = prof.streak + 1 if prof.streak > 0 else 1
            prof.best_streak = max(prof.best_streak, prof.streak)
        elif won is False:
            prof.losses += 1
            prof.streak = prof.streak - 1 if prof.streak < 0 else -1
        else:
            prof.draws += 1
        prof.updated_at = time.time()

    def _replay_outcome(self, player: Player, *, won: bool | None,
                        game: str, points: int = 0, coins: int = 0,
                        score: int = 0) -> bool:
        """One attempt at landing a deferred outcome: re-read the row
        fresh under the lock and apply the delta onto the REAL row.
        Returns whether it landed. Caller: the retry loop (which
        re-takes the lock per attempt). A read that still fails
        returns False so the loop tries again — the credit is never
        landed on a fabrication."""
        prof = self.get(player.key, name=player.name,
                        platform=player.platform,
                        username=getattr(player, "username", ""))
        if prof._read_failed:
            return False
        self._apply_outcome(prof, won=won, game=game, points=points,
                            coins=coins, score=score)
        return self._write_once(prof)

    def record_outcome(self, player: Player, *, won: bool | None,
                       game: str, points: int = 0, coins: int = 0,
                       score: int = 0, defer: bool = True) -> Profile:
        """Update one player's ledger after a finished game.

        ``won=None`` is a draw / participation-only outcome.  Streaks and
        best-streaks are maintained here so no game can forget to.

        ``defer`` (default True) keeps the long-standing behaviour:
        a failed read or write is replayed on a background thread.
        A caller that settles inside a transaction — the engine's
        settle (slice 190) — passes ``defer=False``: a deferred
        outcome write captures the profile as the failed attempt
        saw it, which already includes that attempt's (rolled-back)
        wager credit, and the background replay persists the
        snapshot absolutely with no wallet row — resurrecting the
        rolled-back credit, so the retry's credit pays it a second
        time (110 instead of 100), and the outcome/XP land twice
        as well.  With ``defer=False`` the failure is loud instead,
        and the settle's abort-and-retry re-applies the outcome
        exactly once.
        """
        with self._lock:
            prof = self.get(player.key, name=player.name,
                            platform=player.platform,
                            username=getattr(player, "username", ""))
            if prof._read_failed:
                if not defer:
                    # Exactly-once-or-loud (slice 190): the read
                    # failed, so nothing was written and no replay
                    # was queued — the caller retries the whole
                    # settle instead of letting a background replay
                    # double-apply the outcome.
                    raise StorageError(
                        "game_players read failed for "
                        f"{player.key}: refusing to defer a "
                        "no-defer outcome")
                # The read failed: this profile is a fabrication, and
                # persisting it would zero the real row (2026-12-04:
                # a level-27 profile came back level 1 this way).
                # Never write it — replay the delta onto the real row
                # in the background once the writer frees.
                self._retry_write_later(
                    "game_players record_outcome",
                    lambda: self._replay_outcome(
                        player, won=won, game=game, points=points,
                        coins=coins, score=score))
                _log.warning(
                    "game outcome for %s deferred: profile read "
                    "failed; the delta replays onto the real row",
                    player.key)
                return prof
            self._apply_outcome(prof, won=won, game=game, points=points,
                                coins=coins, score=score)
            self._write(prof, defer=defer)
            return prof

    def _gift_ref_seen(self, player_key: str, reason: str) -> bool:
        """True when this gift movement already landed in the wallet
        ledger. Caller must hold ``self._lock``.

        Gift movements carry refs of the form ``gift:<verb>:<gift id>``
        (out / in / refund; the credit ref appends the giver's name as
        a display suffix). The (verb, gift id) pair is the idempotency
        key: gift ids are unique ULIDs (collision-safe), and matching
        on the pair — not the full reason — keeps the key stable even
        if the display suffix differs. A failed check is traced and
        reads as not-seen: within the process the profile under the
        lock is the live truth, and the durable check is what closes
        the cross-restart re-confirm window when the db is healthy.
        """
        parts = reason.split(":")
        if len(parts) < 3 or parts[0] != "gift" \
                or parts[1] not in ("out", "in", "refund") or not parts[2]:
            return False
        if self.db is None:
            return False
        key = f"gift:{parts[1]}:{parts[2]}"
        try:
            # Exact match, or the key followed by ':' (the credit
            # ref's display suffix). substr, not LIKE: the gift id
            # itself contains '_', a LIKE single-char wildcard.
            row = self.db.query_one(
                "SELECT 1 FROM game_wallet WHERE player_key = ? "
                "AND (reason = ? OR substr(reason, 1, ?) = ?) LIMIT 1",
                (player_key, key, len(key) + 1, key + ":"))
        except Exception:  # noqa: BLE001
            _log.debug("game_wallet gift-ref check failed",
                       exc_info=True)
            return False
        return row is not None

    def _replay_add_coins(self, player: Player, amount: int,
                          reason: str = "") -> bool:
        """One attempt at landing a deferred coin credit: re-read the
        row fresh and apply the credit onto the REAL balance. The
        gift-ref check re-runs here, so a replay after a restart can
        never double-send a gift that already landed."""
        prof = self.get(player.key, name=player.name,
                        platform=player.platform,
                        username=getattr(player, "username", ""))
        if prof._read_failed:
            return False
        if reason.startswith("gift:") \
                and self._gift_ref_seen(player.key, reason):
            return True
        prof.coins = max(0, prof.coins + amount)
        prof.updated_at = time.time()
        return self._write_once(
            prof, ledger=[(amount, reason)] if reason else [])

    def add_coins(self, player: Player, amount: int, reason: str = "",
                  *, defer: bool = True) -> int:
        """Credit ``amount`` coins to ``player``.

        ``defer`` (default True) keeps the long-standing behaviour:
        a credit whose profile read failed is replayed on a
        background thread and the call returns as if it landed.
        A caller that settles money inside a transaction — the
        wager purse (slice 190) — passes ``defer=False``: a wager
        credit must land in the caller's transaction or raise, never
        drift to a background thread.  A deferred wager credit
        lands AFTER the settle commits, so the settle's own
        assertions (and the player) see the money missing — and
        when the settle's later ``record_outcome`` write lands
        first, the replay's staleness guard drops the credit
        entirely, so the money never arrives at all.  With
        ``defer=False`` the failure is loud instead, and the
        engine's settle-abort retry re-pays exactly once.
        """
        with self._lock:
            prof = self.get(player.key, name=player.name,
                            platform=player.platform,
                            username=getattr(player, "username", ""))
            if reason.startswith("gift:") \
                    and self._gift_ref_seen(player.key, reason):
                # Idempotent replay (gift-ref design follow-up): this
                # credit already landed — moving the coins again would
                # double-send. Return the balance as it stands.
                return prof.coins
            if prof._read_failed:
                if not defer:
                    # Exactly-once-or-loud (slice 190): the read
                    # failed, so nothing was written and no replay
                    # was queued — the caller retries the whole
                    # credit instead of finding out later that the
                    # money never landed.
                    raise StorageError(
                        "game_players read failed for "
                        f"{player.key}: refusing to defer a "
                        "no-defer coin credit")
                # Fabrication: crediting it would zero the real
                # balance (same shape as the 2026-12-04 clobber).
                # Replay the credit onto the real row instead.
                self._retry_write_later(
                    "game_players add_coins",
                    lambda: self._replay_add_coins(player, amount,
                                                    reason))
                _log.warning(
                    "coin credit for %s deferred: profile read "
                    "failed; the credit replays onto the real row",
                    player.key)
                return prof.coins
            prof.coins = max(0, prof.coins + amount)
            prof.updated_at = time.time()
            self._write(prof, ledger=[(amount, reason)] if reason else [],
                        defer=defer)
            return prof.coins

    def spend_coins(self, player: Player, amount: int,
                    reason: str = "") -> int | None:
        """Atomically spend coins. Returns the new balance, or None when
        the player can't afford it (balance untouched).

        Check and deduction happen under one lock in one transaction, so
        two concurrent purchases can't both spend the same coins.
        """
        if amount < 0:
            raise ValueError("spend_coins amount must be >= 0")
        with self._lock:
            prof = self.get(player.key, name=player.name,
                            platform=player.platform,
                            username=getattr(player, "username", ""))
            if reason.startswith("gift:") \
                    and self._gift_ref_seen(player.key, reason):
                # Idempotent replay: the debit already landed, so the
                # spend reports success at the standing balance —
                # never None (that would read as "can't afford" and
                # trigger a cancel/refund of a gift that went through).
                return prof.coins
            if prof._read_failed:
                # The balance is unproven: spending from a fabrication
                # would either refuse a rich player or, worse, persist
                # the fabrication over the real row. Refuse loudly —
                # the player retries the purchase when the writer
                # frees. (Fail closed, never clobber.)
                record_failure(
                    "players.spend_coins_read",
                    RuntimeError(
                        f"spend refused for {player.key}: profile "
                        "read failed"))
                _log.warning(
                    "coin spend for %s refused: profile read failed",
                    player.key)
                return None
            if prof.coins < amount:
                return None
            prof.coins -= amount
            prof.updated_at = time.time()
            self._write(prof, ledger=[(-amount, reason)] if reason else [])
            return prof.coins

    def _replay_grant_item(self, player: Player, item: str,
                           count: int = 1) -> bool:
        """One attempt at landing a deferred item grant: re-read the
        row fresh and apply the grant onto the REAL inventory."""
        prof = self.get(player.key, name=player.name,
                        platform=player.platform,
                        username=getattr(player, "username", ""))
        if prof._read_failed:
            return False
        prof.items[item] = int(prof.items.get(item) or 0) + count
        prof.updated_at = time.time()
        return self._write_once(prof)

    def grant_item(self, player: Player, item: str, count: int = 1) -> dict[str, int]:
        with self._lock:
            prof = self.get(player.key, name=player.name,
                            platform=player.platform,
                            username=getattr(player, "username", ""))
            if prof._read_failed:
                # Fabrication: granting onto it would zero the real
                # inventory. Replay the grant onto the real row.
                self._retry_write_later(
                    "game_players grant_item",
                    lambda: self._replay_grant_item(player, item, count))
                _log.warning(
                    "item grant for %s deferred: profile read failed; "
                    "the grant replays onto the real row", player.key)
                return prof.items
            prof.items[item] = int(prof.items.get(item) or 0) + count
            prof.updated_at = time.time()
            self._write(prof)
            return prof.items

    def consume_item(self, player: Player, item: str) -> bool:
        """Spend one owned item. False if they don't have one."""
        with self._lock:
            prof = self.get(player.key, name=player.name,
                            platform=player.platform,
                            username=getattr(player, "username", ""))
            if prof._read_failed:
                # The inventory is unproven: consuming from a
                # fabrication would persist it over the real row.
                # Refuse loudly — the player retries when the writer
                # frees.
                record_failure(
                    "players.consume_item_read",
                    RuntimeError(
                        f"item consume refused for {player.key}: "
                        "profile read failed"))
                _log.warning(
                    "item consume for %s refused: profile read failed",
                    player.key)
                return False
            if int(prof.items.get(item) or 0) <= 0:
                return False
            prof.items[item] = int(prof.items.get(item) or 0) - 1
            prof.updated_at = time.time()
            self._write(prof)
            return True

    def _upsert(self, p: Profile) -> None:
        """Persist a profile (kept for callers that mutate a Profile
        directly, e.g. the economy). Takes the store lock."""
        with self._lock:
            self._write(p)

    def _retry_write_later(self, label: str, fn: Any) -> None:
        """Retry a failed profile write in the background until it
        lands (or the retry window ends, which is logged loudly).

        Each failed write gets its own daemon retry thread, which
        re-takes the store lock per attempt. The snapshot it writes
        is the profile as the failed attempt saw it (the upsert
        writes absolute values, so a retry after a rollback lands
        the same row — and a retry never runs after a commit,
        because a committed write returns True and never enqueues).
        Residual risk, closed by the ``updated_at`` guard in
        :meth:`_write_once` (M-4): if a LATER settle for the same
        player landed while this retry was still queued, the retry
        sees the stored row is newer than its snapshot and drops
        the stale write instead of overwriting the later settle.
        """
        def _run() -> None:
            deadline = time.monotonic() + _WRITE_RETRY_S
            while True:
                with self._lock:
                    try:
                        if fn():
                            return
                    except Exception:  # noqa: BLE001 - retry, don't die
                        pass
                if time.monotonic() >= deadline:
                    record_failure(
                        f"players.retry:{label}",
                        RuntimeError("write never landed"))
                    _log.warning(
                        "player write %s never landed after retry", label)
                    return
                time.sleep(1.0)

        threading.Thread(target=_run, name=f"player-retry-{label}",
                         daemon=True).start()

    @staticmethod
    def _row_has_progress(row: dict[str, Any] | None) -> bool:
        """True when a stored row holds real progress (any counter
        non-zero, or any per-game record). A row of pure zeros is
        indistinguishable from a fresh profile, so it is safe to
        overwrite."""
        if row is None:
            return False
        if any(int(row.get(c) or 0) for c in (
                "coins", "xp", "wins", "losses", "draws",
                "games_played")):
            return True
        try:
            per_game = json.loads(row.get("per_game") or "{}")
        except (TypeError, ValueError):
            per_game = {}
        return bool(per_game)

    def _write_once(self, p: Profile,
                    ledger: list[tuple[int, str]] | None = None,
                    *, _retry: bool = False) -> bool:
        """One bounded attempt at writing a profile (plus optional
        wallet rows) in a single transaction. Returns whether the
        row landed. Caller must hold ``self._lock``.

        The transaction is bounded: a held writer fails fast
        instead of holding the caller's reply for the full 30s
        lock timeout. The upsert writes absolute values, so a
        retry after a rollback is idempotent — and the wallet
        rows ride the same transaction, so they land exactly
        once with it (or not at all, and the retry inserts
        them).

        ``_retry=True`` (background retry only, M-4): the snapshot
        is guarded by ``updated_at`` — if the stored row is newer
        than this snapshot, a later settle already landed and the
        stale write is dropped (returning True: superseded, not
        failed) instead of overwriting the newer row.
        """
        if self.db is None:
            return True
        try:
            _wt = getattr(self.db, "write_timeout", None)
            _ctx = _wt(_WRITE_TIMEOUT_S) \
                if callable(_wt) else _nullcontext()
            with _ctx, self.db.transaction():
                if _retry:
                    try:
                        stored_ts = self.db.query_one(
                            "SELECT updated_at FROM game_players "
                            "WHERE player_key = ?",
                            (p.key,))
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "players.write_guard_read", exc)
                        return False
                    if stored_ts is not None:
                        try:
                            stored_at = float(
                                stored_ts.get("updated_at") or 0)
                        except (TypeError, ValueError):
                            stored_at = 0.0
                        if stored_at > float(p.updated_at or 0):
                            # a later settle already landed; this
                            # snapshot is stale — drop it, do not
                            # overwrite the newer row.
                            return True
                if getattr(p, "_read_failed", False):
                    # Backstop (2026-12-04): a fabricated snapshot
                    # must NEVER be persisted over a real row, whatever
                    # the caller — direct writes and background retries
                    # alike pass through here. Re-read inside this
                    # same transaction and refuse loudly unless the row
                    # is proven absent or empty. The refusal returns
                    # False, so the retry loop tries again later (when
                    # the writer frees, the re-read may prove the row
                    # absent and the write lands); a snapshot refused
                    # over a real row never lands, on any attempt.
                    try:
                        stored = self.db.query_one(
                            "SELECT coins, xp, wins, losses, draws, "
                            "games_played, per_game FROM game_players "
                            "WHERE player_key = ?",
                            (p.key,))
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "players.write_guard_read", exc)
                        return False
                    if self._row_has_progress(stored):
                        record_failure(
                            "players.write_refused_fresh_over_real",
                            RuntimeError(
                                "refusing to persist fabricated "
                                f"profile for {p.key} over a real row"))
                        _log.warning(
                            "refusing to persist fabricated profile "
                            "for %s over a real row", p.key)
                        return False
                self.db.execute(
                    "INSERT INTO game_players (player_key, platform, display, username, "
                    "deleted_at, coins, "
                    "points, wins, losses, draws, streak, best_streak, games_played, "
                    "xp, per_game, items, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(player_key) DO UPDATE SET platform = excluded.platform, "
                    "display = excluded.display, "
                    "username = CASE WHEN excluded.username <> '' THEN excluded.username "
                    "ELSE game_players.username END, "
                    "deleted_at = excluded.deleted_at, "
                    "coins = excluded.coins, "
                    "points = excluded.points, wins = excluded.wins, "
                    "losses = excluded.losses, draws = excluded.draws, "
                    "streak = excluded.streak, best_streak = excluded.best_streak, "
                    "games_played = excluded.games_played, xp = excluded.xp, "
                    "per_game = excluded.per_game, "
                    "items = excluded.items, updated_at = excluded.updated_at",
                    (
                        p.key, p.platform, p.name, p.username, p.deleted_at,
                        p.coins, p.points, p.wins,
                        p.losses, p.draws, p.streak, p.best_streak,
                        p.games_played, p.xp, json.dumps(p.per_game),
                        json.dumps(p.items), p.created_at, p.updated_at,
                    ),
                )
                for amount, reason in ledger or ():
                    if not reason:
                        continue
                    self.db.execute(
                        "INSERT INTO game_wallet (player_key, amount, reason, at) "
                        "VALUES (?, ?, ?, ?)",
                        (p.key, amount, reason[:80], time.time()),
                    )
            return True
        except Exception:  # noqa: BLE001
            _log.debug("game_players upsert failed", exc_info=True)
            return False

    def _write(self, p: Profile,
               ledger: list[tuple[int, str]] | None = None,
               *, defer: bool = True) -> None:
        """Write one profile plus optional wallet rows in a single DB
        transaction. Caller must hold ``self._lock`` (``_upsert`` takes
        it; the write methods above already hold it).

        A write that cannot land now (a held writer) is retried in
        the background until it lands — the reply is never held for
        it, and the credit is never silently lost.

        ``defer=False`` (slice 190, wager credits only): the
        background retry is refused — a write that cannot land
        raises instead.  A deferred wager write lands after its
        settle commits, so the settle closes with the money missing
        (and the replay can be dropped as stale by a later write),
        while the settle's own abort-and-retry is the recovery that
        actually re-pays exactly once.  Every other caller keeps
        the default: their writes have no transaction to abort into.
        """
        if not self._write_once(p, ledger):
            if not defer:
                raise StorageError(
                    "game_players upsert did not land for "
                    f"{p.key}: refusing to defer a no-defer write")
            self._retry_write_later(
                "game_players upsert",
                lambda: self._write_once(p, ledger, _retry=True))


class Leaderboard:
    """Rankings over the player ledger — global and per game."""

    def __init__(self, store: PlayerStore) -> None:
        self.store = store

    def top(self, limit: int = 10, *, game: str = "",
            name_overrides: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Top players by points.

        ``name_overrides`` maps player_key -> live display name, used to
        prefer the live sender name over a stale stored DB name (same
        pattern as ``_profile_line``'s display_name override).
        """
        profiles = self.store.all(limit=500)
        overrides = name_overrides or {}
        if game:
            rows = [
                {
                    "key": p.key,
                    "name": overrides.get(p.key) or p.name or p.key.split(":", 1)[-1],
                    "platform": p.platform,
                    "wins": p.per_game.get(game, {}).get("wins", 0),
                    "points": p.per_game.get(game, {}).get("points", 0),
                    "played": p.per_game.get(game, {}).get("played", 0),
                    "best": p.per_game.get(game, {}).get("best", 0),
                }
                for p in profiles if p.per_game.get(game)
            ]
            rows.sort(key=lambda r: (r["points"], r["wins"]), reverse=True)
            return rows[:limit]
        rows = [
            {
                "key": p.key,
                "name": overrides.get(p.key) or p.name or p.key.split(":", 1)[-1],
                "platform": p.platform,
                "points": p.points,
                "wins": p.wins,
                "losses": p.losses,
                "win_rate": round(p.win_rate, 3),
                "streak": p.streak,
                "games": p.games_played,
            }
            for p in profiles if p.games_played
        ]
        rows.sort(key=lambda r: (r["points"], r["wins"], -abs(r["streak"])),
                  reverse=True)
        return rows[:limit]

    def render(self, limit: int = 10, *, game: str = "",
               name_overrides: dict[str, str] | None = None) -> str:
        # One rung of the message design system: the header is the
        # settled double-struck header, names are script, key numbers
        # are double-struck digits. The rank marks stay plain (medals
        # for the top three, "4." after) — the rank is the interface
        # for reading, and the medals already mean the podium.
        from ..social.chat.design import (
            header,
        )
        from ..social.chat.design import (
            name as styled_name,
        )
        from ..social.chat.design import (
            number as styled_number,
        )

        rows = self.top(limit, game=game, name_overrides=name_overrides)
        if not rows:
            return "the board is empty — play a game first."
        title = f"🏆 {header('LEADERBOARD')}"
        if game:
            title += f" — {styled_name(game)}"
        from ..social.chat.design import divider as _divider
        # ✨ name glow: the gem shop's 30-day prestige — a glowing
        # name on the board. Lazy import: economy imports players,
        # so the module level would be circular.
        _glowing: set[str] = set()
        try:
            from .economy import gem_effect_active
            _db = getattr(self.store, "db", None)
            if _db is not None:
                _glowing = {r["key"] for r in rows
                            if gem_effect_active(_db, r["key"],
                                                 "name_glow")}
        except Exception:  # noqa: BLE001 - glow is cosmetic, never fatal
            _glowing = set()
        lines = [title, _divider()]
        medals = ("🥇", "🥈", "🥉")
        for i, row in enumerate(rows):
            mark = medals[i] if i < 3 else f"{i + 1}."
            shown = (f"✨ {styled_name(row['name'])}"
                     if row["key"] in _glowing
                     else styled_name(row['name']))
            if game:
                lines.append(
                    f" {mark} {shown} — "
                    f"{styled_number(row['points'])} pts · "
                    f"{styled_number(row['wins'])}W/"
                    f"{styled_number(row['played'])} games"
                )
            else:
                streak = ""
                if row["streak"] > 1:
                    streak = f" 🔥{styled_number(row['streak'])}"
                elif row["streak"] < -1:
                    streak = f" 🧊{styled_number(-row['streak'])} down"
                rate = styled_number(f"{row['win_rate']:.0%}")
                lines.append(
                    f" {mark} {shown} — "
                    f"{styled_number(row['points'])} pts · "
                    f"{styled_number(row['wins'])}W-"
                    f"{styled_number(row['losses'])}L · "
                    f"{rate}{streak}"
                )
            # D-1 (dead-things revival): ladder prestige (badge /
            # title) rides the board line when the player has any.
            try:
                from .reward_ladder import prestige_line
                pline = prestige_line(self.store.db, row.get("key", ""))
            except Exception:  # noqa: BLE001 - garnish never breaks the board
                pline = ""
            if pline:
                lines[-1] += f" — {pline}"
        return "\n".join(lines)


def render_full_profile(prof: "Profile", display_name: str = "",
                        title: str = "",
                        rpg_stats: Any | None = None) -> str:
    """The combined game profile: level, character sheet, record, per-game.

    One view showing everything — the character's stats (with level
    bonuses visible), overall record, wallet, and per-game breakdown.

    ``title`` is the player's active title: when given, the profile
    opens with the centered block — the title BOLD on its own line,
    the name directly under it — and the head line carries the
    level without repeating the name. Without a title the head
    keeps the name inline, exactly as before.

    ``rpg_stats`` (a ``StatBlock``, optional) surfaces the RPG half
    of levelling up — strength/stamina/mana/intelligence and the
    unspent balance — which the flat HP/atk/def sheet never showed
    (CR-2/P2). Callers with a db pass ``StatStore(db).get(key)``;
    without it the section is omitted, exactly as before.
    """
    from .progression import level_for_xp, level_stat_bonus, xp_bar, xp_for_level
    name = (display_name or "").strip() or prof.name or prof.key
    level = level_for_xp(prof.xp)
    bonus = level_stat_bonus(level)
    # character sheet: base arena stats + level growth
    hp = 50 + bonus["max_hp"]
    atk = 10 + bonus["atk"]
    dfn = 5 + bonus["def"]
    # xp progress to next
    cur = xp_for_level(level)
    nxt = xp_for_level(level + 1)
    to_go = nxt - prof.xp

    from ..social.chat.design import divider as _divider
    from ..social.chat.design import header as _header
    from ..social.chat.design import name as _dname
    from ..social.chat.design import number as _number
    from ..social.chat.design import section as _section
    from ..social.chat.design import stat_block as _stat_block
    lines: list[str] = []
    if (title or "").strip():
        from .titles import title_block, title_effect_line
        lines.append(title_block(title, name))
        _fx = title_effect_line(title, live=True)
        if _fx:
            lines.append(_fx)
        lines.append(f"🥷 {_header('PROFILE')} · Level {_number(level)}")
    else:
        lines.append(f"🥷 {_header('PROFILE')} — {_dname(name)} · "
                     f"Level {_number(level)}")
    lines.append(_divider())
    lines.append(f"⭐ {_number(f'{prof.xp:,}')} XP {xp_bar(prof.xp)} · "
                 f"{_number(f'{to_go:,}')} to L{_number(level + 1)}")
    lines.append("")
    lines.append(_section("CHARACTER"))
    lines.append(_stat_block([
        ("HP", _number(hp)),
        ("Attack", _number(atk)),
        ("Defense", _number(dfn)),
    ]))
    if level > 1:
        lines.append(f"   (+{_number(bonus['max_hp'])} HP, "
                     f"+{_number(bonus['atk'])} atk, "
                     f"+{_number(bonus['def'])} def from levels)")
    if rpg_stats is not None:
        # RPG attributes (P2 surfacing): the flat sheet above never
        # showed them, so a player who spent points saw no change
        # here. Unspent points are always shown, even at 0 spent.
        lines.append(_section("ATTRIBUTES"))
        lines.append(_stat_block([
            ("Strength", _number(int(getattr(rpg_stats, "strength", 0)))),
            ("Stamina", _number(int(getattr(rpg_stats, "stamina", 0)))),
            ("Mana", _number(int(getattr(rpg_stats, "mana", 0)))),
            ("Intelligence",
             _number(int(getattr(rpg_stats, "intelligence", 0)))),
            ("Unspent points",
             _number(int(getattr(rpg_stats, "unspent", 0)))),
        ]))
        if int(getattr(rpg_stats, "unspent", 0)) > 0:
            lines.append("   (spend unspent points with /stats)")
    lines.append("")
    games = prof.games_played or 0
    pct = round(100 * prof.wins / games) if games else 0
    if prof.streak > 0:
        streak = f"🔥 {prof.streak} win streak"
    elif prof.streak < 0:
        streak = f"🧊 {-prof.streak} losing"
    else:
        streak = "no streak"
    lines.append(_section("RECORD"))
    lines.append(_stat_block([
        ("Record", f"{_number(prof.wins)}W {_number(prof.losses)}L "
         f"{_number(prof.draws)}D · {pct}%"),
        ("Streak", streak),
        ("Best streak", _number(prof.best_streak)),
        ("Games", _number(games)),
    ]))
    lines.append("")
    items = ", ".join(f"{k}×{v}" for k, v in (prof.items or {}).items()) or "none"
    lines.append(_section("WALLET"))
    lines.append(f"   🪙 {_number(f'{prof.coins:,}')} · "
                 f"{_number(f'{prof.points:,}')} points")
    lines.append(f"   🎒 {items}")
    per = prof.per_game or {}
    if per:
        lines.append("")
        lines.append(_section("PER GAME"))
        rows = []
        for gname in sorted(per):
            g = per[gname] or {}
            w = int(g.get("wins", 0)); l = int(g.get("losses", 0))
            d = int(g.get("draws", 0))
            played = w + l + d
            if played:
                rows.append((gname,
                             f"{_number(w)}W {_number(l)}L {_number(d)}D"))
        if rows:
            lines.append(_stat_block(
                [(_dname(gname), val) for gname, val in rows]))
    # next-action CTA + copyable commands (living-world-style output)
    lines.append("")
    if to_go > 0:
        lines.append(f"🎯 {_number(f'{to_go:,}')} XP to level "
                     f"{_number(level + 1)} — "
                     f"`/game arena` to grind")
    else:
        lines.append("🎯 max level energy — keep the streak alive")
    lines.append("`/game arena` · `/game shop` · `/game leaderboard`")
    return "\n".join(lines)
