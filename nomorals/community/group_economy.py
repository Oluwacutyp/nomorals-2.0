"""Group economy: points for real activity, inside one group chat.

Points ("sparks") are **game points only**. They have no monetary
value, are not redeemable for cash, are not transferable outside the
group, and are not a financial asset of any kind. The module says so
in every user-facing string, and the one place real money can appear
— a real prize — is gated behind explicit owner funding (see
:class:`PrizePool`).

Earning:
    Real activity earns: a helpful answer, hosting/attending an event,
    inviting someone who joins *and stays* (the referral signal +
    vesting live in :mod:`nomorals.community.group_growth`; the
    surface records ``invite_joined`` only once a referral vests),
    a daily streak, completing a quest — including the welcome
    chain (period ``"welcome"``, keyed to the member's join epoch).
    Amounts live in :data:`QUESTS` / :data:`EARN_TABLE` as data, not
    scattered magic numbers.

Spending:
    The :data:`STATUS_SHOP` sells status, not power: a shout-out, a
    pinned message, a custom sticker/emoji, a DJ request, a
    party-theme vote, a nickname change. Status costs nothing to
    produce and is worth more than a fake sword — so the shop sells
    exactly that, and nothing pay-to-win.

Ledger hygiene:
    Append-only. Balances are always recomputed from the ledger, so
    every balance is reconstructible. Reversals never delete: a
    reversal is a new entry that references the original, and the
    original stays in the ledger with ``reversed_by`` set.

Transfers + treasury:
    Members can tip each other; the group treasury collects
    contributions and funds group-wide grants (party prizes, shout-out
    pools). Treasury moves are ledger entries too.

Seasons:
    Quarterly reset. Balances zero out via explicit closing entries
    (never deletion); top members carry over badges that survive the
    reset and show on their statement forever.

Anti-abuse:
    One account per verified member (unverified members earn nothing),
    per-period earn caps, and flags for alt farming (many accounts,
    one human-shaped pattern) and collusion (circular tipping rings).

Mining loop — honestly:
    Members can "mine" sparks by claiming. The claim rate decays with
    repeated claims (``MINING_DECAY``), the visible "hashrate" is just
    the member's engagement score (real activity, nothing else), and
    mining mints game points only. No real-world value is created or
    promised, ever.

Isolation: stdlib + ``nomorals.core`` only. No owner data, no
connectors, no accounts. Participants are group-local ids.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from .group_growth import WELCOME_CHAIN, welcome_quest_id

try:
    import fcntl
except ImportError:  # Windows (the EC2 host) — msvcrt instead
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # POSIX — fcntl instead
    msvcrt = None  # type: ignore[assignment]

_log = get_logger("nomorals.community.group_economy")

__all__ = [
    "POINTS_NAME", "CURRENCY_DISCLAIMER", "EARN_TABLE", "QUESTS", "STATUS_SHOP",
    "BANK_PREFIX", "JACKPOT_MEMBER", "DAILY_BASE", "DAILY_STREAK_STEP",
    "GROUP_QUESTS", "SLOTS_REELS", "SLOTS_TRIPLE",
    "SLOTS_PAIR_PAYS",
    "EARN_CAPS", "MINING_BASE_RATE", "MINING_DECAY", "MINING_CLAIM_COOLDOWN_S",
    "LedgerEntry", "GroupEconomy", "GroupEconomyError", "PrizePool",
    "EconomyPersistenceError", "BankBlacklistedError",
    "HEIST_RULES_VERSION", "BLACKLIST_FIRST_H", "BLACKLIST_REPEAT_H",
    "season_key", "current_season",
    "format_statement", "canonical_member_key",
]

#: The unit. Always "sparks" in user-facing text — never "coins" (which
#: reads as currency) and never anything that sounds like money.
POINTS_NAME = "sparks"

#: The honesty line, reused by every user-facing render in this module.
CURRENCY_DISCLAIMER = (
    "Sparks are game points only. They have no monetary value, "
    "are not redeemable for cash, and are not a financial asset."
)

#: Fixed earn amounts per real activity. Data, not code paths.
EARN_TABLE: dict[str, int] = {
    "helpful_answer": 15,   # a member's answer marked helpful
    "event_host": 40,       # hosted a group event / party
    "event_attend": 10,     # showed up (RSVP yes + attended)
    "streak_day": 5,        # one more day on a daily streak
    "trivia_win": 10,       # party trivia correct answer (base)
    # Signal-backed (restored 2026-12-11): the inviter signal now
    # exists — join-message adder, per-member referral invite links
    # (named ref:<code>), and chat_member updates carrying the link
    # (telegram.py meta). The surface must record this ONLY when a
    # referral vests (group_growth.referral_transition == "pay"):
    # record_activity pays immediately, so recording at raw join
    # would pay for drive-by joins the vesting exists to refuse.
    "invite_joined": 25,    # invited someone who joined and stayed
    "quest": 0,             # quests pay their own table amount (see QUESTS)
    "mining_claim": 0,      # mining pays the decaying claim rate
}

#: Per-group economy limits (``economy_limits`` store, per group).
#: Every limit is OPTIONAL — None means unlimited, and unlimited is
#: the default (user rule 2026-12-09: no hard caps; any limit that
#: remains must be user-configurable with unlimited as the default).
#: ``EARN_CAPS`` below is kept as the legacy shape for readers/tests
#: that reference it — the live enforcement reads the per-group
#: limits, which default to no caps at all.
LIMIT_KEYS: tuple[str, ...] = (
    "earn_daily", "earn_weekly", "rob_max", "work_max",
    "daily_streak_cap", "issuance_throttle", "game_double_mint",
    # the token-economy caps live here too, so one /gsettings
    # surface governs every ledger in the group.
    "token_earn_daily", "token_earn_weekly",
    "token_transfer_daily", "token_transfer_weekly",
    "token_velocity_earns", "token_velocity_transfers",
)
LIMIT_DEFAULTS: dict[str, Any] = {
    "earn_daily": None, "earn_weekly": None, "rob_max": None,
    "work_max": None, "daily_streak_cap": None,
    "issuance_throttle": False,  # the halving faucet: off by default
    "game_double_mint": True,    # wins pay coins AND sparks: on
    # token caps: all unlimited by default (None = no cap) — a cap
    # only exists when the group's admins set one.
    "token_earn_daily": None, "token_earn_weekly": None,
    "token_transfer_daily": None, "token_transfer_weekly": None,
    "token_velocity_earns": None, "token_velocity_transfers": None,
}

#: Per-member earn caps per period. Caps count real earns (quests,
#: activity, mining) — not transfers in, not treasury grants.
#: Legacy defaults only — see LIMITS above for the live values.
EARN_CAPS: dict[str, int] = {"daily": 200, "weekly": 800}

#: Bank vaults + jackpot live under pseudo-members, the treasury's
#: own trick ("" is the treasury) generalized: "bank:<id>" is one
#: member's vault (safe from robbery — rob takes wallet only) and
#: "jackpot:" is the shared pot gambling losses feed.  Pseudo
#: members never appear in holder statistics or leaderboards.
BANK_PREFIX = "bank:"
JACKPOT_MEMBER = "jackpot:"

#: The daily claim (Empire-loop staple): once per day, streaks
#: grow the amount modestly — showing up is the faucet's front door.
#: The streak bonus cap is per-group (``daily_streak_cap`` in the
#: group limits, unlimited by default) — the old module constant
#: ``DAILY_STREAK_CAP = 25`` only ever fed a stale display string
#: and was deleted in slice 29; the live enforcement is in
#: ``social/chat/group_surface.py`` (``daily_claim``).
DAILY_BASE = 25
DAILY_STREAK_STEP = 2

#: Group quests: COLLECTIVE goals over the whole group's activity
#: in the period (DESIGN §5).  Completion mints the bonus into the
#: treasury — the country rewarding itself for being alive.
GROUP_QUESTS: dict[str, dict[str, Any]] = {
    "chat_week": {"name": "Loud Week", "measure": "messages",
                  "period": "weekly", "need": 500, "bonus": 200,
                  "blurb": "500 messages group-wide this week"},
    "earn_week": {"name": "Working Country", "measure": "earned",
                  "period": "weekly", "need": 2000, "bonus": 250,
                  "blurb": "2,000 sparks earned group-wide this week"},
    "show_up_week": {"name": "Full House", "measure": "attends",
                     "period": "weekly", "need": 10, "bonus": 150,
                     "blurb": "10 event attendances this week"},
}

#: Slots: weighted reels + three-of-a-kind multipliers.  Expected
#: return is below the bet by design — gambling is a SINK with a
#: jackpot dream attached, not a faucet.
SLOTS_REELS: list[tuple[str, int]] = [
    ("🍒", 30), ("🍋", 25), ("🔔", 20), ("⭐", 15), ("💎", 7),
    ("7️⃣", 3)]
SLOTS_TRIPLE: dict[str, int] = {
    "🍒": 3, "🍋": 4, "🔔": 6, "⭐": 10, "💎": 25, "7️⃣": 77}
SLOTS_PAIR_PAYS = 1  # any pair returns the bet (push)

#: Quest table: id → (name, period, activity kind, count needed, reward).
#: ``period`` is "daily", "weekly", or "welcome"; a quest is
#: claimable once per period. "welcome" is the join-epoch period:
#: the welcome chain (group_growth.WELCOME_CHAIN, mirrored below as
#: welcome_<step>) counts activity since the member joined and is
#: claimable once ever, in chain order.
QUESTS: dict[str, dict[str, Any]] = {
    "helpful_3": {"name": "Helpful Hands", "period": "daily",
                  "kind": "helpful_answer", "need": 3, "reward": 30,
                  "blurb": "3 helpful answers in a day"},
    # Signal-backed like its earn entry: completes only when the
    # surface records invite_joined at referral vesting.
    "invite_1": {"name": "Bring a Friend", "period": "weekly",
                 "kind": "invite_joined", "need": 1, "reward": 25,
                 "blurb": "Invite someone who joins and stays"},
    "streak_7": {"name": "Week Warrior", "period": "weekly",
                 "kind": "streak_day", "need": 7, "reward": 50,
                 "blurb": "Active 7 days in a week"},
    "event_2": {"name": "Show Up", "period": "weekly",
                "kind": "event_attend", "need": 2, "reward": 40,
                "blurb": "Attend 2 events in a week"},
    "quest_master": {"name": "Quest Master", "period": "weekly",
                     "kind": "quest", "need": 3, "reward": 100,
                     "blurb": "Finish 3 quests in a week"},
}
# The welcome chain, mirrored from the growth organ so the chain
# definition lives in exactly one place. Insertion order is chain
# order — quest_progress/claim_quest lock a step until every
# earlier welcome step is complete.
for _step in WELCOME_CHAIN:
    QUESTS[welcome_quest_id(_step["id"])] = {
        "name": _step["name"], "period": "welcome",
        "kind": _step["kind"], "need": _step["need"],
        "reward": _step["reward"], "blurb": _step["blurb"],
        "welcome_step": _step["id"]}
del _step

#: Status shop: id → (name, cost, blurb). Status, not power.
STATUS_SHOP: dict[str, dict[str, Any]] = {
    "shout_out": {"name": "Shout-out", "cost": 30,
                  "blurb": "The bot shouts you out in the group"},
    "pinned_message": {"name": "Pinned Message", "cost": 60,
                       "blurb": "Your message pinned for 24h"},
    # custom_sticker + custom_emoji + party_theme_vote RELISTED
    # 2026-12-11 (were delisted "no consumer"): the sticker maker
    # (expression.create_emoji_sticker) and the custom-emoji set
    # (expression.CustomEmojiRegistry + Telegram pack) are real
    # systems the shop now buys into, and party theme votes are
    # real ballots in parties.PartyStore that the next party
    # takes as its theme. All three need an argument — the
    # handler refuses before charging when it is missing.
    "custom_sticker": {"name": "Custom Sticker", "cost": 80,
                       "blurb": "A sticker made from your words, "
                                "sent in the group "
                                "(buy as: gshop buy custom_sticker "
                                "<what it should be>)",
                       "needs_arg": True},
    "custom_emoji": {"name": "Custom Emoji", "cost": 80,
                     "blurb": "A custom emoji in your honour, made "
                              "and registered for real "
                              "(buy as: gshop buy custom_emoji "
                              "<what it should be>)",
                     "needs_arg": True},
    "party_theme_vote": {"name": "Party Theme Vote", "cost": 40,
                         "blurb": "Your theme pick counts double "
                                  "for the next party "
                                  "(buy as: gshop buy party_theme_vote "
                                  "<theme>)",
                         "needs_arg": True},
    "dj_request": {"name": "DJ Request", "cost": 50,
                   "blurb": "Your track jumps the live party queue "
                            "(buy as: gshop buy dj_request <track>)",
                   "needs_arg": True},
    "nickname_change": {"name": "Nickname Change", "cost": 20,
                        "blurb": "A new group nickname for a week "
                                 "(buy as: gshop buy nickname_change "
                                 "<name>)",
                        "needs_arg": True},
}

#: Mining: first claim of the day pays this; each further claim that day
#: pays ``rate * MINING_DECAY ** claims_today`` (floor 1).
MINING_BASE_RATE = 10
MINING_DECAY = 0.85
MINING_CLAIM_COOLDOWN_S = 60.0  # seconds between claims — no claim spam

#: Anti-abuse: flags when a member's circular tipping volume passes this
#: in a rolling 24h window, or when too many accounts share one fingerprint.
COLLUSION_VOLUME_24H = 500
ALT_FARMING_ACCOUNTS = 3

_DATA_DIR = Path.home() / ".devon" / "community" / "group_economy"


def season_key(ts: float | None = None) -> str:
    """Quarterly season key, e.g. ``"2026-Q4"``."""
    t = time.localtime(ts if ts is not None else time.time())
    return f"{t.tm_year}-Q{(t.tm_mon - 1) // 3 + 1}"


def current_season(ts: float | None = None) -> str:
    return season_key(ts)


def _period_key(period: str, ts: float) -> str:
    """The claim-bucket key for a period at ``ts``.

    daily/weekly bucket by calendar. ``"welcome"`` buckets by join
    epoch: the caller passes the member's join timestamp (not
    ``now``), so the key is stable for the member's whole life in
    the group and the chain pays once ever. An unknown join epoch
    (0 — a member who predates join records) buckets as
    ``welcome:0`` and counts all their activity."""
    if period == "welcome":
        return f"welcome:{int(ts or 0)}"
    t = time.localtime(ts)
    if period == "daily":
        return time.strftime("%Y-%m-%d", t)
    # weekly: ISO year-week — stable across month boundaries
    return f"{t.tm_year}-W{time.strftime('%V', t)}"


# ── ledger ───────────────────────────────────────────────────────────────


class GroupEconomyError(RuntimeError):
    """The group's ledger exists but cannot be read.  Raised,
    never swallowed into an empty balance: a corrupt ledger
    freezes the economy (see GroupSurface) rather than losing
    the group's money history to the next append."""


