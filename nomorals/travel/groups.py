"""Group travel stack: one chat that does it all — polls, shared expenses,
per-person budgets, per-traveler legs, proposals vs agreed items, and a
merged itinerary.

Build-map #74. The meta-finding: no single app owns group travel (the
stack is five apps). Devon IS the stack.

ISOLATION CONTRACT (mirrors ``nomorals.community`` #12):
* Group state lives under ``~/.nomorals/community/group_trips/`` — NEVER in
  the owner's database tables.
* Participants are identified only by the platform user id / display name
  that arrives with the chat message itself. No owner memory, no accounts,
  no vaults, no private connectors. This module imports stdlib +
  ``nomorals.core`` + ``nomorals.travel.itinerary`` (pure data classes and
  the confirmation parser — no owner state) only.
* The ``/gtrip`` command is group-chats only and is NOT owner-gated:
  every group member drives it. (``/trip`` stays owner-only for the
  owner's private itineraries — #72.)

Features:
* Polls (Troupe pattern): decision objects with deadlines, one vote per
  member, winner on demand.
* Expenses (Splitwise pattern): who paid / for whom, minimized settlement
  ("who owes whom" with the fewest transfers).
* Per-person budgets + spending tracking.
* Per-traveler legs (G8Trip steal): each person's flights planned
  separately, merged into one view.
* Event/idea duality (Plan Harmony): proposals and agreed items are
  different objects.
* Merged itinerary: all legs + agreed items in one readable view.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from .failures import record_failure
from .itinerary import Flight, parse_confirmation

_log = get_logger("nomorals.travel.groups")

__all__ = [
    "GroupTrip",
    "GroupPoll",
    "GroupExpense",
    "GroupPayment",
    "TripLeg",
    "TripProposal",
    "GroupTripStore",
    "settle_balances",
    "parse_naira_kobo",
    "merged_itinerary",
    "control_gtrip",
    "register",
    "SPLIT_EQUAL",
    "SPLIT_PERCENT",
    "SPLIT_EXACT",
    "compute_shares",
]

def _default_dir() -> str:
    """Default group-trips dir, resolved lazily through the home seam.

    The old import-time ``_DEFAULT_DIR`` froze
    ``~/.devon/community/group_trips`` regardless of ``NM_HOME``,
    so a bare ``GroupTripStore()`` — and the ``/gtrip`` chat drive,
    which constructs it bare — read/wrote the legacy ``.devon``
    home even in an isolated-home drive. The ``.devon`` home is
    legacy, not a live home family: no ``DEVON_HOME`` env var and
    no ``devon_home`` resolver exist anywhere in the tree, and the
    community-family precedent (slice 57: seasons moved out of
    ``~/.devon/community/seasons`` into ``$NM_HOME/community/``)
    puts community group state under the data home. ``nm_path``
    reads ``NM_HOME`` at call time, so a home set after import is
    still honoured. A test that reassigns ``_DEFAULT_DIR`` still
    wins. Patch sites must use ``mock.patch`` (which deletes the
    override on exit): a save/restore assignment or
    ``monkeypatch.setattr`` writes the captured lazy value back as
    a permanent override and freezes the dir for the rest of the
    process (slice 166).
    """
    overridden = globals().get("_DEFAULT_DIR")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("community", "group_trips"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default dir
    if name == "_DEFAULT_DIR":
        return _default_dir()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_PROPOSAL_PROPOSED = "proposed"
_PROPOSAL_AGREED = "agreed"

#: Split modes (Splitwise pattern) — real group expenses are rarely equal.
SPLIT_EQUAL = "equal"
SPLIT_PERCENT = "percent"
SPLIT_EXACT = "exact"

#: The store's own DDL — the native path executes it (plus the
#: additive ALTERs in _init_schema for older group DBs) and the seam
#: mapping is derived from it, so the two can never drift. The seam
#: DDL carries the FINAL shape (destination / dates on group_trips,
#: split / shares_json / category on expenses); the ALTERs stay a
#: native-path concern, and imported pre-ALTER rows take those
#: columns from the DDL defaults.
_TRIPS_DDL = """CREATE TABLE IF NOT EXISTS group_trips (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    members_json TEXT NOT NULL DEFAULT '[]',
    created_by TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0,
    destination TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '')"""
_POLLS_DDL = """CREATE TABLE IF NOT EXISTS polls (
    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
    question TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '[]',
    deadline REAL NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0)"""
_VOTES_DDL = """CREATE TABLE IF NOT EXISTS votes (
    poll_id TEXT NOT NULL, member TEXT NOT NULL,
    option_idx INTEGER NOT NULL,
    PRIMARY KEY (poll_id, member))"""
_EXPENSES_DDL = """CREATE TABLE IF NOT EXISTS expenses (
    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
    who_paid TEXT NOT NULL, amount_kobo INTEGER NOT NULL,
    for_whom_json TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0,
    split TEXT NOT NULL DEFAULT 'equal',
    shares_json TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL DEFAULT '')"""
_PAYMENTS_DDL = """CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
    from_member TEXT NOT NULL, to_member TEXT NOT NULL,
    amount_kobo INTEGER NOT NULL,
    created_at REAL NOT NULL DEFAULT 0)"""
_BUDGETS_DDL = """CREATE TABLE IF NOT EXISTS budgets (
    trip_id TEXT NOT NULL, member TEXT NOT NULL,
    amount_kobo INTEGER NOT NULL,
    PRIMARY KEY (trip_id, member))"""
_LEGS_DDL = """CREATE TABLE IF NOT EXISTS legs (
    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
    member TEXT NOT NULL, flight_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0)"""
_PROPOSALS_DDL = """CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
    member TEXT NOT NULL, idea TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed',
    created_at REAL NOT NULL DEFAULT 0)"""
_RSVPS_DDL = """CREATE TABLE IF NOT EXISTS rsvps (
    trip_id TEXT NOT NULL, member TEXT NOT NULL,
    status TEXT NOT NULL, updated_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (trip_id, member))"""
_DDL = ";\n".join((_TRIPS_DDL, _POLLS_DDL, _VOTES_DDL, _EXPENSES_DDL,
                   _PAYMENTS_DDL, _BUDGETS_DDL, _LEGS_DDL, _PROPOSALS_DDL,
                   _RSVPS_DDL))
_TABLES = ("group_trips", "polls", "votes", "expenses", "payments",
           "budgets", "legs", "proposals", "rsvps")

#: RSVP statuses, shared by the store and the community bridge
#: (community_impl.py). One source of truth — a bad status is never
#: silently coerced to 'maybe'.
_RSVP_STATUSES = ("going", "maybe", "declined")


def compute_shares(amount_kobo: int, members: list[str], *,
                   split: str = SPLIT_EQUAL,
                   shares: list[float] | list[int] | None = None
                   ) -> list[int]:
    """Per-member kobo shares that sum EXACTLY to amount_kobo. Pure.

    split="equal": divmod dust distribution. split="percent": shares are
    percentages (must total ~100). split="exact": shares are kobo amounts
    (must total exactly). Integer math throughout — no float dust.
    """
    # Wave 9: zero amount returns one zero per member (the old []
    # broke zip alignment with members); negative amounts/members
    # are caller bugs and raise instead of silently vanishing money.
    if isinstance(amount_kobo, bool):
        raise ValueError("amount_kobo must be an integer")
    amount_kobo = int(amount_kobo or 0)
    n = len(members)
    if amount_kobo < 0:
        raise ValueError("amount_kobo must be non-negative")
    if n == 0:
        if amount_kobo:
            raise ValueError("cannot split an expense among no members")
        return []
    split = (split or SPLIT_EQUAL).lower()
    if amount_kobo == 0 and split != SPLIT_EXACT:
        return [0] * n
    if split == SPLIT_PERCENT:
        pcts = list(shares or [])
        # 1e-9 slack: 33.33×3 = 99.99 must pass the 0.01 tolerance —
        # in float it lands a hair OVER 0.01 away from 100.
        if any(float(p) < 0 for p in pcts):
            raise ValueError("percent shares must be non-negative")
        if len(pcts) != n or abs(sum(pcts) - 100) > 0.01 + 1e-9:
            raise ValueError("percent split needs one % per member "
                             "totalling 100")
        total_pct = sum(pcts)
        if total_pct <= 0:
            raise ValueError("percent split needs one % per member "
                             "totalling 100")
        # Percentages are PROPORTIONS of the bill: divide by their
        # actual total, not by 100. Totals a hair over 100 (100.009)
        # otherwise produced shares summing to MORE than the expense —
        # the dust loop below only ever adds kobo, never removes.
        raw = [amount_kobo * p / total_pct for p in pcts]
    elif split == SPLIT_EXACT:
        exact = [int(x) for x in (shares or [])]
        if any(x < 0 for x in exact):
            raise ValueError("exact shares must be non-negative")
        if len(exact) != n or sum(exact) != amount_kobo:
            raise ValueError("exact split needs one kobo amount per member "
                             "totalling the expense")
        return exact
    else:
        raw = [amount_kobo / n] * n
    floors = [int(x) for x in raw]
    dust = amount_kobo - sum(floors)
    # first members absorb the leftover kobo — sums exactly, no dust lost
    for i in range(dust):
        floors[i % n] += 1
    if dust < 0:
        # Float guard: never hand back shares above the expense —
        # trim the excess from the largest shares, never below zero.
        order = sorted(range(n), key=lambda i: floors[i], reverse=True)
        remaining = -dust
        while remaining > 0:
            progressed = False
            for i in order:
                if remaining <= 0:
                    break
                if floors[i] > 0:
                    floors[i] -= 1
                    remaining -= 1
                    progressed = True
            if not progressed:
                break
    return floors


def _sanitize_group_key(group_key: str) -> str:
    """Make a group key safe as a filename (platform:chat_id → platform_chat_id)."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", group_key).strip("_") or "group"


