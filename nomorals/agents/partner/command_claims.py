"""Cross-surface command claims (owner order 2026-11-05).

One Telegram message reaches Devon once per attached surface:
the bot gets it through the Bot API, the owner's userbot gets
the same message through MTProto (his own sends arrive as
own-echoes). Before this ledger, EVERY surface that parsed a
command handled it — in the owner's claimed group his
``/rmdeleted@Nomorals_bot`` was executed by the bot AND answered
by the as-him surface with the §33 gate text (which read a
different claim record and lied about the room), and one
``/play`` in the bot's DM minted two jobs, one per surface.

The law: a recognized command is claimed by exactly one
surface; every other surface that sees it stands down silently
(persist/observe only, never a reply). The runtime consults
this ledger at the command checkpoints of ``_process_inner``
— the first surface to claim a (platform-family, chat,
message) key owns the command; a claim repeated by the SAME
surface (the dispatch re-checks at several branches of one
turn) is still its own. Claims are keyed on the platform
MESSAGE identity, which is the same on every surface that
delivers the message (Telegram message ids are per-chat), with
the platform family collapsed (``telegram`` / ``telegram-bot``
/ ``telegram-personal`` are one family — one room, one chat).

The 2026-11-11 seam (owner screenshot, same morning): the
owner's ``/chatmode games-only`` in the personal bot's DM was
answered TWICE — once by the bot, once as-him — because the
two mechanisms above each stop at the runtime instance's edge:

* this ledger was in-memory, one per ``PartnerRuntime`` —
  surfaces that do not share an instance share no claims;
* the key embeds the SURFACE-PERSPECTIVE chat id: in a DM the
  bot's copy keys on the OWNER's user id while the userbot's
  echo keys on the BOT's account id, so the two copies could
  never collide on one key, in any ledger;
* the remaining DM guard (a bot's DM belongs to the bot) keys
  on adapter-carried companion ids — state that lives on
  adapter objects inside one runtime instance.

The fix keeps the law and moves the seam: claims live in the
home store (:class:`DurableCommandClaimLedger` — every surface
of Devon's, whatever process or instance hosts it, claims
against the same table), and the key is canonical
(:func:`command_claim_key`): a Telegram-family DM keys on the
sorted pair of BOTH participant ids, which each surface knows
from its own side (its own account id + the peer it sees), so
the bot's copy and the as-him echo name the same claim.
Groups/channels and other platforms keep the original key
shape — their chat ids are already perspective-independent.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from ...core.limits import register_cap

#: The shared claims file both runtimes derive with no new
#: config (groupdup2, 2026-11-12): the two runtimes run as the
#: same OS user on one host, so both can reach the default data
#: home whatever their own ``NM_HOME`` is. ``NM_SHARED_CLAIMS``
#: overrides the path outright (tests, operators). The file
#: holds the same two tables the home store held — the claim
#: contract (atomic insert-or-nothing, compare-and-swap steal
#: of an expired row, never raises) is unchanged; only the
#: location moves from per-home to shared, so one truth binds
#: both runtimes. A runtime that cannot open it falls back to
#: its home database and arbitrates to defer, never to
#: double-handle (see :func:`open_shared_claims_db`).
SHARED_CLAIMS_FILENAME = "claims.db"


def shared_claims_path() -> str:
    """The shared claims file path. Pure derivation, never
    raises: an explicit ``NM_SHARED_CLAIMS`` wins, else the
    default data home's ``shared/claims.db``."""
    override = os.environ.get("NM_SHARED_CLAIMS", "").strip()
    if override:
        return override
    return str(Path.home() / ".nomorals" / "shared"
               / SHARED_CLAIMS_FILENAME)


def open_shared_claims_db(path: str | None = None):
    """Open the shared claims database, or None when it cannot
    be opened (parent uncreatable, file corrupt, permissions).
    Never raises: the caller falls back to its home database.
    The Database import is local — this module must not pull
    the storage layer in at import time."""
    target = str(path or shared_claims_path())
    try:
        from ...storage.db import Database

        db = Database(target)
        db.scalar("SELECT 1")
        return db
    except Exception:  # noqa: BLE001 - degrade to the home store
        _log.warning(
            "shared claims store unavailable at %s; claims fall "
            "back to the home store", target, exc_info=True)
        return None

__all__ = [
    "CLAIM_PROTOCOL_VERSION",
    "CommandClaimLedger",
    "DurableCommandClaimLedger",
    "DurableConversationClaimLedger",
    "DurableGroupClaimStore",
    "WINDOW_S",
    "ANSWER_WINDOW_S",
    "MAX_KEYS",
    "check_peer_stamp",
    "claim_build_stamp",
    "command_claim_key",
    "command_claim_key_variants",
    "load_bot_ids",
    "register_bot_id",
    "shared_claims_path",
    "open_shared_claims_db",
]

#: The arbitration protocol this build speaks (dupfix6, 2026-11-19).
#: Claims and answers carry the build's stamp (see
#: :func:`claim_build_stamp`); a row with NO stamp was written by
#: pre-dupfix6 code, which never writes answer claims — so the
#: absence of an answer claim means nothing for it, and a surface
#: on this build must never fail over onto one (it ends in an
#: honest failure naming the stale build instead). Bump this
#: number whenever the failover rules change shape, so a mixed
#: pair can tell whose claim it is reading.
CLAIM_PROTOCOL_VERSION = 2