class EconomyPersistenceError(GroupEconomyError):
    """A state write failed (disk full, replace refused, …).

    Raised to the caller — never logged-and-forgotten — so no
    command can report a success the disk never took (doc 3,
    finding B). The operation that raised it did NOT commit: the
    pre-operation file is intact because every save is a
    write-temp-then-replace."""


class BankBlacklistedError(GroupEconomyError):
    """A credit into a blacklisted member's bank vault, refused
    AT the bank operation (doc 4 §C).

    The blacklist binds the vault, not the chat command: every
    route that can land sparks in a member's vault funnels
    through the paired-move machinery, and the machinery itself
    raises this. Carries the case reference and the lift time
    so the surface can state the terms instead of mumbling
    "deposit failed"."""

    def __init__(self, member: str, case_id: str,
                 until: float) -> None:
        super().__init__(
            f"bank deposits for {member} are blacklisted under "
            f"case {case_id} until {until}")
        self.member = member
        self.case_id = case_id
        self.until = float(until)


#: The consequence rules a heist case is settled under, stamped
#: on the case at open (doc 4 §A: group + RULES VERSION ride the
#: record). A later rules change never rewrites what an old
#: case says it was settled by.
HEIST_RULES_VERSION = "heist-rules-1"

#: Bank-deposit blacklist windows (owner's ruling on doc 4,
#: 2026-11-08): 48h from the bust for a first conviction, 96h
#: on a repeat bust — then the blacklist lifts on its own.
#: No fee, no pardon step, no permanent list.
BLACKLIST_FIRST_H = 48
BLACKLIST_REPEAT_H = 96


# ── cross-process writer lock (finding C) ─────────────────────────
#
# One lock file per group directory serializes every writer —
# across GroupEconomy instances AND across processes. A bare
# threading.Lock cannot do that (the audit's lost-update probe used
# two instances), and atomic file replacement alone does not make
# a read-modify-write transaction atomic.

_fallback_locks: dict[str, threading.Lock] = {}
_fallback_locks_guard = threading.Lock()


def _acquire_file_lock(fd: int, lock_path: Path) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX)
    elif msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    else:  # neither primitive: process-local fallback (named, not silent)
        key = str(lock_path)
        with _fallback_locks_guard:
            lock = _fallback_locks.setdefault(key, threading.Lock())
        lock.acquire()
        _fallback_held[threading.get_ident()] = (key, lock)


def _release_file_lock(fd: int, lock_path: Path) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        held = _fallback_held.pop(threading.get_ident(), None)
        if held is not None:
            held[1].release()


_fallback_held: dict[int, tuple[str, threading.Lock]] = {}