def _now() -> float:
    return time.time()


# ── data model ─────────────────────────────────────────────────────────────


@dataclass
class GroupTrip:
    """One group trip living in one group chat."""
    id: str
    name: str
    members: list[str] = field(default_factory=list)
    created_by: str = ""
    created_at: float = 0.0
    destination: str = ""
    start_date: str = ""   # YYYY-MM-DD
    end_date: str = ""     # YYYY-MM-DD


@dataclass
class GroupPoll:
    """A decision object with a deadline (Troupe pattern)."""
    id: str
    trip_id: str
    question: str
    options: list[str] = field(default_factory=list)
    deadline: float = 0.0          # 0 = no deadline
    created_by: str = ""
    created_at: float = 0.0

    def is_closed(self, now: float | None = None) -> bool:
        now = now if now is not None else _now()
        return bool(self.deadline) and now >= self.deadline


@dataclass
class GroupExpense:
    """One shared expense (Splitwise pattern)."""
    id: str
    trip_id: str
    who_paid: str
    amount_kobo: int
    for_whom: list[str] = field(default_factory=list)  # empty = all members
    description: str = ""
    created_at: float = 0.0
    split: str = SPLIT_EQUAL            # equal | percent | exact
    shares_kobo: list[int] = field(default_factory=list)  # per for_whom
    category: str = ""                 # food, stay, transport, fun…


@dataclass
class GroupPayment:
    """A recorded settle-up payment (partial supported)."""
    id: str
    trip_id: str
    from_member: str
    to_member: str
    amount_kobo: int
    created_at: float = 0.0


@dataclass
class TripLeg:
    """One traveler's flight leg (G8Trip pattern)."""
    id: str
    trip_id: str
    member: str
    flight: dict = field(default_factory=dict)  # Flight.asdict()
    note: str = ""
    created_at: float = 0.0


@dataclass
class TripProposal:
    """A proposal (idea) vs an agreed item — different objects (Plan Harmony)."""
    id: str
    trip_id: str
    member: str
    idea: str
    status: str = _PROPOSAL_PROPOSED   # proposed | agreed
    created_at: float = 0.0


# ── store ──────────────────────────────────────────────────────────────────