def claim_build_stamp() -> str:
    """This build's claim stamp: the protocol it speaks. Stamped
    on every claim and answer this runtime writes, so a twin
    surface can tell a current claim from a pre-dupfix6 one."""
    return f"dupfix6-p{CLAIM_PROTOCOL_VERSION}"


def check_peer_stamp(stamp: str) -> dict[str, Any]:
    """Deploy-handshake check for a twin surface's claim stamp
    (wave 62): registers this component with the version
    handshake registry and verifies the peer speaks the same
    claim protocol.  An empty stamp is a pre-dupfix6 build —
    named incompatible, never silently trusted."""
    from ...version import register_component, verify_handshake
    register_component("command_claims", protocol=CLAIM_PROTOCOL_VERSION)
    text = str(stamp or "")
    protocol = -1
    if text.startswith("dupfix6-p"):
        try:
            protocol = int(text[len("dupfix6-p"):])
        except ValueError:
            protocol = -1
    result = verify_handshake(
        {"command_claims": {"name": "command_claims", "version": "",
                            "protocol": protocol}},
        required=["command_claims"])
    return result.to_dict()


def command_claim_key_variants(key: str) -> list[str]:
    """Every key shape one command may have been claimed or
    answered under (dupfix6, mode 4).

    The canonical DM key names the sorted participant pair — but a
    surface that had not learned its own account id yet falls
    back to the perspective-split shape, so the SAME command may
    sit under ``telegram:<owner>:<mid>`` (the bot's fallback) or
    ``telegram:<bot>:<mid>`` (the userbot's fallback) instead of
    the canonical ``telegram:dm:<lo>:<hi>:<mid>``. The two
    fallback keys are derivable from the canonical one (its
    participants are the pair), so a guard that only reads the
    canonical key is blind to a primary that claimed under a
    fallback. Non-DM keys have no fallback shape: [key]."""
    key = str(key or "")
    if not key:
        return []
    parts = key.split(":")
    if len(parts) == 5 and parts[0] == "telegram" \
            and parts[1] == "dm":
        _fam, _dm, lo, hi, mid = parts
        return [key, f"telegram:{lo}:{mid}", f"telegram:{hi}:{mid}"]
    return [key]

_log = logging.getLogger(__name__)

#: The duplicate deliveries of one message land seconds apart;
#: a slow bot poll is the long pole. Ten minutes matches the
#: runtime's bot-claim probe TTL — past it, a delivery is a new
#: event (adapter replays are held by the stale-replay gate).
WINDOW_S = 600.0
#: Keys kept per table. Registered cap (slice 24); 0 = unlimited
#: (nothing evicted).
MAX_KEYS = register_cap(
    "NM_AGENTS_COMMAND_CLAIMS_MAX_KEYS", 1024, area="agents",
    what="most command-claim keys kept (0 = unlimited)",
)

#: How long a PROVEN answer outlives the claim that guarded it.
#: A claim says "I saw this command"; an answer says "I replied
#: to it". The failover sweep re-arms a deferral to the claim's
#: expiry and only then fails over — so an answer recorded by a
#: slow primary (whose claim lapsed before it answered) must
#: still be provable at claim expiry + margin, or the sweep
#: would double-answer. One hour covers any re-arm the sweep
#: can build (at most one claim window past the claim).
ANSWER_WINDOW_S = 3600.0