@contextlib.contextmanager
def _locked_path(lock_path: Path):
    """Hold the OS file lock at ``lock_path`` for the block."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        _acquire_file_lock(fd, lock_path)
        try:
            yield
        finally:
            _release_file_lock(fd, lock_path)
    finally:
        os.close(fd)


@dataclass
class LedgerEntry:
    """One append-only ledger line. Nothing here is ever deleted."""

    id: str = ""
    group_id: str = ""
    member: str = ""  # "" = the group treasury
    kind: str = ""  # earn | spend | transfer_out | transfer_in | treasury_in |
    # treasury_out | reversal | season_close | badge | mining | wager |
    # convert
    amount: int = 0  # signed: + earns, - spends
    reason: str = ""
    ref: str = ""  # quest id / entry id / party id that caused this
    season: str = ""
    ts: float = 0.0
    reversed_by: str = ""  # reversal entry id, when this entry was reversed
    reverses: str = ""  # original entry id, when this entry IS a reversal
    #: Operation identity (finding D): every leg of one logical
    #: operation carries the same caller-supplied ``op_id``. A retry
    #: with the same op_id finds these legs and returns the original
    #: receipt instead of moving the money twice. Empty = the
    #: caller supplied no identity (legacy behavior).
    op_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LedgerEntry":
        return cls(
            id=str(data.get("id", "")),
            group_id=str(data.get("group_id", "")),
            member=str(data.get("member", "")),
            kind=str(data.get("kind", "")),
            amount=int(data.get("amount") or 0),
            reason=str(data.get("reason", "")),
            ref=str(data.get("ref", "")),
            season=str(data.get("season", "")),
            ts=float(data.get("ts") or 0.0),
            reversed_by=str(data.get("reversed_by", "")),
            reverses=str(data.get("reverses", "")),
            op_id=str(data.get("op_id", "")),
        )


def canonical_member_key(member: Any) -> str:
    """One person, one economy identity — across surface spellings.

    Wave-22 root fix: the same human arriving as
    ``12345@s.whatsapp.net``, ``12345@c.us``, ``12345:4@s.whatsapp.net``
    (device suffix), ``+12345`` and bare ``12345`` was five economy
    members: five mining cooldowns, five decaying-rate ladders,
    five earn caps, split balances.  Phone-JID spellings collapse
    to the bare digits.  A WhatsApp LID (``12345@lid``) does NOT
    collapse into the phone digits: a LID is an opaque id whose
    link to a phone number is known only to the member registry,
    so it keeps its own ``lid:`` namespace — merging it by digits
    could fuse two different people, and an unknown link stays
    labelled unknown rather than guessed.  Pseudo-members
    (``bank:…``, ``jackpot:``) and plain ids pass through.
    """
    text = str(member or "").strip()
    if not text:
        return ""
    low = text.lower()
    for suffix in ("@s.whatsapp.net", "@c.us"):
        if low.endswith(suffix):
            local = text[: -len(suffix)].split(":", 1)[0]
            digits = "".join(c for c in local if c.isdigit())
            return digits or text
    if low.endswith("@lid"):
        local = text[:-4].split(":", 1)[0]
        digits = "".join(c for c in local if c.isdigit())
        return f"lid:{digits}" if digits else text
    if text.startswith("+") and text[1:].replace(" ", "").isdigit():
        return "".join(c for c in text if c.isdigit())
    return text


def _same_member(a: Any, b: Any) -> bool:
    return canonical_member_key(a) == canonical_member_key(b)



class GroupEconomy:
    """Group ledger + quests + shop + treasury + seasons + mining.

    All state is one JSON file per group under
    ``~/.devon/community/group_economy/``: ``ledger``, ``activities``,
    ``badges``, ``flags``, ``verified``, ``prizes``, ``mining``.
    """

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR
        #: Per-thread stack of groups this instance currently holds
        #: the writer lock for — the lock is reentrant within a
        #: thread so a public operation can wrap its whole body
        #: while the primitives it calls lock again underneath.
        self._lock_local = threading.local()

    # ── persistence ──
    def _group_dir(self, group_id: str) -> Path:
        # Collision-proof stem (department.safe_group_stem).
        # Wave-22 root fix: the lossy sanitizer mapped
        # "telegram:-100123" and "telegram_-100123" to ONE
        # directory — two tenants sharing one ledger, balances
        # and mining state — and ".." escaped the data dir
        # entirely.  Canonical platform:chat keys keep their
        # historical stem, so existing data stays put.
        from .department import safe_group_stem

        return self.data_dir / safe_group_stem(str(group_id))

    def _legacy_group_dir(self, group_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in ("_", "-", ".")
                       else "_" for c in str(group_id)).strip("_") \
            or "group"
        if safe in (".", ".."):
            # The legacy path for these escaped the data dir;
            # never read or write there again.
            return self._group_dir(group_id)
        return self.data_dir / safe

    def _path(self, group_id: str, name: str) -> Path:
        return self._group_dir(group_id) / f"{name}.json"

    def _read_path(self, group_id: str, name: str) -> Path:
        """New-stem path, else the pre-fix legacy file (migrated
        on next save) — unless that folder carries a stem-v2
        marker, meaning it is another key's new-format data and
        must never be legacy-read by this tenant."""
        path = self._path(group_id, name)
        if not path.exists():
            legacy = self._legacy_group_dir(group_id) / f"{name}.json"
            if legacy != path and legacy.exists() and not (
                    legacy.parent / ".stem-v2").exists():
                return legacy
        return path

    @contextlib.contextmanager
    def _locked(self, group_id: str):
        """Serialize all writers of one group's state (finding C).

        The balance check and every leg it authorizes run inside
        one hold, so two instances/processes can no longer
        read-modify-write over each other. The lock file carries
        no state; it only names the group directory's turn.
        """
        stack: list[str] = getattr(self._lock_local, "stack", None) \
            or []
        self._lock_local.stack = stack
        if group_id in stack:
            stack.append(group_id)
            try:
                yield
            finally:
                stack.pop()
            return
        with _locked_path(self._group_dir(group_id) / "economy.lock"):
            stack.append(group_id)
            try:
                yield
            finally:
                stack.pop()

    def read_state_files(self, group_id: str
                         ) -> tuple[dict[str, Any], dict[str, str]]:
        """The group's whole state-file set for backup: ({name:
        parsed JSON}, {name: reason} for files that would not
        parse). Never raises for a bad file — the caller reports
        the unreadable names instead of silently dropping them.
        The lock file is not state and is never returned."""
        out: dict[str, Any] = {}
        unreadable: dict[str, str] = {}
        gdir = self._group_dir(group_id)
        paths = {p.stem: p for p in gdir.glob("*.json")} \
            if gdir.exists() else {}
        legacy_dir = self._legacy_group_dir(group_id)
        if legacy_dir != gdir and legacy_dir.exists() and not (
                legacy_dir / ".stem-v2").exists():
            for p in legacy_dir.glob("*.json"):
                paths.setdefault(p.stem, p)
        if not paths:
            return out, unreadable
        for path in sorted(paths.values()):
            name = path.stem
            try:
                out[name] = json.loads(
                    path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                unreadable[name] = str(exc)
        return out, unreadable

    def write_state_files(self, group_id: str,
                          files: dict[str, Any]) -> None:
        """Replace the group's state-file set exactly with `files`
        (a restore): files present now but absent from `files`
        are removed, every file is written temp-then-replace under
        the group's writer lock. Names are validated — an unsafe
        name refuses the whole write, nothing half-applied. The
        lock file is never touched."""
        for name in files:
            if (not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$",
                             str(name))
                    or ".." in str(name)):
                raise EconomyPersistenceError(
                    f"refusing to write unsafe economy file name "
                    f"{name!r} for {group_id}")
        with self._locked(group_id):
            gdir = self._group_dir(group_id)
            gdir.mkdir(parents=True, exist_ok=True)
            for path in sorted(gdir.glob("*.json")):
                if path.stem not in files:
                    try:
                        path.unlink()
                    except OSError as exc:
                        raise EconomyPersistenceError(
                            f"group economy restore failed for "
                            f"{group_id}/{path.stem}: {exc} — the "
                            "operation was not committed") from exc
            for name in sorted(files):
                self._save_json(group_id, name, files[name])

    def _load_json(self, group_id: str, name: str, default: Any) -> Any:
        try:
            return json.loads(self._read_path(group_id, name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    def _save_json(self, group_id: str, name: str, data: Any) -> None:
        """Persist one state file — or raise (finding B).

        A failed save is an :class:`EconomyPersistenceError` at the
        caller, never a warning line under a success report. The
        write is temp-then-replace, so a failure leaves the previous
        good file untouched: the operation did not commit."""
        try:
            path = self._path(group_id, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            raise EconomyPersistenceError(
                f"group economy save failed for {group_id}/{name}: "
                f"{exc} — the operation was not committed") from exc
        # Stem-v2 marker: this folder is new-format data for
        # exactly this key; a colliding key whose legacy stem
        # equals this folder must not legacy-read it.
        try:
            (path.parent / ".stem-v2").write_text(
                str(group_id), encoding="utf-8")
        except OSError:
            _log.warning("economy stem-v2 marker write failed "
                         "for %s", group_id)

    # ── per-group economy limits (2026-12-11) ─────────────────────
    # Every limit is opt-in: None = unlimited, and unlimited is the
    # default. Stored in the group's own ``economy_limits`` file so
    # each group tunes its own economy; /gsettings economy_limits
    # reads and writes them.

    def get_limits(self, group_id: str) -> dict[str, Any]:
        stored = self._load_json(group_id, "economy_limits", {}) or {}
        out = dict(LIMIT_DEFAULTS)
        for key in LIMIT_KEYS:
            if key in stored:
                out[key] = stored[key]
        return out

    def set_limit(self, group_id: str, key: str,
                  value: Any) -> dict[str, Any] | None:
        """Set one limit (None = unlimited). Returns the new limits
        dict, or None for an unknown key."""
        if key not in LIMIT_KEYS:
            return None
        stored = self._load_json(group_id, "economy_limits", {}) or {}
        stored[key] = value
        self._save_json(group_id, "economy_limits", stored)
        return self.get_limits(group_id)

    def limit(self, group_id: str, key: str) -> Any:
        return self.get_limits(group_id).get(key)

    # ── nicknames (status shop: nickname_change) ───────────────────
    # A bought nickname rides the member's label on group boards for
    # a week, then falls off on its own. Stored here, applied in the
    # surface's _member_label.

    def set_nickname(self, group_id: str, member: str, name: str,
                     days: int = 7, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        nicks = self._load_json(group_id, "nicknames", {}) or {}
        nicks[member] = {"name": (name or "").strip()[:40],
                         "until": now + max(1, days) * 86400}
        self._save_json(group_id, "nicknames", nicks)

    def nickname(self, group_id: str, member: str,
                 now: float | None = None) -> str:
        now = now if now is not None else time.time()
        nicks = self._load_json(group_id, "nicknames", {}) or {}
        rec = nicks.get(member) or {}
        if rec and float(rec.get("until") or 0) > now:
            return str(rec.get("name") or "")
        return ""

    def _ledger(self, group_id: str) -> list[LedgerEntry]:
        # The ledger is the money: an existing-but-unreadable
        # ledger file is NOT an empty ledger.  Reading it as empty
        # would let the next append overwrite the group's whole
        # history with a single entry — unreadable raises, and the
        # caller freezes economy writes instead (DESIGN §5
        # integrity).  A missing file is a fresh group: empty.
        path = self._read_path(group_id, "ledger")
        raw: Any = []
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise GroupEconomyError(
                    f"group ledger for {group_id} is unreadable "
                    f"({type(exc).__name__}: {exc}) — refusing to "
                    f"treat it as empty") from exc
            if not isinstance(raw, list):
                raise GroupEconomyError(
                    f"group ledger for {group_id} is not a list — "
                    f"refusing to treat it as empty")
        out: list[LedgerEntry] = []
        for item in raw or []:
            try:
                e = LedgerEntry.from_dict(item)
                # Tenant filter: a legacy file shared by a
                # colliding pair never serves the other group's
                # entries.  Entries with no group recorded are
                # pre-tagging history and stay readable.
                if e.id and e.group_id in ("", group_id):
                    out.append(e)
            except (TypeError, ValueError, AttributeError):
                continue
        return out

    def _save_ledger(self, group_id: str, entries: list[LedgerEntry]) -> None:
        self._save_json(group_id, "ledger", [e.to_dict() for e in entries])

    def _append(self, group_id: str, entry: LedgerEntry) -> LedgerEntry:
        self._append_many(group_id, [entry])
        return entry

    def _append_many(self, group_id: str,
                     new_entries: list[LedgerEntry]) -> list[LedgerEntry]:
        """Commit a whole operation's legs in ONE save (finding D).

        The ledger is loaded once, every leg appended in memory,
        and the file replaced once — under the group writer lock.
        A crash or write failure anywhere leaves either the whole
        operation or none of it; the old per-leg appends could
        strand half a transfer.
        """
        with self._locked(group_id):
            entries = self._ledger(group_id)
            entries.extend(new_entries)
            self._save_ledger(group_id, entries)
        return new_entries

    def _new_entry(self, group_id: str, member: str, kind: str, amount: int,
                   reason: str, ref: str = "", ts: float | None = None,
                   reverses: str = "", op_id: str = "") -> LedgerEntry:
        now = ts if ts is not None else time.time()
        return LedgerEntry(
            id="led_" + new_short_id(), group_id=group_id, member=member,
            kind=kind, amount=int(amount), reason=(reason or "")[:300],
            ref=(ref or "")[:120], season=season_key(now), ts=now,
            reverses=reverses, op_id=op_id)

    def _receipt(self, group_id: str, op_id: str,
                 expected_legs: int) -> list[LedgerEntry]:
        """The recorded legs of a previous operation (finding D).

        Empty when this op_id never ran. A PARTIAL set — a legacy
        crash between legs — raises: it must be reconciled by a
        human, never completed silently or reported as whole.
        """
        if not op_id:
            return []
        found = [e for e in self._ledger(group_id) if e.op_id == op_id]
        if not found:
            return []
        if len(found) != expected_legs:
            raise GroupEconomyError(
                f"operation {op_id!r} in group {group_id} is "
                f"partially recorded ({len(found)} of "
                f"{expected_legs} legs) — refusing to repeat or "
                "complete it silently; reconcile the ledger first")
        return found

    def _resolve_op_id(self, group_id: str, op_id: str,
                       shape: list[tuple[str, str, int, str]],
                       expected_legs: int) -> str:
        """Resolve a caller-supplied operation identity against
        the ledger (finding D, completed for platform-shaped
        identities).

        ``shape`` is the (member, kind, amount, ref) legs the
        operation is about to append. Three verdicts:

        - the id is unused → it stands;
        - the id's recorded legs MATCH the shape → a retry of
          the same operation: the id stands, and the caller's
          receipt check answers it without moving money again;
        - the id's recorded legs DIFFER → the identity was
          reused for a different operation. Platform message ids
          make this real, not theoretical: every button tap on
          one card shares the card's message id, and an edited
          message keeps its id under new text. Answering with
          the old receipt would report money that never moved
          (a false success); refusing would break a legitimate
          second tap. The operation takes the first free
          suffixed id (``<id>#2``, ``<id>#3``, …), executes
          honestly, and its own retries dedupe against the
          suffix.

        A PARTIAL recorded set under any candidate raises, as
        :meth:`_receipt` does: half an operation is reconciled
        by a human, never routed around. Callers hold the group
        writer lock, so resolve → receipt → append is one
        atomic decision."""
        if not op_id:
            return ""
        candidate = op_id
        suffix = 1
        while True:
            found = self._receipt(group_id, candidate,
                                  expected_legs)
            if not found:
                return candidate
            have = [(e.member, e.kind, e.amount, e.ref)
                    for e in found]
            if have == list(shape):
                return candidate
            suffix += 1
            candidate = f"{op_id}#{suffix}"

    def _post_commit(self, fn: Any, *args: Any) -> None:
        """Run post-commit bookkeeping (abuse checks).

        The operation has already committed. A persistence failure
        here must NOT be reported as the operation failing — that
        lie would invite a duplicate retry of money that already
        moved. It is logged at error level instead: visible and
        named, in the one place the distinction is documented.
        """
        try:
            fn(*args)
        except EconomyPersistenceError as exc:
            _log.error("post-commit bookkeeping failed: %s", exc)

    # ── balances: always recomputed from the ledger ──
    def balance(self, group_id: str, member: str) -> int:
        """Balance reconstructed from the ledger — the only source of truth."""
        return sum(e.amount for e in self._ledger(group_id)
                   if _same_member(e.member, member))

    def balances(self, group_id: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self._ledger(group_id):
            key = canonical_member_key(e.member)
            out[key] = out.get(key, 0) + e.amount
        return {m: b for m, b in out.items() if b != 0}

    def verify(self, group_id: str) -> dict[str, Any]:
        """Recompute every balance from scratch; report the ledger size.

        There is no second source of truth to disagree with — verification
        is "recompute and show your work", which is what makes a balance
        disputable in the member's favour.
        """
        entries = self._ledger(group_id)
        return {"entries": len(entries),
                "balances": self.balances(group_id),
                "reversed": sum(1 for e in entries if e.reversed_by),
                "reconstructible": True}

    def statement(self, group_id: str, member: str) -> dict[str, Any]:
        """Per-member statement: entries + balance + badges + disclaimer."""
        entries = [e for e in self._ledger(group_id)
                   if _same_member(e.member, member)]
        return {
            "member": member,
            "balance": sum(e.amount for e in entries),
            "entries": [e.to_dict() for e in sorted(entries, key=lambda e: e.ts)],
            "badges": self.badges(group_id, member),
            "disclaimer": CURRENCY_DISCLAIMER,
        }

    # ── verification (one account per verified member) ──
    def verify_member(self, group_id: str, member: str,
                      fingerprint: str = "") -> bool:
        """Mark a member verified. ``fingerprint`` is a group-local
        device/join fingerprint the host supplies — used only for
        alt-farming detection, never stored outside the group file."""
        with self._locked(group_id):
            verified = self._load_json(group_id, "verified", {}) or {}
            verified[str(member)] = {"fingerprint": hashlib.sha256(
                str(fingerprint or member).encode()).hexdigest()[:16],
                "at": time.time()}
            self._save_json(group_id, "verified", verified)
            # The verification has committed above; the alt-farming
            # check's flag bookkeeping is post-commit.
            self._post_commit(self._check_alt_farming, group_id)
            return True

    def is_verified(self, group_id: str, member: str) -> bool:
        verified = self._load_json(group_id, "verified", {}) or {}
        return any(_same_member(k, member) for k in verified)

    # ── earning ──
    def _earned_in_period(self, group_id: str, member: str,
                          period: str, now: float) -> int:
        """Earns (earn/mining/quest kinds) in this daily/weekly period."""
        key = _period_key(period, now)
        total = 0
        for e in self._ledger(group_id):
            if not _same_member(e.member, member) or e.amount <= 0:
                continue
            if e.kind not in ("earn", "mining"):
                continue
            if _period_key(period, e.ts) == key:
                total += e.amount
        return total

    def award(self, group_id: str, member: str, amount: int, reason: str,
              ref: str = "", *, kind: str = "earn",
              now: float | None = None,
              op_id: str = "") -> LedgerEntry | None:
        """Credit points for real activity. Returns None when blocked.

        Blocked when: unverified member, non-positive amount, or a
        per-group earn cap (daily / weekly) the GROUP set would be
        exceeded. Caps are enforced here, in the one place all earns
        flow through — and they are opt-in: unset means unlimited
        (user rule 2026-12-09). With ``op_id``, a retry returns the
        ORIGINAL entry — the receipt — before any cap check: the
        award already happened, so it is never paid twice and never
        re-judged.
        """
        now = now if now is not None else time.time()
        amount = int(amount)
        if amount <= 0 or not member:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return found[0]
            if not self.is_verified(group_id, member):
                return None
            limits = self.get_limits(group_id)
            for period, key in (("daily", "earn_daily"),
                                ("weekly", "earn_weekly")):
                cap = limits.get(key)
                if cap is None:
                    continue  # unlimited — the default
                if self._earned_in_period(group_id, member, period, now) + amount > int(cap):
                    self._flag(group_id, member, f"earn_cap_{period}",
                               f"earn of {amount} would exceed {period} cap {cap}")
                    return None
            return self._append(group_id, self._new_entry(
                group_id, member, kind, amount, reason, ref=ref, ts=now,
                op_id=op_id))

    # ── wagering (games): the member's own money, both ways ──
    # Wager movements are NOT earns: no caps, no faucet.  A debit is
    # balance-checked and atomic (insufficient -> None, nothing
    # moves); a credit is a stake returning or winnings paid.  Both
    # journal as kind "wager" so statements show the game's legs.

    def wager_debit(self, group_id: str, member: str, amount: int,
                    reason: str, ref: str = "",
                    now: float | None = None,
                    op_id: str = "") -> LedgerEntry | None:
        """Escrow ``amount`` from the member's wallet for a game
        wager.  Returns None — moving nothing — when the balance
        cannot cover it."""
        amount = int(amount)
        if amount <= 0 or not member:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return found[0]
            if self.balance(group_id, member) < amount:
                return None
            return self._append(group_id, self._new_entry(
                group_id, member, "wager", -amount, reason, ref=ref,
                ts=now, op_id=op_id))

    def wager_credit(self, group_id: str, member: str, amount: int,
                     reason: str, ref: str = "",
                     now: float | None = None,
                     op_id: str = "") -> LedgerEntry | None:
        """Return a stake / pay winnings to the member's wallet."""
        amount = int(amount)
        if amount <= 0 or not member:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return found[0]
            return self._append(group_id, self._new_entry(
                group_id, member, "wager", amount, reason, ref=ref,
                ts=now, op_id=op_id))

    # ── conversion (the §25 exchange): the member's own money ──
    # Conversion legs journal as kind "convert" under one shared
    # ref per conversion (convert:<id>:<side>).  Like wager legs
    # they are NOT earns — no caps, no faucet — but conversion-IN
    # is issuance: issuance_state counts positive convert legs
    # as earned and negative ones as sunk, so the monetary
    # policy sees the whole money supply (§25's amendment to
    # the policy's kind lists, named here rather than hidden).

    def convert_credit(self, group_id: str, member: str,
                       amount: int, reason: str, ref: str = "",
                       now: float | None = None,
                       op_id: str = "") -> LedgerEntry | None:
        """Credit converted sparks.  ``member`` may be the
        treasury ("") — the territory skim leg lands there."""
        amount = int(amount)
        if amount <= 0:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return found[0]
            return self._append(group_id, self._new_entry(
                group_id, member, "convert", amount, reason, ref=ref,
                ts=now, op_id=op_id))

    def convert_debit(self, group_id: str, member: str,
                      amount: int, reason: str, ref: str = "",
                      now: float | None = None,
                      op_id: str = "") -> LedgerEntry | None:
        """Debit sparks for a reverse conversion.  Balance-
        checked: returns None — moving nothing — when the
        wallet cannot cover it."""
        amount = int(amount)
        if amount <= 0 or not member:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return found[0]
            if self.balance(group_id, member) < amount:
                return None
            return self._append(group_id, self._new_entry(
                group_id, member, "convert", -amount, reason, ref=ref,
                ts=now, op_id=op_id))

    def record_activity(self, group_id: str, member: str, kind: str,
                        now: float | None = None) -> LedgerEntry | None:
        """Record real activity AND pay its earn-table amount, if any.

        Activity is the raw material for quests, streaks, and mining
        hashrate. Unknown kinds are recorded but pay nothing.
        """
        now = now if now is not None else time.time()
        with self._locked(group_id):
            activities = self._load_json(group_id, "activities", []) or []
            activities.append({"member": member, "kind": kind, "ts": now})
            # The record lands BEFORE the award: if this save fails
            # the error propagates and no award is reported for an
            # activity that was never recorded.
            self._save_json(group_id, "activities", activities[-5000:])
            amount = EARN_TABLE.get(kind, 0)
            if amount > 0:
                # Monetary policy: when issuance runs hot, the faucet
                # halves — visibly (issuance_state is on /treasury),
                # never silently. The throttle is opt-in per group
                # (issuance_throttle, default off — unlimited default).
                if self.limit(group_id, "issuance_throttle") and \
                        self.issuance_state(group_id, now=now)["throttled"]:
                    amount = max(1, amount // 2)
                return self.award(group_id, member, amount,
                                  f"activity: {kind}", ref=kind, now=now)
            return None

    def activities(self, group_id: str) -> list[dict[str, Any]]:
        """The group's recorded activity rows (copies) — the raw
        material welcome-chain / MOTW evaluation reads."""
        return [dict(a) for a in
                (self._load_json(group_id, "activities", []) or [])
                if isinstance(a, dict)]

    def ledger_entries(self, group_id: str) -> list[LedgerEntry]:
        """The group's ledger entries — windowed scoring (MOTW)
        reads these; balances stay recomputed, never stored."""
        return list(self._ledger(group_id))

    def member_join_epoch(self, group_id: str, member: str) -> float:
        """When this member's life in the group began, as far as
        the economy knows: their verification stamp (presence
        verifies on first message / join handling), else their
        earliest recorded activity, else 0.0 (predates records —
        the welcome chain then counts everything)."""
        verified = self._load_json(group_id, "verified", {}) or {}
        rec = verified.get(str(member)) or {}
        at = float(rec.get("at") or 0) if isinstance(rec, dict) else 0.0
        stamps = [float(a.get("ts") or 0)
                  for a in self.activities(group_id)
                  if a.get("member") == member and float(a.get("ts") or 0) > 0]
        # The earliest evidence wins: verification is stamped at
        # first presence, but the activity that triggered it can
        # carry a marginally earlier ts — the epoch must not hide
        # the member's own first step from the welcome chain.
        candidates = [t for t in [at, *stamps] if t > 0]
        return min(candidates) if candidates else 0.0

    def activity_count(self, group_id: str, member: str, kind: str,
                       period: str, now: float | None = None) -> int:
        now = now if now is not None else time.time()
        if period == "welcome":
            # Join-epoch period: everything since the member joined
            # (epoch 0 counts all — see _period_key).
            epoch = self.member_join_epoch(group_id, member)
            return sum(
                1 for a in self.activities(group_id)
                if a.get("member") == member and a.get("kind") == kind
                and float(a.get("ts") or 0) >= epoch)
        key = _period_key(period, now)
        return sum(1 for a in (self._load_json(group_id, "activities", []) or [])
                   if a.get("member") == member and a.get("kind") == kind
                   and _period_key(period, float(a.get("ts") or 0)) == key)

    # ── quests ──
    def _quest_period_key(self, group_id: str, member: str,
                          period: str, now: float) -> str:
        """The claim bucket for one member+period: calendar for
        daily/weekly, the member's join epoch for welcome."""
        if period == "welcome":
            return _period_key(
                "welcome", self.member_join_epoch(group_id, member))
        return _period_key(period, now)

    def quest_progress(self, group_id: str, member: str,
                       now: float | None = None) -> dict[str, dict[str, Any]]:
        now = now if now is not None else time.time()
        claims = self._load_json(group_id, "quest_claims", {}) or {}
        out: dict[str, dict[str, Any]] = {}
        welcome_earlier_complete = True
        for qid, q in QUESTS.items():
            have = self.activity_count(group_id, member, q["kind"],
                                       q["period"], now)
            # The member-aware bucket — the same one claim_quest
            # records the claim under: calendar for daily/weekly,
            # the join epoch for welcome.
            period_key = self._quest_period_key(
                group_id, member, q["period"], now)
            if q["kind"] == "quest":
                if q["period"] == "welcome":
                    # Join-epoch bucket: the member-aware key is
                    # the join epoch for every entry, so every
                    # quest this member ever completed counts —
                    # once-ever, exactly like claim_quest's
                    # welcome paid-check (any prior payment of a
                    # quest IS the payment).  _period_key(
                    # "welcome", e.ts) embeds the entry's own raw
                    # claim timestamp and matched the current
                    # bucket only when the claim landed in the
                    # same second as `now`.
                    have = sum(1 for e in self._ledger(group_id)
                               if e.member == member and e.kind == "earn"
                               and e.ref.startswith("quest:"))
                else:
                    have = sum(1 for e in self._ledger(group_id)
                               if e.member == member and e.kind == "earn"
                               and e.ref.startswith("quest:")
                               and _period_key(q["period"], e.ts)
                               == period_key)
            claimed = claims.get(f"{member}:{qid}:{period_key}", False)
            complete = have >= q["need"]
            # Welcome chain order: a step is locked until every
            # earlier welcome step is complete (claimed or not).
            locked = (q["period"] == "welcome"
                      and not welcome_earlier_complete)
            if q["period"] == "welcome":
                welcome_earlier_complete = (
                    welcome_earlier_complete and complete)
            out[qid] = {"name": q["name"], "blurb": q["blurb"],
                        "have": have, "need": q["need"],
                        "reward": q["reward"], "complete": complete,
                        "claimed": bool(claimed),
                        "period": q["period"], "locked": locked,
                        "claimable": bool(complete and not claimed
                                          and not locked)}
        return out

    def claim_quest(self, group_id: str, member: str, quest_id: str,
                    now: float | None = None) -> LedgerEntry | None:
        """Claim a completed quest's reward. Once per period, never twice.

        The award and the claim record live in two files, so the
        pair cannot commit in one save. The LEDGER is therefore the
        authority on "was this quest paid": if the award committed
        but the claim-record save failed (the caller saw the error),
        a retry finds the paid award below, finishes the claim
        record, and returns the original entry — never a second
        payment.
        """
        now = now if now is not None else time.time()
        q = QUESTS.get(quest_id)
        if q is None:
            return None
        with self._locked(group_id):
            prog = self.quest_progress(group_id, member, now).get(quest_id) or {}
            if not prog.get("complete") or prog.get("claimed") \
                    or prog.get("locked"):
                return None
            period = self._quest_period_key(
                group_id, member, q["period"], now)
            if q["period"] == "welcome":
                # The paid entry's own ts buckets by calendar, not
                # by join epoch — for welcome, any prior payment of
                # this quest to this member IS the payment (once
                # ever), whenever it landed.
                paid = next(
                    (e for e in self._ledger(group_id)
                     if e.member == member and e.kind == "earn"
                     and e.ref == f"quest:{quest_id}"),
                    None)
            else:
                paid = next(
                    (e for e in self._ledger(group_id)
                     if e.member == member and e.kind == "earn"
                     and e.ref == f"quest:{quest_id}"
                     and _period_key(q["period"], e.ts) == period),
                    None)
            claims = self._load_json(group_id, "quest_claims", {}) or {}
            claim_key = f"{member}:{quest_id}:{period}"
            if paid is not None:
                claims[claim_key] = True
                self._save_json(group_id, "quest_claims", claims)
                return paid
            entry = self.award(group_id, member, int(q["reward"]),
                               f"quest: {q['name']}", ref=f"quest:{quest_id}",
                               now=now)
            if entry is None:
                return None  # cap hit — the quest stays claimable next period
            claims[claim_key] = True
            self._save_json(group_id, "quest_claims", claims)
            return entry

    # ── spending: the status shop ──
    def buy_status(self, group_id: str, member: str, item_id: str,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any] | None:
        """Buy a status item. Returns the grant record or None.

        The grant is what the chat layer acts on (shout-out, pin, …).
        Nothing here confers gameplay power — status only. With
        ``op_id``, a retry returns the original grant (same
        ``ledger_id``) instead of charging twice.
        """
        now = now if now is not None else time.time()
        item = STATUS_SHOP.get(item_id)
        if item is None:
            return None
        with self._locked(group_id):
            if op_id:
                found = self._receipt(group_id, op_id, 1)
                if found:
                    return {"item": item_id, "name": item["name"],
                            "cost": item["cost"], "member": member,
                            "ledger_id": found[0].id,
                            "granted_at": found[0].ts,
                            "disclaimer": CURRENCY_DISCLAIMER}
            if self.balance(group_id, member) < int(item["cost"]):
                return None
            entry = self._append(group_id, self._new_entry(
                group_id, member, "spend", -int(item["cost"]),
                f"status shop: {item['name']}", ref=f"shop:{item_id}",
                ts=now, op_id=op_id))
            return {"item": item_id, "name": item["name"],
                    "cost": item["cost"], "member": member,
                    "ledger_id": entry.id, "granted_at": now,
                    "disclaimer": CURRENCY_DISCLAIMER}

    # ── transfers + treasury ──
    def transfer(self, group_id: str, sender: str, recipient: str, amount: int,
                 note: str = "", now: float | None = None,
                 op_id: str = "") -> bool:
        """Tip another member. Both sides are ledger entries; never a delete.

        The two legs commit in ONE save (finding D): a crash can no
        longer leave the debit without the credit. With ``op_id``, a
        retry reports the original operation's success without
        moving the money again.
        """
        now = now if now is not None else time.time()
        amount = int(amount)
        if amount <= 0 or sender == recipient or not sender or not recipient:
            return False
        with self._locked(group_id):
            if op_id:
                op_id = self._resolve_op_id(
                    group_id, op_id,
                    [(sender, "transfer_out", -amount,
                      f"to:{recipient}"),
                     (recipient, "transfer_in", amount,
                      f"from:{sender}")], 2)
                if self._receipt(group_id, op_id, 2):
                    return True
            if self.balance(group_id, sender) < amount:
                return False
            self._append_many(group_id, [
                self._new_entry(
                    group_id, sender, "transfer_out", -amount,
                    f"tip to {recipient}: {note}"[:300],
                    ref=f"to:{recipient}", ts=now, op_id=op_id),
                self._new_entry(
                    group_id, recipient, "transfer_in", amount,
                    f"tip from {sender}: {note}"[:300],
                    ref=f"from:{sender}", ts=now, op_id=op_id),
            ])
            self._post_commit(self._check_collusion, group_id, now)
            return True

    def transfer_taxed(self, group_id: str, sender: str, recipient: str,
                       gross: int, fee: int, note: str = "",
                       now: float | None = None,
                       op_id: str = "") -> bool:
        """A transfer with its treasury tax, as ONE operation.

        All four legs — the fee out of the sender, the fee into the
        treasury, the net out of the sender, the net into the
        recipient — commit in a single save, balance-checked
        against the gross. (Before this, the surface ran the fee as
        a separate contribution and the transfer after it: a failure
        between them took the fee and delivered nothing.) With
        ``fee == 0`` this is exactly :meth:`transfer`'s two legs.
        """
        now = now if now is not None else time.time()
        gross = int(gross)
        fee = int(fee)
        if gross <= 0 or fee < 0 or fee >= gross \
                or sender == recipient or not sender or not recipient:
            return False
        net = gross - fee
        legs = 4 if fee else 2
        with self._locked(group_id):
            if op_id:
                shape: list[tuple[str, str, int, str]] = []
                if fee:
                    shape += [
                        (sender, "treasury_in", -fee, "treasury"),
                        ("", "treasury_in", fee, f"from:{sender}")]
                shape += [
                    (sender, "transfer_out", -net,
                     f"to:{recipient}"),
                    (recipient, "transfer_in", net,
                     f"from:{sender}")]
                op_id = self._resolve_op_id(group_id, op_id,
                                            shape, legs)
                if self._receipt(group_id, op_id, legs):
                    return True
            if self.balance(group_id, sender) < gross:
                return False
            entries: list[LedgerEntry] = []
            if fee:
                entries += [
                    self._new_entry(
                        group_id, sender, "treasury_in", -fee,
                        "contributed to group treasury", ref="treasury",
                        ts=now, op_id=op_id),
                    self._new_entry(
                        group_id, "", "treasury_in", fee,
                        f"contribution from {sender}",
                        ref=f"from:{sender}", ts=now, op_id=op_id),
                ]
            entries += [
                self._new_entry(
                    group_id, sender, "transfer_out", -net,
                    f"tip to {recipient}: {note}"[:300],
                    ref=f"to:{recipient}", ts=now, op_id=op_id),
                self._new_entry(
                    group_id, recipient, "transfer_in", net,
                    f"tip from {sender}: {note}"[:300],
                    ref=f"from:{sender}", ts=now, op_id=op_id),
            ]
            self._append_many(group_id, entries)
            self._post_commit(self._check_collusion, group_id, now)
            return True

    def treasury_balance(self, group_id: str) -> int:
        return self.balance(group_id, "")

    def contribute_treasury(self, group_id: str, member: str, amount: int,
                            now: float | None = None,
                            op_id: str = "") -> bool:
        now = now if now is not None else time.time()
        amount = int(amount)
        # Pseudo-members are ledger machinery, not contributors:
        # "" is the treasury itself (a self-contribution journaled
        # as real), bank:/jackpot: are vaults/pots.
        if amount <= 0 or not member or self.is_pseudo_member(member):
            return False
        with self._locked(group_id):
            if op_id and self._receipt(group_id, op_id, 2):
                return True
            if self.balance(group_id, member) < amount:
                return False
            self._append_many(group_id, [
                self._new_entry(
                    group_id, member, "treasury_in", -amount,
                    "contributed to group treasury", ref="treasury",
                    ts=now, op_id=op_id),
                self._new_entry(
                    group_id, "", "treasury_in", amount,
                    f"contribution from {member}", ref=f"from:{member}",
                    ts=now, op_id=op_id),
            ])
            return True

    def treasury_grant(self, group_id: str, recipient: str, amount: int,
                       reason: str = "", now: float | None = None,
                       op_id: str = "") -> bool:
        """Pay out of the treasury (party prize, shout-out pool, …)."""
        now = now if now is not None else time.time()
        amount = int(amount)
        if amount <= 0 or not recipient \
                or self.is_pseudo_member(recipient):
            return False
        with self._locked(group_id):
            if op_id and self._receipt(group_id, op_id, 2):
                return True
            if self.treasury_balance(group_id) < amount:
                return False
            self._append_many(group_id, [
                self._new_entry(
                    group_id, "", "treasury_out", -amount,
                    f"treasury grant to {recipient}: {reason}"[:300],
                    ref=f"to:{recipient}", ts=now, op_id=op_id),
                self._new_entry(
                    group_id, recipient, "treasury_out", amount,
                    f"treasury grant: {reason}"[:300], ref="treasury",
                    ts=now, op_id=op_id),
            ])
            return True

    # ── bank vaults / jackpot / gambling / robbery ──
    # The living-world loop, on this ledger's mechanics: every move is
    # paired legs between ledger members (real or pseudo), so the
    # group's total is conserved except at named issuance points
    # (awards, quest bonuses, gambling payouts) — all journaled.

    @staticmethod
    def is_pseudo_member(member: str) -> bool:
        return member == "" or member == JACKPOT_MEMBER \
            or str(member).startswith(BANK_PREFIX)

    def bank_member(self, member: str) -> str:
        return BANK_PREFIX + str(member)

    def bank_balance(self, group_id: str, member: str) -> int:
        return self.balance(group_id, self.bank_member(member))

    def total_balance(self, group_id: str, member: str) -> int:
        return self.balance(group_id, member) \
            + self.bank_balance(group_id, member)

    def _move(self, group_id: str, src: str, dst: str, amount: int,
              kind: str, reason: str,
              now: float | None = None, op_id: str = "") -> bool:
        """Paired-leg move between any two ledger members — one
        commit for both legs (finding D), receipt-idempotent under
        ``op_id``."""
        now = now if now is not None else time.time()
        amount = int(amount)
        if amount <= 0 or src == dst:
            return False
        with self._locked(group_id):
            if op_id:
                op_id = self._resolve_op_id(
                    group_id, op_id,
                    [(src, kind, -amount, f"to:{dst}"),
                     (dst, kind, amount, f"from:{src}")], 2)
                if self._receipt(group_id, op_id, 2):
                    return True
            if dst.startswith(BANK_PREFIX):
                # THE bank-deposit blacklist binds here, at the
                # operation itself (doc 4 §C) — not in any chat
                # command. A credit whose destination is a
                # member's bank vault IS a deposit, whoever
                # sends it: the member, another member paying
                # into their vault, or any helper moving sparks
                # vault-ward. While the member's conviction
                # stands, the move is refused and nothing moves.
                # Debits OUT of a vault (withdrawals, mortgage
                # instalments, fines, vault raids) are not
                # deposits and are never touched by this check;
                # credits to a WALLET are not deposits either —
                # the blacklist binds the vault, not the purse.
                vault_owner = dst[len(BANK_PREFIX):]
                if vault_owner and not self.is_pseudo_member(
                        vault_owner):
                    active = self.bank_blacklist(
                        group_id, vault_owner, now=now)
                    if active is not None:
                        raise BankBlacklistedError(
                            vault_owner, active["case_id"],
                            active["until"])
            if self.balance(group_id, src) < amount:
                return False
            self._append_many(group_id, [
                self._new_entry(
                    group_id, src, kind, -amount, reason[:300],
                    ref=f"to:{dst}", ts=now, op_id=op_id),
                self._new_entry(
                    group_id, dst, kind, amount, reason[:300],
                    ref=f"from:{src}", ts=now, op_id=op_id),
            ])
            return True

    def bank_deposit(self, group_id: str, member: str, amount: int,
                     now: float | None = None,
                     op_id: str = "") -> bool:
        """Wallet → the member's own vault.  Vaulted sparks are
        safe from robbery and count toward their total wealth."""
        return self._move(group_id, member, self.bank_member(member),
                          amount, "bank_deposit",
                          "deposited to bank vault", now, op_id=op_id)

    def bank_withdraw(self, group_id: str, member: str, amount: int,
                      now: float | None = None,
                      op_id: str = "") -> bool:
        return self._move(group_id, self.bank_member(member), member,
                          amount, "bank_withdraw",
                          "withdrew from bank vault", now, op_id=op_id)

    def paired_move(self, group_id: str, src: str, dst: str,
                    amount: int, kind: str, reason: str,
                    now: float | None = None,
                    op_id: str = "") -> bool:
        """Public paired-leg move (treasury ``""``, wallet, or
        ``bank:<member>`` on either side), receipt-idempotent
        under ``op_id``.  A credit into ``bank:<member>`` is a
        bank deposit and raises :class:`BankBlacklistedError`
        while that member's blacklist stands — the vault law
        binds every route, including migrations and wires."""
        return self._move(group_id, src, dst, amount, kind,
                          reason, now, op_id=op_id)

    def receipt_exists(self, group_id: str, op_id: str,
                       expected_legs: int = 2) -> bool:
        """True when ``op_id`` already committed in full — the
        exactly-once replay check a caller runs BEFORE hold
        checks, so a crash-retry is never re-judged against a
        treasury/blacklist state that changed after the leg
        landed.  A partial set raises, as everywhere."""
        return bool(self._receipt(group_id, op_id,
                                  expected_legs))

    def treasury_to_bank_vault(self, group_id: str, member: str,
                               amount: int,
                               now: float | None = None,
                               op_id: str = "") -> bool:
        """Treasury -> ``bank:<member>`` (the Personal Vault).

        The migration leg for treasury-backed legacy claims:
        no fee, exactly-once under the caller's deterministic
        ``op_id``, ``False`` (nothing moved) when the treasury
        cannot cover it, and :class:`BankBlacklistedError`
        while the member's deposit blacklist stands."""
        return self._move(group_id, "", self.bank_member(member),
                          amount, "safe_migration",
                          "legacy safe claim migrated to "
                          "Personal Vault bank vault",
                          now, op_id=op_id)

    # ── heist case book + the bank-deposit blacklist ──────────
    # Doc 4 §A/§C/§E: a resolved bank-heist bust opens ONE
    # durable case in the bank's own book (cases.json, beside
    # the ledger, under the same writer lock and the same
    # raise-never-swallow persistence discipline). The case is
    # the conviction: it carries the offenders + roles, the
    # evidence, each offender's blacklist window (fixed at
    # open: 48h, 96h on a repeat), the arrest record and the
    # seizure manifest as settlement records them, and an
    # explicit settlement state — pending → committed, or
    # recovery_required when a step is still owed. The
    # blacklist is DERIVED from the book: there is no second
    # list to drift out of sync with the cases.

    def _load_cases(self, group_id: str) -> dict[str, Any]:
        # The case book is a conviction record: an existing-but-
        # unreadable book RAISES (the ledger's discipline) — a
        # blacklist must never evaporate because a file failed
        # to parse. A missing file is a group with no cases.
        path = self._path(group_id, "cases")
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise GroupEconomyError(
                    f"heist case book for {group_id} is unreadable "
                    f"({type(exc).__name__}: {exc}) — refusing to "
                    f"treat it as empty") from exc
            if not isinstance(raw, dict) \
                    or not isinstance(raw.get("cases"), dict):
                raise GroupEconomyError(
                    f"heist case book for {group_id} is malformed "
                    f"— refusing to treat it as empty")
            return raw
        return {"cases": {}}

    def _save_cases(self, group_id: str,
                    book: dict[str, Any]) -> None:
        self._save_json(group_id, "cases", book)

    def open_heist_case(self, group_id: str, *, heist_id: str,
                        target: dict[str, Any], crew: list[str],
                        leader: str, evidence: dict[str, Any],
                        now: float | None = None
                        ) -> tuple[dict[str, Any], bool]:
        """Open the case for one resolved bust — idempotently.

        The case id derives from the heist identity, so opening
        the same bust twice (a retried settlement, a restarted
        process) returns the SAME case instead of convicting
        twice. Each offender's blacklist window is fixed here,
        at open: 48h for a first conviction, 96h when any prior
        case in this group already names them. Returns
        (case, created)."""
        now = now if now is not None else time.time()
        case_id = f"case-{heist_id}"
        with self._locked(group_id):
            book = self._load_cases(group_id)
            existing = book["cases"].get(case_id)
            if existing is not None:
                return existing, False
            prior_offenders = {
                member
                for other in book["cases"].values()
                for member in (other.get("offenders") or {})}
            offenders: dict[str, Any] = {}
            for member in crew:
                repeat = member in prior_offenders
                hours = BLACKLIST_REPEAT_H if repeat \
                    else BLACKLIST_FIRST_H
                offenders[member] = {
                    "role": "leader" if member == leader
                            else "crew",
                    "jailed_until": 0.0,
                    "blacklist_hours": hours,
                    "repeat": repeat,
                    "blacklist_until": now + hours * 3600.0,
                    "seized": [],
                    "seizure_done": False,
                }
            case = {
                "id": case_id,
                "group_id": group_id,
                "heist_id": str(heist_id),
                "rules_version": HEIST_RULES_VERSION,
                "target": {"kind": str(target.get("kind") or ""),
                           "id": str(target.get("id") or "")},
                "outcome": "bust",
                "evidence": {
                    "odds": evidence.get("odds"),
                    "offense": evidence.get("offense"),
                    "defense": evidence.get("defense"),
                    "notes": list(evidence.get("notes") or []),
                    "take": int(evidence.get("take") or 0),
                },
                "opened_at": now,
                "state": "pending",
                "offenders": offenders,
                "settled_at": 0.0,
            }
            book["cases"][case_id] = case
            self._save_cases(group_id, book)
            return case, True

    def heist_case(self, group_id: str,
                   case_id: str) -> dict[str, Any] | None:
        with self._locked(group_id):
            return self._load_cases(group_id)["cases"].get(
                case_id)

    def case_for_heist(self, group_id: str,
                       heist_id: str) -> dict[str, Any] | None:
        with self._locked(group_id):
            for case in self._load_cases(group_id)[
                    "cases"].values():
                if case.get("heist_id") == str(heist_id):
                    return case
            return None

    def update_heist_case(self, group_id: str, case_id: str,
                          mutator: Any) -> dict[str, Any] | None:
        """One locked read-modify-write of a case record — the
        settlement's step ledger. The mutator edits the case
        dict in place; the whole book is re-saved under the
        group writer lock, so a crash lands either the step or
        none of it, and a retry re-reads what actually
        committed."""
        with self._locked(group_id):
            book = self._load_cases(group_id)
            case = book["cases"].get(case_id)
            if case is None:
                return None
            mutator(case)
            self._save_cases(group_id, book)
            return case

    def bank_blacklist(self, group_id: str, member: str, *,
                       now: float | None = None
                       ) -> dict[str, Any] | None:
        """The member's ACTIVE deposit blacklist, derived from
        the case book: the unexpired window with the latest
        lift time, or None. Expiry is automatic — a window in
        the past is not a blacklist, it is history (see
        :meth:`bank_blacklist_lifted`)."""
        now = now if now is not None else time.time()
        best: dict[str, Any] | None = None
        with self._locked(group_id):
            cases = self._load_cases(group_id)["cases"].values()
            for case in cases:
                slot = (case.get("offenders") or {}).get(member)
                if not slot:
                    continue
                until = float(slot.get("blacklist_until") or 0)
                if until > now and (best is None
                                    or until > best["until"]):
                    best = {"case_id": str(case["id"]),
                            "until": until,
                            "hours": int(
                                slot.get("blacklist_hours") or 0),
                            "repeat": bool(slot.get("repeat"))}
        return best

    def bank_blacklist_lifted(self, group_id: str, member: str, *,
                              now: float | None = None
                              ) -> dict[str, Any] | None:
        """The member's most recent LIFTED blacklist (window in
        the past), or None — bank status states the lift and
        its case reference instead of going silent the moment
        the window closes."""
        now = now if now is not None else time.time()
        best: dict[str, Any] | None = None
        with self._locked(group_id):
            cases = self._load_cases(group_id)["cases"].values()
            for case in cases:
                slot = (case.get("offenders") or {}).get(member)
                if not slot:
                    continue
                until = float(slot.get("blacklist_until") or 0)
                if 0 < until <= now and (best is None
                                         or until > best["until"]):
                    best = {"case_id": str(case["id"]),
                            "until": until,
                            "hours": int(
                                slot.get("blacklist_hours") or 0),
                            "repeat": bool(slot.get("repeat"))}
        return best

    def jackpot_balance(self, group_id: str) -> int:
        return self.balance(group_id, JACKPOT_MEMBER)

    def gamble_slots(self, group_id: str, member: str, bet: int,
                     rng: Any, now: float | None = None) -> dict[str, Any]:
        """One slots pull, settled on the ledger.

        The bet leaves the wallet; a loss is split between the
        treasury and the jackpot pot (conserved — the burn leg
        equals the two credit legs); a win is paid at the table
        multiplier; triple 7s ALSO empties the jackpot pot."""
        now = now if now is not None else time.time()
        bet = int(bet)
        with self._locked(group_id):
            if bet <= 0 or self.balance(group_id, member) < bet:
                return {"ok": False, "reason": "funds"}
            # The whole spin settles in ONE commit (finding D): bet,
            # payout / house legs, and the jackpot sweep are computed
            # first and appended together.
            symbols = [rng.choices(
                [s for s, _w in SLOTS_REELS],
                weights=[w for _s, w in SLOTS_REELS])[0] for _ in range(3)]
            mult = 0
            if symbols[0] == symbols[1] == symbols[2]:
                mult = SLOTS_TRIPLE[symbols[0]]
            elif len(set(symbols)) == 2:
                mult = SLOTS_PAIR_PAYS
            payout = bet * mult
            jackpot = 0
            legs = [self._new_entry(
                group_id, member, "gamble", -bet, "slots bet",
                ref="slots", ts=now)]
            if payout > 0:
                legs.append(self._new_entry(
                    group_id, member, "gamble", payout,
                    f"slots win {''.join(symbols)} ×{mult}",
                    ref="slots", ts=now))
            else:
                to_treasury = bet // 2
                to_jackpot = bet - to_treasury
                if to_treasury:
                    legs.append(self._new_entry(
                        group_id, "", "treasury_in", to_treasury,
                        "slots house share", ref="slots", ts=now))
                if to_jackpot:
                    legs.append(self._new_entry(
                        group_id, JACKPOT_MEMBER, "jackpot_in",
                        to_jackpot, "slots jackpot feed",
                        ref="slots", ts=now))
            if symbols == ["7️⃣", "7️⃣", "7️⃣"]:
                pot = self.jackpot_balance(group_id)
                if pot > 0:
                    legs += [
                        self._new_entry(
                            group_id, JACKPOT_MEMBER, "jackpot_win",
                            -pot, "JACKPOT — triple 7s",
                            ref=f"to:{member}", ts=now),
                        self._new_entry(
                            group_id, member, "jackpot_win", pot,
                            "JACKPOT — triple 7s", ref="from:jackpot:",
                            ts=now),
                    ]
                    jackpot = pot
            self._append_many(group_id, legs)
        return {"ok": True, "symbols": symbols, "multiplier": mult,
                "payout": payout, "jackpot": jackpot,
                "balance": self.balance(group_id, member)}

    def gamble_coinflip(self, group_id: str, member: str, bet: int,
                        choice: str, rng: Any,
                        now: float | None = None) -> dict[str, Any]:
        """Coinflip against the house: a win pays 1.9× (5% edge);
        a loss splits treasury/jackpot like slots."""
        now = now if now is not None else time.time()
        bet = int(bet)
        with self._locked(group_id):
            if bet <= 0 or self.balance(group_id, member) < bet:
                return {"ok": False, "reason": "funds"}
            flip = "heads" if rng.random() < 0.5 else "tails"
            won = (choice or "").lower().startswith(flip[0])
            payout = int(bet * 1.9) if won else 0
            # One commit for the whole flip (finding D).
            legs = [self._new_entry(
                group_id, member, "gamble", -bet, "coinflip bet",
                ref="coinflip", ts=now)]
            if won:
                legs.append(self._new_entry(
                    group_id, member, "gamble", payout,
                    f"coinflip win ({flip})", ref="coinflip", ts=now))
            else:
                to_treasury = bet // 2
                to_jackpot = bet - to_treasury
                if to_treasury:
                    legs.append(self._new_entry(
                        group_id, "", "treasury_in", to_treasury,
                        "coinflip house share", ref="coinflip", ts=now))
                if to_jackpot:
                    legs.append(self._new_entry(
                        group_id, JACKPOT_MEMBER, "jackpot_in",
                        to_jackpot, "coinflip jackpot feed",
                        ref="coinflip", ts=now))
            self._append_many(group_id, legs)
        return {"ok": True, "flip": flip, "won": won,
                "payout": payout,
                "balance": self.balance(group_id, member)}

    def rob_attempt(self, group_id: str, actor: str, target: str,
                    rng: Any, now: float | None = None) -> dict[str, Any]:
        """Rob the target's WALLET (banked sparks are safe).

        Success moves 10–25% of the target's wallet (capped);
        failure is reported for the surface to jail or fine.
        The money legs live here; consequences (jail) are state
        the surface owns."""
        now = now if now is not None else time.time()
        with self._locked(group_id):
            if actor == target or not actor or not target:
                return {"ok": False, "reason": "target"}
            wallet = self.balance(group_id, target)
            if wallet <= 0:
                return {"ok": False, "reason": "empty"}
            if rng.random() < 0.45:
                # The 10-25% take is law, not a request to the
                # rng: clamp the fraction so a misbehaving rng
                # (uniform returning outside its range) can
                # never drain the whole wallet.
                frac = min(0.25, max(0.10, float(
                    rng.uniform(0.10, 0.25))))
                amount = max(1, int(wallet * frac))
                rob_max = self.limit(group_id, "rob_max")
                if rob_max is not None:
                    amount = min(int(rob_max), amount)
                moved = self._move(group_id, target, actor, amount,
                                   "robbery", f"robbed by {actor}", now)
                return {"ok": True, "success": bool(moved),
                        "amount": amount if moved else 0}
            return {"ok": True, "success": False, "amount": 0}

    # ── group quests / monetary policy / seasons ──

    def group_quest_progress(self, group_id: str,
                             now: float | None = None) -> dict[str, Any]:
        """Collective progress over the whole group's activity."""
        now = now if now is not None else time.time()
        activities = self._load_json(group_id, "activities", []) or []
        entries = self._ledger(group_id)
        out: dict[str, Any] = {}
        for quest_id, quest in GROUP_QUESTS.items():
            key = _period_key(quest["period"], now)
            if quest["measure"] == "messages":
                have = sum(
                    1 for a in activities
                    if a.get("kind") == "message"
                    and _period_key(quest["period"],
                                    float(a.get("ts") or 0)) == key)
            elif quest["measure"] == "attends":
                have = sum(
                    1 for a in activities
                    if a.get("kind") == "event_attend"
                    and _period_key(quest["period"],
                                    float(a.get("ts") or 0)) == key)
            else:  # earned
                have = sum(
                    e.amount for e in entries
                    if e.kind in ("earn", "mining") and e.amount > 0
                    and not self.is_pseudo_member(e.member)
                    and _period_key(quest["period"], e.ts) == key)
            out[quest_id] = {**quest, "have": int(have),
                             "complete": have >= quest["need"]}
        return out

    def group_quest_top_contributor(
            self, group_id: str, quest_id: str,
            now: float | None = None) -> str:
        """The member who did the most toward one group quest in
        its current period — the person a completion notice
        celebrates.  Mirrors :meth:`group_quest_progress`'s own
        filters per measure (messages / attendances / earned),
        so the subject is the member the quest's own counting
        would credit.  "" when nobody contributed, or the quest
        id is unknown: a collective quest with no top
        contributor has no one person to tag.
        """
        quest = GROUP_QUESTS.get(quest_id)
        if quest is None:
            return ""
        now = now if now is not None else time.time()
        key = _period_key(quest["period"], now)
        counts: dict[str, int] = {}
        if quest["measure"] in ("messages", "attends"):
            kind = ("message" if quest["measure"] == "messages"
                    else "event_attend")
            for a in self._load_json(group_id, "activities",
                                     []) or []:
                if a.get("kind") != kind:
                    continue
                if _period_key(quest["period"],
                               float(a.get("ts") or 0)) != key:
                    continue
                member = str(a.get("member") or "")
                if member:
                    counts[member] = counts.get(member, 0) + 1
        else:  # earned
            for e in self._ledger(group_id):
                if e.kind not in ("earn", "mining") \
                        or e.amount <= 0:
                    continue
                if self.is_pseudo_member(e.member):
                    continue
                if _period_key(quest["period"], e.ts) != key:
                    continue
                counts[e.member] = counts.get(e.member, 0) \
                    + int(e.amount)
        if not counts:
            return ""
        return max(counts.items(), key=lambda kv: kv[1])[0]

    def treasury_bonus(self, group_id: str, amount: int, reason: str,
                       now: float | None = None) -> bool:
        """Mint a bonus into the treasury (group-quest completion).
        Issuance, journaled as itself — never disguised."""
        now = now if now is not None else time.time()
        amount = int(amount)
        if amount <= 0:
            return False
        self._append(group_id, self._new_entry(
            group_id, "", "treasury_in", amount, reason[:300],
            ref="bonus", ts=now))
        return True

    def issuance_state(self, group_id: str, *, days: int = 7,
                       now: float | None = None) -> dict[str, Any]:
        """Monetary policy (DESIGN §5): faucet issuance vs sinks
        over the window.  When issuance runs hot — earned more
        than 3× the sunk total, at real volume — faucets throttle
        (activity pays halve) until sinks catch up.  Visible on
        /treasury; never a hidden nerf."""
        now = now if now is not None else time.time()
        since = now - days * 86400
        earned = sunk = 0
        for e in self._ledger(group_id):
            if e.ts < since or self.is_pseudo_member(e.member):
                continue
            if e.kind in ("earn", "mining", "convert") and e.amount > 0:
                # "convert" (§25): sparks a member converted IN
                # from games coins are issuance exactly like a
                # faucet's — the policy counts the whole supply.
                earned += e.amount
            elif e.amount < 0 and e.kind in (
                    "spend", "treasury_in", "gamble", "bank_deposit",
                    # "convert" (§25): sparks converted back OUT
                    # to games coins leave circulation — a sink.
                    "convert",
                    # real estate (§20): every member-side estate
                    # spend is a sink the policy must see — buys,
                    # market fees, mortgage repayments, insurance
                    # premiums, repair bills, management.
                    "estate_buy", "estate_fee", "estate_repay",
                    "estate_insure", "estate_repair",
                    "estate_manager"):
                sunk += -e.amount
        throttled = earned >= 1000 and earned > 3 * max(1, sunk)
        return {"earned": earned, "sunk": sunk, "days": days,
                "throttled": throttled}

    def season_top(self, group_id: str, season: str, *,
                   limit: int = 3) -> list[tuple[str, int]]:
        totals: dict[str, int] = {}
        for e in self._ledger(group_id):
            if e.season != season or e.amount <= 0:
                continue
            if e.kind not in ("earn", "mining"):
                continue
            if self.is_pseudo_member(e.member):
                continue
            totals[e.member] = totals.get(e.member, 0) + e.amount
        return sorted(totals.items(), key=lambda kv: -kv[1])[:limit]

    def archive_season(self, group_id: str, season: str) -> int:
        """Snapshot one season's ledger entries to the archive
        file (rollover keeps the proof, not just the totals)."""
        with self._locked(group_id):
            rows = [e.to_dict() for e in self._ledger(group_id)
                    if e.season == season]
            self._save_json(group_id, f"archive-{season}", rows)
            return len(rows)

    # ── reversals: never delete ──
    def reverse(self, group_id: str, entry_id: str, reason: str,
                now: float | None = None) -> LedgerEntry | None:
        """Reverse an entry. The original stays; a reversal entry offsets it.

        Returns the reversal entry, or None when the entry doesn't exist
        or was already reversed. Reversing a reversal is refused.
        """
        now = now if now is not None else time.time()
        with self._locked(group_id):
            entries = self._ledger(group_id)
            target = next((e for e in entries if e.id == entry_id), None)
            if target is None or target.reversed_by \
                    or target.kind == "reversal":
                return None
            reversal = self._new_entry(
                group_id, target.member, "reversal", -target.amount,
                f"reversal: {reason}"[:300], ref=target.id, ts=now,
                reverses=target.id)
            target.reversed_by = reversal.id
            entries.append(reversal)
            self._save_ledger(group_id, entries)
            return reversal

    # ── seasons ──
    def badges(self, group_id: str, member: str = "") -> list[dict[str, Any]]:
        all_badges = self._load_json(group_id, "badges", []) or []
        if member:
            return [b for b in all_badges if b.get("member") == member]
        return list(all_badges)

    def close_season(self, group_id: str, season: str = "",
                     now: float | None = None) -> dict[str, Any]:
        """Quarterly reset. Balances zero via closing entries; badges carry over.

        Top 3 members by balance earn season badges that survive the
        reset. Nothing is deleted — the closing entries are part of the
        permanent ledger, so any past balance stays reconstructible.
        """
        now = now if now is not None else time.time()
        season = season or season_key(now)
        with self._locked(group_id):
            entries = self._ledger(group_id)
            balances = self.balances(group_id)
            ranked = sorted(((m, b) for m, b in balances.items() if m),
                            key=lambda kv: -kv[1])
            badges = self._load_json(group_id, "badges", []) or []
            medals = ["Season Champion", "Season Runner-up",
                      "Season Third"]
            for i, (member, _) in enumerate(ranked[:3]):
                # Badge dedupe: a retried close must not mint the
                # same season badge twice (finding D).
                if not any(b.get("member") == member
                           and b.get("badge") == medals[i]
                           and b.get("season") == season
                           for b in badges):
                    badges.append({"member": member, "badge": medals[i],
                                   "season": season, "at": now})
            self._save_json(group_id, "badges", badges)
            closed: list[dict[str, Any]] = []
            for member, bal in list(balances.items()):
                if bal == 0:
                    continue
                # the treasury ("") and pseudo members (bank vaults,
                # jackpot) are NOT member balances — zeroing them
                # would wipe the group's own money at every close.
                if not member or self.is_pseudo_member(member):
                    continue
                closing = self._new_entry(
                    group_id, member, "season_close", -bal,
                    f"season {season} close: balance reset",
                    ref=season, ts=now)
                entries.append(closing)
                closed.append({"member": member, "closed": bal})
            self._save_ledger(group_id, entries)
            return {"season": season, "closed": closed,
                    "badges": badges[-len(ranked[:3]):] if ranked else [],
                    "disclaimer": CURRENCY_DISCLAIMER}

    # ── anti-abuse ──
    def flags(self, group_id: str) -> list[dict[str, Any]]:
        return list(self._load_json(group_id, "flags", []) or [])

    def _flag(self, group_id: str, member: str, kind: str, detail: str) -> None:
        flags = self._load_json(group_id, "flags", []) or []
        flags.append({"member": member, "kind": kind, "detail": detail[:300],
                      "at": time.time()})
        self._save_json(group_id, "flags", flags[-500:])

    def _check_alt_farming(self, group_id: str) -> None:
        verified = self._load_json(group_id, "verified", {}) or {}
        by_fp: dict[str, list[str]] = {}
        for member, rec in verified.items():
            by_fp.setdefault(str(rec.get("fingerprint", "")), []).append(member)
        for fp, members in by_fp.items():
            if len(members) >= ALT_FARMING_ACCOUNTS and fp:
                for m in members:
                    self._flag(group_id, m, "alt_farming",
                               f"{len(members)} verified accounts share one fingerprint")

    def _check_collusion(self, group_id: str, now: float) -> None:
        """Flag circular tipping: A→B and B→A within 24h above the volume bar."""
        entries = [e for e in self._ledger(group_id)
                   if e.kind in ("transfer_out", "transfer_in")
                   and now - e.ts <= 86400]
        pair_volume: dict[tuple[str, str], int] = {}
        for e in entries:
            if e.kind == "transfer_out" and e.ref.startswith("to:"):
                other = e.ref[3:]
                key = tuple(sorted((e.member, other)))
                pair_volume[key] = pair_volume.get(key, 0) + abs(e.amount)
        for (a, b), vol in pair_volume.items():
            if vol >= COLLUSION_VOLUME_24H:
                self._flag(group_id, a, "collusion",
                           f"circular tipping with {b}: {vol} {POINTS_NAME} in 24h")
                self._flag(group_id, b, "collusion",
                           f"circular tipping with {a}: {vol} {POINTS_NAME} in 24h")

    # ── mining loop (honest) ──
    def hashrate(self, group_id: str, member: str,
                 now: float | None = None) -> dict[str, Any]:
        """Visible hashrate = engagement. Nothing else. No hardware, no luck.

        Engagement = real activity in the last 7 days (helpful answers,
        events, invites, quests). The number is shown to the member next
        to their claim rate so the loop is legible.
        """
        now = now if now is not None else time.time()
        week_ago = now - 7 * 86400
        activities = self._load_json(group_id, "activities", []) or []
        recent = [a for a in activities
                  if a.get("member") == member and float(a.get("ts") or 0) >= week_ago]
        # invite_joined weighs here because it is a live,
        # signal-backed earn kind again (recorded at referral
        # vesting) — the same weights MOTW scoring uses
        # (group_growth.MOTW_ACTIVITY_WEIGHTS).
        weights = {"helpful_answer": 3, "event_host": 5, "event_attend": 2,
                   "invite_joined": 4, "quest": 4, "streak_day": 1,
                   "game_play": 2, "trivia_win": 2, "message": 1}
        score = sum(weights.get(str(a.get("kind")), 1) for a in recent)
        return {"member": member, "hashrate": score,
                "activity_7d": len(recent),
                "note": "Hashrate is engagement: real activity in the last 7 days. "
                        "It boosts nothing except the visible number."}

    def claim_rate(self, group_id: str, member: str,
                   now: float | None = None) -> int:
        """Decaying claim rate: each claim today pays less than the last.

        Counted over every spelling of the member
        (:func:`canonical_member_key`) — a JID claim and a bare-id
        claim are the same person's ladder, not two ladders."""
        now = now if now is not None else time.time()
        day = _period_key("daily", now)
        claims_today = sum(1 for e in self._ledger(group_id)
                           if _same_member(e.member, member)
                           and e.kind == "mining"
                           and _period_key("daily", e.ts) == day)
        return max(1, round(MINING_BASE_RATE * (MINING_DECAY ** claims_today)))

    def _last_mining_claim(self, group_id: str,
                           member: str) -> float:
        """Last claim instant over all spellings of the member:
        ledger first (the authority), mining.json as fallback."""
        last_ledger = max(
            (e.ts for e in self._ledger(group_id)
             if _same_member(e.member, member)
             and e.kind == "mining"),
            default=0.0)
        if last_ledger:
            return last_ledger
        mining = self._load_json(group_id, "mining", {}) or {}
        return max(
            (float((v or {}).get("last_claim") or 0)
             for k, v in mining.items()
             if _same_member(k, member)),
            default=0.0)

    def mining_status(self, group_id: str, member: str,
                      now: float | None = None) -> dict[str, Any]:
        """Read-only mining-claim state (the claim tick's
        probe): ready or cooling down, and the next rate."""
        now = now if now is not None else time.time()
        last = self._last_mining_claim(group_id, member)
        left = MINING_CLAIM_COOLDOWN_S - (now - last) \
            if last else 0.0
        return {"ready": left <= 0, "last_claim": last,
                "cooldown_left_s": max(0.0, left),
                "rate": self.claim_rate(group_id, member, now)}

    def mining_claim(self, group_id: str, member: str,
                     now: float | None = None) -> LedgerEntry | None:
        """Claim mined points at the decaying rate. Cooldown + caps apply.

        Mining mints game points only. The rate decays within the day so
        grinding claims is pointless; the hashrate display is engagement,
        not a multiplier.

        Exactly-once per person per cooldown, whatever spelling
        the surface hands us: the claim is recorded under the
        canonical member key, and cooldown/rate/cap checks all
        read across spellings, so JID + bare id + ``+phone``
        cannot multi-claim.  A LID identity stays distinct until
        the registry links it (unknown, never guessed).
        """
        now = now if now is not None else time.time()
        canonical = canonical_member_key(member)
        with self._locked(group_id):
            # The ledger is the cooldown authority (finding D): the
            # award IS the cooldown record, so the pair commits as
            # one save; the mining.json timestamp write remains for
            # display, as post-commit bookkeeping — and the fallback
            # authority for members with no ledger history.
            last = self._last_mining_claim(group_id, canonical)
            if last and now - last < MINING_CLAIM_COOLDOWN_S:
                return None
            rate = self.claim_rate(group_id, canonical, now)
            entry = self.award(group_id, canonical, rate,
                               "mining claim (game points only)",
                               ref="mining", kind="mining", now=now)
            if entry is None:
                return None  # cap hit or unverified
            mining = self._load_json(group_id, "mining", {}) or {}
            mining[canonical] = {"last_claim": now}
            self._post_commit(self._save_json, group_id, "mining",
                              mining)
            return entry


class PrizePool:
    """Real prizes — the ONE place real value can appear, and only with
    explicit owner funding.

    A prize is created unfunded. It becomes redeemable only when the
    owner funds it explicitly (``funded_by_owner=True`` plus a written
    ``owner_approval`` record: who approved, what, when). Until then,
    :meth:`redeem` refuses honestly. Points themselves are never a
    prize and never convert to anything — a prize is a separate,
    owner-paid thing a member can win, e.g. "owner buys the winner a
    pizza". The economy never promises, implies, or prices a prize.
    """

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR

    def _path(self, group_id: str) -> Path:
        # Collision-proof stem, same tenant rule as GroupEconomy:
        # the lossy stem shared one prize pool between colliding
        # group keys, and ".." escaped the data dir.
        from .department import safe_group_stem

        return (self.data_dir / safe_group_stem(str(group_id))
                / "prizes.json")

    def _legacy_path(self, group_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in ("_", "-", ".")
                       else "_" for c in str(group_id)).strip("_") \
            or "group"
        if safe in (".", ".."):
            return self._path(group_id)
        return self.data_dir / safe / "prizes.json"

    def _load(self, group_id: str) -> list[dict[str, Any]]:
        path = self._path(group_id)
        if not path.exists():
            legacy = self._legacy_path(group_id)
            if legacy != path and legacy.exists() and not (
                    legacy.parent / ".stem-v2").exists():
                path = legacy
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        # Tenant filter: a legacy pool shared by a colliding
        # pair never serves the other group's prizes.
        return [p for p in raw if isinstance(p, dict)
                and p.get("group_id") in ("", group_id, None)]

    def _save(self, group_id: str, prizes: list[dict[str, Any]]) -> None:
        """Persist prizes — or raise (finding B, same contract as
        the economy ledger): a failed save never reports success."""
        try:
            path = self._path(group_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(prizes, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            raise EconomyPersistenceError(
                f"prize save failed for {group_id}: {exc} — the "
                "operation was not committed") from exc
        try:
            (path.parent / ".stem-v2").write_text(
                str(group_id), encoding="utf-8")
        except OSError:
            pass

    def create_prize(self, group_id: str, description: str,
                     funded_by_owner: bool = False,
                     owner_approval: str = "") -> dict[str, Any]:
        """Create a prize. Unfunded by default — redeem refuses until funded."""
        prize = {"id": "prz_" + new_short_id(),
                 "group_id": group_id,
                 "description": (description or "").strip()[:300],
                 "funded_by_owner": bool(funded_by_owner and owner_approval.strip()),
                 "owner_approval": (owner_approval or "").strip()[:300],
                 "winner": "", "redeemed_at": 0.0,
                 "created_at": time.time()}
        # The group writer lock serializes this against every other
        # writer of the group's state (finding C).
        with _locked_path(self._path(group_id).parent / "economy.lock"):
            prizes = self._load(group_id)
            prizes.append(prize)
            self._save(group_id, prizes)
        return prize

    def redeem(self, group_id: str, prize_id: str, winner: str) -> dict[str, Any] | None:
        """Redeem a prize to a winner. Refuses unless owner-funded."""
        with _locked_path(self._path(group_id).parent / "economy.lock"):
            prizes = self._load(group_id)
            # Exact-or-unique-prefix only: the old startswith
            # match let an EMPTY prize_id redeem the first prize
            # in the pool, and an ambiguous prefix redeem an
            # arbitrary one.
            from .department import match_by_id

            matched = match_by_id(prizes, str(prize_id or ""),
                                  id_of=lambda p: str(p.get("id", "")))
            for prize in prizes:
                if matched is not None and prize is matched:
                    if prize.get("winner"):
                        return None  # already claimed
                    if not prize.get("funded_by_owner") or not prize.get("owner_approval"):
                        return None  # not funded — no prize exists to redeem
                    prize["winner"] = winner
                    prize["redeemed_at"] = time.time()
                    self._save(group_id, prizes)
                    return prize
            return None

    def list_prizes(self, group_id: str) -> list[dict[str, Any]]:
        return self._load(group_id)


def format_statement(statement: dict[str, Any]) -> str:
    """One member's statement as chat text, disclaimer included."""
    lines = [f"💰 **{statement.get('member')}** — "
             f"{statement.get('balance', 0)} {POINTS_NAME}"]
    for b in statement.get("badges", []):
        lines.append(f"  🏅 {b.get('badge')} ({b.get('season')})")
    lines.append(f"  _{CURRENCY_DISCLAIMER}_")
    return "\n".join(lines)