class GroupTripStore:
    """SQLite-backed group trip store. Group-scoped, never raises on reads.

    One database file per group chat (``<sanitized group key>.db``) under
    ``~/.nomorals/community/group_trips/`` (``$NM_HOME`` when set).

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as travel-groups): one
    file per group chat becomes one collection namespace per group
    key — ``travel-groups--<sanitized group key>__<table>`` — with
    its own import marker, so each group's file lazy-imports once
    into its own collections and no group can see another's trips,
    expenses or polls. Composite PKs (votes, budgets) ride the
    joined document id; their parts live only in _id, so per-poll
    vote reads scan the namespaced table and filter in Python.
    Money is never stored state: splits are single-row writes with
    shares precomputed by the pure ``compute_shares``, and
    balances / settlement / rollups are recomputed reads over
    finds. The file's existing rows are imported once, through the
    same mapping, at first construction.
    """

    def __init__(self, group_key: str, db_path: str = "",
                 *, store: Any = None) -> None:
        gkey = _sanitize_group_key(group_key or "group")
        path = db_path or str(Path(_default_dir()) / f"{gkey}.db")
        self.group_key = gkey
        self._db: sqlite3.Connection | None = None
        self._port: Any = None
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port(
                "travel-groups", _DDL, _TABLES,
                None if path == ":memory:" else path,
                store=store, namespace_suffix=gkey)
            if port is not None:
                self._import_into(port)
                self._port = port
                return
            # Wave 9: thread-local hardened connection (WAL +
            # busy_timeout) — a bare raw connect crashed
            # cross-thread and locked under parallel groups.
            from ..storage.db import organ_connection
            self._db = organ_connection(path)
            self._db.row_factory = sqlite3.Row
            self._init_schema()
        except Exception:  # noqa: BLE001 — a bad DB path is an empty store
            _log.warning("group_trips: db unavailable, running empty",
                         exc_info=True)
            self._db = None
            self._port = None

    def _import_into(self, port: Any) -> None:
        """One-time lazy import of the group's file into its
        namespaced seam collections. Every table is primary-keyed
        (votes and budgets by their composite keys), so rows port
        as-is through their RowTables — the joined document id
        carries the composite parts. Runs through ensure_imported:
        one-time, idempotent — a live namespaced store is adopted,
        never overwritten."""
        def _make(table: Any) -> Any:
            def write(rows: list[dict[str, Any]]) -> int:
                for row in rows:
                    table.put(row)
                return len(rows)
            return write

        writers = {name: _make(port.tables[name]) for name in _TABLES}
        port.ensure_imported(writers)

    # -- schema ---------------------------------------------------------

    def _init_schema(self) -> None:
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS group_trips (
                id TEXT PRIMARY KEY, name TEXT NOT NULL,
                members_json TEXT NOT NULL DEFAULT '[]',
                created_by TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS polls (
                id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
                question TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '[]',
                deadline REAL NOT NULL DEFAULT 0,
                created_by TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS votes (
                poll_id TEXT NOT NULL, member TEXT NOT NULL,
                option_idx INTEGER NOT NULL,
                PRIMARY KEY (poll_id, member));
            CREATE TABLE IF NOT EXISTS expenses (
                id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
                who_paid TEXT NOT NULL, amount_kobo INTEGER NOT NULL,
                for_whom_json TEXT NOT NULL DEFAULT '[]',
                description TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS payments (
                id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
                from_member TEXT NOT NULL, to_member TEXT NOT NULL,
                amount_kobo INTEGER NOT NULL,
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS budgets (
                trip_id TEXT NOT NULL, member TEXT NOT NULL,
                amount_kobo INTEGER NOT NULL,
                PRIMARY KEY (trip_id, member));
            CREATE TABLE IF NOT EXISTS legs (
                id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
                member TEXT NOT NULL, flight_json TEXT NOT NULL DEFAULT '{}',
                note TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY, trip_id TEXT NOT NULL,
                member TEXT NOT NULL, idea TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'proposed',
                created_at REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS rsvps (
                trip_id TEXT NOT NULL, member TEXT NOT NULL,
                status TEXT NOT NULL, updated_at REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (trip_id, member));
        """)
        # additive migrations for older group DBs
        for _ddl in (
            "ALTER TABLE group_trips ADD COLUMN destination TEXT DEFAULT ''",
            "ALTER TABLE group_trips ADD COLUMN start_date TEXT DEFAULT ''",
            "ALTER TABLE group_trips ADD COLUMN end_date TEXT DEFAULT ''",
            "ALTER TABLE expenses ADD COLUMN split TEXT DEFAULT 'equal'",
            "ALTER TABLE expenses ADD COLUMN shares_json TEXT DEFAULT '[]'",
            "ALTER TABLE expenses ADD COLUMN category TEXT DEFAULT ''",
        ):
            try:
                self._db.execute(_ddl)
            except Exception:  # noqa: BLE001 — already migrated
                pass
        self._db.commit()

    # -- trips ----------------------------------------------------------

    def create_trip(self, name: str, members: list[str],
                    created_by: str = "",
                    destination: str = "",
                    start_date: str = "",
                    end_date: str = "") -> GroupTrip:
        name = (name or "").strip() or "Group trip"
        seen: list[str] = []
        for m in members or []:
            m = (m or "").strip()
            if m and m not in seen:
                seen.append(m)
        if created_by and created_by not in seen:
            seen.append(created_by)
        trip = GroupTrip(id="gtrip_" + new_short_id(length=8), name=name,
                         members=seen, created_by=created_by,
                         created_at=_now(),
                         destination=(destination or "").strip(),
                         start_date=(start_date or "").strip(),
                         end_date=(end_date or "").strip())
        if self._port is not None:
            self._port.tables["group_trips"].put({
                "id": trip.id, "name": trip.name,
                "members_json": json.dumps(trip.members),
                "created_by": trip.created_by,
                "created_at": trip.created_at,
                "destination": trip.destination,
                "start_date": trip.start_date,
                "end_date": trip.end_date})
            return trip
        self._db.execute(
            "INSERT INTO group_trips (id, name, members_json, created_by,"
            " created_at, destination, start_date, end_date)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (trip.id, trip.name, json.dumps(trip.members),
             trip.created_by, trip.created_at, trip.destination,
             trip.start_date, trip.end_date))
        self._db.commit()
        return trip

    def _trip_from_row(self, row: sqlite3.Row | dict[str, Any]) -> GroupTrip:
        cols = set(row.keys())
        return GroupTrip(
            id=row["id"], name=row["name"],
            members=json.loads(row["members_json"] or "[]"),
            created_by=row["created_by"],
            created_at=row["created_at"],
            destination=row["destination"] if "destination" in cols else "",
            start_date=row["start_date"] if "start_date" in cols else "",
            end_date=row["end_date"] if "end_date" in cols else "")

    def get_trip(self, trip_id: str) -> GroupTrip | None:
        try:
            if self._port is not None:
                row = self._port.tables["group_trips"].get(trip_id)
            else:
                row = self._db.execute(
                    "SELECT * FROM group_trips WHERE id = ?", (trip_id,)
                ).fetchone()
        except Exception:  # noqa: BLE001
            _log.debug("get_trip failed", exc_info=True)
            return None
        if row is None:
            return None
        return self._trip_from_row(row)

    def list_trips(self) -> list[GroupTrip]:
        try:
            if self._port is not None:
                rows = self._port.tables["group_trips"].all()
                rows = sorted(rows, key=lambda r: r["created_at"],
                              reverse=True)
            else:
                rows = self._db.execute(
                    "SELECT * FROM group_trips ORDER BY created_at DESC").fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [self._trip_from_row(r) for r in rows]

    def set_trip_details(self, trip_id: str, *,
                         destination: str | None = None,
                         start_date: str | None = None,
                         end_date: str | None = None) -> GroupTrip | None:
        """Set destination / dates on a trip. Returns the updated trip."""
        trip = self.get_trip(trip_id)
        if trip is None:
            return None
        if destination is not None:
            trip.destination = destination.strip()
        if start_date is not None:
            trip.start_date = start_date.strip()
        if end_date is not None:
            trip.end_date = end_date.strip()
        if self._port is not None:
            self._port.tables["group_trips"].update(trip.id, {
                "destination": trip.destination,
                "start_date": trip.start_date,
                "end_date": trip.end_date})
            return trip
        self._db.execute(
            "UPDATE group_trips SET destination = ?, start_date = ?,"
            " end_date = ? WHERE id = ?",
            (trip.destination, trip.start_date, trip.end_date, trip.id))
        self._db.commit()
        return trip

    def leave_trip(self, trip_id: str,
                   member: str) -> tuple[bool, str]:
        """Settle-guard: can't leave with a nonzero balance."""
        trip = self.get_trip(trip_id)
        if trip is None:
            return False, "no such trip."
        member = (member or "").strip()
        if member not in trip.members:
            return False, "you're not on this trip."
        bal = self.balances(trip_id).get(member, 0)
        if bal != 0:
            if bal > 0:
                return False, (f"settle up first — the group owes you "
                               f"{_naira(bal)}.")
            return False, (f"settle up first — you still owe "
                           f"{_naira(-bal)}.")
        trip.members = [m for m in trip.members if m != member]
        if self._port is not None:
            self._port.tables["group_trips"].update(
                trip.id, {"members_json": json.dumps(trip.members)})
        else:
            self._db.execute(
                "UPDATE group_trips SET members_json = ? WHERE id = ?",
                (json.dumps(trip.members), trip.id))
            self._db.commit()
        return True, f"{member} left {trip.name}."

    def add_member(self, trip_id: str, member: str) -> GroupTrip | None:
        trip = self.get_trip(trip_id)
        if trip is None:
            return None
        member = (member or "").strip()
        if member and member not in trip.members:
            trip.members.append(member)
            if self._port is not None:
                self._port.tables["group_trips"].update(
                    trip.id, {"members_json": json.dumps(trip.members)})
            else:
                self._db.execute(
                    "UPDATE group_trips SET members_json = ? WHERE id = ?",
                    (json.dumps(trip.members), trip.id))
                self._db.commit()
        return trip

    # -- polls ----------------------------------------------------------

    def create_poll(self, trip_id: str, question: str, options: list[str],
                    deadline: float = 0.0,
                    created_by: str = "") -> GroupPoll | None:
        if self.get_trip(trip_id) is None:
            return None
        opts = [o.strip() for o in (options or []) if o and o.strip()]
        if len(opts) < 2:
            return None
        poll = GroupPoll(id="poll_" + new_short_id(length=8), trip_id=trip_id,
                         question=(question or "").strip() or "Decision",
                         options=opts, deadline=float(deadline or 0.0),
                         created_by=created_by, created_at=_now())
        if self._port is not None:
            self._port.tables["polls"].put({
                "id": poll.id, "trip_id": poll.trip_id,
                "question": poll.question,
                "options_json": json.dumps(poll.options),
                "deadline": poll.deadline,
                "created_by": poll.created_by,
                "created_at": poll.created_at})
            return poll
        self._db.execute(
            "INSERT INTO polls (id, trip_id, question, options_json, deadline,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (poll.id, poll.trip_id, poll.question,
             json.dumps(poll.options), poll.deadline,
             poll.created_by, poll.created_at))
        self._db.commit()
        return poll

    def get_poll(self, poll_id: str) -> GroupPoll | None:
        try:
            if self._port is not None:
                row = self._port.tables["polls"].get(poll_id)
            else:
                row = self._db.execute(
                    "SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        except Exception:  # noqa: BLE001
            return None
        if row is None:
            return None
        return GroupPoll(id=row["id"], trip_id=row["trip_id"],
                         question=row["question"],
                         options=json.loads(row["options_json"] or "[]"),
                         deadline=row["deadline"],
                         created_by=row["created_by"],
                         created_at=row["created_at"])

    def vote(self, poll_id: str, member: str, option: str | int) -> bool:
        """Record one member's vote. Returns False when invalid/closed."""
        poll = self.get_poll(poll_id)
        if poll is None or poll.is_closed():
            return False
        idx = self._option_index(poll, option)
        if idx is None:
            return False
        member = (member or "").strip() or "anon"
        if self._port is not None:
            # put is an upsert — the seam twin of INSERT OR REPLACE.
            self._port.tables["votes"].put({
                "poll_id": poll_id, "member": member, "option_idx": idx})
            return True
        self._db.execute(
            "INSERT OR REPLACE INTO votes (poll_id, member, option_idx)"
            " VALUES (?, ?, ?)", (poll_id, member, idx))
        self._db.commit()
        return True

    @staticmethod
    def _option_index(poll: GroupPoll, option: str | int) -> int | None:
        if isinstance(option, int):
            return option if 0 <= option < len(poll.options) else None
        text = str(option or "").strip().lower()
        for i, opt in enumerate(poll.options):
            if opt.lower() == text or str(i + 1) == text:
                return i
        return None

    def poll_result(self, poll_id: str) -> dict[str, Any] | None:
        poll = self.get_poll(poll_id)
        if poll is None:
            return None
        try:
            if self._port is not None:
                # the composite key parts live only in the joined
                # document id, so a find on poll_id can never match
                # — scan the restored rows and filter in Python
                # (the planning-graph precedent).
                rows = [r for r in self._port.tables["votes"].all()
                        if r["poll_id"] == poll_id]
            else:
                rows = self._db.execute(
                    "SELECT member, option_idx FROM votes WHERE poll_id = ?",
                    (poll_id,)).fetchall()
        except Exception:  # noqa: BLE001
            rows = []
        counts = [0] * len(poll.options)
        voters: dict[str, int] = {}
        for r in rows:
            idx = r["option_idx"]
            if 0 <= idx < len(counts):
                counts[idx] += 1
                voters[r["member"]] = idx
        total = sum(counts)
        winner = max(range(len(counts)), key=lambda i: counts[i]) if total else None
        return {"poll": poll, "counts": counts, "total": total,
                "winner": winner, "closed": poll.is_closed(),
                "voters": voters}

    def polls_closing_soon(self, trip_id: str,
                           within_h: float = 24.0) -> list[GroupPoll]:
        """Open polls whose deadline lands within N hours (Troupe nudges)."""
        now = _now()
        out: list[GroupPoll] = []
        try:
            if self._port is not None:
                rows = self._port.tables["polls"].find(
                    {"trip_id": trip_id})
                # native returns insertion order; the seam find is
                # _id-ordered, so sort by creation to match it.
                rows = sorted(rows, key=lambda r: r["created_at"])
            else:
                rows = self._db.execute(
                    "SELECT * FROM polls WHERE trip_id = ?", (trip_id,)).fetchall()
        except Exception:  # noqa: BLE001
            return []
        for r in rows:
            poll = GroupPoll(id=r["id"], trip_id=r["trip_id"],
                             question=r["question"],
                             options=json.loads(r["options_json"] or "[]"),
                             deadline=r["deadline"],
                             created_by=r["created_by"],
                             created_at=r["created_at"])
            if (poll.deadline and not poll.is_closed(now)
                    and 0 < poll.deadline - now <= within_h * 3600):
                out.append(poll)
        return out

    def poll_nonvoters(self, poll_id: str) -> list[str]:
        """Trip members who haven't voted yet — the nudge list."""
        res = self.poll_result(poll_id)
        if res is None:
            return []
        trip = self.get_trip(res["poll"].trip_id)
        members = set(trip.members) if trip else set()
        return sorted(members - set(res["voters"]))

    # -- RSVPs (durable; the community bridge delegates here) ----------

    def record_rsvp(self, trip_id: str, member: str,
                    status: str) -> bool:
        """Record (or update) one member's RSVP on a trip.

        Raises ValueError on an unknown trip, an unknown status, or an
        empty member — a bad RSVP is never silently stored or coerced.
        Returns False only when the store itself is unavailable.
        """
        if self.get_trip(trip_id) is None:
            raise ValueError(f"no such trip {trip_id!r}")
        status = (status or "").strip().lower()
        if status not in _RSVP_STATUSES:
            raise ValueError(
                f"unknown RSVP status {status!r}; "
                f"expected {_RSVP_STATUSES}")
        member = (member or "").strip()
        if not member:
            raise ValueError("RSVP needs a member name")
        if self._port is not None:
            # put is an upsert — the seam twin of INSERT OR REPLACE.
            self._port.tables["rsvps"].put({
                "trip_id": trip_id, "member": member, "status": status,
                "updated_at": _now()})
            return True
        if self._db is None:
            return False
        self._db.execute(
            "INSERT OR REPLACE INTO rsvps (trip_id, member, status,"
            " updated_at) VALUES (?, ?, ?, ?)",
            (trip_id, member, status, _now()))
        self._db.commit()
        return True

    def rsvp_summary(self, trip_id: str) -> dict[str, Any]:
        """Counts + member lists per RSVP status. Members with no RSVP
        are listed under ``no_reply`` — silence is visible, not assumed.
        Raises ValueError on an unknown trip."""
        trip = self.get_trip(trip_id)
        if trip is None:
            raise ValueError(f"no such trip {trip_id!r}")
        try:
            if self._port is not None:
                # the composite key parts live only in the joined
                # document id, so scan the restored rows and filter in
                # Python (the votes precedent).
                rows = [r for r in self._port.tables["rsvps"].all()
                        if r["trip_id"] == trip_id]
            else:
                rows = self._db.execute(
                    "SELECT member, status FROM rsvps WHERE trip_id = ?",
                    (trip_id,)).fetchall()
        except Exception:  # noqa: BLE001
            rows = []
        table = {r["member"]: r["status"] for r in rows
                 if r["status"] in _RSVP_STATUSES}
        buckets: dict[str, list[str]] = {s: [] for s in _RSVP_STATUSES}
        buckets["no_reply"] = []
        for member in trip.members:
            rec = table.get(member)
            if rec is None:
                buckets["no_reply"].append(member)
            else:
                buckets[rec].append(member)
        return {
            "trip_id": trip_id,
            "counts": {k: len(v) for k, v in buckets.items()},
            "going": buckets["going"],
            "maybe": buckets["maybe"],
            "declined": buckets["declined"],
            "no_reply": buckets["no_reply"],
        }


    # -- expenses -------------------------------------------------------

    def add_expense(self, trip_id: str, who_paid: str, amount_kobo: int,
                    for_whom: list[str] | None, description: str = "",
                    *, split: str = SPLIT_EQUAL,
                    shares: list[float] | list[int] | None = None,
                    category: str = "",
                    ) -> GroupExpense | None:
        """Log a shared expense with a Splitwise-style split mode.

        split="equal" (default), "percent" (shares = % per member),
        "exact" (shares = kobo per member). Integer math, sums exactly.
        """
        trip = self.get_trip(trip_id)
        if trip is None:
            return None
        who_paid = (who_paid or "").strip() or "anon"
        amount_kobo = int(amount_kobo or 0)
        if amount_kobo <= 0:
            return None
        # empty for_whom = split among all trip members
        whom = [m for m in (for_whom or []) if m and m.strip()]
        if not whom:
            whom = list(trip.members) or [who_paid]
        if who_paid not in whom:
            whom = whom + [who_paid]
        split = (split or SPLIT_EQUAL).lower()
        if split not in (SPLIT_EQUAL, SPLIT_PERCENT, SPLIT_EXACT):
            return None
        try:
            shares_kobo = compute_shares(amount_kobo, whom,
                                         split=split, shares=shares)
        except ValueError:
            return None
        exp = GroupExpense(id="exp_" + new_short_id(length=8),
                           trip_id=trip_id, who_paid=who_paid,
                           amount_kobo=amount_kobo, for_whom=whom,
                           description=(description or "").strip(),
                           created_at=_now(), split=split,
                           shares_kobo=shares_kobo,
                           category=(category or "").strip().lower())
        if self._port is not None:
            self._port.tables["expenses"].put({
                "id": exp.id, "trip_id": exp.trip_id,
                "who_paid": exp.who_paid, "amount_kobo": exp.amount_kobo,
                "for_whom_json": json.dumps(exp.for_whom),
                "description": exp.description,
                "created_at": exp.created_at, "split": exp.split,
                "shares_json": json.dumps(exp.shares_kobo),
                "category": exp.category})
            return exp
        self._db.execute(
            "INSERT INTO expenses (id, trip_id, who_paid, amount_kobo,"
            " for_whom_json, description, created_at, split, shares_json,"
            " category) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (exp.id, exp.trip_id, exp.who_paid, exp.amount_kobo,
             json.dumps(exp.for_whom), exp.description, exp.created_at,
             exp.split, json.dumps(exp.shares_kobo), exp.category))
        self._db.commit()
        return exp

    def _expense_from_row(self, r: sqlite3.Row | dict[str, Any]) -> GroupExpense:
        cols = set(r.keys())
        whom = json.loads(r["for_whom_json"] or "[]")
        shares = (json.loads(r["shares_json"] or "[]")
                  if "shares_json" in cols and r["shares_json"] else [])
        if len(shares) != len(whom):
            # legacy rows (pre-split) → equal split
            shares = compute_shares(r["amount_kobo"], whom)
        return GroupExpense(
            id=r["id"], trip_id=r["trip_id"], who_paid=r["who_paid"],
            amount_kobo=r["amount_kobo"], for_whom=whom,
            description=r["description"], created_at=r["created_at"],
            split=r["split"] if "split" in cols and r["split"] else SPLIT_EQUAL,
            shares_kobo=shares,
            category=r["category"] if "category" in cols else "")

    def list_expenses(self, trip_id: str) -> list[GroupExpense]:
        try:
            if self._port is not None:
                rows = self._port.tables["expenses"].find(
                    {"trip_id": trip_id})
                rows = sorted(rows, key=lambda r: r["created_at"])
            else:
                rows = self._db.execute(
                    "SELECT * FROM expenses WHERE trip_id = ?"
                    " ORDER BY created_at", (trip_id,)).fetchall()
        except Exception as exc:  # noqa: BLE001
            record_failure("groups.list_expenses", exc)
            return []
        return [self._expense_from_row(r) for r in rows]

    def balances(self, trip_id: str) -> dict[str, int]:
        """Net balance per person in kobo (expenses minus payments).

        Positive = owed money. The source of truth is expenses +
        recorded payments — recomputed, never stored.
        """
        bal: dict[str, int] = {}
        for exp in self.list_expenses(trip_id):
            bal[exp.who_paid] = bal.get(exp.who_paid, 0) + exp.amount_kobo
            for person, share in zip(exp.for_whom, exp.shares_kobo):
                bal[person] = bal.get(person, 0) - share
        for pay in self.list_payments(trip_id):
            bal[pay.from_member] = bal.get(pay.from_member, 0) + pay.amount_kobo
            bal[pay.to_member] = bal.get(pay.to_member, 0) - pay.amount_kobo
        return bal

    def settlement(self, trip_id: str) -> list[tuple[str, str, int]]:
        """Minimized (debtor, creditor, amount_kobo) transfers to settle up."""
        return settle_balances(self.balances(trip_id))

    # -- payments (recorded settle-ups) -----------------------------------

    def record_payment(self, trip_id: str, from_member: str, to_member: str,
                       amount_kobo: int) -> GroupPayment | None:
        """Record that from_member paid to_member (partial allowed)."""
        if self.get_trip(trip_id) is None:
            return None
        from_member = (from_member or "").strip() or "anon"
        to_member = (to_member or "").strip()
        amount_kobo = int(amount_kobo or 0)
        if not to_member or amount_kobo <= 0 or from_member == to_member:
            return None
        pay = GroupPayment(id="pay_" + new_short_id(length=8),
                           trip_id=trip_id, from_member=from_member,
                           to_member=to_member, amount_kobo=amount_kobo,
                           created_at=_now())
        if self._port is not None:
            self._port.tables["payments"].put({
                "id": pay.id, "trip_id": pay.trip_id,
                "from_member": pay.from_member,
                "to_member": pay.to_member,
                "amount_kobo": pay.amount_kobo,
                "created_at": pay.created_at})
            return pay
        self._db.execute(
            "INSERT INTO payments (id, trip_id, from_member, to_member,"
            " amount_kobo, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (pay.id, pay.trip_id, pay.from_member, pay.to_member,
             pay.amount_kobo, pay.created_at))
        self._db.commit()
        return pay

    def list_payments(self, trip_id: str) -> list[GroupPayment]:
        try:
            if self._port is not None:
                rows = self._port.tables["payments"].find(
                    {"trip_id": trip_id})
                rows = sorted(rows, key=lambda r: r["created_at"])
            else:
                rows = self._db.execute(
                    "SELECT * FROM payments WHERE trip_id = ?"
                    " ORDER BY created_at", (trip_id,)).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [GroupPayment(
            id=r["id"], trip_id=r["trip_id"],
            from_member=r["from_member"], to_member=r["to_member"],
            amount_kobo=r["amount_kobo"], created_at=r["created_at"])
            for r in rows]

    # -- budgets ----------------------------------------------------------

    def set_budget(self, trip_id: str, member: str,
                   amount_kobo: int) -> bool:
        if self.get_trip(trip_id) is None:
            return False
        member = (member or "").strip()
        if not member or int(amount_kobo or 0) <= 0:
            return False
        if self._port is not None:
            # put is an upsert — the seam twin of INSERT OR REPLACE.
            self._port.tables["budgets"].put({
                "trip_id": trip_id, "member": member,
                "amount_kobo": int(amount_kobo)})
            return True
        self._db.execute(
            "INSERT OR REPLACE INTO budgets (trip_id, member, amount_kobo)"
            " VALUES (?, ?, ?)", (trip_id, member, int(amount_kobo)))
        self._db.commit()
        return True

    def get_budget(self, trip_id: str, member: str) -> int:
        try:
            if self._port is not None:
                # composite key: address the joined document id.
                row = self._port.tables["budgets"].get(
                    "\x1f".join((trip_id, member)))
            else:
                row = self._db.execute(
                    "SELECT amount_kobo FROM budgets WHERE trip_id = ?"
                    " AND member = ?", (trip_id, member)).fetchone()
        except Exception:  # noqa: BLE001
            return 0
        return int(row["amount_kobo"]) if row else 0

    def spending(self, trip_id: str, member: str) -> int:
        """Total kobo this member owes across expenses (their shares)."""
        total = 0
        for exp in self.list_expenses(trip_id):
            for person, share in zip(exp.for_whom, exp.shares_kobo):
                if person == member:
                    total += share
        return total

    def member_totals(self, trip_id: str) -> dict[str, dict[str, int]]:
        """Per-person rollup: spent (shares), paid (out of pocket),
        net balance, budget, remaining."""
        trip = self.get_trip(trip_id)
        if trip is None:
            return {}
        people = set(trip.members)
        for exp in self.list_expenses(trip_id):
            people.add(exp.who_paid)
            people.update(exp.for_whom)
        bal = self.balances(trip_id)
        out: dict[str, dict[str, int]] = {}
        for p in sorted(people):
            spent = self.spending(trip_id, p)
            paid = sum(e.amount_kobo for e in self.list_expenses(trip_id)
                       if e.who_paid == p)
            budget = self.get_budget(trip_id, p)
            out[p] = {"spent": spent, "paid": paid,
                      "balance": bal.get(p, 0), "budget": budget,
                      "remaining": budget - spent if budget else 0}
        return out

    def category_totals(self, trip_id: str) -> dict[str, int]:
        """Kobo per expense category (Wanderlog-style rollup)."""
        totals: dict[str, int] = {}
        for exp in self.list_expenses(trip_id):
            cat = exp.category or "other"
            totals[cat] = totals.get(cat, 0) + exp.amount_kobo
        return dict(sorted(totals.items(), key=lambda kv: -kv[1]))

    def trip_overview(self, trip_id: str) -> str:
        """The money dashboard: per-person budgets with bars, categories,
        settle-up preview."""
        trip = self.get_trip(trip_id)
        if trip is None:
            return "no such group trip."
        lines = [f"🧳 {trip.name}"]
        if trip.destination:
            dates = ""
            if trip.start_date:
                dates = f" · {trip.start_date}" + (
                    f" → {trip.end_date}" if trip.end_date else "")
            lines.append(f"📍 {trip.destination}{dates}")
        totals = self.member_totals(trip_id)
        if totals:
            lines.append("\n💰 per person:")
            for person, t in totals.items():
                bit = f"  • {person}: spent {_naira(t['spent'])}"
                if t["budget"]:
                    pct = min(100, int(t["spent"] / t["budget"] * 100))
                    bit += (f" of {_naira(t['budget'])} "
                            f"{_bar(pct)}")
                    if t["remaining"] < 0:
                        bit += " ⚠️ over"
                if t["balance"] > 0:
                    bit += f" · owed {_naira(t['balance'])}"
                elif t["balance"] < 0:
                    bit += f" · owes {_naira(-t['balance'])}"
                lines.append(bit)
        cats = self.category_totals(trip_id)
        if cats:
            lines.append("\n📊 by category:")
            for cat, amt in cats.items():
                lines.append(f"  • #{cat}: {_naira(amt)}")
        transfers = self.settlement(trip_id)
        if transfers:
            lines.append("\n🧾 settle up:")
            for debtor, creditor, amt in transfers[:5]:
                lines.append(f"  • {debtor} → {creditor}: {_naira(amt)}")
            if len(transfers) > 5:
                lines.append(f"  … +{len(transfers) - 5} more")
        else:
            lines.append("\n✅ everyone's settled up.")
        return "\n".join(lines)


    # -- legs (per-traveler) ----------------------------------------------

    def add_leg(self, trip_id: str, member: str,
                flight: Flight | dict, note: str = "") -> TripLeg | None:
        trip = self.get_trip(trip_id)
        if trip is None:
            return None
        member = (member or "").strip() or "anon"
        fdict = asdict(flight) if isinstance(flight, Flight) else dict(flight or {})
        leg = TripLeg(id="leg_" + new_short_id(length=8), trip_id=trip_id,
                      member=member, flight=fdict,
                      note=(note or "").strip(), created_at=_now())
        if self._port is not None:
            self._port.tables["legs"].put({
                "id": leg.id, "trip_id": leg.trip_id,
                "member": leg.member,
                "flight_json": json.dumps(leg.flight),
                "note": leg.note, "created_at": leg.created_at})
            return leg
        self._db.execute(
            "INSERT INTO legs (id, trip_id, member, flight_json, note,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (leg.id, leg.trip_id, leg.member, json.dumps(leg.flight),
             leg.note, leg.created_at))
        self._db.commit()
        return leg

    def list_legs(self, trip_id: str) -> list[TripLeg]:
        try:
            if self._port is not None:
                rows = self._port.tables["legs"].find(
                    {"trip_id": trip_id})
                rows = sorted(rows, key=lambda r: r["created_at"])
            else:
                rows = self._db.execute(
                    "SELECT * FROM legs WHERE trip_id = ? ORDER BY created_at",
                    (trip_id,)).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [TripLeg(id=r["id"], trip_id=r["trip_id"], member=r["member"],
                        flight=json.loads(r["flight_json"] or "{}"),
                        note=r["note"], created_at=r["created_at"])
                for r in rows]

    # -- proposals vs agreed (Plan Harmony duality) -------------------------

    def propose(self, trip_id: str, member: str, idea: str) -> TripProposal | None:
        if self.get_trip(trip_id) is None:
            return None
        idea = (idea or "").strip()
        if not idea:
            return None
        prop = TripProposal(id="prop_" + new_short_id(length=8),
                            trip_id=trip_id,
                            member=(member or "").strip() or "anon",
                            idea=idea, status=_PROPOSAL_PROPOSED,
                            created_at=_now())
        if self._port is not None:
            self._port.tables["proposals"].put({
                "id": prop.id, "trip_id": prop.trip_id,
                "member": prop.member, "idea": prop.idea,
                "status": prop.status, "created_at": prop.created_at})
            return prop
        self._db.execute(
            "INSERT INTO proposals (id, trip_id, member, idea, status,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (prop.id, prop.trip_id, prop.member, prop.idea,
             prop.status, prop.created_at))
        self._db.commit()
        return prop

    def agree(self, trip_id: str, proposal_id: str) -> TripProposal | None:
        try:
            if self._port is not None:
                row = self._port.tables["proposals"].get(proposal_id)
                if row is None or row["trip_id"] != trip_id:
                    return None
                self._port.tables["proposals"].update(
                    proposal_id, {"status": _PROPOSAL_AGREED})
            else:
                row = self._db.execute(
                    "SELECT * FROM proposals WHERE id = ? AND trip_id = ?",
                    (proposal_id, trip_id)).fetchone()
                if row is None:
                    return None
                self._db.execute(
                    "UPDATE proposals SET status = ? WHERE id = ?",
                    (_PROPOSAL_AGREED, proposal_id))
                self._db.commit()
        except Exception:  # noqa: BLE001
            return None
        return TripProposal(id=row["id"], trip_id=row["trip_id"],
                            member=row["member"], idea=row["idea"],
                            status=_PROPOSAL_AGREED,
                            created_at=row["created_at"])

    def list_proposals(self, trip_id: str,
                       status: str = "") -> list[TripProposal]:
        try:
            if self._port is not None:
                filt: dict[str, Any] = {"trip_id": trip_id}
                if status:
                    filt["status"] = status
                rows = self._port.tables["proposals"].find(filt)
                rows = sorted(rows, key=lambda r: r["created_at"])
            elif status:
                rows = self._db.execute(
                    "SELECT * FROM proposals WHERE trip_id = ? AND status = ?"
                    " ORDER BY created_at", (trip_id, status)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM proposals WHERE trip_id = ?"
                    " ORDER BY created_at", (trip_id,)).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [TripProposal(id=r["id"], trip_id=r["trip_id"],
                             member=r["member"], idea=r["idea"],
                             status=r["status"], created_at=r["created_at"])
                for r in rows]

    # -- merged itinerary ---------------------------------------------------

    def merged_itinerary(self, trip_id: str) -> str:
        trip = self.get_trip(trip_id)
        if trip is None:
            return "no such group trip."
        return merged_itinerary(trip, self.list_legs(trip_id),
                                self.list_proposals(trip_id, _PROPOSAL_AGREED))



# ── settlement ─────────────────────────────────────────────────────────────


def settle_balances(balances: dict[str, int]) -> list[tuple[str, str, int]]:
    """Greedy minimized settlement: fewest transfers to zero everyone out.

    Debtors (negative) pay creditors (positive), largest amounts first.
    Honest note: greedy is near-optimal, not provably minimal — the exact
    minimum is NP-hard (subset-sum flavour). In practice it lands within
    one transfer of optimal. Pure function — testable without a database.
    """
    debtors = sorted(((p, -b) for p, b in balances.items() if b < 0),
                     key=lambda x: -x[1])
    creditors = sorted(((p, b) for p, b in balances.items() if b > 0),
                       key=lambda x: -x[1])
    transfers: list[tuple[str, str, int]] = []
    i = j = 0
    debtors = [list(d) for d in debtors]
    creditors = [list(c) for c in creditors]
    while i < len(debtors) and j < len(creditors):
        d_person, d_amt = debtors[i]
        c_person, c_amt = creditors[j]
        pay = min(d_amt, c_amt)
        if pay > 0:
            transfers.append((d_person, c_person, pay))
        debtors[i][1] -= pay
        creditors[j][1] -= pay
        if debtors[i][1] <= 0:
            i += 1
        if creditors[j][1] <= 0:
            j += 1
    return transfers


def _naira(kobo: int) -> str:
    return f"₦{kobo / 100:,.0f}"


def _bar(pct: int, width: int = 10) -> str:
    """Budget progress bar: '██████░░░░ 60%'."""
    pct = max(0, min(100, int(pct)))
    filled = int(pct / 100 * width)
    return "█" * filled + "░" * (width - filled) + f" {pct}%"


def parse_naira_kobo(text: str) -> int | None:
    """Naira-first amount parsing: '5000', '5k', '₦5,000', '2.5k' → kobo."""
    raw = (text or "").strip().lower().replace("₦", "").replace(",", "")
    raw = re.sub(r"^(ngn|naira)\s*", "", raw)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*k?", raw)
    if not m:
        return None
    try:
        naira = float(m.group(1)) * (1000 if raw.endswith("k") else 1)
    except ValueError:
        return None
    return int(round(naira * 100))


def merged_itinerary(trip: GroupTrip, legs: list[TripLeg],
                     agreed: list[TripProposal]) -> str:
    """One readable view: every traveler's legs + the agreed items."""
    lines = [f"🧳 {trip.name} — group itinerary"]
    if legs:
        lines.append("\n✈️ Flights (per traveler):")
        for leg in legs:
            f = leg.flight or {}
            fn = f.get("flight_number") or "flight"
            route = ""
            if f.get("origin") and f.get("destination"):
                route = f"{f['origin']}→{f['destination']} "
            dep = f.get("departs", "")
            dep_s = f", departs {dep[11:16]}" if len(dep) > 12 else ""
            pnr = f", PNR {f['pnr']}" if f.get("pnr") else ""
            note = f" — {leg.note}" if leg.note else ""
            lines.append(f"  • {leg.member}: {route}{fn}{dep_s}{pnr}{note}")
    if agreed:
        lines.append("\n✅ Agreed:")
        for p in agreed:
            lines.append(f"  • {p.idea} ({p.member})")
    if not legs and not agreed:
        lines.append("\n(nothing planned yet — add legs and proposals!)")
    return "\n".join(lines)


# ── chat: /gtrip (group chats only) ─────────────────────────────────────────


_DEADLINE_RE = re.compile(r"\bdeadline\s+(\d+)\s*([mhd])\s*$", re.IGNORECASE)


def _parse_deadline(tail: str) -> tuple[str, float]:
    """Pull a trailing 'deadline 2h' off the tail → (rest, epoch)."""
    m = _DEADLINE_RE.search(tail or "")
    if not m:
        return tail, 0.0
    qty, unit = int(m.group(1)), m.group(2).lower()
    secs = {"m": 60, "h": 3600, "d": 86400}[unit] * qty
    return _DEADLINE_RE.sub("", tail).strip(), _now() + secs


def _group_key(chat: Any) -> str:
    platform = getattr(chat, "platform", "") or "chat"
    cid = getattr(chat, "id", "") or getattr(chat, "chat_id", "") or "main"
    return f"{platform}:{cid}"


def _default_trip(store: GroupTripStore) -> GroupTrip | None:
    trips = store.list_trips()
    return trips[0] if len(trips) == 1 else None


def _resolve_trip(store: GroupTripStore, trip_id: str) -> GroupTrip | None:
    trip_id = (trip_id or "").strip()
    if trip_id:
        return store.get_trip(trip_id)
    return _default_trip(store)


def _fmt_deadline(poll: GroupPoll) -> str:
    if not poll.deadline:
        return "no deadline"
    left = poll.deadline - _now()
    if left <= 0:
        return "closed"
    if left >= 3600:
        return f"closes in {left / 3600:.1f}h"
    return f"closes in {left / 60:.0f}m"


def control_gtrip(tail: str, context: Any = None, chat: Any = None,
                  sender_id: str = "", sender: str = "") -> str:
    """``/gtrip`` — the group-travel stack. Group chats only; never raises.

    Not owner-gated: every group member drives it. State is group-scoped
    under ``~/.nomorals/community/group_trips/`` (``$NM_HOME`` when set).
    """
    try:
        if chat is None or getattr(chat, "kind", "dm") != "group":
            return ("Group trips live in group chats — polls, shared expenses"
                    " and legs need the whole crew. Try this in a group. 👥")
        data_dir = getattr(getattr(context, "settings", None),
                           "community_dir", None)
        if data_dir:
            db_path = str(Path(data_dir) / "group_trips" /
                          f"{_sanitize_group_key(_group_key(chat))}.db")
        else:
            db_path = ""
        store = GroupTripStore(_group_key(chat), db_path=db_path)
        user_id = (sender_id or "").strip() or (sender or "").strip() or "anon"
        name = (sender or "").strip() or user_id

        words = (tail or "").split(None, 1)
        sub = words[0].lower() if words else "help"
        rest = words[1] if len(words) > 1 else ""

        if sub == "new":
            trip = store.create_trip(rest or "Group trip", [name],
                                     created_by=name)
            return (f"🧳 Group trip created: **{trip.name}**\n"
                    f"ID: `{trip.id}`\nMembers: {', '.join(trip.members)}\n"
                    f"Now: `/gtrip poll`, `/gtrip expense`, `/gtrip leg`,"
                    f" `/gtrip propose`.")

        if sub == "list":
            trips = store.list_trips()
            if not trips:
                return "No group trips here yet — `/gtrip new <name>`."
            return "🧳 Group trips:\n" + "\n".join(
                f"  • {t.name} `{t.id}` ({len(t.members)} members)"
                for t in trips)

        if sub == "join":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`, then `/gtrip join <id>`."
            store.add_member(trip.id, name)
            return f"You're in **{trip.name}**. ✈️"

        if sub == "poll":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            body, deadline = _parse_deadline(rest)
            parts = [p.strip() for p in body.split("|") if p.strip()]
            if len(parts) < 3:
                return ("Usage: `/gtrip poll <question> | <opt1> | <opt2>"
                        " [| opt3…] [deadline 2h]`")
            poll = store.create_poll(trip.id, parts[0], parts[1:],
                                     deadline=deadline, created_by=name)
            if poll is None:
                return "Couldn't create that poll."
            opts = "\n".join(f"  {i + 1}. {o}"
                             for i, o in enumerate(poll.options))
            return (f"📊 **{poll.question}**\n{opts}\n"
                    f"Vote: `/gtrip vote {poll.id} <option>`"
                    f" ({_fmt_deadline(poll)})")

        if sub == "vote":
            parts = rest.split(None, 1)
            if len(parts) < 2:
                return "Usage: `/gtrip vote <poll_id> <option>`."
            ok = store.vote(parts[0], name, parts[1])
            if not ok:
                return ("Vote didn't count — check the poll id/option,"
                        " or the poll is closed.")
            return f"Vote counted for **{name}**. 🗳️"

        if sub == "result":
            res = store.poll_result(rest.strip())
            if res is None:
                return "No such poll."
            poll = res["poll"]
            lines = [f"📊 **{poll.question}**"
                     f" ({'closed' if res['closed'] else 'open'})"]
            for i, opt in enumerate(poll.options):
                lines.append(f"  {i + 1}. {opt} — {res['counts'][i]} vote(s)")
            if res["winner"] is not None:
                lines.append(f"🏆 Leading: **{poll.options[res['winner']]}**")
            return "\n".join(lines)

        if sub == "expense":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            store.add_member(trip.id, name)
            parts = rest.split(None, 1)
            if not parts:
                return ("Usage: `/gtrip expense <amount> <what>"
                        " [for <member,member>] [#category] [split 70/30]`"
                        " — e.g. `/gtrip expense 5k suya for Ada,Mama #food`.")
            amount = parse_naira_kobo(parts[0])
            if amount is None:
                return f"Couldn't read the amount '{parts[0]}'."
            desc, for_whom = parts[1] if len(parts) > 1 else "", None
            # #category tag
            category = ""
            cm = re.search(r"#(\w+)", desc)
            if cm:
                category = cm.group(1).lower()
                desc = re.sub(r"#\w+", "", desc).strip()
            # split 70/30 → percent split across for_whom (before `for`)
            split, shares = SPLIT_EQUAL, None
            sm = re.search(r"\bsplit\s+([\d./\s]+)\s*$", desc, re.IGNORECASE)
            if sm:
                desc = desc[:sm.start()].strip()
                bits = re.split(r"[/\s]+", sm.group(1).strip())
                try:
                    pcts = [float(b) for b in bits if b]
                    if pcts:
                        split, shares = SPLIT_PERCENT, pcts
                except ValueError:
                    pass
            m = re.search(r"\bfor\s+(.+)$", desc, re.IGNORECASE)
            if m:
                for_whom = [x.strip() for x in m.group(1).split(",")
                            if x.strip()]
                desc = desc[:m.start()].strip()
            exp = store.add_expense(trip.id, name, amount, for_whom,
                                    desc or "expense", split=split,
                                    shares=shares, category=category)
            if exp is None:
                return ("Couldn't log that expense — check the split adds "
                        "up (percent must total 100).")
            whom_s = ", ".join(
                f"{p} {_naira(s)}" for p, s in
                zip(exp.for_whom, exp.shares_kobo))
            cat_s = f" #{exp.category}" if exp.category else ""
            return (f"💸 Logged: **{name}** paid {_naira(amount)}"
                    f" ({exp.description}{cat_s}) — split: {whom_s}.")

        if sub == "settle":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`, then `/gtrip settle <id>`."
            transfers = store.settlement(trip.id)
            if not transfers:
                return "Everyone's settled up. ✅"
            lines = ["🧾 Settle up:"]
            for debtor, creditor, amt in transfers:
                lines.append(f"  • {debtor} → {creditor}: {_naira(amt)}")
            lines.append("Record a payment: `/gtrip pay <to> <amount>`.")
            return "\n".join(lines)

        if sub == "pay":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            parts = rest.split(None, 1)
            if len(parts) < 2:
                return "Usage: `/gtrip pay <to> <amount>` — record a payment."
            amount = parse_naira_kobo(parts[1])
            if amount is None:
                return f"Couldn't read the amount '{parts[1]}'."
            pay = store.record_payment(trip.id, name, parts[0], amount)
            if pay is None:
                return "Couldn't record that payment."
            left = store.settlement(trip.id)
            tail = ("All settled! ✅" if not left
                    else f"{len(left)} transfer(s) left.")
            return (f"💵 {name} paid {parts[0]} {_naira(amount)}. {tail}")

        if sub == "overview":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`, then `/gtrip overview <id>`."
            return store.trip_overview(trip.id)

        if sub == "leave":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`."
            ok, msg = store.leave_trip(trip.id, name)
            return ("👋 " if ok else "🛑 ") + msg

        if sub == "nudge":
            res = store.poll_result(rest.strip())
            if res is None:
                return "No such poll."
            quiet = store.poll_nonvoters(rest.strip())
            if not quiet:
                return "Everyone's voted already. 🗳️"
            return ("🔔 haven't voted yet: " + ", ".join(quiet)
                    + f" — poll closes {_fmt_deadline(res['poll'])}.")

        if sub == "destination":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            trip = store.set_trip_details(trip.id, destination=rest)
            return f"📍 destination set: **{trip.destination or '—'}**."

        if sub == "dates":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            bits = rest.split()
            if len(bits) < 2:
                return "Usage: `/gtrip dates <start YYYY-MM-DD> <end>`."
            trip = store.set_trip_details(trip.id, start_date=bits[0],
                                          end_date=bits[1])
            return (f"📅 dates set: {trip.start_date} → {trip.end_date}.")

        if sub == "budget":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            parts = rest.split(None, 1)
            if len(parts) < 2:
                return "Usage: `/gtrip budget <member> <amount>`."
            amount = parse_naira_kobo(parts[1])
            if amount is None:
                return f"Couldn't read the amount '{parts[1]}'."
            if store.set_budget(trip.id, parts[0], amount):
                return (f"Budget set: **{parts[0]}** — {_naira(amount)}"
                        f" for {trip.name}.")
            return "Couldn't set that budget."

        if sub == "spending":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            member = rest.strip() or name
            spent = store.spending(trip.id, member)
            budget = store.get_budget(trip.id, member)
            line = f"💰 {member} has spent {_naira(spent)}"
            if budget:
                line += f" of {_naira(budget)} budget"
                if spent > budget:
                    line += " ⚠️ over budget!"
            return line + "."

        if sub == "leg":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            store.add_member(trip.id, name)
            if not rest.strip():
                return ("Usage: `/gtrip leg <flight details>` — e.g."
                        " `/gtrip leg BA075 LOS to LHR departs 22:45`.")
            try:
                parsed = parse_confirmation(rest)
            except Exception:  # noqa: BLE001
                parsed = {}
            flights = parsed.get("flights") or []
            if flights:
                f = flights[0]
                flight = Flight(
                    airline=f.get("airline", ""),
                    flight_number=f.get("flight_number", ""),
                    origin=f.get("origin", ""), destination=f.get("destination", ""),
                    departs=f.get("departs", ""), arrives=f.get("arrives", ""),
                    pnr=f.get("pnr", ""))
            else:
                flight = Flight(flight_number=rest.strip()[:40])
            leg = store.add_leg(trip.id, name, flight)
            if leg is None:
                return "Couldn't add that leg."
            return f"✈️ Leg added for **{name}**: {flight.one_line()}."

        if sub == "propose":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            prop = store.propose(trip.id, name, rest)
            if prop is None:
                return "Usage: `/gtrip propose <idea>`."
            return (f"💡 Proposed: *{prop.idea}*\n"
                    f"Agree with `/gtrip agree {prop.id}`.")

        if sub == "agree":
            trip = _resolve_trip(store, "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            prop = store.agree(trip.id, rest.strip())
            if prop is None:
                return "No such proposal."
            return f"✅ Agreed: *{prop.idea}*"

        if sub == "proposals":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`."
            props = store.list_proposals(trip.id, _PROPOSAL_PROPOSED)
            if not props:
                return "No open proposals."
            return "💡 Proposals:\n" + "\n".join(
                f"  • {p.idea} ({p.member}) — `/gtrip agree {p.id}`"
                for p in props)

        if sub == "itinerary":
            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Which trip? `/gtrip list`, then `/gtrip itinerary <id>`."
            return store.merged_itinerary(trip.id)

        if sub == "share":
            # The bridge over the group's own store; the returned card
            # text IS the post to this group (the reply mechanism
            # delivers it), so no separate publish hook exists here and
            # post_ref stays empty — never pretended otherwise.
            from .community_impl import CommunityGroupTripBridge

            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            bridge = CommunityGroupTripBridge(store, post=None)
            share = bridge.share_itinerary(trip.id, _group_key(chat))
            return share.format_post()

        if sub == "rsvp":
            from .community_impl import CommunityGroupTripBridge

            parts = (rest or "").split(None, 1)
            status = parts[0].lower() if parts else ""
            trip = _resolve_trip(
                store, parts[1] if len(parts) > 1 else "")
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            bridge = CommunityGroupTripBridge(store, post=None)
            try:
                bridge.rsvp(trip.id, name, status)
            except ValueError as exc:
                return (f"RSVP: {exc}. "
                        "Try `/gtrip rsvp going|maybe|declined`.")
            return (f"✅ {name}: {status} for **{trip.name}**. "
                    "See `/gtrip rsvps`.")

        if sub == "rsvps":
            from .community_impl import CommunityGroupTripBridge

            trip = _resolve_trip(store, rest)
            if trip is None:
                return "Create a trip first: `/gtrip new <name>`."
            bridge = CommunityGroupTripBridge(store, post=None)
            summary = bridge.rsvp_summary(trip.id)
            lines = [f"📋 RSVPs for **{trip.name}**:"]
            for key in ("going", "maybe", "declined", "no_reply"):
                members = summary[key]
                lines.append(
                    f"  • {key}: {summary['counts'][key]}" + (
                        f" — {', '.join(members)}" if members else ""))
            return "\n".join(lines)

        return ("🧳 **/gtrip** — the group-travel stack:\n"
                "`/gtrip new <name>` · `/gtrip list` · `/gtrip join <id>`\n"
                "`/gtrip destination <place>` · `/gtrip dates <start> <end>`\n"
                "`/gtrip poll <q> | <opt1> | <opt2> [deadline 2h]` ·"
                " `/gtrip vote <id> <opt>` · `/gtrip result <id>` ·"
                " `/gtrip nudge <id>`\n"
                "`/gtrip expense <amount> <what> [for <m1,m2>] [#cat]"
                " [split 70/30]`\n"
                "`/gtrip settle [id]` · `/gtrip pay <to> <amount>` ·"
                " `/gtrip overview [id]` · `/gtrip leave`\n"
                "`/gtrip budget <member> <amount>` · `/gtrip spending [member]`\n"
                "`/gtrip leg <flight details>` · `/gtrip itinerary [id]`\n"
                "`/gtrip share [id]` · `/gtrip rsvp going|maybe|declined [id]` ·"
                " `/gtrip rsvps [id]`\n"
                "`/gtrip propose <idea>` · `/gtrip agree <id>` ·"
                " `/gtrip proposals`")
    except Exception as exc:  # noqa: BLE001 — chat surface never raises
        _log.debug("control_gtrip failed", exc_info=True)
        return f"Group trip hiccup: {exc}. Try `/gtrip` for usage."