class CommandClaimLedger:
    """Bounded, thread-safe record of which surface claimed
    which command message."""

    def __init__(self, *, window_s: float = WINDOW_S) -> None:
        self._window_s = float(window_s)
        self._lock = threading.Lock()
        # claim key -> (surface, ts, build_stamp)
        self._claims: OrderedDict[str, tuple[str, float, str]] = \
            OrderedDict()
        # answer key -> (surface, ts, build_stamp): the proof a
        # surface ANSWERED the command, distinct from merely
        # claiming it.
        self._answers: OrderedDict[str, tuple[str, float, str]] = \
            OrderedDict()

    def record_answer(self, key: str, surface: str = "", *,
                      now: float | None = None,
                      build_stamp: str = "") -> None:
        """Record that ``surface`` answered the command ``key``.

        The answer is the proof the failover sweep needs: a
        "down" may stand down only when the owning surface
        provably answered, and a deferred command must never
        fail over onto a command that was already answered.
        ``build_stamp`` names the build that answered ("" =
        pre-dupfix6, unknown). Never raises."""
        key = str(key or "")
        if not key:
            return
        ts = time.time() if now is None else float(now)
        with self._lock:
            self._answers[key] = (str(surface or ""), ts,
                                  str(build_stamp or ""))
            self._answers.move_to_end(key)
            while MAX_KEYS and len(self._answers) > MAX_KEYS:
                self._answers.popitem(last=False)

    def has_answer(self, key: str, *,
                   now: float | None = None) -> bool:
        """True when a surface provably answered ``key`` inside
        the answer window. Never raises."""
        return self.answer_info(key, now=now) is not None

    def answer_info(self, key: str, *,
                    now: float | None = None) -> \
            tuple[str, float, str] | None:
        """(surface, answered_at, build_stamp) for a fresh answer
        on ``key``, or None when no answer is provable inside the
        answer window. Never raises."""
        key = str(key or "")
        if not key:
            return None
        ts = time.time() if now is None else float(now)
        with self._lock:
            held = self._answers.get(key)
            if held is None:
                return None
            surface, answered_ts, stamp = held
            if ts - answered_ts > ANSWER_WINDOW_S:
                return None
            return surface, answered_ts, stamp

    def claim_expires_at(self, key: str, *,
                         now: float | None = None) -> float:
        """The epoch second the live claim on ``key`` expires,
        or 0.0 when no live claim is held. Never raises."""
        key = str(key or "")
        if not key:
            return 0.0
        ts = time.time() if now is None else float(now)
        with self._lock:
            held = self._claims.get(key)
            if held is None:
                return 0.0
            _holder, held_ts, _stamp = held
            if ts - held_ts > self._window_s:
                return 0.0
            return held_ts + self._window_s

    def claim(self, key: str, surface: str, *,
              now: float | None = None,
              build_stamp: str = "") -> bool:
        """Try to own ``key`` for ``surface``.

        True when this surface owns the command — a fresh claim,
        or its own still-live claim repeated. False when another
        surface holds a live claim: stand down silently. Never
        raises: claim bookkeeping must not eat a turn."""
        key = str(key or "")
        surface = str(surface or "")
        if not key or not surface:
            return True  # unkeyable: legacy single-surface path
        ts = time.time() if now is None else float(now)
        stamp = str(build_stamp or "")
        with self._lock:
            held = self._claims.get(key)
            if held is not None:
                holder, held_ts, _old_stamp = held
                if ts - held_ts <= self._window_s:
                    if holder == surface:
                        self._claims.move_to_end(key)
                        if stamp and stamp != _old_stamp:
                            self._claims[key] = (
                                holder, held_ts, stamp)
                        return True
                    return False
            self._claims[key] = (surface, ts, stamp)
            self._claims.move_to_end(key)
            while MAX_KEYS and len(self._claims) > MAX_KEYS:
                self._claims.popitem(last=False)
            return True

    def claimed_by(self, key: str, *,
                   now: float | None = None) -> str:
        """The surface holding a live claim on ``key``, or ""."""
        return self.claim_info(key, now=now)[0]

    def claim_info(self, key: str, *,
                   now: float | None = None) -> tuple[str, float, str]:
        """(holder, claimed_at, build_stamp) for a LIVE claim on
        ``key``, or ("", 0.0, "") when no live claim is held.
        Never raises."""
        key = str(key or "")
        if not key:
            return "", 0.0, ""
        ts = time.time() if now is None else float(now)
        with self._lock:
            held = self._claims.get(key)
            if held is None:
                return "", 0.0, ""
            holder, held_ts, stamp = held
            if ts - held_ts > self._window_s:
                return "", 0.0, ""
            return holder, held_ts, stamp

    def last_claim_info(self, key: str) -> \
            tuple[str, float, str] | None:
        """(holder, claimed_at, build_stamp) for the most recent
        claim row on ``key``, LIVE OR EXPIRED — or None when the
        key was never claimed. The sweep reads this at claim
        expiry: a row stamped "" is a pre-dupfix6 claim whose
        missing answer proves nothing, while a stamped row is a
        current build that would have recorded its answer. Never
        raises."""
        key = str(key or "")
        if not key:
            return None
        with self._lock:
            held = self._claims.get(key)
            if held is None:
                return None
            return held[0], held[1], held[2]


def command_claim_key(message: Any, own_account_id: str = "") -> str:
    """The canonical claim key for one command message, or ""
    when the message is unkeyable (no platform message id — the
    legacy unclaimed path, never an invented identity).

    The original shape is ``family:chat_id:message_id``. For a
    Telegram-family DM that shape is perspective-split: the bot
    sees the chat as the OWNER's user id, the owner's userbot
    sees the same chat as the BOT's account id, and the two
    copies of one command could never collide on it. A DM has
    exactly two participants and every surface knows both ids
    — its own account id and the peer in front of it — so the
    DM key names the sorted pair:
    ``telegram:dm:<lo>:<hi>:<message_id>``, identical from both
    sides. When the surface cannot name its own account id the
    key falls back to the original shape (the bot-DM peer rule
    and the legacy behaviour still apply — never worse than
    before). Groups, channels, the self-chat (own id == chat
    id) and every other platform keep the original shape:
    their chat ids are perspective-independent.
    """
    message_id = str(getattr(message, "message_id", "") or "")
    if not message_id:
        return ""
    chat = getattr(message, "chat", None)
    platform = str(getattr(chat, "platform", "") or "")
    chat_id = str(getattr(chat, "chat_id", "") or "")
    if not platform or not chat_id:
        return ""
    family = "telegram" if platform.startswith("telegram") else platform
    own = str(own_account_id or "").strip()
    kind = str(getattr(chat, "kind", "") or "")
    if (family == "telegram" and kind == "dm" and own
            and own != chat_id):
        lo, hi = sorted((own, chat_id))
        return f"telegram:dm:{lo}:{hi}:{message_id}"
    return f"{family}:{chat_id}:{message_id}"


_CLAIMS_DDL = """
CREATE TABLE IF NOT EXISTS command_claims (
  claim_key TEXT PRIMARY KEY,
  surface TEXT NOT NULL DEFAULT '',
  claimed_at REAL NOT NULL DEFAULT 0,
  build_stamp TEXT NOT NULL DEFAULT ''
);
"""

_ANSWERS_DDL = """
CREATE TABLE IF NOT EXISTS command_answers (
  answer_key TEXT PRIMARY KEY,
  surface TEXT NOT NULL DEFAULT '',
  answered_at REAL NOT NULL DEFAULT 0,
  build_stamp TEXT NOT NULL DEFAULT ''
);
"""


