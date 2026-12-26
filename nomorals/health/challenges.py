"""Photo-proof challenges + streak/squad mechanics (build-map #87).

Proven retention, trivial to build (Proovit, FitSquads, Workout Quest):
- **Photo-proof challenges** — submit a workout photo; Seer verifies
  "that's a gym, that's a person exercising"; leaderboards rank by
  verified completions.
- **Streaks** — daily check-ins; loss-aversion nudges ("3-day streak
  at risk!").
- **Squads** — small groups (3–8) with shared challenges, living in
  the #12 community namespace.
- **#14 features-as-loot** — challenge completion awards badges via
  the achievements system.
- **Explicit override** — "log my workout" logs it, no interrogation.

Seer verification is injectable (``verifier(image_path, question) -> str``).
Without one, proofs are accepted but flagged ``verified=False`` — never
blocks the user, always honest. Every method never raises.

Chat: ``/challenge`` (owner + community, not owner-gated).
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
import uuid

from ..core.paths import nm_path
from .failures import record_failure

_log = logging.getLogger("nomorals.health.challenges")


def _default_db_path() -> str:
    """Default challenges DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/health/challenges.db`` regardless of
    ``NM_HOME`` (slice 162: a default ``ChallengeStore()`` read/wrote
    the real home even in an isolated-home drive). A test that
    reassigns ``_DEFAULT_DB`` still wins: the reassignment lands in
    the module globals and is read here first.
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("health", "challenges.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

CHALLENGE_TYPES = ("workout-count", "streak-days", "distance", "custom")
PROOF_METHODS = ("photo", "honor", "none")

#: Legacy documented defaults. Effective bounds: limits.squad_min() /
#: limits.squad_max() (NM_HEALTH_SQUAD_MIN / NM_HEALTH_SQUAD_MAX;
#: protective defaults 3/8, squad_max 0 = unlimited).
SQUAD_MIN = 3
SQUAD_MAX = 8

_STREAK_RISK_DAYS = 1  # check-in missing today → at risk

#: A freeze saves a streak through one missed day (Duolingo pattern).
#: Earned automatically per 7-day streak; max held at once.
_FREEZE_EVERY_DAYS = 7
#: Legacy default only; effective cap limits.max_freezes()
#: (NM_HEALTH_MAX_FREEZES, default 0 = unlimited).
_MAX_FREEZES = 3


def _clamp_freezes(n: int) -> int:
    from .limits import max_freezes
    cap = max_freezes()
    return max(0, n) if not cap else max(0, min(cap, n))

#: Recurring monthly challenge templates (Strava pattern).
MONTHLY_TEMPLATES = (
    ("distance", "Distance Challenge", "workout-count", 30, 20),
    ("streak", "Streak Challenge", "streak-days", 30, 25),
    ("strength", "Strength Challenge", "workout-count", 30, 12),
)


# ── dataclasses ──────────────────────────────────────────────────────

class Challenge:
    """One challenge: a goal, a duration, and a proof method."""

    def __init__(self, challenge_id: str = "", name: str = "",
                 ctype: str = "workout-count", duration_days: int = 7,
                 target: int = 5, proof_method: str = "photo",
                 created_by: str = "", created_at: float = 0.0,
                 badge: str = "") -> None:
        self.id = challenge_id
        self.name = name
        self.type = ctype if ctype in CHALLENGE_TYPES else "custom"
        self.duration_days = max(1, int(duration_days or 7))
        self.target = max(1, int(target or 1))
        self.proof_method = (proof_method if proof_method in PROOF_METHODS
                             else "photo")
        self.created_by = created_by
        self.created_at = created_at or time.time()
        self.badge = badge or f"challenge:{challenge_id or 'new'}"

    @property
    def ends_at(self) -> float:
        return self.created_at + self.duration_days * 86400.0

    @property
    def active(self) -> bool:
        return time.time() < self.ends_at


class Proof:
    """One submitted proof of a workout."""

    def __init__(self, proof_id: str = "", challenge_id: str = "",
                 member: str = "", photo_path: str = "",
                 verified: bool = False, verdict: str = "",
                 created_at: float = 0.0) -> None:
        self.id = proof_id
        self.challenge_id = challenge_id
        self.member = member
        self.photo_path = photo_path
        self.verified = verified
        self.verdict = verdict
        self.created_at = created_at or time.time()


class Squad:
    """A small workout squad (3–8 members) in the community namespace."""

    def __init__(self, squad_id: str = "", name: str = "",
                 members: list | None = None,
                 created_at: float = 0.0) -> None:
        self.id = squad_id
        self.name = name
        self.members = list(members or [])
        self.created_at = created_at or time.time()


# ── photo verification ───────────────────────────────────────────────

_VERIFY_PROMPT = (
    "Does this photo show a person exercising or working out "
    "(gym, home workout, running, sports)? Answer with one word: "
    "YES or NO, then one short sentence explaining what you see."
)

_YES_RE = re.compile(r"\b(yes|yeah|yep|correct|true)\b", re.IGNORECASE)
_NO_RE = re.compile(r"\b(no|nope|not|false)\b", re.IGNORECASE)


def verify_proof_photo(photo_path: str, verifier=None) -> tuple[bool, str]:
    """Verify a workout photo via Seer. Returns (accepted, verdict).

    ``verifier(image_path, question) -> str`` is the injectable Seer seam.
    Without a verifier the photo is accepted but flagged unverified —
    never blocks the user, always honest. Never raises.
    """
    try:
        if not photo_path or not os.path.exists(photo_path):
            return False, "no photo found — submit a real photo"
        if verifier is None:
            return True, "accepted (unverified — vision not available)"
        text = (verifier(photo_path, _VERIFY_PROMPT) or "").strip()
        if not text:
            return True, "accepted (unverified — vision returned nothing)"
        if _NO_RE.search(text) and not _YES_RE.search(text):
            return False, f"rejected: {text[:140]}"
        return True, f"verified: {text[:140]}"
    except Exception:  # noqa: BLE001 — never raises
        _log.debug("proof verification failed", exc_info=True)
        return True, "accepted (verification errored — flagged unverified)"


# ── stores ───────────────────────────────────────────────────────────

_CHALLENGES_DDL = """CREATE TABLE IF NOT EXISTS challenges (
               id TEXT PRIMARY KEY, name TEXT, ctype TEXT,
               duration_days INTEGER, target INTEGER,
               proof_method TEXT, created_by TEXT,
               created_at REAL, badge TEXT)"""

_MEMBERS_DDL = """CREATE TABLE IF NOT EXISTS challenge_members (
               challenge_id TEXT, member TEXT,
               joined_at REAL,
               PRIMARY KEY (challenge_id, member))"""

_PROOFS_DDL = """CREATE TABLE IF NOT EXISTS proofs (
               id TEXT PRIMARY KEY, challenge_id TEXT, member TEXT,
               photo_path TEXT, verified INTEGER, verdict TEXT,
               created_at REAL)"""

_COMPLETIONS_DDL = """CREATE TABLE IF NOT EXISTS completions (
               challenge_id TEXT, member TEXT, count INTEGER,
               completed INTEGER DEFAULT 0,
               PRIMARY KEY (challenge_id, member))"""

_STREAKS_DDL = """CREATE TABLE IF NOT EXISTS streaks (
               member TEXT PRIMARY KEY, count INTEGER,
               last_checkin REAL)"""

_SQUADS_DDL = """CREATE TABLE IF NOT EXISTS squads (
               id TEXT PRIMARY KEY, name TEXT, members_json TEXT,
               created_at REAL)"""

_FREEZES_DDL = """CREATE TABLE IF NOT EXISTS streak_freezes (
               member TEXT PRIMARY KEY, freezes INTEGER DEFAULT 0,
               updated_at REAL)"""

_PBS_DDL = """CREATE TABLE IF NOT EXISTS challenge_pbs (
               challenge_id TEXT, member TEXT, best INTEGER,
               achieved_at REAL,
               PRIMARY KEY (challenge_id, member))"""

#: The store's tables, in registry order. All eight are primary-keyed
#: (three compositely), so every one routes through a RowTable on the
#: seam — no PK-less children, no AUTOINCREMENT ids to allocate.
_TABLES = ("challenges", "challenge_members", "proofs", "completions",
           "streaks", "squads", "streak_freezes", "challenge_pbs")

#: The module DDL the native path executes — the same constant the
#: seam's mappings derive from, so the two can never drift.
_DDL = ";\n".join((_CHALLENGES_DDL, _MEMBERS_DDL, _PROOFS_DDL,
                   _COMPLETIONS_DDL, _STREAKS_DDL, _SQUADS_DDL,
                   _FREEZES_DDL, _PBS_DDL))


def _connect(db_path: str):
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.executescript(_DDL)
    db.commit()
    return db


class ChallengeStore:
    """Challenges, proofs, completions, streaks, squads. Never raises.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as health-challenges):
    all eight tables are documents in ``health-challenges__<table>``
    collections. challenge_members, completions and challenge_pbs
    are composite-keyed, so their key parts live only in the joined
    document id — point reads fetch by that id and scoped reads scan
    the restored rows. The streak lifecycle (check-in, freeze
    earn/consume, reset) is Python in both arms; only the row access
    branches. The file's existing rows are imported once, through
    the same mapping, at first construction.
    """

    def __init__(self, db_path: str = "", verifier=None, *,
                 store=None) -> None:
        self._db_path = db_path or _default_db_path()
        self._verifier = verifier
        self._db = None
        self._port = None
        try:
            os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port("health-challenges", _DDL, _TABLES,
                                self._db_path, store=store)
            if port is not None:
                def _writer(table):
                    def write(rows):
                        for row in rows:
                            table.put(row)
                        return len(rows)
                    return write

                port.ensure_imported({
                    name: _writer(port.tables[name]) for name in _TABLES})
                self._port = port
                return
            self._db = _connect(self._db_path)
        except Exception:  # noqa: BLE001 — bad path → empty store
            _log.warning("challenges: db unavailable, running empty",
                         exc_info=True)
            self._db = None
            self._port = None

    @staticmethod
    def _key(*parts) -> str:
        """The joined document id of a composite-keyed row."""
        return "\x1f".join(str(p) for p in parts)

    @staticmethod
    def _row_to_challenge(row) -> Challenge:
        return Challenge(
            challenge_id=row["id"], name=row["name"],
            ctype=row["ctype"], duration_days=row["duration_days"],
            target=row["target"], proof_method=row["proof_method"],
            created_by=row["created_by"], created_at=row["created_at"],
            badge=row["badge"])

    # — challenges —

    def create_challenge(self, name: str, ctype: str = "workout-count",
                         duration_days: int = 7, target: int = 5,
                         proof_method: str = "photo",
                         created_by: str = "") -> Challenge | None:
        """Create a challenge. Never raises."""
        try:
            name = (name or "").strip()[:120]
            if not name:
                return None
            c = Challenge(
                challenge_id="ch_" + uuid.uuid4().hex[:8],
                name=name, ctype=ctype, duration_days=duration_days,
                target=target, proof_method=proof_method,
                created_by=created_by or "owner")
            c.badge = f"challenge:{c.id}"
            if self._port is not None:
                self._port.tables["challenges"].put({
                    "id": c.id, "name": c.name, "ctype": c.type,
                    "duration_days": c.duration_days, "target": c.target,
                    "proof_method": c.proof_method,
                    "created_by": c.created_by, "created_at": c.created_at,
                    "badge": c.badge})
                return c
            self._db.execute(
                "INSERT INTO challenges VALUES (?,?,?,?,?,?,?,?,?)",
                (c.id, c.name, c.type, c.duration_days, c.target,
                 c.proof_method, c.created_by, c.created_at, c.badge))
            self._db.commit()
            return c
        except Exception:  # noqa: BLE001
            _log.debug("create_challenge failed", exc_info=True)
            return None

    def get(self, challenge_id: str) -> Challenge | None:
        try:
            if self._port is not None:
                row = self._port.tables["challenges"].get(challenge_id)
                return self._row_to_challenge(row) if row else None
            row = self._db.execute(
                "SELECT * FROM challenges WHERE id = ?",
                (challenge_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_challenge(row)
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.get", exc)
            return None

    def list_challenges(self, active_only: bool = True) -> list[Challenge]:
        try:
            out = []
            rows = (self._port.tables["challenges"].all()
                    if self._port is not None
                    else self._db.execute("SELECT * FROM challenges"))
            for row in rows:
                c = self.get(row["id"])
                if c is None:
                    continue
                if active_only and not c.active:
                    continue
                out.append(c)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.list_challenges", exc)
            return []

    def join_challenge(self, challenge_id: str, member: str) -> bool:
        try:
            if self.get(challenge_id) is None:
                return False
            member = (member or "").strip()[:80]
            if not member:
                return False
            if self._port is not None:
                self._port.tables["challenge_members"].insert_ignore({
                    "challenge_id": challenge_id, "member": member,
                    "joined_at": time.time()})
                self._port.tables["completions"].insert_ignore({
                    "challenge_id": challenge_id, "member": member,
                    "count": 0, "completed": 0})
                return True
            self._db.execute(
                "INSERT OR IGNORE INTO challenge_members VALUES (?,?,?)",
                (challenge_id, member, time.time()))
            self._db.execute(
                "INSERT OR IGNORE INTO completions VALUES (?,?,0,0)",
                (challenge_id, member))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.join_challenge", exc)
            return False

    def members(self, challenge_id: str) -> list[str]:
        try:
            if self._port is not None:
                return [r["member"] for r in
                        self._port.tables["challenge_members"].all()
                        if r["challenge_id"] == challenge_id]
            return [r["member"] for r in self._db.execute(
                "SELECT member FROM challenge_members WHERE challenge_id = ?",
                (challenge_id,))]
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.members", exc)
            return []

    # — workout logging (explicit override: "log my workout") —

    def log_workout(self, challenge_id: str, member: str) -> int:
        """Log a workout, no interrogation. Returns the new count.

        This is the explicit-override path: the member said "log my
        workout" so it gets logged. Proof (photo) is a separate,
        optional step.
        """
        try:
            c = self.get(challenge_id)
            if c is None:
                return -1
            member = (member or "").strip()[:80]
            if not member:
                return -1
            self.join_challenge(challenge_id, member)
            if self._port is not None:
                table = self._port.tables["completions"]
                key = self._key(challenge_id, member)
                count = (int(table.inc(key, "count", 1))
                         if table.get(key) is not None else 0)
                self._maybe_complete(c, member, count)
                self._note_personal_best(challenge_id, member, count)
                return count
            self._db.execute(
                "UPDATE completions SET count = count + 1 "
                "WHERE challenge_id = ? AND member = ?",
                (challenge_id, member))
            self._db.commit()
            row = self._db.execute(
                "SELECT count FROM completions WHERE challenge_id = ? "
                "AND member = ?",
                (challenge_id, member)).fetchone()
            count = int(row["count"]) if row else 0
            self._maybe_complete(c, member, count)
            self._note_personal_best(challenge_id, member, count)
            return count
        except Exception:  # noqa: BLE001
            _log.debug("log_workout failed", exc_info=True)
            return -1

    # — photo proof —

    def submit_proof(self, challenge_id: str, member: str,
                     photo_path: str) -> Proof | None:
        """Submit photo proof → Seer verification → accepted/rejected."""
        try:
            c = self.get(challenge_id)
            if c is None:
                return None
            member = (member or "").strip()[:80]
            if not member:
                return None
            self.join_challenge(challenge_id, member)
            if c.proof_method == "none":
                accepted, verdict = True, "no proof required"
            elif c.proof_method == "honor":
                accepted, verdict = True, "honor system — trusted"
            else:
                accepted, verdict = verify_proof_photo(
                    photo_path, self._verifier)
            p = Proof(
                proof_id="proof_" + uuid.uuid4().hex[:8],
                challenge_id=challenge_id, member=member,
                photo_path=photo_path or "",
                verified=accepted and "unverified" not in verdict,
                verdict=verdict)
            if self._port is not None:
                self._port.tables["proofs"].put({
                    "id": p.id, "challenge_id": p.challenge_id,
                    "member": p.member, "photo_path": p.photo_path,
                    "verified": int(p.verified), "verdict": p.verdict,
                    "created_at": p.created_at})
            else:
                self._db.execute(
                    "INSERT INTO proofs VALUES (?,?,?,?,?,?,?)",
                    (p.id, p.challenge_id, p.member, p.photo_path,
                     int(p.verified), p.verdict, p.created_at))
                self._db.commit()
            if accepted:
                count = self.log_workout(challenge_id, member)
                if count >= 0:
                    p.verdict += f" (workout #{count} logged)"
            return p
        except Exception:  # noqa: BLE001
            _log.debug("submit_proof failed", exc_info=True)
            return None

    # — completion + #14 loot —

    def _maybe_complete(self, c: Challenge, member: str, count: int) -> None:
        """Mark completion and award the badge (#14 features-as-loot)."""
        try:
            if count < c.target:
                return
            if self._port is not None:
                self._port.tables["completions"].update(
                    self._key(c.id, member), {"completed": 1})
            else:
                self._db.execute(
                    "UPDATE completions SET completed = 1 "
                    "WHERE challenge_id = ? AND member = ?",
                    (c.id, member))
                self._db.commit()
            try:
                from ...games.achievements import unlock_achievement
                from ...games.database import Database
                db = Database()
                unlock_achievement(db, member, c.badge)
            except Exception:  # noqa: BLE001 — loot is best-effort
                _log.debug("challenge badge unlock failed", exc_info=True)
        except Exception:  # noqa: BLE001
            _log.debug("_maybe_complete failed", exc_info=True)

    def progress(self, challenge_id: str, member: str) -> tuple[int, int]:
        """(count, target) for a member."""
        try:
            c = self.get(challenge_id)
            if c is None:
                return (0, 0)
            if self._port is not None:
                row = self._port.tables["completions"].get(
                    self._key(challenge_id, member))
                return (int(row["count"]) if row else 0, c.target)
            row = self._db.execute(
                "SELECT count FROM completions WHERE challenge_id = ? "
                "AND member = ?",
                (challenge_id, member)).fetchone()
            return (int(row["count"]) if row else 0, c.target)
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.progress", exc)
            return (0, 0)

    def leaderboard(self, challenge_id: str,
                    limit: int = 10) -> list[tuple[str, int, bool]]:
        """Ranked (member, count, completed). Never raises."""
        try:
            if self._port is not None:
                rows = [r for r in self._port.tables["completions"].all()
                        if r["challenge_id"] == challenge_id]
                rows.sort(key=lambda r: (-int(r["completed"]),
                                         -int(r["count"])))
                rows = rows[:max(1, int(limit or 10))]
                return [(r["member"], int(r["count"]), bool(r["completed"]))
                        for r in rows]
            rows = self._db.execute(
                "SELECT member, count, completed FROM completions "
                "WHERE challenge_id = ? ORDER BY completed DESC, count DESC "
                "LIMIT ?",
                (challenge_id, max(1, int(limit or 10)))).fetchall()
            return [(r["member"], int(r["count"]), bool(r["completed"]))
                    for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.leaderboard", exc)
            return []

    # — streaks —
    # (checkin lives below with the streak-freeze mechanics)

    def streak(self, member: str) -> int:
        try:
            if self._port is not None:
                row = self._port.tables["streaks"].get(
                    (member or "").strip()[:80])
                return int(row["count"]) if row else 0
            row = self._db.execute(
                "SELECT count FROM streaks WHERE member = ?",
                ((member or "").strip()[:80],)).fetchone()
            return int(row["count"]) if row else 0
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.streak", exc)
            return 0

    def at_risk(self, *, now: float | None = None) -> list[tuple[str, int]]:
        """Members whose streak is at risk (no check-in today)."""
        try:
            now = now if now is not None else time.time()
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            out = []
            rows = (self._port.tables["streaks"].all()
                    if self._port is not None
                    else self._db.execute("SELECT * FROM streaks"))
            for row in rows:
                last_day = time.strftime(
                    "%Y-%m-%d",
                    time.localtime(float(row["last_checkin"] or 0)))
                if last_day != today and int(row["count"]) >= 2:
                    out.append((row["member"], int(row["count"])))
            return sorted(out, key=lambda x: -x[1])
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.at_risk", exc)
            return []

    def risk_nudge(self, member: str) -> str:
        """Loss-aversion nudge for a member's streak."""
        try:
            n = self.streak(member)
            if n >= 2:
                return (f"🔥 {member}: your {n}-day streak is at risk! "
                        "Check in today to keep it alive.")
            return ""
        except Exception:  # noqa: BLE001
            return ""

    # — streak freeze (Duolingo pattern) —

    def freezes(self, member: str) -> int:
        """Freezes held. Never raises."""
        try:
            if self._port is not None:
                row = self._port.tables["streak_freezes"].get(
                    (member or "").strip()[:80])
                return int(row["freezes"]) if row else 0
            row = self._db.execute(
                "SELECT freezes FROM streak_freezes WHERE member = ?",
                ((member or "").strip()[:80],)).fetchone()
            return int(row["freezes"]) if row else 0
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.freezes", exc)
            return 0

    def _set_freezes(self, member: str, n: int) -> None:
        try:
            if self._port is not None:
                self._port.tables["streak_freezes"].put({
                    "member": member,
                    "freezes": _clamp_freezes(n),
                    "updated_at": time.time()})
                return
            self._db.execute(
                "INSERT OR REPLACE INTO streak_freezes VALUES (?,?,?)",
                (member, _clamp_freezes(n), time.time()))
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.debug("set_freezes failed", exc_info=True)

    def _maybe_earn_freeze(self, member: str, count: int) -> None:
        """One freeze per 7-day streak milestone, up to the cap."""
        try:
            if count > 0 and count % _FREEZE_EVERY_DAYS == 0:
                cur = self.freezes(member)
                from .limits import max_freezes
                cap = max_freezes()
                if not cap or cur < cap:
                    self._set_freezes(member, cur + 1)
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.maybe_earn_freeze", exc)

    def checkin(self, member: str, *, now: float | None = None) -> int:
        """Daily check-in. Returns the streak count. Never raises.

        A missed day consumes a freeze first (streak pauses instead of
        resetting); only a freezeless miss resets to 1.
        """
        try:
            member = (member or "").strip()[:80]
            if not member:
                return 0
            now = now if now is not None else time.time()
            if self._port is not None:
                row = self._port.tables["streaks"].get(member)
            else:
                row = self._db.execute(
                    "SELECT count, last_checkin FROM streaks WHERE member = ?",
                    (member,)).fetchone()
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            if row is None:
                if self._port is not None:
                    self._port.tables["streaks"].put(
                        {"member": member, "count": 1, "last_checkin": now})
                    return 1
                self._db.execute(
                    "INSERT INTO streaks VALUES (?,?,?)",
                    (member, 1, now))
                self._db.commit()
                return 1
            last_day = time.strftime(
                "%Y-%m-%d", time.localtime(float(row["last_checkin"] or 0)))
            if last_day == today:
                return int(row["count"])
            yday = time.strftime(
                "%Y-%m-%d", time.localtime(now - 86400))
            if last_day == yday:
                count = int(row["count"]) + 1
            elif self.freezes(member) > 0:
                # freeze: streak survives the gap, paused not reset
                self._set_freezes(member, self.freezes(member) - 1)
                count = int(row["count"]) + 1
            else:
                count = 1
            if self._port is not None:
                self._port.tables["streaks"].update(
                    member, {"count": count, "last_checkin": now})
            else:
                self._db.execute(
                    "UPDATE streaks SET count = ?, last_checkin = ? "
                    "WHERE member = ?",
                    (count, now, member))
                self._db.commit()
            self._maybe_earn_freeze(member, count)
            return count
        except Exception:  # noqa: BLE001
            _log.debug("checkin failed", exc_info=True)
            return 0

    # — recurring monthly challenges (Strava pattern) —

    def monthly_challenge(self, template: str = "distance", *,
                          created_by: str = "") -> Challenge | None:
        """Spin up this month's recurring challenge from a template.

        Permanent badge per month ("October Distance Challenge").
        Never raises.
        """
        try:
            tpl = next((t for t in MONTHLY_TEMPLATES
                        if t[0] == template), MONTHLY_TEMPLATES[0])
            _key, label, ctype, days, target = tpl
            month = time.strftime("%B")
            name = f"{month} {label}"
            c = self.create_challenge(
                name, ctype, duration_days=days, target=target,
                proof_method="honor", created_by=created_by or "owner")
            if c is not None:
                c.badge = f"monthly:{time.strftime('%Y-%m')}:{_key}"
                try:
                    if self._port is not None:
                        self._port.tables["challenges"].update(
                            c.id, {"badge": c.badge})
                    else:
                        self._db.execute(
                            "UPDATE challenges SET badge = ? WHERE id = ?",
                            (c.badge, c.id))
                        self._db.commit()
                except Exception as exc:  # noqa: BLE001
                    record_failure("challenges.monthly_badge_update", exc)
            return c
        except Exception:  # noqa: BLE001
            _log.debug("monthly_challenge failed", exc_info=True)
            return None

    # — personal medals: your own PB inside a challenge —

    def personal_best(self, challenge_id: str, member: str) -> int:
        try:
            if self._port is not None:
                row = self._port.tables["challenge_pbs"].get(
                    self._key(challenge_id, (member or "").strip()[:80]))
                return int(row["best"]) if row else 0
            row = self._db.execute(
                "SELECT best FROM challenge_pbs WHERE challenge_id = ? "
                "AND member = ?",
                (challenge_id, (member or "").strip()[:80])).fetchone()
            return int(row["best"]) if row else 0
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.personal_best", exc)
            return 0

    def _note_personal_best(self, challenge_id: str, member: str,
                            count: int) -> bool:
        """Record PB; returns True when this count is a new PB."""
        try:
            prev = self.personal_best(challenge_id, member)
            if count > prev:
                if self._port is not None:
                    self._port.tables["challenge_pbs"].put({
                        "challenge_id": challenge_id, "member": member,
                        "best": count, "achieved_at": time.time()})
                    return prev > 0  # a PB only counts once you've started
                self._db.execute(
                    "INSERT OR REPLACE INTO challenge_pbs VALUES (?,?,?,?)",
                    (challenge_id, member, count, time.time()))
                self._db.commit()
                return prev > 0  # a PB only counts once you've started
            return False
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.note_personal_best", exc)
            return False

    # — auto-progress from training logs (Strava auto-tracking) —

    def sync_from_training(self, coach: Any = None,
                           member: str = "owner") -> dict[str, int]:
        """Count recent training-log workouts toward active workout-count
        challenges automatically. Returns {challenge_id: new_count}.
        Never raises.
        """
        synced: dict[str, int] = {}
        try:
            if coach is None:
                from .training import TrainingCoach
                coach = TrainingCoach()
            hist = coach.history(days=30)
            logged_dates = {h["date"] for h in hist
                            if h.get("completed")}
            if not logged_dates:
                return synced
            for c in self.list_challenges(active_only=True):
                if c.type != "workout-count":
                    continue
                have = self.progress(c.id, member)[0]
                # day-granularity: a workout logged any time on/after the
                # challenge's start day counts
                start_day = _date_to_days(time.strftime(
                    "%Y-%m-%d", time.localtime(c.created_at)))
                want = sum(
                    1 for d in logged_dates
                    if start_day <= _date_to_days(d)
                    < c.ends_at / 86400)
                for _ in range(max(0, want - have)):
                    self.log_workout(c.id, member)
                if want > have:
                    synced[c.id] = want
            return synced
        except Exception:  # noqa: BLE001
            _log.debug("sync_from_training failed", exc_info=True)
            return synced

    # — squads (#12 community namespace) —

    def create_squad(self, name: str,
                     members: list[str]) -> Squad | None:
        """Create a squad of 3–8 members. Never raises."""
        try:
            name = (name or "").strip()[:80]
            clean = [str(m).strip()[:80] for m in (members or [])
                     if str(m).strip()]
            # dedupe, preserve order
            seen, deduped = set(), []
            for m in clean:
                if m not in seen:
                    seen.add(m)
                    deduped.append(m)
            from .limits import squad_max, squad_min
            _smin, _smax = squad_min(), squad_max()
            if not name or len(deduped) < _smin or (_smax and len(deduped) > _smax):
                return None
            import json as _json
            s = Squad(squad_id="sq_" + uuid.uuid4().hex[:8],
                      name=name, members=deduped)
            if self._port is not None:
                self._port.tables["squads"].put({
                    "id": s.id, "name": s.name,
                    "members_json": _json.dumps(s.members),
                    "created_at": s.created_at})
                return s
            self._db.execute(
                "INSERT INTO squads VALUES (?,?,?,?)",
                (s.id, s.name, _json.dumps(s.members), s.created_at))
            self._db.commit()
            return s
        except Exception:  # noqa: BLE001
            _log.debug("create_squad failed", exc_info=True)
            return None

    def get_squad(self, squad_id: str) -> Squad | None:
        try:
            import json as _json
            if self._port is not None:
                row = self._port.tables["squads"].get(squad_id)
                if row is None:
                    return None
                return Squad(squad_id=row["id"], name=row["name"],
                             members=_json.loads(row["members_json"] or "[]"),
                             created_at=row["created_at"])
            row = self._db.execute(
                "SELECT * FROM squads WHERE id = ?",
                (squad_id,)).fetchone()
            if row is None:
                return None
            return Squad(squad_id=row["id"], name=row["name"],
                         members=_json.loads(row["members_json"] or "[]"),
                         created_at=row["created_at"])
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.get_squad", exc)
            return None

    def squad_leaderboard(self, squad_id: str,
                          challenge_id: str = "") -> list[tuple[str, int]]:
        """Rank squad members. Uses streaks when no challenge given."""
        try:
            s = self.get_squad(squad_id)
            if s is None:
                return []
            if challenge_id:
                board = {m: n for m, n, _ in
                         self.leaderboard(challenge_id, limit=1000)}
                scored = [(m, board.get(m, 0)) for m in s.members]
            else:
                scored = [(m, self.streak(m)) for m in s.members]
            return sorted(scored, key=lambda x: -x[1])
        except Exception as exc:  # noqa: BLE001
            record_failure("challenges.squad_leaderboard", exc)
            return []


def _date_to_days(d: str) -> float:
    """YYYY-MM-DD → days since epoch. Never raises."""
    try:
        return time.mktime(time.strptime(d, "%Y-%m-%d")) / 86400.0
    except Exception as exc:  # noqa: BLE001
        record_failure("challenges.date_to_days", exc)
        return 0.0


# ── chat ─────────────────────────────────────────────────────────────

def _store(context) -> ChallengeStore:
    store = getattr(context, "challenge_store", None)
    if not isinstance(store, ChallengeStore):
        verifier = getattr(context, "challenge_verifier", None)
        store = ChallengeStore(verifier=verifier)
    return store


def _usage() -> str:
    return (
        "🏋️ /challenge — photo-proof challenges + streaks + squads\n"
        "create <name> | <workout-count|streak-days|distance|custom> | <days> [target N]\n"
        "monthly [distance|streak|strength] — this month's recurring challenge\n"
        "list · join <id> · log <id> (log my workout, no interrogation)\n"
        "proof <id> <photo-path> — Seer-verified workout photo\n"
        "board <id> — leaderboard with progress bars + personal bests\n"
        "sync — auto-count training-log workouts toward active challenges\n"
        "streak — your streak (+❄️ freezes) · risk — who's at risk\n"
        "squad create <name> | <m1,m2,m3+> · squad board <squad_id> [challenge_id]"
    )


def _progress_bar(done: int, target: int, width: int = 10) -> str:
    try:
        frac = max(0.0, min(1.0, done / max(1, target)))
        fill = int(round(frac * width))
        return "█" * fill + "░" * (width - fill)
    except Exception:  # noqa: BLE001
        return ""


def control_challenge(tail: str, context=None, chat=None,
                      sender_id: str = "", sender: str = "") -> str:
    """/challenge — photo-proof challenges + streak/squad mechanics.

    Owner + community (not owner-gated). Never raises.
    """
    try:
        rest = (tail or "").strip()
        store = _store(context)
        who = (sender or sender_id or "owner").strip() or "owner"
        if not rest or rest.split()[0] in ("help", "?"):
            return _usage()
        parts = rest.split(None, 1)
        action, args = parts[0].lower(), (parts[1] if len(parts) > 1 else "")

        if action == "create":
            segs = [s.strip() for s in args.split("|")]
            name = segs[0] if len(segs) > 0 else ""
            ctype = segs[1].lower() if len(segs) > 1 else "workout-count"
            days = int(segs[2]) if len(segs) > 2 and segs[2].isdigit() else 7
            target = 5
            m = re.search(r"target\s+(\d+)", args, re.IGNORECASE)
            if m:
                target = int(m.group(1))
            c = store.create_challenge(name, ctype, days, target,
                                       created_by=who)
            if c is None:
                return "couldn't create that challenge — need a name."
            return (f"🏋️ challenge created: *{c.name}* ({c.id})\n"
                    f"{c.type} · {c.target} in {c.duration_days} days · "
                    f"proof: {c.proof_method}\n"
                    f"others join with: /challenge join {c.id}")

        if action == "list":
            cs = store.list_challenges()
            if not cs:
                return "no active challenges. /challenge create to start one."
            return "\n".join(
                f"• *{c.name}* ({c.id}) — {c.type}, {c.target} in "
                f"{c.duration_days}d, {len(store.members(c.id))} in"
                for c in cs)

        if action == "join":
            cid = args.strip().split()[0] if args.strip() else ""
            if store.join_challenge(cid, who):
                return f"you're in! 💪 (/challenge log {cid} to log a workout)"
            return "couldn't join — check the challenge id."

        if action == "log":
            # Explicit override: "log my workout" → logged, no interrogation.
            cid = args.strip().split()[0] if args.strip() else ""
            n = store.log_workout(cid, who)
            if n < 0:
                return "couldn't log — check the challenge id."
            c = store.get(cid)
            done = " 🏆 COMPLETE!" if n >= (c.target if c else 0) else ""
            return f"logged! workout #{n} for *{c.name if c else cid}*.{done}"

        if action == "proof":
            segs = args.split(None, 1)
            if len(segs) < 2:
                return "usage: /challenge proof <id> <photo-path>"
            cid, photo = segs[0], segs[1].strip()
            p = store.submit_proof(cid, who, photo)
            if p is None:
                return "couldn't submit — check the challenge id."
            icon = "✅" if "verified" in p.verdict else "📝"
            return f"{icon} {p.verdict}"

        if action == "board":
            cid = args.strip().split()[0] if args.strip() else ""
            board = store.leaderboard(cid)
            if not board:
                return "no scores yet — be the first. 💪"
            c = store.get(cid)
            target = c.target if c else 0
            lines = []
            for i, (m, n, done) in enumerate(board):
                pb = store.personal_best(cid, m)
                pb_txt = f" (PB {pb} 🏅)" if pb and n >= pb and n > 0 \
                    else ""
                bar = _progress_bar(n, target) if target else ""
                lines.append(f"{i+1}. {m} — {n}/{target} {bar} "
                             f"{'🏆' if done else ''}{pb_txt}".rstrip())
            return "🏆 leaderboard:\n" + "\n".join(lines)

        if action == "monthly":
            tpl = (args.strip().split()[0].lower()
                   if args.strip() else "distance")
            c = store.monthly_challenge(tpl, created_by=who)
            if c is None:
                return "couldn't spin up the monthly challenge."
            return (f"🗓️ {c.name} is live ({c.id})\n"
                    f"{c.type} · {c.target} in {c.duration_days} days · "
                    f"badge: {c.badge}\n"
                    f"join with: /challenge join {c.id}")

        if action == "sync":
            synced = store.sync_from_training(member=who)
            if not synced:
                return ("nothing new to sync — log workouts with /train "
                        "and I'll auto-count them toward active challenges.")
            return ("🔄 synced from your training log:\n" + "\n".join(
                f"• {cid}: {n} workouts counted"
                for cid, n in synced.items()))

        if action == "streak":
            store.checkin(who)
            n = store.streak(who)
            fr = store.freezes(who)
            freeze_txt = f" · ❄️ {fr} freeze{'s' if fr != 1 else ''}" \
                if fr else ""
            return f"🔥 {who}: {n}-day streak{freeze_txt}."

        if action == "risk":
            risk = store.at_risk()
            if not risk:
                return "no streaks at risk right now."
            return "\n".join(f"⚠️ {m}: {n}-day streak at risk!"
                             for m, n in risk)

        if action == "squad":
            sub = args.strip().split(None, 1)
            if not sub:
                return ("usage: /challenge squad create <name> | <m1,m2,…> "
                        "· /challenge squad board <squad_id> [challenge_id]")
            if sub[0].lower() == "create":
                segs = [s.strip() for s in (sub[1] if len(sub) > 1
                                           else "").split("|")]
                name = segs[0] if segs else ""
                members = ([m.strip() for m in segs[1].split(",")]
                           if len(segs) > 1 else [])
                if who not in members:
                    members.append(who)
                s = store.create_squad(name, members)
                if s is None:
                    from .limits import squad_max as _smx
                    from .limits import squad_min as _smn
                    _hi = str(_smx()) if _smx() else "∞"
                    return (f"squads need {_smn()}–{_hi} members "
                            "and a name.")
                return (f"👥 squad *{s.name}* created ({s.id}): "
                        + ", ".join(s.members))
            if sub[0].lower() == "board":
                segs = (sub[1] if len(sub) > 1 else "").split()
                if not segs:
                    return "usage: /challenge squad board <squad_id>"
                cid = segs[1] if len(segs) > 1 else ""
                board = store.squad_leaderboard(segs[0], cid)
                if not board:
                    return "no squad scores yet."
                return ("👥 squad leaderboard:\n" + "\n".join(
                    f"{i+1}. {m} — {n}" for i, (m, n) in enumerate(board)))
            return _usage()

        return _usage()
    except Exception:  # noqa: BLE001 — chat never raises
        _log.debug("control_challenge failed", exc_info=True)
        return "challenge hiccup — try again."