def register(registry: Any) -> None:
    """Tool hook: ``gtrip`` — group travel stack (group chats only).

    The brain drives a group trip by naming the group:
    ``gtrip(action="list", group="telegram:<chat_id>")`` — the
    group key is the same ``platform:chat_id`` the chat surface
    scopes state under, so tool and chat read one store.
    """
    from types import SimpleNamespace

    @registry.register(
        "gtrip",
        description=("Group-travel stack: polls with deadlines + nudges,"
                     " shared expenses with equal/percent/exact splits and"
                     " minimized settle-up, recorded payments, per-person"
                     " budgets with progress bars, per-traveler flight legs,"
                     " proposals vs agreed items, merged itinerary."
                     " Group chats only; group-scoped state. Pass"
                     " group=<platform:chat_id> (e.g. telegram:123) —"
                     " without a group the tool says so instead of"
                     " touching the wrong room."),
        capability="community.miniapp",
        parameters={
            "ctx": "any — dispatch context",
            "action": "str — gtrip sub-verb",
            "group": "str — platform:chat_id",
            "tail": "str — sub-verb tail",
            "sender": "str — sender label",
        },
    )
    def _gtrip_tool(ctx: Any, action: str = "help",
                    **kwargs: Any) -> str:
        group = str(kwargs.get("group", "") or "").strip()
        if not group:
            return ("group trips live in a group — pass "
                    "group=<platform:chat_id>, e.g. "
                    "gtrip(action=\"list\", group=\"telegram:123\"), or "
                    "use /gtrip in the group chat itself.")
        platform, _, chat_id = group.partition(":")
        chat = SimpleNamespace(platform=platform or "chat",
                               id=chat_id or group, kind="group")
        # action is the /gtrip sub-verb; tail is the words after it,
        # exactly as typed after /gtrip in chat.
        tail = str(kwargs.get("tail", "") or "").strip()
        full = f"{action} {tail}".strip() if action != "help" else tail
        sender = str(kwargs.get("sender", "") or "owner")
        return control_gtrip(full, context=ctx, chat=chat,
                             sender_id=sender, sender=sender)