class DurableCommandClaimLedger:
    """The command-claim law over the shared home store.

    Same contract as :class:`CommandClaimLedger` — ``claim``
    returns True when this surface owns the key (a fresh claim
    or its own still-live claim), False when another surface
    holds a live claim — but the record lives in the home
    database (runtime-created table, the Batch-B pattern: DDL
    in code, migrations untouched), so surfaces hosted by
    DIFFERENT runtime instances or processes claim against the
    same record. That is the seam the 2026-11-11 duplicate
    crossed: the in-memory ledger arbitrates only inside one
    instance.

    Claims expire after the window: a surface that claimed and
    then crashed mid-handling mutes its twins for at most
    ``WINDOW_S``, after which a late copy may claim and handle
    — never a permanent mute. The claim is atomic across
    processes (insert-or-nothing, then a compare-and-swap steal
    of an expired row). Never raises: a store fault degrades to
    the legacy unclaimed behaviour (proceed) and is logged —
    claim bookkeeping must not eat a turn.
    """

    def __init__(self, db: Any, *, window_s: float = WINDOW_S) -> None:
        self._db = db
        self._window_s = float(window_s)
        self._lock = threading.Lock()
        self._broken = False
        self._answers_broken = False
        self._last_sweep = 0.0
        # Whether each table carries the build_stamp column
        # (dupfix6). Fresh tables have it from the DDL above; a
        # table created by an older build gains it from the ALTER
        # below — a shared file both builds write stays readable
        # by both (old code never selects the column; its inserts
        # take the '' default).
        self._stamp_cols = {"command_claims": False,
                            "command_answers": False}
        try:
            self._db.executescript(_CLAIMS_DDL)
        except Exception:  # noqa: BLE001 - degraded, never fatal
            _log.warning("command claims: DDL failed; claims "
                         "degrade to unclaimed", exc_info=True)
            self._broken = True
        try:
            self._db.executescript(_ANSWERS_DDL)
        except Exception:  # noqa: BLE001 - answers degrade only
            _log.warning("command claims: answers DDL failed; "
                         "answer proofs degrade to unproven",
                         exc_info=True)
            self._answers_broken = True
        if not self._broken:
            try:
                self._db.execute(
                    "ALTER TABLE command_claims ADD COLUMN"
                    " build_stamp TEXT NOT NULL DEFAULT ''")
            except Exception:  # noqa: BLE001 - column exists already
                _log.debug("command claims: build_stamp column "
                           "already present (or unalterable)",
                           exc_info=True)
            self._stamp_cols["command_claims"] = \
                self._has_stamp_col("command_claims")
        if not self._answers_broken:
            try:
                self._db.execute(
                    "ALTER TABLE command_answers ADD COLUMN"
                    " build_stamp TEXT NOT NULL DEFAULT ''")
            except Exception:  # noqa: BLE001 - column exists already
                _log.debug("command claims: answers build_stamp "
                           "column already present (or unalterable)",
                           exc_info=True)
            self._stamp_cols["command_answers"] = \
                self._has_stamp_col("command_answers")

    def _has_stamp_col(self, table: str) -> bool:
        """True when ``table`` really carries build_stamp (schema
        probe — the flag is never assumed from the DDL path, so a
        store the ALTER could not touch keeps its old reads)."""
        try:
            row = self._db.query_one(
                "SELECT name FROM pragma_table_info(?)"
                " WHERE name = 'build_stamp'", (table,))
        except Exception:  # noqa: BLE001 - unprovable: no column
            return False
        return row is not None

    # -- internals ----------------------------------------------------
    def _row(self, key: str) -> tuple[str, float, str] | None:
        if self._stamp_cols.get("command_claims"):
            row = self._db.query_one(
                "SELECT surface, claimed_at, build_stamp"
                " FROM command_claims WHERE claim_key = ?", (key,))
        else:
            row = self._db.query_one(
                "SELECT surface, claimed_at FROM command_claims"
                " WHERE claim_key = ?", (key,))
        if row is None:
            return None
        try:
            stamp = str(row["build_stamp"] or "")
        except Exception:  # noqa: BLE001 - a pre-stamp table
            stamp = ""
        return (str(row["surface"] or ""),
                float(row["claimed_at"] or 0), stamp)

    def _answer_row(self, key: str) -> tuple[str, float, str] | None:
        if self._stamp_cols.get("command_answers"):
            row = self._db.query_one(
                "SELECT surface, answered_at, build_stamp"
                " FROM command_answers WHERE answer_key = ?", (key,))
        else:
            row = self._db.query_one(
                "SELECT surface, answered_at FROM command_answers"
                " WHERE answer_key = ?", (key,))
        if row is None:
            return None
        try:
            stamp = str(row["build_stamp"] or "")
        except Exception:  # noqa: BLE001 - a pre-stamp table
            stamp = ""
        return (str(row["surface"] or ""),
                float(row["answered_at"] or 0), stamp)

    def _sweep(self, ts: float) -> None:
        """Drop expired rows, throttled — the table stays tiny
        and expired rows are stealable even unswept."""
        if ts - self._last_sweep < 60.0:
            return
        self._last_sweep = ts
        try:
            self._db.execute(
                "DELETE FROM command_claims WHERE claimed_at < ?",
                (ts - self._window_s,))
        except Exception:  # noqa: BLE001 - housekeeping only
            _log.debug("command claims: sweep failed", exc_info=True)

    def _steal_expired(self, key: str, surface: str, ts: float,
                       held_ts: float, build_stamp: str = "") -> bool:
        """Compare-and-swap an expired row to this surface."""
        if self._stamp_cols.get("command_claims"):
            cursor = self._db.execute(
                "UPDATE command_claims SET surface = ?,"
                " claimed_at = ?, build_stamp = ?"
                " WHERE claim_key = ? AND claimed_at = ?",
                (surface, ts, str(build_stamp or ""), key, held_ts))
        else:
            cursor = self._db.execute(
                "UPDATE command_claims SET surface = ?, claimed_at = ?"
                " WHERE claim_key = ? AND claimed_at = ?",
                (surface, ts, key, held_ts))
        return bool(getattr(cursor, "rowcount", 0))

    # -- the claim contract -------------------------------------------
    def claim(self, key: str, surface: str, *,
              now: float | None = None,
              build_stamp: str = "") -> bool:
        """Try to own ``key`` for ``surface`` (see the class
        docstring). True = this surface owns the command.
        ``build_stamp`` names the claiming build ("" = pre-dupfix6,
        unknown); it rides the row so a twin surface can tell a
        current claim from one whose missing answer proves
        nothing."""
        key = str(key or "")
        surface = str(surface or "")
        if not key or not surface or self._broken:
            return True  # unkeyable / degraded: legacy path
        ts = time.time() if now is None else float(now)
        stamp = str(build_stamp or "")
        with self._lock:
            try:
                self._sweep(ts)
                row = self._row(key)
                if row is not None:
                    holder, held_ts, old_stamp = row
                    if ts - held_ts <= self._window_s:
                        if holder == surface:
                            if stamp and stamp != old_stamp \
                                    and self._stamp_cols.get(
                                        "command_claims"):
                                self._db.execute(
                                    "UPDATE command_claims SET"
                                    " build_stamp = ?"
                                    " WHERE claim_key = ?",
                                    (stamp, key))
                            return True
                        return False
                    if self._steal_expired(key, surface, ts, held_ts,
                                           stamp):
                        return True
                    row = self._row(key)  # lost the steal race
                    if row is None:
                        return True
                    holder, held_ts, _s = row
                    return (holder == surface
                            and ts - held_ts <= self._window_s)
                if self._stamp_cols.get("command_claims"):
                    cursor = self._db.execute(
                        "INSERT INTO command_claims"
                        " (claim_key, surface, claimed_at, build_stamp)"
                        " VALUES (?, ?, ?, ?)"
                        " ON CONFLICT(claim_key) DO NOTHING",
                        (key, surface, ts, stamp))
                else:
                    cursor = self._db.execute(
                        "INSERT INTO command_claims"
                        " (claim_key, surface, claimed_at)"
                        " VALUES (?, ?, ?)"
                        " ON CONFLICT(claim_key) DO NOTHING",
                        (key, surface, ts))
                if getattr(cursor, "rowcount", 0):
                    return True
                row = self._row(key)  # a twin inserted first
                if row is None:
                    return True
                holder, held_ts, _s = row
                if ts - held_ts > self._window_s and self._steal_expired(
                        key, surface, ts, held_ts, stamp):
                    return True
                return holder == surface
            except Exception:  # noqa: BLE001 - never eats a turn
                _log.warning("command claims: claim failed for %s; "
                             "proceeding unclaimed", key,
                             exc_info=True)
                return True

    def claimed_by(self, key: str, *,
                   now: float | None = None) -> str:
        """The surface holding a live claim on ``key``, or ""."""
        return self.claim_info(key, now=now)[0]

    def claim_info(self, key: str, *,
                   now: float | None = None) -> tuple[str, float, str]:
        """(holder, claimed_at, build_stamp) for a LIVE claim on
        ``key``, or ("", 0.0, "") when no live claim is held.
        Never raises."""
        key = str(key or "")
        if not key or self._broken:
            return "", 0.0, ""
        ts = time.time() if now is None else float(now)
        try:
            row = self._row(key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("command claims: claimed_by failed",
                       exc_info=True)
            return "", 0.0, ""
        if row is None:
            return "", 0.0, ""
        holder, held_ts, stamp = row
        if ts - held_ts > self._window_s:
            return "", 0.0, ""
        return holder, held_ts, stamp

    def last_claim_info(self, key: str) -> \
            tuple[str, float, str] | None:
        """(holder, claimed_at, build_stamp) for the most recent
        claim row on ``key``, LIVE OR EXPIRED — or None when the
        key was never claimed. The sweep reads this at claim
        expiry: a row stamped "" is a pre-dupfix6 claim whose
        missing answer proves nothing, while a stamped row is a
        current build that would have recorded its answer. Never
        raises."""
        key = str(key or "")
        if not key or self._broken:
            return None
        try:
            row = self._row(key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("command claims: last_claim_info failed",
                       exc_info=True)
            return None
        if row is None:
            return None
        return row[0], row[1], row[2]

    # -- the answer proof ---------------------------------------------
    def record_answer(self, key: str, surface: str = "", *,
                      now: float | None = None,
                      build_stamp: str = "") -> None:
        """Record that ``surface`` answered the command ``key``.

        The answer is the proof the failover sweep needs: a
        "down" may stand down only when the owning surface
        provably answered, and a deferred command must never
        fail over onto a command that was already answered.
        ``build_stamp`` names the build that answered ("" =
        pre-dupfix6, unknown). Never raises; a store fault
        degrades to unproven."""
        key = str(key or "")
        if not key or self._answers_broken:
            return
        ts = time.time() if now is None else float(now)
        stamp = str(build_stamp or "")
        with self._lock:
            try:
                if self._stamp_cols.get("command_answers"):
                    self._db.execute(
                        "INSERT INTO command_answers"
                        " (answer_key, surface, answered_at,"
                        " build_stamp)"
                        " VALUES (?, ?, ?, ?)"
                        " ON CONFLICT(answer_key) DO UPDATE SET"
                        " surface = excluded.surface,"
                        " answered_at = excluded.answered_at,"
                        " build_stamp = excluded.build_stamp",
                        (key, str(surface or ""), ts, stamp))
                else:
                    self._db.execute(
                        "INSERT INTO command_answers"
                        " (answer_key, surface, answered_at)"
                        " VALUES (?, ?, ?)"
                        " ON CONFLICT(answer_key) DO UPDATE SET"
                        " surface = excluded.surface,"
                        " answered_at = excluded.answered_at",
                        (key, str(surface or ""), ts))
            except Exception:  # noqa: BLE001 - never eats a turn
                _log.debug("command claims: record_answer failed",
                           exc_info=True)

    def has_answer(self, key: str, *,
                   now: float | None = None) -> bool:
        """True when a surface provably answered ``key`` inside
        the answer window. Never raises; a store fault reads as
        unproven (the sweep then falls back to the claim)."""
        return self.answer_info(key, now=now) is not None

    def answer_info(self, key: str, *,
                    now: float | None = None) -> \
            tuple[str, float, str] | None:
        """(surface, answered_at, build_stamp) for a fresh answer
        on ``key``, or None when no answer is provable inside the
        answer window. Never raises; a store fault reads as
        unproven."""
        key = str(key or "")
        if not key or self._answers_broken:
            return None
        ts = time.time() if now is None else float(now)
        try:
            row = self._answer_row(key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("command claims: has_answer failed",
                       exc_info=True)
            return None
        if row is None:
            return None
        surface, answered_ts, stamp = row
        if ts - answered_ts > ANSWER_WINDOW_S:
            return None
        return surface, answered_ts, stamp

    def claim_expires_at(self, key: str, *,
                         now: float | None = None) -> float:
        """The epoch second the live claim on ``key`` expires,
        or 0.0 when no live claim is held. Never raises."""
        key = str(key or "")
        if not key or self._broken:
            return 0.0
        ts = time.time() if now is None else float(now)
        try:
            row = self._row(key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("command claims: claim_expires_at failed",
                       exc_info=True)
            return 0.0
        if row is None:
            return 0.0
        _holder, held_ts, _stamp = row
        if ts - held_ts > self._window_s:
            return 0.0
        return held_ts + self._window_s


_GROUP_CLAIMS_DDL = """
CREATE TABLE IF NOT EXISTS group_claims (
  group_key TEXT PRIMARY KEY,
  bot_admin INTEGER,
  bot_jid TEXT NOT NULL DEFAULT '',
  updated_at REAL NOT NULL DEFAULT 0
);
"""


class DurableGroupClaimStore:
    """The room's §33 standing, durable in the home store.

    The group surface's JSON store is per-runtime: two runtimes
    on split homes hold SPLIT claim state for one group, and the
    bot's verified admin standing — stamped by whichever runtime
    probed it — never reaches the other surface. This table is
    the same Batch-B seam as the command claims: one row per
    group key, the tri-state bot_admin (1/0/NULL — verified,
    verified-demoted, unproven), the JID of the bot account the
    stamp belongs to, and the stamp time. The group surface
    merges it with its local records (same tri-state rule: True
    wins, then False, then None), so a probe that lands in a
    SHARED home store is one truth for every runtime that reads
    it — and a runtime that restarts keeps the standing instead
    of re-proving it.

    The honest limit, stated here and in the surface: on split
    homes (the live EC2 shape) this table is still per-home —
    it unifies the record's SHAPE and fixes the same-home case,
    but the live split-home arbitration is carried by the
    in-band defer-and-observe channel, not by this table. A
    store fault degrades to "unproven" (None) and is logged —
    claim bookkeeping must not eat a turn.
    """

    def __init__(self, db: Any) -> None:
        self._db = db
        self._lock = threading.Lock()
        self._broken = False
        try:
            self._db.executescript(_GROUP_CLAIMS_DDL)
        except Exception:  # noqa: BLE001 - degraded, never fatal
            _log.warning("group claims: DDL failed; claims degrade "
                         "to unproven", exc_info=True)
            self._broken = True

    def _row(self, group_key: str) -> tuple[Any, str, float] | None:
        row = self._db.query_one(
            "SELECT bot_admin, bot_jid, updated_at FROM group_claims"
            " WHERE group_key = ?", (group_key,))
        if row is None:
            return None
        admin = row["bot_admin"]
        return (None if admin is None else bool(admin),
                str(row["bot_jid"] or ""),
                float(row["updated_at"] or 0))

    def note_bot_admin(self, group_key: str, is_admin: bool,
                       bot_jid: str | None = None) -> None:
        """Stamp the verified standing. A stamp that changes
        nothing (same standing, same JID) does not write. A
        demotion keeps the last known bot JID — the identity is
        still the sibling's, even when its standing lapsed."""
        group_key = str(group_key or "")
        if not group_key or self._broken:
            return
        ts = time.time()
        with self._lock:
            try:
                row = self._row(group_key)
                jid = str(bot_jid or "")
                if row is not None and jid == "":
                    jid = row[1]
                if row is not None and row[0] is bool(is_admin) \
                        and row[1] == jid:
                    return
                self._db.execute(
                    "INSERT INTO group_claims"
                    " (group_key, bot_admin, bot_jid, updated_at)"
                    " VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(group_key) DO UPDATE SET"
                    " bot_admin = excluded.bot_admin,"
                    " bot_jid = excluded.bot_jid,"
                    " updated_at = excluded.updated_at",
                    (group_key, 1 if is_admin else 0, jid, ts))
            except Exception:  # noqa: BLE001 - degraded, never fatal
                _log.warning("group claims: note failed for %s",
                             group_key, exc_info=True)

    def bot_admin(self, group_key: str) -> bool | None:
        """The room's verified bot standing, or None when
        unproven (no record, or a store fault)."""
        group_key = str(group_key or "")
        if not group_key or self._broken:
            return None
        try:
            row = self._row(group_key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("group claims: read failed for %s",
                       group_key, exc_info=True)
            return None
        if row is None:
            return None
        return row[0]

    def record(self, group_key: str) -> dict[str, Any] | None:
        """The whole durable record for the room, or None when
        the room has no durable standing yet."""
        group_key = str(group_key or "")
        if not group_key or self._broken:
            return None
        try:
            row = self._row(group_key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("group claims: read failed for %s",
                       group_key, exc_info=True)
            return None
        if row is None:
            return None
        return {"bot_admin": row[0], "bot_jid": row[1],
                "updated_at": row[2]}


_BOT_IDS_DDL = """
CREATE TABLE IF NOT EXISTS bot_ids (
  platform TEXT NOT NULL,
  bot_id TEXT NOT NULL,
  updated_at REAL NOT NULL DEFAULT 0,
  PRIMARY KEY(platform, bot_id)
);
"""


def register_bot_id(db: Any, platform: str, bot_id: Any) -> None:
    """Record one of Devon's own bot account ids in the shared
    store (dupfix3, 2026-11-12).

    The userbot's peer-bot guard used to learn bot ids ONLY from
    its own settings' bot tokens — and the live userbot carries
    none, so both guards failed together and the DM looped. A bot
    runtime writes its own id here at startup (it knows it from
    its token, before any poll); every runtime reads the set back
    instead of trusting settings alone. Idempotent upsert; never
    raises — a store fault degrades to settings-only, never to a
    broken boot."""
    platform = str(platform or "").strip()
    bot_id = str(bot_id or "").strip()
    if not platform or not bot_id or db is None:
        return
    try:
        db.executescript(_BOT_IDS_DDL)
        db.execute(
            "INSERT INTO bot_ids (platform, bot_id, updated_at)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT(platform, bot_id) DO UPDATE SET"
            " updated_at = excluded.updated_at",
            (platform, bot_id, time.time()))
    except Exception:  # noqa: BLE001 - degraded, never fatal
        _log.debug("bot registry: register failed for %s:%s",
                   platform, bot_id, exc_info=True)


def load_bot_ids(db: Any) -> set[str]:
    """Every bot account id in the shared registry, or empty
    when the store cannot be read. Never raises."""
    if db is None:
        return set()
    try:
        rows = db.query("SELECT bot_id FROM bot_ids")
    except Exception:  # noqa: BLE001 - degraded, never fatal
        _log.debug("bot registry: load failed", exc_info=True)
        return set()
    out: set[str] = set()
    for row in rows or []:
        try:
            value = str(row["bot_id"] or "").strip()
        except Exception:  # noqa: BLE001 - a bad row is skipped
            continue
        if value:
            out.add(value)
    return out


_CONVERSATION_CLAIMS_DDL = """
CREATE TABLE IF NOT EXISTS conversation_claims (
  claim_key TEXT PRIMARY KEY,
  surface TEXT NOT NULL DEFAULT '',
  claimed_at REAL NOT NULL DEFAULT 0
);
"""


class DurableConversationClaimLedger:
    """Cross-surface exactly-once for conversational turns
    (dupfix3, 2026-11-12).

    The command ledger arbitrates commands; conversational replies
    had NO cross-surface equivalent — the reply claims were
    per-runtime in-memory, so a plain-text turn seen by both
    Telegram runtimes was answered by both. This ledger is the
    same Batch-B seam over the shared store: one row per
    (chat, sender, content-hash) turn (see
    :func:`nomorals.agents.partner.reply_claims.reply_content_key`).

    The contract differs from commands in one place: a claim
    repeated by ANY surface inside the window stands down —
    including the surface that took it — because a second
    delivery of the same turn is a redelivery whoever brings
    it. Claims expire after the window (a surface that claimed
    and then crashed mutes its twins for at most the window).
    Atomic across processes (insert-or-nothing, then a
    compare-and-swap steal of an expired row). Never raises: a
    store fault degrades to unclaimed (proceed) and is logged —
    claim bookkeeping must not eat a turn.
    """

    def __init__(self, db: Any, *, window_s: float | None = None) -> None:
        self._db = db
        if window_s is None:
            from .reply_claims import CONTENT_WINDOW_S

            window_s = CONTENT_WINDOW_S
        self._window_s = float(window_s)
        self._lock = threading.Lock()
        self._broken = False
        self._last_sweep = 0.0
        try:
            self._db.executescript(_CONVERSATION_CLAIMS_DDL)
        except Exception:  # noqa: BLE001 - degraded, never fatal
            _log.warning("conversation claims: DDL failed; claims "
                         "degrade to unclaimed", exc_info=True)
            self._broken = True

    def _row(self, key: str) -> tuple[str, float] | None:
        row = self._db.query_one(
            "SELECT surface, claimed_at FROM conversation_claims"
            " WHERE claim_key = ?", (key,))
        if row is None:
            return None
        return str(row["surface"] or ""), float(row["claimed_at"] or 0)

    def _sweep(self, ts: float) -> None:
        """Drop expired rows, throttled — the table stays tiny
        and expired rows are stealable even unswept."""
        if ts - self._last_sweep < 60.0:
            return
        self._last_sweep = ts
        try:
            self._db.execute(
                "DELETE FROM conversation_claims WHERE claimed_at < ?",
                (ts - self._window_s,))
        except Exception:  # noqa: BLE001 - housekeeping only
            _log.debug("conversation claims: sweep failed",
                       exc_info=True)

    def _steal_expired(self, key: str, surface: str, ts: float,
                       held_ts: float) -> bool:
        """Compare-and-swap an expired row to this surface."""
        cursor = self._db.execute(
            "UPDATE conversation_claims SET surface = ?, claimed_at = ?"
            " WHERE claim_key = ? AND claimed_at = ?",
            (surface, ts, key, held_ts))
        return bool(getattr(cursor, "rowcount", 0))

    def claim(self, key: str, surface: str, *,
              now: float | None = None) -> bool:
        """Try to own the conversational turn for ``key``.

        True only when this caller owns the turn — a fresh claim,
        or the previous claim aged out of the window. False when
        ANY surface holds a live claim: stand down silently. An
        empty key is unkeyable and always passes."""
        key = str(key or "")
        surface = str(surface or "")
        if not key or not surface or self._broken:
            return True  # unkeyable / degraded: legacy path
        ts = time.time() if now is None else float(now)
        with self._lock:
            try:
                self._sweep(ts)
                row = self._row(key)
                if row is not None:
                    _holder, held_ts = row
                    if ts - held_ts <= self._window_s:
                        return False
                    if self._steal_expired(key, surface, ts, held_ts):
                        return True
                    row = self._row(key)  # lost the steal race
                    if row is None:
                        return True
                    _holder, held_ts = row
                    return ts - held_ts > self._window_s
                cursor = self._db.execute(
                    "INSERT INTO conversation_claims"
                    " (claim_key, surface, claimed_at)"
                    " VALUES (?, ?, ?)"
                    " ON CONFLICT(claim_key) DO NOTHING",
                    (key, surface, ts))
                if getattr(cursor, "rowcount", 0):
                    return True
                row = self._row(key)  # a twin inserted first
                if row is None:
                    return True
                _holder, held_ts = row
                return ts - held_ts > self._window_s and self._steal_expired(
                    key, surface, ts, held_ts)
            except Exception:  # noqa: BLE001 - never eats a turn
                _log.warning("conversation claims: claim failed for %s; "
                             "proceeding unclaimed", key,
                             exc_info=True)
                return True

    def release(self, key: str) -> None:
        """Drop the claim row for ``key`` (the turn is over).

        The turn is owed its answer: when the reply that claimed
        the turn never reached the chat (a send failure), the claim
        is released so the sender's re-type is a fresh turn, not a
        duplicate the ledger holds as "already answered". Never
        raises — a release failure must not break the reply path.
        """
        key = str(key or "")
        if not key or self._broken:
            return
        with self._lock:
            try:
                self._db.execute(
                    "DELETE FROM conversation_claims WHERE claim_key = ?",
                    (key,))
            except Exception:  # noqa: BLE001 - never breaks a reply
                _log.debug("conversation claims: release failed for %s",
                           key, exc_info=True)

    def claimed_by(self, key: str, *,
                   now: float | None = None) -> str:
        """The surface holding a live claim on ``key``, or \"\"."""
        key = str(key or "")
        if not key or self._broken:
            return ""
        ts = time.time() if now is None else float(now)
        try:
            row = self._row(key)
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("conversation claims: claimed_by failed",
                       exc_info=True)
            return ""
        if row is None:
            return ""
        holder, held_ts = row
        if ts - held_ts > self._window_s:
            return ""
        return holder

    def has_live_claim_in_chat(self, family: str, chat_id: str,
                               surface: str, *,
                               now: float | None = None) -> bool:
        """True when ``surface`` holds a live conversational claim
        on ANY turn in this chat (dupfix4 fix 1): the runtime
        answered here inside the window, so an owner-account post
        arriving now is plausibly the sibling surface's answer to
        that turn — an observation, never a fresh turn. A
        sibling's claim does NOT count: it names the sibling's
        turn, not this runtime's, and eating a fresh owner
        message on it would be the wrong trade. Never raises: a
        probe fault reads as no live claim (the post flows on as
        a turn)."""
        family = str(family or "")
        chat_id = str(chat_id or "")
        surface = str(surface or "")
        if not family or not chat_id or not surface or self._broken:
            return False
        ts = time.time() if now is None else float(now)
        prefix = f"{family}:{chat_id}:"
        escaped = (prefix.replace("\\", "\\\\")
                   .replace("%", "\\%").replace("_", "\\_"))
        try:
            row = self._db.query_one(
                "SELECT 1 FROM conversation_claims"
                " WHERE claim_key LIKE ? ESCAPE '\\'"
                " AND surface = ? AND claimed_at > ?",
                (escaped + "%", surface, ts - self._window_s))
        except Exception:  # noqa: BLE001 - a probe, never fatal
            _log.debug("conversation claims: has_live_claim_in_chat "
                       "failed", exc_info=True)
            return False
        return row is not None
